"""Opens the window on a hidden desktop with made-up samples. test_look runs this in processes of its own, because a
program can't leave a desktop on which it has a window:

    python -m tests.window click 1060 760       every page in every state, and a click on all there is to click
    python -m tests.window draw                 every page at many widths and two screen scales: no text may touch another
    python -m tests.window act                  what the pointer, the wheel, the keyboard and errors do

"draw plain" does it for a laptop without G-Helper, on which no page may speak of it.
"""
import ctypes as C
import os
import random
import shutil
import sys
import tempfile
import tkinter as tk

u = C.WinDLL("user32", use_last_error=True)
u.CreateDesktopW.restype = C.c_void_p
assert u.SetThreadDesktop(C.c_void_p(u.CreateDesktopW("HeadroomTest" + "".join(sys.argv[1:]), None, None, 0, 0x10000000, None)))

from app import games, ui                               # noqa: E402 - only after the desktop has changed
from tests.fake import FACTS, app, run                  # noqa: E402
from tests.test_ghelper import MODES                    # noqa: E402

LONG = "Call of Duty: Modern Warfare III - Campaign Remastered Edition"
APPS = [app("HandBrake", cpu=3.8, ram=2e9, io=9e8), app("brave", cpu=.4, gpu=18, vram=2.1e9, ram=5e9), app("battle.net", cpu=.2, ram=4e8),
        app("AVeryLongProgramNameThatNobodyShortened", cpu=.1, ram=3e8, vram=1e9, gpu=3)]
SIZE = "%sx%s" % tuple(sys.argv[2:4]) if len(sys.argv) > 3 else "1060x760"


def create_text(view, *at, text="", **how):
    i = tk.Canvas.create_text(view, *at, text=text, **how)
    view.written.append((i, text))
    return i


def delete(view, *what):
    view.written = []
    tk.Canvas.delete(view, *what)


ui.View.create_text, ui.View.delete = create_text, delete       # remembers what is written: asking Tk for it is slow
faults, opened, clicked = [], [], set()
folder = tempfile.mkdtemp()
os.startfile = opened.append
a = ui.App(folder, start=False)
a.root.report_callback_exception = lambda *e: faults.append(e)
copied = []                                             # the clipboard belongs to whoever runs this
a.root.clipboard_clear, a.root.clipboard_append = copied.clear, copied.append
PAGES = [p for p, _ in ui.PAGES]
PLAIN = sys.argv[-1] == "plain"
facts = dict(FACTS, ghelper=None if PLAIN else MODES)


def settle():
    a.root.update()


def feed(ss):
    for s in ss:
        a.tracker.add(dict(s, mode=None) if PLAIN else s, facts)
    a.tick()
    settle()


def words(view):
    return [(view.bbox(i), text) for i, text in view.written]


def check(*where):
    """No text may run over another or out of the window."""
    for view in (a.head, a.body):
        found, wide = sorted(words(view), key=lambda x: x[0][1]), view.winfo_width()
        if not found:
            faults.append((*where, "nothing drawn"))
        for i, (p, s) in enumerate(found):
            if PLAIN and "G-Helper" in s and a.page != "hardware":  # the hardware report says that it isn't running
                faults.append((*where, "speaks of G-Helper", s))
            if p[0] < 0 or p[2] > wide:
                faults.append((*where, "leaves the window", s))
            for q, r in found[i + 1:]:
                if q[1] >= p[3] - 3:
                    break
                if min(p[2], q[2]) - max(p[0], q[0]) > 1:
                    faults.append((*where, "touch", s, r))


def point(view, key, what="<Motion>"):
    """Brings a spot into view as a user would, and points at it or clicks it."""
    spot = next(x for x in view.hits if x[4] == key)
    x, y = (spot[0] + spot[2]) / 2, (spot[1] + spot[3]) / 2
    if view is a.body and not view.canvasy(0) <= y < view.canvasy(0) + view.winfo_height():
        view.yview_moveto(max(0, y - 100) / float(view.cget("scrollregion").split()[3]))
        settle()
    view.event_generate(what, x=int(x), y=int(y - view.canvasy(0)))
    settle()


def last_second():
    """Points at the last second of the chart."""
    x = next(x for x in a.body.hits if x[4] == "plot")
    a.body.event_generate("<Motion>", x=x[2] - 3, y=int((x[1] + x[3]) / 2 - a.body.canvasy(0)))
    settle()


