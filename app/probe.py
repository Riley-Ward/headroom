"""What this PC has and what can be read from it: the hardware report, which people can share.
No usernames, paths, programs or games: whatever is added here is shown to the user and may end up on a public page."""
import re
import sys
import time
from collections import Counter

from . import __version__, rules, sampler, vendors
from .pc import winapi


MAKERS = (0x10DE, 0x1002, 0x8086, 0x5143)             # NVIDIA, AMD, Intel, Qualcomm
READINGS = ("ac", "gpu", "gpu_w", "gpu_lim", "gpu_c", "gpu_target", "gpu_mhz", "vram", "vram_total",
            "cpu", "cpu_w", "cpu_c", "cpu_top", "cpu_base", "cpu_limit", "batt_w")
# what `capabilities` says on Linux instead
ON_LINUX = {"Unavailable (no Energy Meter)": "Unavailable (no power meter that is open to users)", "Motherboard zone only": "The processor's own sensor",
            "Display counter (full screen only)": "The X server (the window in front)", "None (Windows power mode)": "None (the laptop's power mode)",
            "Resting on battery; read once a program uses the card": "Asleep; read once a program uses the card"}

# what the firmware says if nobody gave this PC a name, as on many that were put together from parts
NAMELESS = re.compile(r"\b(default string|to be filled by o\.?e\.?m\.?|system (product name|manufacturer|version)|not (applicable|available|specified))(?!\w)", re.I)


def capabilities(facts, sample):
    """[(label, value)] describing what Windows exposes on this PC."""
    facts, sample = facts or {}, sample or {}
    out = []
    src = facts.get("gpu_source")
    if src == "pdh" and sample.get("gpu") is not None:
        out.append(("GPU load", "PDH (load & VRAM only)"))
    elif src == "adlx":
        out.append(("GPU load", "ADLX (AMD)"))
    elif src == "igcl":
        out.append(("GPU load", "IGCL (Intel)"))
    elif sample.get("gpu") is not None:
        drv = facts.get("gpu_driver")
        out.append(("GPU load", "NVML" + (" (%s)" % drv if drv else "")))
    elif sample.get("eco"):
        out.append(("GPU load", "Card switched off (G-Helper Eco)"))
    else:
        out.append(("GPU load", "Unavailable (no GPU telemetry)"))
    if sample.get("asleep"):                            # nothing is asked of a card that rests, see Sampler._asleep
        out.append(("GPU sensors", "Resting on battery; read once a program uses the card"))
    elif sample.get("gpu_w") is not None:
        out.append(("GPU power", "Yes" if sample.get("gpu_lim") else "Yes (no limit reported)"))
    else:
        out.append(("GPU power", "Unavailable"))
    if not sample.get("asleep"):
        out.append(("GPU temp", "Yes" if sample.get("gpu_c") is not None else "Unavailable"))
    if sample.get("asleep"):
        pass
    elif sample.get("gpu_mhz") is not None and sample.get("vram_total"):
        out.append(("GPU clock & VRAM", "Yes"))
    elif sample.get("vram_total") or sample.get("gpu_mhz") is not None:
        out.append(("GPU clock & VRAM", "Partial"))
    else:
        out.append(("GPU clock & VRAM", "Unavailable"))
    out.append(("CPU power", "Yes" if sample.get("cpu_w") is not None else "Unavailable (no Energy Meter)"))
    out.append(("CPU temp", "Motherboard zone only" if sample.get("cpu_c") is not None else "Unavailable"))
    out.append(("CPU boost flag", "Yes" if sample.get("boost") is not None else "Unavailable"))
    out.append(("Frame rate", "Display counter (full screen only)"))
    out.append(("Mode reader", "G-Helper" if facts.get("ghelper") else "None (Windows power mode)"))
    if facts.get("linux"):
        if sample.get("gpu") is None and facts.get("gpu_vendor") in (0x1002, 0x8086):
            out[0] = "GPU load", "Not on Linux yet (only NVIDIA)"
        out = [(k, ON_LINUX.get(v, v)) for k, v in out if (k, bool(sample.get("asleep"))) != ("GPU load", True)]
        if not rules.is_laptop([sample] if sample else []):
            out = [(k, v.replace("the laptop's power mode", "the PC's power mode")) for k, v in out]
    return out


