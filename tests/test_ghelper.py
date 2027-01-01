"""G-Helper: reading its settings, and what they change in the verdicts. Uses a made-up settings file, never the real one."""
import ctypes as C, json, os, random, shutil, tempfile, unittest
from unittest import mock
from tests.fake import FACTS, app, run
from app import ghelper, rules, session
from app.pc import winapi

Proc = winapi.Proc
CONFIG = {
    "performance_mode": 0, "performance_0": 2, "performance_1": 0, "gpu_mode": 1,
    "gpu_power_0": 30, "gpu_boost_0": 20, "gpu_temp_0": 87, "auto_boost_0": 0, "auto_apply_power_0": 0,
    "limit_total_0": 150, "limit_slow_0": 150, "limit_fast_0": 150, "limit_cpu_0": 55,
    "gpu_power_1": 30, "gpu_boost_1": 20, "gpu_temp_1": 87, "auto_boost_1": 6, "powermode_1": "00000000-0000-0000-0000-000000000000",
    "limit_total_2": 15, "limit_slow_2": 20, "limit_fast_2": 80, "limit_cpu_2": 80, "auto_apply_power_2": 1,
    "mode_base_3": 0, "mode_name_3": "Cool", "gpu_power_3": 0, "gpu_boost_3": 5, "gpu_temp_3": 75, "auto_boost_3": 0,
    "limit_total_3": 45, "limit_slow_3": 45, "limit_fast_3": 80, "limit_cpu_3": 45, "auto_apply_power_3": 1,
    "powermode_3": "961cc777-2547-4f9d-8174-7d86181b8a7a",
    "mode_base_4": 1, "mode_name_4": "Fast", "gpu_power_4": 30, "gpu_boost_4": 20, "auto_boost_4": 1,
    "limit_total_4": 65, "limit_slow_4": 85, "limit_fast_4": 150, "limit_cpu_4": 39, "auto_apply_power_4": 1,
}
MODES = [ghelper.profile(CONFIG, n, 80.0) for n in range(5)]
F = dict(FACTS, ghelper=MODES)
RUNNING = {77: Proc(77, "GHelper.exe", 0, 1, 0, 0, None)}
SLOW = dict(gpu=62, g=lambda i: {"thread": 0.97, "fps": 140 + random.uniform(-9, 9)})        # a game waiting for the processor
OFF = dict(boost=0, cpu_top=2650)


