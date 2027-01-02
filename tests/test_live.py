"""The readings against Windows' and NVIDIA's own tools, on this PC. Light: one busy core for four seconds."""
import csv, io, os, subprocess, sys, time, unittest
from app import games, rules, sampler, winapi

HIDE = 0x08000000


def out(*cmd):
    """What a tool says; nothing if it hangs, as tasklist does in some sandboxes."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, errors="replace", creationflags=HIDE, timeout=20).stdout
    except subprocess.TimeoutExpired:
        return ""


class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if sys.platform != "win32":
            raise unittest.SkipTest("Windows only")
        cls.busy = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        if not os.path.exists(cls.busy):
            raise unittest.SkipTest("pythonw.exe not found")
        cls.s = sampler.Sampler()
        cls.s.read()
        spin = "import time\nt=time.time()\nwhile time.time()-t<4.5: pass"
        # not python.exe: the other test groups start and end those meanwhile
        cls.child = subprocess.Popen([cls.busy, "-c", spin], creationflags=HIDE)
        time.sleep(1.2)
        cls.s.read()
        child = winapi.processes().get(cls.child.pid)       # the Store's pythonw.exe is an alias: it runs under another name
        cls.name = child.name if child else os.path.basename(cls.busy)
        cls.ss = []
        a, t = winapi.processes(), time.monotonic()
        for _ in range(3):
            time.sleep(1)
            cls.ss.append(cls.s.read())
        b, t = winapi.processes(), time.monotonic() - t
        name = cls.name.lower()                             # an open Headroom counts under the same name
        cls.others = sum(p.cpu100ns - a[i].cpu100ns for i, p in b.items() if p.name.lower() == name and i in a
                         and a[i].created == p.created and i not in (os.getpid(), cls.child.pid)) / 1e7 / t
        cls.child.wait()

    @classmethod
    def tearDownClass(cls):
        cls.s.close()

    def test_busy_core_is_seen_and_named(self):
        name = games.stem(self.name)
        self.assertAlmostEqual(dict(rules.top_apps(self.ss, "cpu", 0, 99)).get(name, 0) - self.others, 1.0, delta=0.25)

    def test_process_list(self):
        mine = winapi.processes(os.getpid())
        try:
            raw = out("tasklist", "/fo", "csv", "/nh")
        except OSError:
            self.skipTest("no tasklist")
        theirs = {int(r[1]): r[0] for r in csv.reader(io.StringIO(raw)) if len(r) > 1 and r[1].isdigit()}
        if not theirs:
            self.skipTest("tasklist returned no rows")
        both = set(mine) & set(theirs) - {0, 4}
        self.assertGreater(len(both), 0.9 * len(theirs))
        wrong = [(mine[p].name, theirs[p]) for p in both if mine[p].name.lower() != theirs[p].lower()]
        self.assertLessEqual(len(wrong), 3, wrong)
        me = mine[os.getpid()]
        self.assertAlmostEqual(me.cpu100ns / 1e7, time.process_time(), delta=0.3)
        self.assertGreaterEqual(len(me.threads), 1)
        path = winapi.process_path(os.getpid()).lower()
        self.assertTrue(path == sys.executable.lower() or "pythonsoftwarefoundation" in path, path)

    def test_graphics_card(self):
        q = "power.max_limit,memory.total,memory.used,temperature.gpu,power.default_limit"
        try:
            r = out("nvidia-smi", "--query-gpu=" + q, "--format=csv,noheader,nounits").strip().split(", ")
        except OSError:
            self.skipTest("no nvidia-smi")
        if len(r) != 5:
            self.skipTest("no nvidia-smi")
        s, f = self.ss[-1], self.s.facts()
        if any(v is None for v in (f.get("gpu_max_w"), s.get("vram_total"), s.get("vram"), s.get("gpu_c"), s.get("gpu_w"))):
            self.skipTest("no NVML GPU telemetry")
        self.assertAlmostEqual(f["gpu_max_w"], float(r[0]), delta=1)
        if f["gpu_base_w"] is not None:                 # some cards don't tell it
            self.assertAlmostEqual(f["gpu_base_w"], float(r[4]), delta=1)
        self.assertAlmostEqual(s["vram_total"] / 2 ** 20, float(r[1]), delta=2)
        self.assertAlmostEqual(s["vram"] / 2 ** 20, float(r[2]), delta=900)
        self.assertAlmostEqual(s["gpu_c"], float(r[3]), delta=6)
        self.assertTrue(1 < s["gpu_w"] < 200)

    def test_plausible(self):
        s = self.ss[-1]
        self.assertTrue(0 <= s["cpu"] <= 100)
        self.assertGreaterEqual(s["cpu"], 100 / s["cores"] * 0.7)
        if s["cpu_w"] is not None:
            self.assertTrue(1 < s["cpu_w"] < 200)
        if s["cpu_c"] is not None:
            self.assertTrue(20 < s["cpu_c"] < 115)
        self.assertLess(rules.mean(x["own_cpu"] for x in self.ss), 0.1)  # of one core

    def test_energy_unit(self):
        """Watts as Windows reports them, against energy over time (picowatt-hours, milliseconds)."""
        c = winapi.Counters.__new__(winapi.Counters)
        c.PATHS = {"p": r"\Energy Meter(*)\Power", "e": r"\Energy Meter(*)\Energy", "t": r"\Energy Meter(*)\Time"}
        winapi.Counters.__init__(c)
        c.read(); time.sleep(0.5)
        a = c.read(); time.sleep(2); b = c.read(); c.close()
        pick = lambda d, k, name: next((v for n, v in d.get(k, ()) if n == name), None)
        name = next((n for n, _ in b.get("p", ()) if sampler.PKG_ENERGY.search(n)), None)
        if name is None:
            self.skipTest("no energy meter")
        vals = (pick(b, "p", name), pick(a, "e", name), pick(b, "e", name), pick(a, "t", name), pick(b, "t", name))
        if any(v is None for v in vals):
            self.skipTest("incomplete energy meter readings")
        p_mw, e0, e1, t0, t1 = vals
        de, dt = e1 - e0, t1 - t0
        self.assertGreater(dt, 0)
        self.assertAlmostEqual(p_mw / 1000, de * 3.6e-6 / dt, delta=max(1.5, 0.15 * p_mw / 1000))


if __name__ == "__main__":
    unittest.main()
