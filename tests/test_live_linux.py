"""The readings on a real Linux, against Linux' own tools. Light: one busy core for a few seconds.
What this PC or its tools lack is skipped. The frames need `kwin_wayland` and `Xwayland`, the window needs `Xvfb`: both run on a screen of their own that nobody sees."""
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

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LINUX = sys.platform.startswith("linux")
if LINUX:
    from app import linux, probe, sampler
QUIET = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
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


@unittest.skipUnless(LINUX, "only on Linux")
class Steam(unittest.TestCase):
    """A stand-in for Steam's `reaper` and for a game. The real ones start each other in the same way."""

    def test_the_running_game(self):
        with tempfile.TemporaryDirectory() as d:
            library, scripts = d + "/.local/share/Steam/steamapps", {
                "reaper": '#!/bin/sh\nwhile [ "$1" != -- ]; do shift; done; shift\n"$@" &\nwait\n',
                "steam-launch-wrapper": '#!/bin/sh\nshift\n"$@"\nexit\n',
                "ATestGameWithALongName.x86_64": "#!%s\nimport subprocess, sys, time\nm = b'x' * 200_000_000\nh = subprocess.Popen([sys.argv[1], '60'])\nt = time.time()\n"
                                                 "try:\n    while time.time() - t < 60: pass\nfinally: h.kill()\n" % sys.executable}
            os.makedirs(library)
            with open(library + "/appmanifest_620.acf", "w") as f:
                f.write('"AppState"\n{\n\t"appid"\t\t"620"\n\t"name"\t\t"The Test Game\u2122"\n}\n')
            for name, text in scripts.items():
                with open(d + "/" + name, "w") as f:
                    f.write(text)
                os.chmod(d + "/" + name, 0o700)
            os.symlink(shutil.which("sleep"), d + "/UnityCrashHandler64")
            log, env = d + "/log", dict(QUIET, HOME=d)
            watch = ["strace", "-f", "-qq", "-s", "300", "-o", log, "-e", "trace=openat,open,openat2,ptrace,kill,process_vm_readv,execve"] if shutil.which("strace") else []
            steam = subprocess.Popen([d + "/reaper", "SteamLaunch", "AppId=620", "--", d + "/steam-launch-wrapper", "--", d + "/ATestGameWithALongName.x86_64", d + "/UnityCrashHandler64"],
                                     env=env, start_new_session=True)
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
            env = {**{k: v for k, v in QUIET.items() if k not in ("WAYLAND_DISPLAY", "XAUTHORITY")}, "DISPLAY": ":" + number, "HEADROOM_HIDDEN": "1", **env}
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
            self.assertFalse(os.path.exists(d + "/data/headroom/error.log"))
        self.assertGreater(len(calls), 300)
        wrote = {c.split('"')[1].replace(d, "~") for c in calls if re.search(r"O_WRONLY|O_RDWR|O_CREAT|O_TRUNC|O_APPEND", c) and "/dev/" not in c}
        self.assertLessEqual({p for p in wrote if not re.search(r"/\.?(cache/)?fontconfig/|/\.cache/", p)}, {"~/run/.headroom-one-window", "~/program/.write_test"})
        # only to the X server, and Ubuntu's C library looks for a local program that remembers the names of users
        self.assertEqual({c for c in calls if c.startswith("connect") and "/tmp/.X11-unix/X" not in c and "/nscd/socket" not in c}, set())
        self.assertEqual({c for c in calls if re.match(r"(socket\((?!AF_UNIX)|bind|listen|ptrace|kill|process_vm)", c)}, set())
        self.assertEqual({c.split('"')[1] for c in calls if c.startswith("execve")}, {sys.executable})                   # no other program is started, or even looked for


# A game's part: a window that shows a certain number of frames per second, through the X server's Present extension as graphics drivers do it
GAME = r'''
import struct, sys, time
sys.path.insert(0, %r)
from tools.headroom_look import x_server
fps, seconds, late = float(sys.argv[1]), float(sys.argv[2]), sys.argv[3:] == ["now"]
x = x_server()
present = x.extension(b"Present")
x.ask(present, 0, struct.pack("<II", 1, 2))
geometry = x.ask(14, 0, struct.pack("<I", x.root))
depth, new = geometry[1], iter(range(x.base + 1, x.base + 1000)).__next__
w, pictures = new(), [new() for _ in range(3)]
x.tell(1, depth, struct.pack("<IIhhHHHHII", w, x.root, 0, 0, 800, 600, 0, 1, 0, 0))
x.tell(8, 0, struct.pack("<I", w))
for p in pictures:
    x.tell(53, depth, struct.pack("<IIHH", p, w, 800, 600))
x.ask(43, 0)
print("ready", flush=True)
start, n = time.monotonic(), 0
while time.monotonic() - start < seconds:
    n += 1
    x.tell(present, 1, struct.pack("<IIIIIhhIIIIIQQQ", w, pictures[n %% 3], n, 0, 0, 0, 0, 0, 0, 0, 1 if late else 0, 0, 0, 0, 0))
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


@unittest.skipUnless(LINUX and shutil.which("kwin_wayland") and shutil.which("Xwayland"), "needs KDE's desktop and Xwayland")
class Frames(unittest.TestCase):
    def on_a_desktop(self, *game):
        """Runs the counter and a game on a KDE desktop without a screen, drawn by the processor. Returns what the counter says."""
        with tempfile.TemporaryDirectory() as d:
            at = lambda name: os.path.join(d, name)
            for name, text in (("game.py", GAME), ("counter.py", COUNTER), ("go.sh", "#!/bin/sh\nexec %s > %s 2>&1\n" % (
                    " ".join(map(shlex.quote, (sys.executable, at("counter.py"), *(at(g) if g == "game.py" else g for g in game)))), at("log")))):
                with open(at(name), "w") as f:
                    f.write(text)
            os.chmod(at("go.sh"), 0o700)
            env = {k: v for k, v in QUIET.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY")}
            env.update(XDG_RUNTIME_DIR=d, QT_QPA_PLATFORM="offscreen", XDG_CONFIG_HOME=d, XDG_CACHE_HOME=d, LIBGL_ALWAYS_SOFTWARE="1", KWIN_COMPOSE="Q")
            said = subprocess.run(["dbus-run-session", "kwin_wayland", "--virtual", "--width", "1920", "--height", "1080", "--xwayland", "--no-lockscreen",
                                   "--socket", "headroom-test", "--exit-with-session", at("go.sh")], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60).stdout
            self.assertNotIn("Rendering a layer failed", said)
            with open(at("log")) as f:
                return f.read()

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