class Settings(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.path = os.path.join(self.dir, "config.json")
        self.save(CONFIG)
        self.g = ghelper.GHelper()
        self.g.pid, self.g.path = 77, self.path

    def save(self, d):
        """As G-Helper does it: write another file, then put it in the place of the old one."""
        with open(self.path + ".tmp", "w", encoding="utf-8") as f:
            f.write(d if isinstance(d, str) else json.dumps(d, indent=2))
        if os.path.exists(self.path):
            if not C.WinDLL("kernel32", use_last_error=True).ReplaceFileW(self.path, self.path + ".tmp", self.path + ".bak", 0, None, None):
                raise C.WinError(C.get_last_error())
        else:
            os.rename(self.path + ".tmp", self.path)

    def test_what_a_mode_sets(self):
        balanced, turbo, silent, cool, fast = MODES
        self.assertEqual((balanced["name"], balanced["gpu_w"], balanced["boost"], balanced["cpu_w"]), ("Balanced", 130, 0, None))
        self.assertEqual((turbo["name"], turbo["boost"], turbo["power_mode"]), ("Turbo", 6, "Balanced"))
        self.assertEqual((silent["cpu_w"], silent["cpu_burst_w"], silent["gpu_w"], silent["power_mode"]), (15, 20, None, "Best power efficiency"))
        self.assertEqual((cool["name"], cool["gpu_w"], cool["gpu_c"], cool["power_mode"]), ("Cool", 85, 75, "Best power efficiency"))
        self.assertEqual((fast["cpu_w"], fast["cpu_burst_w"]), (65, 85))
        self.assertIsNone(ghelper.profile(CONFIG, 5, 80.0))
        # G-Helper applies no processor limit at all when one of the four is out of range
        self.assertIsNone(ghelper.profile(dict(CONFIG, limit_cpu_4=-1), 4, 80.0)["cpu_w"])

    def test_follows_a_change_of_mode(self):
        self.assertEqual(self.g.state(RUNNING, 80.0, 130.0)["mode"]["name"], "Balanced")
        self.save(dict(CONFIG, performance_mode=4, gpu_mode=0))
        s = self.g.state(RUNNING, 80.0, 130.0)
        self.assertEqual((s["mode"]["name"], s["eco"], len(s["modes"])), ("Fast", True, 5))

    def test_a_broken_file_keeps_the_last_good_one(self):
        self.g.state(RUNNING, 80.0)
        self.save('{"performance_mode": 1, "gpu_')
        self.assertEqual(self.g.state(RUNNING, 80.0)["mode"]["name"], "Balanced")
        self.save(dict(CONFIG, performance_mode=1))
        self.assertEqual(self.g.state(RUNNING, 80.0)["mode"]["name"], "Turbo")

    def test_clock_limit_and_optimized(self):
        self.save(dict(CONFIG, gpu_clock_limit_0=1200, gpu_mode=0, gpu_auto=1))
        s = self.g.state(RUNNING, 80.0)
        self.assertEqual((s["mode"]["gpu_mhz"], s["eco"]), (1200, "auto"))
        self.assertEqual([ghelper.profile(dict(CONFIG, gpu_clock_limit_0=v), 0)["gpu_mhz"] for v in (0, 399, 3000)], [None] * 3)

    def test_two_modes_of_one_name(self):
        self.save(dict(CONFIG, performance_mode=3, mode_name_3="Turbo"))
        s = self.g.state(RUNNING, 80.0)
        self.assertEqual([m["name"] for m in s["modes"]], ["Balanced", "Turbo", "Silent", "Turbo (custom 1)", "Fast"])
        self.assertEqual((s["mode"]["name"], s["mode"]["cpu_w"]), ("Turbo (custom 1)", 45))

    def test_not_running(self):
        self.assertIsNone(self.g.state({}, 80.0))

    def test_the_real_one_among_similar_names(self):
        procs = {5: Proc(5, "ghelper_notes.exe", 0, 1, 0, 0, None), 77: Proc(77, "GHelper.exe", 0, 1, 0, 0, None)}
        g = ghelper.GHelper()
        with mock.patch.object(winapi, "process_path", lambda pid: os.path.join(self.dir, "GHelper.exe")):
            self.assertTrue(g._find(procs))
            self.assertEqual((g.pid, g.path), (77, self.path))
            os.remove(self.path)
            os.mkdir(self.path)                         # a folder of that name holds no settings
            g = ghelper.GHelper()
            self.assertTrue(g._find({5: Proc(5, "GHelper (1).exe", 0, 1, 0, 0, None)}))
            self.assertNotEqual(g.path, self.path)

    def test_empty_modes_returns_none(self):
        with mock.patch.object(ghelper, "profile", return_value=None):
            self.assertIsNone(self.g.state(RUNNING, 80.0))

    def test_reading_never_breaks_its_save(self):
        """It saves at the worst moment: while the file is open for reading. (A second save during the same read would
        fail, as the file read is then its backup; but its saves are 2 seconds apart and a read takes under a millisecond.)"""
        real, saved = C.create_string_buffer, []

        def meanwhile(size):
            self.save(dict(CONFIG, performance_mode=1))     # raises if it can't
            saved.append(size)
            return real(size)
        old = winapi.read_shared(self.path)
        for _ in range(5):
            with mock.patch.object(winapi.C, "create_string_buffer", meanwhile):
                self.assertTrue(winapi.read_shared(self.path))
        self.assertEqual(len(saved), 5)
        self.assertNotEqual(winapi.read_shared(self.path), old)


class Verdicts(unittest.TestCase):
    def setUp(self):
        random.seed(3)

    def test_processor_at_its_limit(self):
        ss = run(mode="Fast", cpu_lim=65, cpu_burst=85, cpu_w=lambda i: 65 + random.uniform(-1.5, 1.5), **SLOW)
        self.assertEqual(rules.limiter(ss, F), ("cpu_power", "high"))
        x = rules.explain("cpu_power", ss, F)
        self.assertIn("Fast allows it 65 W", x["detail"])
        self.assertIn("choose Turbo.", x["advice"])                                  # Balanced's own limit is unknown

    def test_not_at_its_limit(self):
        swing = run(mode="Fast", cpu_lim=65, cpu_burst=85, cpu_w=lambda i: 65 + (14 if i % 2 else -14), **SLOW)
        self.assertEqual(rules.limiter(swing, F)[0], "cpu_thread")                   # passes through 65 W, isn't held there
        full = run(mode="Fast", cpu_lim=65, cpu_burst=85, cpu_w=65.0)
        self.assertEqual(rules.limiter(full, F)[0], "gpu_full")                      # the card is the limit, not the processor
        capped = run(mode="Fast", cpu_lim=65, cpu_burst=85, cpu_w=65.0, gpu=45, g=lambda i: {"fps": 60 + random.uniform(-.3, .3)})
        self.assertEqual(rules.limiter(capped, F)[0], "cap")
        near = run(mode="Fast", cpu_lim=65, cpu_burst=85, cpu_w=lambda i: 62 + random.uniform(-2, 2), **SLOW)
        self.assertEqual(rules.limiter(near, F)[0], "cpu_thread")                    # what the game happens to need

    def test_a_flat_rate_can_come_from_a_processor_held_back(self):
        flat = dict(gpu=60, mode="Fast", cpu_lim=65, cpu_burst=85, g=lambda i: {"thread": 0.85, "fps": 97 + random.uniform(-.4, .4)})
        self.assertEqual(rules.limiter(run(cpu_w=65.0, **flat), F), ("cpu_power", "medium"))
        self.assertEqual(rules.limiter(run(cpu_w=40.0, zone_passive=70, **flat), F), ("cpu_heat", "medium"))
        self.assertEqual(rules.limiter(run(cpu_w=40.0, **flat), F)[0], "cap")

    def test_the_limit_named_is_the_one_in_use(self):
        ss = run(20, mode="Fast", cpu_lim=65, cpu_burst=85, cpu_w=lambda i: 85.0 if i < 14 else 65.0, **SLOW)
        self.assertIn("uses 85 W, and G-Helper's mode Fast allows it 85 W", rules.explain("cpu_power", ss, F)["detail"])

    def test_clock_limit_of_a_mode(self):
        slow = dict(MODES[0], gpu_mhz=1200)
        f = dict(F, ghelper=[slow] + MODES[1:])
        for g in ({"fps": 93}, {"fps": 120}):            # swinging or flat: it is the limit, not a cap
            ss = run(mode="Balanced", gpu=98, gpu_mhz=1200, gpu_cap=1200, gpu_w=62.0, g=g)
            self.assertEqual(rules.limiter(ss, f), ("gpu_clock", "high"))
        x = rules.explain("gpu_clock", ss, f)
        self.assertIn("mode Balanced lets it run at no more than 1200 MHz", x["detail"])
        self.assertIn("choose Turbo or Fast", x["advice"])
        self.assertEqual(rules.limiter(run(mode="Balanced", gpu_mhz=1100, gpu_cap=2500), f)[0], "gpu_full")

    def test_boost_off(self):
        ss = run(mode="Balanced", **OFF, **SLOW)
        self.assertEqual(rules.limiter(ss, F)[0], "cpu_thread")
        self.assertIn("boost_off", rules.contributors(ss, F, {}, "cpu_thread"))
        x = rules.explain("cpu_thread", ss, F)
        self.assertEqual(x["level"], "warn")
        self.assertIn("boost is off", x["detail"])
        self.assertEqual(rules.explain("cpu_thread", run(mode="Balanced", **SLOW), F)["level"], "info")
        x = rules.explain("boost_off", ss, F)
        self.assertIn("2.9 GHz", x["detail"])
        self.assertIn("mode Balanced keeps boost off", x["advice"])
        self.assertIn("choose Turbo or Fast", x["advice"])

    def test_boost_off_is_not_blamed_without_reason(self):
        gpu = run(mode="Balanced", **OFF)
        self.assertNotIn("boost_off", rules.contributors(gpu, F, {}, "gpu_full"))
        fast = run(mode="Balanced", boost=0, cpu_top=4700, **SLOW)                   # the setting says off, the cores say otherwise
        self.assertNotIn("boost_off", rules.contributors(fast, F, {}, "cpu_thread"))

    def test_no_faster_mode_is_named_when_none_gives_more(self):
        held = run(mode="Balanced", held={"power": 1.0}, gpu_w=89.0, gpu_lim=90.0)
        x = rules.explain("gpu_power", held, F)
        self.assertIn("already allows 130 W", x["advice"])
        self.assertNotIn("Turbo", x["advice"])
        cool = run(mode="Cool", cpu_lim=45, held={"power": 1.0}, gpu_w=84.0, gpu_lim=85.0)
        self.assertIn("choose Balanced or Turbo", rules.explain("gpu_power", cool, F)["advice"])

    def test_a_busy_processor_takes_the_cards_power(self):
        ss = run(mode="Turbo", boost=6, cpu_w=45.0, gpu_lim=100.0, gpu_w=98.0)           # limits as measured in Turbo
        x = rules.explain("gpu_power", ss, F)
        self.assertEqual(x["level"], "warn")
        self.assertIn("uses 45 W, and that comes off the card's share", x["advice"])
        self.assertIn("or choose Balanced.", x["advice"])
        self.assertNotIn("comes off", rules.explain("gpu_power", run(mode="Turbo", boost=6, cpu_w=20.0, gpu_lim=124.0, gpu_w=122.0), F)["advice"])

    def test_turbo_is_not_the_cure_for_heat_where_only_it_boosts(self):
        fans = lambda mode, f: rules.explain("cpu_heat", run(mode=mode), f)["advice"]
        self.assertIn("fan curve", fans("Balanced", F))
        same = dict(F, ghelper=[dict(m, boost=2) for m in MODES])
        self.assertIn("choose Turbo", fans("Balanced", same))

    def test_turbos_fans_are_only_praised_if_nobody_changed_them(self):
        def fans(**changed):
            modes = [ghelper.profile(dict(CONFIG, auto_boost_1=0, **changed), n, 80.0) for n in range(5)]
            return rules.explain("cpu_heat", run(mode="Balanced"), dict(F, ghelper=modes))["advice"]
        self.assertIn("choose Turbo in G-Helper for stronger fans", fans())
        self.assertIn("choose Turbo in G-Helper for stronger fans", fans(auto_apply_1=0, auto_apply_4=1))
        for own in ("auto_apply_1", "auto_apply_0"):                    # a fan curve of the user's own, in Turbo or in the mode in use
            self.assertIn("set a steeper fan curve", fans(**{own: 1}))
            self.assertNotIn("Turbo", fans(**{own: 1}))
        old = [{k: v for k, v in dict(m, boost=0).items() if k != "fans"} for m in MODES]       # a record that doesn't say
        self.assertNotIn("Turbo", rules.explain("cpu_heat", run(mode="Balanced"), dict(F, ghelper=old))["advice"])

    def test_boost_advice_names_only_modes_that_have_it_on(self):
        def advice(**set_to):
            c = {"performance_mode": 0, "auto_boost_0": 0, "mode_base_3": 0, "mode_base_4": 0, "mode_name_4": "Gaming", **set_to}
            modes = [m for m in (ghelper.profile(c, n, 80.0) for n in range(5)) if m]
            return rules.explain("boost_off", run(mode="Balanced", **OFF, **SLOW), dict(F, ghelper=modes))["advice"]
        self.assertIn("or choose Turbo or Gaming, where it is on.", advice(auto_boost_1=2, auto_boost_3=0, auto_boost_4=1))
        self.assertIn("or choose Gaming, where it is on.", advice(auto_boost_1=0, auto_boost_4=1))
        for none in (advice(), advice(auto_boost_1=0, auto_boost_3=0, auto_boost_4=0)):         # never touched, or off everywhere
            self.assertTrue(none.endswith("set CPU Boost to Enabled in G-Helper under Fans + Power."), none)
        without = rules.explain("boost_off", run(**OFF, **SLOW), FACTS)["advice"]
        for word in ("G-Helper", "Fans + Power", "Turbo"):
            self.assertNotIn(word, without)

    def test_modes_without_values_of_their_own(self):
        bare = [dict(m, gpu_w=None) if m["n"] < 3 else m for m in MODES]
        text = lambda mode, modes: rules.explain("gpu_power", run(mode=mode, gpu_lim=95.0, gpu_w=94.0), dict(F, ghelper=modes))["advice"]
        self.assertIn("choose Turbo", text("Balanced", bare[:3]))
        x = text("Turbo", [MODES[0], bare[1]])
        self.assertIn("leaves the card's limit to the laptop", x)
        self.assertNotIn("Balanced", x)

    def test_what_was_put_right_is_gone_at_once(self):
        silent = run(30, 0, game=False, mode="Silent", cpu_lim=15, cpu_burst=20, gpu_lim=60.0, **OFF)
        weak = run(30, 0, game=False, batt_w=-40.0)
        titles = lambda ss: [i["title"] for i in rules.precheck(ss, F)["items"] if i["level"] in ("bad", "warn")]
        self.assertEqual(titles(silent), ["G-Helper is in Silent"])
        self.assertEqual(titles(silent + run(1, 30, game=False, mode="Turbo")), [])
        self.assertEqual(titles(weak), ["Charger too weak"])
        on = run(20, 0, game=False, ac=False, batt_w=-40.0) + run(3, 20, game=False, batt_w=-1.0) + run(5, 23, game=False, batt_w=60.0)
        self.assertEqual((titles(on[:20]), titles(on[:22]), titles(on)), (["Running on battery"], [], []))

    def test_energy_saver_is_not_a_mode(self):
        x = rules.explain("power_mode", run(mode="Cool", saver=True), F)
        self.assertIn("Energy saver", x["advice"])
        self.assertNotIn("G-Helper", x["advice"])

    def test_lower_heat_limit(self):
        ss = run(mode="Cool", cpu_lim=45, gpu_target=75, gpu_c=74, held={"swtherm": 0.6}, gpu_lim=85.0, gpu_w=70.0)
        self.assertEqual(rules.limiter(ss, F)[0], "gpu_heat")
        x = rules.explain("gpu_heat", ss, F)
        self.assertIn("75 °C limit", x["detail"])
        self.assertIn("mode Cool sets this limit", x["advice"])

    def test_card_switched_off(self):
        ss = run(mode="Balanced", eco=True, gpu=None, gpu_w=None, gpu_lim=None, gpu_c=None, gpu_target=None)
        self.assertEqual(rules.limiter(ss, F)[0], "gpu_off")
        c = rules.precheck(run(30, game=False, mode="Balanced", eco=True, gpu=None, gpu_w=None, gpu_lim=None, gpu_c=None), F)
        self.assertEqual((c["level"], c["items"][0]["title"]), ("bad", "Graphics card switched off"))
        self.assertIn("choose Standard", rules.explain("gpu_off", ss, F)["advice"])
        self.assertIn("Plug in", rules.explain("gpu_off", run(mode="Balanced", eco="auto", ac=False), F)["advice"])

    def test_silent_is_one_finding(self):
        c = rules.precheck(run(30, game=False, mode="Silent", cpu_lim=15, cpu_burst=20, gpu_lim=60.0, **OFF),
                           dict(F, power_mode="Best power efficiency", memory_integrity=False))
        found = [i for i in c["items"] if i["level"] != "ok"]
        self.assertEqual([i["title"] for i in found], ["G-Helper is in Silent"])
        self.assertIn("processor to 15 W and the graphics card to 60 W", found[0]["detail"])
        self.assertIn("choose Balanced or Turbo", found[0]["advice"])

    def test_every_text_with_and_without_a_mode(self):
        for mode in [m["name"] for m in MODES] + [None, "Unknown"]:
            for facts in (F, FACTS):
                for code in rules.NAME:
                    x = rules.explain(code, run(mode=mode, gpu_lim=85.0, **OFF), facts)
                    for part in (x["title"], x["detail"], x["advice"]):
                        self.assertNotIn("None", part)
                        self.assertNotIn("Armoury", part)
                        self.assertNotIn("  ", part)


class Record(unittest.TestCase):
    def setUp(self):
        random.seed(4)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def test_mode_changed_during_the_game(self):
        t = session.Tracker(self.dir)
        fps = lambda v: lambda i: {"fps": v + random.uniform(-9, 9)}
        low = dict(gpu_lim=85.0, gpu_w=84.0, held={"power": 1.0})
        for s in run(120, 0, mode="Balanced", gpu_w=128.0, held={"power": 1.0}, g=fps(150)) + run(100, 120, mode="Cool", g=fps(100), **low):
            v = t.add(s, F)
        self.assertNotIn("budget_cut", v["sample"]["also"])              # the user chose the lower limit; the laptop didn't cut it
        t.close()
        s, = session.sessions(self.dir)
        self.assertEqual([m["name"] for m in s["modes"]], ["Balanced", "Cool"])
        self.assertAlmostEqual(s["modes"][0]["fps"], 150, delta=3)
        self.assertAlmostEqual(s["modes"][1]["gpu_w"], 84, delta=1)
        with open(s["report"], encoding="utf-8") as f:
            page = f.read()
        self.assertIn("In each G-Helper mode", page)

    def test_boost_switched_on_within_a_mode(self):
        t = session.Tracker(self.dir)
        fps = lambda v: lambda i: {"fps": v + random.uniform(-9, 9), "thread": 0.97}
        for s in run(120, 0, mode="Balanced", gpu=57, **OFF, g=fps(250)) + run(100, 120, mode="Balanced", gpu=75, boost=1, g=fps(320)):
            t.add(s, F)
        t.close()
        s, = session.sessions(self.dir)
        self.assertEqual([(m["name"], round(m["fps"], -1)) for m in s["modes"]], [("Balanced, boost off", 250), ("Balanced, boost on", 320)])

    def test_one_mode_is_only_named(self):
        t = session.Tracker(self.dir)
        for s in run(90, 0, mode="Balanced"):
            t.add(s, F)
        t.close()
        s, = session.sessions(self.dir)
        with open(s["report"], encoding="utf-8") as f:
            page = f.read()
        self.assertIn("G-Helper in Balanced", page)
        self.assertNotIn("In each G-Helper mode", page)

    def test_zero_dynamic_boost_still_reads_gpu_wattage(self):
        m = ghelper.profile({"gpu_power_0": 25, "gpu_boost_0": 0}, 0, 80.0)
        self.assertEqual(m["gpu_w"], 105.0)


if __name__ == "__main__":
    unittest.main()
