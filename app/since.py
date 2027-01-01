"""What was different since the last time the same game was played: the part of a report called "Compared with last time"."""
from . import rules

# One match can run at half the rate of another with nothing changed. So a difference counts only
# if each game's usual frame rate lies outside of what the other one moved through by itself.
LEAST = 1, 0.05                                         # and if it is more than this many frames, and this share

SOME = 0.1                                              # the share of a game from which on something counts, such as time in another mode

COOL = 87                                               # G-Helper's highest heat limit for the card, the same as none

LIMITS = (("cpu_w", "Processor limit", "W", "not set"), ("gpu_w", "Card limit", "W", None),        # None: may only be unknown
          ("gpu_c", "Card heat limit", "°C", "not set"), ("gpu_mhz", "Card clock limit", "MHz", "not set"))


def _cap(t):
    return t[:1].upper() + t[1:]


def _on(x):
    return "on" if x >= 0.95 else "off" if x <= 0.05 else "on for %.0f%%" % (100 * x)


def _power(x):
    return "on battery" if x >= 0.95 else "plugged in" if x <= 0.05 else "on battery for %.0f%%" % (100 * x)


def _modes(s):
    """{number of a G-Helper mode, or its name if that is all there is: [name, share of the time that G-Helper was open]}.
    Closing it leaves its settings in place. Empty if it was closed for much of the game, as somebody else may have changed them then."""
    out, known = {}, sum(m["seconds"] for m in s["modes"])
    if known < 0.75 * (s["play"] or 1):
        return out
    number = {m["name"]: m.get("n", m["name"]) for m in s["facts"].get("ghelper") or ()}
    for m in s["modes"]:
        out.setdefault(number.get(m["mode"], m["mode"]), [m["mode"], 0])[1] += m["seconds"] / known
    return out


def _mode_text(modes, each="%s %.0f%%", last=", "):
    top = sorted(modes.values(), key=lambda m: -m[1])
    top = [m for m in top if m[1] >= SOME] or top[:1]
    if len(top) == 1:
        return top[0][0]
    names = [each % (n, 100 * x) for n, x in top]
    return ", ".join(names[:-1]) + last + names[-1]


def changes(a, b):
    """[(row, last time, this time, sentence), …] of what was set differently in `b`. A row that only follows from another has no sentence.
    What is unknown for either game is left out."""
    out, fa, fb = [], a["facts"], b["facts"]

    def add(row, was, now, name=None, text="%s was %s last time and %s this time", own=True, cap=_cap):
        out.append((row, cap(was), cap(now), text % (name or row[0].lower() + row[1:], was, now) if own else ""))

    linux = fa.get("linux") or fb.get("linux")
    for key, row, name in (("gpu_name", "Graphics card", "the graphics card"), ("cpu_name", "Processor", "the processor"),
                           ("gpu_driver", "Graphics driver", "the graphics driver"), ("linux", "System", "the system"),
                           ("display_card", "Screen driven by", "the chip that drives the screen")):
        if key == "gpu_name" and linux and not (fa.get("gpu_driver") and fb.get("gpu_driver")):
            continue                                    # a card that slept through a game has another name: the one in the system's list of hardware
        if fa.get(key) and fb.get(key) and fa[key] != fb[key]:
            add(row, fa[key], fb[key], name)
    ra, rb = fa.get("refresh"), fb.get("refresh")
    if ra and rb and (list(ra[:2]) != list(rb[:2]) or abs(ra[2] - rb[2]) > 1):      # 59 Hz and 60 Hz are the same
        add("Screen", *("%d × %d at %d Hz" % tuple(r[:3]) for r in (ra, rb)), "the screen")
    if a["battery"] is not None and b["battery"] is not None and abs(a["battery"] - b["battery"]) >= SOME:
        add("Power", _power(a["battery"]), _power(b["battery"]), "the laptop" if b.get("laptop", True) else "the PC")

    ma, mb = _modes(a), _modes(b)
    share = lambda modes, n: modes[n][1] if n in modes else 0
    shift = [abs(share(ma, n) - share(mb, n)) for n in ma.keys() | mb.keys()] if ma and mb else [0]
    moved = max(shift) >= SOME and _mode_text(ma) != _mode_text(mb)
    if moved:
        said = (_mode_text(m, "%s for %.0f%%", " and ") for m in (ma, mb))
        out.append(("G-Helper mode", _mode_text(ma), _mode_text(mb), "G-Helper was in %s last time and %s this time" % tuple(said)))
    if a["boost"] is not None and b["boost"] is not None and abs(a["boost"] - b["boost"]) >= SOME:
        follows = moved and abs(a["boost"] - b["boost"]) <= sum(shift) / 2 + SOME       # no more than the time in other modes explains
        add("Processor boost", _on(a["boost"]), _on(b["boost"]), own=not follows)
    main = lambda modes: max(modes, key=lambda n: modes[n][1])
    if fa.get("power_mode") and fb.get("power_mode") and fa["power_mode"] != fb["power_mode"] and (not moved or main(ma) == main(mb)):
        add(*("Power mode", fa["power_mode"], fb["power_mode"], "the power mode") if linux else
            ("Windows power mode", fa["power_mode"], fb["power_mode"], "Windows' power mode"))
    for n in mb:                                        # modes of both games, whose own settings may have been changed
        pa, pb = (next((m for m in f.get("ghelper") or () if m.get("n", m["name"]) == n), None) for f in (fa, fb))
        if not (pa and pb and min(share(ma, n), share(mb, n)) >= SOME):
            continue
        burst = (("cpu_burst_w", "Processor burst limit", "W", "not set"),) if pa.get("cpu_w") == pb.get("cpu_w") else ()
        for key, row, unit, off in LIMITS + burst:
            was, now = (None if key == "gpu_c" and (p.get(key) or COOL) >= COOL else p.get(key) for p in (pa, pb))
            if was != now and (off or None not in (was, now)):
                add("%s in %s" % (row, pb["name"]), *(off if v is None else "%.0f %s" % (v, unit) for v in (was, now)),
                    "G-Helper's %s in %s" % (row[0].lower() + row[1:], pb["name"]))
    if None not in (fa.get("dynamic_boost"), fb.get("dynamic_boost")) and fa["dynamic_boost"] != fb["dynamic_boost"]:       # only Linux tells
        add("NVIDIA's Dynamic Boost", *("on" if f["dynamic_boost"] else "off" for f in (fa, fb)), "NVIDIA's Dynamic Boost")
    for key, row in (("memory_integrity", "Memory integrity"), ("background_recording", "Background recording")):
        if fa.get(key) is not None and fb.get(key) is not None and bool(fa[key]) != bool(fb[key]):
            add(row, *("on" if f[key] else "off" for f in (fa, fb)))
    ka, kb = fa.get("memory"), fb.get("memory")
    if ka and kb and (ka["sticks"], ka["gb"]) != (kb["sticks"], kb["gb"]):
        add("Memory", *("%.0f GB in %d %s" % (k["gb"], k["sticks"], "slot" if k["sticks"] == 1 else "slots") for k in (ka, kb)))
    return out


