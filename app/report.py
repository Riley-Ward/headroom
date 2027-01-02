"""The page that sums up one game: `report.html`, filled in. One file, nothing loaded from the internet."""
import html as H
import json
import os
import re
import time
from collections import Counter

from . import look, rules

MARK = '<meta name="generator" content="Headroom report 9">'     # a report without it is made anew when opened
ENOUGH = 30             # judged seconds below which a report draws no conclusion
WINDOWS = {                                             # what a report says of the readings, as the game's own system took them
    "unread": "It can be only while the game fills the screen.",
    "counted": "frames that reached the screen, as Windows counts them. There is none while the game is in a window.",
    "sensor": "the laptop's own sensor, not from the cores"}
LINUX = {
    "unread": "It can be only for a game that draws through the X server, as most do.",
    "counted": "frames that the game showed, as the X server counts them. There is none while another window is in front.",
    "sensor": "its own sensor"}
DESKTOP = {"sensor": "the mainboard's own sensor, not from the cores"}      # on Windows, for a PC without a battery
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "report.html"), encoding="utf-8") as _f:
    PAGE = _f.read()


def esc(x):
    return H.escape(str(x))


def clock(sec):
    sec = int(sec)
    return "%d:%02d:%02d" % (sec // 3600, sec // 60 % 60, sec % 60) if sec >= 3600 else "%d:%02d" % (sec // 60, sec % 60)


def length(sec):
    """"27 min" or "1 h 05 min", for reading rather than comparing."""
    m = max(1, round(sec / 60))
    return "%d h %02d min" % (m // 60, m % 60) if m >= 60 else "%d min" % m


def spell(sec):
    """"21 min 49 s": can't be taken for a time of day."""
    sec = max(1, round(sec))
    return length(sec) if sec >= 3600 else "%d min %02d s" % (sec // 60, sec % 60) if sec >= 60 else "%d s" % sec


def date(t):
    x = time.localtime(t)
    return "%d %s" % (x.tm_mday, time.strftime("%B %Y, %H:%M", x))


def day(t, lasting=False):
    """The same, short, for a list. What is kept for later is `lasting`, and always names the year."""
    x = time.localtime(t)
    return "%d %s" % (x.tm_mday, time.strftime("%b, %H:%M" if x.tm_year == time.localtime().tm_year and not lasting else "%b %Y, %H:%M", x))


def share(x):
    p = 100 * x
    return "<1%" if p < 1 else "%.0f%%" % p


def color(code):
    return "var(--%s)" % (rules.part(code) or "mute")


def buckets(summary, ss, most=600):
    """At most `most` points: medians, but the lowest frame rate, so dips stay visible.

    The last value of a point is the verdict that held for most of it, or "" if there was none.
    """
    from .session import QUIET
    size = max(1, -(-len(ss) // most))
    out = []
    during = lambda s: next((d["code"] for d in summary["dips"] if d["t"] <= s["t"] <= d["end"]), s["code"])     # a drop's own cause
    dip_codes = lambda b: [d["code"] for d in summary["dips"] if any(d["t"] <= s["t"] <= d["end"] for s in b)]
    for i in range(0, len(ss), size):
        b = ss[i:i + size]
        dips_in = dip_codes(b)
        code = Counter(dips_in).most_common(1)[0][0] if dips_in else Counter(map(during, b)).most_common(1)[0][0]
        here = [s for s in b if s["code"] != "away"]
        fps, start = rules.vals(here, "fps", True), b[0]["t"]
        b = here or b                                   # a moment on the desktop says nothing about the game
        r = lambda v: None if v is None else round(v)
        out.append([round(start - summary["start"]), r(min(fps)) if fps else None, r(rules.med(b, "gpu")),
                    r(rules.med(b, "gpu_w")), r(rules.med(b, "gpu_lim")), r(rules.med(b, "gpu_c")),
                    r(rules.med(b, "cpu_c")), r(rules.med(b, "cpu_w")), r(rules.med(b, "cpu")), "" if code in QUIET else code])
    return out, size


def mode_changes(summary, ss):
    """[[second, G-Helper mode], …]; a mode that lasted under ten seconds was only passed through."""
    out = []
    for s in ss:
        if s.get("mode"):
            if not out or out[-1][1] != s["mode"]:
                if len(out) > 1 and s["t"] - summary["start"] - out[-1][0] < 10:
                    out.pop()
                    if out[-1][1] == s["mode"]:
                        continue
                out.append([round(s["t"] - summary["start"]), s["mode"]])
    if len(out) > 1 and ss[-1]["t"] + ss[-1]["dt"] - summary["start"] - out[-1][0] < 10:
        out.pop()
    return out


def headline(s):
    """The finding that matters most: the longest limit, or a problem that took at least a tenth of the time."""
    if s["judged"] < ENOUGH or not s["limits"]:
        return None
    problems = [x for x in s["limits"] if x["level"] in ("bad", "warn") and x["share"] >= 0.1]
    problems += [x for x in s["also"] if x["level"] == "bad" and x["share"] >= 0.1]
    rank = {"bad": 2, "warn": 1}
    return max(problems, key=lambda x: (rank[x["level"]], x["share"])) if problems else s["limits"][0]


def why(x, more=""):
    rows = [(a, t) for a, t in (("Why", x["detail"]), ("What to do", x["advice"]), ("Also", more)) if t]
    return "<dl>%s</dl>" % "".join('<div class="pair"><dt>%s</dt><dd>%s</dd></div>' % (a, esc(t)) for a, t in rows) if rows else ""


def session_details(s, facts, used):
    """Concise read-only facts for the overview rail, without repeating the verdict prose."""
    rows = []
    if s.get("exe"):
        rows.append(("Program" if facts.get("linux") else "Executable", s["exe"]))
    if s.get("seconds"):
        diff = s["seconds"] - (s.get("judged") or 0)
        rec = "%s (%s judged)" % (length(s["seconds"]), length(s["judged"])) if s.get("judged") and diff >= 30 else length(s["seconds"])
        rows.append(("Recorded", rec))
    if facts.get("gpu_name"):
        g = facts["gpu_name"] + (" · up to %.0f W" % facts["gpu_max_w"] if facts.get("gpu_max_w") else "")
        rows.append(("Graphics", g))
    if facts.get("cpu_name"):
        chip = rules.chip(facts)
        rows.append(("Processor", "%s (%d threads)" % (chip, facts["cores"]) if facts.get("cores") else chip))
    hz = facts.get("refresh")
    if hz:
        disp = "%d × %d · %d Hz" % (hz[0], hz[1], hz[2])
        if hz[3] and hz[3] > hz[2]:
            disp += " (max %d)" % hz[3]
        rows.append(("Display", disp))
    if facts.get("linux"):
        rows.append(("System", facts["linux"]))
    if used:
        rows.append(("G-Helper", ", ".join(m["name"] for m in used)))
    elif facts.get("power_mode"):
        rows.append(("Power mode", facts["power_mode"]))
    if facts.get("memory_integrity"):
        rows.append(("Memory integrity", "On"))
    if facts.get("background_recording"):
        rows.append(("Bg recording", "On"))
    if not rows:
        return ""
    return '<div class="details"><h3>Session details</h3><dl class="kv">%s</dl></div>' % "".join(
        "<div class=\"pair\"><dt>%s</dt><dd>%s</dd></div>" % (esc(a), esc(b)) for a, b in rows)


def rows(found, seconds, marks, plain=None):
    """One line per finding that opens to its reasons; `plain` is explained at the top of the page already."""
    out = ""
    for x in found:
        line = '%s<b>%s</b><span>%s</span><span>%s</span>' % ('<i class="sw" style="--c:%s"></i>' % color(x["code"]) if marks else "", esc(x["title"]),
                                                              spell(x["share"] * seconds), share(x["share"]))
        out += '<div class="line">%s</div>' % line if x is plain else '<details><summary class="line">%s</summary>%s</details>' % (line, why(x))
    return out


def together(limits):
    """Limits of under 2% of the time as one line, when there are several."""
    small = [x for x in limits if x["share"] < 0.02]
    if len(small) < 2:
        return limits
    return [x for x in limits if x["share"] >= 0.02] + [{
        "code": "other", "title": "Other", "share": sum(x["share"] for x in small), "advice": "",
        "detail": "%s." % ", ".join("%s %s" % (x["title"], share(x["share"])) for x in small)}]


def mode_stretches(summary, ss):
    """[[start_sec, end_sec, label], …]; short (<10 s) transient switches are folded into neighbors."""
    from .session import with_boost
    start = summary["start"]
    with_mode = [x for x in ss if x.get("mode")]
    if not with_mode:
        return []
    split = {m["name"] for m in summary["modes"]}       # the same names as in the table

    def label_of(x, on):
        name = "%s, boost %s" % (x["mode"], "on" if on else "off")
        return name if name in split else x["mode"]
    out = []
    for x, on in with_boost(with_mode):
        t0 = max(0.0, x["t"] - start)
        t1 = max(t0, t0 + (x.get("dt") or 1.0))
        name = label_of(x, on)
        if not out or out[-1][2] != name:
            if len(out) > 1 and out[-1][1] - out[-1][0] < 10:
                out.pop()
                if out[-1][2] == name:
                    out[-1][1] = t1
                    continue
            out.append([t0, t1, name])
        else:
            out[-1][1] = t1
    if len(out) > 1 and out[-1][1] - out[-1][0] < 10:
        out.pop()
    return [[round(a), round(b), n] for a, b, n in out]


def _cfg_text(cfg):
    if not cfg:
        return ""
    bits = []
    if cfg.get("gpu_w"):
        bits.append("%.0f W card" % cfg["gpu_w"])
    if cfg.get("cpu_w"):
        bits.append("%.0f W CPU" % cfg["cpu_w"])
    if cfg.get("gpu_c") and cfg["gpu_c"] < 87:
        bits.append("%.0f °C limit" % cfg["gpu_c"])
    if cfg.get("gpu_mhz"):
        bits.append("%.0f MHz cap" % cfg["gpu_mhz"])
    if cfg.get("boost") is not None:
        bits.append("boost on" if cfg["boost"] else "boost off")
    return " · ".join(bits)


def mode_breakdown(s):
    """The summary's G-Helper modes, with what limited each and how it is set up."""
    laptop = s.get("laptop", True)
    cfg_map = {c["name"]: c for c in (s.get("facts") or {}).get("ghelper") or ()}
    return [dict(m, cfg=_cfg_text(cfg_map.get(m["mode"])), limits=together(
        [{"code": c, "title": rules.called(c, laptop), "share": n / m["seconds"], "seconds": n, "detail": "", "advice": ""} for c, n in m["codes"]]))
        for m in s.get("modes") or ()]


def mode_notes(detail):
    """One short, strictly factual comparison sentence between the two longest modes."""
    if len(detail) < 2:
        return ""
    top2 = sorted(range(len(detail)), key=lambda i: -detail[i]["seconds"])[:2]
    i0, i1 = min(top2), max(top2)
    a, b = detail[i0], detail[i1]
    less = lambda y, x, d=0: round(y, d) - round(x, d)  # of the numbers as they're shown, so that it adds up for the reader
    parts = []
    if a.get("cpu_top") and b.get("cpu_top") and abs(b["cpu_top"] - a["cpu_top"]) >= 250:
        d = less(b["cpu_top"] / 1000, a["cpu_top"] / 1000, 1)
        parts.append("ran the fastest core %.1f GHz %s (%.1f vs %.1f GHz)" % (abs(d), "faster" if d > 0 else "slower", b["cpu_top"] / 1000, a["cpu_top"] / 1000))
    if a.get("cpu_w") is not None and b.get("cpu_w") is not None and abs(b["cpu_w"] - a["cpu_w"]) >= 5:
        d = less(b["cpu_w"], a["cpu_w"])
        parts.append("drew %.0f W %s on the processor (%.0f vs %.0f W)" % (abs(d), "more" if d > 0 else "less", b["cpu_w"], a["cpu_w"]))
    if a.get("cpu_c") is not None and b.get("cpu_c") is not None and abs(b["cpu_c"] - a["cpu_c"]) >= 4:
        d = less(b["cpu_c"], a["cpu_c"])
        parts.append("reached %.0f °C %s (%.0f vs %.0f °C)" % (abs(d), "hotter" if d > 0 else "cooler", b["cpu_c"], a["cpu_c"]))
    if a.get("gpu_lim") and b.get("gpu_lim") and abs(b["gpu_lim"] - a["gpu_lim"]) >= 5:
        d = less(b["gpu_lim"], a["gpu_lim"])
        parts.append("%s the card's allowed limit by %.0f W (%.0f vs %.0f W)" % ("raised" if d > 0 else "lowered", abs(d), b["gpu_lim"], a["gpu_lim"]))
    elif a.get("gpu_w") is not None and b.get("gpu_w") is not None and abs(b["gpu_w"] - a["gpu_w"]) >= 5:
        d = less(b["gpu_w"], a["gpu_w"])
        parts.append("drew %.0f W %s on the card (%.0f vs %.0f W)" % (abs(d), "more" if d > 0 else "less", b["gpu_w"], a["gpu_w"]))
    if not parts:
        return ""
    joined = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + ", and " + parts[-1]
    return "Compared with %s, %s %s." % (a["name"], b["name"], joined)


def html(s, ss, last=""):
    """The page for the game `s` with its samples; `last` is the part that `since.html` made."""
    x, facts, used, start = headline(s), s["facts"], s["modes"], s["start"]
    points, size = buckets(s, ss)
    laptop = s.get("laptop", True)
    words = LINUX if facts.get("linux") else WINDOWS if laptop else {**WINDOWS, **DESKTOP}
    blind = any(l.get("blind") for l in s["limits"])
    called = lambda code: rules.called(code, laptop, blind)
    num = lambda v, unit="", d=0: "–" if v is None else "%.*f%s" % (d, v, unit)
    figures = [("Usual frame rate", num(s["fps"], " fps")), ("Slowest moments (5% low)", num(s["fps_low"], " fps")),
               ("Card, hottest", num(s["gpu_c"], " °C")), ("Processor, hottest", num(s["cpu_c"], " °C"))]
    room = "".join('<div class="%s">%s<span>%s</span></div><i style="--w:%.1f%%;--c:var(--%s)"></i>' % (
        "full" if r["full"] else "", esc(r["name"]), esc(r["value"]), 100 * r["used"], r["part"] or "ink") for r in (x["room"] if x else []))
    limits, listed = "", s["limits"]
    if x and x.get("plenty"):                           # said at the top already, and for each limit alike
        listed = [dict(l, detail=l["detail"].replace(l["plenty"], "", 1), advice="") if l is not x and l.get("plenty") else l for l in listed]
    if listed:
        limits = '<h3>What limited the frame rate</h3><div class="split" aria-hidden="true">%s</div>%s' % (
            "".join('<i style="--w:%.4f;--c:%s"></i>' % (l["share"], color(l["code"])) for l in together(listed)),
            rows(together(listed), s["judged"], True, x))
    boost = rules.lever(x, s["also"]) if x else None
    rest = [a for a in s["also"] if a is not boost]
    also = '<div class="also"><h3>Also in the way</h3>%s</div>' % rows(rest, s["judged"], False, x) if rest else ""
    if not (s["pre"] and s["pre"]["items"]):
        also += '<p class="note no-check">There is no check from before this game. Open Headroom before the game next time, and this report also tells what was already in the way.</p>'

    seen = [p for p in ("cpu", "gpu", "") if any(rules.part(l["code"]) == p for l in s["limits"])]
    key = "".join('<span><i class="sw" style="--c:var(--%s)"></i>%s</span>' % (p or "mute", t) for p, t in (
        ("cpu", "Limited by the processor"), ("gpu", "Limited by the graphics card"), ("", "Something else")) if p in seen)
    key += '<span id="ring"><i></i>Biggest drops</span>' if s["dips"] else ""
    key += '<span id="dash"><i></i>Card power limit</span>'

    also_names = lambda d: "; ".join([called(d["code"])] + [called(c) for c in d["also"]]
                                     + (["busy app: " + rules.label(d["app"])] if d["app"] else []))
    drops = "".join('<tr data-n="%d"><td>%s<td class="num">%.0f fps<td class="num">%.0f fps<td class="num">%d s<td>%s' % (
        i, clock(round(d["t"] - start)), d["fps"], d["usual"], d["seconds"], esc(also_names(d))) for i, d in enumerate(s["dips"]))
    note = "Stretches at a steady cap, such as menus at 60 fps, are left out." + (
        " Each point of the chart covers %d seconds and shows the lowest frame rate in them." % size if size > 1 else "")
    drops = ('<h3>Biggest drops</h3><div class="scroll"><table class="drops"><thead><tr><th>At<th class="num">Fell to<th class="num">Usual<th class="num">Lasted'
             '<th>Going on at the time, not always the cause</tr></thead><tbody>%s</tbody></table></div><p class="note">%s</p>' % (drops, note)) if drops else \
        '<p class="note">The frame rate never fell far below its usual level. %s</p>' % note if s["fps"] else \
        '<p class="note">Drops can\'t be shown, because the frame rate could not be read. %s</p>' % words["unread"]

    modes, several = "", len(used) > 1
    if several:
        detail = mode_breakdown(s)
        stretches = mode_stretches(s, ss)
        delta_note = mode_notes(detail)

        def bar_cell(val, top, part, text):
            if val is None or not top:
                return '<td><span class="mval">%s</span>' % esc(text)
            pct = max(2.0, min(100.0, 100.0 * val / top))
            return '<td><span class="mval">%s</span><i class="mbar" style="--w:%.1f%%;--c:var(--%s)" aria-hidden="true"></i>' % (esc(text), pct, part)

        max_of = lambda k: max((m.get(k) or 0 for m in detail), default=0) or None
        gpu_cap = facts.get("gpu_max_w") or max_of("gpu_lim")
        lines = [("Played", lambda m: '<td><span class="mval">%s</span>' % esc(clock(m["seconds"]))),
                 ("Usual frame rate", lambda m: '<td><span class="mval">%s</span>' % esc(num(m["fps"], " fps"))),
                 ("Slowest moments (5% low)", lambda m: '<td><span class="mval">%s</span>' % esc(num(m.get("fps_low"), " fps"))),
                 ("Fastest core", lambda m: bar_cell(m.get("cpu_top"), max_of("cpu_top"), "cpu", num(m.get("cpu_top") and m["cpu_top"] / 1000, " GHz", 1))),
                 ("Processor power", lambda m: bar_cell(m["cpu_w"], max_of("cpu_w"), "cpu", num(m["cpu_w"], " W"))),
                 ("Processor load", lambda m: bar_cell(m.get("cpu"), 100, "cpu", num(m.get("cpu"), "%"))),
                 ("Processor, hottest", lambda m: bar_cell(m.get("cpu_c"), max(100, max_of("cpu_c") or 0), "cpu", num(m.get("cpu_c"), " °C"))),
                 ("Card power", lambda m: bar_cell(m["gpu_w"], gpu_cap, "gpu", num(m["gpu_w"], " W"))),
                 ("Card power limit", lambda m: bar_cell(m["gpu_lim"], gpu_cap, "gpu", num(m["gpu_lim"], " W"))),
                 ("Card load", lambda m: bar_cell(m.get("gpu"), 100, "gpu", num(m.get("gpu"), "%"))),
                 ("Card clock", lambda m: bar_cell(m.get("gpu_mhz"), facts.get("gpu_max_mhz") or max_of("gpu_mhz"), "gpu", num(m.get("gpu_mhz"), " MHz"))),
                 ("Card, hottest", lambda m: bar_cell(m.get("gpu_c_max"), max(87, max_of("gpu_c_max") or 0), "gpu", num(m.get("gpu_c_max"), " °C"))),
                 ("Most often limited by", lambda m: '<td><span class="mval">%s</span>' % esc(called(m["code"])))]

        lim_html = ""
        if any(m["limits"] for m in detail):
            lim_blocks = []
            for m in detail:
                if not m["limits"]:
                    continue
                seg = "".join('<i style="--w:%.4f;--c:%s"></i>' % (l["share"], color(l["code"])) for l in m["limits"])
                keys = "".join('<span><i class="sw" style="--c:%s"></i>%s %s</span>' % (color(l["code"]), esc(l["title"]), share(l["share"])) for l in m["limits"][:4])
                lim_blocks.append('<div class="mode-split"><div class="mode-split-h"><b>%s</b><span>%s</span></div>'
                                  '<div class="split" aria-hidden="true">%s</div><div class="mode-keys">%s</div></div>' % (
                                      esc(m["name"]), esc(clock(m["seconds"])), seg, keys))
            lim_html = '<div class="modes-block"><h3>What limited the frame rate</h3>%s</div>' % "".join(lim_blocks)

        budget_html = ""
        env = max(((m["cpu_w"] or 0) + max(m["gpu_w"] or 0, m["gpu_lim"] or 0) for m in detail), default=0)
        if env > 0 and any(m["cpu_w"] is not None or m["gpu_w"] is not None for m in detail):
            b_blocks = []
            for m in detail:
                cw, gw, gl = m["cpu_w"] or 0, m["gpu_w"] or 0, m["gpu_lim"]
                lbl = " · ".join(filter(None, [
                    "%.0f W CPU" % cw if m["cpu_w"] is not None else "",
                    "%.0f W card" % gw if m["gpu_w"] is not None else "",
                    "limit %.0f W" % gl if gl else ""]))
                tick = '<em class="tick" style="--x:%.2f%%" title="Card power limit"></em>' % min(100.0, 100.0 * (cw + gl) / env) if gl else ""
                b_blocks.append(
                    '<div class="mode-budget"><div class="mode-split-h"><b>%s</b><span>%s</span></div>'
                    '<div class="budget-bar" aria-hidden="true"><i class="b-cpu" style="--w:%.2f%%"></i><i class="b-gpu" style="--w:%.2f%%"></i>%s</div></div>' % (
                        esc(m["name"]), esc(lbl), min(100.0, 100.0 * cw / env), min(100.0, 100.0 * gw / env), tick))
            budget_html = ('<div class="modes-block"><h3>Shared power budget</h3>%s'
                           '<div class="mode-keys"><span><i class="sw" style="--c:var(--cpu)"></i>Processor</span>'
                           '<span><i class="sw" style="--c:var(--gpu)"></i>Graphics card</span>'
                           '<span class="tick-key"><i></i>Card limit</span></div></div>' % "".join(b_blocks))

        strip_html = ""
        if stretches:
            names_seen = list(dict.fromkeys(st[2] for st in stretches))
            tone_of = {nm: i % 4 for i, nm in enumerate(names_seen)}
            total_span = max(stretches[-1][1], s["seconds"] or 1, 1)
            btns = "".join(
                '<button type="button" class="mseg t%d" data-at="%d" style="flex:%d 0 2px" title="Jump to %s (%s)">'
                '<span>%s</span></button>' % (
                    tone_of[st[2]], st[0], max(1, st[1] - st[0]), clock(st[0]), esc(st[2]),
                    esc(st[2]) if (st[1] - st[0]) / total_span >= 0.12 else "")
                for st in stretches)
            leg = "".join('<span><i class="sw t%d"></i>%s · %s–%s</span>' % (
                tone_of[st[2]], esc(st[2]), clock(st[0]), clock(st[1])) for st in stretches[:8])
            strip_html = ('<div class="mode-timeline"><h3>When each mode ran</h3>'
                          '<div class="mstrip" role="group" aria-label="Mode stretches; click to inspect on Timeline">%s</div>'
                          '<div class="mode-keys">%s</div>'
                          '<p class="note">Click a stretch to jump to that moment on the Timeline tab.</p></div>' % (btns, leg))

        summary_p = '<p class="mode-summary">%s</p>' % esc(delta_note) if delta_note else ""
        modes = ('<section id="tab-modes"><div class="modes-grid">'
                 '<div class="modes-main"><h3>In each G-Helper mode</h3>'
                 '<div class="scroll"><table class="modes"><thead><tr><th><span hidden>Measure</span>%s</tr></thead><tbody>%s</tbody></table></div>'
                 '<p class="note">Clock, power and heat can be compared. The frame rate can\'t, unless you played the same scene in each mode: '
                 'one match can run at half the rate of another. Bars show relative processor (orange) and graphics card (blue) measurements across modes.</p></div>'
                 '<aside class="modes-rail">%s%s%s</aside></div>%s</section>') % (
            "".join('<th scope="col">%s%s' % (esc(m["name"]), '<span class="mode-sub">%s</span>' % esc(m["cfg"]) if m["cfg"] else "") for m in detail),
            "".join('<tr><th scope="row">%s%s' % (name, "".join(cell(m) for m in detail)) for name, cell in lines),
            summary_p, lim_html, budget_html, strip_html)

    pre, before = s["pre"], ""
    checked = bool(pre and pre["items"])
    if checked:
        shown = [i for i in pre["items"] if i["level"] != "ok"]
        before = '<section id="tab-before"><h2>%s</h2>' % ("Nothing was in the way" if not shown else "Already going on when the game started")
        if shown:
            before += '<div class="checks"><div class="check check-head" aria-hidden="true"><span>Issue</span><span>What Headroom saw</span><span>What to do</span></div>%s</div>' % "".join(
                '<div class="check"><div><b>%s</b><small><i style="--c:var(--%s)"></i>%s</small></div><p>%s</p><p class="advice">%s</p></div>' % (
                    esc(i["title"]), {"bad": "bad", "warn": "warn"}.get(i["level"], "mute"), look.LATER[i["level"]], esc(i["detail"]),
                    esc(i["advice"]) if i["advice"] else "") for i in shown)
        before += "</section>"

    table = "".join("<tr><td>%s%s<td>%s" % (clock(p[0]), "".join(
        '<td class="num">%s' % ("–" if v is None else "%s%s" % (v, u)) for v, u in zip(p[1:9], (" fps", "%", " W", " W", " °C", " °C", " W", "%"))),
        esc(called(p[9]) if p[9] else "–")) for p in points)
    tabs = [("overview", "Overview"), ("timeline", "Timeline")] + [("modes", "G-Helper modes")] * several + [("before", "Before the game")] * checked + [("data", "Data")]
    chip = rules.chip(facts)
    meta = [date(start), length(s["seconds"]), " and ".join(filter(None, (facts.get("gpu_name"), chip))), "G-Helper in " + used[0]["name"] if len(used) == 1 else ""]
    codes = {p[9] for p in points if p[9]} | {d["code"] for d in s["dips"]}
    fill = {
        **words, "mark": MARK, "game": esc(s["game"]), "date": esc(date(start)), "meta": esc(" · ".join(m for m in meta if m)),
        "light": ";".join("--%s:%s" % c for c in look.LIGHT.items()), "dark": ";".join("--%s:%s" % c for c in look.DARK.items()),
        "tabs": "".join('<a href="#%s">%s</a>' % t for t in tabs),
        "say": esc(rules.say(x, True)) if x else "Too little play to judge",
        "share": esc("%s of the %s that could be judged%s" % (      # far above what the screen shows, it doesn't matter what the limit was
            share(sum(l["share"] for l in s["limits"] if l.get("plenty")) if x.get("plenty") else x["share"]), length(s["judged"]),
            ", probably" if "(probably)" in x["title"] and not x.get("plenty") else "")) if x
                 else "Headroom needs the game in front for about a minute.",
        "why": why(x, "Processor boost was off for %s of the time. %s" % (share(boost["share"]), boost["advice"]) if boost else "") if x else "", "room": room or '<p class="soft">Too little play to tell.</p>',
        "figures": "".join("<div><span>%s</span><b>%s</b></div>" % (esc(a), esc(b)) for a, b in figures),
        "limits": limits, "last": last, "also": also, "details": session_details(s, facts, used), "key": key, "drops": drops, "modes": modes, "before": before, "table": table,
        "every": "Each row covers %d seconds and shows the lowest frame rate in them." % size if size > 1 else "One row per second.",
        "blob": json.dumps({"points": points, "names": {c: called(c) for c in codes}, "parts": {c: rules.part(c) for c in codes},
                            "modes": mode_changes(s, ss), "drops": [[sum(x["t"] < d["low"] for x in ss) // size, round(d["fps"]), d["code"], round(d["t"] - start)] for d in s["dips"]],
                            "every": size,
                            "usual": [None, s["fps"]] + [s["usual"][k] for k in ("gpu", "gpu_w", "gpu_lim", "gpu_c", "cpu_c", "cpu_w", "cpu")]}).replace("<", "\\u003c"),      # nothing in it can end or upset the script
    }
    return re.sub(r"\{\{(\w+)\}\}", lambda m: fill[m[1]], PAGE)         # one pass: what is filled in is never filled again
