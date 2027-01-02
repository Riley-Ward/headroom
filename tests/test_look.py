"""What the window and the report show: made-up samples in, texts and pictures out."""
import ctypes as C
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

from app import games, ink, look, report, rules, session, ui, winapi
from tests.fake import FACTS, run
from tests.test_ghelper import MODES

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class Room(unittest.TestCase):
    def rows(self, **kw):
        return {r["name"]: r for r in rules.room(run(10, **kw))}

    def test_only_the_full_part_stands_out(self):
        r = self.rows(gpu=55, gpu_w=70.0, gpu_c=66, cpu=40.0, g={"thread": 0.96})
        self.assertEqual([n for n, x in r.items() if x["full"]], ["One processor core"])
        self.assertEqual((r["One processor core"]["part"], r["One processor core"]["value"]), ("cpu", "96%"))
        self.assertEqual(r["Card power"]["value"], "70 of 130 W")
        self.assertAlmostEqual(r["Card power"]["used"], 70 / 130, places=2)

    def test_what_cannot_be_read_is_left_out(self):
        r = self.rows(gpu=None, gpu_w=None, gpu_lim=None, gpu_c=None, vram=None, vram_total=None, cpu_lim=65, cpu_w=64.0)
        self.assertEqual(list(r), ["One processor core", "All processor cores", "Processor power", "Memory"])
        self.assertTrue(r["Processor power"]["full"])
        self.assertEqual(rules.room([]), [])

    def test_every_limit_has_a_sentence(self):
        for code in ("cpu_thread", "gpu_power", "cap", "waiting", "battery", "vram"):
            self.assertIn(code, rules.SAY)
            self.assertIn(rules.part(code), ("cpu", "gpu", ""))


