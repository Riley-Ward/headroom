"""The window. Each page is drawn on one canvas, anew whenever something changes, so there are no widgets to keep in step."""
import contextlib
import ctypes as C
import json
import os
import re
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
import traceback
from collections import deque
try:
    import winreg
except ImportError:                                     # on Linux
    winreg = None

from . import HOME, __version__, compare, games, look, probe, report, rules, sampler, session
from .pc import winapi
if winapi.LINUX:
    from . import desktop, desktop as ink
else:
    from . import ink
    dwmapi = winapi.system("dwmapi")

EDGE = 28               # least space left and right of a page
WIDEST = 2160           # a page gets no wider than the report: centred with balanced margins on 2560x1440
PAGES = (("now", "Now"), ("programs", "Programs"), ("reports", "Reports"), ("hardware", "Hardware"), ("settings", "Settings"))
METRICS = (             # name, share of the width, unit, fixed top, [(label, colour, reading, belongs to the game)], limit
    ("Frame rate", 0.7, " fps", None, [("", "ink", "fps", True)], None),
    ("Power", 1.25, " W", None, [("Card", "gpu", "gpu_w", False), ("Processor", "cpu", "cpu_w", False)], "gpu_lim"),
    ("Temperature", 1.1, " °C", None, [("Card", "gpu", "gpu_c", False), ("Processor", "cpu", "cpu_c", False)], None),
    ("Load", 1, "%", 100, [("Card", "gpu", "gpu", False), ("Processor", "cpu", "cpu", False)], None))
SPAN = 300              # seconds the chart shows
MOST = 200              # reports in the list; all of them are in the folder
COLUMNS = (("cpu", "Processor"), ("gpu", "Graphics card"), ("vram", "Video memory"), ("ram", "Memory"), ("io", "Reads and writes"))
if winapi.LINUX:                                        # not everything is known of each program there
    from . import steam
    COLUMNS = COLUMNS[0], COLUMNS[3]


def mode_of(s):
    """The G-Helper modes of a finished game, or on Linux the laptop's power mode."""
    facts = s.get("facts") or {}
    return ", ".join(x["name"] for x in s.get("modes") or ()) or facts.get("linux") and facts.get("power_mode") or "–"


class Config:
    def __init__(self, path):
        self.path, self.d = path, {}
        try:
            with open(path, encoding="utf-8") as f:
                found = json.load(f)
            self.d = found if isinstance(found, dict) else {}
        except (OSError, ValueError, RecursionError):
            pass
        for k in ("never", "always"):
            names = self.d.get(k)
            self.d[k] = [n for n in names if isinstance(n, str)] if isinstance(names, list) else []
        if self.d.get("theme") not in ("light", "dark"):
            self.d["theme"] = "windows"
        if "geo" in self.d and (not isinstance(self.d["geo"], str) or not re.fullmatch(r"\d+x\d+[+-]-?\d+[+-]-?\d+", self.d["geo"])):
            self.d.pop("geo", None)
        if "max" in self.d and not isinstance(self.d["max"], bool):
            self.d.pop("max", None)

    def save(self):
        """Returns what went wrong, or "". The old file stays until the new one is complete."""
        new = self.path + ".new"
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(new, "w", encoding="utf-8") as f:
                json.dump(self.d, f, indent=1)
            os.replace(new, self.path)
        except OSError as e:
            try:
                os.remove(new)
            except OSError:
                pass
            return "Your choice holds until Headroom closes; it could not be saved: %s" % (e.strerror or e)
        return ""

    def mark(self, exe, is_game):
        """Remembers the user's word about a program; None forgets it."""
        name = games.stem(exe).lower()
        for k in ("never", "always"):
            self.d[k] = [n for n in self.d[k] if n != name]
        if is_game is not None:
            self.d["always" if is_game else "never"].append(name)
        return self.save()


class View(tk.Canvas):
    """A canvas measured in points of 1/96 inch, which remembers what can be clicked."""

    def __init__(self, parent, app, draw):
        super().__init__(parent, highlightthickness=0, bd=0)
        self.app, self.draw, self.hits = app, draw, []
        self.hot = self.mouse = self.pointer = None     # what is under the pointer; where it is on the page and in the window
        self.bind("<Configure>", lambda e: app.later())
        self.bind("<Motion>", self._move)
        self.bind("<Leave>", self._leave)
        self.bind("<Button-1>", self._click)

    def paint(self):
        self.delete("all")
        self.hits = []
        self.configure(bg=self.app.colors["ground"])
        w, h = self.winfo_width(), self.winfo_height()
        bottom = self.app.px(self.draw(self, w / self.app.scale, h / self.app.scale))
        self.configure(scrollregion=(0, 0, w, max(h, bottom)))
        spot = next((x for x in self.hits if x[4] == self.app.focused), None) if self.app.focused else None
        if spot:
            self.create_rectangle(*spot[:4], outline=self.app.colors["ink"], width=self.app.px(1))
        self.feel()

    # ---- drawing; positions are in points, and text() returns where the text ends

    def text(self, x, y, s, size=14, color="ink", bold=False, width=None, right=False):
        px = self.app.px
        i = self.create_text(px(x), px(y), text=s, anchor="ne" if right else "nw", fill=self.app.colors[color],
                             font=self.app.font(size, bold), width=px(width) if width else 0)
        return self.bbox(i)[3] / self.app.scale

    def box(self, x0, y0, x1, y1, color):
        px = self.app.px
        self.create_rectangle(px(x0), px(y0), max(px(x0) + 1, px(x1)), max(px(y0) + 1, px(y1)), fill=self.app.colors[color], width=0)

    def rule(self, x0, x1, y):
        px = self.app.px
        self.create_rectangle(px(x0), px(y), px(x1), px(y) + 1, fill=self.app.colors["line"], width=0)

    def vrule(self, x, y0, y1):
        px = self.app.px
        self.create_rectangle(px(x), px(y0), px(x) + 1, px(y1), fill=self.app.colors["line"], width=0)

    def hit(self, x0, y0, x1, y1, key, fn, by_key=None):
        """Makes an area clickable; True while the pointer is on it. by_key: what Enter does if a click does nothing."""
        self.hits.append(tuple(map(self.app.px, (x0, y0, x1, y1))) + (key, fn, fn or by_key))
        return self.hot == key

    # ---- the pointer

    def feel(self):
        """Looks up what is under the pointer. Either may have moved: the pointer, or the page below it."""
        if not self.pointer:
            return None
        x, y = self.mouse = self.canvasx(self.pointer[0]), self.canvasy(self.pointer[1])
        h = next((h for h in reversed(self.hits) if h[0] <= x < h[2] and h[1] <= y < h[3]), None)
        key = h and h[4]
        if key != self.hot:
            self.hot = key
            self.configure(cursor="hand2" if h and h[5] else "")
            self.app.later()
        return h

    def _move(self, e):
        self.pointer = e.x, e.y
        self.feel()
        if self.hot == "plot":
            self.app.later()

    def _leave(self, e):
        if self.hot is not None or self.mouse:
            self.hot = self.mouse = self.pointer = None
            self.app.later()

    def _click(self, e):
        self.pointer = e.x, e.y
        h = self.feel()
        self.app.focused = None
        if h and h[5]:
            h[5]()
        self.app.later()


class Bar(tk.Canvas):
    """A slim scroll bar, there only when the page is longer than the window."""

    def __init__(self, parent, app, view):
        super().__init__(parent, width=app.px(8), highlightthickness=0, bd=0)
        self.app, self.view, self.ends, self.grab, self.lit = app, view, (0.0, 1.0), None, False
        view.configure(yscrollcommand=self.set)
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<Enter>", lambda e: self._light(True))
        self.bind("<Leave>", lambda e: self._light(False))

    def set(self, a, b):
        self.ends = float(a), float(b)
        if self.ends[1] - self.ends[0] >= 1:
            self.place_forget()
            return
        self.place(relx=1, rely=0, relheight=1, anchor="ne")
        h = self.view.winfo_height()
        self.delete("all")
        self.configure(bg=self.app.colors["ground"])
        self.create_rectangle(self.app.px(1), self.ends[0] * h, self.app.px(6), max(self.ends[1] * h, self.ends[0] * h + 20),
                              fill=self.app.colors["soft" if self.lit else "mute"], width=0)

    def _light(self, on):
        self.lit = on
        self.set(*self.ends)

    def _press(self, e):
        h = max(1, self.winfo_height())
        inside = self.ends[0] <= e.y / h <= self.ends[1]
        self.grab = e.y / h - self.ends[0] if inside else (self.ends[1] - self.ends[0]) / 2
        self._drag(e)

    def _drag(self, e):
        self.view.yview_moveto(e.y / max(1, self.winfo_height()) - self.grab)


class Root(tk.Tk):
    """The window itself. Left alone, Tcl and tkinter also run scripts that they find in a `lib` folder next to the
    program's own, in the folders that TCLLIBPATH and TCL8_6_TM_PATH name, and as `.Tk.py` in the home folder."""

    def __init__(self):
        super().__init__(useTk=False, **{"className": "Headroom"} if winapi.LINUX else {})         # Tcl alone, which has run nothing but its own start by now
        ask = lambda what: self.tk.splitlist(self.tk.eval(what))
        plain = lambda p: os.path.normcase(os.path.abspath(p)).rstrip(os.sep) + os.sep
        own = plain(os.path.dirname(self.tk.eval("info library")))
        self.tk.call("set", "auto_path", tuple(p for p in ask("set auto_path") if plain(p).startswith(own)))
        for p in ask("::tcl::tm::path list"):
            if not plain(p).startswith(own):
                self.tk.call("::tcl::tm::path", "remove", p)
        if winapi.LINUX:
            self.tk.call("rename", "exec", "")          # Tk 9 would start `ps`, `grep`, and others to guess the scale, which desktop.scale asks the X server for
        self.loadtk()
        if winapi.LINUX:
            self.tk.call("rename", "send", "")          # with it, any program on the screen could have this one run Tcl

    def readprofile(self, base, cls):
        pass