def _held(s):
    """Whether a cap set the frame rate, not the PC. Around a cap many seconds look like something else, but no free game stays this even."""
    low, high = s["fps_range"]
    return s["capped"] >= 0.5 or s["capped"] >= 0.2 and high - low <= 0.03 * s["fps"]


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

    caps = _held(a), _held(b)
    if any(caps):
        return say + " The frame rate was held at a cap %s, so it can't show %s." % (
            "both times" if all(caps) else "last time" if caps[0] else "this time",
            "a difference" if not own else "whether that helped" if len(own) == 1 else "whether they helped")
    was, now = a["fps"], b["fps"]
    if round(was) == round(now):
        return say + " The usual frame rate was %.0f fps both times." % now
    if abs(now - was) < max(LEAST[0], LEAST[1] * min(was, now)):
        return say + " The usual frame rate was about the same, with %.0f fps now and %.0f last time." % (now, was)
    (low_a, high_a), (low_b, high_b) = a["fps_range"], b["fps_range"]
    if now > high_a and was < low_b or now < low_a and was > high_b:
        return say + " The usual frame rate was %s, with %.0f fps now and %.0f last time. That's more than it moved within either game, but %s" % (
            "higher" if now > was else "lower", now, was,
            "another map or scene can do that too, so play a few more games before you trust it." if own else
            "it was likely another map or scene, or a change in the game's own settings.")
    inside = low_a <= now <= high_a                     # the game that shows by itself that the difference means little
    return say + " The usual frame rate was %.0f fps, and %.0f last time. That's no clear difference, as it moved between %.0f and %.0f within %s game alone." % (
        now, was, *((low_a, high_a, "last time's") if inside else (low_b, high_b, "this")))


def table(a, b, changed):
    """[(row, last time, this time), …]: what was different, the frame rate, and the readings that moved noticeably."""
    fps = lambda s: "%.0f fps, mostly %.0f to %.0f" % (s["fps"], *s["fps_range"])
    out = [c[:3] for c in changed] + [("Usual frame rate", fps(a), fps(b)),
                                      ("Slowest moments (5% low)", *("%.0f fps" % s["fps_low"] for s in (a, b)))]
    if a["limits"] and b["limits"]:
        out.append(("Most often limited by", *("%s, %.0f%%" % (rules.called(x["code"], b.get("laptop", True)), 100 * x["share"])     # the same PC; an older record may not tell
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
    rows = "".join('<tr><th scope="row">%s<td>%s<td>%s' % tuple(map(esc, r)) for r in table(a, b, changed))
    return ('<div class="last"><h3>Compared with last time</h3><p>%s</p><div class="scroll"><table class="modes"><thead><tr><th><span hidden>Measure</span>%s</tr></thead>'
            '<tbody>%s</tbody></table></div><p class="note">Clock, power, and heat can be compared directly. Headroom can\'t see the game\'s own settings, '
            'so keep those in mind if you changed them.</p></div>') % (esc(verdict(a, b, changed)), head, rows)
