"""The readings on a real Linux, against Linux' own tools. Light: one busy core for a few seconds.
What this PC or its tools lack is skipped. The frames need `kwin_wayland` and `Xwayland`, the window needs `Xvfb`: both run on a screen of their own that nobody sees."""
import gzip
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LINUX = sys.platform.startswith("linux")
if LINUX:
    from app import linux, probe, sampler
QUIET = {**{k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY")}, "PYTHONDONTWRITEBYTECODE": "1"}         # not on the user's own desktop
SCALES = "1", "1.25", "1.5", "2"
SPIN = "import threading, time\nt = time.time()\ndef go():\n    while time.time() - t < %s: pass\ngo()"


def out(*cmd, **kw):
    """What a tool says, or a skipped test if it isn't there."""
    if not shutil.which(cmd[0]):
        raise unittest.SkipTest("no " + cmd[0])
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60, env=dict(QUIET, LC_ALL="C"), **kw).stdout


@unittest.skipUnless(LINUX, "only on Linux")
class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = sampler.Sampler()
        cls.s.read()
        cls.child = subprocess.Popen([sys.executable, "-c", SPIN % 6])
        time.sleep(1.2)
        cls.s.read()
        a, t = linux.processes(cls.child.pid), time.monotonic()
        cls.ss = []
        for _ in range(3):
            time.sleep(1)
            cls.ss.append(cls.s.read())
        cls.a, cls.b, cls.dt = a, linux.processes(cls.child.pid), time.monotonic() - t

    @classmethod
    def tearDownClass(cls):
        cls.s.close()
        cls.child.wait()

    def test_a_busy_program(self):
        p, q = self.a[self.child.pid], self.b[self.child.pid]
        self.assertAlmostEqual((q.cpu100ns - p.cpu100ns) / 1e7 / self.dt, 1, delta=0.12)
        self.assertAlmostEqual((q.threads[q.pid] - p.threads[q.pid]) / 1e7 / self.dt, 1, delta=0.12)
        self.assertEqual(p.created, q.created)
        self.assertGreater(max((x["cpu"] for s in self.ss for x in s["apps"] if x["name"] == q.name), default=0), 0.85)

    def test_the_whole_load(self):
        self.assertGreater(min(s["cpu"] for s in self.ss), 0.85 * 100 / os.cpu_count())
        self.assertLessEqual(max(s["cpu"] for s in self.ss), 100)

    def test_every_program_is_seen(self):
        said = {int(pid): name for pid, name in re.findall(r"^\s*(\d+) (.*)$", out("ps", "-eo", "pid,comm", "--no-headers"), re.M)}
        mine = linux.processes()
        both = [i for i in said if i in mine and mine[i].name != "Linux kernel"]
        self.assertGreaterEqual(len(both) + sum(p.name == "Linux kernel" for p in mine.values()), 0.9 * len(said))
        self.assertGreaterEqual(sum(mine[i].name == said[i].removesuffix(" <defunct>") for i in both), 0.95 * len(both))

    def test_memory(self):
        f = [int(x) for x in out("free", "-b").split("\n")[1].split()[1:]]
        m = linux.memory()
        self.assertEqual(m["ram_total"], f[0])
        self.assertAlmostEqual(m["ram_free"], f[5], delta=0.03 * f[0])
        self.assertTrue(0 <= m["commit"] <= 100)

    def test_a_programs_memory(self):
        """The kernel's thorough count, which is allowed for a program of one's own."""
        p = subprocess.Popen([sys.executable, "-c", "x = bytearray(b'1' * 200_000_000); print(1, flush=True); input()"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            p.stdout.readline()
            with open("/proc/%d/smaps_rollup" % p.pid) as f:
                own = int(re.search(r"^Anonymous:\s+(\d+)", f.read(), re.M)[1]) * 1024
            self.assertAlmostEqual(linux.processes()[p.pid].private, own, delta=2e6)
        finally:
            p.communicate(b"\n")

    def test_a_busy_drive(self):
        with tempfile.TemporaryDirectory(dir=HERE if os.access(HERE, os.W_OK) else None) as d:
            c = linux.Counters()
            with open(os.path.join(d, "x"), "wb") as f:
                for _ in range(20):
                    f.write(os.urandom(10_000_000))
                    f.flush()
                    os.fsync(f.fileno())
            said = c.read()
        if not said.get("disk_bytes"):
            self.skipTest("no drive")
        moved = said["disk_bytes"][0][1]
        self.assertGreater(moved, 0)
        self.assertTrue(all(0 <= v <= 100 for _, v in said["disk_idle"]))

    def test_the_processor(self):
        said = dict(re.findall(r"^([^:\n]+):\s+(.*)$", out("lscpu"), re.M))
        self.assertEqual(linux.cpu_name(), " ".join(said["Model name"].split()))
        self.assertEqual(self.ss[-1]["cores"], int(said["CPU(s)"]))

    def test_nvidia(self):
        smi = shutil.which("nvidia-smi") or "/usr/lib/wsl/lib/nvidia-smi"
        if not os.path.exists(smi):
            self.skipTest("no nvidia-smi")

        class Card(linux.Nvidia):                       # in WSL, the card is there for the driver's library, but not on the PCI bus
            load = staticmethod(lambda: linux.C.CDLL("libnvidia-ml.so.1"))
        said = [x.strip() for x in subprocess.run([smi, "--query-gpu=name,driver_version,memory.total,temperature.gpu,power.draw", "--format=csv,noheader,nounits"],
                                                  capture_output=True, text=True, timeout=30).stdout.split("\n")[0].split(",")]
        g = Card()
        try:
            x = g.read()
        finally:
            g.close()
        self.assertTrue(said[0].endswith(g.name) and g.name)
        self.assertEqual(g.driver, said[1])
        self.assertAlmostEqual(x["vram_total"] / 2 ** 20, float(said[2]), delta=600)
        self.assertAlmostEqual(x["gpu_c"], float(said[3]), delta=4)

    def test_the_report(self):
        r = subprocess.run([sys.executable, "headroom.pyw", "--probe", "--json"], cwd=HERE, env=QUIET, capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        said = probe.text(probe.lines(json.loads(r.stdout)))
        for owner in {os.environ.get("USER", ""), os.uname().nodename, os.path.expanduser("~")} - {"", "root", "runner"}:
            self.assertNotIn(owner.lower(), said.lower())

    def test_it_only_reads(self):
        """Every file it opens, every connection, and every signal, as the kernel sees them."""
        if not shutil.which("strace"):
            self.skipTest("no strace")
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "log")
            subprocess.run(["strace", "-f", "-qq", "-s", "300", "-o", log, "-e", "trace=openat,open,creat,openat2,rename,renameat2,unlink,unlinkat,mkdir,mkdirat,"
                            "chmod,fchmod,truncate,ftruncate,socket,connect,ptrace,kill,tgkill,process_vm_readv,execve,ioctl",
                            sys.executable, "headroom.pyw", "--probe"], cwd=HERE, env=QUIET, stdout=subprocess.DEVNULL, timeout=120)
            with open(log) as f:
                calls = [line.split(None, 1)[1] for line in f if " " in line]
        self.assertGreater(len(calls), 100)
        opened = [c for c in calls if c.startswith(("open", "creat"))]
        self.assertEqual([c for c in opened if re.search(r"O_WRONLY|O_RDWR|O_CREAT|O_TRUNC|O_APPEND", c) and "/dev/nvidia" not in c and "/dev/dxg" not in c], [])
        self.assertEqual([c for c in calls if re.match(r"(creat|rename|unlink|mkdir|chmod|fchmod|truncate|ftruncate|socket|connect|ptrace|kill|tgkill|process_vm)", c)], [])
        self.assertEqual(len([c for c in calls if c.startswith("execve")]), 1)          # no other program is started
        private = [c for c in opened if re.search(r'"/proc/\d+/(?!stat"|statm"|task"|task/\d+/stat")', c)]
        self.assertEqual(private, [])


FIND = """
import json, sys, time
sys.path.insert(0, %r)
from app import sampler
s = sampler.Sampler()
for _ in range(5):
    x = s.read()
    time.sleep(1)
print(json.dumps(x))
""" % HERE


def steam_with(d, **scripts):
    """Puts a stand-in for Steam's `reaper`, its library with one game, and these programs into a folder. Returns the start of the command that runs one of them."""
    scripts = {"reaper": '#!/bin/sh\nwhile [ "$1" != -- ]; do shift; done; shift\n"$@" &\nwait\n', "steam-launch-wrapper": '#!/bin/sh\nshift\n"$@"\nexit\n', **scripts}
    os.makedirs(d + "/.local/share/Steam/steamapps")
    with open(d + "/.local/share/Steam/steamapps/appmanifest_620.acf", "w") as f:
        f.write('"AppState"\n{\n\t"appid"\t\t"620"\n\t"name"\t\t"The Test Game\u2122"\n}\n')
    for name, text in scripts.items():
        with open(d + "/" + name, "w") as f:
            f.write(text)
        os.chmod(d + "/" + name, 0o700)
    return [d + "/reaper", "SteamLaunch", "AppId=620", "--", d + "/steam-launch-wrapper", "--"]


@unittest.skipUnless(LINUX, "only on Linux")
class Steam(unittest.TestCase):
    """A stand-in for Steam's `reaper` and for a game. The real ones start each other in the same way."""

    def test_the_running_game(self):
        with tempfile.TemporaryDirectory() as d:
            start = steam_with(d, **{"ATestGameWithALongName.x86_64":
                                     "#!%s\nimport subprocess, sys, time\nm = b'x' * 200_000_000\nh = subprocess.Popen([sys.argv[1], '60'])\nt = time.time()\n"
                                     "try:\n    while time.time() - t < 60: pass\nfinally: h.kill()\n" % sys.executable})
            os.symlink(shutil.which("sleep"), d + "/UnityCrashHandler64")
            log, env = d + "/log", dict(QUIET, HOME=d)
            watch = ["strace", "-f", "-qq", "-s", "300", "-o", log, "-e", "trace=openat,open,openat2,ptrace,kill,process_vm_readv,execve"] if shutil.which("strace") else []
            steam = subprocess.Popen([*start, d + "/ATestGameWithALongName.x86_64", d + "/UnityCrashHandler64"], env=env, start_new_session=True)
            try:
                time.sleep(2)
                s = json.loads(subprocess.run([*watch, sys.executable, "-c", FIND], env=env, capture_output=True, text=True, timeout=60).stdout)
            finally:
                os.killpg(steam.pid, 9)                 # the stand-ins only: they have a session of their own
                steam.wait()
            g = s["game"]
            self.assertEqual((g["name"], g["exe"]), ("The Test Game", "ATestGameWithAL"))
            self.assertAlmostEqual(g["cpu"], 1, delta=.15)
            self.assertAlmostEqual(g["thread"], 1, delta=.15)
            self.assertAlmostEqual(g["ram"] / 1e6, 205, delta=25)
            self.assertNotIn("ATestGameWithAL", [a["name"] for a in s["apps"]])
            if watch:
                with open(log) as f:
                    calls = [line.split(None, 1)[1] for line in f if " " in line]
                private = {m[1] for m in (re.search(r'"(/proc/\d+/(?!stat"|statm"|task"|task/\d+/stat").*?)"', c) for c in calls if c.startswith("open")) if m}
                self.assertEqual(private, {"/proc/%d/cmdline" % steam.pid})
                self.assertEqual([c for c in calls if c.startswith(("ptrace", "kill", "process_vm"))], [])
                self.assertEqual(len([c for c in calls if c.startswith("execve")]), 1)


@unittest.skipUnless(LINUX and shutil.which("Xvfb"), "needs an X server without a screen")
class Window(unittest.TestCase):
    def hidden(self, *cmd, seconds=100, **env):
        """Runs a program on an X server that has no screen, and returns (exit code, what it said)."""
        r, w = os.pipe()
        x = subprocess.Popen(["Xvfb", "-displayfd", str(w), "-screen", "0", "3840x2400x24", "-nolisten", "tcp", "-noreset"], pass_fds=[w], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(w)
        try:
            with os.fdopen(r) as f:
                number = f.readline().strip()
            env = {**QUIET, "DISPLAY": ":" + number, "HEADROOM_HIDDEN": "1", **env}
            p = subprocess.run(cmd, cwd=HERE, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=seconds)
            return p.returncode, p.stdout
        finally:
            x.terminate()
            x.wait()

    def test_every_page(self):
        with ThreadPoolExecutor(3) as pool:
            for scale, (code, said) in zip(SCALES, pool.map(lambda s: self.hidden(sys.executable, "-W", "error", "-m", "tests.window_linux", s), SCALES)):
                with self.subTest(scale):
                    self.assertEqual(code, 0, said[-3000:])

    def test_the_program_itself(self):
        """As its user starts it, with this PC's own readings. What it writes, starts and connects to, as the kernel sees it."""
        if not shutil.which("strace"):
            self.skipTest("no strace")
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/run")
            log, at = d + "/log", {"XDG_DATA_HOME": d + "/data", "XDG_RUNTIME_DIR": d + "/run", "HOME": d}
            shutil.copytree(HERE, d + "/program", ignore=shutil.ignore_patterns(".git", "data", "__pycache__", "tests"))
            os.chmod(d + "/program", 0o500)             # as if a package had put it there
            code, said = self.hidden("timeout", "8", "strace", "-f", "-qq", "-s", "300", "-o", log, "-e", "trace=openat,open,creat,openat2,rename,renameat2,unlink,unlinkat,"
                                     "mkdir,mkdirat,chmod,fchmod,truncate,ftruncate,socket,connect,bind,listen,ptrace,kill,process_vm_readv,execve",
                                     sys.executable, d + "/program/headroom.pyw", **at)
            os.chmod(d + "/program", 0o700)
            with open(log) as f:
                calls = [line.rstrip().split(None, 1)[1] for line in f if " " in line]
            self.assertEqual((code, said), (124, ""))   # it was still open, and complained about nothing
            self.assertEqual(sorted(os.listdir(d + "/data/headroom")), ["config.json", "sessions"])             # told to end, it kept the window's size
            self.assertEqual(os.listdir(d + "/data/headroom/sessions"), [])
        self.assertGreater(len(calls), 300)
        wrote = {c.split('"')[1].replace(d, "~") for c in calls if re.search(r"O_WRONLY|O_RDWR|O_CREAT|O_TRUNC|O_APPEND", c) and "/dev/" not in c}
        self.assertLessEqual({p for p in wrote if not re.search(r"/\.?(cache/)?fontconfig/|/\.cache/", p)}, {"~/run/.headroom-one-window", "~/program/.write_test", "~/data/headroom/config.json.new"})
        # only to the X server, and Ubuntu's C library looks for a local program that remembers the names of users
        self.assertEqual({c for c in calls if c.startswith("connect") and "/tmp/.X11-unix/X" not in c and "/nscd/socket" not in c}, set())
        self.assertEqual({c for c in calls if re.match(r"(socket\((?!AF_UNIX)|bind|listen|ptrace|kill|process_vm)", c)}, set())
        self.assertEqual({c.split('"')[1] for c in calls if c.startswith("execve")}, {sys.executable})                   # no other program is started, or even looked for


# A game's part: a window that shows a certain number of frames per second, through the X server's Present extension as graphics drivers do it
GAME = r'''
import struct, sys, time
sys.path.insert(0, %r)
from tools.headroom_look import x_server
fps, seconds, late, alone = float(sys.argv[1]), float(sys.argv[2]), "now" in sys.argv[3:], "alone" in sys.argv[3:]
memory = b"x" * (200_000_000 if "large" in sys.argv[3:] else 0)
x = x_server()
present = x.extension(b"Present")
x.ask(present, 0, struct.pack("<II", 1, 2))
geometry = x.ask(14, 0, struct.pack("<I", x.root))
depth, new = geometry[1], iter(range(x.base + 1, x.base + 1000)).__next__
w, pictures = new(), [new() for _ in range(3)]
x.tell(1, depth, struct.pack("<IIhhHHHHII", w, x.root, 0, 0, 800, 600, 0, 1, 0, 0))
x.tell(8, 0, struct.pack("<I", w))
draw = w
if "beside" in sys.argv[3:]:                            # as Wine does it sometimes: drawn in a window that is inside a tiny one of its own
    holder, draw = new(), new()
    x.tell(1, depth, struct.pack("<IIhhHHHHIII", holder, x.root, 0, 0, 1, 1, 0, 1, 0, 1 << 9, 1))
    x.tell(1, depth, struct.pack("<IIhhHHHHII", draw, holder, 0, 0, 800, 600, 0, 1, 0, 0))
    for h in (holder, draw):
        x.tell(8, 0, struct.pack("<I", h))
for p in pictures:
    x.tell(53, depth, struct.pack("<IIHH", p, w, 800, 600))
if alone:                                               # without a desktop, nobody else says which window is in front
    for name in (b"_NET_ACTIVE_WINDOW", b"_NET_CLIENT_LIST"):
        atom = struct.unpack_from("<I", x.ask(16, 0, struct.pack("<HH", len(name), 0) + name + b"\0" * (-len(name) %% 4)), 8)[0]
        x.tell(18, 0, struct.pack("<IIIBxxxII", x.root, atom, 33, 32, 1, w))
x.ask(43, 0)
print("ready", flush=True)
start, n = time.monotonic(), 0
while time.monotonic() - start < seconds:
    n += 1
    x.tell(present, 1, struct.pack("<IIIIIhhIIIIIQQQ", draw, pictures[n %% 3], n, 0, 0, 0, 0, 0, 0, 0, 1 if late else 0, 0, 0, 0, 0))
    time.sleep(max(0, start + n / fps - time.monotonic()))
x.ask(43, 0)
print(n / (time.monotonic() - start), flush=True)
''' % HERE

COUNTER = r'''
import subprocess, sys, time
sys.path.insert(0, %r)
from tools import headroom_look as look
game = subprocess.Popen(sys.argv[1:], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(3)
for row in look.screen_frames(look.Files()):
    print("%%s: %%s" %% row, flush=True)
if game.poll() is None and "game.py" not in " ".join(sys.argv):
    game.kill()
print("the game said:", game.communicate(timeout=20)[0], "and ended with", game.returncode)
''' % HERE


# Headroom itself beside a running game: the readings, and what it makes of them. There's no graphics card here that it could read, so that one's load is made up.
WATCH = r'''
import json, subprocess, sys, time
sys.path.insert(0, %r)
from app import rules, sampler, session
seconds, away = int(sys.argv[1]), sys.argv[2:]
rules.SETTLE = 5
s, t, tracker, out, other = sampler.Sampler(), time.monotonic(), session.Tracker(), [], None
for n in range(seconds):
    x = s.read()
    if x:
        x["gpu"], x["ac"] = 40, True
        v = tracker.add(x, s.facts())
        g = x["game"] or {}
        out.append({"code": v.get("code"), "says": (v.get("main") or {}).get("detail"), "refresh": v["facts"].get("refresh"), "about": s.frames.about(), **{k: g.get(k) for k in ("name", "fg", "fps")}})
    if away and n == seconds - 8:
        other = subprocess.Popen(away, stdout=subprocess.DEVNULL)
    time.sleep(max(0, t + n + 1 - time.monotonic()))
s.close()
if other:
    assert other.poll() is None, "the other program has ended"
    other.kill()
    other.wait()
print(json.dumps(out), flush=True)
''' % HERE


# Another program: a window that is drawn on Wayland directly, so the X server doesn't know it
OTHER = r'''
import mmap, os, socket, struct
s = socket.socket(socket.AF_UNIX)
s.connect(os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ["WAYLAND_DISPLAY"]))
text = lambda t: struct.pack("<I", len(t) + 1) + t + b"\0" * (4 - len(t) % 4)
def send(to, op, *words, fds=()):
    body = b"".join(w if isinstance(w, bytes) else struct.pack("<I", w) for w in words)
    socket.send_fds(s, [struct.pack("<IHH", to, op, 8 + len(body)) + body], fds)
REGISTRY, SYNC, SURFACE, XDG, TOP, POOL, PICTURE = 2, 3, 7, 8, 9, 10, 11
mine, W, H, buf = {b"wl_compositor": 4, b"wl_shm": 5, b"xdg_wm_base": 6}, 400, 300, b""
send(1, 1, REGISTRY)
send(1, 0, SYNC)
while True:
    while len(buf) < 8 or len(buf) < struct.unpack_from("<H", buf, 6)[0]:
        buf += s.recv(65536) or exit("the desktop closed the connection")
    who, op, size = struct.unpack_from("<IHH", buf)
    body, buf = buf[8:size], buf[size:]
    if who == REGISTRY and op == 0:
        number, long = struct.unpack_from("<II", body)
        name = body[8:8 + long - 1]
        if name in mine:
            send(REGISTRY, 0, number, text(name), 1, mine[name])
    elif who == SYNC:
        send(mine[b"wl_compositor"], 0, SURFACE)
        send(mine[b"xdg_wm_base"], 2, XDG, SURFACE)
        send(XDG, 1, TOP)
        send(TOP, 2, text(b"Another program"))
        send(SURFACE, 6)
    elif who == XDG:                                    # the desktop says how large it may be: now it gets its picture
        send(XDG, 4, body)
        if W:
            fd = os.memfd_create("picture")
            os.ftruncate(fd, 4 * W * H)
            send(mine[b"wl_shm"], 0, POOL, 4 * W * H, fds=[fd])
            send(POOL, 0, PICTURE, 0, W, H, 4 * W, 1)
            send(SURFACE, 1, PICTURE, 0, 0)
            send(SURFACE, 2, 0, 0, W, H)
            W = 0
        send(SURFACE, 6)
    elif who == mine[b"xdg_wm_base"]:
        send(who, 3, body)
    elif who == 1 and op == 0:
        exit(repr(body))
'''


def on_kde(d, *command, **env):
    """Runs a program on a KDE desktop without a screen, drawn by the processor. Returns what the program says."""
    with open(d + "/go.sh", "w") as f:
        f.write("#!/bin/sh\nexec %s > %s 2>&1\n" % (" ".join(map(shlex.quote, command)), d + "/log"))
    os.chmod(d + "/go.sh", 0o700)
    env = dict(QUIET, XDG_RUNTIME_DIR=d, QT_QPA_PLATFORM="offscreen", XDG_CONFIG_HOME=d, XDG_CACHE_HOME=d, LIBGL_ALWAYS_SOFTWARE="1", KWIN_COMPOSE="Q", **env)
    said = subprocess.run(["dbus-run-session", "kwin_wayland", "--virtual", "--width", "1920", "--height", "1080", "--xwayland", "--no-lockscreen",
                           "--socket", "headroom-test", "--exit-with-session", d + "/go.sh"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90).stdout
    if "Rendering a layer failed" in said:
        raise AssertionError(said)
    with open(d + "/log") as f:
        return f.read()


KDE = LINUX and shutil.which("kwin_wayland") and shutil.which("Xwayland")


@unittest.skipUnless(LINUX, "only on Linux")
class Playing(unittest.TestCase):
    """Headroom beside a game that a stand-in for Steam has started, and that shows its frames through the X server."""

    def watch(self, run, fps, *how, seconds=32, away=False, trace=False):
        """What Headroom made of every second of that game."""
        with tempfile.TemporaryDirectory() as d:
            start = steam_with(d, **{"TestGame.x86_64": "#!%s\n%s" % (sys.executable, GAME), "watch.py": WATCH, "other.py": OTHER})
            watch = ["strace", "-f", "-qq", "-s", "300", "-o", d + "/trace", "-e", "trace=socket,connect,bind,listen,ptrace,kill,process_vm_readv,execve"] if trace else []
            play = "%s & game=$!; trap 'kill -9 -- -$game' EXIT; sleep 2; %s" % (
                " ".join(["setsid", *start, d + "/TestGame.x86_64", str(fps), "90", "large", *how, ">", d + "/game.log", "2>&1"]),
                " ".join(map(shlex.quote, (*watch, sys.executable, "-W", "error", d + "/watch.py", str(seconds), *([sys.executable, d + "/other.py"] if away else ())))))
            said = run(d, "bash", "-c", play, HOME=d)
            if trace:
                with open(d + "/trace") as f:
                    self.calls = [line.split(None, 1)[1].replace(d, "~") for line in f if " " in line]
        try:
            out = json.loads(said.strip().split("\n")[-1])
        except ValueError:
            self.fail(said)
        self.assertEqual({x["name"] for x in out[-15:]}, {"The Test Game"}, out[-15:])
        return out

    def rate(self, ss, fps, off):
        got = [x["fps"] for x in ss]
        self.assertNotIn(None, got, ss)
        self.assertAlmostEqual(sum(got) / len(got), fps, delta=off, msg=got)

    @unittest.skipUnless(KDE, "needs KDE's desktop and Xwayland")
    def test_at_the_screens_rate(self):
        ss = self.watch(on_kde, 60)
        self.rate(ss[-15:], 60, 2)
        self.assertEqual(ss[-1]["about"], "Xwayland, tells of frames")
        self.assertEqual(ss[-1]["refresh"], [1920, 1080, 60, 60])
        self.assertEqual((ss[-1]["fg"], ss[-1]["code"]), (True, "cap"), ss[-1])
        self.assertGreaterEqual(sum(abs(x["fps"] - 60) < .75 for x in ss[-15:]), 12, [x["fps"] for x in ss])        # as flat as a cap has to be to count as one for sure
        self.assertIn("sits at 60 fps (your screen's 60 Hz)", ss[-1]["says"])

    @unittest.skipUnless(KDE, "needs KDE's desktop and Xwayland")
    def test_faster_than_the_screen(self):
        trace = bool(shutil.which("strace"))
        ss = self.watch(on_kde, 200, "now", trace=trace)
        self.rate(ss[-15:], 200, 12)
        if trace:                                       # the X server for the window in front and its frames, and the desktop for the screens' rates: nothing else
            to = {re.sub(r"X\d+$", "X", c.split('"')[1]) for c in self.calls if c.startswith("connect") and "/nscd/socket" not in c}
            self.assertEqual(to, {"/tmp/.X11-unix/X", "~/headroom-test"})
            self.assertEqual({c for c in self.calls if re.match(r"(socket\((?!AF_UNIX)|bind|listen|ptrace|kill|process_vm)", c)}, set())
            self.assertEqual(len([c for c in self.calls if c.startswith("execve")]), 1)

    @unittest.skipUnless(KDE, "needs KDE's desktop and Xwayland")
    def test_another_program_comes_to_the_front(self):
        ss = self.watch(on_kde, 60, seconds=22, away=True)
        self.rate(ss[6:12], 60, 3)
        self.assertEqual((ss[10]["fg"], ss[-1]["fg"], ss[-1]["fps"], ss[-1]["code"]), (True, False, None, "away"), ss[-1])

    @unittest.skipUnless(LINUX and shutil.which("Xvfb"), "needs an X server without a screen")
    def test_on_an_x_server_alone(self):
        def run(d, *command, **env):
            return Window().hidden(*command, **env)[1]
        ss = self.watch(run, 40, "alone", seconds=24)
        self.rate(ss[-15:], 40, 2)
        self.assertEqual(ss[-1]["about"], "X.Org, tells of frames")
        self.assertEqual((ss[-1]["fg"], ss[-1]["code"], ss[-1]["refresh"]), (True, "cap", None), ss[-1])

    @unittest.skipUnless(LINUX and shutil.which("Xvfb"), "needs an X server without a screen")
    def test_drawn_beside_its_window(self):
        ss = self.watch(lambda d, *command, **env: Window().hidden(*command, **env)[1], 40, "alone", "beside", seconds=24)
        self.rate(ss[-15:], 40, 2)
        self.assertEqual((ss[-1]["fg"], ss[-1]["code"]), (True, "cap"), ss[-1])


# Headroom as its user starts it, only that a short game is worth a report: started beside a running game, and ended by a signal
SITTING = r'''
import os, runpy, sys
sys.path.insert(0, os.path.dirname(sys.argv[1]))
from app import session
session.SHORT = 5
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
'''


@unittest.skipUnless(LINUX and shutil.which("Xvfb"), "needs an X server without a screen")
class Records(unittest.TestCase):
    """The program itself beside a game that a stand-in for Steam has started. However it ends, the game's report is there."""

    def test_it_keeps_a_report(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/run")
            shutil.copytree(HERE, d + "/program", ignore=shutil.ignore_patterns(".git", "data", "__pycache__", "tests"))           # as somebody has unpacked it
            kept, start = d + "/data/headroom/sessions", steam_with(d, **{"TestGame.x86_64": "#!%s\n%s" % (sys.executable, GAME)})
            play = " ".join(map(shlex.quote, ["setsid", *start, d + "/TestGame.x86_64", "40", "90", "alone", "large"]))
            sit = " ".join(map(shlex.quote, [sys.executable, "-c", SITTING, d + "/program/headroom.pyw"]))
            script = """%(play)s > %(d)s/game.log 2>&1 & game=$!; trap 'kill -9 -- -$game 2>/dev/null' EXIT; sleep 2
                sit() { %(sit)s & it=$!; sleep $2; ls %(kept)s | sed "s/.*Game//" | sort | tr '\\n' ' '; kill -$1 $it; wait $it 2>/dev/null; echo "/ $? /" $(ls %(kept)s | wc -l); }
                sit HUP 15; sit KILL 15; kill -9 -- -$game; wait $game 2>/dev/null; sit TERM 4""" % {"play": play, "sit": sit, "d": d, "kept": kept}
            code, said = Window().hidden("bash", "-c", script, HOME=d, XDG_DATA_HOME=d + "/data", XDG_RUNTIME_DIR=d + "/run")
            there = sorted(os.listdir(kept))
            self.assertEqual(said.split("\n")[:-1], [
                ".jsonl / 0 / 3",                       # the terminal was closed during the game: the report is made at once
                ".html .json .jsonl .jsonl.gz / 137 / 4",                       # it was killed, so the record stays open
                ".html .html .json .json .jsonl.gz .jsonl.gz / 0 / 6"], (said, there))              # the next start finishes it
            self.assertFalse(os.path.exists(d + "/data/headroom/error.log"))
            for name in there:
                self.assertRegex(name, r"^\d{4}-\d\d-\d\d_\d{6}_The-Test-Game\.(html|json|jsonl\.gz)$")
            for name in there:
                if name.endswith(".json"):
                    with open(kept + "/" + name) as f:
                        s = json.load(f)
                    self.assertEqual((s["game"], s["exe"], s["steam"]), ("The Test Game", "TestGame.x86_64", "620"))
                    self.assertTrue(8 <= s["seconds"] <= 16, s["seconds"])
                elif name.endswith(".html"):
                    with open(kept + "/" + name, encoding="utf-8") as f:
                        page = f.read()
                    self.assertIn("as the X server counts them", page)
                    self.assertNotRegex(page, r"https?://(?!www\.w3\.org/2000/svg)")

    def test_a_game_from_elsewhere(self):
        """Something other than Steam has started it. It counts once the user has said that it's a game."""
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/run")
            shutil.copytree(HERE, d + "/program", ignore=shutil.ignore_patterns(".git", "data", "__pycache__", "tests"))
            data = d + "/data/headroom"
            for name, text in (("TestGame.x86_64", "#!%s\n%s" % (sys.executable, GAME)), ("lutris-wrapper", '#!/bin/sh\n"$@"\nexit\n')):
                with open(d + "/" + name, "w") as f:
                    f.write(text)
                os.chmod(d + "/" + name, 0o700)
            play = " ".join(map(shlex.quote, ["setsid", d + "/lutris-wrapper", d + "/TestGame.x86_64", "40", "60", "alone", "large"]))
            sit = " ".join(map(shlex.quote, [sys.executable, "-c", SITTING, d + "/program/headroom.pyw"]))
            script = """%(play)s > %(d)s/game.log 2>&1 & game=$!; trap 'kill -9 -- -$game 2>/dev/null' EXIT; sleep 2
                sit() { %(sit)s & it=$!; sleep $1; kill -TERM $it; wait $it; echo "$? /" $(ls %(data)s/sessions 2>/dev/null | wc -l); }
                sit 10; echo '{"always": ["testgame.x86_64"]}' > %(data)s/config.json; sit 15""" % {"play": play, "sit": sit, "d": d, "data": data}
            code, said = Window().hidden("bash", "-c", script, HOME=d, XDG_DATA_HOME=d + "/data", XDG_RUNTIME_DIR=d + "/run")
            self.assertEqual(said.split("\n")[:-1], ["0 / 0", "0 / 3"], said)
            self.assertFalse(os.path.exists(data + "/error.log"))
            name = next(x for x in os.listdir(data + "/sessions") if x.endswith(".json"))
            with open(data + "/sessions/" + name) as f:
                s = json.load(f)
            self.assertEqual((s["game"], s["exe"], "steam" in s), ("TestGame.x86_64", "TestGame.x86_64", False))
            self.assertTrue(8 <= s["seconds"] <= 16, s["seconds"])
            with gzip.open(data + "/sessions/" + name.replace(".json", ".jsonl.gz"), "rt", encoding="utf-8") as f:
                rates = [x["game"]["fps"] for x in map(json.loads, f) if x.get("game") and "head" not in x]
            self.assertTrue(all(38 <= x <= 42 for x in rates[-8:]), rates)       # it's too short a game for a usual frame rate in its summary


# Somebody at the keyboard: shows a page of Headroom's window by its number, goes so many steps back from its start, and presses what's there
KEYS = r'''
import struct, sys, time
sys.path.insert(0, %r)
from tools.headroom_look import x_server
x = x_server()
test, first = x.extension(b"XTEST"), 8
m = x.ask(101, 0, struct.pack("<BBxx", first, 248))
width, signs = m[1], struct.unpack_from("<%%dI" %% (struct.unpack_from("<I", m, 4)[0]), m, 32)
code = lambda sign: first + signs.index(sign) // width
def fake(kind, detail, at=(0, 0)):
    x.tell(test, 2, struct.pack("<BBxxII8xhh7xB", kind, detail, 0, 0, *at, 0))
def press(*keys):
    for k in keys:
        fake(2, code(k))
    for k in reversed(keys):
        fake(3, code(k))
    x.ask(43, 0)
    time.sleep(1)
CONTROL, SHIFT, TAB, ENTER = 0xFFE3, 0xFFE1, 0xFF09, 0xFF0D
fake(6, 0, (300, 300))                                  # without a desktop, the keys go to the window under the pointer
press(CONTROL, ord(sys.argv[1]))
for _ in range(int(sys.argv[2])):
    press(SHIFT, TAB)
press(ENTER)
''' % HERE


@unittest.skipUnless(LINUX and os.environ.get("HEADROOM_DOWNLOAD") and shutil.which("Xvfb"), "needs the download, which HEADROOM_DOWNLOAD names, and an X server without a screen")
class Download(unittest.TestCase):
    """Headroom-linux-x64.tar.gz as its user has it: unpacked somewhere, on a PC without Python."""

    def setUp(self):
        """GitHub names a folder with the libraries of its own Python. A user's PC has no such setting, and the download has to do without."""
        known = mock.patch.dict(QUIET)
        known.start()
        self.addCleanup(known.stop)
        QUIET.pop("LD_LIBRARY_PATH", None)

    def unpack(self, folder=None):
        d = tempfile.mkdtemp(dir=folder, prefix="headroom-test-")
        self.addCleanup(shutil.rmtree, d)
        for name in ("run", "apps", "tools"):
            os.mkdir(d + "/" + name)
        subprocess.run(["tar", "xf", os.environ["HEADROOM_DOWNLOAD"], "-C", d + "/apps"], check=True)
        self.assertEqual(os.listdir(d + "/apps"), ["Headroom"])
        return d, d + "/apps/Headroom/headroom", {"HOME": d, "XDG_DATA_HOME": d + "/data", "XDG_RUNTIME_DIR": d + "/run", "PATH": d + "/tools"}

    def test_the_window(self):
        d, program, env = self.unpack(os.path.expanduser("~"))                  # not in /tmp, so it keeps its data next to itself
        bad = "close [open {%s/ran} a]\n" % d           # Tcl looks for scripts in several places, and Headroom may run only its own
        for folder in ("lib/tcl8/8.6", "apps/lib/tcl8/8.6", "apps/Headroom/lib/tcl8/8.6", "named"):
            os.makedirs(d + "/" + folder)
            for name, text in (("msgcat-9.9.9.tm", bad + "package provide msgcat 9.9.9"), ("tclIndex", "# Tcl autoload index file, version 2.0\n" + bad), ("pkgIndex.tcl", bad)):
                for where in {folder, folder.replace("/tcl8/8.6", "")}:
                    with open("%s/%s/%s" % (d, where, name), "w") as f:
                        f.write(text)
        for name in (".Tk.tcl", ".headroom.tcl", ".Headroom.tcl"):
            with open(d + "/" + name, "w") as f:
                f.write(bad)
        code, said = Window().hidden(shutil.which("timeout"), "8", shutil.which("strace"), "-f", "-qq", "-s", "300", "-o", d + "/log", "-e",
                                     "trace=openat,open,creat,rename,renameat2,socket,connect,bind,listen,ptrace,kill,process_vm_readv,execve",
                                     program, **env, TCLLIBPATH="{%s/named}" % d, TCL8_6_TM_PATH=d + "/named")
        self.assertEqual((code, said), (124, ""))
        self.assertFalse(os.path.exists(d + "/ran"), "it ran a script that isn't its own")
        self.assertEqual(sorted(os.listdir(d + "/apps/Headroom/data")), ["config.json", "sessions"])
        self.assertFalse(os.path.exists(d + "/data"))
        with open(d + "/log") as f:
            calls = [line.rstrip().split(None, 1)[1].replace(d, "~") for line in f if " " in line]
        wrote = {c.split('"')[1] for c in calls if re.search(r"O_WRONLY|O_RDWR|O_CREAT|O_TRUNC|O_APPEND", c) and "/dev/" not in c}
        self.assertLessEqual({p for p in wrote if not re.search(r"/\.?(cache/)?fontconfig/|/\.cache/", p)},
                             {"~/run/.headroom-one-window", "~/apps/Headroom/.write_test", "~/apps/Headroom/data/config.json.new"})
        self.assertEqual({c for c in calls if c.startswith("connect") and "/tmp/.X11-unix/X" not in c and "/nscd/socket" not in c}, set())
        self.assertEqual({c for c in calls if re.match(r"(socket\((?!AF_UNIX)|bind|listen|ptrace|kill|process_vm)", c)}, set())
        self.assertEqual({c.split('"')[1] for c in calls if c.startswith("execve")}, {"~/apps/Headroom/headroom"})          # itself, with its own libraries first
        loaded = {c.split('"')[1] for c in calls if c.startswith("open") and ".so" in c and not c.endswith(")") and "= -1" not in c}
        self.assertEqual({p for p in loaded if p.startswith("~") and not p.startswith("~/apps/Headroom/_internal/")}, set())
        self.assertIn("~/apps/Headroom/_internal/libtk8.6.so", loaded)
        self.assertFalse({p for p in loaded if re.search(r"/libX11\.|/libcairo\.", p) and p.startswith("~")})      # the system's own

    def test_the_hardware_report(self):
        d, program, env = self.unpack()
        for args, want in ((["--version"], r"^Headroom v\d+\.\d+\.\d+\n$"), (["--probe", d + "/it.json"], r"^Headroom hardware report\n")):
            p = subprocess.run([program, *args], env=dict(QUIET, **env), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stdout)
            self.assertRegex(p.stdout, want)
        with open(d + "/it.json") as f:
            self.assertTrue(json.load(f)["version"])
        p = subprocess.run([program, "--watch"], env=dict(QUIET, **env), capture_output=True, text=True, timeout=60)
        self.assertEqual((p.returncode, p.stdout), (1, ""))
        self.assertIn("\n  %s --probe" % program, p.stderr)
        p = subprocess.run([program, "--help"], env=dict(QUIET, **env), capture_output=True, text=True, timeout=60)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertIn(program, p.stdout)
        p = subprocess.run([program], env=dict(QUIET, **env, DISPLAY=""), capture_output=True, text=True, timeout=60)       # no desktop at all
        self.assertEqual((p.returncode, p.stdout), (1, ""))
        self.assertIn("Headroom needs a desktop for its window", p.stderr)

    def test_a_link_opens_with_the_systems_own_libraries(self):
        """Else the browser would load Headroom's, which can be too old for it."""
        d, program, env = self.unpack()
        with open(d + "/tools/xdg-open", "w") as f:
            f.write('#!/bin/sh\n/usr/bin/env > "%s/env"\necho "$1" > "%s/opened"\n' % (d, d))
        os.chmod(d + "/tools/xdg-open", 0o700)
        with open(d + "/keys.py", "w") as f:
            f.write(KEYS)
        script = "%s & it=$!; /bin/sleep 5; %s %s/keys.py 5 2; /bin/sleep 1; kill $it; wait $it" % (shlex.quote(program), sys.executable, d)
        for before in (None, "/opt/theirs"):
            with self.subTest(before):
                code, said = Window().hidden("/bin/bash", "-c", "export %s; %s" % ("LD_LIBRARY_PATH=" + before if before else "HEADROOM_TEST=1", script), **env)
                self.assertEqual((code, said), (0, ""))
                with open(d + "/opened") as f:
                    self.assertRegex(f.read(), r"^https://github\.com/Riley-Ward/headroom/")
                with open(d + "/env") as f:
                    got = dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
                self.assertEqual(got.get("LD_LIBRARY_PATH"), before)
                self.assertEqual([k for k, v in got.items() if k.startswith("_PYI") or k.endswith("_ORIG") or "_internal" in v], [])
                os.remove(d + "/opened")

    def test_it_keeps_a_report(self):
        """A whole game of more than a minute, with Headroom started through a link."""
        d, program, env = self.unpack()
        os.symlink(program, d + "/tools/headroom")
        play = " ".join(map(shlex.quote, ["setsid", *steam_with(d, **{"TestGame.x86_64": "#!%s\n%s" % (sys.executable, GAME)}), d + "/TestGame.x86_64", "40", "100", "alone", "large"]))
        script = """PATH=/usr/bin:/bin %s > %s/game.log 2>&1 & game=$!; trap 'kill -9 -- -$game 2>/dev/null' EXIT; /bin/sleep 2
            headroom & it=$!; /bin/sleep 72; kill $it; wait $it; echo "ended with $?" """ % (play, d)
        code, said = Window().hidden("/bin/bash", "-c", script, seconds=110, **env)
        self.assertEqual(said, "ended with 0\n")
        kept = d + "/data/headroom/sessions"
        self.assertEqual(sorted(x.split("Game")[1] for x in os.listdir(kept)), [".html", ".json", ".jsonl.gz"])
        name = next(x for x in os.listdir(kept) if x.endswith(".json"))
        with open(kept + "/" + name) as f:
            s = json.load(f)
        self.assertEqual(s["game"], "The Test Game")
        self.assertAlmostEqual(s["fps"], 40, delta=2)
        with open(kept + "/" + name.replace(".json", ".html"), encoding="utf-8") as f:
            self.assertIn("as the X server counts them", f.read())


@unittest.skipUnless(KDE, "needs KDE's desktop and Xwayland")
class Frames(unittest.TestCase):
    """The same with tools/headroom_look.py."""

    def on_a_desktop(self, *game):
        with tempfile.TemporaryDirectory() as d:
            at = lambda name: os.path.join(d, name)
            for name, text in (("game.py", GAME), ("counter.py", COUNTER)):
                with open(at(name), "w") as f:
                    f.write(text)
            return on_kde(d, sys.executable, at("counter.py"), *(at(g) if g == "game.py" else g for g in game))

    def counted(self, said):
        m = re.search(r"Window of (\d+) x (\d+)(, in front)?: ([\d.]+) frames per second", said)
        self.assertIsNotNone(m, said)
        return float(m[4]), bool(m[3])

    def test_a_game_at_a_known_speed(self):
        for fps in (24, 50):
            with self.subTest(fps):
                said = self.on_a_desktop(sys.executable, "game.py", str(fps), "14")
                got, front = self.counted(said)
                self.assertAlmostEqual(got, fps, delta=0.04 * fps, msg=said)
                self.assertTrue(front, said)
                self.assertIn("Started by Steam: no", said)

    def test_faster_than_the_screen(self):
        said = self.on_a_desktop(sys.executable, "game.py", "200", "14", "now")
        self.assertAlmostEqual(self.counted(said)[0], float(re.search(r"^([\d.]+)$", said, re.M)[1]), delta=12, msg=said)

    def test_a_vulkan_program(self):
        if not shutil.which("vkcube"):
            self.skipTest("no vkcube")
        said = self.on_a_desktop("vkcube", "--wsi", "xcb")
        self.assertIn("In front: an X window", said)
        if "type: Cpu" in said:                         # without a graphics card, Mesa copies its pictures into the window (PutImage), and never uses Present
            self.assertIn("Frames: none came", said)
        else:
            self.assertGreater(self.counted(said)[0], 10, said)


if __name__ == "__main__":
    unittest.main()