def snapshot(facts, sample):
    """Anonymized capability dict safe to share for compatibility debugging."""
    facts, sample = facts or {}, sample or {}
    wv = sys.getwindowsversion() if hasattr(sys, "getwindowsversion") else None
    hz = facts.get("refresh")
    modes = facts.get("ghelper") or []
    return {
        "schema": 2,
        "version": __version__,
        "os": facts.get("linux") or ("%d.%d.%d" % (wv.major, wv.minor, wv.build) if wv else ""),
        "cpu_name": facts.get("cpu_name") or "",
        "cores": sample.get("cores") or facts.get("cores"),
        "gpu_name": (facts.get("gpu_name") or "") if facts.get("gpu_vendor") in (None, *MAKERS) else "",        # see `details`
        "gpu_driver": facts.get("gpu_driver") or "",
        "gpu_max_w": facts.get("gpu_max_w"),
        "gpu_max_mhz": facts.get("gpu_max_mhz"),
        "display": {"w": hz[0], "h": hz[1], "hz": hz[2], "max_hz": hz[3]} if hz else None,
        "memory_gb": round(sample["ram_total"] / 2 ** 30, 1) if sample.get("ram_total") else None,
        "power_mode": facts.get("power_mode") or "",
        "ghelper": {"running": bool(modes), "mode_count": len(modes),
                    "has_cpu_limits": any(m.get("cpu_w") for m in modes),
                    "has_gpu_limits": any(m.get("gpu_w") for m in modes),
                    "has_boost": any(m.get("boost") is not None for m in modes)},
        "sensors": {
            "gpu_load": sample.get("gpu") is not None,
            "gpu_w": sample.get("gpu_w") is not None,
            "gpu_lim": sample.get("gpu_lim") is not None,
            "gpu_c": sample.get("gpu_c") is not None,
            "gpu_target": sample.get("gpu_target") is not None,
            "gpu_mhz": sample.get("gpu_mhz") is not None,
            "vram": sample.get("vram") is not None and bool(sample.get("vram_total")),
            "nvml_held_keys": sorted((sample.get("held") or {}).keys()),
            "cpu_w": sample.get("cpu_w") is not None,
            "cpu_c_acpi": sample.get("cpu_c") is not None,
            "cpu_top": sample.get("cpu_top") is not None,
            "cpu_base": sample.get("cpu_base") is not None,
            "boost_setting": sample.get("boost") is not None,
            "disk_bps": sample.get("disk_bps") is not None,
            "batt_w": sample.get("batt_w") is not None,
        },
        "capabilities": dict(capabilities(facts, sample)),
        # the numbers themselves: a wrong unit or the wrong card shows only in them
        "readings": dict({k: sample.get(k) for k in READINGS}, game_open=bool(sample.get("game"))),
    }


def _energy_labels(raw_pdh):
    """Sanitized Energy Meter domain tags (never includes user data)."""
    out = []
    for name, _ in raw_pdh.get("energy", ()):
        out.append(name[:48])
    return sorted(set(out))


def _engine_types(raw_pdh):
    luids, kinds = set(), set()
    for name, _ in raw_pdh.get("gpu_engine", ()):
        parts = name.split("_")
        if len(parts) >= 5 and parts[2] == "luid":
            luids.add("%s_%s" % (parts[3], parts[4]))
        if "_engtype_" in name:
            kinds.add(name.split("_engtype_", 1)[1][:32])
    return {"adapter_count": len(luids), "types": sorted(kinds - {""})}


def _sticks(found, slots):
    """"2 x 8 GB DDR5 at 5600 MT/s, 64 bits wide; 2 slots", with sticks that are the same put together."""
    kinds = Counter("%s%s%s%s%s" % ("%g GB" % x["gb"] if x["gb"] else "unknown size", " " + x["type"] if x["type"] else "",
                                    " at %d MT/s" % x["runs"] if x["runs"] else "", ", %d bits wide" % x["width"] if x["width"] else "",
                                    ", soldered" if x["soldered"] else "") for x in found)
    return "%s; %s" % (" + ".join("%d x %s" % (n, k) for k, n in kinds.items()), "%d slots" % slots if slots else "slots unclear") if found else ""


