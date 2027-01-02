"""The part of a report called "Compared with last time"."""
import copy, json, os, random, re, shutil, tempfile, unittest
from unittest import mock
from tests.fake import FACTS, run
from app import report, session, since

G_HELPER = [{"n": 0, "base": 0, "name": "Balanced", "cpu_w": 45, "cpu_burst_w": 60, "gpu_w": 110.0, "gpu_c": 87, "gpu_mhz": None, "boost": 0, "power_mode": "Balanced"},
            {"n": 1, "base": 1, "name": "Turbo", "cpu_w": None, "cpu_burst_w": None, "gpu_w": 130.0, "gpu_c": 87, "gpu_mhz": None, "boost": 2, "power_mode": "Balanced"}]
MEMORY = {"sticks": 2, "slots": 2, "gb": 32.0, "soldered": False, "alone": False}
DAY = 86400


def scenes(*fps):
    """A frame rate that stays near each of these for a minute."""
    return lambda i: {"fps": fps[i // 60 % len(fps)] + random.uniform(-4, 4)}


class LastTime(unittest.TestCase):
    def setUp(self):
        random.seed(3)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.day, self.missed = 0, []
        p = mock.patch.object(session, "_passed_over", self.missed.append)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):                                 # a mistake in the comparison would only make it disappear
        self.assertEqual(self.missed, [])

    def game(self, *fps, seconds=420, facts=None, name="Test Game", exe="Game.exe", **kw):
        """Plays one game, a day after the one before, and returns the path of its report."""
        self.day += 1
        facts = dict(FACTS, gpu_driver="595.10", **facts or {}) if "gpu_driver" not in (facts or {}) else dict(FACTS, **facts)
        ss = [dict(s, code=kw.get("code", "cpu_thread"), conf="high", also=[]) for s in run(seconds, self.day * DAY, g=scenes(*fps), **{k: v for k, v in kw.items() if k != "code"})]
        path = os.path.join(self.dir, "2026-09-%02d_200000_X.jsonl" % self.day)
        with open(path, "w", encoding="utf-8") as f:
            for d in [{"head": 1, "game": name, "exe": exe, "start": ss[0]["t"], "facts": facts, "pre": None}] + ss:
                f.write(json.dumps(d) + "\n")
        return session.finish(path)

    def said(self, path):
        """(the sentences, {row: (last time, this time)}) of a report, or None without the comparison."""
        with open(path, encoding="utf-8") as f:
            page = f.read()
        part = re.search(r'<div class="last">.*?</div><p class="note">', page, re.S)
        if not part:
            return None
        text = lambda x: re.sub(r"<[^>]*>", "", x).replace("&#x27;", "'")
        return (text(re.search(r"</h3><p>(.*?)</p>", part[0], re.S)[1]),
                {text(r[0]): (text(r[1]), text(r[2])) for r in re.findall(r'<th scope="row">(.*?)<td>(.*?)<td>(.*?)(?=<tr>|</tbody>)', part[0], re.S)})

    def test_the_first_game_has_nothing_to_compare(self):
        self.assertIsNone(self.said(self.game(150, 160, 170)))

    def test_one_change_is_named(self):
        self.game(100, 140, 180, boost=0, cpu_top=2800)
        say, rows = self.said(self.game(110, 150, 190, boost=2, cpu_top=4800))
        self.assertTrue(say.startswith("One thing was different: processor boost was off last time and on this time."), say)
        self.assertEqual(rows["Processor boost"], ("Off", "On"))
        self.assertEqual(rows["Fastest core"], ("2.8 GHz", "4.8 GHz"))

    def test_the_games_own_ups_and_downs_are_no_difference(self):
        self.game(100, 140, 180, boost=0)
        say, rows = self.said(self.game(120, 165, 200, boost=2))
        self.assertIn("no clear difference, as it moved between 100 and 180 within last time's game alone", say)
        self.assertRegex(rows["Usual frame rate"][0], r"^1\d\d fps, mostly 100 to 180$")

    def test_a_clear_difference_is_not_credited_to_the_setting(self):
        self.game(100, 105, 110, boost=0)
        say, _ = self.said(self.game(160, 165, 170, boost=2))
        self.assertRegex(say, r"The usual frame rate was higher, with 16\d fps now and 10\d last time\. That's more than it moved within either game, but another map")
        say, _ = self.said(self.game(100, 105, 110, boost=2))
        self.assertTrue(say.startswith("Headroom saw nothing that was set differently. The usual frame rate was lower"), say)
        self.assertIn("likely another map or scene, or a change in the game's own settings", say)

    def test_a_cap_shows_nothing(self):
        self.game(100, 140, 180, boost=0)
        self.game(120, code="cap", boost=2)
        self.assertIn("held at a cap this time, so it can't show whether that helped", self.said(self.path(2))[0])
        self.assertIn("held at a cap both times, so it can't show a difference", self.said(self.game(120, code="cap", boost=2))[0])

    def test_a_cap_that_does_not_always_show(self):
        """As in a real game of Overwatch: 120 fps all along, but only half of the seconds are surely capped."""
        self.game(100, 140, 180)
        even, real = lambda *a: lambda i: {"fps": 120 + i % 3 / 2}, session.load

        def load(path):
            head, ss = real(path)
            for i, s in enumerate(ss):
                s["code"] = "cap" if "09-02" in path and i % 5 < 2 else "cpu_thread"
            return head, ss
        with mock.patch(__name__ + ".scenes", even), mock.patch.object(session, "load", load):
            say, _ = self.said(self.game(120))
        self.assertIn("held at a cap this time", say)
        with mock.patch(__name__ + ".scenes", even):    # as even, but nothing speaks of a cap
            self.assertNotIn("cap", self.said(self.game(120))[0].replace("cap last time", ""))

    def path(self, day):
        return os.path.join(self.dir, "2026-09-%02d_200000_X.html" % day)

    def test_a_mode_brings_its_own_settings(self):
        facts = {"ghelper": G_HELPER}
        self.game(100, 140, 180, mode="Balanced", boost=0, facts=facts)
        say, rows = self.said(self.game(110, 150, 190, mode="Turbo", boost=2, facts=dict(facts, power_mode="Best performance")))
        self.assertIn("One thing was different: G-Helper was in Balanced last time and Turbo this time. Each mode has its own", say)
        self.assertEqual((rows["G-Helper mode"], rows["Processor boost"]), (("Balanced", "Turbo"), ("Off", "On")))
        self.assertNotIn("Windows power mode", rows)

    def test_a_mode_whose_settings_were_changed(self):
        new = copy.deepcopy(G_HELPER)
        new[0].update(cpu_w=65, gpu_mhz=1800)
        self.game(100, 140, 180, mode="Balanced", facts={"ghelper": G_HELPER})
        say, rows = self.said(self.game(110, 150, 190, mode="Balanced", facts={"ghelper": new}))
        self.assertIn("2 things were different, so it's hard to tell", say)
        self.assertEqual((rows["Processor limit in Balanced"], rows["Card clock limit in Balanced"]), (("45 W", "65 W"), ("Not set", "1800 MHz")))

    def test_a_mode_split_over_one_game(self):
        half = lambda i: "Turbo" if i < 210 else "Balanced"
        self.game(100, 140, 180, mode="Balanced", boost=0)
        _, rows = self.said(self.game(100, 140, 180, mode=half, boost=lambda i: 2 if i < 210 else 0))
        self.assertEqual(rows["G-Helper mode"], ("Balanced", "Turbo 50%, Balanced 50%"))
        self.assertEqual(rows["Processor boost"], ("Off", "On for 50%"))

    def test_a_fifth_of_a_game_in_another_mode(self):
        """As in two real games of Overwatch, which were said to have been played with the same settings."""
        part = lambda n: dict(mode=lambda i: "Turbo" if i < n else "Balanced", boost=lambda i: 2 if i < n else 0, facts={"ghelper": G_HELPER})
        self.game(100, 140, 180, **part(90))
        say, rows = self.said(self.game(100, 140, 180, **part(0)))
        self.assertRegex(say, r"^One thing was different: G-Helper was in Balanced for 7\d% and Turbo for 2\d% last time and Balanced this time\. Each mode has")
        self.assertRegex(" to ".join(rows["G-Helper mode"]), r"^Balanced 7\d%, Turbo 2\d% to Balanced$")
        self.assertRegex(" to ".join(rows["Processor boost"]), r"^On for 2\d% to Off$")
        say, rows = self.said(self.game(100, 140, 180, **part(20)))             # a short look at another mode is no difference
        self.assertTrue(say.startswith("Headroom saw nothing"), say)
        self.assertNotIn("G-Helper mode", rows)

    def test_more_changed_than_the_mode(self):
        """Some time in another mode must not hide what was changed in the usual one."""
        new = copy.deepcopy(G_HELPER)
        new[0].update(cpu_w=65, boost=2)
        self.game(100, 140, 180, mode=lambda i: "Turbo" if i < 90 else "Balanced", boost=lambda i: 2 if i < 90 else 0, facts={"ghelper": G_HELPER, "power_mode": "Balanced"})
        say, rows = self.said(self.game(100, 140, 180, mode="Balanced", boost=2, facts={"ghelper": new, "power_mode": "Best performance"}))
        self.assertTrue(say.startswith("4 things were different"), say)
        self.assertEqual(rows["Processor limit in Balanced"], ("45 W", "65 W"))
        self.assertEqual((rows["Processor boost"][1], rows["Windows power mode"][1]), ("On", "Best performance"))

    def test_windows_and_the_laptop(self):
        self.game(100, 140, 180, facts={"gpu_driver": "595.10"})
        say, rows = self.said(self.game(100, 140, 180, ac=False, facts={
            "gpu_driver": "596.20", "refresh": (1920, 1080, 240, 360), "power_mode": "Best performance", "memory_integrity": False, "background_recording": True}))
        self.assertTrue(say.startswith("6 things were different"), say)
        self.assertEqual(rows["Screen"], ("2560 × 1440 at 360 Hz", "1920 × 1080 at 240 Hz"))
        self.assertEqual((rows["Power"], rows["Memory integrity"], rows["Graphics driver"]), (("Plugged in", "On battery"), ("On", "Off"), ("595.10", "596.20")))

    def test_what_is_unknown_is_no_change(self):
        self.game(100, 140, 180, boost=None, mode=None, ac=None, facts={"gpu_driver": "", "refresh": None, "ghelper": None, "power_mode": None})
        say, _ = self.said(self.game(100, 140, 180, boost=2, mode="Turbo", facts={"ghelper": G_HELPER}))
        self.assertTrue(say.startswith("Headroom saw nothing that was set differently."), say)

    def test_only_the_same_game_that_lasted(self):
        self.game(100, 140, 180, boost=0)                                       # the one to find
        self.game(100, 140, 180, seconds=120, boost=2)                          # too short
        self.game(300, 310, 320, boost=2, name="Other Game", exe="Other.exe")
        self.game(300, 310, 320, boost=2, name="Other Game", exe="Game.exe")    # many games call their program the same
        _, rows = self.said(self.game(100, 140, 180, boost=2))
        self.assertEqual(rows["Processor boost"], ("Off", "On"))

    def test_too_short_or_without_a_frame_rate(self):
        self.game(100, 140, 180)
        self.assertIsNone(self.said(self.game(100, 140, 180, seconds=200)))
        ss = [dict(s, code="gpu_full", conf="high", also=[], facts=FACTS) for s in run(400, g={"fps": None})]
        self.assertIsNone(session.moved(ss))

    def test_games_saved_by_an_older_headroom(self):
        first = self.game(100, 140, 180, boost=0)
        with open(first[:-5] + ".json", encoding="utf-8") as f:
            old = json.load(f)
        for k in ("fps_range", "boost", "battery", "cpu_top", "play", "capped"):
            del old[k]
        with open(first[:-5] + ".json", "w", encoding="utf-8") as f:
            json.dump(old, f)
        second = self.game(100, 140, 180, boost=2)
        self.assertEqual(self.said(second)[1]["Processor boost"], ("Off", "On"))
        with open(second, "w", encoding="utf-8") as f:
            f.write("a report by an older Headroom")
        session.current(next(s for s in session.sessions(self.dir) if s["report"] == second))
        self.assertEqual(self.said(second)[1]["Processor boost"], ("Off", "On"))
        with open(second, encoding="utf-8") as f:
            self.assertIn(report.MARK, f.read(600))

    def test_a_damaged_earlier_game_costs_nothing(self):
        first = self.game(100, 140, 180)
        with open(first[:-5] + ".json", encoding="utf-8") as f:
            good = json.load(f)
        for bad in (dict(good, facts=5), dict(good, start="x"), dict(good, fps_range=[1]), dict(good, modes=[{}]), dict(good, limits=[{}])):
            with open(first[:-5] + ".json", "w", encoding="utf-8") as f:
                json.dump(bad, f)
            self.assertTrue(os.path.exists(self.game(100, 140, 180, seconds=330, exe="Game.exe")))
            self.day -= 1
        self.assertEqual(len(self.missed), 2)           # the others aren't taken for a game's summary in the first place
        self.missed.clear()

    def test_damage_of_every_kind_leaves_this_report_whole(self):
        first = self.game(100, 140, 180)
        with open(first[:-5] + ".json", encoding="utf-8") as f:
            good = json.load(f)
        with open(first[:-5] + ".jsonl.gz", "rb") as f:
            record = bytearray(f.read())
        record[40:400] = bytes([255]) * 360
        old = {k: v for k, v in good.items() if k != "play"}                    # read from its record, which is damaged
        for bad in (dict(good, fps=float("inf")), old):
            with open(first[:-5] + ".json", "w", encoding="utf-8") as f:
                json.dump(bad, f)
            with open(first[:-5] + ".jsonl.gz", "wb") as f:
                f.write(record)
            self.assertGreater(os.path.getsize(self.game(100, 140, 180)), 10000)
            self.assertTrue(os.path.exists(self.path(self.day)[:-5] + ".json"))
            os.remove(self.path(self.day)[:-5] + ".json")
        self.assertEqual([type(e) for e in self.missed], [OverflowError])
        self.missed.clear()

    def test_a_damaged_game_does_not_hide_the_one_before_it(self):
        self.game(100, 140, 180, boost=0)
        with open(self.game(100, 140, 180)[:-5] + ".json", encoding="utf-8") as f:
            good = json.load(f)
        for bad in (dict(good, start="x"), dict(good, start=float("nan")), dict(good, facts=5), dict(good, fps=float("inf"))):
            with open(self.path(2)[:-5] + ".json", "w", encoding="utf-8") as f:
                json.dump(bad, f)
            self.assertEqual(self.said(self.game(100, 140, 180, boost=2))[1]["Processor boost"], ("Off", "On"))
            self.day -= 1
        self.missed.clear()

    def older(self, path, **change):
        """Turns a saved game into one that a Headroom before 0.1.3 wrote."""
        with open(path[:-5] + ".json", encoding="utf-8") as f:
            old = {k: v for k, v in json.load(f).items() if k not in ("fps_range", "boost", "battery", "cpu_top", "play", "capped")}
        with open(path[:-5] + ".json", "w", encoding="utf-8") as f:
            json.dump(dict(old, **change), f)

    def test_a_record_in_use_is_read_next_time(self):
        self.older(self.game(100, 140, 180, boost=0))
        real, locked = session.load, []

        def load(path):
            if path.endswith(".gz") and not locked:
                locked.append(path)
                raise PermissionError(13, "in use")
            return real(path)
        with mock.patch.object(session, "load", load):
            self.assertIsNone(self.said(self.game(100, 140, 180, boost=0)))
            os.remove(self.path(2)[:-5] + ".json")
            self.assertEqual(self.said(self.game(100, 140, 180, boost=2))[1]["Processor boost"], ("Off", "On"))

    def test_a_record_of_another_game(self):
        self.older(self.game(100, 140, 180, name="Other Game", exe="Other.exe"), game="Test Game", exe="Game.exe")
        self.assertIsNone(self.said(self.game(100, 140, 180)))

    def test_a_damaged_record_keeps_its_old_report(self):
        path = self.game(100, 140, 180)
        with open(path, "w", encoding="utf-8") as f:
            f.write("a report by an older Headroom")
        with session.gzip.open(path[:-5] + ".jsonl.gz", "rt", encoding="utf-8") as f:
            lines = [json.loads(x) for x in f]
        for d in lines[50:]:
            d.update(cpu_w=float("inf"), gpu_w=float("inf"))
        with session.gzip.open(path[:-5] + ".jsonl.gz", "wt", encoding="utf-8") as f:
            f.write("\n".join(map(json.dumps, lines)))
        self.assertEqual(session.current(next(s for s in session.sessions(self.dir))), path)

    def test_an_empty_record_changes_nothing(self):
        """Without a single second in it, it says nothing about the game, so its summary stays as it is."""
        path = self.game(100, 140, 180)
        self.older(path)
        with session.gzip.open(path[:-5] + ".jsonl.gz", "rb") as f:
            head = f.readline()
        with session.gzip.open(path[:-5] + ".jsonl.gz", "wb") as f:
            f.write(head)
        listed = lambda: next({k: s[k] for k in ("fps", "seconds", "limits")} for s in session.sessions(self.dir) if s["report"] == path)
        was = listed()
        self.assertTrue(was["fps"] and was["limits"])
        self.assertIsNone(self.said(self.game(100, 140, 180)))
        self.assertEqual(listed(), was)

    def test_a_small_difference_is_none(self):
        self.game(119, 120, 121)
        self.assertRegex(self.said(self.game(122.5, 123, 124))[0], r"about the same, with 12\d fps now and 1[12]\d last time")

    def test_one_odd_minute_hides_nothing(self):
        odd = [dict(s, code="gpu_full", conf="high", also=[], facts=FACTS) for s in run(480, g=lambda i: {"fps": 180.0 if i < 60 else 101.0})]
        self.assertEqual(session.moved(odd), [101.0, 101.0])
        spread = [dict(s, code="gpu_full", conf="high", also=[], facts=FACTS) for s in run(420, g=lambda i: {"fps": 100.0 + 10 * (i // 60)})]
        self.assertEqual(session.moved(spread), [100.0, 160.0])                 # none of these minutes is odd

    def test_the_usual_rate_lies_within_its_range(self):
        ss = [dict(s, code="gpu_full", conf="high", also=[], facts=FACTS) for s in run(600, g=lambda i: {"fps": 80.0 if i % 60 < 31 and i < 540 else 140.0})]
        low, high = session.moved(ss)
        self.assertTrue(low <= session.rules.median([s["game"]["fps"] for s in ss]) <= high)

    def test_a_real_difference_at_a_low_frame_rate(self):
        steady = lambda fps: mock.patch(__name__ + ".scenes", lambda *a: lambda i: {"fps": fps + i % 2 / 10})
        with steady(10.0):
            self.game(10)
        with steady(12.6):
            say, _ = self.said(self.game(13))
        self.assertIn("The usual frame rate was higher, with 13 fps now and 10 last time", say)

    def test_every_other_thing_that_can_change(self):
        """Each of these has a line of its own, which no other test reaches."""
        mode = lambda **kw: {"ghelper": [dict(G_HELPER[0], **kw)]}
        for was, now, row, said in (
                ({"memory": dict(MEMORY, sticks=1, gb=16.0, alone=True)}, {"memory": MEMORY}, "Memory", ("16 GB in 1 slot", "32 GB in 2 slots")),
                ({"display_card": "Iris Xe"}, {"display_card": "RTX"}, "Screen driven by", ("Iris Xe", "RTX")),
                (mode(gpu_c=None), mode(gpu_c=75), "Card heat limit in Balanced", ("Not set", "75 °C")),
                (mode(gpu_c=80), mode(gpu_c=87), "Card heat limit in Balanced", ("80 °C", "Not set")),
                (mode(gpu_w=110.0), mode(gpu_w=80.0), "Card limit in Balanced", ("110 W", "80 W")),
                (mode(), mode(cpu_burst_w=80), "Processor burst limit in Balanced", ("60 W", "80 W"))):
            self.game(100, 140, 180, mode="Balanced", facts=was)
            say, rows = self.said(self.game(100, 140, 180, mode="Balanced", facts=now))
            self.assertEqual(rows.get(row), said)
            self.assertTrue(say.startswith("One thing was different"), say)

    def test_the_highest_heat_limit_is_none(self):
        facts = lambda c: {"ghelper": [dict(G_HELPER[0], gpu_c=c)]}
        self.game(100, 140, 180, mode="Balanced", facts=facts(87))
        self.assertTrue(self.said(self.game(100, 140, 180, mode="Balanced", facts=facts(None)))[0].startswith("Headroom saw nothing"))

    def test_g_helper_closed_for_part_of_a_game(self):
        facts = {"ghelper": G_HELPER}
        self.game(100, 140, 180, mode="Balanced", facts=facts)
        say, rows = self.said(self.game(100, 140, 180, seconds=400, mode=lambda i: "Balanced" if i < 305 else None, facts=facts))
        self.assertNotIn("G-Helper mode", rows)
        self.assertTrue(say.startswith("Headroom saw nothing"), say)

    def test_g_helper_closed_for_most_of_a_game(self):
        facts = {"ghelper": G_HELPER}
        self.game(100, 140, 180, mode="Balanced", facts=facts)
        say, rows = self.said(self.game(100, 140, 180, mode=lambda i: "Turbo" if i < 80 else None, facts=facts))
        self.assertNotIn("G-Helper mode", rows)
        self.assertTrue(say.startswith("Headroom saw nothing"), say)

    def test_a_mode_with_a_new_name_is_the_same_mode(self):
        named = lambda name: {"ghelper": [dict(G_HELPER[0], name=name)]}
        self.game(100, 140, 180, mode="Gaming", facts=named("Gaming"))
        say, rows = self.said(self.game(100, 140, 180, mode="Fast", facts=named("Fast")))
        self.assertNotIn("G-Helper mode", rows)
        self.assertTrue(say.startswith("Headroom saw nothing"), say)

    def test_part_of_a_game_on_battery(self):
        self.game(100, 140, 180)
        say, rows = self.said(self.game(100, 140, 180, ac=lambda i: i >= 200))
        self.assertRegex(say, r"the laptop was plugged in last time and on battery for 4\d% this time")
        self.assertRegex(rows["Power"][1], r"^On battery for 4\d%$")

    def test_the_clock_was_set_back(self):
        self.game(100, 140, 180, boost=0)
        late = self.game(100, 140, 180, boost=2)                                # played last, but its file sorts first
        for end in (".json", ".jsonl.gz", ".html"):
            os.replace(late[:-5] + end, os.path.join(self.dir, "2026-08-01_200000_X" + end))
        self.assertNotIn("Processor boost", self.said(self.game(100, 140, 180, boost=2))[1])

    def test_a_program_named_like_any_other(self):
        self.game(100, 140, 180, name="Game")
        self.assertIsNone(self.said(self.game(100, 140, 180, name="Game")))

    def test_names_are_only_text(self):
        bad = [dict(G_HELPER[0], name="<b>x</b>")]
        self.game(100, 140, 180, mode="Balanced", facts={"ghelper": G_HELPER})
        with open(self.game(100, 140, 180, mode="<b>x</b>", facts={"ghelper": bad}), encoding="utf-8") as f:
            page = f.read()
        self.assertNotIn("<b>x</b>", page)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", page)


if __name__ == "__main__":
    unittest.main()
