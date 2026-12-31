"""What G-Helper (the small control app for ASUS laptops) has set. Read-only.

The meanings are from G-Helper's source at version 0.291: ModeControl.cs, Modes.cs,
AppConfig.cs, AsusACPI.cs, NvidiaGpuControl.cs, GPUModeControl.cs. `_N` in a key is the mode's number.
"""
import json
import os

from .pc import winapi

NAMES = {0: "Balanced", 1: "Turbo", 2: "Silent"}
MODES = 20                                              # G-Helper stops at this number too
POWER = {1: "Best performance", 2: "Best power efficiency"}     # Windows power mode when a mode names none


def _num(d, key):
    try:
        return int(d[key])
    except (KeyError, TypeError, ValueError):
        return None


def profile(d, n, base_w=None):
    """What mode `n` sets, or None if there is no such mode. A value G-Helper leaves alone is None."""
    base = n if n in NAMES else _num(d, "mode_base_%d" % n)
    if base is None or base < 0:
        return None
    get = lambda key: _num(d, "%s_%d" % (key, n))
    out = {"n": n, "base": base, "name": NAMES.get(n) or str(d.get("mode_name_%d" % n) or "Custom %d" % (n - 2)),
           "cpu_w": None, "cpu_burst_w": None, "gpu_w": None, "gpu_c": None, "gpu_mhz": None, "boost": get("auto_boost"),
           "fans": get("auto_apply") == 1}              # a fan curve of the user's own is in use
    if out["boost"] is not None and out["boost"] < 0:
        out["boost"] = None
    # the processor's limits count only when "Apply Power Limits" is ticked, and only if all four are in range
    total, slow, fast, cpu = (get("limit_" + k) for k in ("total", "slow", "fast", "cpu"))
    if slow is None or slow < 0:
        slow = total
    if get("auto_apply_power") == 1 and all(v is not None and v >= 5 for v in (total, slow, fast, cpu)):
        out["cpu_w"], out["cpu_burst_w"] = total, max(slow, total)
    # the card's: its base power (what NVIDIA calls the default limit), plus GPU Power, plus Dynamic Boost
    more, dynamic, temp, clock = get("gpu_power"), get("gpu_boost"), get("gpu_temp"), get("gpu_clock_limit")
    if base_w and more is not None and more >= 0 and dynamic is not None and dynamic >= 0:
        out["gpu_w"] = base_w + more + dynamic
    if temp is not None and 75 <= temp <= 87:
        out["gpu_c"] = temp
    if clock is not None and (_num(d, "min_gpu_clock") or 400) <= clock < 3000:
        out["gpu_mhz"] = clock
    out["power_mode"] = winapi.OVERLAYS.get(str(d.get("powermode_%d" % n) or "").lower()) or POWER.get(base, "Balanced")
    return out


class GHelper:
    """Ask `state` as often as you like: the file is read only after it has changed."""

    def __init__(self):
        self.pid = self.path = self.stamp = None
        self.d = {}

    def _find(self, procs):
        """Is G-Helper running? Without it, nobody knows whether its settings are in force."""
        if winapi.LINUX:                                # there's a copy for Linux by someone else, whose settings may mean something else
            return False
        p = procs.get(self.pid)
        if p and p.name.lower().startswith(("ghelper", "g-helper")):
            return True
        found = [(p.name.lower() not in ("ghelper.exe", "g-helper.exe"), pid) for pid, p in procs.items()
                 if p.name.lower().startswith(("ghelper", "g-helper"))]                 # a second download is "GHelper (1).exe"
        self.pid = min(found)[1] if found else None
        if self.pid is None:
            return False
        beside = os.path.join(os.path.dirname(winapi.process_path(self.pid)), "config.json")
        usual = os.path.join(os.environ.get("APPDATA", ""), "GHelper", "config.json")
        path = beside if os.path.isabs(beside) and os.path.isfile(beside) else usual
        if path != self.path:
            self.path, self.stamp, self.d = path, None, {}
        return True

    def _load(self):
        try:
            st = os.stat(self.path)
            stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
            if stamp != self.stamp:
                d = json.loads(winapi.read_shared(self.path).decode("utf-8-sig"))
                if isinstance(d, dict):
                    self.d, self.stamp = d, stamp
        except (OSError, ValueError, RecursionError):
            pass                                        # being saved right now: keep the last good one, try again

    def state(self, procs, base_w=None, max_w=None):
        """{mode, eco, modes} or None. `mode` is the present mode's profile, `modes` holds all of them.
        `eco` is "auto" when G-Helper switches the card off by itself on battery (its Optimized setting)."""
        if not self._find(procs):
            return None
        self._load()
        now = _num(self.d, "performance_mode")
        if now is None:
            return None
        modes = [m for m in (profile(self.d, n, base_w) for n in range(MODES)) if m]
        for i, m in enumerate(modes):
            if any(m["name"] == x["name"] for x in modes[:i]):          # the user may name two modes alike
                m["name"] += " (custom %d)" % (m["n"] - 2)
            if m["gpu_w"] and max_w:
                m["gpu_w"] = min(m["gpu_w"], max_w)
        if not modes:
            return None
        mode = next((m for m in modes if m["n"] == now), modes[0])     # an unknown number means Balanced
        return {"mode": mode, "modes": modes,
                "eco": _num(self.d, "gpu_mode") == 0 and ("auto" if _num(self.d, "gpu_auto") == 1 else True)}
