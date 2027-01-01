"""docs/reading-the-code.md and the links between the documents: do they still match the code?"""
import ast
import contextlib
import glob
import io
import os
import random
import re
import tempfile
import unittest

from app import session
from tests import fake

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUIDE = "docs/reading-the-code.md"
PAGES = GUIDE, "docs/system-design.md", "README.md", "SECURITY.md", "AGENTS.md"


def read(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return f.read()


def section(title):
    return read(GUIDE).split("\n## %s\n" % title)[1].split("\n## ")[0]


def tree():
    """Every path in the list of files."""
    folders, out = [], []
    for line in section("The files").split("```")[1].splitlines()[2:]:
        found = re.match(r"([│ ]*)[├└]── (\S+)", line)
        if found:
            depth, name = len(found[1]) // 4, found[2]
            folders = folders[:depth] + [name]
            out.append("".join(folders))
    return out


def names(path):
    """What a file defines: `limiter`, `Tracker`, `Tracker.add`, `KNOWN`."""
    out = set()
    for x in ast.parse(read(path)).body:
        if isinstance(x, (ast.FunctionDef, ast.ClassDef)):
            out.add(x.name)
            out.update("%s.%s" % (x.name, y.name) for y in x.body if isinstance(y, ast.FunctionDef) and isinstance(x, ast.ClassDef))
        elif isinstance(x, ast.Assign):
            out.update(t.id for t in x.targets if isinstance(t, ast.Name))
    return out


def anchors(path):
    """The headings of a page, as GitHub turns them into links."""
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in re.findall(r"^#+ (.+)$", read(path), re.M)}


class Guide(unittest.TestCase):
    def test_every_file_is_listed(self):
        listed = tree()
        self.assertEqual(sorted(listed), sorted(set(listed)))
        for path in listed:
            self.assertTrue(os.path.exists(os.path.join(HERE, path)), "%s lists %s, which doesn't exist" % (GUIDE, path))
        for folder in ("app", "tests", "tools", "docs"):
            there = {folder + "/" + e.name for e in os.scandir(os.path.join(HERE, folder)) if e.is_file() and not e.name.startswith(".")}
            self.assertEqual(there - set(listed), set(), "please add these to the list of files in " + GUIDE)

    def test_every_name_exists(self):
        every = {"app/" + os.path.basename(p): None for p in glob.glob(os.path.join(HERE, "app", "*.py"))}
        every = {p: names(p) for p in [*every, "headroom.pyw", "tests/fake.py"]}
        known = set().union(*every.values())
        page = read(GUIDE)
        calls = set(re.findall(r"`([\w.]+)\(\)`", page))
        self.assertGreater(len(calls), 20)
        self.assertEqual(calls - known, set())
        placed = re.findall(r"`([\w.]+)(?:\(\))?` in \[([\w.]+)\]", page)
        self.assertGreater(len(placed), 20)
        for name, file in placed:
            path = next(p for p in every if p.endswith("/" + file) or p == file)
            self.assertIn(name, every[path], "%s looks for it in %s" % (GUIDE, path))
        constants = set(re.findall(r"`([A-Z][A-Z_]+)`", page))
        self.assertGreater(len(constants), 10)
        self.assertEqual(constants - known, set())

    def test_every_key_exists(self):
        s = fake.sample(0)
        outer, inner = section("What is in a sample").split("And within `game`:")
        keys = lambda text: {k for row in re.findall(r"^\| (`[^|]+) \|", text, re.M) for k in re.findall(r"`(\w+)`", row)}
        self.assertGreater(len(keys(outer)), 20)
        self.assertEqual(keys(outer) - set(s), {"code", "conf", "also"})         # which Tracker adds
        self.assertEqual(keys(inner) - set(s["game"]), set())
        for key, there in ("held", s["held"]), ("apps", fake.app("x")):          # these two have keys of their own, named beside them
            named = set(re.findall(r"`(\w+)`", re.search(r"^\| `%s` \|(.+)" % key, outer, re.M)[1]))
            self.assertGreater(len(named), 3)
            self.assertEqual(named - set(there), set(), key)

    def test_the_example(self):
        code = section("Trying your change").split("```python\n")[1].split("```")[0]
        said = io.StringIO()
        random.seed(1)
        with contextlib.redirect_stdout(said):
            exec(code, {})
        first, rest = said.getvalue().split("\n", 1)
        self.assertIn("# " + first, code)
        self.assertIn("one processor core", rest)

    def test_the_example_with_a_recording(self):
        code = section("Trying your change").split("```python\n")[2].split("```")[0]
        random.seed(1)
        with tempfile.TemporaryDirectory() as d, contextlib.chdir(d):
            t = session.Tracker(os.path.join("data", "sessions"))
            for s in fake.run(90, gpu=60, g={"thread": 0.97}) + fake.run(5, 190, game=False):
                t.add(s, fake.FACTS)
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                exec(code, {})
        self.assertEqual(said.getvalue(), "Test Game ('cpu_thread', 'high')\n")


class Links(unittest.TestCase):
    def test_every_link_leads_somewhere(self):
        for page in PAGES:
            links = re.findall(r"\]\((?!https?:)([^)#\s]*)(?:#([^)\s]+))?\)", read(page))
            for path, heading in links:
                with self.subTest(page=page, link=path + "#" + heading):
                    target = os.path.normpath(os.path.join(os.path.dirname(page), path)) if path else page
                    self.assertTrue(os.path.exists(os.path.join(HERE, target)))
                    if heading:
                        self.assertIn(heading, anchors(target))


if __name__ == "__main__":
    unittest.main()
