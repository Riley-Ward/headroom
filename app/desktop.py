"""What the window needs from a Linux desktop. On Windows, ui.py asks Windows itself and ink.py draws the lines."""
import contextlib
import ctypes as C
import errno
import os
import re
import signal
import struct
import subprocess
import sys
import threading
import time

from . import linux


def scale(root):
    """How much larger than usual the desktop wants its X programs to be. KDE and others say it as Xft.dpi; 1 if nobody does."""
    dpi = _dpi(_resources())
    if not dpi:
        return 1.0
    # Tk turns a font's height into points with its own dots per inch, and Xft turns it back with the desktop's: with two numbers, text gets too large
    root.tk.call("tk", "scaling", dpi / 72)
    return min(4.0, max(1.0, dpi / 96))


def _resources():
    """What the desktop tells all X programs, as text."""
    try:
        x = C.CDLL("libX11.so.6")
        x.XOpenDisplay.restype, x.XResourceManagerString.restype = C.c_void_p, C.c_char_p
        x.XResourceManagerString.argtypes = x.XCloseDisplay.argtypes = [C.c_void_p]
        d = x.XOpenDisplay(None)
        if not d:
            return ""
        said = (x.XResourceManagerString(d) or b"").decode(errors="replace")
        x.XCloseDisplay(d)
    except (OSError, AttributeError):
        return ""
    return said


def _dpi(said):
    dpi = re.search(r"^Xft\.dpi:\s*(\d+(?:\.\d+)?)\s*$", said, re.M)
    return float(dpi[1]) if dpi and 48 <= float(dpi[1]) <= 960 else None


