"""Tests for side-by-side HTML comparison of two saved reports."""
import os
import re
import shutil
import tempfile
import types
import unittest
from unittest import mock

from app import compare, ui
from tests.fake import FACTS


def summary(game="Overwatch", start=1798600000, fps=160.0, fps_low=120.0, gpu_w=75.0, cpu_w=20.0,
            gpu_lim=125.0, gpu_c=65, cpu_c=78, mode="Balanced", code="cpu_thread", pre=None):
    return {
        "game": game, "exe": "game.exe", "start": start, "seconds": 300, "judged": 270,
        "facts": FACTS, "pre": pre,
        "limits": [{"code": code, "title": code, "level": "info", "share": 1.0, "detail": "", "advice": ""}],
        "also": [], "fps": fps, "fps_low": fps_low, "gpu_c": gpu_c, "cpu_c": cpu_c,
        "gpu_w": gpu_w, "cpu_w": cpu_w, "gpu": 60.0,
        "usual": {"gpu": 60.0, "gpu_w": gpu_w, "gpu_lim": gpu_lim, "gpu_c": gpu_c, "cpu_c": cpu_c, "cpu_w": cpu_w, "cpu": 35.0},
        "dips": [],
        "modes": [{"name": mode, "seconds": 270, "fps": fps, "gpu_w": gpu_w, "cpu_w": cpu_w, "cpu_top": 2700, "gpu_lim": gpu_lim, "cpu_c": cpu_c, "code": code}],
    }


class Saving(unittest.TestCase):
    """The window's part: it writes the page and opens it."""

    def setUp(self):
        self.dir = os.path.join(tempfile.mkdtemp(), "comparisons")
        self.addCleanup(shutil.rmtree, os.path.dirname(self.dir))

    def compare(self, first="Overwatch", game="Overwatch"):
        rows = [dict(summary(game=first), report="a"), dict(summary(start=1798700000, game=game), report="b")]
        app = types.SimpleNamespace(picked=["a", "b"], rows=rows, comparisons=self.dir, oops="", compare_mode=True, opened=[])
        app._start = lambda path, what: app.opened.append(path)
        ui.App._run_compare(app)
        return app

    def test_half_a_character_in_a_name(self):
        app = self.compare(game="Half\ud83d")
        self.assertEqual((app.oops, [os.path.join(self.dir, n) for n in os.listdir(self.dir)]), ("", app.opened))
        with open(app.opened[0], encoding="utf-8") as f:
            self.assertTrue(f.read().rstrip().endswith("</html>"))

    def test_the_file_is_named_after_the_games(self):
        named = lambda *games: re.fullmatch(r"compare_\d{4}-\d\d-\d\d_\d{6}_(.+)\.html", os.path.basename(self.compare(*games).opened[0]))[1]
        self.assertEqual(named("Elden Ring", "Elden Ring"), "Elden-Ring")
        self.assertEqual(named("Elden Ring", "Baldur's Gate 3"), "Elden-Ring-vs-Baldurs-Gate-3")
        self.assertEqual(named("???", "a/b:c*d"), "game-vs-abcd")
        self.assertLessEqual(len(named("x" * 300, "y" * 300)), 60)

    def test_a_full_disk_leaves_nothing_half_written(self):
        full = OSError(28, "No space left on device")
        with mock.patch.object(ui.os, "replace", side_effect=full):
            app = self.compare()
        self.assertIn("No space left", app.oops)
        self.assertEqual((os.listdir(self.dir), app.opened, app.compare_mode), ([], [], True))


class Compare(unittest.TestCase):
    def test_same_game_comparison_and_pre_diff(self):
        pre_a = {"items": [{"level": "warn", "title": "Processor boost is off"}, {"level": "warn", "title": "Screen below its top refresh rate"}]}
        pre_b = {"items": [{"level": "warn", "title": "Screen below its top refresh rate"}]}
        page = compare.html(summary(pre=pre_a), summary(start=1798603600, fps=210.0, fps_low=155.0, gpu_w=99.0, cpu_w=45.0, gpu_lim=100.0, cpu_c=95, mode="Turbo", code="gpu_power", pre=pre_b))
        for text in ("Overwatch — comparing 2 sessions", "+50 fps", "+35 fps", "+25 W", "-25 W", "Shared power budget", "What limited the frame rate", "In both sessions", "Only in this session"):
            self.assertIn(text, page)
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)

    def test_it_says_what_the_reports_say(self):
        a, b = summary(gpu_w=75.4), summary(gpu_w=76.6)
        a["also"] = [{"code": "charger", "title": "Charger too weak", "level": "bad", "share": 0.5, "detail": "", "advice": ""}]
        b["limits"][0]["title"] = "Graphics card running at full power (probably)"
        page = compare.html(a, b)
        self.assertIn("Charger too weak, 50%", page)
        self.assertIn("Graphics card running at full power (probably), 100%", page)
        self.assertIn("+2 W", page)                                     # from 75 W to 77 W, as shown

    def test_different_games_and_escaping(self):
        page = compare.html(summary(game="<b>A</b>"), summary(game="Game B", gpu_w=None, cpu_w=None, gpu_lim=None))
        self.assertNotIn("<b>A</b>", page)
        self.assertIn("&lt;b&gt;A&lt;/b&gt; vs Game B", page)
        self.assertIn("two different games", page)
        self.assertNotIn("None", page)


if __name__ == "__main__":
    unittest.main()