class App:
    def __init__(self, folder, start=True, lock=None):
        self.folder, self.lock = folder, lock           # lock: a desktop.OnlyOne; on Windows, headroom.pyw sees to it alone
        self.records = os.path.join(folder, "sessions")
        self.config = Config(os.path.join(folder, "config.json"))
        try:
            if not C.windll.user32.SetProcessDpiAwarenessContext(C.c_void_p(-4)):
                C.windll.user32.SetProcessDpiAwarenessContext(C.c_void_p(-3))       # the oldest versions of Windows 10 know only this one
        except (AttributeError, OSError):
            pass
        try:
            C.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Headroom")
        except (AttributeError, OSError):
            pass
        winapi.lower_own_priority()
        session.recover(self.records) if start else None
        self.tracker = session.Tracker(self.records)
        self.error, self.shown_mode, self.shown, self.known_report, self.fresh = "", None, (None,), None, None
        self.oops, self.faults, self.sure, self.sure_report, self.edge = "", set(), None, None, EDGE    # sure: two-click delete confirmations
        self.ui = self.layout(1060)
        self._head_h = self.ui["head_h"]
        self.page, self.below, self.metric, self.order, self.order_names = "now", "recent", 0, "cpu", []
        self.metric_auto, self.report_order, self.records_info, self.copied_at, self.shared_at = True, "started", None, 0.0, 0.0
        self.compare_mode, self.picked, self.compared = False, [], False
        self.shared = None                              # the hardware report on the page: only this is ever copied
        self.comparisons = os.path.join(folder, "comparisons")
        self.rows, self.colors, self.focused, self.waiting, self.fonts, self.drawn = [], {}, None, False, {}, (None, None)
        self.root = r = Root()
        r.withdraw()
        r.report_callback_exception = self._fault
        self.scale = desktop.scale(r) if winapi.LINUX else r.winfo_fpixels("1i") / 96
        r.title("Headroom")
        self._apply_geometry()
        r.minsize(self.px(560), self.px(440))
        have = set(tkfont.families())
        self.families = [next(f for f in names if f in have or f == "Segoe UI") for names in (
            ("Segoe UI Variable Text", "Segoe UI"), ("Segoe UI Variable Text Semibold", "Segoe UI Semibold", "Segoe UI"),
            ("Segoe UI Variable Display Semib", "Segoe UI Semibold", "Segoe UI"))]
        if winapi.LINUX:                                # the desktop's own, which Tk knows
            self.families = [tkfont.nametofont("TkDefaultFont", r).actual("family")] * 3
        # beside the program, not beside the data: that can be elsewhere
        ico = os.path.join(getattr(sys, "_MEIPASS", "") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "headroom.ico")
        if winapi.LINUX:
            self.icons = [tk.PhotoImage(master=r, data=raw) for raw in desktop.icons(ico)]
            if self.icons:
                r.iconphoto(True, *self.icons)
        elif os.path.exists(ico):
            r.iconbitmap(default=ico)
        self.head = View(r, self, self.draw_head)
        self.head.configure(height=self.px(self._head_h))
        self.head.pack(fill="x")
        self.body = View(r, self, self.draw_body)
        self.body.pack(fill="both", expand=True)
        self.bar = Bar(self.body, self, self.body)
        self._keys()
        r.protocol("WM_DELETE_WINDOW", self.quit)
        if winapi.LINUX:
            self.dress()                                # there, showing the window already draws it
        r.deiconify()
        r.update_idletasks()
        self.dress()
        self.loop = None
        if start:
            self.loop = sampler.Loop(self._sink, self.config.d["never"], self.config.d["always"], on_error=self._failed)
            self.loop.start()
        r.after(300, self.tick)

    def _fault(self, *error):
        """pythonw shows no errors, so keep a trace, once for each."""
        where = traceback.extract_tb(error[2])[-1]
        what = error[0].__name__, where.filename, where.lineno      # the same fault comes by several ways, each second
        if what not in self.faults:
            self.faults.add(what)
            self.oops = "Something went wrong here. Details are in %s." % os.path.join(self.folder, "error.log")
            try:
                os.makedirs(self.folder, exist_ok=True)
                with open(os.path.join(self.folder, "error.log"), "a", encoding="utf-8") as f:
                    f.write(time.strftime("%Y-%m-%d %H:%M:%S\n") + "".join(traceback.format_exception(*error)) + "\n")
            except OSError:
                pass

    def dots(self):
        """Dots per inch of the screen the window is on; 0 if Windows doesn't say."""
        try:
            return C.windll.user32.GetDpiForWindow(C.c_void_p(int(self.root.wm_frame(), 16)))
        except (AttributeError, OSError, ValueError):
            return 0

    def rescale(self):
        """Follows the window to a screen with another scale. Returns whether that was needed."""
        new, old = self.dots() / 96, self.scale
        if not new or abs(new - old) < 0.02:
            return False
        r, self.scale, self.fonts, self.drawn = self.root, new, {}, (None, None)
        self._head_h = self.ui["head_h"]
        self.head.configure(height=self.px(self._head_h))
        self.bar.configure(width=self.px(8))
        r.minsize(self.px(560), self.px(440))
        if r.state() == "normal":
            r.geometry("%dx%d" % (r.winfo_width() * new / old, r.winfo_height() * new / old))
        return True

    def layout(self, win_w):
        """Sizes for the current window width: keeps small windows crisp and uses large screens purposefully."""
        if win_w >= 1840:
            edge = max(60, round((win_w - WIDEST) / 2))
            return {"tier": "large", "edge": edge, "head_h": 56, "body": 16, "sm": 14, "xs": 13,
                    "h2": 34, "num": 22, "gap": 52, "bar_step": 46, "bar_h": 5, "row_h": 42, "rep_h": 50,
                    "top": 38, "bottom": 32, "rail": min(560, max(440, round((win_w - 2 * edge) * 0.27)))}
        if win_w >= 1280:
            edge = max(40, round((win_w - WIDEST) / 2))
            return {"tier": "wide", "edge": edge, "head_h": 52, "body": 15, "sm": 14, "xs": 12,
                    "h2": 30, "num": 20, "gap": 40, "bar_step": 42, "bar_h": 5, "row_h": 38, "rep_h": 46,
                    "top": 34, "bottom": 28, "rail": min(480, max(380, round((win_w - 2 * edge) * 0.28)))}
        return {"tier": "base", "edge": EDGE, "head_h": 47, "body": 14, "sm": 13, "xs": 12,
                "h2": 25, "num": 17, "gap": 56, "bar_step": 38, "bar_h": 4, "row_h": 34, "rep_h": 42,
                "top": 28, "bottom": 24, "rail": 330}

    def px(self, n):
        return round(n * self.scale)

    def font(self, size, bold=False):
        if (size, bold) not in self.fonts:
            family = self.families[(2 if size >= 20 else 1) if bold else 0]
            self.fonts[size, bold] = tkfont.Font(family=family, size=-self.px(size), weight="bold" if bold and (family == "Segoe UI" or winapi.LINUX) else "normal")
        return self.fonts[size, bold]

    def wide(self, s, size=14, bold=False):
        return self.font(size, bold).measure(s) / self.scale

    def dress(self):
        """Puts on the light or dark colours, title bar included. Returns whether they changed."""
        dark = self.config.d["theme"] == "dark"
        if self.config.d["theme"] == "windows" and winapi.LINUX:
            dark = desktop.dark()
        elif self.config.d["theme"] == "windows":
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                    dark = not winreg.QueryValueEx(k, "AppsUseLightTheme")[0]
            except OSError:
                pass
        colors = look.DARK if dark else look.LIGHT
        if colors is self.colors:
            return False
        self.colors = colors
        self.root.configure(bg=colors["ground"])
        self.bar.set(*self.bar.ends)
        if winapi.LINUX:
            return True                                 # there, the title bar is the desktop's
        ref = lambda c: int(c[5:7] + c[3:5] + c[1:3], 16)
        try:
            w = C.c_void_p(int(self.root.wm_frame(), 16))
            if dwmapi.DwmSetWindowAttribute(w, 20, C.byref(C.c_int(int(dark))), 4):
                dwmapi.DwmSetWindowAttribute(w, 19, C.byref(C.c_int(int(dark))), 4)       # its number before version 2004 of Windows 10
            for what, value in ((35, ref(colors["ground"])), (36, ref(colors["ink"]))):
                dwmapi.DwmSetWindowAttribute(w, what, C.byref(C.c_int(value)), 4)
        except (OSError, ValueError):
            pass
        return True

    # ---- on the sampler's thread

    def _sink(self, s, facts):
        self.tracker.add(s, facts)
        self.error = ""

    def _failed(self, e):
        self.error = "A sensor could not be read: %s" % e

    # ---- keys

    def _apply_geometry(self):
        """Restores saved size/position when still visible on the current desktop; otherwise opens at 1060x760."""
        r = self.root
        default = "%dx%d" % (self.px(1060), min(self.px(760), r.winfo_screenheight() - self.px(90)))
        geo = self.config.d.get("geo")
        if geo:
            m = re.match(r"^(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)$", geo)
            if m:
                w, h = int(m.group(1)), int(m.group(2))
                x, y = int(m.group(3).lstrip("+")), int(m.group(4).lstrip("+"))
                try:
                    u = C.windll.user32
                    vx, vy, vw, vh = (u.GetSystemMetrics(i) for i in (76, 77, 78, 79))
                except (AttributeError, OSError):
                    vx, vy, vw, vh = 0, 0, r.winfo_screenwidth(), r.winfo_screenheight()
                if 560 <= w <= max(560, vw + 32) and 440 <= h <= max(440, vh + 32) and vx - 64 <= x <= vx + vw - 120 and vy - 16 <= y <= vy + vh - 80:
                    r.geometry(geo)
                    if self.config.d.get("max"):
                        self._maximize()
                    return
        r.geometry(default)
        if self.config.d.get("max"):
            self._maximize()

    def _maximize(self):
        if winapi.LINUX:
            self.root.attributes("-zoomed", True)
        else:
            self.root.state("zoomed")

    def _keys(self):
        r, names = self.root, [p[0] for p in PAGES]
        r.bind_all("<MouseWheel>", lambda e: self._scroll(int(-e.delta / 40)))
        if winapi.LINUX:                                # the X server has the wheel as two buttons, and a name of its own for Shift and Tab
            for button, n in (("<Button-4>", -3), ("<Button-5>", 3)):
                r.bind_all(button, lambda e, n=n: self._scroll(n))
            r.bind("<ISO_Left_Tab>", lambda e: self._focus(-1))
            r.bind("<Control-ISO_Left_Tab>", lambda e: self.show(names[names.index(self.page) - 1]))
        for key, n in (("<Up>", -2), ("<Down>", 2), ("<Prior>", -12), ("<Next>", 12)):
            r.bind(key, lambda e, n=n: self._scroll(n))
        for i, p in enumerate(names):
            r.bind("<Control-Key-%d>" % (i + 1), lambda e, p=p: self.show(p))
        r.bind("<Control-Tab>", lambda e: self.show(names[(names.index(self.page) + 1) % len(names)]))
        r.bind("<Control-Shift-Tab>", lambda e: self.show(names[names.index(self.page) - 1]))
        r.bind("<Tab>", lambda e: self._focus(1))
        r.bind("<Shift-Tab>", lambda e: self._focus(-1))
        r.bind("<Escape>", self._escape)
        r.bind("<F5>", self._refresh)
        r.bind("<Return>", self._press)
        r.bind("<space>", self._press)
        r.bind("<Delete>", self._delete)

    def _escape(self, e):
        if self.focused or self.sure or self.sure_report or self.compare_mode:
            self.focused = self.sure = self.sure_report = None
            self.compare_mode, self.picked = False, []
            self.later()

    def _refresh(self, e):
        if self.page == "reports":
            self.rows = session.sessions(self.records)
            self.later()
        elif self.page == "settings":
            self.records_info = self._scan_records()
            self.later()
        elif self.page == "hardware":
            self.shared = None
            self.later()

    def _scroll(self, n):
        if self.body.yview() != (0.0, 1.0):
            self.body.configure(yscrollincrement=self.px(16))
            self.body.yview_scroll(n, "units")
            self.body.feel()

    def _spots(self):
        return [h for h in self.head.hits + self.body.hits if h[6] and not h[4].startswith("pick ")]     # a row stands for its link

    def _focus(self, step):
        keys = [h[4] for h in self._spots()]
        if keys:
            at = keys.index(self.focused) + step if self.focused in keys else (0 if step > 0 else -1)
            self.focused = keys[at % len(keys)]
            self.paint()
            spot = next((h for h in self.body.hits if h[4] == self.focused), None)
            if spot:                                    # bring it into view
                top, h = self.body.canvasy(0), self.body.winfo_height()
                if spot[1] < top or spot[3] > top + h:
                    whole = float(self.body.cget("scrollregion").split()[3])
                    self.body.yview_moveto(max(0, spot[1] - h / 3) / whole)
        return "break"

    def _press(self, e):
        spot = next((h for h in self._spots() if h[4] == self.focused), None)
        if spot:
            spot[6]()
            self.later()

    def _delete(self, e):
        """The key, on the chosen report. Like the link, it asks once more first."""
        s = next((s for s in self.rows if self.focused == "open " + s["report"]), None)
        keys = [h[4] for h in self.body.hits if h[4].startswith("open ")]
        if s and self.focused in keys and self.page == "reports" and not self.compare_mode:
            at = keys.index(self.focused)
            self._delete_report(s)
            if s["report"] not in [x["report"] for x in self.rows]:
                self.focused = (keys[at + 1:] + keys[:at][::-1] + [None])[0]        # the next one, else the one before
            self.later()

    # ---- refreshing

    def show(self, page):
        self.page, self.focused, self.oops, self.sure, self.sure_report = page, None, "", None, None
        self.compare_mode, self.picked = False, []
        if page == "reports":
            self.rows = session.sessions(self.records)
        elif page == "settings":
            self.records_info = self._scan_records()
        elif page == "hardware":
            self.shared = None
        self.order_names = []
        self.body.yview_moveto(0)
        self.later()

    def _open_programs(self, sort_key):
        self.order = sort_key
        self.show("programs")

    def _pick_metric(self, idx):
        self.metric = idx
        self.metric_auto = False

    def _scan_records(self):
        """(report count, total bytes) inside self.records."""
        count = total = 0
        try:
            with os.scandir(self.records) as it:
                for ent in it:
                    if ent.is_file():
                        total += ent.stat().st_size
                        if ent.name.endswith(".json"):
                            count += 1
        except OSError:
            pass
        return count, total

    def later(self):
        """Draws once, when the present events are through."""
        if not self.waiting:
            self.waiting = True
            self.root.after_idle(self.paint)

    def paint(self):
        self.waiting = False
        self.head.paint()
        self.body.paint()

    def hidden(self, view):
        """True when nobody can see the window: don't spend anything on drawing."""
        if self.root.state() == "iconic":
            return True
        g = (view.get("sample") or {}).get("game")
        if winapi.LINUX or not g or not g.get("covers"):            # there, nobody tells whether the game covers it
            return False
        fg, _ = winapi.foreground()
        return bool(fg) and winapi.window_monitor(fg)[0] == winapi.window_monitor(int(self.root.wm_frame(), 16))[0]

    def tick(self):
        try:
            if self.lock and self.lock.called():        # Headroom was started again: show the window that's there
                self.root.deiconify()
                self.root.lift()
                self.root.focus_force()
            v = self.tracker.view
            if v["mode"] != self.shown_mode:            # a game opened or closed
                ended = self.shown_mode == "game" and self.tracker.finished != self.known_report
                first = self.shown_mode is None
                self.shown_mode, self.known_report = v["mode"], self.tracker.finished
                if ended:
                    self.fresh = self.tracker.finished
                if v["mode"] == "game":
                    self.metric_auto = True
                if not first:
                    self.show("reports" if ended else "now")
            now = v, self.oops, self.error, self.tracker.problem
            other = v is not self.shown[0] or now[1:] != self.shown[1:]
            # Bitwise | is intentional so both rescale() and dress() run each tick.
            if self.rescale() | self.dress() or other and not self.hidden(v):
                self.shown = now
                self.paint()
        finally:
            self.root.after(500, self.tick)

    # ---- the pieces pages are made of

    def fit(self, s, width, size=14, bold=False):
        """The text, cut off with "…" if it is wider than that."""
        if width <= 0:
            return ""
        whole = self.wide(s, size, bold)
        if whole <= width:
            return s
        s = s[:int(len(s) * width / whole) + 2]
        while s and self.wide(s.rstrip() + "…", size, bold) > width:
            s = s[:-1]
        return s.rstrip() + "…"

    def link(self, c, x, y, text, fn, size=None, key=None):
        size = size or self.ui["body"]
        w = self.wide(text, size)
        hot = c.hit(x - 4, y - 4, x + w + 4, y + size + 9, key or text, fn)
        end = c.text(x, y, text, size, "ink" if hot else "soft")
        c.box(x, end - 1, x + w, end, "ink" if hot else "mute")
        return end

    def tabs(self, c, x, y, items, chosen, fn, bottom):
        """The pages: words with a line under the chosen one. items: [(key, text)]."""
        fs = self.ui["body"]
        step = 34 if fs >= 16 else 30 if fs >= 15 else 26
        for key, text in items:
            w = self.wide(text, fs)
            hot = c.hit(x - 10, max(0, y - 8), x + w + 10, bottom + 1, "tab " + key, lambda k=key: fn(k))
            c.text(x, y, text, fs, "ink" if hot or key == chosen else "soft")
            if key == chosen:
                c.box(x, bottom - 2, x + w, bottom, "ink")
            x += w + step
        return x

    def choices(self, c, x, y, items, chosen, fn):
        """Parts of a page: words, the chosen one bold, so that they aren't taken for pages."""
        fs = self.ui["body"]
        step = 30 if fs >= 16 else 26 if fs >= 15 else 24
        for key, text in items:
            w = self.wide(text, fs, True)
            hot = c.hit(x - 10, y - 8, x + w + 10, y + fs + 12, "tab " + key, lambda k=key: fn(k))
            c.text(x, y, text, fs, "ink" if hot or key == chosen else "soft", key == chosen)
            x += w + step

    def pairs(self, c, x, y, width, rows, columns=1):
        fs = self.ui["body"]
        rows = [(a, b) for a, b in rows if b]
        if not rows:
            return y
        lw = 118 if fs >= 16 else 110 if fs >= 15 else 104
        if columns == 2 and len(rows) >= 2 and width >= 920:
            gap = 44
            cw = (width - gap) / 2
            split = (len(rows) + 1) // 2
            def draw_col(cx, items):
                cy = y
                for name, text in items:
                    c.text(cx, cy, name, fs, "soft")
                    cy = c.text(cx + lw, cy, text, fs, width=min(620, cw - lw)) + 12
                return cy
            return max(draw_col(x, rows[:split]), draw_col(x + cw + gap, rows[split:]))
        for name, text in rows:
            c.text(x, y, name, fs, "soft")
            y = c.text(x + lw, y, text, fs, width=min(620, width - lw)) + (12 if fs >= 16 else 10)
        return y

    def tag(self, c, x, y, level, word):
        sm = self.ui["sm"]
        sq = 8 if sm >= 14 else 7
        c.box(x, y + round(sm * 0.48), x + sq, y + round(sm * 0.48) + sq, {"bad": "bad", "warn": "warn"}.get(level, "mute"))
        return c.text(x + sq + 7, y, word, sm, "soft")

    def bars(self, c, x, y, width, title, rows):
        """How full each part of the PC is; the bar's right end is its limit. Only a full one gets colour."""
        m = self.ui
        fs, bar_y, bar_h, step = m["body"], round(m["body"] * 1.7), m["bar_h"], m["bar_step"]
        y = c.text(x, y, title, fs, bold=True) + (12 if fs >= 16 else 10 if fs >= 15 else 9)
        for r in rows:
            c.text(x, y, r["name"], fs, "ink" if r["full"] else "soft", r["full"])
            c.text(x + width, y, r["value"], fs, "ink" if r["full"] else "soft", r["full"], right=True)
            c.box(x, y + bar_y, x + width, y + bar_y + bar_h, "track")
            if r["used"] > 0.004:
                c.box(x, y + bar_y, x + width * r["used"], y + bar_y + bar_h, (r["part"] or "ink") if r["full"] else "mute")
            y += step
        return y

    def idle_bars(self, c, x, y, width, idle):
        y = self.bars(c, x, y, width, "In use now", rules.room(idle))
        if winapi.LINUX and idle and idle[-1].get("asleep"):
            y = c.text(x, y, "Nothing uses the graphics card, so Headroom leaves it alone and it can go to sleep.", self.ui["sm"], "soft", width=width) + 14
        return y

    def specs(self, c, x, y, width, title, rows):
        """Quiet read-only key/value summary for the right rail on large screens."""
        rows = [(a, b) for a, b in rows if b]
        if not rows:
            return y
        m = self.ui
        fs, sm = m["body"], m["sm"]
        y = c.text(x, y, title, fs, bold=True) + 12
        lw = min(132, round(width * 0.34))
        if winapi.LINUX:                                # its names are longer
            lw = max(lw, min(round(width * 0.55), round(max(self.wide(name, sm) for name, _ in rows)) + 14))
        for name, value in rows:
            c.text(x, y, name, sm, "soft")
            y = c.text(x + lw, y, value, sm, "ink", width=width - lw) + (10 if fs >= 16 else 8)
        return y

    def system_rows(self, facts, sample):
        """Concise hardware and active-mode facts already read by Headroom."""
        rows = []
        if facts.get("gpu_name"):
            g = facts["gpu_name"]
            if winapi.LINUX and (sample or {}).get("asleep"):
                g += " · not in use"
            if facts.get("gpu_max_w"):
                g += " · up to %.0f W" % facts["gpu_max_w"]
            rows.append(("Graphics", g))
        if facts.get("cpu_name"):
            chip = rules.chip(facts)
            cores = (sample or {}).get("cores") or facts.get("cores")
            rows.append(("Processor", "%s (%d threads)" % (chip, cores) if cores else chip))
        hz = facts.get("refresh")
        if hz:
            disp = "%d × %d · %d Hz" % (hz[0], hz[1], hz[2])
            if hz[3] and hz[3] > hz[2]:
                disp += " (max %d)" % hz[3]
            rows.append(("Display", disp))
        if sample and sample.get("ram_total"):
            rows.append(("Memory", "%.0f GB" % (sample["ram_total"] / rules.GB)))
        if sample and sample.get("mode"):
            rows.append(("G-Helper", sample["mode"]))
        elif facts.get("power_mode"):
            rows.append(("Power mode", facts["power_mode"]))
        if sample is not None and sample.get("ac") is not None:
            batt = "On battery (%d%%)" % sample["batt"] if not sample["ac"] and sample.get("batt") is not None else "On battery"
            rows.append(("Power", "Plugged in" if sample["ac"] else batt))
        return rows

    def ghelper_table(self, c, x, y, width, facts, sample):
        """What each of G-Helper's modes allows, for Settings and for Now before a game. Only for those who use it."""
        m = self.ui
        fs, sm = m["body"], m["sm"]
        y = c.text(x, y, "G-Helper modes", fs, bold=True) + 12
        c_card, c_cpu, c_boost = x + width - 172, x + width - 92, x + width
        c.text(x, y, "Mode", sm, "soft")
        c.text(c_card, y, "Card", sm, "soft", right=True)
        c.text(c_cpu, y, "CPU", sm, "soft", right=True)
        c.text(c_boost, y, "Boost", sm, "soft", right=True)
        y += sm + 12
        c.rule(x, x + width, y)
        y += 10
        active = (sample or {}).get("mode")
        for mode in facts["ghelper"]:
            is_on = mode["name"] == active
            c.text(x, y, self.fit(mode["name"], width - 220, sm, is_on), sm, "ink" if is_on else "soft", is_on)
            c.text(c_card, y, "%.0f W" % mode["gpu_w"] if mode.get("gpu_w") else "–", sm, "ink" if is_on else "soft", right=True)
            c.text(c_cpu, y, "%.0f W" % mode["cpu_w"] if mode.get("cpu_w") else "–", sm, "ink" if is_on else "soft", right=True)
            boost = "–" if mode.get("boost") is None else ("On" if mode["boost"] else "Off")
            c.text(c_boost, y, boost, sm, "ink" if is_on else "soft", right=True)
            y += sm + 14
        return y

    def _finding_jump(self, item):
        code, title = item.get("code", ""), (item.get("title") or "").lower()
        if code == "bg_cpu" or title.startswith("processor already" if not winapi.LINUX else ("processor already", "graphics card already")):
            return "See programs", lambda: self._open_programs("cpu")       # a busy card there may be a game to choose, whoever is the first in the list
        if winapi.LINUX:
            return None                                 # which program uses the card, its memory or the drives isn't known there
        if code == "bg_gpu" or title.startswith("graphics card already"):
            return "See programs", lambda: self._open_programs("gpu")
        if code in ("vram", "vram_tight") or "video memory already" in title:
            return "See programs", lambda: self._open_programs("vram")
        if code == "disk" or title.startswith("drive "):
            return "See programs", lambda: self._open_programs("io")
        return None

    def pre_message(self, pre):
        return ("Nothing was in the way when the game started." if pre else
                "There is no check from before this game. Open Headroom before the game next time.")

    def findings(self, c, y, w, items, words=look.LATER, x0=None, three_col=False, show_head=False, compact=False, links=False):
        m = self.ui
        fs = m["sm"] if compact else m["body"]
        sm = m["xs"] if compact else m["sm"]
        edge = self.edge if x0 is None else x0
        pad = 9 if compact else (22 if three_col and fs >= 16 else 20 if fs >= 16 else 17 if fs >= 15 else 15)
        gap_txt = 1 if compact else 4
        if three_col and show_head and items:
            c1 = min(330, round(w * 0.25))
            g = 36
            rest = w - c1 - g
            c2 = round(rest * 0.52)
            c.text(edge, y, "Issue", sm, "soft")
            c.text(edge + c1 + g, y, "What Headroom sees", sm, "soft")
            c.text(edge + c1 + g + c2 + g, y, "What to do", sm, "soft")
            y += sm + 14
            c.rule(edge, edge + w, y)
        side = w >= 700
        for i, x in enumerate(items):
            if i:
                c.rule(edge, edge + w, y)
            top = y + pad
            word = words[x["level"]]
            jump = self._finding_jump(x) if links else None
            if three_col:
                c1 = min(330, round(w * 0.25))
                g = 36
                rest = w - c1 - g
                c2 = round(rest * 0.52)
                c3 = rest - c2 - g
                left = c.text(edge, top, x["title"], fs, bold=True, width=c1) + 3
                left = self.tag(c, edge, left, x["level"], word)
                if x["advice"]:
                    mid = c.text(edge + c1 + g, top, x["detail"], fs, width=c2)
                    rhs = c.text(edge + c1 + g + c2 + g, top, x["advice"], fs, "soft", width=c3)
                    if jump:
                        rhs = self.link(c, edge + c1 + g + c2 + g, rhs + 5, jump[0], jump[1], size=sm, key="jump %d %d" % (edge, i))
                    end = max(mid, rhs)
                else:
                    end = c.text(edge + c1 + g, top, x["detail"], fs, width=min(720, rest))
                    if jump:
                        end = self.link(c, edge + c1 + g, end + 5, jump[0], jump[1], size=sm, key="jump %d %d" % (edge, i))
                y = max(left, end) + pad
                continue
            if not side and self.wide(x["title"], fs, True) + self.wide(word, sm) + 40 < w:     # both on one line
                self.tag(c, edge + w - self.wide(word, sm) - (15 if sm >= 14 else 14), top, x["level"], word)
                end = c.text(edge, c.text(edge, top, x["title"], fs, bold=True) + gap_txt, x["detail"], fs, width=w)
                if x["advice"]:
                    end = c.text(edge, end + gap_txt, x["advice"], fs, "soft", width=w)
                if jump:
                    end = self.link(c, edge, end + (2 if compact else 4), jump[0], jump[1], size=sm, key="jump %d %d" % (edge, i))
                y = end + pad
                continue
            c1 = 270 if side and fs >= 16 else 250 if side and fs >= 15 else 230
            left = c.text(edge, top, x["title"], fs, bold=True, width=c1 if side else w) + 2
            left = self.tag(c, edge, left, x["level"], word)
            at, room = (edge + c1 + 32, min(680, w - c1 - 32)) if side else (edge, w)
            end = c.text(at, top if side else left + 7, x["detail"], fs, width=room)
            if x["advice"]:
                end = c.text(at, end + gap_txt, x["advice"], fs, "soft", width=room)
            if jump:
                end = self.link(c, at, end + (2 if compact else 4), jump[0], jump[1], size=sm, key="jump %d %d" % (edge, i))
            y = max(left, end) + pad
        return y

    # ---- the pages

    def draw_head(self, c, w, h):
        m = self.ui = self.layout(w)
        comparing = self.page == "reports" and self.compare_mode
        high = m["head_h"] + (m["sm"] + 18 if comparing else 0)         # as much as the line above the list needs without it, so the list stays in place
        if high != self._head_h:
            self._head_h = high
            self.head.configure(height=self.px(high))
            h = high
        self.edge = edge = m["edge"]
        bottom = m["head_h"] - 1
        tab_y = round((bottom - m["body"] * 1.38) / 2)
        stat_y = round((bottom - m["sm"] * 1.38) / 2)
        end = self.tabs(c, edge, tab_y, PAGES, self.page, self.show, bottom)
        c.rule(0, w, bottom)
        if comparing:
            self.comparing(c, m["head_h"] + 7, w - edge)
            c.rule(0, w, high - 1)
        v = self.tracker.view
        s = v["sample"] or {}
        name_cap = min(420, max(220, round(w * 0.24)))
        said = [self.fit(s["game"]["name"], name_cap, m["sm"]), report.clock(v["played"])] if v["mode"] == "game" else [
            "Early version for Linux" if winapi.LINUX else "No game open"]
        mode_str = "G-Helper in %s" % s["mode"] if s.get("mode") else ""
        if mode_str:
            said.append(mode_str)
        while said:
            text = " · ".join(said)
            if self.wide(text, m["sm"]) < w - edge - end - 16:
                if mode_str and said[-1] == mode_str:
                    mw = self.wide(mode_str, m["sm"])
                    mx = w - edge - mw
                    hot = c.hit(mx - 4, 0, w - edge + 4, bottom, "head ghelper", lambda: self.show("settings"))
                    c.text(w - edge, stat_y, mode_str, m["sm"], "ink" if hot else "soft", right=True)
                    if len(said) > 1:
                        c.text(mx - 6, stat_y, " · ".join(said[:-1]) + " ·", m["sm"], "soft", right=True)
                else:
                    c.text(w - edge, stat_y, text, m["sm"], "soft", right=True)
                break
            said.pop()
        return h

    def comparing(self, c, y, right):
        """What can be done while comparing. It's in the head, to stay in sight however far down the list someone is."""
        sm, said = self.ui["sm"], "Pick two reports to compare (%d of 2)" % len(self.picked)
        least = self.edge + self.wide(said, sm) + 32
        c.text(self.edge, y, said, sm, "soft")
        links = [("Cancel", self._toggle_compare, "compare cancel")]
        if len(self.picked) == 2:
            links.append(("Compare selected", self._run_compare, "compare go"))
        if self.compared:
            links.append(("Earlier comparisons", lambda: self._start(self.comparisons, "The folder"), "compare folder"))
        for text, fn, key in links:
            right -= self.wide(text, sm)
            if right > least:
                self.link(c, right, y, text, fn, size=sm, key=key)
            right -= 22

    def draw_body(self, c, w, h):
        m = self.ui = self.layout(w)
        self.edge = m["edge"]
        w -= 2 * self.edge
        trouble, y = self.oops or self.error or self.tracker.problem, 0
        if trouble:
            y = c.text(self.edge, 18, trouble, m["body"], "bad", width=w) - 8
        return getattr(self, "draw_" + self.page)(c, y + m["top"], w, h) + m["bottom"]

    def draw_now(self, c, y, w, h):
        v = self.tracker.view
        return (self.draw_game if v["mode"] == "game" else self.draw_check)(c, y, w, h, v)

    def lead(self, c, y, w, title, said, rows, name, parts):
        """The finding on the left, how full everything is on the right."""
        m = self.ui
        side = w >= 780
        bar_w = m["rail"] if side else w
        gap = m["gap"]
        left = w - bar_w - gap if side else w
        end = c.text(self.edge, y - 6, title, m["h2"], bold=True, width=left) + 6
        end = c.text(self.edge, end, said, m["body"], "soft", width=left) + (18 if m["body"] >= 16 else 16)
        end = self.pairs(c, self.edge, end, left, rows)
        if parts:
            end = max(end, self.bars(c, self.edge + left + gap, y, bar_w, name, parts)) if side else self.bars(c, self.edge, end + 12, w, name, parts)
        return end

    def draw_check(self, c, y, w, h, v):
        m, k, idle, edge = self.ui, v["check"], list(v.get("idle_recent", ()))[-rules.WINDOW:], self.edge
        shown = [i for i in k["items"] if i["level"] != "ok"]
        facts = v.get("facts") or {}
        checks = "load, heat, power and G-Helper" if facts.get("ghelper") else "load, heat and power"
        wait_msg = "Sample %d of 5 · checking %s." % (k["seconds"], checks) if k.get("seconds") else "This takes a few seconds."
        start = "eave this window open (you can minimize it) and start your game.%s" % (
            " Headroom finds games from Steam by itself; any other needs one click under Programs." if winapi.LINUX else "")
        subtitle = {"wait": wait_msg, "bad": "Then l" + start}.get(k["level"], "L" + start)
        if w >= 1320:
            rail_w, gap = m["rail"], m["gap"]
            main_w = w - rail_w - gap
            rail_x = edge + main_w + gap
            end = c.text(edge, y - 8, k["title"], m["h2"], bold=True, width=main_w) + 8
            end = c.text(edge, end, subtitle, m["body"], "soft", width=min(760, main_w)) + 28
            if shown:
                if main_w >= 1060:
                    end = self.findings(c, end, main_w, shown, look.WORD, x0=edge, three_col=True, show_head=True, links=True)
                else:
                    c.rule(edge, edge + main_w, end)
                    end = self.findings(c, end, main_w, shown, look.WORD, x0=edge, links=True)
            else:
                note = "Nothing is in the way right now." if k["level"] == "ok" else "Headroom is taking its first readings."
                end = c.text(edge, end, note, m["body"], "soft", width=main_w)
            ry = self.idle_bars(c, rail_x, y, rail_w, idle)
            sys_rows = self.system_rows(facts, v.get("sample"))
            if sys_rows:
                ry += 18
                c.rule(rail_x, rail_x + rail_w, ry)
                ry = self.specs(c, rail_x, ry + 20, rail_w, "This PC", sys_rows)
            if facts.get("ghelper"):
                ry += 18
                c.rule(rail_x, rail_x + rail_w, ry)
                ry = self.ghelper_table(c, rail_x, ry + 20, rail_w, facts, v.get("sample"))
            bottom = max(end, ry)
            c.vrule(edge + main_w + gap // 2, y, bottom)
            return bottom
        side = w >= 780
        bar_w = m["rail"] if side else w
        gap = m["gap"]
        left = w - bar_w - gap if side else w
        end = c.text(edge, y - 6, k["title"], m["h2"], bold=True, width=left) + 6
        end = c.text(edge, end, subtitle, m["body"], "soft", width=left) + 18
        if shown:
            c.rule(edge, edge + left, end)
            end = self.findings(c, end, left, shown, look.WORD, links=True)
        at = (edge + left + gap, y, bar_w) if side else (edge, end + 12, w)
        bottom = max(end, self.idle_bars(c, *at, idle))
        sys_rows = self.system_rows(facts, v.get("sample"))
        if sys_rows:
            bottom += 22
            c.rule(edge, edge + w, bottom)
            bottom = self.specs(c, edge, bottom + 20, w, "This PC", sys_rows)
        if facts.get("ghelper"):
            bottom += 20
            c.rule(edge, edge + w, bottom)
            bottom = self.ghelper_table(c, edge, bottom + 20, w, facts, v.get("sample"))
        return bottom

    def said(self, v):
        """The line under the verdict: the frame rate, and for how long this has been what limits it."""
        ss, code = v["recent"], v["code"]
        last_g = (v.get("sample") or {}).get("game") or {}
        fps = rules.med([s for s in rules.latest(ss) if s["game"]["fg"]], "fps", None, True)
        same = next((i for i, s in enumerate(reversed(ss)) if s.get("code") != code), len(ss))
        if fps:
            fps_txt = "%.0f fps" % fps
        elif last_g.get("fg") and not last_g.get("covers") and not winapi.LINUX:
            fps_txt = "Frame rate unavailable in a window — use Fullscreen or Borderless"
        else:
            fps_txt = "The frame rate can't be read"
        said = [fps_txt]
        if code != "none" and same >= 60:
            said.append("the same limit for %s%s" % (report.length(ss[-1]["t"] - ss[-same]["t"]), " or more" if same >= 300 else ""))
        if v["conf"] == "medium" and not v["main"].get("plenty"):
            said.append("probable, not certain")
        return " · ".join(said)

    def draw_game(self, c, y, w, h, v):
        m, code, main, edge = self.ui, v["code"], v["main"], self.edge
        la = v.get("last_active") if code == "away" else None
        when = "Just before" if la else "In use now"
        before = la["recent"] if la else None               # the bars and the numbers below them then show the game, and not the desktop
        if code == "starting":
            left_s = max(1, round(rules.SETTLE - v.get("played", 0)))
            title, sub = "Waiting for the game to load", "Judging starts in %d s · live bars show current readings right away." % left_s
            pair_rows, parts, also = [], rules.room(rules.latest(v["recent"])), v["also"]
        elif code == "away" and la:
            title = "Paused while in background"
            sub = "Before you switched away: %s · switch back to your game to keep measuring." % rules.say(la["main"])
            pair_rows = [("Why", la["main"]["detail"]), ("What to do", la["main"]["advice"])]
            parts, also = rules.room(la["recent"]), la["also"]
        elif code in ("away", "reading"):
            title, sub = ("The game is not in front", "Switch back to your game to keep measuring.") if code == "away" else (
                "Reading", "This needs a few seconds with the game in front.")
            pair_rows, parts, also = [], rules.room(rules.latest(v["recent"])), v["also"]
        else:
            parts, also = rules.room(rules.latest(v["recent"])), v["also"]
            boost = rules.lever(main, also)
            also = [a for a in also if a is not boost]          # it stands at the top already
            other = "" if not boost else boost["advice"] if "boost" in main["detail"] else "%s. %s" % (boost["title"], boost["advice"])
            title, sub = rules.say(main), self.said(v)
            pair_rows = [("Why", main["detail"]), ("What to do", main["advice"]), ("Also", other)]
        if self.metric_auto and v["recent"]:
            get_m = lambda s, key, own: ((s["game"] or {}).get(key) if (s["game"] or {}).get("fg") else None) if own else s.get(key)
            has_data = lambda idx: any(get_m(s, k, o) is not None for s in v["recent"] for _, _, k, o in METRICS[idx][4])
            if self.metric != 0 and has_data(0):
                self.metric = 0
            elif not has_data(self.metric):
                self.metric = next((i for i in range(len(METRICS)) if has_data(i)), self.metric)
        n = len(also)
        if w >= 1320:
            # Wide & large screens: live verdict + full-height chart on left, bars + secondary tabs in right rail.
            rail_w, gap = m["rail"], m["gap"]
            main_w = w - rail_w - gap
            rail_x = edge + main_w + gap
            ly = c.text(edge, y - 8, title, m["h2"], bold=True, width=main_w) + 6
            ly = c.text(edge, ly, sub, m["body"], "soft", width=main_w) + 18
            if pair_rows:
                ly = self.pairs(c, edge, ly, main_w, pair_rows, columns=2 if main_w >= 1000 else 1)
            ly += 10
            c.rule(edge, edge + main_w, ly)
            ly = c.text(edge, ly + 18, "Last 5 minutes", m["body"], bold=True) + 14
            ly = self.chart(c, ly, main_w, h, v["recent"], x0=edge, before=before)

            ry = self.bars(c, rail_x, y, rail_w, when, parts)
            ry += 16
            c.rule(rail_x, rail_x + rail_w, ry)
            ry += 18
            pre = v["pre"]
            shown_pre = [i for i in pre["items"] if i["level"] != "ok"] if pre else []
            if h >= 1100:
                ry = c.text(rail_x, ry, "Also in the way" + (" (%d)" % n if n else ""), m["body"], bold=True) + 2
                if n:
                    ry = self.findings(c, ry, rail_w, also, x0=rail_x, compact=True, links=True)
                else:
                    ry = c.text(rail_x, ry + 8, "Nothing else is in the way right now.", m["sm"], "soft", width=rail_w) + 12
                ry += 8
                c.rule(rail_x, rail_x + rail_w, ry)
                ry += 16
                ry = c.text(rail_x, ry, "Before the game", m["body"], bold=True) + 2
                if shown_pre:
                    ry = self.findings(c, ry, rail_w, shown_pre, x0=rail_x, compact=True)
                else:
                    ry = c.text(rail_x, ry + 8, self.pre_message(pre), m["sm"], "soft", width=rail_w)
                if not n and not shown_pre:
                    sys_rows = self.system_rows(v.get("facts") or {}, v.get("sample"))
                    if sys_rows:
                        ry += 18
                        c.rule(rail_x, rail_x + rail_w, ry)
                        ry = self.specs(c, rail_x, ry + 20, rail_w, "This PC", sys_rows)
            else:
                active = self.below if self.below in ("also", "before") else "also"
                self.choices(c, rail_x, ry, (("also", "Also in the way" + (" (%d)" % n if n else "")), ("before", "Before the game")),
                             active, self._below)
                rule_y = ry + m["body"] + 18
                c.rule(rail_x, rail_x + rail_w, rule_y)
                ry = rule_y + 2
                if active == "before":
                    if shown_pre:
                        ry = self.findings(c, ry, rail_w, shown_pre, x0=rail_x, compact=True)
                    else:
                        ry = c.text(rail_x, ry + 14, self.pre_message(pre), m["sm"], "soft", width=rail_w)
                elif n:
                    ry = self.findings(c, ry, rail_w, also, x0=rail_x, compact=True, links=True)
                else:
                    ry = c.text(rail_x, ry + 14, "Nothing else is in the way right now.", m["sm"], "soft", width=rail_w)
            bottom = max(ly, ry)
            c.vrule(edge + main_w + gap // 2, y, bottom)
            return bottom

        y = self.lead(c, y, w, title, sub, pair_rows, when, parts)
        y += 14
        self.choices(c, edge, y, (("recent", "Last 5 minutes"), ("also", "Also in the way" + (" (%d)" % n if n else "")), ("before", "Before the game")),
                     self.below, self._below)
        rule_y = y + m["body"] + 17
        c.rule(edge, edge + w, rule_y)
        y = rule_y + 1
        if self.below == "also":
            return self.findings(c, y, w, also, links=True) if n else c.text(edge, y + 16, "Nothing else is in the way right now.", m["body"], "soft")
        if self.below == "before":
            pre = v["pre"]
            shown = [i for i in pre["items"] if i["level"] != "ok"] if pre else []
            return self.findings(c, y, w, shown) if shown else c.text(edge, y + 16, self.pre_message(pre), m["body"], "soft", width=w)
        return self.chart(c, y, w, h, v["recent"], before=before)

    def _below(self, key):
        self.below = key

    def chart(self, c, y, w, h, ss, x0=None, before=None):
        """The row of numbers chooses what the chart below it shows, and is its legend. before: the game's last seconds in front, if it no longer is."""
        m = self.ui
        fs, sm, xs, num_fs = m["body"], m["sm"], m["xs"], m["num"]
        px, end = self.px, ss[-1]["t"]
        edge = self.edge if x0 is None else x0
        lately = before or rules.latest(ss)             # the same seconds as in "In use now", so that both say the same
        get = lambda s, key, own: ((s["game"] or {}).get(key) if (s["game"] or {}).get("fg") else None) if own else s.get(key)
        _, _, unit, top, lines, limit = METRICS[self.metric]
        named = w >= 600                                # without the words, the key below names the colours
        at = None
        right = edge + w
        axis_pad = 44 if xs >= 13 else 38
        left = right - (px(right) - px(edge + axis_pad)) // 4 * 4 / self.scale   # the picture's width is a multiple of 4
        x_of = lambda s: right - (right - left) * (end - s["t"]) / SPAN
        ss = [s for s in ss if end - s["t"] <= SPAN]

        def now(key, own):
            seen = [v for v in (get(s, key, own) for s in ([at] if at else lately)) if v is not None]
            return rules.median(seen) if seen else None

        # Precompute strip strings so we know for sure whether every metric fits on one horizontal line.
        each = (w - 6) / sum(mt[1] for mt in METRICS)
        rendered = []
        fits_one_line = w >= 930
        for title, part, u, _, values, most in METRICS:
            wide = each * part
            cells, need = [], 28 if fs >= 15 else 24
            for k, (label, color, key, own) in enumerate(values):
                value, cap = now(key, own), now(most, False) if most and not k else None
                text = "–" if value is None else "%.0f of %.0f%s" % (value, cap, u) if cap else "%.0f%s" % (value, u)
                if not label:
                    cells.append(("", color, text))
                    need += self.wide(text, num_fs, True)
                else:
                    text = "%s %s" % (label, text) if named else text
                    cells.append((label, color, text))
                    need += (16 + self.wide(text, fs)) + (32 if k else 0)
            if need > wide:
                fits_one_line = False
            rendered.append((title, wide, cells))
        stack = not fits_one_line
        val_step = fs + 8
        head_pad = 12 if fs >= 15 else 10
        val_y_off = head_pad + sm + (10 if fs >= 15 else 8)
        high = (val_y_off + 2 * val_step + 4) if stack else (val_y_off + max(num_fs, fs) + 16)
        read_h = sm + (18 if fs >= 15 else 15)
        bar_t = 10 if m["tier"] == "large" else 8
        bar_gap = 14 if m["tier"] == "large" else 12
        foot_h = bar_gap + bar_t + xs * 2 + 38
        max_tall = min(700, round(w * 0.46)) if w >= 1000 else 460
        tall = min(max_tall, max(130, h - y - high - read_h - foot_h))
        t = y + high + read_h
        b = t + tall
        c.hit(left, t - 8, right, b + bar_gap + bar_t + 6, "plot", None)
        if c.hot == "plot" and c.mouse and ss:
            at = min(ss, key=lambda s: abs(px(x_of(s)) - c.mouse[0]))
            # Re-read hovered point values so the strip updates instantly while pointing at the chart.
            rendered = []
            for title, part, u, _, values, most in METRICS:
                cells = []
                for k, (label, color, key, own) in enumerate(values):
                    value, cap = now(key, own), now(most, False) if most and not k else None
                    text = "–" if value is None else "%.0f of %.0f%s" % (value, cap, u) if cap else "%.0f%s" % (value, u)
                    cells.append(("", color, text) if not label else (label, color, "%s %s" % (label, text) if named else text))
                rendered.append((title, each * part, cells))

        x = edge
        sq = 10 if fs >= 16 else 9
        for i, (title, wide, cells) in enumerate(rendered):
            hot = c.hit(x, y, x + wide + 2, y + high, "metric " + title, lambda i=i: self._pick_metric(i))
            if hot or i == self.metric:
                c.box(x, y + 1, x + wide, y + high, "track" if i == self.metric else "hover")
            pad_x = 16 if fs >= 16 else 14
            c.text(x + pad_x, y + head_pad, title, sm, "ink" if hot or i == self.metric else "soft")
            xx, yy = x + pad_x, y + val_y_off
            for label, color, text in cells:
                if not label:
                    c.text(xx, yy - (3 if num_fs >= 20 else 2), text, num_fs, bold=True)
                    continue
                c.box(xx, yy + round((fs - sq) / 2) + 1, xx + sq, yy + round((fs - sq) / 2) + 1 + sq, color)
                c.text(xx + sq + 7, yy, text, fs)
                xx, yy = (xx, yy + val_step) if stack else (xx + sq + 23 + self.wide(text, fs), yy)
            x += wide + 2
        if at:
            code = at.get("code")
            c.text(left, y + high + 8, "%s ago%s" % (report.clock(end - at["t"]), "" if code in session.QUIET or not code else
                                                     " · limited by: " + rules.called(code, rules.is_laptop([at])).lower()), sm, "soft")

        every = [v for s in ss for v in [get(s, k, o) for _, _, k, o in lines] + ([s.get(limit)] if limit else []) if v is not None]
        most = max(every + [4])
        grid_n = 6 if tall >= 520 else 5 if tall >= 360 else 4
        unit_step = 25 if top else next(k * 10 ** p for p in range(5) for k in (1, 2, 2.5, 5) if k * 10 ** p >= most / grid_n)
        top = top or unit_step * -(-most // unit_step)
        pad = 3                                         # so that a line at the edge keeps its full width
        W, H = px(right) - px(left), px(b) - px(t) + 2 * pad
        X, Y = lambda s: (W - 1) * (1 - (end - s["t"]) / SPAN), lambda n: pad + (H - 2 * pad) * (1 - min(1, n / top))
        paths = []
        n = 0
        while n <= top + 1e-6:
            yy = round(Y(n)) - (0.5 if n else -0.5)
            paths.append((self.colors["line"], 1, None, [(0, yy), (W, yy)]))
            c.text(left - 10, t + (b - t) * (1 - n / top) - round(xs * 0.72), "%g" % n, xs, "soft", right=True)
            n += unit_step

        def trace(key, own, color, width, dash):
            run = []
            for s in ss + [None]:
                v = get(s, key, own) if s else None
                if v is None:
                    paths.append((color, width, dash, run))
                    run = []
                else:
                    run.append((X(s), Y(v)))

        line_w = (2.0 if m["tier"] == "large" else 1.75) * self.scale
        if limit:
            trace(limit, False, self.colors["soft"], 1.5 * self.scale, [6 * self.scale, 4 * self.scale])
        for _, color, key, own in lines:
            trace(key, own, self.colors[color], line_w, None)
        key = self.metric, W, H, end, len(ss), self.colors["ground"], self.scale, grid_n
        if key != self.drawn[0]:                        # the pointer moves far more often than the readings change
            try:
                self.drawn = key, tk.PhotoImage(master=self.root, data=ink.picture(W, H, self.colors["ground"], paths)[1], format="ppm")
            except OSError:
                self.drawn = key, None
        if self.drawn[1]:
            c.create_image(px(left), px(t) - pad, image=self.drawn[1], anchor="nw")
        else:                                           # jagged lines are better than no page
            for color, width, dash, run in paths:
                if len(run) > 1:
                    c.create_line([(px(left) + x, px(t) - pad + y) for x, y in run], fill=color, width=width, dash=tuple(map(round, dash or ())))
        if not every:
            c.text(left + 14, t + 12, "This can't be read on this PC." if self.metric else "The frame rate can't be read. It can be only while the game %s." % (
                "draws through the X server, as most do" if winapi.LINUX else "fills the screen"),
                   fs, "soft", width=right - left - 28)

        bar_y0 = b + bar_gap
        c.box(left, bar_y0, right, bar_y0 + bar_t, "track")     # what limited the frame rate, on the same time axis
        judged = [(s, nxt) for s, nxt in zip(ss, ss[1:] + [None]) if s.get("code") and s["code"] not in session.QUIET]
        for s, nxt in judged:
            c.box(x_of(s), bar_y0, x_of(nxt) if nxt else right, bar_y0 + bar_t, rules.part(s["code"]) or "mute")
        axis_y = bar_y0 + bar_t + 5
        for min_ago in range(5, 0, -1):
            c.text(right - (right - left) * min_ago / 5 - (0 if min_ago == 5 else 14), axis_y, "%d min ago" % min_ago if min_ago == 5 else "%d min" % min_ago, xs, "soft")
        c.text(right, axis_y, "now", xs, "soft", right=True)
        seen = {rules.part(s["code"]) for s, _ in judged}
        leg_y = axis_y + xs + 13
        x = left
        lsq = 9 if xs >= 12 else 8
        for part, text in (("cpu", "Limited by the processor"), ("gpu", "Limited by the graphics card"), ("", "Something else")) if w >= 700 else (
                ("cpu", "Processor"), ("gpu", "Graphics card"), ("", "Something else")):
            if part in seen or part and not named:
                c.box(x, leg_y + 4, x + lsq, leg_y + 4 + lsq, part or "mute")
                c.text(x + lsq + 7, leg_y, text, xs, "soft")
                x += lsq + 7 + self.wide(text, xs) + 22
        if limit and any(s.get(limit) for s in ss) and x + 26 + self.wide("Card power limit", xs) < right:
            c.box(x, leg_y + 8, x + 7, leg_y + 9.5, "soft")
            c.box(x + 11, leg_y + 8, x + 18, leg_y + 9.5, "soft")
            c.text(x + 26, leg_y, "Card power limit", xs, "soft")
        if at:
            px_at = x_of(at)
            c.box(px_at, t, px_at, bar_y0 + bar_t, "ink")
            r = 4 if fs >= 15 else 3.5
            for _, color, key, own in lines:
                v_at = get(at, key, own)
                if v_at is not None:
                    py_at = t + (b - t) * (1 - min(1, v_at / top))
                    c.create_oval(px(px_at - r), px(py_at - r), px(px_at + r), px(py_at + r),
                                  fill=self.colors[color], outline=self.colors["ground"], width=max(1, px(1.5)))
        # Subtle G-Helper mode change lines (matching report.html)
        mchg = []
        for s in ss:
            if s.get("mode"):
                if not mchg or mchg[-1][1] != s["mode"]:
                    if len(mchg) > 1 and s["t"] - mchg[-1][0] < 10:
                        mchg.pop()
                        if mchg[-1][1] == s["mode"]:
                            continue
                    mchg.append((s["t"], s["mode"]))
        if len(mchg) > 1:
            for idx, (mt, mname) in enumerate(mchg):
                mx = max(left, x_of({"t": mt}))
                if idx and mx > left + 2:
                    c.box(mx, t, mx, b, "mute")
                if not at:
                    mend = x_of({"t": mchg[idx + 1][0]}) if idx + 1 < len(mchg) else right
                    lx = mx + (6 if idx else 0)
                    if mend - lx > self.wide(mname, xs) + 10:
                        c.text(lx, y + high + 8, mname, xs, "soft")
        elif every and not at:
            hint = "Point at the chart to read a moment."
            if before:
                hint = "The numbers above are from just before you switched away."
                more = hint + " Point at the chart to read another moment."
                hint = more if self.wide(more, sm) < right - left else hint
            c.text(left, y + high + 8, hint, sm, "soft")
        return leg_y + xs + 8

    def corrections(self, c, x, y, w, known, most=12):
        """What the user has said about programs: [(name, what)]."""
        fs, sm = self.ui["body"], self.ui["sm"]
        if not known:
            return y
        y += 18
        c.rule(x, x + w, y)
        y = c.text(x, y + 20, "Your corrections", fs, bold=True) + 10
        fx = x + w - self.wide("Forget", sm) - 8
        for n, what in known[:most]:
            txt = self.fit(n, max(60, fx - x - 14 - self.wide(what, sm)), sm)
            c.text(x, y, txt, sm)
            c.text(x + self.wide(txt, sm) + 6, y, what, sm, "soft")
            hot = c.hit(fx - 4, y - 4, x + w, y + sm + 8, "pforget " + n, lambda n=n: self._forget(n))
            c.text(x + w, y, "Forget", sm, "ink" if hot else "soft", right=True)
            y += sm + 14
        if len(known) > most:
            y = c.text(x, y, "%d more in Settings" % (len(known) - most), sm, "soft") + 14
        return y

    def draw_programs(self, c, y, w, h):
        m, v, edge = self.ui, self.tracker.view, self.edge
        fs, sm, row_h = m["body"], m["sm"], m["row_h"]
        ss = (v["recent"] if v["mode"] == "game" else list(v.get("idle_recent", ())))[-rules.WINDOW:]
        if not ss:
            return c.text(edge, y, "Reading…", fs, "soft")
        g = ss[-1]["game"]
        side_rail = w >= 1360
        rail_w, gap = (m["rail"], m["gap"]) if side_rail else (0, 0)
        tw = w - rail_w - gap if side_rail else w
        name, wrong = g and self.fit(g["name"], 360, fs), "If that isn't a game, point at it and click “This is not a game”."
        intro = ("Following %s and everything that belongs to it. %s Click a heading to sort. What each program uses of the graphics card "
                 "can't be read on Linux yet." % (name, wrong) if g and winapi.LINUX else
                 "Click a heading to sort · point at a program and choose “This is my game” if Headroom missed it. "
                 "Some games go by an odd name here, such as GameThread." if winapi.LINUX else
                 "Following %s. %s Click a heading to sort · everything else that runs is listed below it." % (name, wrong) if g else
                 "Click a heading to sort · point at a program and choose “This is my game” if Headroom missed it.")
        ly = c.text(edge, y, intro, fs, "soft", width=tw) + (18 if fs >= 15 else 16)
        each = 148 if side_rail and m["tier"] == "large" else 132 if side_rail else 118 if tw >= 800 else 104
        keys = COLUMNS[:max(1, int((tw - 190) // each))]         # as many as leave room for the names
        order = self.order if self.order in dict(keys) else "cpu"
        first = edge + tw - each * len(keys) + 14                # where the numbers begin
        for i, (key, name) in enumerate(keys):
            x = edge + tw - each * (len(keys) - 1 - i)
            hot = c.hit(x - each + 14, ly - 6, x + 4, ly + sm + 12, "sort " + key, lambda k=key: self._sort(k))
            c.text(x, ly, ("↓ " if key == order else "") + name, sm, "ink" if key == order or hot else "soft", right=True)
        c.text(edge, ly, "Program", sm, "soft")
        head_line = ly + sm + 14
        c.rule(edge, edge + tw, head_line)
        ly = head_line + 1
        cores = ss[-1]["cores"]
        show = {"cpu": lambda n: "%.0f%%" % (100 * n / cores) if n >= 0.005 * cores else "–", "gpu": lambda n: "%.0f%%" % n if n >= 0.5 else "–",
                "vram": lambda n: rules.gb(n) if n >= 5e7 else "–", "ram": lambda n: rules.gb(n) if n >= 5e7 else "–",
                "io": lambda n: "%.0f MB/s" % (n / 1e6) if n >= 5e5 else "–"}
        use = {k: dict(rules.top_apps(ss, k, 0, 999)) for k, _ in COLUMNS}
        names = sorted(use["cpu"], key=lambda n: (-use[order][n], n.lower()))
        names = [n for n in names if any(show[k](use[k][n]) != "–" for k, _ in keys)][:60]
        if c.mouse and (c.hot or "").startswith(("app ", "pick ")) or (self.focused or "").startswith("app "):
            names = [n for n in self.order_names if n in names] + [n for n in names if n not in self.order_names]     # rows keep still while one is pointed at
        self.order_names = names
        rows = [(g["name"], {k: rules.med(ss, k, 0, True) or 0 for k in ("cpu", "gpu", "vram", "ram")}, True)] if g else []
        text_off = round((row_h - fs * 1.38) / 2)
        why_off = round((row_h - sm * 1.38) / 2)
        for name, values, game in rows + [(n, {k: use[k][n] for k in use}, False) for n in names]:
            act = None
            if game:
                act = "Click again: this deletes the %s recorded" % report.length(v["played"]) if self.sure else "This is not a game", self.deny
            elif name.lower() not in rules.SYSTEM and (not winapi.LINUX or steam.choosable(name)):
                act = "This is my game", lambda n=name: self.choose(n)
            hot = c.hit(edge, ly, edge + tw, ly + row_h, "app " + name, None, act and act[1])
            hot = hot or c.hot == "pick " + name or self.focused == "app " + name
            if hot:
                c.box(edge - 10, ly, edge + tw + 10, ly + row_h, "hover")
            elif game:
                self.sure = None                                # the pointer has left without the second click
            covered = 0
            if hot and act:
                text = self.fit(name, max(80, first - edge - 24 - self.wide(act[0], fs)), fs, game)
                x = edge + self.wide(text, fs, game) + 14
                covered = x + self.wide(act[0], fs)
                over = c.hit(x - 6, ly, covered + 8, ly + row_h, "pick " + name, act[1])
                end = c.text(x, ly + text_off, act[0], fs, "ink" if over or self.sure and game else "soft")
                c.box(x, end - 1, covered, end, "ink" if over else "mute")
            else:
                text = self.fit(name, first - edge - 12, fs, game)
                x, why = edge + self.wide(text, fs, game) + 14, "the game" if game else rules.KNOWN.get(name.lower()) or ""
                if why and x + self.wide(why, sm) < first:
                    c.text(x, ly + why_off, why, sm, "soft")
            c.text(edge, ly + text_off, text, fs, bold=game)
            for i, (key, _) in enumerate(keys):
                x, text = edge + tw - each * (len(keys) - 1 - i), show[key](values.get(key, 0))
                if x - self.wide(text, fs) > covered:
                    c.text(x, ly + text_off, text, fs, "soft" if text == "–" or key != order and not game else "ink", right=True)
            c.rule(edge, edge + tw, ly + row_h)
            ly += row_h + 1
        if not rows and not names:
            ly = c.text(edge, ly + 14, "No active programs above the threshold right now.", fs, "soft", width=tw)
        bg_cpu = 100 * rules.others(ss, "cpu") / cores
        bg_gpu = rules.others(ss, "gpu")
        bg_ram = rules.others(ss, "ram")
        bg_rows = [("Programs listed", str(len(names))),
                   ("Other apps CPU", "%.0f%%" % bg_cpu),
                   ("Other apps GPU", "%.0f%%" % bg_gpu),
                   ("Other apps memory", rules.gb(bg_ram))]
        if winapi.LINUX:
            del bg_rows[2]
        known = [(n, "is a game") for n in self.config.d["always"]] + [(n, "is not a game") for n in self.config.d["never"]]
        if side_rail:
            rail_x = edge + tw + gap
            ry = self.bars(c, rail_x, y, rail_w, "In use now", rules.room(ss))
            ry += 18
            c.rule(rail_x, rail_x + rail_w, ry)
            ry = self.specs(c, rail_x, ry + 20, rail_w, "Background total", bg_rows)
            ry = self.corrections(c, rail_x, ry, rail_w, known)
            bottom = max(ly, ry)
            c.vrule(edge + tw + gap // 2, y, bottom)
            return bottom
        ly += 22
        ly = self.specs(c, edge, ly, tw, "Background total", bg_rows)
        ly = self.corrections(c, edge, ly, tw, known)
        return ly

    def _sort(self, key):
        self.order, self.order_names = key, []

    def _sort_reports(self, key):
        self.report_order = key

    def _toggle_compare(self):
        self.compare_mode = not self.compare_mode
        self.picked = []
        self.sure_report = None
        try:
            self.compared = any(n.endswith(".html") for n in os.listdir(self.comparisons))
        except OSError:
            self.compared = False                       # none was made yet

    def _pick_report(self, path):
        if path in self.picked:
            self.picked = [p for p in self.picked if p != path]
        elif len(self.picked) < 2:
            self.picked.append(path)
        else:
            self.picked = [self.picked[1], path]

    def _run_compare(self):
        if len(self.picked) != 2:
            return
        by_path = {s["report"]: s for s in self.rows}
        pair = [by_path[p] for p in self.picked if p in by_path]
        if len(pair) != 2:
            self.oops = "One of the selected reports is no longer available."
            self.picked = []
            return
        a, b = sorted(pair, key=lambda s: s["start"])
        about = session.in_a_name(a["game"]) if a["game"] == b["game"] else "-vs-".join(session.in_a_name(s["game"], 24) for s in (a, b))
        out = os.path.join(self.comparisons, "compare_%s_%s.html" % (time.strftime("%Y-%m-%d_%H%M%S"), about))
        try:
            os.makedirs(self.comparisons, exist_ok=True)
            with open(out + ".new", "w", encoding="utf-8", errors="replace") as f:         # Windows allows half a character in a name
                f.write(compare.html(a, b))
            os.replace(out + ".new", out)
        except OSError as e:
            with contextlib.suppress(OSError):
                os.remove(out + ".new")
            self.oops = "The comparison could not be saved: %s" % (e.strerror or e)
            return
        self.compare_mode, self.picked = False, []
        self._start(out, "The comparison")

    def _delete_report(self, s):
        """Two-click delete for a saved report and its sidecar files (.html, .json, .jsonl.gz)."""
        path = s["report"]
        if self.sure_report != path:
            self.sure_report = path
            return
        self.sure_report = None
        stem = os.path.splitext(path)[0]
        try:
            for ext in (".html", ".jsonl.gz", ".json"):        # the last one keeps it in the list, to try again if a file is in use
                p = stem + ext
                if os.path.exists(p):
                    os.remove(p)
        except OSError as e:
            self.oops = "The report could not be deleted: %s" % (e.strerror or e)
        self.rows = session.sessions(self.records)
        self.records_info = self._scan_records()
        if self.fresh and os.path.splitext(self.fresh)[0] == stem:
            self.fresh = None

    def draw_reports(self, c, y, w, h):
        m, edge = self.ui, self.edge
        fs, sm, rep_h = m["body"], m["sm"], m["rep_h"]
        if not self.rows:
            return c.text(edge, y, "No reports yet. After you close a game, its report appears here.", fs, "soft", width=w)
        right = edge + w
        total_n = len(self.rows)
        if self.fresh and not self.compare_mode:
            fresh_row = next((s for s in self.rows if os.path.splitext(s["report"])[0] == os.path.splitext(self.fresh)[0]), None)
            if fresh_row:
                said, go = "Your %s report is ready." % fresh_row["game"], "Open it in your browser"
                beside = self.wide(said, fs) + 12 + self.wide(go, fs) < w
                end = c.text(edge, y, said, fs, "ink", width=w)
                y = self.link(c, edge + (self.wide(said, fs) + 12) * beside, y if beside else end + 4, go, lambda: self.open(fresh_row), key="fresh open") + 12
        if not self.compare_mode:                       # else the head has what belongs to that
            games_txt = "%d saved game%s" % (total_n, "" if total_n == 1 else "s") + (", %d shown" % MOST if total_n > MOST else "")
            summary = games_txt + " · click a row to open its report"
            open_txt = "Open the folder"
            open_w = self.wide(open_txt, sm)
            cmp_txt = "Compare"
            cmp_w = self.wide(cmp_txt, sm) if total_n >= 2 else 0
            right_need = open_w + (cmp_w + 22 if cmp_w else 0)
            if self.wide(summary, sm) + right_need + 32 < w:
                c.text(edge, y, summary, sm, "soft")
            else:
                c.text(edge, y, games_txt, sm, "soft")
            self.link(c, right - open_w, y, open_txt, lambda: self._start(self.records, "The folder"), size=sm, key="reports folder")
            if cmp_w:
                self.link(c, right - right_need, y, cmp_txt, self._toggle_compare, size=sm, key="compare toggle")
            y += sm + 18
        sort_key = {
            "started": lambda s: s["start"],
            "played": lambda s: s["seconds"],
            "fps": lambda s: -1 if s.get("fps") is None else s["fps"],
            "fps_low": lambda s: -1 if s.get("fps_low") is None else s["fps_low"],
            "gpu_c": lambda s: -1 if s.get("gpu_c") is None else s["gpu_c"],
            "cpu_c": lambda s: -1 if s.get("cpu_c") is None else s["cpu_c"],
            "gpu_w": lambda s: -1 if s.get("gpu_w") is None else s["gpu_w"],
            "cpu_w": lambda s: -1 if s.get("cpu_w") is None else s["cpu_w"],
        }
        by_word = {
            "game": lambda s: s["game"].casefold(),
            "finding": lambda s: (report.headline(s) or {"title": "\uffff"})["title"],        # what can't be judged comes last
        }
        order = self.report_order if self.report_order in {**sort_key, **by_word} else "started"
        rows = sorted(self.rows, key=sort_key["started"], reverse=True)             # also among those that are alike otherwise
        rows = (sorted(rows, key=by_word[order]) if order in by_word else sorted(rows, key=sort_key[order], reverse=True))[:MOST]
        find_w = 450 if w >= 1650 else 380 if w >= 1280 else 330 if w >= 780 else 200
        limit, cols, space = right - find_w, [], 0
        col_gap = 50 if w >= 1650 else 38 if w >= 1280 else 28
        x = limit - (56 if w >= 1650 else 44 if w >= 1280 else 40)
        mode_cap = min(220, max(120, round(w * 0.12)))
        defs = [("fps_low", "5% low", lambda s: "–" if s.get("fps_low") is None else "%.0f fps" % s["fps_low"]),
                ("fps", "Frame rate", lambda s: "–" if s["fps"] is None else "%.0f fps" % s["fps"]),
                ("cpu_w", "CPU power", lambda s: "–" if s.get("cpu_w") is None else "%.0f W" % s["cpu_w"]),
                ("gpu_w", "Card power", lambda s: "–" if s.get("gpu_w") is None else "%.0f W" % s["gpu_w"]),
                ("cpu_c", "Processor", lambda s: "–" if s.get("cpu_c") is None else "%.0f °C" % s["cpu_c"]),
                ("gpu_c", "Card", lambda s: "–" if s.get("gpu_c") is None else "%.0f °C" % s["gpu_c"]),
                ("", "Mode", lambda s: self.fit(mode_of(s), mode_cap, fs)),
                ("played", "Played", lambda s: report.length(s["seconds"])),
                ("started", "Started", lambda s: report.day(s["start"]))] if w >= 1500 else [
                ("fps_low", "5% low", lambda s: "–" if s.get("fps_low") is None else "%.0f fps" % s["fps_low"]),
                ("fps", "Frame rate", lambda s: "–" if s["fps"] is None else "%.0f fps" % s["fps"]),
                ("cpu_c", "Processor", lambda s: "–" if s.get("cpu_c") is None else "%.0f °C" % s["cpu_c"]),
                ("gpu_c", "Card", lambda s: "–" if s.get("gpu_c") is None else "%.0f °C" % s["gpu_c"]),
                ("", "Mode", lambda s: self.fit(mode_of(s), mode_cap, fs)),
                ("played", "Played", lambda s: report.length(s["seconds"])),
                ("started", "Started", lambda s: report.day(s["start"]))] if w >= 1180 else [
                ("fps", "Frame rate", lambda s: "–" if s["fps"] is None else "%.0f fps" % s["fps"]),
                ("played", "Played", lambda s: report.length(s["seconds"])),
                ("started", "Started", lambda s: report.day(s["start"]))]
        min_game_w = 240 if w >= 1180 else 216
        size = lambda sk, name, get: max([self.wide(("↓ " if sk and sk == order else "") + name, sm)] + [self.wide(get(s), fs) for s in rows])
        if w < 1180 and any(mode_of(s) != "–" for s in rows):           # if there's room for it beside all of the others
            more = defs[:1] + [("", "Mode", lambda s: self.fit(mode_of(s), mode_cap, fs))] + defs[1:]
            if x - sum(size(*d) + col_gap for d in more) + col_gap - edge >= min_game_w:
                defs = more
        for sk, name, get in defs:
            wide = size(sk, name, get)
            if cols and x - wide - edge < min_game_w:                  # the rest would leave too little for the game's name
                break
            cols.append((x, sk, name, wide, get))
            space = x - wide - edge - 18
            x -= wide + col_gap
        for at, sk, name, cw, _ in cols:
            if sk:
                hot = c.hit(at - cw - 6, y - 6, at + 4, y + sm + 12, "rsort " + sk, lambda k=sk: self._sort_reports(k))
                c.text(at, y, ("↓ " if sk == order else "") + name, sm, "ink" if sk == order or hot else "soft", right=True)
            else:
                c.text(at, y, name, sm, "soft", right=True)
        for at, sk, name in (edge, "game", "Game"), (limit, "finding", "Main finding"):
            name = ("↓ " if sk == order else "") + name
            hot = c.hit(at - 4, y - 6, at + self.wide(name, sm) + 6, y + sm + 12, "rsort " + sk, lambda k=sk: self._sort_reports(k))
            c.text(at, y, name, sm, "ink" if sk == order or hot else "soft")
        c.text(right, y, "Of the time", sm, "soft", right=True)
        head_line = y + sm + 14
        c.rule(edge, right, head_line)
        y = head_line + 1
        text_off = round((rep_h - fs * 1.38) / 2)
        tag_off = round((rep_h - sm * 1.38) / 2)
        sq = 10 if fs >= 16 else 9
        sq_off = round((rep_h - sq) / 2)
        share_pad = self.wide("100%", fs) + 16
        for s in rows:
            x = report.headline(s)
            path = s["report"]
            if self.compare_mode:
                picked = path in self.picked
                hot = c.hit(edge, y, right, y + rep_h, "open " + path, lambda p=path: self._pick_report(p))
                if hot or picked:
                    c.box(edge - 10, y, right + 10, y + rep_h, "track" if picked else "hover")
                if picked:
                    c.box(edge, y + sq_off, edge + sq, y + sq_off + sq, "ink")
                else:
                    c.create_rectangle(self.px(edge), self.px(y + sq_off), self.px(edge + sq), self.px(y + sq_off + sq),
                                       outline=self.colors["mute"], width=max(1, self.px(1)))
                gx = edge + sq + 10
                name = self.fit(s["game"], max(80, space - sq - 10), fs, True)
                c.text(gx, y + text_off, name, fs, bold=True)
            else:
                del_key = "pick rdel " + path
                hot = c.hit(edge, y, right, y + rep_h, "open " + path, lambda s=s: self.open(s))
                hot = hot or c.hot == del_key or self.focused == "open " + path
                if hot:
                    c.box(edge - 10, y, right + 10, y + rep_h, "hover")
                elif self.sure_report == path:
                    self.sure_report = None
                new = os.path.splitext(path)[0] == os.path.splitext(self.fresh or "")[0]
                new_w = (self.wide("new", sm) + 12) * new
                if hot:
                    del_txt = "Click again to delete" if self.sure_report == path else "Delete"
                    if self.wide(del_txt, sm) + 64 >= space - new_w:
                        del_txt = "Again?" if self.sure_report == path else "Del"
                    del_w = self.wide(del_txt, sm)
                    name = self.fit(s["game"], max(48, space - new_w - del_w - 14), fs, True)
                    c.text(edge, y + text_off, name, fs, bold=True)
                    if new:
                        c.text(edge + self.wide(name, fs, True) + 8, y + tag_off, "new", sm, "soft")
                    dx = edge + space - del_w           # in the same place in every row
                    over_d = c.hit(dx - 6, y, dx + del_w + 6, y + rep_h, del_key, lambda s=s: self._delete_report(s))
                    end_d = c.text(dx, y + tag_off, del_txt, sm, "bad" if self.sure_report == path else ("ink" if over_d else "soft"))
                    c.box(dx, end_d - 1, dx + del_w, end_d, "bad" if self.sure_report == path else ("ink" if over_d else "mute"))
                else:
                    name = self.fit(s["game"], max(80, space - new_w), fs, True)
                    c.text(edge, y + text_off, name, fs, bold=True)
                    if new:
                        c.text(edge + self.wide(name, fs, True) + 8, y + tag_off, "new", sm, "soft")
            for at, sk, cname, _, get in cols:
                hi = sk == order and sk != "started" or (cname == "Frame rate" and w >= 1180 and order == "started")
                c.text(at, y + text_off, get(s), fs, "ink" if hi else "soft", right=True)
            if x:
                c.box(limit, y + sq_off, limit + sq, y + sq_off + sq, rules.part(x["code"]) or "mute")
                c.text(right, y + text_off, report.share(x["share"]), fs, "soft", right=True)
                c.text(limit + sq + 7, y + text_off, self.fit(x["title"], right - limit - sq - 7 - share_pad, fs), fs)
            else:
                c.text(limit + sq + 7, y + text_off, "Too short to judge", fs, "soft")
            c.rule(edge, right, y + rep_h)
            y += rep_h + 1
        return y

    def open(self, s):
        self._start(session.current(s), "The report")
        if self.fresh and os.path.splitext(self.fresh)[0] == os.path.splitext(s["report"])[0]:
            self.fresh = None                           # it has been read, so it is no longer new
        self.rows = session.sessions(self.records)      # an old report has just been made anew

    def _start(self, path, what):
        def failed(why):
            self.oops = "%s could not be opened: %s" % (what, why)
        try:
            desktop.open_path(path, failed) if winapi.LINUX else os.startfile(path)
        except OSError as e:
            failed(e.strerror or e)

    def draw_settings(self, c, y, w, h):
        m, edge = self.ui, self.edge
        fs, sm = m["body"], m["sm"]
        side_rail = w >= 1320
        rail_w, gap = (m["rail"], m["gap"]) if side_rail else (0, 0)
        lw = w - rail_w - gap if side_rail else w
        label_w = 240 if side_rail and m["tier"] == "large" else 220 if side_rail else 200
        at = edge + label_w if lw >= 640 else edge

        def section(sy, name):
            c.text(edge, sy, name, fs, bold=True)
            return sy if at > edge else sy + fs + 14

        ly = section(y, "Colors")
        x = at - 13
        for key, text in (("windows", "Same as the desktop" if winapi.LINUX else "Same as Windows"), ("light", "Light"), ("dark", "Dark")):
            on, width = self.config.d["theme"] == key, self.wide(text, fs)
            if c.hit(x, ly - 6, x + width + 26, ly + fs + 12, "theme " + key, lambda k=key: self._theme(k)) or on:
                c.box(x, ly - 6, x + width + 26, ly + fs + 12, "track" if on else "hover")
            c.text(x + 13, ly, text, fs, "ink" if on else "soft")
            x += width + 30
        ly += fs + 38
        ly = self.corrected(c, at, ly, lw, side_rail, section)
        ly = self.kept(c, at, ly, lw, section)
        s = self.tracker.view["sample"]
        facts = self.tracker.view.get("facts") or {}
        sys_rows = self.system_rows(facts, s)
        about = "Headroom v%s only reads: it changes no setting, touches no game and sends nothing anywhere." % __version__ + (
            " It now uses %.1f%% of the processor itself." % (100 * s["own_cpu"] / s["cores"]) if s else "") + (
            " This early version for Linux finds only games from Steam by itself; any other has to be chosen once." if winapi.LINUX else "")
        keys = ("Keys: Ctrl+1 to Ctrl+5 switch between the pages, Tab and Enter choose something, Delete removes the chosen report, "
                "F5 refreshes Reports and Hardware, and Esc takes a choice back.")
        if not side_rail:
            c.rule(edge, edge + lw, ly)
            ly = section(ly + 24, "About")
            ly = c.text(at, ly, about, fs, "soft", width=min(620, edge + lw - at)) + 8
            ly = c.text(at, ly, keys, fs, "soft", width=min(620, edge + lw - at)) + 8
            ly = self.contact(c, at, ly) + 22
            if sys_rows:
                c.rule(edge, edge + lw, ly)
                ly = self.specs(c, edge, ly + 20, lw, "This PC", sys_rows) + 18
            if facts.get("ghelper"):
                c.rule(edge, edge + lw, ly)
                ly = self.ghelper_table(c, edge, ly + 20, lw, facts, s) + 18
            return ly + 8

        rail_x = edge + lw + gap
        ry = c.text(rail_x, y, "About", fs, bold=True) + 10
        ry = c.text(rail_x, ry, about, sm, "soft", width=rail_w) + 8
        ry = c.text(rail_x, ry, keys, sm, "soft", width=rail_w) + 8
        ry = self.contact(c, rail_x, ry) + 16
        if sys_rows:
            c.rule(rail_x, rail_x + rail_w, ry)
            ry = self.specs(c, rail_x, ry + 20, rail_w, "This PC", sys_rows)
        if facts.get("ghelper"):
            ry += 18
            c.rule(rail_x, rail_x + rail_w, ry)
            ry = self.ghelper_table(c, rail_x, ry + 20, rail_w, facts, s)
        bottom = max(ly, ry)
        c.vrule(edge + lw + gap // 2, y, bottom)
        return bottom + 8

    def corrected(self, c, at, ly, lw, side_rail, section):
        """The part of Settings about what the user has told Headroom of programs."""
        edge, fs = self.edge, self.ui["body"]
        c.rule(edge, edge + lw, ly)
        ly = section(ly + 24, "Your corrections")
        known = [(n, "is a game") for n in self.config.d["always"]] + [(n, "is not a game") for n in self.config.d["never"]]
        forget_w = self.wide("Forget", fs) + 12
        forget_x = min(edge + lw - forget_w, at + (420 if side_rail else 344))
        for n, what in known:
            text = self.fit(n, max(80, forget_x - at - 18 - self.wide(what, fs)), fs)
            c.text(at, ly, text, fs)
            c.text(at + self.wide(text, fs) + 6, ly, what, fs, "soft")
            if c.hit(forget_x - 4, ly - 5, forget_x + forget_w, ly + fs + 11, "forget " + n, lambda n=n: self._forget(n)):
                c.text(forget_x, ly, "Forget", fs)
            else:
                c.text(forget_x, ly, "Forget", fs, "soft")
            ly += fs + 20
        if not known:
            ly = c.text(at, ly, "Headroom finds games from Steam by itself. If you choose another game or correct Headroom under Programs, that is kept here." if winapi.LINUX else
                        "Headroom finds games by itself. If you correct it under Programs, that is kept here.", fs, "soft", width=min(680, edge + lw - at)) + 6
            self.link(c, at, ly, "Go to Programs", lambda: self.show("programs"), size=fs, key="goto programs")
            ly += fs + 16
        return ly + 10

    def kept(self, c, at, ly, lw, section):
        """The part of Settings about the games' records."""
        edge, fs, sm = self.edge, self.ui["body"], self.ui["sm"]
        c.rule(edge, edge + lw, ly)
        ly = section(ly + 24, "Records")
        ly = c.text(at, ly, self.records, fs, "soft", width=edge + lw - at) + 6
        if self.records_info is None:
            self.records_info = self._scan_records()
        rc, rb = self.records_info
        if rc:
            size_txt = "%.1f MB" % (rb / 1e6) if rb >= 1e6 else "%.0f KB" % max(1, rb / 1e3)
            ly = c.text(at, ly, "%d report%s · %s" % (rc, "" if rc == 1 else "s", size_txt), sm, "soft", width=edge + lw - at) + 6
        self.link(c, at, ly, "Open the folder", lambda: self._start(self.records, "The folder"), size=fs)
        copy_lbl = "Copied" if time.monotonic() - self.copied_at < 2.0 else "Copy path"
        self.link(c, at + self.wide("Open the folder", fs) + 26, ly, copy_lbl, self._copy_records, size=fs, key="copy path")
        ly += fs + 34
        return ly

    def contact(self, c, x, y):
        sm = self.ui["sm"]
        y = self.link(c, x, y, "See if there's a newer version", lambda: self._start(HOME + "/releases/latest", "GitHub"),
                      size=sm, key="newer") + 8         # Headroom never goes online, so it can't tell by itself
        y = self.link(c, x, y, "Report a bug or suggest something", lambda: self._start(HOME + "/issues/new/choose", "GitHub"),
                      size=sm, key="contact") + 8
        return self.link(c, x, y, "Share your hardware info", lambda: self.show("hardware"), size=sm, key="share")

    def draw_hardware(self, c, y, w, h):
        """The hardware report, in full, before anyone decides to share it."""
        m, edge = self.ui, self.edge
        fs, sm, s = m["body"], m["sm"], self.tracker.view["sample"]
        if self.shared is None and s:
            self.shared = probe.lines(probe.report(self.tracker.view.get("facts"), s, self.loop and self.loop.sampler))
            self.shared_at = 0.0                        # this one hasn't been copied yet
        y = c.text(edge, y, "Share your hardware info", fs, bold=True) + 8
        y = c.text(edge, y, "This helps Headroom work on more %s, most of all ones with AMD or Intel Arc graphics. Everything in the report is "
                   "on this page. It leaves out your name, your files, and your programs and games." % (
                       "laptops" if rules.is_laptop([s] if s else []) else "PCs"), fs, "soft", width=min(720, w)) + 8
        y = c.text(edge, y, "Nothing has been sent, and Headroom won't send it. If you want to share it, copy it and paste it into the form. "
                   "The form is on GitHub: it needs a free account, and anyone can read what you post.", fs, "soft", width=min(720, w)) + 8
        if s and not s.get("game"):
            y = c.text(edge, y, "It says the most while a game is open, because the graphics card is awake then.", fs, "soft", width=min(720, w)) + 8
        y += 6
        if self.shared is None:
            return c.text(edge, y, "Taking the first reading…", fs, "soft")
        x = edge
        for text, fn, key in (("Copied" if time.monotonic() - self.shared_at < 2.0 else "Copy the report", self._copy_shared, "share copy"),
                              ("Open the form", lambda: self._start(HOME + "/issues/new?template=hardware.yml", "GitHub"), "share form"),
                              ("Read again", lambda: self.show("hardware"), "share again")):
            end = self.link(c, x, y, text, fn, size=fs, key=key)
            x += self.wide("Copy the report" if key == "share copy" else text, fs) + 26
        y = end + 22
        c.rule(edge, edge + w, y)
        y += 20
        two = w >= 900
        gap = m["gap"] if two else 0
        cw = (w - gap) / 2 if two else w
        ends = [y, y]
        for i, (title, rows) in enumerate(self.shared):
            side = min(1, i // 2) if two else 0            # on Linux, there are five
            ends[side] = self.specs(c, edge + side * (cw + gap), ends[side], cw, title, rows) + 18
        return max(ends)

    def _copy_shared(self):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(probe.text(self.shared))
            self.shared_at = time.monotonic()
        except tk.TclError:
            self.oops = "The report could not be copied to the clipboard."

    def _copy_records(self):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.records)
            self.copied_at = time.monotonic()
        except tk.TclError:
            self.oops = "The path could not be copied to the clipboard."

    def _theme(self, key):
        self.config.d["theme"] = key
        self.oops = self.config.save()
        self.dress()

    # ---- which program is the game

    def deny(self):
        """What is being followed is no game. That deletes its record, so with more than a minute in it, it takes two clicks."""
        v = self.tracker.view
        g = (v.get("sample") or {}).get("game")
        if g and v["played"] >= session.SHORT and self.sure != g["pid"]:
            self.sure = g["pid"]
        elif g:
            self.sure = None
            self.tracker.set_discard(g["pid"])
            # on Linux, many games call themselves the same, so it's the name from Steam's library that counts
            self.oops = self.config.mark(g["name"] if winapi.LINUX else g["exe"], False)
            self._tell_finder()

    def choose(self, name):
        self.tracker.set_discard(None)
        denied = self.loop.sampler.finder.denied.get(name.lower()) if winapi.LINUX and self.loop and self.loop.sampler else None
        name = denied or name                           # what belongs to a game from Steam brings that game back
        said = self.config.mark(name, None if denied else True)
        self._tell_finder(name.lower())
        self.show("now")
        self.oops = said

    def _forget(self, name):
        self.tracker.set_discard(None)                  # it is a game after all: keep its record
        self.oops = self.config.mark(name, None)
        self._tell_finder()

    def _tell_finder(self, wanted=None):
        if self.loop and self.loop.sampler:
            self.loop.sampler.finder.configure(self.config.d["never"], self.config.d["always"], wanted)

    def quit(self):
        try:
            if self.loop:
                try:
                    st = "zoomed" if winapi.LINUX and self.root.attributes("-zoomed") else self.root.state()
                    if st == "zoomed":
                        self.config.d["max"] = True
                    elif st == "normal":
                        self.config.d["max"] = False
                        self.config.d["geo"] = self.root.geometry()
                    self.config.save()
                except tk.TclError:
                    pass
                self.loop.stop.set()
                self.loop.join(4)
                if not self.loop.is_alive():
                    self.tracker.close()                # else the open record is finished at the next start
        finally:
            self.root.destroy()

    def run(self):
        self.root.mainloop()
