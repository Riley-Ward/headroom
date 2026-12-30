"""What was different since the last time the same game was played: the part of a report called "Compared with last time"."""
import re

from . import rules

# One match can run at half the rate of another with nothing changed. So a difference counts only
# if each game's usual frame rate lies outside of what the other one moved through by itself.


def _share(x):
    return "on" if x >= 0.9 else "off" if x <= 0.1 else "on for %.0f%%" % (100 * x)


def _modes(s):
    """{G-Helper mode: its share of the game}; a mode split by its boost setting counts as one."""
    out, total = {}, sum(m["seconds"] for m in s.get("modes") or ()) or 1
    for m in s.get("modes") or ():
        name = re.sub(r", boost (on|off)$", "", m["name"])
        out[name] = out.get(name, 0) + m["seconds"] / total
    return out


def _mode_text(modes):
    top = sorted((m for m in modes.items() if m[1] >= 0.1), key=lambda m: -m[1])
    return top[0][0] if len(top) == 1 else ", ".join("%s %.0f%%" % (n, 100 * x) for n, x in top)


def changes(a, b):
    """[(row, last time, this time, sentence), …] of what was set differently in `b`. A row that only follows from another has no sentence.
    What is unknown for either game is left out."""
    out, fa, fb = [], a["facts"], b["facts"]

    def add(row, was, now, name=None, text="%s was %s last time and %s this time", own=True):
        out.append((row, was, now, text % (name or row[0].lower() + row[1:], was, now) if own else ""))

    for key, row, name in (("gpu_name", "Graphics card", "the graphics card"), ("cpu_name", "Processor", "the processor"),
                           ("gpu_driver", "Graphics driver", "the graphics driver"),
                           ("display_card", "Screen driven by", "the chip that drives the screen")):
        if fa.get(key) and fb.get(key) and fa[key] != fb[key]:
            add(row, fa[key], fb[key], name=name)
    ra, rb = fa.get("refresh"), fb.get("refresh")
    if ra and rb and list(ra[:3]) != list(rb[:3]):
        add("Screen", *("%d × %d at %d Hz" % tuple(r[:3]) for r in (ra, rb)), name="the screen")
    if a.get("battery") is not None and b.get("battery") is not None and (a["battery"] >= 0.5) != (b["battery"] >= 0.5):
        add("Power", *("on battery" if s["battery"] >= 0.5 else "plugged in" for s in (a, b)), name="the laptop")

    ma, mb = _modes(a), _modes(b)
    moved = bool(ma and mb) and max(abs(ma.get(m, 0) - mb.get(m, 0)) for m in ma.keys() | mb.keys()) >= 0.25
    if moved:
        add("G-Helper mode", _mode_text(ma), _mode_text(mb), "G-Helper", "%s was in %s last time and %s this time")
    if a.get("boost") is not None and b.get("boost") is not None and abs(a["boost"] - b["boost"]) >= 0.25:
        add("Processor boost", _share(a["boost"]), _share(b["boost"]), own=not moved)
    if not moved:
        if fa.get("power_mode") and fb.get("power_mode") and fa["power_mode"] != fb["power_mode"]:
            add("Windows power mode", fa["power_mode"], fb["power_mode"], name="Windows' power mode")
        if ma and mb:                                   # the same mode, but its own settings may have been changed
            mode = max(mb, key=mb.get)
            pa, pb = (next((m for m in f.get("ghelper") or () if m["name"] == mode), None) for f in (fa, fb))
            for key, row, unit, off in (("cpu_w", "Processor limit", "W", "not set"), ("gpu_w", "Card limit", "W", None),
                                        ("gpu_c", "Card heat limit", "°C", None), ("gpu_mhz", "Card clock limit", "MHz", "not set")):
                was, now = (pa or {}).get(key), (pb or {}).get(key)
                if pa and pb and was != now and (off or None not in (was, now)):
                    add("%s in %s" % (row, mode), *(off if v is None else "%.0f %s" % (v, unit) for v in (was, now)),
                        name="G-Helper's %s in %s" % (row[0].lower() + row[1:], mode))
    for key, row in (("memory_integrity", "Memory integrity"), ("background_recording", "Background recording")):
        if fa.get(key) is not None and fb.get(key) is not None and bool(fa[key]) != bool(fb[key]):
            add(row, *("on" if f[key] else "off" for f in (fa, fb)))
    return out


