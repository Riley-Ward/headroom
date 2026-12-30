"""Read-only sensor capability summary and anonymized hardware probe (no usernames, paths, or app names)."""
import sys
import time

from . import __version__, sampler, winapi


def capabilities(facts, sample):
    """[(label, value)] describing what Windows exposes on this PC, for Settings and --probe."""
    facts, sample = facts or {}, sample or {}
    out = []
    src = facts.get("gpu_source")
    if src == "pdh":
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
    return out


def snapshot(facts, sample):
    """Anonymized capability dict safe to share for compatibility debugging."""
    facts, sample = facts or {}, sample or {}
    wv = sys.getwindowsversion() if hasattr(sys, "getwindowsversion") else None
    hz = facts.get("refresh")
    modes = facts.get("ghelper") or []
    return {
        "schema": 1,
        "version": __version__,
        "os": "%d.%d.%d" % (wv.major, wv.minor, wv.build) if wv else "",
        "cpu_name": facts.get("cpu_name") or "",
        "cores": sample.get("cores") or facts.get("cores"),
        "gpu_name": facts.get("gpu_name") or "",
        "gpu_driver": facts.get("gpu_driver") or "",
        "gpu_max_w": facts.get("gpu_max_w"),
        "gpu_max_mhz": facts.get("gpu_max_mhz"),
        "display": {"w": hz[0], "h": hz[1], "hz": hz[2], "max_hz": hz[3]} if hz else None,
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
    return {"adapter_count": len(luids), "types": sorted(kinds)}


def details(s):
    """What Windows and the driver offer beyond the readings in use, from a running sampler. Asks the card nothing."""
    raw, held = s.raw, (s.prev or {}).get("held") or {}
    return {
        "adapters": [{"vendor_hex": "0x%04X" % a["vendor"], "vram_gb": round(a["vram"] / (2 ** 30), 1), "soft": a["soft"]}
                     for a in winapi.adapters()],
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
    """The whole sensor check: the same from --probe as from the button in Settings."""
    return dict(snapshot(facts, sample), **(details(running) if running else {}))


def run_probe(seconds=3.0):
    """Samples this PC for a few seconds and returns an anonymized compatibility report dict."""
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