def _screen_on(s, cards):
    """The graphics chip that the main screen is wired to, or the game's screen while one is open."""
    at = s.frames.card(s.settings.get("display"))
    return next((a["name"] if a["vendor"] in MAKERS else "another maker's" for a in cards if a["luid"] == at), "")


def details(s):
    """What Windows and the driver offer beyond the readings in use, from a running sampler. Asks the card nothing."""
    raw, held, nv = s.raw, (s.prev or {}).get("held") or {}, getattr(s, "nv", None)
    cards = winapi.adapters()
    asked = nv and nv.ok and not s._off()
    return {
        **({"linux": {**winapi.details(), "X server": s.frames.about()}} if winapi.LINUX else {}),
        "model": " ".join(NAMELESS.sub("", winapi.model()).split()),
        "memory_sticks": _sticks(*s.sticks),
        "gpu_library": {
            "in_use": (getattr(nv, "source", "nvml") if asked else ""),
            "has": [vendors.ADLX_NAMES[n] for n in sorted(getattr(nv, "has", ()))] if asked else [],
            "crashed": [getattr(c, "source", "nvml") for c in (winapi.Nvidia, vendors.AmdGpu, vendors.IntelGpu) if c.broken],
        },
        # a virtual screen counts as a card too, and its name would tell which program made it
        "adapters": [{"name": a["name"] if a["vendor"] in MAKERS else "", "vendor_hex": "0x%04X" % a["vendor"], "vram_gb": round(a["vram"] / (2 ** 30), 1), "soft": a["soft"]}
                     for a in cards],
        "screen_on": _screen_on(s, cards),
        "pdh": {
            "counters_present": sorted(s.pdh.c.keys()),
            "energy_instances": _energy_labels(raw),
            "thermal_zones_c": [round(v / 10 - 273.15, 1) for _, v in raw.get("zone_temp", ()) if v > 2732],
            "gpu_engines": _engine_types(raw),
        },
        "nvml_field_check": {
            "fields_ok": sorted(held),
            "swtherm_equals_power": "swtherm" in held and "power" in held and held["swtherm"] == held["power"],
        },
    }


def report(facts, sample, running=None):
    """The whole hardware report: the same from --probe as from the page in the window."""
    d = snapshot(facts, sample)
    if running:
        d.update(details(running))
        d["sensors"]["nvml_held_keys"] = d["nvml_field_check"]["fields_ok"]        # a sample has all four, whether the driver told them or not
    return d


