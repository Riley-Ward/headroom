"""Headroom: what is slowing this PC down, before a game and during it.

    headroom.pyw                        the window
    headroom.pyw --check [s]            the check before a game, as text (default 15 seconds)
    headroom.pyw --watch [s]            follow the game that is open, as text (default 60 seconds)
    headroom.pyw --probe [file] [--json]  the hardware report, as text or JSON (a file always gets JSON)
    headroom.pyw --version                print the version and exit
"""
import ctypes
import os
import sys
import time


def base_dir():
    """Writable app folder: beside the exe when frozen, repo root when run from source."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def by_winget(here):
    """Whether winget put the program here. It deletes this whole folder when it upgrades or removes Headroom."""
    parent = os.path.dirname(here)                      # winget names it after the package, or keeps its list of files in it
    return (os.path.basename(parent).lower().startswith("rileyward.headroom_")
            or os.path.isfile(os.path.join(parent, "RileyWard.Headroom_Microsoft.Winget.Source_8wekyb3d8bbwe.db")))


def data_dir(here=None):
    """Prefer `<here>\\data`, falling back to `%LOCALAPPDATA%\\Headroom\\data` if read-only, inside `%TEMP%` or winget's.
    On Linux, that's `~/.local/share/headroom`, and the short-lived folders are /tmp and $TMPDIR."""
    here = here or base_dir()
    # real paths, because %TEMP% can be in the short 8.3 form (C:\Users\SOMEON~1\...)
    real = lambda p: os.path.normcase(os.path.realpath(p)).rstrip(os.sep) + os.sep
    passing = (os.environ.get("TEMP"), os.environ.get("TMP")) if os.name == "nt" else (os.environ.get("TMPDIR"), "/tmp", "/var/tmp")
    short_lived = any(real(here).startswith(real(t)) for t in passing if t) or by_winget(here)
    candidate = os.path.join(here, "data")
    target = candidate if os.path.isdir(candidate) else here
    if not short_lived and (os.path.isdir(candidate) or not os.path.exists(candidate)):    # not if a file has that name
        try:
            probe_f = os.path.join(target, ".write_test")
            with open(probe_f, "w", encoding="utf-8") as f:
                f.write("")
            os.remove(probe_f)
            return candidate
        except OSError:
            pass
    if os.name != "nt":
        chosen = os.environ.get("XDG_DATA_HOME") or ""
        return os.path.join(chosen if os.path.isabs(chosen) else os.path.expanduser("~/.local/share"), "headroom")      # only whole paths count there
    local = os.environ.get("LOCALAPPDATA") or here
    return os.path.join(local, "Headroom", "data")


def _dpi_aware():
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        pass


HERE = base_dir()
if not getattr(sys, "frozen", False):
    sys.path.insert(0, HERE)


def text_mode(kind, seconds):
    from app import rules, sampler, session
    from app.pc import winapi
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    _dpi_aware()
    winapi.lower_own_priority()
    s, ss, end, last = sampler.Sampler(), [], time.monotonic() + seconds, None
    tracker = session.Tracker()                         # judges as the window does, and records nothing
    while time.monotonic() < end:
        x = s.read()
        if x:
            ss.append(x)
            if kind == "--watch":
                v, g = tracker.add(x, s.facts()), x["game"]
                playing = v["mode"] == "game"
                print("%s  %-18s %-8s fps %-6s gpu %3s%% %5s/%s W %s °C  cpu %4.1f%% %s W %s °C %s MHz  thread %s  held %s  mode %s" % (
                    time.strftime("%H:%M:%S"), g["name"][:18] if g else "no game", v["conf"] if playing else "", g and g["fps"], x["gpu"],
                    x["gpu_w"], x["gpu_lim"], x["gpu_c"], x["cpu"], x["cpu_w"], x["cpu_c"], x["cpu_top"],
                    g and g["thread"], x["held"], x["mode"]))
                now = [v["main"]] + v["also"] if playing else []
                if [e["code"] for e in now] != last:
                    last = [e["code"] for e in now]
                    for i, e in enumerate(now):
                        print("   %s %s%s. %s %s" % ("also:" if i else ">>", e["title"], " (probably)" if not i and v["conf"] == "medium" else "", e["detail"], e["advice"]))
        time.sleep(1)
    if kind == "--check":
        g = ss[-1]["game"] if ss else None
        if g:
            print("%s is open, so this is not a check from before the game. Use --watch." % g["name"])
        else:
            c = rules.precheck(ss, s.facts())
            print(c["title"])
            for i in c["items"]:
                print(" [%-4s] %s. %s %s" % (i["level"], i["title"], i["detail"], i["advice"]))
    print("own processor use: %.2f%% of the PC" % (100 * rules.mean(x["own_cpu"] for x in ss) / (os.cpu_count() or 1)))
    s.close()


