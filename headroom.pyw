"""Headroom: what is slowing this PC down, before a game and during it.

    headroom.pyw                        the window
    headroom.pyw --check [s]            the check before a game, as text (default 15 seconds)
    headroom.pyw --watch [s]            follow the game that is open, as text (default 60 seconds)
    headroom.pyw --probe [file] [--json]  anonymized sensor capability summary (writes JSON if file is given)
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


def data_dir(here=None):
    """Prefer `<here>\\data`, falling back to `%LOCALAPPDATA%\\Headroom\\data` if read-only or inside `%TEMP%`."""
    here = here or base_dir()
    # real paths, because %TEMP% can be in the short 8.3 form (C:\Users\SOMEON~1\...)
    real = lambda p: os.path.normcase(os.path.realpath(p)).rstrip("\\") + "\\"
    in_temp = any(real(here).startswith(real(t)) for t in (os.environ.get("TEMP"), os.environ.get("TMP")) if t)
    candidate = os.path.join(here, "data")
    target = candidate if os.path.isdir(candidate) else here
    if not in_temp:
        try:
            probe_f = os.path.join(target, ".write_test")
            with open(probe_f, "w", encoding="utf-8") as f:
                f.write("")
            os.remove(probe_f)
            return candidate
        except OSError:
            pass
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
    from app import rules, sampler, session, winapi
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    _dpi_aware()
    winapi.lower_own_priority()
    s, ss, base, end, last = sampler.Sampler(), [], {}, time.monotonic() + seconds, None
    while time.monotonic() < end:
        x = s.read()
        if x:
            ss.append(x)
            if kind == "--watch":
                code, conf = rules.limiter(ss[-60:], s.facts(), base)
                g = x["game"]
                print("%s  %-18s %-8s fps %-6s gpu %3s%% %5s/%s W %s °C  cpu %4.1f%% %s W %s °C %s MHz  thread %s  held %s  mode %s" % (
                    time.strftime("%H:%M:%S"), g["name"][:18] if g else "no game", conf if g else "", g and g["fps"], x["gpu"],
                    x["gpu_w"], x["gpu_lim"], x["gpu_c"], x["cpu"], x["cpu_w"], x["cpu_c"], x["cpu_top"],
                    g and g["thread"], x["held"], x["mode"]))
                if code != last:
                    last = code
                    e = rules.explain(code, ss[-rules.CAP_WINDOW:], s.facts(), base)
                    print("   >> %s. %s %s" % (e["title"], e["detail"], e["advice"]))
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
    print("Headroom v%s sensor probe (anonymized: no usernames, paths, or app names)" % data["version"])
    print("  OS: %s | CPU: %s (%s threads)" % (data["os"], data["cpu_name"] or "unknown", data["cores"]))
    print("  GPU: %s%s" % (data["gpu_name"] or "none via NVML", " (driver %s)" % data["gpu_driver"] if data["gpu_driver"] else ""))
    for label, val in data["capabilities"].items():
        print("  %-18s %s" % (label + ":", val))
    print("  PDH counters:      %d present | Energy: %s | Thermal zones: %s" % (
        len(data["pdh"]["counters_present"]),
        ", ".join(data["pdh"]["energy_instances"]) or "none",
        ", ".join("%.1f °C" % z for z in data["pdh"]["thermal_zones_c"]) or "none"))
    if data["nvml_field_check"]["fields_ok"]:
        print("  NVML held fields:  %s (swtherm==power: %s)" % (
            ", ".join(data["nvml_field_check"]["fields_ok"]), data["nvml_field_check"]["swtherm_equals_power"]))
    if path:
        print("Saved JSON probe to %s" % path)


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
    if len(sys.argv) > 1 and sys.argv[1] == "--probe":
        probe_mode(sys.argv[2:])
        return
    if len(sys.argv) > 1 and sys.argv[1] in ("--check", "--watch"):
        text_mode(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else (15 if sys.argv[1] == "--check" else 60))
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
        u.MessageBoxW(None, "Headroom has stopped: %s\n\n%s" % (why.strip().splitlines()[-1], where), "Headroom", 0x10)


if __name__ == "__main__":
    main()