def lines(d):
    """The report in words: [(title, [(name, value)])]. The window shows exactly what it copies, so both come from here."""
    def num(v, unit, digits=0):
        return "" if v is None else "%.*f%s" % (digits, v, unit)

    def of(a, b, joint=" of "):
        return a + joint + b if a and b else a or b

    r, shown, helper = d["readings"], d["display"], d["ghelper"]
    gb = lambda v: None if v is None else v / 2 ** 30
    pdh, lib, held = d.get("pdh") or {}, d.get("gpu_library") or {}, d.get("nvml_field_check") or {}
    linux, more = "linux" in d, d.get("linux") or {}
    cards = ["%s (%smaker %s)" % (a["name"] or "unnamed", "" if linux and not a["vram_gb"] else "%s GB, " % a["vram_gb"], a["vendor_hex"])
             for a in d.get("adapters", ()) if not a["soft"]]
    engines = pdh.get("gpu_engines") or {}
    out = [
        ("This PC", [
            ("Model", d.get("model")),
            ("Linux" if linux else "Windows", d["os"]),
            ("Processor", of(d["cpu_name"], "%d threads" % d["cores"] if d["cores"] else "", ", ")),
            ("Memory", num(d["memory_gb"], " GB", 1)),
            ("Memory sticks", d.get("memory_sticks")),
            ("Graphics", "; ".join(cards) or d["gpu_name"]),
            ("Card in use", of(d["gpu_name"], "driver " + d["gpu_driver"] if d["gpu_driver"] else "", ", ")),
            ("Its maximum", of(num(d["gpu_max_w"], " W"), num(d["gpu_max_mhz"], " MHz"), ", ")),
            ("Screen", "%s x %s, %s Hz of %s Hz" % (shown["w"], shown["h"], shown["hz"], shown["max_hz"]) if shown else ""),
            ("Screen driven by", d.get("screen_on")),
            ("Power mode", d["power_mode"]),
            ("G-Helper", "%d modes; own limits for: %s" % (helper["mode_count"], ", ".join(
                t for k, t in (("has_cpu_limits", "processor"), ("has_gpu_limits", "graphics card"), ("has_boost", "boost"))
                if helper[k]) or "nothing") if helper["running"] else "" if linux else "not running")]),
        ("Readings at that moment", [
            ("Game open", "yes" if r["game_open"] else "no"),
            ("Power", "" if r["ac"] is None else "plugged in" if r["ac"] else "on battery"),
            ("Card load", num(r["gpu"], "%")),
            ("Card power", of(num(r["gpu_w"], " W", 1), num(r["gpu_lim"], " W"))),
            ("Card temp", of(num(r["gpu_c"], " °C"), num(r["gpu_target"], " °C"))),
            ("Card clock", num(r["gpu_mhz"], " MHz")),
            ("Video memory", of(num(gb(r["vram"]), " GB", 1), num(gb(r["vram_total"]), " GB", 1))),
            ("Processor load", num(r["cpu"], "%")),
            ("Processor power", num(r["cpu_w"], " W", 1)),
            ("Processor temp", num(r["cpu_c"], " °C")),
            ("Fastest core", of(num(r["cpu_top"], " MHz"), num(r["cpu_base"], " MHz"), ", rated ")),
            ("Speed limit", num(r["cpu_limit"], "%")),
            ("Battery", num(r["batt_w"], " W", 1))]),
        ("What Headroom can read", list(d["capabilities"].items())),
        ("Only on Linux", list(more.items())),
        ("For fixing problems", [
            ("Headroom", "%s, report format %d" % (d["version"], d["schema"])),
            ("Driver library", of(lib.get("in_use", ""), ", ".join(lib.get("has", ())), ": ") or ("none" if lib else "")),
            ("Crashed", ", ".join(lib.get("crashed", ()))),
            ("Missing sensors", ", ".join(k for k, v in d["sensors"].items() if v is False) or "none"),
            ("Slowdown timers", ", ".join(d["sensors"]["nvml_held_keys"])
             + (" (heat and power say the same)" if held.get("swtherm_equals_power") else "")),
            ("Counters", ", ".join(pdh.get("counters_present", ()))),
            ("Energy meters", ", ".join(pdh.get("energy_instances", ())) or ("none" if pdh else "")),
            ("Heat sensors", ", ".join("%.1f °C" % z for z in pdh.get("thermal_zones_c", ())) or ("none" if pdh else "")),
            ("Card engines", "%d adapter%s: %s" % (engines["adapter_count"], "" if engines["adapter_count"] == 1 else "s", ", ".join(engines["types"])) if engines.get("adapter_count") else "")]),
    ]
    return [(title, [(a, b) for a, b in rows if b]) for title, rows in out if rows]


def text(shown):
    """What `lines` returns, as the text that is copied."""
    return "Headroom hardware report\n" + "".join(
        "\n%s\n%s" % (title, "".join("  %s: %s\n" % row for row in rows)) for title, rows in shown)


def run_probe(seconds=3.0):
    """Samples this PC for a few seconds and returns the hardware report as a dict."""
    s = sampler.Sampler()
    try:
        s.read()
        sample, end = {}, time.monotonic() + max(1.0, seconds)
        while time.monotonic() < end:
            time.sleep(1.0)
            sample = s.read() or sample
        return report(s.facts(), sample, s)
    finally:
        s.close()
