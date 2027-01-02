"""Recording a game, from its first second to the finished report."""
import gzip, json, os, random, shutil, tempfile, unittest
from unittest import mock
from tests.fake import FACTS, app, run, sample
from app import ghelper, rules, session, ui


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class Records(unittest.TestCase):
    def setUp(self):
        random.seed(2)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.t = session.Tracker(self.dir)

    def feed(self, ss):
        for s in ss:
            v = self.t.add(s, FACTS)
        return v

    def play(self):
        self.feed(run(40, 0, game=False, cpu=30.0, apps=[app("HandBrake", cpu=4)]))
        self.feed(run(120, 40, held={"power": 1.0}, gpu_w=128.0))
        self.feed(run(100, 160, gpu=60, g=lambda i: {"thread": 0.97, "fps": (30 if 50 <= i < 54 else 140) + random.uniform(-6, 6)}))

    def test_whole_game(self):
        self.play()
        v = self.feed(run(4, 260, game=False))
        self.assertEqual(v["mode"], "pre")
        self.assertEqual(sorted(os.path.splitext(f)[1] for f in os.listdir(self.dir)), [".gz", ".html", ".json"])
        s, = session.sessions(self.dir)
        self.assertEqual([x["code"] for x in s["limits"][:2]], ["cpu_thread", "gpu_power"])
        self.assertAlmostEqual(sum(x["share"] for x in s["limits"]), 1)
        self.assertEqual(s["judged"], 190)                               # the first 30 seconds do not count
        self.assertTrue(any("HandBrake" in i["detail"] for i in s["pre"]["items"]))
        self.assertTrue(any(d["fps"] < 40 for d in s["dips"]), s["dips"])
        page = read(s["report"])
        for words in ("Test Game", "Biggest drops", "HandBrake", "power limit"):
            self.assertIn(words, page)
        self.assertNotIn("http://", page.replace("http://www.w3.org/2000/svg", ""))
        self.assertNotIn("https://", page)

    def test_a_game_without_a_frame_rate(self):
        """A frame cap can't be told from a full core then, and the report says so at the top."""
        self.feed(run(120, 0, gpu=67, g={"thread": 0.92, "fps": None}))
        self.feed(run(4, 120, game=False))
        s, = session.sessions(self.dir)
        self.assertEqual([x["code"] for x in s["limits"]], ["cpu_thread"])
        page = read(s["report"])
        self.assertIn("One processor core or a frame cap held the game back", page)
        self.assertNotIn("One processor core held the game back", page)

    def test_short_play_leaves_nothing(self):
        self.feed(run(40, 0))
        self.feed(run(4, 40, game=False))
        self.assertEqual(os.listdir(self.dir), [])

    def test_one_missed_reading_does_not_end_the_game(self):
        self.feed(run(50, 0) + run(2, 50, game=False) + run(50, 52))
        self.assertEqual(len(os.listdir(self.dir)), 1)
        self.t.close()

    def report(self):
        self.t.close()
        s, = session.sessions(self.dir)
        return s, read(s["report"])

    def test_sleep_and_a_changed_clock_are_not_play(self):
        for jump in (8 * 3600, -3600):
            with self.subTest(jump=jump):
                d = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, d)
                t = session.Tracker(d)
                for s in run(100, 0) + run(100, 100 + jump):
                    t.add(s, FACTS)
                t.close()
                s, = session.sessions(d)
                self.assertAlmostEqual(s["seconds"], 200, delta=2)

    def test_the_game_is_not_blamed_for_itself(self):
        # full screen and unknown: eight seconds pass before it counts as the game
        early = run(8, 40, game=False, gpu=95, apps=[app("Game", cpu=3, gpu=94)])
        self.feed(run(40, 0, game=False) + early + run(90, 48))
        s, page = self.report()
        self.assertNotIn("Graphics card already", page)
        self.assertIsNotNone(s["pre"])

    def test_a_restarted_game_keeps_its_check(self):
        self.feed(run(40, 0, game=False, cpu=30.0, apps=[app("HandBrake", cpu=4)]) + run(6, 40, g={"pid": 1})
                  + run(4, 46, game=False) + run(90, 50, g={"pid": 2}))
        s, page = self.report()
        self.assertIn("HandBrake", page)

    def test_settings_of_the_time_are_used(self):
        for ss, hz in ((run(5, 0), 360), (run(120, 5), 60)):
            for x in ss:
                self.t.add(x, dict(FACTS, refresh=(2560, 1440, hz, 360)))
        s, page = self.report()
        self.assertIn("The screen runs at 60 Hz", page)
        self.assertNotIn("The screen runs at 360 Hz", page)

    def test_drops(self):
        fps = lambda v: lambda i: {"fps": v + random.uniform(-3, 3)}
        slow = dict(gpu=35, g=lambda i: {"fps": 40 + random.uniform(-3, 3), "thread": 1.0})
        self.feed(run(200, 0, g=fps(144)) + run(4, 200, **slow) + run(200, 204, g=fps(144)) + run(90, 404, **slow) + run(200, 494, g=fps(144)))
        s, _ = self.report()
        self.assertEqual([d["seconds"] for d in s["dips"]], [4, 90])
        self.assertEqual([d["code"] for d in s["dips"]], ["cpu_thread"] * 2)       # the drop's own cause, not the time before

    def test_the_cap_of_the_game_not_of_its_menu(self):
        cap = lambda v: dict(gpu=60, g=lambda i: {"fps": v + random.uniform(-.2, .2)})
        self.feed(run(400, 0, **cap(144)) + run(40, 400, **cap(60)))
        s, _ = self.report()
        self.assertIn("sits at 144 fps", s["limits"][0]["detail"])

    def test_another_game_does_not_inherit_the_check(self):
        self.feed(run(20, 0, game=False) + run(60, 20))
        self.assertIsNotNone(self.t.view["pre"])
        self.feed(run(5, 80, g={"pid": 5, "exe": "Other.exe", "name": "Other"}))       # took over without a pause
        self.assertEqual(self.t.view["sample"]["game"]["name"], "Other")
        self.assertIsNone(self.t.view["pre"])
        self.t.close()

    def test_an_old_check_is_not_kept(self):
        self.feed(run(20, 0, game=False) + run(400, 20))
        self.feed(run(5, 420, g={"pid": 5}))            # the same game, crashed and started again
        self.assertIsNone(self.t.view["pre"])
        self.t.close()

    def test_a_capped_menu_is_no_processor_problem(self):
        flat = lambda i: {"fps": 60 + random.uniform(-.2, .2), "thread": 0.8}
        self.feed(run(300, 0, g=lambda i: {"fps": 144 + random.uniform(-6, 6)}) + run(60, 300, gpu=35, g=flat)
                  + run(200, 360, g=lambda i: {"fps": 144 + random.uniform(-6, 6)}))
        s, _ = self.report()
        self.assertEqual(s["dips"], [])
        self.assertGreater(s["fps_low"], 130)

    def test_a_cap_that_the_rate_jumps_over_is_named_while_playing(self):
        rate, t = (120.0, 126.0, 121.0, 120.0, 129.0, 120.5), session.Tracker()
        for s in run(70, gpu=28, g=lambda i: {"thread": 0.79, "fps": rate[i % 6]}):
            v = t.add(s, FACTS)
        self.assertEqual((v["code"], v["conf"]), ("cap", "medium"))
        self.assertIn("120 fps cap", v["main"]["detail"])

    def only_report(self):
        """The report, and an empty folder for the next game."""
        s, _ = self.report()
        for name in os.listdir(self.dir):
            os.remove(os.path.join(self.dir, name))
        return s

    def at_60(self, rate, thread=0.83, gpu=62, seconds=300, front=lambda i: True):
        """Plays at a 60 Hz screen. As Windows does, it gives no frame rate for the first second in front."""
        self.addCleanup(self.t.close)
        facts, codes, was = dict(FACTS, refresh=(2560, 1600, 60, 165)), [], False
        for i in range(seconds):
            on = front(i)
            self.v = self.t.add(sample(i, gpu=gpu, g={"fg": on, "covers": on, "thread": thread, "fps": rate(i) if on and was else None}), facts)
            codes.append(self.v["code"])
            was = on
        return codes

    # a real game at 60 fps: Windows counts whole frames, so its rate is never quite even
    STEADY = (59.8, 58.8, 60.3, 60.0, 59.2, 61.1, 59.6, 60.2, 59.2, 60.3, 60.1, 59.3, 61.2, 60.3, 59.2, 60.3, 59.9, 60.4, 59.2)

    def test_a_cap_shows_soon_after_each_look_elsewhere(self):
        """A short game at 60 fps with a few looks at another window: most of its report blamed the processor."""
        looks = lambda i: i < 40 or i % 40 >= 15
        codes = self.at_60(lambda i: self.STEADY[i % 19], seconds=210, front=looks)
        self.assertEqual(set(codes), {"starting", "away", "reading", "cap"})
        self.assertGreater(codes.count("cap"), 50)      # of the 115 seconds in front that count; each time, a few pass until something can be said
        s, page = self.report()
        self.assertEqual([x["code"] for x in s["limits"]], ["cap"])
        self.assertNotIn(rules.SAY["cpu_thread"][1], page)
        codes = self.at_60(lambda i: 57 + i * 7 % 11, seconds=210, front=looks)          # around 60 by chance isn't a cap
        self.assertEqual(set(codes), {"starting", "away", "reading", "cpu_thread"})
        self.assertEqual(codes[55:61], ["reading"] * 5 + ["cpu_thread"])                 # and it doesn't take longer than before
        self.t.close()

    def test_a_cap_after_a_look_elsewhere_is_told_with_its_own_rate(self):
        self.at_60(lambda i: 60 if i >= 55 else 97 + i * 7 % 23, seconds=67, front=lambda i: not 50 <= i < 55)
        self.assertEqual((self.v["code"], self.v["conf"]), ("cap", "medium"))
        self.assertIn("sits at 60 fps", self.v["main"]["detail"])
        self.t.close()

    def test_a_drop_in_a_capped_game_is_a_drop(self):
        """The cap verdict looks back over 20 seconds, so during a short drop it still tells of the time before."""
        def dips(n, usual, slow):
            self.at_60(lambda i: slow * (1 + i * 7 % 5 / 10) if 150 <= i < 150 + n else usual(i))
            s = self.only_report()
            return [(d["seconds"], d["fps"], d["code"]) for d in s["dips"]], s["play"], s["fps_low"] < 50
        for n in (2, 3, 4, 5, 6, 7, 9, 14, 20):
            for slow in (21.5, 12.0, 0.0):
                with self.subTest(seconds=n, fps=slow):
                    free = dips(n, lambda i: 100 + i * 7 % 17, slow)
                    self.assertEqual([(d[0], d[2]) for d in free[0]], [(n, "cpu_thread")])
                    self.assertEqual(dips(n, lambda i: self.STEADY[i % 19], slow), free)

    def test_menus_and_cutscenes_in_a_capped_game_are_no_drops(self):
        for n, gpu, thread in ((2, 20, 0.3), (4, 20, 0.3), (6, 20, 0.3), (12, 20, 0.3), (40, 20, 0.3), (5, 60, 0.7), (10, 60, 0.7), (40, 60, 0.7)):
            with self.subTest(seconds=n, gpu=gpu):
                self.feed(run(300, 0, gpu=60, g=lambda i: {"fps": 144 + random.uniform(-.5, .5), "thread": 0.8})
                          + run(n, 300, gpu=gpu, g=lambda i: {"fps": 60 + random.uniform(-.3, .3), "thread": thread})
                          + run(200, 300 + n, gpu=60, g=lambda i: {"fps": 144 + random.uniform(-.5, .5), "thread": 0.8}))
                self.assertEqual(self.only_report()["dips"], [])

    def test_a_long_menu_whose_rate_jumps_over_its_cap_is_no_drop(self):
        """Such a cap takes half a minute to show, so only the recorded verdicts know of it."""
        free, rate = lambda i: {"fps": 250 + random.uniform(-20, 20), "thread": 0.97}, (120.0, 126.0, 121.0, 120.0, 129.0, 120.5)
        self.feed(run(300, 0, gpu=57, g=free) + run(90, 300, gpu=28, g=lambda i: {"fps": rate[i % 6], "thread": 0.79}) + run(200, 390, gpu=57, g=free))
        self.assertEqual(self.report()[0]["dips"], [])

    def test_menus_do_not_hide_the_real_drops(self):
        # as seen in Overwatch: menus and loading screens at 60 fps with little load, between stretches at about 250
        play = lambda n, at: run(n, at, gpu=57, g=lambda i: {"fps": 250 + random.uniform(-20, 20), "thread": 0.97})
        menu = lambda n, at: run(n, at, gpu=14, g=lambda i: {"fps": 60 + random.uniform(-1, 1), "thread": 0.2})
        ss = play(120, 0)
        for i in range(6):
            ss += menu(9, len(ss)) + play(90, len(ss) + 9)
        ss += run(3, len(ss), gpu=30, g=lambda i: {"fps": 70 + 9 * i, "thread": 1.0}) + play(60, len(ss) + 3)
        self.feed(ss)
        s, _ = self.report()
        self.assertEqual([(d["seconds"], d["code"]) for d in s["dips"]], [(3, "cpu_thread")])
        self.assertGreater(s["fps_low"], 200)
        v = [self.t.add(x, FACTS) for x in play(60, 2000) + menu(7, 2060)][-1]
        self.assertEqual((v["code"], v["conf"]), ("cap", "high"))
        self.assertIn("sits at 60 fps", v["main"]["detail"])
        self.assertIn("menus", v["main"]["advice"])
        self.t.close()

    def turns(self, *parts, rounds=10):
        """A game that goes through the same stretches again and again: (seconds, frame rate, load of the card, of the busiest thread)."""
        ss = []
        for _ in range(rounds):
            for n, fps, gpu, thread in parts:
                near = .3 if gpu < 50 else fps * .04        # only a cap is as even as that
                ss += run(n, len(ss), gpu=gpu, g=lambda i: {"fps": fps + random.uniform(-near, near), "thread": thread})
        return ss

    PLAY, MENU, SLOW = (140, 95, .7), (60, 15, .2), (65, 60, 1.0)

    def slow_at(self, ss, at, n=10, slow=SLOW):
        fps, gpu, thread = slow
        ss[at:at + n] = run(n, at, gpu=gpu, g=lambda i: {"fps": fps + random.uniform(-2, 2), "thread": thread})
        return ss

    def test_drops_are_found_however_long_the_menus_are(self):
        """The usual frame rate used to be the menu's as soon as that took half of the time, and next to it, no drop was one."""
        for menu, play in ((15, 30), (30, 30), (45, 30), (60, 30), (200, 100)):
            with self.subTest(menu=menu, play=play):
                rounds = 900 // (menu + play)
                ss = self.turns((menu, *self.MENU), (play, *self.PLAY), rounds=rounds)
                self.feed(self.slow_at(ss, rounds // 2 * (menu + play) + menu + 10))
                s = self.only_report()
                self.assertEqual([(d["seconds"], d["code"]) for d in s["dips"]], [(10, "cpu_thread")])
                self.assertAlmostEqual(s["dips"][0]["usual"], 140, delta=4)
                self.assertAlmostEqual(s["fps"], 140, delta=4)                  # and the menus aren't counted as play
                self.assertAlmostEqual(s["play"], rounds * play, delta=15 if menu < 200 else 75)      # the middle of the first long one has too little play around it

    def test_drops_next_to_a_menu(self):
        """The menu's seconds aren't part of the drop. What comes after a long menu looks like a loading screen, so it isn't listed."""
        play, slow = (150, 120, 70, .55), (10, 20, 35, .85)
        menu = lambda n: (n, 60, 25, .3)
        for name, between, found in (("after a short menu", (menu(6), slow), [(156, 10)]), ("before a menu", (slow, menu(30)), [(150, 10)]),
                                     ("before a short menu", (slow, menu(8)), [(150, 10)]), ("after a long menu", (menu(30), slow), []), ("only a menu", (menu(30),), [])):
            with self.subTest(name):
                self.feed(self.turns(play, *between, play, rounds=1))
                s = self.only_report()
                self.assertEqual([(round(d["t"] - s["start"]), d["seconds"]) for d in s["dips"]], found)
                self.assertEqual({d["code"] for d in s["dips"]}, {"cpu_thread"} if found else set())

    def test_a_calm_game_is_not_taken_for_a_menu(self):
        """At its cap and with hardly any load, a game looks just like a menu. What's left must be a good part of the time to be the real game."""
        calm = (60, 30, .4)
        ss = self.turns((90, *calm), (8, 700, 97, .9))                          # loading screens without a cap
        self.feed(self.slow_at(ss, 440, slow=(30, 30, 1.0)))
        s = self.only_report()
        self.assertEqual([(d["seconds"], d["code"]) for d in s["dips"]], [(10, "cpu_thread")])
        self.assertAlmostEqual(s["fps"], 60, delta=1)
        self.assertGreater(s["play"], 800)
        ss = self.turns((60, *calm), (40, 46, 97, .7))                          # what's left is slower than the calm part: that stays the usual rate
        self.feed(self.slow_at(ss, 430, slow=(31, 60, 1.0)))
        s = self.only_report()
        self.assertEqual([(d["seconds"], d["code"]) for d in s["dips"]], [(10, "cpu_thread")])
        self.assertAlmostEqual(s["dips"][0]["usual"], 60, delta=1)
        self.feed(self.turns((500, *calm), (500, *self.PLAY), rounds=1))        # its cap was taken off halfway
        self.assertEqual(self.only_report()["dips"], [])
        self.t.close()

    def test_the_cap_is_named_from_its_own_seconds(self):
        """After a slower part, a cap with hitches was named from half a minute, and the middle of both was a cap that never was."""
        ss = run(70, 0, gpu=40, g=lambda i: {"fps": 120.0 + i % 5 * 4, "thread": 0.9})
        ss += run(30, 70, gpu=14, g=lambda i: {"fps": 180.0 if i % 3 == 2 else 240 + random.uniform(-.3, .3), "thread": 0.96})
        said = [v["main"]["detail"] for v in (self.t.add(s, FACTS) for s in ss) if v["code"] == "cap"]
        self.t.close()
        self.assertGreater(len(said), 10)
        self.assertEqual([x for x in said if "sits at 240 fps (a 240 fps cap)" not in x], [])

    def test_loading_screens_are_not_taken_for_the_game(self):
        """Without a cap they run much faster than a calm game, but never for long. They used to count as the game from a quarter of the time on."""
        load, menu = (200, 97, .9), (60, 60, .5)
        for name, usual, *parts in (("15 s", 60, (45, 60, 35, .4), (15, *load)), ("25 s", 60, (35, 60, 35, .4), (25, *load)),
                                    ("a game at 30 with menus at 60", 30, (45, 30, 40, .4), (15, *menu))):
            with self.subTest(name):
                self.feed(self.slow_at(self.turns(*parts), 430, slow=(usual / 3, 30, 1.0)))
                s = self.only_report()
                self.assertAlmostEqual(s["fps"], usual, delta=1)
                self.assertEqual([(d["seconds"], d["code"]) for d in s["dips"]], [(10, "cpu_thread")])
                self.assertAlmostEqual(s["dips"][0]["usual"], usual, delta=1)
                self.assertGreater(s["play"], 550)                              # and the game isn't counted as a menu

    def test_settings_that_come_back_count_together(self):
        for i, x in enumerate(run(400, 0)):
            hz, mode = (60, "Balanced" if i // 100 != 1 else "Best performance") if i < 300 else (360, "Balanced")
            self.t.add(x, dict(FACTS, refresh=(2560, 1440, hz, 360), power_mode=mode))
        self.assertEqual(self.report()[0]["facts"]["refresh"][2], 60)

    def test_too_little_to_judge(self):
        self.feed(run(35, 0) + run(200, 35, g={"fg": False}))
        s, page = self.report()
        self.assertLess(s["judged"], 30)
        self.assertIn("Too little play to judge", page)

    def test_doubt_is_kept(self):
        self.feed(run(100, 0, gpu=62, g=lambda i: {"thread": 0.8, "fps": 140 + random.uniform(-9, 9)}))
        self.assertIn("One processor core full (probably)", self.report()[1])

    def test_a_frame_rate_for_a_moment_or_none_at_all(self):
        """A few seconds with one, or a count that stays at 0, say nothing about a frame cap. Then the cap is named everywhere, and not only at the top."""
        name = "One processor core or a frame cap"
        for what, rate in (("never", lambda i: None), ("for a moment", lambda i: 95.0 if 60 <= i < 68 else None), ("0", lambda i: 0.0)):
            with self.subTest(what):
                self.feed(run(120, 0, gpu=62, g=lambda i: {"thread": 0.97, "fps": rate(i)}))
                s, page = self.report()
                self.assertEqual([(x["code"], x["blind"], x["title"]) for x in s["limits"]], [("cpu_thread", True, name + " (probably)")])
                self.assertIn(name + " held the game back", page)
                self.assertIn("could only be read for part of the time" if "moment" in what else "can't be read here", s["limits"][0]["detail"])
                self.assertNotIn("One processor core full", page)
                self.setUp()
        self.feed(run(120, 0, gpu=62, g=lambda i: {"thread": 0.97, "fps": None if 60 <= i < 68 else 140 + random.uniform(-9, 9)}))
        s, page = self.report()
        self.assertEqual([(x["code"], "blind" in x, x["title"]) for x in s["limits"]], [("cpu_thread", False, "One processor core full")])
        self.assertNotIn(name, page)

    def test_not_a_game_leaves_no_report(self):
        self.feed(run(90, 0))
        self.t.discard = 4242
        self.feed(run(4, 90, game=False))
        self.assertEqual(os.listdir(self.dir), [])

    def test_folder_removed_or_disk_full(self):
        shutil.rmtree(self.dir)
        v = self.feed(run(90, 0))                                         # made anew
        self.assertEqual((v["mode"], self.t.problem), ("game", ""))

        class Full:
            def write(self, _):
                raise OSError(28, "No space left on device")

            def close(self):
                raise OSError(28, "No space left on device")
        self.t.file.close()
        self.t.file = Full()
        v = self.feed(run(40, 90, held={"swtherm": 1.0}, gpu_c=88, gpu_w=80.0))
        self.assertEqual(v["code"], "gpu_heat")                           # judging goes on
        self.assertIn("No space", self.t.problem)
        self.t.close()
        self.assertEqual(self.feed(run(1, 131, game=False))["mode"], "pre")
        self.assertEqual(len(session.sessions(self.dir)), 1)              # what was written before is kept

    def test_no_record_possible(self):
        blocked = os.path.join(self.dir, "file")
        open(blocked, "w").close()
        self.t.folder = blocked
        v = self.feed(run(40, 0))
        self.assertEqual(v["code"], "gpu_full")
        self.assertIn("can't be recorded", self.t.problem)
        self.t.close()
        self.assertIsNone(self.t.game)
        session.recover(blocked)                                          # and the same from the start
        t = session.Tracker(blocked)
        self.assertIn("can't be recorded in " + blocked, t.problem)
        for s in run(40, 0):
            v = t.add(s, FACTS)
        self.assertEqual(v["code"], "gpu_full")

    def test_next_game_starts_its_own_record(self):
        self.feed(run(90, 0) + run(90, 90, g={"pid": 7, "name": "Second"}))
        self.t.close()
        self.assertEqual([s["game"] for s in session.sessions(self.dir)], ["Second", "Test Game"])

    def test_summaries_are_read_again_only_when_changed(self):
        self.play()
        self.t.close()
        first, = session.sessions(self.dir)
        first["game"] = "changed by a caller"
        with mock.patch.object(session.json, "load", side_effect=AssertionError("read again")):
            again, = session.sessions(self.dir)
        self.assertEqual(again["game"], "Test Game")
        path = again["report"][:-5] + ".json"
        text, was = read(path), os.stat(path)
        with open(path + ".new", "w", encoding="utf-8") as f:
            f.write(text.replace("Test Game", "Best Game"))                     # same size and same time, but another file
        os.utime(path + ".new", ns=(was.st_atime_ns, was.st_mtime_ns))
        os.replace(path + ".new", path)
        self.assertEqual(session.sessions(self.dir)[0]["game"], "Best Game")
        with open(path, "w", encoding="utf-8") as f:
            f.write("{")
        self.assertEqual(session.sessions(self.dir), [])
        os.remove(path)
        self.assertEqual(session.sessions(self.dir), [])

    def test_recovers_after_a_crash(self):
        self.play()
        self.t.file.write('{"t": 12, "half')
        self.t.file.close()
        session.recover(self.dir)
        self.assertEqual(len(session.sessions(self.dir)), 1)

    def test_bytes_that_are_no_text_cost_no_report(self):
        """As a power cut can leave them at the end of a record."""
        self.play()
        self.t.file.close()
        with open(self.t.path, "ab") as f:
            f.write(b'\xff\xfe{"half')
        with open(self.t.path, "rb") as f:
            raw = f.read()
        session.recover(self.dir)
        s, = session.sessions(self.dir)
        self.assertEqual(sorted(os.path.splitext(f)[1] for f in os.listdir(self.dir)), [".gz", ".html", ".json"])
        with gzip.open(s["report"][:-5] + ".jsonl.gz") as f:
            self.assertEqual(f.read(), raw)                               # byte by byte what was written during the game

    def test_a_damaged_first_line_deletes_nothing(self):
        """The game's name and settings are in it, but all of its seconds come after it."""
        for seconds, kept in ((120, 1), (40, 0)):
            self.feed(run(seconds, 0))
            self.t._shut()
            with open(self.t.path, "rb") as f:
                raw = f.read()[40:]
            with open(self.t.path, "wb") as f:
                f.write(raw)
            self.t.game = None
            self.assertIsNone(session.finish(self.t.path))
            session.recover(self.dir)
            self.assertEqual(len(os.listdir(self.dir)), kept, seconds)    # one that would have been too short anyway is no loss
            if kept:
                with open(self.t.path, "rb") as f:
                    self.assertEqual(f.read(), raw)
                os.remove(self.t.path)

    def test_the_same_second_twice(self):
        """In autumn, the clock shows one hour twice."""
        for fps in (100, 50, 75):
            self.feed(run(90, 0, g={"fps": fps}) + run(4, 90, game=False))
        found = session.sessions(self.dir)
        self.assertEqual(sorted(s["fps"] for s in found), [50, 75, 100])
        self.assertEqual(sorted(os.path.basename(s["report"]).split("_", 2)[2] for s in found), ["Test-Game.html", "Test-Game_2.html", "Test-Game_3.html"])
        for s in found:
            os.remove(s["report"])
            os.remove(s["report"][:-5] + ".json")
        self.feed(run(5, 0))                                              # what is left of a report counts as well
        self.assertTrue(self.t.path.endswith("Test-Game_4.jsonl"), self.t.path)
        self.t.close()

    def test_damaged_files_stop_nothing(self):
        def put(name, text):
            with open(os.path.join(self.dir, name), "w", encoding="utf-8") as f:
                f.write(text)
        for i, text in enumerate(("null\n[]\n5\n", '{"head": 1}\n', '{"head": 1, "facts": [], "game": 5}\n{"t": 1}\n', '{"head": 1, "facts": {}}\n{"dt": 90}\n')):
            put("2026-01-0%d_000000_X.jsonl" % (i + 1), text)
        session.recover(self.dir)
        for i, text in enumerate(("{}", "[]", "null", '{"game": "Old"}', "{")):
            put("2026-02-0%d_000000_X.json" % (i + 1), text)
        self.assertEqual(session.sessions(self.dir), [])
        self.feed(run(120, 0))                          # what looks like one at first stopped the whole page
        good = self.only_report()
        for i, bad in enumerate(({"facts": 5}, {"start": "x"}, {"fps": "fast"}, {"limits": [{}]}, {"also": 5}, {"game": None})):
            put("2026-03-0%d_000000_X.json" % (i + 1), json.dumps(dict(good, **bad)))
        self.assertEqual(session.sessions(self.dir), [])
        put("2026-03-09_000000_X.json", json.dumps(good))
        self.assertEqual(len(session.sessions(self.dir)), 1)

    def test_half_a_character_in_a_name_loses_no_report(self):
        """Windows allows it in names of files, and a text file doesn't."""
        ss = run(120, g=lambda i: {"name": "Half\ud83d", "exe": "half\ud83d.exe"})
        self.feed(ss)
        self.assertTrue(self.t.close())
        self.assertEqual([os.path.getsize(os.path.join(self.dir, n)) > 0 for n in os.listdir(self.dir)], [True] * 3)
        self.assertEqual(len(session.sessions(self.dir)), 1)

    def test_endless_brackets_stop_nothing(self):
        """Python gives up on them with an error of its own kind."""
        deep = "[" * 100000 + "]" * 100000
        for name in ("2026-01-01_000000_X.jsonl", "2026-01-02_000000_X.json", "config.json"):
            with open(os.path.join(self.dir, name), "w", encoding="utf-8") as f:
                f.write(deep)
        session.recover(self.dir)
        self.assertEqual(session.sessions(self.dir), [])
        self.assertEqual(ui.Config(os.path.join(self.dir, "config.json")).d["theme"], "windows")
        g = ghelper.GHelper()
        g.path = os.path.join(self.dir, "config.json")
        g._load()
        self.assertEqual(g.d, {})

    def test_without_a_folder_nothing_is_recorded(self):
        t, here = session.Tracker(), sorted(os.listdir("."))
        for s in run(10, 0, game=False) + run(90, 10) + run(5, 100, game=False):
            v = t.add(s, FACTS)
            if s["game"]:
                seen = v["code"], v["played"]
        self.assertEqual(seen, ("gpu_full", 89.0))
        self.assertEqual((t.problem, t.finished, t.game, v["mode"], sorted(os.listdir("."))), ("", None, None, "pre", here))

    def test_a_name_cannot_break_the_page(self):
        self.feed(run(90, 0, g={"name": '</script><b>x"'}))
        self.t.close()
        page = read(session.sessions(self.dir)[0]["report"])
        self.assertNotIn("<b>x", page)

    def test_idle_snapshot_and_last_active_on_away(self):
        v_pre = self.feed(run(5, 0, game=False))
        self.assertEqual(len(v_pre["idle_recent"]), 5)
        v_play = self.feed(run(60, 5, gpu=98, g={"fps": 110}))
        self.assertIsNotNone(v_play["last_active"])
        self.assertEqual(v_play["last_active"]["code"], "gpu_full")
        v_away = self.feed(run(5, 65, g={"fg": False}))
        self.assertEqual(v_away["code"], "away")
        self.assertEqual(v_away["last_active"]["code"], "gpu_full")
        self.t.close()

    def test_short_capped_cutscene_is_not_a_drop(self):
        ss = run(90, 0, gpu=98, g={"fps": 120}) + run(10, 90, gpu=60, g={"fps": 60, "thread": 0.7}) + run(30, 100, gpu=98, g={"fps": 120})
        self.feed(ss)
        self.t.close()
        s, = session.sessions(self.dir)
        self.assertEqual(s["dips"], [])

    def test_a_short_real_drop_is_not_taken_for_a_menu(self):
        """Few seconds are flat by chance; only a well-known rate with nothing else full may count as a cap."""
        for n, fps, more in ((3, 60, {}), (6, 53, {}), (8, 60, {"cpu": 95.0}), (8, 60, {"thread": 0.97})):
            with self.subTest(seconds=n, fps=fps, **more):
                slow = [sample(90 + i, gpu=60, cpu=more.get("cpu", 40.0), g={"fps": fps + (-0.4, 0.3, 0.1)[i % 3], "thread": more.get("thread", 0.7)}) for i in range(n)]
                ss = [dict(s, code="gpu_full", conf="high", also=[], facts=FACTS)
                      for s in run(90, 0, gpu=98, g={"fps": 140}) + slow + run(60, 90 + n, gpu=98, g={"fps": 140})]
                x = session.summarize({"game": "G", "exe": "g.exe", "start": 0, "pre": None, "facts": FACTS}, ss)
                self.assertEqual([d["seconds"] for d in x["dips"]], [n])

    def test_a_drop_to_half_the_rate_with_the_card_busy_is_a_drop(self):
        """V-Sync halves the rate when the card can't keep up: just as flat as a cutscene, but not idle."""
        def dips(slow):
            ss = [dict(s, code="gpu_full", conf="high", also=[], facts=FACTS)
                  for s in run(90, 0, gpu=96, g={"fps": 120, "thread": .6}) + slow + run(60, 90 + len(slow), gpu=96, g={"fps": 120, "thread": .6})]
            return [d["seconds"] for d in session.summarize({"game": "G", "exe": "g.exe", "start": 0, "pre": None, "facts": FACTS}, ss)["dips"]]
        for gpu, thread in ((92, .7), (60, .85)):
            self.assertEqual(dips(run(8, 90, gpu=gpu, g={"fps": 60, "thread": thread})), [8], (gpu, thread))
        calm = lambda *fps: [sample(90 + i, gpu=45, g={"fps": v, "thread": .5}) for i, v in enumerate(fps)]
        self.assertEqual(dips(calm(60, 60, 60, 30, 30)), [5])                  # far slower than the rate it seems to be capped at
        self.assertEqual(dips(calm(70, 60, 60, 60, 66)), [])                   # into a menu and out of it

    def test_a_game_far_faster_than_the_screen(self):
        """At 1,300 fps on a 360 Hz screen, a real report said to lower the shadows."""
        fast = lambda fps, n, start, **kw: run(n, start, boost=0, cpu_top=2700, **dict(dict(gpu=33, g=lambda i: {"fps": fps + random.uniform(-90, 90), "thread": 0.86}), **kw))
        v = self.feed(fast(1400, 200, 0))
        self.assertEqual((v["code"], v["conf"], v["main"]["level"], v["also"]), ("cpu_thread", "medium", "ok", []))
        self.assertNotIn("probable", ui.App.said(None, v))                      # only the core is, not that there are more than enough frames
        self.feed(fast(1040, 60, 200, gpu=75, gpu_w=127.0, g=lambda i: {"fps": 1040 + random.uniform(-90, 90), "thread": 0.6}))
        s, page = self.report()
        self.assertEqual([x["code"] for x in s["limits"]][:2], ["cpu_thread", "gpu_power"])
        self.assertEqual({x["level"] for x in s["limits"]}, {"ok"})
        self.assertEqual(s["also"], [])
        self.assertIn(rules.ABOVE[1], page)
        self.assertNotIn("shadows", page)
        self.assertEqual([page.count(words) for words in ("far more frames than your screen can show", "Nothing needs changing", "If Frame Generation is on")], [1, 1, 1])
        self.assertIn("only 75% busy", page)
        self.assertIn("100% of the", page)                                      # both limits were far above what the screen shows
        self.assertNotIn(", probably", page)

    def test_boost_is_not_blamed_for_the_slowest_part_of_a_fast_game(self):
        """As in a real game: at a cap of 240 fps first, then without one, and for a while at 620 fps."""
        part = lambda fps, n, start, by=0.07: run(n, start, boost=0, cpu_top=2700, gpu=30, g=lambda i: {"fps": fps * random.uniform(1 - by, 1 + by), "thread": 0.93})
        self.feed(part(240, 110, 0, 0.002) + part(620, 60, 110) + part(1500, 240, 170))
        s, page = self.report()
        self.assertEqual(sorted(x["code"] for x in s["limits"]), ["cap", "cpu_thread"])
        self.assertEqual(s["also"], [])
        self.assertNotIn("CPU Boost", page)
        self.assertNotIn("Processor boost was off for", page)

    def test_an_older_record_of_a_very_fast_game(self):
        """It has a switched-off boost in each second, which isn't in the way at that speed."""
        ss = [dict(s, code="cpu_thread", conf="medium", also=["boost_off", "bg_cpu"], facts=FACTS) for s in
              run(200, 0, gpu=33, boost=0, cpu_top=2700, apps=[app("HandBrake", cpu=3)], g={"fps": 1300, "thread": 0.88})]
        says = lambda ss: [x["code"] for x in session.summarize({"game": "G", "exe": "G.exe", "start": 0, "facts": FACTS, "pre": None}, ss)["also"]]
        self.assertEqual(says(ss), ["bg_cpu"])
        self.assertEqual(sorted(says([dict(s, game=dict(s["game"], fps=300)) for s in ss])), ["bg_cpu", "boost_off"])

    def test_bars_and_text_are_of_the_same_mode(self):
        made = lambda n, start, **kw: [dict(s, code="gpu_power", conf="high", also=[], facts=FACTS) for s in run(n, start, **kw)]
        ss = made(80, 0, mode="Turbo", gpu_w=128.0, gpu_lim=130.0) + made(60, 80, mode="Silent", gpu_w=59.0, gpu_lim=60.0)
        x, = session.summarize({"game": "G", "exe": "g.exe", "start": 0, "pre": None, "facts": FACTS}, ss)["limits"]
        self.assertIn("128 W of the 130 W", x["detail"])
        self.assertEqual(next(r["value"] for r in x["room"] if r["name"] == "Card power"), "128 of 130 W")


if __name__ == "__main__":
    unittest.main()