def setting(raw, path):
    """A text from the file in which GNOME and Cinnamon keep their settings, or None. It's a table of names and values, and every name hangs
    from the one before it: color-scheme from interface/, and that from desktop/. glib's gvdb-format.h has the whole description."""
    try:
        if raw[:8] != b"GVariant":
            return None
        start, end = struct.unpack_from("<II", raw, 16)
        filters, buckets = struct.unpack_from("<II", raw, start)
        rows = raw[start + 8 + 4 * (filters & 0x07FFFFFF) + 4 * buckets:end]
        rows = list(struct.iter_unpack("<4xIIHcxII", rows[:len(rows) // 24 * 24]))
        for above, at, long, kind, first, last in rows:
            name = raw[at:at + long].decode()
            if kind != b"v" or not name or not path.endswith(name):
                continue
            for _ in range(20):                         # no name has more parts, and a damaged file could lead in a circle
                if above >= len(rows) or len(name) > len(path):
                    break
                above, at, long = rows[above][:3]
                name = raw[at:at + long].decode() + name
            said, _, sort = raw[first:last].rpartition(b"\0")
            if name == path and sort == b"s":
                return said.rstrip(b"\0").decode()
    except (struct.error, ValueError):
        pass
    return None


def dark():
    """Whether the desktop's colours are dark ones: GNOME's, Cinnamon's or KDE's own, or else what another desktop tells GTK programs. Light if nobody says."""
    own, now = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), (os.environ.get("XDG_CURRENT_DESKTOP") or "").lower()
    for desk, path in (("gnome", "/org/gnome/desktop/interface/color-scheme"), ("cinnamon", "/org/cinnamon/desktop/interface/gtk-theme")):
        said = setting(linux.files.raw(own + "/dconf/user", 1 << 22), path) if desk in now else None
        if said:
            return "dark" in said.lower()
    for folder in [own] + (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":"):
        said = linux.files.read(folder + "/kdeglobals", 1 << 17) or ""
        back = re.search(r"^\[Colors:Window\]\n(?:(?!\[).*\n)*?BackgroundNormal=(\d+),(\d+),(\d+)", said + "\n", re.M)
        if back:
            r, g, b = map(int, back.groups())
            return 0.299 * r + 0.587 * g + 0.114 * b < 128
        name = re.search(r"^ColorScheme=(.+)$", said, re.M)
        if name:
            return "dark" in name[1].lower()
    said = linux.files.read(own + "/gtk-3.0/settings.ini") or ""
    return bool(re.search(r"^gtk-application-prefer-dark-theme\s*=\s*(1|true)\s*$", said, re.M | re.I))


def outside():
    """The environment for a program of the system. The download starts itself with one in which its own libraries come first, and a browser could fail with those."""
    env = dict(os.environ)
    if getattr(sys, "frozen", False):
        env = {k: v for k, v in env.items() if not k.startswith("_PYI_") and k not in ("LD_LIBRARY_PATH", "LD_LIBRARY_PATH_ORIG", "TCL_LIBRARY", "TK_LIBRARY")}
        if os.environ.get("LD_LIBRARY_PATH_ORIG"):      # what the user had set before
            env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH_ORIG"]
    return env


def open_path(path, failed):
    """Opens a page or a folder with the program that the user has chosen for it. If there's none, `failed` is told so a moment later."""
    if path.startswith("/") and not os.path.exists(path):
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), path)
    try:
        p = subprocess.Popen(["xdg-open", path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, env=outside())
    except FileNotFoundError:
        raise OSError(errno.ENOENT, "xdg-open is missing, which comes with the package xdg-utils") from None
    start = time.monotonic()

    def wait():                                         # else it stays in the list of programs after it has ended
        if p.wait() in (3, 4) and time.monotonic() - start < 10:            # its own numbers; later, it's what a browser has ended with
            failed("this desktop knows no program for it")
    threading.Thread(target=wait, daemon=True).start()


def when_told_to_end(end):
    """Calls `end` when the terminal in which Headroom was started closes, or somebody presses Ctrl and C there. The second time, it ends at once."""
    def told(number, _):
        signal.signal(number, signal.SIG_DFL)
        end()
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(number) is not signal.SIG_IGN:                  # as after `nohup`
            signal.signal(number, told)


class OnlyOne:
    """Keeps a second window from opening. The second Headroom touches the file instead, and the first one then comes to the front."""

    def __init__(self, folder=None):
        self.path = os.path.join(folder or os.environ.get("XDG_RUNTIME_DIR") or os.path.expanduser("~"), ".headroom-one-window")
        self.file = self.seen = None

    def first(self):
        import fcntl
        try:
            self.file = open(self.path, "a")
            fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.file.close()
            with contextlib.suppress(OSError):          # the file may be gone by now, but the first window isn't
                os.utime(self.path)
            return False
        except OSError:
            return True                                 # two windows are better than none
        self.seen = os.stat(self.path).st_mtime_ns
        return True

    def called(self):
        """Whether somebody has started Headroom again since the last time that this was asked."""
        if self.seen is None:
            return False
        try:
            before, self.seen = self.seen, os.stat(self.path).st_mtime_ns
        except OSError:
            return False
        return self.seen != before


# ---------------------------------------------------------------- smooth lines

_RGB24, _ROUND = 1, 1
_lib = None


def _cairo():
    global _lib
    if _lib is None:
        g, p, d, i = C.CDLL("libcairo.so.2"), C.c_void_p, C.c_double, C.c_int
        for name, args, back in (
                ("image_surface_create_for_data", (p, i, i, i, i), p), ("surface_status", (p,), i), ("surface_flush", (p,), None), ("surface_destroy", (p,), None),
                ("create", (p,), p), ("destroy", (p,), None), ("set_source_rgb", (p, d, d, d), None), ("paint", (p,), None), ("set_line_width", (p, d), None),
                ("set_line_join", (p, i), None), ("set_dash", (p, p, i, d), None), ("move_to", (p, d, d), None), ("line_to", (p, d, d), None), ("stroke", (p,), None)):
            f = getattr(g, "cairo_" + name)
            f.argtypes, f.restype = args, back
        _lib = g
    return _lib


def picture(w, h, ground, lines):
    """The same as ink.picture, drawn by Cairo, which nearly every desktop has. Without it that's an OSError, and the window draws jagged lines."""
    try:
        g = _cairo()
    except AttributeError:
        raise OSError("not the Cairo that is known") from None
    w, h = max(4, w // 4 * 4), max(1, h)
    pixels = C.create_string_buffer(w * h * 4)
    image = g.cairo_image_surface_create_for_data(pixels, _RGB24, w, h, w * 4)
    try:
        if g.cairo_surface_status(image):
            raise OSError("Cairo made no picture")
        area, color = g.cairo_create(image), lambda c: [int(c[k:k + 2], 16) / 255 for k in (1, 3, 5)]
        g.cairo_set_source_rgb(area, *color(ground))
        g.cairo_paint(area)
        g.cairo_set_line_join(area, _ROUND)
        for c, width, dash, points in lines:
            if len(points) < 2:
                continue
            g.cairo_set_source_rgb(area, *color(c))
            g.cairo_set_line_width(area, width)
            g.cairo_set_dash(area, (C.c_double * len(dash or ()))(*(dash or ())), len(dash or ()), 0)
            g.cairo_move_to(area, *points[0])
            for x, y in points[1:]:
                g.cairo_line_to(area, x, y)
            g.cairo_stroke(area)
        g.cairo_destroy(area)
        g.cairo_surface_flush(image)
    finally:
        g.cairo_surface_destroy(image)
    raw, out = pixels.raw, bytearray(w * h * 3)         # four bytes each, blue first; Tk wants three, red first
    out[0::3], out[1::3], out[2::3] = raw[2::4], raw[1::4], raw[0::4]
    return w, b"P6 %d %d 255\n" % (w, h) + bytes(out)


def icons(path):
    """The pictures in an .ico file that are PNGs, the largest first: Tk can't read the file itself on Linux."""
    try:
        with open(path, "rb") as f:
            raw = f.read(1 << 20)
    except OSError:
        return []
    out = []
    for n in range(int.from_bytes(raw[4:6], "little")):
        size, at = (int.from_bytes(raw[k:k + 4], "little") for k in (14 + 16 * n, 18 + 16 * n))
        if raw[at:at + 4] == b"\x89PNG":
            out.append(raw[at:at + size])
    return sorted(out, key=len, reverse=True)
