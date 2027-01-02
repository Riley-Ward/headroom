"""Opens the Linux window with a made-up laptop, on a screen that nobody sees. test_live_linux starts it there:

    python -m tests.window_linux 1.5            every page in every state and at many widths, on a screen with that scale, and a click on all there is to click
"""
import ctypes as C
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
import tkinter as tk
from unittest import mock

if os.environ.get("HEADROOM_HIDDEN") != "1":
    sys.exit("This opens many windows. tests.test_live_linux runs it on a screen that nobody sees.")
SCALE = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0


def tell_scale():
    """As KDE does it: a line among the X server's resources, which Tk and the font library read for themselves."""
    x = C.CDLL("libX11.so.6")
    x.XOpenDisplay.restype, x.XDefaultRootWindow.restype = C.c_void_p, C.c_ulong
    x.XDefaultRootWindow.argtypes = x.XCloseDisplay.argtypes = [C.c_void_p]
    x.XChangeProperty.argtypes = [C.c_void_p, C.c_ulong, C.c_ulong, C.c_ulong, C.c_int, C.c_int, C.c_char_p, C.c_int]
    x.XSetCloseDownMode.argtypes = [C.c_void_p, C.c_int]
    d, said = x.XOpenDisplay(None), b"Xft.dpi:\t%d\n" % round(96 * SCALE)
    x.XChangeProperty(d, x.XDefaultRootWindow(d), 23, 31, 8, 0, said, len(said))            # RESOURCE_MANAGER, STRING, replace
    x.XSetCloseDownMode(d, 1)                           # the server starts afresh when its last program leaves, unless something stays
    x.XCloseDisplay(d)


if SCALE != 1:
    tell_scale()

from app import desktop, linux, rules, sampler, screens, ui         # noqa: E402
from tests.test_linux import CARD, LEGION, Library, Made, stat, steam_game          # noqa: E402
from tests.test_screens import GAME as WINDOW, Desk, at             # noqa: E402

faults, opened, fails, clock = [], [], [], [5000.0]
progs = {}
NAMES = dict(enumerate(("firefox", "steam", "kwin_wayland", "a-very-long-program-name-that-nobody-shortened", "Web Content"), 800))
for pid, name in NAMES.items():
    progs["/proc/%d/stat" % pid], progs["/proc/%d/statm" % pid] = stat(pid, name, 0), "900000 %d 900 1 0 1 0" % (pid * 90)
progs["/proc/2/stat"] = stat(2, "kworker/0:1", 0, flags=0x208040)
made = Made({**LEGION, **progs, CARD + "/power/control": "auto"})


TITLE = "The Longest Name of Any Game That Was Ever Sold on Steam: Game of the Year Edition"
GAME = steam_game(1245620, TITLE, [(9001, "steam-launch-wr", 9000, 1), (9002, "wineserver", 9000, 400), (9100, "GameThread", 9001, 9000)])
GAME["/proc/9100/task/9100/stat"] = stat(9100, "GameThread", 0)


class Lib(Library):
    def __getattr__(self, name):
        w = 60 + 40 * math.sin(clock[0] / 23)
        self.NUMBERS = {**Library.NUMBERS, "nvmlDeviceGetPowerUsage": int(w * 1000), "nvmlDeviceGetTemperature": int(55 + w / 6)}
        return super().__getattr__(name)