def _capped(s):
    return sum(x["share"] for x in s["limits"] if x["code"] == "cap") >= 0.5


def verdict(a, b, changed):
    """Two or three sentences: what was different, and whether the frame rate shows anything."""
    own = [c[3] for c in changed if c[3]]
    if not own:
        say = "Headroom saw nothing that was set differently."
    elif len(own) == 1:
        say = "One thing was different: %s." % own[0]
        if own[0].startswith("G-Helper was in"):
            say += " Each mode has its own power limits and boost setting."
    else:
        say = "%d things were different, so it's hard to tell what each of them did." % len(own)

    caps = _capped(a), _capped(b)
    if any(caps):
        return say + " The frame rate was held at a cap %s, so it can't show %s." % (
            "both times" if all(caps) else "last time" if caps[0] else "this time", "whether that helped" if own else "a difference")
    (low_a, high_a), (low_b, high_b) = a["fps_range"], b["fps_range"]
    if round(a["fps"]) == round(b["fps"]):
        return say + " The usual frame rate was %.0f fps both times." % b["fps"]
    if b["fps"] > high_a and a["fps"] < low_b or b["fps"] < low_a and a["fps"] > high_b:
        return say + " The frame rate was clearly %s, usually %.0f fps rather than %.0f. %s" % (
            "higher" if b["fps"] > a["fps"] else "lower", b["fps"], a["fps"],
            "Another map or scene can do that too, so play a few more games before you trust it." if own else
            "That was likely another map or scene, or a change in the game's own settings.")
    inside = low_a <= b["fps"] <= high_a                # the game that shows by itself that the difference means little
    return say + " The frame rate was usually %.0f fps, and %.0f last time. That's no clear difference, as it moved between %.0f and %.0f within %s game alone." % (
        b["fps"], a["fps"], *((low_a, high_a, "last time's") if inside else (low_b, high_b, "this")))


def table(a, b, changed):
    """[(row, last time, this time), …]: what was different, the frame rate, and the readings that moved noticeably."""
    fps = lambda s: "%.0f fps, mostly %.0f to %.0f" % (s["fps"], *s["fps_range"])
    out = [c[:3] for c in changed] + [("Usual frame rate", fps(a), fps(b)),
                                      ("Slowest moments (5% low)", *("%.0f fps" % s["fps_low"] for s in (a, b)))]
    if a["limits"] and b["limits"]:
        out.append(("Most often limited by", *("%s, %.0f%%" % (rules.NAME.get(x["code"], x["code"]), 100 * x["share"])
                                              for x in (s["limits"][0] for s in (a, b)))))
    for key, row, least, show in (("cpu_top", "Fastest core", 250, lambda v: "%.1f GHz" % (v / 1000)), ("cpu_w", "Processor power", 5, "%.0f W".__mod__),
                                  ("gpu_w", "Card power", 5, "%.0f W".__mod__), ("gpu_lim", "Card power limit", 5, "%.0f W".__mod__),
                                  ("cpu_c", "Processor, hottest", 4, "%.0f °C".__mod__), ("gpu_c", "Card, hottest", 4, "%.0f °C".__mod__)):
        was, now = ((s["usual"] if key == "gpu_lim" else s).get(key) for s in (a, b))
        if was is not None and now is not None and abs(now - was) >= least:
            out.append((row, show(was), show(now)))
    return out


def html(a, b):
    """The part of `b`'s report that compares it with `a`, the game before."""
    from .report import day, esc, length
    changed = changes(a, b)
    head = "".join('<th scope="col">%s<span class="mode-sub">%s</span>' % (t, esc("%s, %s" % (day(s["start"], True), length(s["seconds"]))))
                   for t, s in (("Last time", a), ("This time", b)))
    cap = lambda t: t if t in _modes(a) or t in _modes(b) else t[:1].upper() + t[1:]        # a mode is spelled as its owner named it
    rows = "".join('<tr><th scope="row">%s<td>%s<td>%s' % tuple(esc(cap(t)) for t in r) for r in table(a, b, changed))
    return ('<div class="last"><h3>Compared with last time</h3><p>%s</p><div class="scroll"><table class="modes"><thead><tr><th><span hidden>Measure</span>%s</tr></thead>'
            '<tbody>%s</tbody></table></div><p class="note">Clock, power, and heat can be compared directly. Headroom can\'t see the game\'s own settings, '
            'so keep those in mind if you changed them.</p></div>') % (esc(verdict(a, b, changed)), head, rows)
