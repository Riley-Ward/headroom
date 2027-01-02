"""Records and reports of games on Linux. Runs on every system."""
import html
import json
import os
import random
import re
import shutil
import tempfile
import unittest
from html.parser import HTMLParser
from unittest import mock

from app import compare, report, session, since, ui
from tests import test_screens
from tests.fake import app, run
from tests.test_linux import stat
from tests.test_rules_linux import FOREIGN, on, played

STEAM = {"exe": "GameThread", "name": "A Game", "steam": "1245620"}
DAY = 86400


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class Text(HTMLParser):
    """A page's text, without its styles and scripts."""
    def __init__(self, page):
        super().__init__()
        self.said, self.code = [], False
        self.feed(page)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.code = tag in ("script", "style")

    def handle_endtag(self, tag):
        self.code = False

    def handle_data(self, data):
        if not self.code:
            self.said.append(data)


def visible(page):
    """What a reader of the page can come to see: its text, and what its script writes."""
    own = " ".join(re.findall(r"textContent: (?:shown \? )?('[^']*'(?: : '[^']*')?)", page))
    return " ".join(" ".join([*Text(page).said, html.unescape(own)]).split())


class Folder(unittest.TestCase):
    def setUp(self):
        random.seed(5)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        missed = mock.patch.object(session, "_passed_over", self.fail)      # a mistake in the comparison would only make it disappear
        missed.start()
        self.addCleanup(missed.stop)

    def sound(self, page, *where):
        said = visible(page)
        self.assertIsNone(re.search(r"Windows|G-Helper|\bNone\b|\bnan\b|%[sd]\b|\{\{", said), (*where, said))
        self.assertIsNone(re.search(r"https?://(?!www\.w3\.org/2000/svg)", page), where)
        return said