def look_everywhere(state):
    below = a.below

    def show(page):
        a.below = below                                 # an earlier click may have changed it
        a.show(page)
        settle()

    for page in PAGES:
        show(page)
        check(state, page)
        for view in (a.head, a.body):
            show(page)
            for key in [x[4] for x in view.hits]:
                show(page)
                if not any(x[4] == key for x in view.hits):
                    continue
                point(view, key)
                if view.hot != key and not key.startswith(("app ", "pick ")):
                    faults.append((state, page, key, "does not feel the pointer", view.hot))
                check(state, page, "pointing at", key)
                if not key.startswith("pick "):
                    point(view, key, "<Button-1>")
                    clicked.add(key)
    a.below = below


def click():
    look_everywhere("empty")
    feed(run(30, 0, game=False, mode="Balanced", cpu=31.0, apps=APPS))
    look_everywhere("before")
    feed(run(140, 30, mode="Balanced", apps=APPS, g=lambda i: {"fps": None if 60 < i < 70 else 150 + i % 9, "thread": 0.97, "fg": not 80 < i < 90}))
    look_everywhere("game")
    for a.below in ("also", "before"):
        look_everywhere("game, " + a.below)
    feed(run(1, 170, gpu=None, gpu_w=None, gpu_lim=None, gpu_c=None, vram=None, vram_total=None, cpu_w=None, cpu_c=None, g={"fps": None, "thread": None}))
    a.below = "recent"
    look_everywhere("game, nothing to read")
    a.config.mark("launcher", False)
    feed(run(4, 175, game=False))
    assert a.page == "reports", a.page
    a.tracker.problem = "Something could not be saved."
    look_everywhere("after")
    print("clicked", sorted(clicked))
    for kinds in (("tab ",), ("metric ",), ("sort ",), ("app ",), ("open ",), ("theme ",), ("forget ", "pforget ")):
        if not any(k.startswith(kinds) for k in clicked):
            faults.append("clicked nothing of the kind: " + kinds[0])
    if not opened:
        faults.append("opened nothing")


def draw():
    feed(run(2, -10, game=False, mode="Balanced"))
    a.show("now")
    settle()
    check("first", "now")
    at = 0
    for name in (LONG, "Counter-Strike 2", "The Witcher 3: Wild Hunt - Complete Edition"):
        feed(run(70, at, mode="Balanced", g={"name": name, "exe": "x%d.exe" % at, "pid": 50 + at, "thread": 0.97}))
        feed(run(4, at + 70, game=False))
        at += 80
    a.config.mark("AVeryLongProgramNameThatNobodyShortenedBecauseItIsReal", False)
    feed(run(30, at, game=False, mode="Balanced", cpu=31.0, apps=APPS, gpu=22, vram=6.2e9))
    playing = (run(45, at + 30, mode="Turbo", boost=6, cpu_top=4800, apps=APPS, cpu=60.0, gpu_w=122.0, gpu_lim=130.0, cpu_w=45.0, cpu_c=95, gpu_c=84, gpu=98,
                   g={"name": LONG, "exe": "y.exe", "pid": 7, "fps": 1234, "thread": 0.85})
               + run(45, at + 75, mode="Balanced", boost=0, cpu_top=2650, apps=APPS, cpu=100.0, gpu_w=74.0, gpu_lim=125.0, cpu_w=115.0, cpu_c=100, gpu_c=100, gpu=60,
                     g={"name": LONG, "exe": "y.exe", "pid": 7, "fps": 980, "thread": 0.97}))
    for state, ss in (("before", []), ("game", playing)):
        if ss:
            feed(ss)
        for dots in (96, 144):
            a.dots = lambda n=dots: n
            a.rescale()
            for wide, high in [(560, 440), (1060, 440)] + [(x, 700) for x in (560, 610, 660, 720, 780, 853, 900, 960, 1010, 1060, 1200, 1900, 2560)]:
                a.root.geometry("%dx%d" % (wide * dots / 96, high * dots / 96))
                for page in PAGES:
                    for a.below in ("recent", "also", "before") if page == "now" and state == "game" and wide in (560, 853, 1060) else ("recent",):
                        if page == "reports" and wide == 2560:
                            a._sort_reports("fps")
                        a.show(page)
                        settle()
                        check(state, page, a.below, wide, high, dots)
                        if page == "reports":           # choosing two to compare, with all there is to click
                            a._toggle_compare()
                            for a.compared, n in (False, 0), (True, 0), (True, 2):
                                a.picked = [s["report"] for s in a.rows[:n]]
                                a.later()
                                settle()
                                check(state, "compare", a.compared, n, wide, high, dots)
                            a.show(page)
                            settle()
                            for s in a.rows:
                                point(a.body, "open " + s["report"])
                                check(state, page, "pointing at", s["game"], wide, dots)
                            a.body._leave(None)
                        if page == "programs":
                            point(a.body, next(x[4] for x in a.body.hits if x[4].startswith("app ")))
                            check(state, page, "pointing at the first", wide, dots)
                            a.body._leave(None)