def probe_mode(args):
    import json
    from app import probe
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    _dpi_aware()
    data = probe.run_probe()
    out_json = json.dumps(data, indent=2)
    want_json = "--json" in args
    path = next((a for a in args if a != "--json"), None)
    if path:
        with open(path, "w", encoding="utf-8") as f:
            f.write(out_json + "\n")
    if want_json:
        print(out_json)
        return
    print(probe.text(probe.lines(data)))
    if path:
        print("Saved JSON probe to %s" % path)


def stopped(data):
    """Keeps the present error in the log. Returns what to tell the user."""
    import traceback
    why = traceback.format_exc()
    try:
        os.makedirs(data, exist_ok=True)
        log = os.path.join(data, "error.log")
        with open(log, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S\n") + why + "\n")
        where = "Details are in %s." % log
    except OSError:
        where = "This folder can't be written to: " + data
    return "Headroom has stopped: %s\n\n%s" % (why.strip().splitlines()[-1], where)


def on_linux():
    """The window on Linux."""
    from app import desktop
    lock = desktop.OnlyOne()
    if not lock.first():
        print("Headroom is already open.")
        return
    data = data_dir(HERE)
    try:
        import tkinter                                  # noqa: F401
    except ImportError as e:
        if getattr(sys, "frozen", False):               # Tk comes with the download, but what it needs of a desktop may not be there
            sys.exit("Headroom's window can't open here: %s" % e)
        sys.exit("Headroom's window needs Tk, which Linux often leaves out of Python. On Arch and CachyOS it's in the package tk, "
                 "on Debian, Ubuntu and Mint in python3-tk, and on Fedora in python3-tkinter.")
    try:
        from app.ui import App
        app = App(data, lock=lock)
        desktop.when_told_to_end(lambda: app.root.after_idle(app.quit))
        app.run()
    except Exception as e:                              # noqa: BLE001 - it goes into the log as well
        if isinstance(e, tkinter.TclError) and "display" in str(e):
            sys.exit("Headroom needs a desktop for its window, and there is none here that it can reach (%s). "
                     "On a Wayland desktop, it needs Xwayland, which nearly all of them start by themselves." % e)
        sys.exit(stopped(data))


def main():
    if sys.maxsize <= 2 ** 32:
        msg = "Headroom needs 64-bit Python 3.13 (32-bit Python can't read 64-bit Windows process info or NVIDIA NVML)."
        try:
            ctypes.windll.user32.MessageBoxW(None, msg, "Headroom", 0x10)
        except (AttributeError, OSError):
            print(msg, file=sys.stderr)
        return
    if len(sys.argv) > 1 and sys.argv[1] == "--version":
        from app import __version__
        print("Headroom v%s" % __version__)
        return
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        sys.exit("Headroom needs no root rights. Please start it as yourself, without sudo.")
    if len(sys.argv) > 1 and sys.argv[1] == "--probe":
        probe_mode(sys.argv[2:])
        return
    if sys.platform != "win32":
        if len(sys.argv) > 1:
            me = ("" if getattr(sys, "frozen", False) else "python3 ") + sys.argv[0]
            said = "On Linux, only the window and the hardware report work so far:\n  %s\n  %s --probe" % (me, me)
            if sys.argv[1] not in ("--help", "-h"):
                sys.exit(said)
            print(said)
            return
        on_linux()
        return
    if len(sys.argv) > 1 and sys.argv[1] in ("--check", "--watch"):
        try:
            seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 15 if sys.argv[1] == "--check" else 60
        except ValueError:
            sys.exit("%s takes a number of seconds, such as: headroom.pyw %s 30" % (sys.argv[1], sys.argv[1]))
        text_mode(sys.argv[1], seconds)
        return
    k, u = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.windll.user32
    k.CreateMutexW.restype = ctypes.c_void_p
    main.lock = k.CreateMutexW(None, False, "Headroom-one-window")
    if ctypes.get_last_error() == 183:                  # already open: bring it to the front
        u.FindWindowW.restype = ctypes.c_void_p
        w = ctypes.c_void_p(u.FindWindowW(None, "Headroom"))
        if u.IsIconic(w):
            u.ShowWindow(w, 9)
        u.SetForegroundWindow(w)
        return
    data = data_dir(HERE)                               # only the window keeps anything
    try:
        from app.ui import App
        App(data).run()
    except Exception:                                   # noqa: BLE001 - pythonw would hide it
        u.MessageBoxW(None, stopped(data), "Headroom", 0x10)


if __name__ == "__main__":
    main()