class Reports(Folder):
    def play(self, day=1, seconds=420, game=STEAM, before=30, tracker=None, facts=None, **kw):
        """One game on that day, and the page of its report."""
        t = tracker or session.Tracker(self.dir)
        g = kw.pop("g", lambda i: {"thread": .97, "fps": 90 + 10 * (i // 60 % 3) + random.uniform(-4, 4)})
        start = day * DAY
        for s in run(before, start, game=False, batt=kw.get("batt", 80)) + played(n=seconds, start=start + before, g=lambda i: dict(game, **g(i)), **kw) + run(4, start + before + seconds, game=False):
            t.add(s, facts or on())
        self.assertEqual(t.problem, "")
        return read(t.finished)

    def rows(self, page):
        """What the report says of the last time, and {row: (last time, this time)}."""
        part = re.search(r'<div class="last">.*?</div><p class="note">', page, re.S)
        if not part:
            return None, {}
        text = lambda x: html.unescape(re.sub(r"<[^>]*>", "", x))
        return (text(re.search(r"</h3><p>(.*?)</p>", part[0], re.S)[1]),
                {text(r[0]): (text(r[1]), text(r[2])) for r in re.findall(r'<th scope="row">(.*?)<td>(.*?)<td>(.*?)(?=<tr>|</tbody>)', part[0], re.S)})

    def test_what_it_says(self):
        said = self.sound(self.play())
        for words in ("A Game", "The graphics card was fully used", "frames that the game showed, as the X server counts them", "comes from its own sensor.",
                      "It can be only for a game that draws through the X server, as most do.",
                      "Program GameThread", "System CachyOS, kernel 7.4.1-2-cachyos", "Power mode Balanced"):
            self.assertIn(words, said)
        self.assertNotIn("Executable", said)

    def test_windows_words_stay_on_windows(self):
        """A report speaks of the system on which the game ran, wherever it's written anew."""
        said = visible(self.play(facts={k: v for k, v in on().items() if k != "linux"}))
        for words in ("frames that reached the screen, as Windows counts them. There is none while the game is in a window.", "comes from the laptop's own sensor, not from the cores.",
                      "It can be only while the game fills the screen.", "Executable"):
            self.assertIn(words, said)
        self.assertNotIn("X server", said)

    def test_a_pc_without_a_battery(self):
        """Its report, the comparison with the last game, and that of two reports don't call it a laptop, and those of a laptop still do."""
        facts = on(gpu_name="RTX 4070", gpu_max_w=200.0)
        windows = {k: v for k, v in facts.items() if k != "linux"}
        held = dict(gpu=98, gpu_w=120.0, gpu_lim=200.0, held={"power": 1.0})
        for n, (facts, batt) in enumerate(((facts, None), (windows, None), (facts, 80), (windows, 80))):
            name = lambda i: {"name": "Game %d" % n, "steam": str(n), "fps": 100 + random.uniform(-4, 4) - 60 * (200 < i < 212)}
            pages = [visible(self.play(2 * n + k, facts=dict(facts), batt=batt, batt_w=None, g=name, **held)) for k in (1, 2)]
            self.assertIn("Most often limited by", pages[1])
            for said in pages:
                self.assertEqual("laptop" in said.lower(), batt is not None, said)
                self.assertIn("The laptop held the graphics card back" if batt else "The graphics card was held back", said)
                self.assertEqual("the mainboard's own sensor, not from the cores." in said, batt is None and "linux" not in facts)
        rows = session.sessions(self.dir)               # the newest first
        self.assertEqual([s["laptop"] for s in rows], [True] * 4 + [False] * 4)
        for a, b, same in ((rows[7], rows[6], True), (rows[7], rows[5], False), (rows[3], rows[1], False)):
            self.assertEqual("laptop" in visible(compare.html(a, b)).lower(), a["laptop"])
        old = [{k: v for k, v in s.items() if k != "laptop"} for s in (rows[3], rows[1])]                # written by a Headroom that didn't tell them apart
        self.assertIn("as well as any laptop tweaks.", visible(compare.html(*old)))
        last, this = (dict(s, laptop=x) for s, x in ((rows[7], True), (rows[6], False)))
        self.assertNotIn("laptop", visible(since.html({k: v for k, v in last.items() if k != "laptop"}, this)).lower())
        power = lambda **b: since.changes(*({"facts": {}, "battery": x, "boost": 1, "modes": [], "play": 400, **b} for x in (0, 1)))[0][3]
        self.assertEqual([power(), power(laptop=True), power(laptop=False)], ["%s was plugged in last time and on battery this time" % x for x in ("the laptop", "the laptop", "the PC")])

    def test_a_desktop_card_at_its_normal_limit(self):
        """Its report. What an older Headroom recorded doesn't tell the normal limit, and can still be read."""
        full = dict(batt=None, batt_w=None, gpu=98, gpu_w=448.0, gpu_lim=450.0)
        known = on(gpu_name="RTX 5090", gpu_max_w=600.0, gpu_base_w=450.0)
        for day, (facts, low) in enumerate(((known, False), ({k: v for k, v in known.items() if k != "gpu_base_w"}, True)), 1):
            said = self.sound(self.play(day, facts=facts, before=0, **full))      # without the check before it, which has other samples
            self.assertEqual(("running at full power" in said, "Low power limit" in said), (not low, low), said)
        self.assertEqual([s["facts"].get("gpu_base_w") for s in session.sessions(self.dir)], [None, 450.0])

    def test_every_finding(self):
        """All that a game can come to on Linux, through the whole report and a comparison of two."""
        kinds = [dict(gpu=98, gpu_w=100.0, gpu_lim=130.0), dict(gpu=98, gpu_w=79.0, gpu_lim=80.0, held={"power": 1.0}), dict(gpu=97, gpu_c=88, held={"swtherm": 1.0}), dict(gpu=40, cpu=98.0),
                 dict(gpu=50, g=lambda i: {"thread": .5, "fps": 60 + random.uniform(-.2, .2)}), dict(gpu=60, g=lambda i: {"thread": .97, "fps": None}), dict(ac=False, batt_w=-60.0, gpu=50),
                 dict(gpu=60, boost=0, cpu_top=2100, ram_free=3e8, commit=98, pages_in=9000), dict(gpu=60, apps=[app("Linux kernel", cpu=2.0), app("baloo_file", cpu=3.0)], dpc=9.0),
                 dict(gpu=None, gpu_w=None, gpu_c=None, gpu_lim=None, vram=None, vram_total=None), dict(gpu=60, vram=8e9, vram_total=8.1e9), dict(gpu=55, g=lambda i: {"thread": .9, "fps": 100 - 70 * (100 < i < 110)})]
        for i, kind in enumerate(kinds):
            with self.subTest(kind):
                self.sound(self.play(i + 1, 130, **kind), i)
        rows = session.sessions(self.dir)
        self.assertEqual(len(rows), len(kinds))
        self.assertGreater(len({x["code"] for s in rows for x in s["limits"] + s["also"]}), 8)
        for a, b in zip(rows, rows[1:]):
            self.sound(compare.html(b, a), "comparison")
        self.assertIn("Balanced", visible(compare.html(rows[1], rows[0])))
        for s in rows:
            for x in s["limits"] + s["also"]:
                for part in ("title", "detail", "advice"):
                    self.assertIsNone(FOREIGN.search(x[part]), x[part])

    def test_a_short_drop_is_no_cap(self):
        """Two seconds at 30 fps are a drop. Only with many seconds, or right after the game came back to the front, do even frames point to a cap."""
        self.play(seconds=200, gpu=62, g=lambda i: {"fps": 30.0 if i in (150, 151) else 90 + 7 * i % 23, "thread": .83})
        s, = session.sessions(self.dir)
        self.assertEqual([(d["seconds"], d["fps"], d["code"]) for d in s["dips"]], [(2, 30.0, "cpu_thread")])

    def test_a_game_without_a_frame_rate(self):
        said = self.sound(self.play(g=lambda i: {"thread": .97, "fps": None}))
        self.assertIn("Drops can't be shown, because the frame rate could not be read. It can be only for a game that draws through the X server, as most do.", said)
        self.assertIn("Usual frame rate –", said)

    def test_the_same_game_is_known_by_steams_number(self):
        """The kernel's name of a program can change from one time to the next, and many games are called the same."""
        self.play(1)
        page = self.play(2, game=dict(STEAM, exe="start_protected"))
        self.assertIn("Headroom saw nothing that was set differently.", self.rows(page)[0])
        self.assertIsNone(self.rows(self.play(3, game=dict(STEAM, steam="77")))[0])
        self.assertEqual([s["steam"] for s in session.sessions(self.dir)], ["77", "1245620", "1245620"])
        for day, name in ((10, "ELDEN RING: The New Title"), (11, "GameThread"), (12, STEAM["name"])):      # renamed in the shop, or its name couldn't be read
            self.assertIn("Headroom saw nothing that was set differently.", self.rows(self.play(day, game=dict(STEAM, name=name)))[0], name)
        for day, number, there in ((4, "990", False), (5, "991", False), (6, "990", True)):         # added to Steam from elsewhere, so there's no better name
            page = self.play(day, game={"exe": "main", "name": "main", "steam": number})
            self.assertEqual(self.rows(page)[0] is not None, there, number)

    def test_games_from_elsewhere(self):
        """They have no number, so a name that many games share says nothing of last time."""
        for day, name, there in ((1, "Overwatch", False), (2, "Overwatch", True), (3, "GameThread", False), (4, "GameThread", False)):
            page = self.play(day, game={"exe": name + ".exe", "name": name, "steam": None})
            self.assertEqual(self.rows(page)[0] is not None, there, (day, name))
            self.assertIsNone(FOREIGN.search(visible(page)), name)

    def test_what_was_set_differently(self):
        self.play(1, facts=on(dynamic_boost=False, gpu_driver="610.1"))
        say, rows = self.rows(self.play(2, facts=on(dynamic_boost=True, gpu_driver="610.1")))
        self.assertTrue(say.startswith("One thing was different: NVIDIA's Dynamic Boost was off last time and on this time."), say)
        self.assertEqual(rows["NVIDIA's Dynamic Boost"], ("Off", "On"))
        say, rows = self.rows(self.play(3, facts=on(power_mode="Performance", gpu_driver="610.1")))
        self.assertTrue(say.startswith("One thing was different: the power mode was Balanced last time and Performance this time."), say)
        self.assertEqual(rows["Power mode"], ("Balanced", "Performance"))
        say, rows = self.rows(self.play(4, facts=on(power_mode="Performance", linux="CachyOS, kernel 7.5.0", gpu_driver="")))
        self.assertTrue(say.startswith("One thing was different: the system was CachyOS, kernel 7.4.1-2-cachyos last time and CachyOS, kernel 7.5.0 this time."), say)
        self.assertEqual(rows["System"], ("CachyOS, kernel 7.4.1-2-cachyos", "CachyOS, kernel 7.5.0"))
        say, _ = self.rows(self.play(5, facts=on(power_mode="Performance", linux="CachyOS, kernel 7.5.0", dynamic_boost=None)))      # what isn't known is no difference
        self.assertIn("Headroom saw nothing that was set differently.", say)

    def test_a_card_that_was_asleep_is_still_the_same(self):
        """Its own name is known only once it's awake. Until then, it goes by the one in the system's list of hardware."""
        asleep = on(gpu_name="GeForce RTX 5070 Max-Q / Mobile", gpu_driver="", gpu_max_w=None)
        self.play(1, facts=asleep)
        say, rows = self.rows(self.play(2, facts=on(gpu_name="RTX 5070 Laptop GPU", gpu_driver="610.1")))
        self.assertNotIn("Graphics card", rows)
        self.assertIn("Headroom saw nothing that was set differently.", say)
        self.assertEqual([c[0] for c in since.changes(*({"facts": on(gpu_name=n, gpu_driver="610.1"), "battery": None, "modes": [], "play": 1, "boost": None} for n in "AB"))], ["Graphics card"])

    def test_windows_keeps_its_name_for_the_power_mode(self):
        a, b = ({"facts": {"power_mode": m}, "battery": 0, "boost": 1, "modes": [], "play": 400} for m in ("Balanced", "Best performance"))
        self.assertEqual(since.changes(a, b), [("Windows power mode", "Balanced", "Best performance", "Windows' power mode was Balanced last time and Best performance this time")])

    def test_from_one_system_to_the_other(self):
        """The same laptop with both, and the same folder."""
        windows = {"power_mode": "Best performance", "gpu_name": "RTX 5070 Laptop GPU", "gpu_driver": "576.02"}
        linux = on(power_mode="Performance", gpu_name="GeForce RTX 5070 Max-Q / Mobile", gpu_driver="")
        one = lambda facts: {"facts": facts, "battery": 0, "boost": 1, "modes": [], "play": 400}
        for a, b, modes in ((windows, linux, ("Best performance", "Performance")), (linux, windows, ("Performance", "Best performance"))):
            rows = {r[0]: r[1:3] for r in since.changes(one(a), one(b))}
            self.assertEqual(rows["Power mode"], modes)
            self.assertFalse({"Windows power mode", "Graphics card"} & rows.keys(), rows)

    def test_from_the_launcher_to_the_game(self):
        """The check from before the launcher still holds for the game, though that is another program."""
        t = session.Tracker(self.dir)
        for s in (run(40, 0, game=False, batt=80, cpu=40.0, apps=[app("baloo_file", cpu=5)]) + played(n=30, start=40, g=dict(STEAM, exe="Launcher.exe", pid=1)) +
                  played(n=90, start=70, g=dict(STEAM, pid=2)) + run(4, 160, game=False)):
            t.add(s, on())
        s, = session.sessions(self.dir)                 # half a minute of a launcher is worth no report
        self.assertTrue(any("KDE indexing files" in i["detail"] or "baloo_file" in i["detail"] for i in s["pre"]["items"]), s["pre"])
        for s in played(n=90, start=200, g=dict(STEAM, steam="8", name="Another", pid=3)) + run(4, 290, game=False):
            t.add(s, on())
        self.assertIsNone(session.sessions(self.dir)[0]["pre"])

    def test_what_a_starting_game_does_is_not_from_before_it(self):
        for starting, found in ((False, True), (True, False)):
            t = session.Tracker(self.dir)
            for s in run(40, 0, game=False, batt=80) + run(20, 40, game=False, batt=80, cpu=90.0, starting=starting, apps=[app("Game.exe", cpu=15)]) + played(n=90, start=60, g=STEAM) + run(4, 150, game=False):
                t.add(s, on())
            s = json.loads(read(os.path.splitext(t.finished)[0] + ".json"))
            self.assertEqual(any(i["level"] != "ok" and "Game.exe" in i["detail"] for i in s["pre"]["items"]), found, s["pre"])
            shutil.rmtree(self.dir)
            os.mkdir(self.dir)

    def test_the_list_shows_the_power_mode(self):
        self.play()
        s, = session.sessions(self.dir)
        self.assertEqual(ui.mode_of(s), "Balanced")
        self.assertEqual(ui.mode_of(dict(s, facts=dict(s["facts"], power_mode=""))), "–")
        self.assertEqual(ui.mode_of(dict(s, facts={"power_mode": "Balanced"})), "–")        # Windows has G-Helper's, or none
        self.assertEqual(ui.mode_of(dict(s, facts={}, modes=[{"name": "Turbo"}, {"name": "Silent"}])), "Turbo, Silent")
        self.assertEqual(report.MARK.count("Headroom report"), 1)


class Evening(Folder):
    """From the first look to the report, through the real sampler: a made-up laptop on which Steam starts a game, which later closes."""
    play = test_screens.Verdict.play

    def test_a_whole_game(self):
        family = [9000, 9001] + [p for p, *_ in test_screens.FAMILY]
        small = {}

        def each(t, files, desk):
            if t < 25 or t >= 150:                      # nothing of it is there
                for path in [p for p in files if any(p.startswith("/proc/%d/" % pid) for pid in family)]:
                    small[path] = files.pop(path)
                desk.front = 0
            elif t == 25:                               # Steam starts it, and it's busy loading
                files.update(small)
            if 25 <= t < 45:
                files["/proc/9100/stat"], files["/proc/9100/statm"] = stat(9100, "Loading.exe", t * 1500, parent=9001, pages=10 ** 4), "9 9000 0 1 0 1 0"
                desk.front = 0
            elif t == 45:
                files.update({p: v for p, v in small.items() if p.endswith("statm")})
                desk.front = test_screens.GAME
        with mock.patch.object(test_screens.session, "Tracker", lambda real=session.Tracker: real(self.dir)):
            v = self.play(seconds=156, fps=lambda t: 80 + t * 7 % 23, thread=.97, each=each)
        self.assertEqual(v["mode"], "pre")
        s, = session.sessions(self.dir)
        self.assertEqual((s["game"], s["exe"], s["steam"]), ("A Game", "GameThread", "1245620"))
        self.assertAlmostEqual(s["seconds"], 105, delta=3)
        self.assertIsNotNone(s["pre"])                  # there was enough time before Steam started it
        self.assertNotIn("Loading", json.dumps(s["pre"]))
        self.assertEqual(s["limits"][0]["code"], "cpu_thread")
        self.assertAlmostEqual(s["fps"], 91, delta=3)
        said = self.sound(read(s["report"]))
        self.assertIn("One processor core held the game back", said)
        head, ss = session.load(os.path.splitext(s["report"])[0] + ".jsonl.gz")
        self.assertEqual((head["steam"], ss[0]["game"]["steam"]), ("1245620", "1245620"))
        self.assertFalse(any("starting" in x for x in ss))


if __name__ == "__main__":
    unittest.main()