def act():
    say = lambda: " | ".join(s for _, s in words(a.body))
    expect = lambda ok, what: None if ok else faults.append(what)

    feed(run(30, 0, game=False, apps=APPS))
    a.error = "A sensor could not be read: x"           # an error shows at once, and goes when it is over
    a.tick()
    settle()
    expect("could not be read: x" in say(), "an error is not shown")
    a.error = ""
    a.tick()
    settle()
    expect("could not be read: x" not in say(), "an error stays")

    a.show("settings")
    settle()
    point(a.body, "newer", "<Button-1>")
    expect(opened[-1] == "https://github.com/Riley-Ward/headroom/releases/latest", "the link to newer versions has something in it")

    def gone(path):
        raise FileNotFoundError(2, "gone")
    os.startfile, before = gone, os.startfile           # a click that fails says so, until the page changes
    a.show("settings")
    settle()
    point(a.body, "Open the folder", "<Button-1>")
    expect("The folder could not be opened" in say(), "a dead click")
    a.show("programs")
    settle()
    expect("could not be opened" not in say(), "a click's error stays on other pages")
    os.startfile = before

    point(a.body, "app brave")                          # the link stays where it is while the order changes
    point(a.body, "pick brave")
    spot = lambda: next((x[:4] for x in a.body.hits if x[4] == "pick brave"), None)
    old = spot()
    feed(run(12, 30, game=False, apps=[app("brave", cpu=9), app("HandBrake", cpu=.1), app("new", cpu=5)]))
    expect(old and spot() == old, "the link moved away from the pointer")
    a.tracker.discard = 77
    a.body.event_generate("<Button-1>", x=old[0] + 9, y=old[1] + 9)
    settle()
    expect(a.config.d["always"] == ["brave"] and a.page == "now", "the click chose nothing")
    expect(a.tracker.discard is None, "a program called a game would still lose its record")
    a._forget("brave")

    many = [app("p%02d" % i, cpu=3 - i / 20) for i in range(50)]
    feed(run(12, 42, game=False, apps=many))
    a.show("programs")                                  # after the wheel, what is lit is what is under the pointer
    settle()
    point(a.body, "app p05")
    a._scroll(3)
    settle()
    x, y = a.body.mouse
    under = [h[4] for h in a.body.hits if h[0] <= x < h[2] and h[1] <= y < h[3]]
    expect(a.body.canvasy(0) > 0 and a.body.hot in under and a.body.hot != "app p05", "lit is not what is under the pointer")
    a.body._leave(None)

    a.show("programs")                                  # by keyboard
    for _ in range(40):
        a._focus(1)
        if a.focused == "app p03":
            break
    settle()
    expect("This is my game" in say(), "the keyboard does not show the link")
    a._press(None)
    settle()
    expect(a.config.d["always"] == ["p03"], "Enter chose nothing")
    a._forget("p03")

    feed(run(90, 54, apps=APPS))                        # more than a minute recorded: two clicks, and leaving takes the first back
    game = a.tracker.view["sample"]["game"]
    a.show("programs")
    settle()
    link = "pick " + game["name"]
    for leave in (True, False):
        point(a.body, "app " + game["name"])
        point(a.body, link, "<Button-1>")
        expect(a.sure and not a.tracker.discard and "Click again" in say(), "one click deletes a record")
        check("sure")
        if leave:
            a.body._leave(None)
            settle()
            expect(not a.sure, "the first click still counts after leaving")
    point(a.body, link, "<Button-1>")
    expect(a.tracker.discard == game["pid"] and a.config.d["never"] == [games.stem(game["exe"]).lower()], "two clicks don't deny")

    a._forget(games.stem(game["exe"]).lower())
    feed(run(90, 150, apps=APPS, g={"pid": 9001, "name": "Delete Me"}))
    feed(run(4, 240, game=False))                       # finish the game so Reports has a saved report to test two-click delete
    a.show("reports")
    settle()
    expect(len(a.rows) >= 1, "no saved report to delete")
    rep = a.rows[0]["report"]
    rdel = "pick rdel " + rep
    for leave in (True, False):
        point(a.body, "open " + rep)
        point(a.body, rdel, "<Button-1>")
        expect(a.sure_report == rep and os.path.exists(rep) and ("Click again" in say() or "Again?" in say()), "one click deleted a report")
        check("sure_report")
        if leave:
            a.body._leave(None)
            settle()
            expect(not a.sure_report, "first report delete click survived leaving")
    point(a.body, rdel, "<Button-1>")
    settle()
    expect(not os.path.exists(rep) and not os.path.exists(rep[:-5] + ".json") and not os.path.exists(rep[:-5] + ".jsonl.gz"),
           "two clicks didn't delete the report and its sidecars")

    feed(run(90, 250, apps=APPS, g={"pid": 9002, "name": "Game A"}))
    feed(run(4, 340, game=False))
    feed(run(90, 350, apps=APPS, g={"pid": 9003, "name": "Game B"}))
    feed(run(4, 440, game=False))
    a.show("reports")
    settle()
    expect(len(a.rows) >= 2, "expected at least 2 saved reports for compare test, got %d" % len(a.rows))
    point(a.body, "compare toggle", "<Button-1>")
    above = lambda: " | ".join(s for _, s in words(a.head))
    expect(a.compare_mode and "Pick two reports" in above(), "compare mode didn't activate")
    point(a.body, "open " + a.rows[0]["report"], "<Button-1>")
    point(a.body, "open " + a.rows[1]["report"], "<Button-1>")
    check("compare_picked")
    expect(len(a.picked) == 2 and "Compare selected" in above(), "didn't select 2 reports")
    before_open = len(opened)
    point(a.head, "compare go", "<Button-1>")
    expect(not a.compare_mode and len(opened) == before_open + 1 and os.path.exists(opened[-1]), "comparison HTML wasn't created and opened")
    expect(opened[-1].endswith("_Game-A-vs-Game-B.html"), "a comparison's file doesn't say which games it's about")
    expect("Compare selected" not in above() and "Pick two" not in above(), "the row for comparing stays")
    for picked in 0, 2:                                 # the ones already made are one click away
        point(a.body, "compare toggle", "<Button-1>")
        for s in a.rows[:picked]:
            point(a.body, "open " + s["report"], "<Button-1>")
        point(a.head, "compare folder", "<Button-1>")
        expect(opened[-1] == a.comparisons and os.path.isdir(a.comparisons), "earlier comparisons can't be opened")
        opened[-1] = ""
        check("compare_again")
        point(a.head, "compare cancel", "<Button-1>")
        expect(not a.compare_mode, "comparing can't be cancelled")

    order = lambda: [next(s["game"] for s in a.rows if "open " + s["report"] == x[4]) for x in a.body.hits if x[4].startswith("open ")]
    expect(order()[:2] == ["Game B", "Game A"], "the newest report isn't on top")
    point(a.body, "rsort game", "<Button-1>")
    expect(order()[:2] == ["Game A", "Game B"], "reports can't be sorted by game")
    rows, kinds = a.rows, [("B", "Frame cap", 5), ("A", "Frame cap", 9), ("C", None, 7), ("a", "All of it", 1)]
    a.rows = [dict(rows[0], game=g, start=at, report="%s.html" % at, judged=99 if t else 0, limits=[dict(rows[0]["limits"][0], title=t, share=1.0)])
              for g, t, at in kinds]
    for how, wanted in ("game", "AaBC"), ("finding", "aABC"), ("started", "ACBa"):      # alike ones newest first, and what can't be judged last
        a._sort_reports(how)
        a.later()
        settle()
        expect("".join(order()) == wanted, ("sorted by", how, order()))
    a.rows = rows

    edges = set()                                       # several reports can be deleted without chasing the link
    a.rows = [dict(s, game=s["game"] + " with a longer name" * n) for n, s in enumerate(a.rows)]
    a.later()
    settle()
    for s in a.rows:
        point(a.body, "open " + s["report"])
        edges.add(next(x[2] for x in a.body.hits if x[4] == "pick rdel " + s["report"]))
    expect(len(edges) == 1, ("Delete moves from row to row", edges))
    a.show("reports")
    settle()

    titles = lambda: [s.lstrip("↓ ") for _, s in words(a.body) if s.lstrip("↓ ") in ("Mode", "Started", "Played", "Frame rate")]
    expect("Mode" not in titles(), "an empty column for the mode")
    rows, a.rows = a.rows, [dict(s, modes=[{"name": "Balanced"}]) for s in a.rows]
    for wide, shown in (1060, True), (800, False), (1060, True):
        a.root.geometry("%dx760" % wide)
        a.later()
        settle()
        expect(("Mode" in titles()) == shown and "Started" in titles(), ("columns", wide, titles()))
    a.rows = rows
    a.root.geometry(SIZE)
    settle()

    expect(a.fresh and "report is ready" in say(), "a new report is not announced")
    places = lambda: [round(a.body.winfo_rooty() + x[1] - a.body.canvasy(0)) for x in a.body.hits if x[4].startswith("open ")]
    was = places()
    point(a.body, "compare toggle", "<Button-1>")
    expect(a.compare_mode and was and places() == was, "the list moves when two are to be compared")
    point(a.head, "compare cancel", "<Button-1>")
    point(a.body, "open " + next(s["report"] for s in a.rows if s["report"] != a.fresh), "<Button-1>")
    expect(a.fresh and "report is ready" in say(), "reading another report ends the announcement")
    newest = a.fresh
    point(a.body, "fresh open", "<Button-1>")
    expect(opened[-1] == newest, "the announcement doesn't open the report")
    expect(not a.fresh and "report is ready" not in say(), "a report stays new after it was opened")

    feed(run(90, 450, apps=APPS, g={"pid": 9004, "name": "Game C"}))            # the bars say of when they are
    expect("In use now" in say() and "Just before" not in say(), "the bars don't say that they are of now")
    expect("Point at the chart to read a moment." in say() and "switched away" not in say(), "nothing says that the chart can be read")
    feed(run(8, 540, apps=APPS, gpu=12, gpu_w=31.0, g={"pid": 9004, "name": "Game C", "fg": False, "fps": None}))
    expect("Just before" in say() and "In use now" not in say(), "old numbers are shown as those of now")
    expect("Card 97%" in say() and "Card 12%" not in say() and "from just before you switched away" in say(), "the bars and the numbers below them disagree")
    point(a.body, "plot")
    expect("ago" in say() and "Point at the chart" not in say(), "the chart doesn't say what it's pointed at")
    last_second()
    expect("Card 12%" in say(), "the desktop's numbers can't be read any more")
    a.body._leave(None)
    a.show("programs")
    settle()
    expect("click “This is not a game”" in say(), "nothing says how to correct Headroom")
    a.show("now")
    settle()
    feed(run(4, 550, game=False))

    a.show("settings")                                  # the hardware report: all of it on the page before any of it is copied
    settle()
    expect("Ctrl+1" in say(), "nothing says which keys there are")
    point(a.body, "share", "<Button-1>")
    page = say()
    expect(a.page == "hardware" and not copied, "the report was copied before it was read")
    point(a.body, "share copy", "<Button-1>")
    expect(copied and all(v in page and v in copied[0] for _, rows in a.shared for row in rows for v in row), "copied isn't what was shown")
    feed(run(1, 560, game=False, cpu=77.0))
    point(a.body, "share copy", "<Button-1>")
    expect("77%" not in say() + copied[0], "the report changed while it was being read")
    point(a.body, "share form", "<Button-1>")
    expect(opened[-1] == "https://github.com/Riley-Ward/headroom/issues/new?template=hardware.yml", "the form's link has something in it")
    for again in (lambda: point(a.body, "share again", "<Button-1>"), lambda: a._refresh(None)):
        point(a.body, "share copy", "<Button-1>")
        expect("Copied" in say(), "copying the report isn't confirmed")
        again()
        settle()
        expect("Copied" not in say() and "Copy the report" in say(), "a new report is called copied before it is")
    a.show("now")
    point(a.head, "tab hardware", "<Button-1>")
    expect(a.page == "hardware" and "77%" in say(), "its tab doesn't take new readings")
    expect("work on more laptops" in say(), "a laptop isn't called one")
    feed(run(1, 561, game=False, batt=None))
    a.show("hardware")
    settle()
    expect("work on more PCs" in say() and "laptop" not in say().replace("Laptop GPU", ""), "a PC without a battery is called a laptop")
    for n in range(len(ui.PAGES)):                      # by keyboard through all the tabs and back to this one
        a.root.event_generate("<Control-Tab>")
        settle()
        expect(a.page == PAGES[(PAGES.index("hardware") + n + 1) % len(PAGES)], "Ctrl+Tab misses a page")

    for n in range(2):
        feed(run(90, 700 + 100 * n, apps=APPS, g={"pid": 9100 + n, "name": "By key %d" % n}))
        feed(run(4, 790 + 100 * n, game=False))
    a.show("reports")                                   # the same by keyboard
    settle()
    first, second = [s["report"] for s in a.rows[:2]]
    a._delete(None)
    expect(not a.sure_report, "Delete does something without a chosen report")
    a.focused, hits, a.body.hits = "open " + first, a.body.hits, []             # chosen, but not on the page yet
    a._delete(None)
    a.focused, a.body.hits = None, hits
    expect(not a.sure_report, "Delete works on a row that isn't on the page")
    while a.focused != "open " + first:
        a._focus(1)
    a._delete(None)
    settle()
    expect(a.sure_report == first and os.path.exists(first) and ("Click again" in say() or "Again?" in say()), "one key deleted a report")
    a._escape(None)
    settle()
    expect(not a.sure_report and a.page == "reports", "Escape doesn't take it back")
    while a.focused != "open " + first:
        a._focus(1)
    a._delete(None)
    settle()
    a._delete(None)
    settle()
    expect(not os.path.exists(first) and os.path.exists(second), "the key deleted the wrong thing")
    expect(a.focused == "open " + second, "the keyboard lost its place")
    a._delete(None)
    a._delete(None)
    a._escape(None)
    rows, a.rows = a.rows, [dict(a.rows[0], report="x%d.html" % n) for n in range(ui.MOST + 5)]
    a.later()
    settle()
    expect("%d saved games, %d shown" % (ui.MOST + 5, ui.MOST) in say(), "reports are left out without a word")
    a.rows = rows

    a.config.d["always"] = ["known%02d" % n for n in range(15)]
    a.show("programs")
    settle()
    expect("3 more in Settings" in say(), "corrections are left out without a word")
    a.config.d["always"] = []

    def broken(*_):
        raise OSError("GDI+ made no picture")
    works, ui.ink.picture = ui.ink.picture, broken      # the chart without GDI+
    feed(run(90, 1000, apps=APPS, g={"pid": 9200, "name": "Plain"}))
    a.show("now")
    settle()
    lines = [i for i in a.body.find_all() if a.body.type(i) == "line"]
    expect(a.drawn[1] is None and len(lines) >= 4, "no chart without GDI+")
    check("plain chart")
    ui.ink.picture = works
    feed(run(4, 1090, game=False))

    for n, (rate, named) in enumerate(((140, "one processor core full"), (None, "one processor core or a frame cap"))):
        feed(run(90, 1100 + 100 * n, apps=APPS, gpu=60, g=lambda i: {"pid": 9300 + n, "name": "Core %d" % n, "thread": .97, "fps": rate and rate + random.uniform(-9, 9)}))
        a.show("now")
        settle()
        point(a.body, "plot")
        last_second()
        expect("limited by: " + named in say(), "the chart doesn't say " + named)
        a.body._leave(None)
        feed(run(4, 1190 + 100 * n, game=False))

    a.root.report_callback_exception = a._fault         # a failing page leaves a trace, but only one
    a.draw_settings = lambda *_: 1 / 0
    told = set()
    for _ in range(3):
        a.show("settings")
        settle()
        a.root.after(1, lambda: a.draw_settings())      # and by another way
        a.root.after(20, a.root.quit)
        a.root.mainloop()
        told.add(a.oops)
    with open(os.path.join(folder, "error.log"), encoding="utf-8") as f:
        expect(f.read().count("ZeroDivisionError") == 1, "a failure is not logged once")
    expect(any(os.path.join(folder, "error.log") in t for t in told), "the message doesn't say where the details are")
    a.page = "now"


random.seed(3)
a.root.geometry(SIZE)
settle()
{"click": click, "draw": draw, "act": act}[sys.argv[1]]()
a.tracker.close()
a.quit()
shutil.rmtree(folder)
print("faults", len(faults), *faults[:12], sep="\n")
sys.exit(bool(faults))