def readings(n, fps=0, seen=True, **changes):
    """That many seconds of the made-up laptop, through the real sampler and a made-up desktop. seen: does the X server know the game's window?"""
    out, desk = [], Desk()
    if not seen:
        desk.managed = []
    desk.front = WINDOW if fps else 0
    made.files.update(changes)
    with mock.patch("time.monotonic", lambda: clock[0]), mock.patch("time.time", lambda: 1.7e9 + clock[0]), at(desk), \
            mock.patch.object(screens, "modes", return_value={"eDP-1": (2560, 1600, 165.0)}):
        s = sampler.Sampler()
        for _ in range(n + 1):
            clock[0] += 1
            t = int(clock[0])
            if made.files:
                made.files["/proc/stat"] = "cpu  %d 0 0 %d 0 0 0 0 0 0" % (t * 700, t * 900)
                made.files.update({"/proc/%d/stat" % pid: stat(pid, name, (t - 4000) * (pid - 795) * 5) for pid, name in NAMES.items()})
                made.files["/proc/2/stat"] = stat(2, "kworker/0:1", (t - 4000) * 30, flags=0x208040)
                if not seen:
                    made.files["/proc/9100/task/9100/stat"] = stat(9100, "GameThread", int((t - 4000) * .97 * 10 ** 7) // linux.TICK)
            s.frames.foreground()                       # has an answer, so all that was asked before is done
            desk.show(WINDOW, int(fps + t * 7 % 23) if fps else 0)
            x = s.read()
            if x:
                out.append((x, s.facts()))
        s.frames.close()
    return s, out


def expect(true, what):
    if not true:
        faults.append(what)


def create_text(view, *at, text="", **how):
    i = tk.Canvas.create_text(view, *at, text=text, **how)
    view.written.append((i, text))
    return i


def delete(view, *what):
    view.written = []
    tk.Canvas.delete(view, *what)


def settle():
    a.root.update()
    a.root.update()


def feed(s, ss):
    a.loop = mock.Mock(sampler=s)
    for x, facts in ss:
        a._sink(x, facts)
    a.shared = None
    a.tick()
    settle()


def say():
    return "\n".join(t for view in (a.head, a.body) for _, t in view.written)


def check(*where):
    """No text may run over another or out of the window, and nothing may speak of what isn't there on Linux."""
    for view in (a.head, a.body):
        found, wide = sorted(((view.bbox(i), t) for i, t in view.written if t), key=lambda x: x[0][1]), view.winfo_width()
        expect(found, (*where, "nothing drawn"))
        for i, (p, s) in enumerate(found):
            for word in ("Windows", "G-Helper", "None,", "not running", "Something went wrong"):
                expect(word not in s.replace("With a Windows game", ""), (*where, "speaks of " + word, s))
            expect(p[0] >= 0 and p[2] <= wide, (*where, "leaves the window", s))
            for q, r in found[i + 1:]:
                if q[1] >= p[3] - 3 * SCALE:
                    break
                expect(min(p[2], q[2]) - max(p[0], q[0]) <= 1, (*where, "touch", s, r))


def every_page(state, widths):
    for w in widths:
        a.root.geometry("%dx%d" % (a.px(w), a.px(700)))
        settle()
        for page in PAGES:
            a.show(page)
            settle()
            expect(abs(a.body.winfo_width() / a.scale - w) < 3, ("not as wide as asked", w, a.body.winfo_width()))
            check(state, page, w)


def press(key):
    view, x = next(((v, x) for v in (a.head, a.body) for x in v.hits if x[4] == key), (None, None))
    if not x:
        return faults.append(("nothing to click", key, [x[4] for x in a.head.hits + a.body.hits]))
    for what in ("<Motion>", "<Button-1>"):
        view.event_generate(what, x=int((x[0] + x[2]) / 2), y=int((x[1] + x[3]) / 2 - view.canvasy(0)))
        settle()


def point(name):
    """Moves the pointer onto a program's row, and says which button is there then."""
    x = next((x for x in a.body.hits if x[4] == "app " + name), None)
    if not x:
        return faults.append(("no such program", name))
    a.body.event_generate("<Motion>", x=int(x[0] + 5), y=int((x[1] + x[3]) / 2 - a.body.canvasy(0)))
    settle()
    return next((t for _, t in a.body.written if t.startswith(("This is", "Click again"))), None)


def said():
    """The user's corrections, on the disk as well."""
    with open(os.path.join(folder, "config.json"), encoding="utf-8") as f:
        d = json.load(f)
    expect(all(d[k] == a.config.d[k] for k in ("always", "never")), ("a correction wasn't saved", d, a.config.d))
    return d["always"], d["never"]


def forget_all():
    a.config.d["always"], a.config.d["never"], a.sure = [], [], None
    a.config.save()
    a.tracker.set_discard(None)


def click_everything(state):
    for page in PAGES:
        for view in (a.head, a.body):
            a.show(page)
            settle()
            for key in [x[4] for x in view.hits]:
                a.show(page)
                settle()
                spot = next((x for x in view.hits if x[4] == key), None)
                if spot is None:
                    continue
                x, y = (spot[0] + spot[2]) / 2, (spot[1] + spot[3]) / 2
                if view is a.body:
                    view.yview_moveto(max(0, y - 100) / float(view.cget("scrollregion").split()[3]))
                    settle()
                for what in ("<Motion>", "<Button-1>"):
                    view.event_generate(what, x=int(x), y=int(y - view.canvasy(0)))
                    settle()
                check(state, page, "clicked", key)


ui.View.create_text, ui.View.delete = create_text, delete
folder = os.path.join(tempfile.mkdtemp(), "not there yet")
home = tempfile.mkdtemp()
os.environ["XDG_CONFIG_HOME"] = home
PAGES = [p for p, _ in ui.PAGES]
lock = desktop.OnlyOne(home)
expect(lock.first(), "the first window isn't the first")
copied = []
with mock.patch.object(linux, "files", made), mock.patch.object(linux.C, "CDLL", mock.Mock(side_effect=lambda name: Lib())) as load:
    awake, first = readings(310)
    playing, third = readings(70, fps=90, **GAME)
    for path in GAME:
        del made.files[path]
    asleep, second = readings(8, **{CARD + "/power/runtime_status": "suspended"})
    _, fourth = readings(100, fps=60, **GAME, **{CARD + "/power/runtime_status": "active", "/sys/firmware/acpi/platform_profile": "balanced"})
    for path in GAME:
        del made.files[path]
    _, fifth = readings(8)
    wayland, sixth = readings(45, seen=False, **GAME)
with mock.patch.object(linux, "files", made), mock.patch.object(desktop, "open_path", lambda path, failed: opened.append(path) or fails.append(failed)):
    a = ui.App(folder, start=False, lock=lock)
    a.root.report_callback_exception = lambda *e: (faults.append(repr(e[1])), a._fault(*e))
    a.root.clipboard_clear, a.root.clipboard_append = lambda: None, copied.append
    settle()
    expect(abs(a.scale - SCALE) < 0.02, ("scale", a.scale))
    line = a.font(14).metrics("linespace") / a.scale
    expect(15 <= line <= 24, ("text isn't as large as it should be", line))        # with the scale counted twice, it's far more
    every_page("empty", (560, 1060))
    feed(awake, first)
    every_page("awake", (560, 640, 779, 780, 899, 900, 1060, 1600))
    a.root.geometry("%dx%d" % (a.px(1060), a.px(700)))
    settle()
    click_everything("awake")
    a.show("programs")
    settle()
    can = {n: point(n) for n in ("firefox", "steam", "Web Content", "kwin_wayland", "Linux kernel")}
    expect([n for n in can if can[n] == "This is my game"] == ["firefox", "Web Content"], ("what can be chosen", can))         # with Steam, all that it starts would be one game
    a.config.d["always"] = ["known%02d" % n for n in range(9)] + ["a-very-long-pro"]
    a.config.d["never"] = [TITLE.lower(), "x", "gamethread", "soundpad", "y"]
    every_page("corrected", (560, 779, 780, 1060, 1360, 1600))
    a.show("programs")
    settle()
    expect("3 more in Settings" in say(), ("corrections are left out without a word", say()))
    forget_all()
    a.root.geometry("%dx%d" % (a.px(1060), a.px(700)))
    settle()

    expect("Early version for Linux" in say(), "it doesn't say that it's an early version")
    expect("“This is my game” if Headroom missed it" in say(), ("the page doesn't say how to choose a game", say()))
    point("firefox")
    press("pick firefox")
    expect(said() == (["firefox"], []) and a.page == "now" and a.loop.sampler.finder.said == (frozenset(), {"firefox"}, "firefox"), ("the click chose nothing", said()))
    a.show("settings")
    settle()
    expect("Your corrections" in say() and "is a game" in say() and "firefox" in say(), ("the correction isn't in the settings", say()))
    press("forget firefox")
    expect(said() == ([], []) and a.loop.sampler.finder.said == (frozenset(), frozenset(), None), ("the correction isn't forgotten", said()))
    a.show("now")
    settle()
    expect("start your game. Headroom finds games from Steam by itself" in say(), "it doesn't say how it goes on")
    a.show("settings")
    settle()
    expect("finds only games from Steam by itself" in say() and "no reports" not in say(), "it doesn't say what is missing")
    expect(os.path.join(folder, "sessions") in say() and "If you choose another game or correct Headroom under Programs" in say(), ("the settings don't say where the reports are", say()))
    expect(any("CachyOS" in x for x in copied) and os.path.join(folder, "sessions") in copied, ("the report or the path wasn't copied", copied))
    expect(any(x.startswith(ui.HOME) for x in opened) and all(x.startswith((ui.HOME, folder)) for x in opened), ("opened", opened))
    a.show("reports")
    settle()
    expect("No reports yet" in say(), "it doesn't say that there are no reports yet")
    expect("Now Programs Reports Hardware Settings".split() == say().split("\n")[:5], ("not all pages", say()))

    for key, want in (("<Tab>", True), ("<ISO_Left_Tab>", True)):       # the keyboard and the wheel, as the X server names them
        a.focused = None
        a.root.focus_force()
        a.root.event_generate(key)
        settle()
        expect((a.focused is not None) == want, (key, a.focused))
    a.show("hardware")
    settle()
    a.body.yview_moveto(0)
    a.root.event_generate("<Button-5>")
    settle()
    down = a.body.canvasy(0)
    a.root.event_generate("<Button-4>")
    settle()
    expect(down > 0 and a.body.canvasy(0) < down, ("the wheel", down, a.body.canvasy(0)))

    a.show("programs")
    feed(playing, third)                                # a game opens: its page comes to the front
    v = a.tracker.view
    expect(a.page == "now" and TITLE[:20] in say(), ("the game isn't shown", a.page, say()))
    expect(v["code"] in ("gpu_full", "gpu_power") and rules.SAY[v["code"]][0] in say() and v["main"]["advice"] in say(), ("no verdict", v["code"], say()))
    expect(re.search(r"^(9\d|1[01]\d) fps", say(), re.M), ("no frame rate", say()))
    expect(a.drawn[1] is not None, "no chart")
    expect(a.metric == 0 and "Limited by the graphics card" in say(), ("the chart doesn't show the frame rate", a.metric))
    every_page("game", (560, 779, 780, 1060, 1600))
    a.root.geometry("%dx%d" % (a.px(1060), a.px(700)))
    settle()
    click_everything("game")
    forget_all()
    a.root.geometry("%dx%d" % (a.px(1340), a.px(700)))              # the most room for names: from 1360 on, there is a column beside them
    a.show("programs")
    settle()
    rows = [t for _, t in a.body.written]
    expect(any(t.startswith(TITLE[:30]) for t in rows), ("the game has no row", rows))
    expect("the game" in rows, ("the game's row doesn't say so", rows))
    expect("Linux kernel" in rows and "with its drivers" in rows, ("the kernel's own work isn't named", rows))
    expect("firefox" in rows, ("another program is missing", rows))
    expect("wineserver" not in rows, ("the game's own programs aren't counted with it", rows))
    expect(point(TITLE) == "This is not a game", ("the game can't be denied", say()))
    press("pick " + TITLE)                              # there's more than a minute in its record, so one click only asks
    expect(said() == ([], []) and "Click again: this deletes the" in say(), ("one click denies the game", said(), say()))
    press("pick " + TITLE)
    expect(said() == ([], [TITLE.lower()]) and a.tracker.discard == 9100, ("two clicks don't deny the game", said()))
    a.loop.sampler.finder.denied = {"gamethread": TITLE.lower()}        # as the finder has it a second later
    a.choose("GameThread")
    expect(said() == ([], []) and a.tracker.discard is None and a.loop.sampler.finder.said[2] == TITLE.lower(), ("the game doesn't come back", said()))
    a.root.geometry("%dx%d" % (a.px(1060), a.px(700)))
    feed(asleep, second)                                # it closes: its report is there, and the page with it comes to the front
    expect(a.page == "reports" and "report is ready" in say() and TITLE[:20] in say(), ("no report after the game", a.page, say()))
    every_page("asleep", (560, 1060))
    a.show("now")
    settle()
    expect("start your game." in say() and TITLE[:20] not in say(), "the game is still there after it closed")
    expect("Nothing uses the graphics card" in say(), "it doesn't say why the card shows nothing")

    a.show("now")
    even = [({**x, "gpu": 62, "game": x["game"] and {**x["game"], "fps": 60.0}}, {**f, "refresh": (2560, 1600, 60, 165)}) for x, f in fourth]
    feed(playing, even)                                 # the same game again, in another power mode, and held at 60 fps
    v = a.tracker.view
    expect(a.page == "now" and v["mode"] == "game", ("the second game", a.page))
    expect(v["code"] == "cap" and "Your screen can do 165 Hz" in v["main"]["advice"] and "such as Elden Ring" in v["main"]["advice"] and v["main"]["advice"] in say(), ("the cap", v["code"], say()))
    every_page("capped", (560, 779, 780, 1060, 1600))
    feed(asleep, fifth)
    expect(len(a.rows) == 2 and all(TITLE == s["game"] and s["steam"] == "1245620" for s in a.rows), ("not two reports", a.rows))
    a.root.geometry("%dx%d" % (a.px(1340), a.px(700)))
    settle()
    expect("Performance" in say() and "Balanced" in say(), ("the list doesn't show the power modes", say()))
    every_page("reports", (560, 640, 779, 780, 900, 1060, 1179, 1180, 1340, 1600))
    a.root.geometry("%dx%d" % (a.px(1060), a.px(700)))
    settle()
    del opened[:], fails[:]
    newest, first = (s["report"] for s in a.rows)

    a.show("reports")
    settle()
    press("open " + newest)
    expect(opened == [newest] and "report is ready" not in say(), ("the report doesn't open", opened))
    for name, verdict in ((first, "The graphics card was fully used"), (newest, "A frame cap set the frame rate")):
        with open(name, encoding="utf-8") as f:
            page = f.read()
        expect(verdict in page, ("the report says something else", verdict))
        expect("as the X server counts them" in page and "Windows" not in page, ("the report speaks of another system", verdict))
        expect(("such as Elden Ring, never go above 60 fps" in page) == (name == newest), ("the limit of some games", verdict))
    if fails:
        fails[0]("this desktop knows no program for it")                # as it comes from xdg-open, a moment later
        a.tick()
        settle()
        expect("The report could not be opened: this desktop knows no program for it" in say(), "a report that can't be shown just does nothing")
    a.show("reports")
    settle()
    press("compare toggle")
    press("open " + newest)
    press("open " + first)
    press("compare go")
    expect(len(opened) == 2 and opened[1].startswith(os.path.join(folder, "comparisons")) and os.path.exists(opened[1]), ("no comparison", opened))
    if len(opened) == 2:
        with open(opened[1], encoding="utf-8") as f:
            page = f.read()
        expect("Balanced" in page and "Performance" in page and "Windows" not in page, "the comparison doesn't show the power modes")
    a.show("reports")
    settle()
    press("reports folder")
    expect(opened[-1] == a.records, ("the folder doesn't open", opened))
    a.show("reports")
    settle()
    x = next(x for x in a.body.hits if x[4] == "open " + first)
    a.body.event_generate("<Motion>", x=int((x[0] + x[2]) / 2), y=int((x[1] + x[3]) / 2 - a.body.canvasy(0)))
    settle()
    press("pick rdel " + first)
    expect(os.path.exists(first) and ("Click again" in say() or "Again?" in say()), "one click deletes a report")
    press("pick rdel " + first)
    expect(not os.path.exists(first) and len(os.listdir(a.records)) == 3, ("two clicks don't delete it", os.listdir(a.records)))

    a.config.d["theme"] = "windows"
    for back, colors in (("35,38,41", ui.look.DARK), ("239,240,241", ui.look.LIGHT)):       # the desktop's colours change while Headroom is open
        made.files[home + "/kdeglobals"] = "[Colors:Window]\nBackgroundAlternate=1,2,3\nBackgroundNormal=%s\n" % back
        a.dress()
        expect(a.colors is colors, ("colours", back))

    works, ui.ink.picture = ui.ink.picture, mock.Mock(side_effect=OSError)       # without Cairo
    a.root.geometry("%dx%d" % (a.px(1000), a.px(700)))
    settle()
    check("without Cairo")
    ui.ink.picture = works

    feed(wayland, [({**x, "gpu": 50}, f) for x, f in sixth])            # the same game, but Proton draws it on Wayland
    v = a.tracker.view
    expect(a.page == "now" and v["code"] == "cpu_thread" and rules.BLIND[0] in say(), ("a game without a frame rate", v["code"], say()))
    expect("PROTON_ENABLE_WAYLAND=0 %command%" in v["main"]["advice"] and v["main"]["advice"] in say(), ("the advice doesn't name the setting", v["main"]["advice"]))
    press("tab recent")
    press("metric Frame rate")                          # until then, the chart shows what can be read
    expect("The frame rate can't be read. With a Windows game, this usually comes from Proton's setting PROTON_ENABLE_WAYLAND=1. Set it to 0" in say(), ("the chart doesn't say why", say()))
    every_page("no frame rate", (560, 640, 779, 780, 1060, 1600))

    expect(not desktop.OnlyOne(home).first(), "a second window could open")
    a.root.withdraw()
    settle()
    a.tick()
    expect(a.root.state() == "normal", "the first window doesn't come back when Headroom is started again")
    for command in (("send", "headroom", "set x 1"), ("exec", "true")):         # nobody can run Tcl in here, and Tcl starts no program
        try:
            a.root.tk.call(*command)
            faults.append((*command, "works"))
        except tk.TclError as e:
            expect("invalid command" in str(e), str(e))

    made.files.clear()                                  # a PC on which hardly anything can be read
    feed(*readings(3))
    every_page("nothing", (560, 1060))
    a.quit()
expect(os.path.exists(os.path.join(folder, "config.json")), "the settings weren't kept")
expect(not os.path.exists(os.path.join(folder, "error.log")), "there were errors")
expect(sorted(os.listdir(folder)) == ["comparisons", "config.json", "sessions"], ("more is kept than there should be", os.listdir(folder)))
shutil.rmtree(os.path.dirname(folder))
shutil.rmtree(home)
print("faults", len(faults), *faults[:12], sep="\n")
sys.exit(bool(faults))