class Report(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def play(self, *parts, facts=FACTS):
        t = session.Tracker(self.dir)
        for part in parts:
            for s in part:
                t.add(s, facts)
        t.close()
        s, = session.sessions(self.dir)
        return s, read(s["report"])

    def blob(self, page):
        return json.loads(re.search(r'id="blob">(.*?)</script>', page, re.S)[1].replace("<\\/", "</"))

    def test_tabs_and_their_parts_agree(self):
        s, page = self.play(run(20, -20, game=False), run(90, 0, mode="Balanced"), run(60, 90, mode="Turbo"), facts=dict(FACTS, ghelper=MODES))
        tabs = re.findall(r'<a href="#(\w+)"', page)
        self.assertEqual(tabs, ["overview", "timeline", "modes", "before", "data"])
        self.assertEqual(tabs, re.findall(r'<section id="tab-(\w+)"', page))
        self.assertEqual(self.blob(page)["modes"], [[0, "Balanced"], [90, "Turbo"]])

    def test_no_check_no_tab(self):
        s, page = self.play(run(90, 0))
        self.assertEqual(re.findall(r'<a href="#(\w+)"', page), ["overview", "timeline", "data"])
        self.assertIn("There is no check from before this game", page)

    def test_a_drop_says_the_same_everywhere(self):
        """The row, the marker and the band: the same moment, the same cause, and only what was new at the time."""
        fps = lambda i: {"fps": 40 - (i - 100) if 100 <= i < 110 else 110, "thread": 0.99 if 100 <= i < 110 else 0.5}
        s, page = self.play(run(160, 0, g=fps, boost=0, gpu=lambda i: 40 if 100 <= i < 110 else 98, refresh=None))
        d, = s["dips"]
        self.assertEqual((d["seconds"], d["fps"], d["low"] - d["t"]), (10, 31, 9))
        self.assertEqual(d["code"], "cpu_thread")
        self.assertNotIn("boost_off", [c for c in d["also"] if c in rules.contributors(run(20, 0, boost=0), FACTS, {}, "gpu")])
        blob = self.blob(page)
        (at, fps, code, start), = blob["drops"]
        self.assertEqual((at, blob["points"][at][1], blob["points"][at][9]), (109, fps, code))
        self.assertEqual(blob["points"][start][9], code)

    def test_a_drop_is_marked_where_it_is(self):
        """Seconds aren't always whole ones, and a point of a long game covers several."""
        for length, at, late in ((200, 100, 0), (200, 100, .3), (200, 100, .5), (200, 100, .6), (200, 100, .97), (1000, 100, 0), (1000, 100, .6), (1000, 101, .6)):
            ss = run(length, 0, g=lambda i: {"fps": {at: 30, at + 1: 31}.get(i, 110)})
            ss[20]["dt"] += late
            s, page = self.play(ss)
            blob = self.blob(page)
            (k, fps, code, start), = blob["drops"]
            self.assertEqual((k, blob["points"][k][1], fps), (at // blob["every"], 30, 30), (length, at, late))
            self.assertEqual(re.search(r'<tr data-n="0"><td>([\d:]+)', page)[1], report.clock(start))       # the table and the chart tell the same time
            if length == 200:
                self.assertEqual(start, blob["points"][k][0])
            shutil.rmtree(self.dir)
            os.mkdir(self.dir)

    def test_a_moment_elsewhere_changes_no_numbers(self):
        """A point of a long game can be half of the game and half of the desktop."""
        away = lambda i: i % 2 or i >= 900
        s, page = self.play(run(1000, 0, gpu=lambda i: 5 if away(i) else 98, gpu_w=lambda i: 15.0 if away(i) else 125.0,
                                g=lambda i: {"fg": False, "covers": False, "fps": 1} if away(i) else {"fps": 100}))
        blob = self.blob(page)
        self.assertEqual(blob["every"], 2)
        self.assertEqual({tuple(p[1:4]) for p in blob["points"][50:450]}, {(100, 98, 125)})
        self.assertEqual({tuple(p[1:4]) for p in blob["points"][450:]}, {(None, 5, 15)})         # with nothing of the game in it, a point has what there is

    def test_every_second_counts_in_a_long_game(self):
        s, page = self.play(run(1900, 0, g=lambda i: {"fps": 30 if i in (701, 702, 703) else 110}))
        blob = self.blob(page)
        self.assertEqual(blob["every"], 4)
        self.assertEqual(page.count("<tr><td>"), len(blob["points"]))
        self.assertIn('<td class="num">30 fps', page.split('id="tab-data"')[1])
        self.assertIn("Each row covers 4 seconds", page)

    def test_no_frame_rate_is_not_called_steady(self):
        s, page = self.play(run(90, 0, g={"fps": None}))
        self.assertIn("Drops can't be shown", page)
        self.assertNotIn("never fell", page)

    def test_the_bars_belong_to_the_headline(self):
        """Hot for a fifth of the time: the panel shows those seconds, not the average of the game."""
        s, page = self.play(run(160, 0), run(60, 160, zone_passive=60, cpu_c=99.0, gpu=55, cpu_w=40.0))
        x = report.headline(s)
        self.assertEqual((x["code"], s["limits"][0]["code"]), ("cpu_heat", "gpu_full"))
        self.assertEqual([(r["name"], r["part"]) for r in x["room"] if r["full"]], [("Processor temperature", "cpu")])
        self.assertTrue(all("room" in l for l in s["limits"] + s["also"]))

    def test_small_limits_become_one_line(self):
        x = lambda n: {"code": "c%d" % n, "title": "Limit %d" % n, "share": n / 100, "detail": "", "advice": ""}
        self.assertEqual(report.together([x(98), x(1)]), [x(98), x(1)])
        big, rest = report.together([x(97), x(1), x(1)])
        self.assertEqual((big, rest["title"], round(rest["share"], 2)), (x(97), "Other", 0.02))

    def test_a_length_is_no_time_of_day(self):
        self.assertEqual([report.spell(n) for n in (0, 42, 60, 1309, 3900)], ["1 s", "42 s", "1 min 00 s", "21 min 49 s", "1 h 05 min"])

    def test_nothing_in_the_page_is_taken_for_markup(self):
        name = '</script><img src=x onerror=1> {{blob}} & "Co"'
        s, page = self.play(run(90, 0, g={"name": name}))
        self.assertNotIn("<img", page)
        self.assertIn("{{blob}} &amp; &quot;Co&quot;", page)
        self.assertEqual(page.count("</script>"), 2)
        self.assertEqual(len(self.blob(page)["points"]), 90)

    def test_usual_values_agree_between_tabs(self):
        s, page = self.play(run(120, 0))
        self.assertEqual(self.blob(page)["usual"][1], s["fps"])
        self.assertIn("%.0f fps</b>" % s["fps"], page)

    def test_too_little_play_draws_no_conclusion(self):
        s, page = self.play(run(62, 0, g=lambda i: {"fg": i < 40}))
        self.assertIsNone(report.headline(s))
        self.assertIn("Too little play to judge", page)

    def test_a_mode_passed_through_is_no_change(self):
        ss = run(60, 0, mode="Balanced") + run(4, 60, mode="Silent") + run(60, 64, mode="Turbo") + run(3, 124, mode="Silent") + run(30, 127, mode="Turbo")
        self.assertEqual(report.mode_changes({"start": ss[0]["t"]}, ss), [[0, "Balanced"], [64, "Turbo"]])
        for seconds in (9, 10):                         # at the very end too, as the strip of the modes has it
            end = ss + run(seconds, 157, mode="Silent")
            names = [x[2] for x in report.mode_stretches({"start": ss[0]["t"], "modes": []}, end)]
            self.assertEqual([m for _, m in report.mode_changes({"start": ss[0]["t"]}, end)], names)
            self.assertEqual(names, ["Balanced", "Turbo"] + ["Silent"] * (seconds > 9))

    def test_a_difference_is_that_of_the_numbers_beside_it(self):
        mode = lambda **k: dict({"name": "A", "seconds": 100, "cpu_top": None, "cpu_w": None, "cpu_c": None, "gpu_lim": None, "gpu_w": None}, **k)
        for a, b, said in ((dict(cpu_w=40.4, cpu_c=70.4, cpu_top=2750), dict(cpu_w=45.6, cpu_c=74.6, cpu_top=3040),
                            "ran the fastest core 0.2 GHz faster (3.0 vs 2.8 GHz), drew 6 W more on the processor (46 vs 40 W), and reached 5 °C hotter (75 vs 70 °C)"),
                           (dict(gpu_lim=100.4), dict(gpu_lim=105.6), "raised the card's allowed limit by 6 W (106 vs 100 W)"),
                           (dict(gpu_w=105.6), dict(gpu_w=100.4), "drew 6 W less on the card (100 vs 106 W)")):
            self.assertEqual(report.mode_notes([mode(**a), mode(name="B", **b)]), "Compared with A, B %s." % said)

    def test_a_mode_named_like_a_part_of_one(self):
        own = [dict(MODES[0], name="Quiet, boost off", gpu_w=60)]
        s, _ = self.play(run(60, 0, mode="Quiet, boost off") + run(60, 60, mode="Turbo"), facts=dict(FACTS, ghelper=own))
        self.assertIn("60 W card", report.mode_breakdown(s)[0]["cfg"])

    def test_boost_that_could_not_be_read_is_not_off(self):
        """It's still what it was before, or what it turns out to be."""
        s, page = self.play(run(90, 0, mode="Balanced", boost=lambda i: 2 if i >= 40 and i % 5 else None) + run(40, 90, mode="Balanced", boost=lambda i: 0 if i % 5 else None),
                            facts=dict(FACTS, ghelper=MODES))
        self.assertEqual([(m["name"], m["seconds"]) for m in s["modes"]], [("Balanced, boost on", 61), ("Balanced, boost off", 39)])
        self.assertTrue(all(m["cfg"] for m in report.mode_breakdown(s)))                          # both have the settings of the one mode
        _, raw = session.load(s["report"][:-5] + ".jsonl.gz")
        self.assertEqual(report.mode_stretches(s, raw), [[0, 91, "Balanced, boost on"], [91, 130, "Balanced, boost off"]])

    def test_mode_breakdown_stretches_and_notes(self):
        ss = (run(90, 0, mode="Balanced", boost=0, cpu_top=2700, cpu_w=20.0, gpu_w=75.0, gpu_lim=125.0, gpu=48,
                  g=lambda i: {"fps": 160 + (i % 7), "thread": 0.96})
              + run(4, 90, mode="Silent", boost=0, cpu_w=15.0)
              + run(90, 94, mode="Turbo", boost=6, cpu_top=4800, cpu_w=45.0, gpu_w=99.0, gpu_lim=100.0, gpu=96,
                    held={"power": 0.95}, g=lambda i: {"fps": 210 + (i % 7)}))
        s, page = self.play(ss, facts=dict(FACTS, ghelper=MODES))
        # Load raw samples back from .jsonl.gz to match session.current()
        _, raw = session.load(s["report"][:-5] + ".jsonl.gz")
        detail = report.mode_breakdown(s)
        self.assertEqual([d["name"] for d in detail], ["Balanced", "Silent", "Turbo"])
        self.assertTrue(all(d["limits"] for d in detail))
        self.assertIn("boost off", detail[0]["cfg"])
        self.assertIn("boost on", detail[2]["cfg"])
        stretches = report.mode_stretches(s, raw)
        self.assertEqual([st[2] for st in stretches], ["Balanced", "Turbo"])
        note = report.mode_notes(detail)
        self.assertIn("Compared with Balanced, Turbo", note)
        self.assertIn("2.1 GHz faster", note)
        self.assertIn("lowered the card's allowed limit by 25 W", note)
        for heading in ("What limited the frame rate", "Shared power budget", "When each mode ran"):
            self.assertIn(heading, page)

    def test_a_modes_numbers_are_of_the_same_seconds(self):
        ss = (run(200, 0, mode="Turbo", gpu=60, g=lambda i: {"fps": 120}) + run(40, 200, mode="Turbo")
              + run(60, 240, mode="Balanced", boost=2) + run(15, 300, mode="Balanced", boost=0, gpu=10, g={"fps": 60, "thread": .1}))
        s, page = self.play(ss, facts=dict(FACTS, ghelper=MODES))
        for m in report.mode_breakdown(s):
            self.assertTrue(m["limits"] and m["gpu"] is not None and m["fps_low"] <= m["fps"], m)
            self.assertAlmostEqual(sum(x["share"] for x in m["limits"]), 1)
            self.assertEqual(m["code"], m["codes"][0][0])
        _, raw = session.load(s["report"][:-5] + ".jsonl.gz")
        self.assertLessEqual({x[2] for x in report.mode_stretches(s, raw)}, {m["name"] for m in s["modes"]})

    def test_no_name_can_upset_the_script(self):
        s, page = self.play(run(60, 0, mode="<!--<script>") + run(60, 60, mode="Turbo"))
        self.assertNotIn("<!--<script>", page)
        self.assertIn([0, "<!--<script>"], self.blob(page)["modes"])

    def test_session_details_hides_redundant_judged_time(self):
        html_same = report.session_details({"exe": "a.exe", "seconds": 300, "judged": 290}, FACTS, [])
        html_diff = report.session_details({"exe": "a.exe", "seconds": 300, "judged": 240}, FACTS, [])
        self.assertNotIn("judged", html_same)
        self.assertIn("judged", html_diff)

    def test_an_old_report_is_made_anew_when_opened(self):
        s, page = self.play(run(120, 0))
        with open(s["report"], "w", encoding="utf-8") as f:
            f.write("<title>from an older Headroom</title>")
        stem = s["report"][:-5]
        with open(stem + ".json", encoding="utf-8") as f:
            old = json.load(f)
        for x in old["limits"]:
            x.pop("room")
        with open(stem + ".json", "w", encoding="utf-8") as f:
            json.dump(old, f)
        self.assertEqual(read(session.current(s)), page)
        self.assertIn("room", session.sessions(self.dir)[0]["limits"][0])

    def test_a_damaged_report_is_made_anew(self):
        s, page = self.play(run(120, 0))
        with open(s["report"], "r+b") as f:
            f.write(b"\xff\xfe")
        self.assertEqual(read(session.current(s)), page)

    def test_an_empty_record_replaces_no_report(self):
        s, _ = self.play(run(120, 0))
        stem = s["report"][:-5]
        with open(s["report"], "w", encoding="utf-8") as f:
            f.write("from an older Headroom")
        with gzip.open(stem + ".jsonl.gz", "rb") as f:
            head = f.readline()
        with gzip.open(stem + ".jsonl.gz", "wb") as f:
            f.write(head)
        summary = read(stem + ".json")
        self.assertEqual(read(session.current(s)), "from an older Headroom")
        self.assertEqual(read(stem + ".json"), summary)

    def test_what_is_in_use_stops_no_report(self):
        """Another program can hold on to a file, such as one that looks for viruses."""
        s, _ = self.play(run(120, 0))
        with open(s["report"], "w", encoding="utf-8") as f:
            f.write("old")
        busy = PermissionError(13, "in use")
        with mock.patch.object(session.os, "replace", side_effect=busy), mock.patch.object(session.os, "remove", side_effect=busy):
            self.assertEqual(read(session.current(s)), "old")

    def test_deleting_can_be_tried_again(self):
        """As long as anything of a report is left, it stays in the list."""
        real = os.remove
        for busy in (".html", ".jsonl.gz", ".json"):
            s, _ = self.play(run(120, 0))
            app = types.SimpleNamespace(sure_report=s["report"], oops="", records=self.dir, _scan_records=lambda: None, fresh=None)

            def remove(path):
                if path.endswith(busy):
                    raise PermissionError(13, "in use")
                real(path)
            with mock.patch.object(ui.os, "remove", remove):
                ui.App._delete_report(app, s)
            self.assertIn("in use", app.oops)
            self.assertEqual(len(app.rows), 1, busy)
            app.sure_report = s["report"]
            ui.App._delete_report(app, app.rows[0])
            self.assertEqual((os.listdir(self.dir), app.rows), ([], []))

    def test_a_full_disk_spares_the_old_report(self):
        s, _ = self.play(run(120, 0))
        stem = s["report"][:-5]
        with open(s["report"], "w", encoding="utf-8") as f:
            f.write("old")
        before = read(stem + ".json")
        real, fails = os.replace, []

        def full(a, b):
            fails.append(b)
            raise OSError(28, "No space left on device")
        os.replace = full
        try:
            self.assertEqual(read(session.current(s)), "old")
        finally:
            os.replace = real
        self.assertEqual((read(stem + ".json"), len(fails)), (before, 1))
        self.assertEqual([n for n in os.listdir(self.dir) if n.endswith(".new")], [])

    def test_an_old_report_stays_if_its_record_is_broken(self):
        s, _ = self.play(run(120, 0))
        with open(s["report"], "w", encoding="utf-8") as f:
            f.write("old")
        path = s["report"][:-5] + ".jsonl.gz"
        with open(path, "rb") as f:
            whole = f.read()
        for broken in (whole[:len(whole) // 2], b"no gzip at all", gzip.compress(b"")):
            with open(path, "wb") as f:
                f.write(broken)
            self.assertEqual(read(session.current(s)), "old")
        os.remove(path)
        self.assertEqual(read(session.current(s)), "old")


class Links(unittest.TestCase):
    """What a finding in the window leads to."""
    FOUND = {"bg_cpu": "cpu", "bg_gpu": "gpu", "vram": "vram", "vram_tight": "vram", "disk": "io"}
    BEFORE = {"Processor already 40% busy": "cpu", "Graphics card already 20% busy": "gpu", "5.0 GB of video memory already taken": "vram", "Drive 80% busy": "io"}

    def leads(self, **item):
        self.at = []
        jump = ui.App._finding_jump(mock.Mock(_open_programs=self.at.append), item)
        if jump:
            jump[1]()
        return self.at[0] if self.at else None

    def test_every_finding_about_programs(self):
        with mock.patch.object(ui.winapi, "LINUX", False), mock.patch.object(ui, "COLUMNS", tuple((k, k) for k in ("cpu", "gpu", "vram", "ram", "io"))):
            self.assertEqual({c: self.leads(code=c) for c in self.FOUND}, self.FOUND)
            self.assertEqual({t: self.leads(title=t) for t in self.BEFORE}, self.BEFORE)
            self.assertIsNone(self.leads(code="gpu_heat", title="Graphics card too hot"))

    def test_where_less_is_known_of_each_program(self):
        """Linux doesn't tell who uses the card, its memory or the drives. A link that then sorts by the processor would blame the wrong ones."""
        with mock.patch.object(ui.winapi, "LINUX", True), mock.patch.object(ui, "COLUMNS", (("cpu", "Processor"), ("ram", "Memory"))):
            self.assertEqual({c: self.leads(code=c) for c in self.FOUND}, {"bg_cpu": "cpu", "bg_gpu": None, "vram": None, "vram_tight": None, "disk": None})
            # before a game, the busy card may be a game that isn't recognized yet, which the user can choose there
            self.assertEqual(list(self.leads(title=t) for t in self.BEFORE), ["cpu", "cpu", None, None])


class Window(unittest.TestCase):
    def test_smooth_picture(self):
        w, data = ink.picture(43, 10, "#102030", [("#e0763a", 4, None, [(0, 5), (40, 5)]), ("#ffffff", 1, None, [(3, 3)])])
        self.assertEqual(w, 40)
        head, pixels = data[:13], data[13:]
        self.assertEqual((head, len(pixels)), (b"P6 40 10 255\n", 40 * 10 * 3))
        self.assertEqual(tuple(pixels[:3]), (0x10, 0x20, 0x30))
        middle = 5 * 40 * 3 + 20 * 3
        self.assertEqual(tuple(pixels[middle:middle + 3]), (0xE0, 0x76, 0x3A))

    def test_thin_and_dashed_lines(self):
        """The grid is thin and the limit is dashed: both must be seen, the second with gaps."""
        row = lambda dash, width: ink.picture(80, 9, "#000000", [("#ffffff", width, dash, [(0, 4.5), (80, 4.5)])])[1][-80 * 9 * 3:][4 * 80 * 3::3][:80]
        self.assertTrue(all(v > 200 for v in row(None, 1)))
        dashed = [v > 128 for v in row([6, 4], 2)]
        self.assertTrue(40 <= sum(dashed) <= 56, sum(dashed))
        self.assertGreaterEqual(sum(a != b for a, b in zip(dashed, dashed[1:])), 14)

    def test_both_themes_have_the_same_colours(self):
        self.assertEqual(list(look.LIGHT), list(look.DARK))

    def test_damaged_settings_do_no_harm(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, "config.json")
        for text, always in (('{"always": [123, null, "foo"], "never": [["x"]]}', ["foo"]), ('[["always", ["foo"]]]', []), ("[1, 2]", []), ("null", []), ("", [])):
            with open(path, "w") as f:
                f.write(text)
            c = ui.Config(path)
            self.assertEqual(c.d, {"always": always, "never": [], "theme": "windows"}, text)
            games.Finder(lambda pid: "", c.d["never"], c.d["always"])

    def test_a_full_disk_spares_the_settings(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, "gone", "config.json")
        c = ui.Config(path)
        self.assertEqual(c.mark("launcher", True), "")      # and a folder that has gone is made again
        with mock.patch.object(ui.json, "dump", side_effect=OSError(28, "No space left on device")):
            self.assertIn("could not be saved: No space left", c.mark("other", True))
        self.assertEqual(ui.Config(path).d["always"], ["launcher"])
        self.assertEqual(os.listdir(os.path.dirname(path)), ["config.json"])

    def test_settings_survive_and_can_be_taken_back(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, "config.json")
        with open(path, "w") as f:
            json.dump({"always": "nonsense", "never": ["launcher"], "theme": 7, "geo": "bogus", "max": "yes"}, f)
        c = ui.Config(path)
        self.assertEqual(c.d, {"always": [], "never": ["launcher"], "theme": "windows"})
        c.mark("Launcher.exe", True)
        self.assertEqual(ui.Config(path).d["always"], ["launcher"])
        c.mark("launcher", None)
        self.assertEqual(ui.Config(path).d, {"always": [], "never": [], "theme": "windows"})
        c.d["geo"], c.d["max"] = "1600x900+40+40", False
        c.save()
        loaded = ui.Config(path).d
        self.assertEqual((loaded["geo"], loaded["max"]), ("1600x900+40+40", False))
        c.d["geo"] = "1060x760+-1920+100"
        c.save()
        self.assertEqual(ui.Config(path).d["geo"], "1060x760+-1920+100")


SCRIPTS = """
import ctypes as C
u = C.WinDLL("user32")
u.CreateDesktopW.restype = C.c_void_p
assert u.SetThreadDesktop(C.c_void_p(u.CreateDesktopW("HeadroomScripts", None, None, 0, 0x10000000, None)))
from app import ui
r = ui.Root()
r.withdraw()
r.tk.eval("catch {package require nothing_of_that_name}")       # makes Tcl look through all the folders it knows
print("opened", r.tk.eval("package require msgcat"))
r.destroy()
"""


class OnDesktop(unittest.TestCase):
    """Needs a desktop of its own, so GitHub's test run leaves it out."""

    def test_no_script_from_elsewhere_is_run(self):
        """Tcl and tkinter would run what they find next to the program's folder, in the home folder, and where the environment says."""
        with tempfile.TemporaryDirectory() as d:
            ran = os.path.join(d, "ran.txt").replace("\\", "/")
            tcl = "set mark [open {%s} a]; puts $mark [info script]; close $mark\n" % ran
            os.makedirs(os.path.join(d, "thing"))
            for name, text in (("msgcat-9.9.9.tm", tcl + "package provide msgcat 9.9.9"), ("tclIndex", "# Tcl autoload index file, version 2.0\n" + tcl),
                               ("thing/pkgIndex.tcl", tcl), (".Tk.tcl", tcl), (".Tk.py", "open(%r, 'a').write('.Tk.py')" % ran)):
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(text)
            env = dict(os.environ, TCL8_6_TM_PATH=d, TCLLIBPATH="{%s}" % d.replace("\\", "/"), HOME=d)
            p = subprocess.run([sys.executable, "-c", SCRIPTS], cwd=HERE, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
            self.assertEqual(read(ran) if os.path.exists(ran) else "", "")
            self.assertIn("opened", p.stdout)

    def test_windows_that_are_open(self):
        said = []

        def look():                                     # a thread can move to another desktop, as long as it has no window yet
            u = C.WinDLL("user32")
            u.CreateDesktopW.restype = u.CreateWindowExW.restype = C.c_void_p
            u.ShowWindow.argtypes, u.DestroyWindow.argtypes = [C.c_void_p, C.c_int], [C.c_void_p]
            if not u.SetThreadDesktop(C.c_void_p(u.CreateDesktopW("HeadroomWindows", None, None, 0, 0x10000000, None))):
                return
            ask = lambda: said.append(winapi.has_window({os.getpid()}))
            u.CreateWindowExW(0, "STATIC", "", 0x00CF0000, 0, 0, 9, 9, None, None, None, None)     # a desktop with no window at all has no list of them
            w = u.CreateWindowExW(0, "STATIC", "a game", 0x00CF0000, 0, 0, 200, 100, None, None, None, None)
            ask()                                       # there, but never shown
            for how in (5, 6, 0):                       # shown, minimized, hidden
                u.ShowWindow(w, how)
                ask()
            u.ShowWindow(w, 5)
            said.append(winapi.has_window({4}))
            u.DestroyWindow(w)
            ask()
        t = threading.Thread(target=look)
        t.start()
        t.join(20)
        self.assertEqual(said, [False, True, True, False, False, False])

    def test_whole_window(self):
        jobs = [subprocess.Popen([sys.executable, "-m", "tests.window", *sizes], cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                for sizes in (("click", "1060", "760"), ("click", "560", "440"), ("draw",), ("draw", "plain"), ("act",))]
        said = [j.communicate(timeout=120)[0] for j in jobs]
        for j, text in zip(jobs, said):
            with self.subTest(j.args[3:]):
                self.assertEqual(j.returncode, 0, text[-3000:])


if __name__ == "__main__":
    unittest.main()
