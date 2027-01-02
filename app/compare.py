"""Side-by-side HTML comparison of any two saved Headroom reports. One offline file, nothing loaded from the internet."""
import re

from . import look, report, rules

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="generator" content="Headroom compare 1">
<title>{{title}}</title>
<style>
:root { color-scheme: light; {{light}} }
@media (prefers-color-scheme: dark) { :root { color-scheme: dark; {{dark}} } }
* { box-sizing: border-box; min-width: 0 }
html { scrollbar-gutter: stable }
body { margin: 0; background: var(--ground); color: var(--ink); font: 14px/1.5 "Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif }
h1, h2, h3, p { margin: 0 }
h1, h2, h3, b { font-weight: 600 }
.wide { max-width: 1128px; margin: 0 auto; padding: 0 28px }
header { border-bottom: 1px solid var(--line); padding: 22px 0 18px }
h1 { font-size: 18px }
.meta { color: var(--soft); font-size: 13px; margin-top: 4px }
main.wide { padding-top: 34px; padding-bottom: 56px }
h3 { font-size: 14px; margin-bottom: 10px }
.soft, .note { color: var(--soft) }
.note { font-size: 13px; max-width: 78ch; margin-top: 14px }

.grid { display: flex; flex-direction: column; gap: 36px }
.rail { display: flex; flex-direction: column; gap: 28px }
.scroll { overflow: auto }
table { border-collapse: collapse; width: 100% }
th { color: var(--soft); font-weight: 400; font-size: 13px; text-align: left }
th[scope=col] { color: var(--ink); font-weight: 600; font-size: 14px; padding-bottom: 12px }
th, td { padding: 10px 32px 10px 0; border-bottom: 1px solid var(--line); vertical-align: top }
.sub { display: block; color: var(--soft); font-weight: 400; font-size: 12px; margin-top: 2px }
.mval { display: block; font-variant-numeric: tabular-nums }
.delta { font-variant-numeric: tabular-nums; white-space: nowrap; color: var(--soft) }
.mbar { display: block; height: 4px; margin-top: 6px; width: 140px; max-width: 100%; background: var(--track); position: relative }
.mbar::before { content: ""; display: block; height: 100%; width: var(--w); background: var(--c) }

.summary { color: var(--ink); max-width: 68ch; line-height: 1.55; padding-bottom: 20px; border-bottom: 1px solid var(--line) }
.blk { margin-top: 16px }
.blk-h { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px 12px; font-size: 13px; margin-bottom: 5px; font-variant-numeric: tabular-nums }
.blk-h span { color: var(--soft) }
.split { display: flex; gap: 2px; height: 12px; margin: 0 0 8px }
.split i { background: var(--c); flex: var(--w) 0 3px }
.keys { display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: 13px; color: var(--soft); margin-top: 8px }
.sw { width: 9px; height: 9px; background: var(--c); display: inline-block; margin-right: 6px; vertical-align: -1px }
.budget-bar { position: relative; display: flex; height: 12px; background: var(--track); width: 100% }
.budget-bar .b-cpu { display: block; height: 100%; width: var(--w); background: var(--cpu) }
.budget-bar .b-gpu { display: block; height: 100%; width: var(--w); background: var(--gpu) }
.budget-bar .tick { position: absolute; top: -3px; bottom: -3px; left: var(--x); width: 2px; margin-left: -1px; background: var(--ink) }
.tick-key i { display: inline-block; width: 2px; height: 11px; background: var(--ink); margin-right: 6px; vertical-align: -2px }

.pre-diff { margin-top: 40px; padding-top: 28px; border-top: 1px solid var(--line) }
.pre-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 24px 48px; margin-top: 12px }
.pre-list { list-style: none; padding: 0; margin: 8px 0 0 }
.pre-list li { padding: 7px 0; border-bottom: 1px solid var(--line); font-size: 13.5px }
.pre-list li span { color: var(--soft); display: block; font-size: 12.5px; margin-top: 2px }

@media (min-width: 1280px) {
  body { font-size: 15px }
  .wide { max-width: 1840px; padding: 0 44px }
  h1 { font-size: 20px }
  h3 { font-size: 15px }
  .grid { display: grid; grid-template-columns: minmax(0, 1.35fr) minmax(360px, 480px); gap: 0; align-items: stretch }
  .main-col { padding-right: 44px }
  .rail { padding-left: 44px; border-left: 1px solid var(--line); gap: 30px }
  .mbar { width: 180px; height: 5px }
  .budget-bar { height: 14px }
}
@media (min-width: 1840px) {
  body { font-size: 16px }
  .wide { max-width: 2288px; padding: 0 64px }
  h1 { font-size: 22px }
  .grid { grid-template-columns: minmax(0, 1fr) 540px }
  .main-col { padding-right: 52px }
  .rail { padding-left: 52px; gap: 34px }
  .mbar { width: 240px }
  th[scope=col] { font-size: 16px }
  .blk-h, .keys { font-size: 14px }
}
@media (max-width: 780px) {
  .wide { padding: 0 16px }
  .pre-grid { grid-template-columns: minmax(0, 1fr) }
}
@media print {
  * { print-color-adjust: exact }
  .grid { display: block }
  .rail { border-left: 0; padding-left: 0; margin-top: 24px }
  .main-col { padding-right: 0 }
}
</style>
</head>
<body>
<header><div class="wide">
  <h1>{{heading}}</h1>
  <p class="meta">{{meta}}</p>
</div></header>
<main class="wide">
  <div class="grid">
    <div class="main-col">
      <h3>Session A vs Session B</h3>
      <div class="scroll"><table><thead><tr><th><span hidden>Measure</span><th scope="col">{{a_head}}<th scope="col">{{b_head}}<th scope="col">Change</tr></thead><tbody>{{rows}}</tbody></table></div>
      <p class="note">{{caveat}}</p>
    </div>
    <aside class="rail">
      {{summary}}
      {{limits}}
      {{budget}}
    </aside>
  </div>
  {{pre_diff}}
</main>
</body>
</html>
"""


def _mode_label(s):
    ms = [m["name"] for m in s.get("modes") or ()]
    return ", ".join(ms) if ms else (s.get("facts") or {}).get("power_mode") or "No mode data"


def _delta_text(va, vb, unit):
    """The difference between the two numbers as they are shown, so that it adds up for the reader."""
    if va is None or vb is None:
        return "–"
    d = round(vb) - round(va)
    return ("%+d" % d if d else "0") + unit


def _summary_sentence(a, b, label_a, label_b):
    parts = []
    for key, name, unit, thresh in (
            ("fps", "usual frame rate", " fps", 2),
            ("fps_low", "slowest moments (5% low)", " fps", 2),
            ("cpu_w", "processor power", " W", 3),
            ("gpu_w", "card power", " W", 3),
            ("cpu_c", "hottest processor reading", " °C", 3),
            ("gpu_c", "hottest card reading", " °C", 3)):
        va, vb = a.get(key), b.get(key)
        if va is not None and vb is not None and abs(vb - va) >= thresh:
            d = round(vb) - round(va)
            parts.append("%s %s by %.0f%s (%.0f vs %.0f%s)" % (name, "rose" if d > 0 else "dropped", abs(d), unit, vb, va, unit))
    if not parts:
        return ""
    joined = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + ", and " + parts[-1]
    return "In %s compared with %s, %s." % (label_b, label_a, joined)


def _pre_titles(s):
    pre = s.get("pre")
    if not pre or not pre.get("items"):
        return None
    return {i["title"]: i["level"] for i in pre["items"] if i["level"] != "ok"}


def html(a, b):
    """Generates a self-contained HTML comparison page for two session summaries `a` and `b`."""
    same_game = a["game"] == b["game"]
    heading = "%s — comparing 2 sessions" % a["game"] if same_game else "%s vs %s" % (a["game"], b["game"])
    title = heading
    label_a = "Session A" if same_game else a["game"]
    label_b = "Session B" if same_game else b["game"]
    head_a = '%s<span class="sub">%s · %s · %s</span>' % (
        report.esc(label_a), report.esc(report.date(a["start"])), report.esc(report.length(a["seconds"])), report.esc(_mode_label(a)))
    head_b = '%s<span class="sub">%s · %s · %s</span>' % (
        report.esc(label_b), report.esc(report.date(b["start"])), report.esc(report.length(b["seconds"])), report.esc(_mode_label(b)))

    num = lambda v, unit="": "–" if v is None else "%.0f%s" % (v, unit)
    gpu_lim_a = (a.get("usual") or {}).get("gpu_lim")
    gpu_lim_b = (b.get("usual") or {}).get("gpu_lim")
    gpu_cap = max(filter(None, [(a.get("facts") or {}).get("gpu_max_w"), (b.get("facts") or {}).get("gpu_max_w"), gpu_lim_a, gpu_lim_b]), default=None)
    max_pair = lambda ka, kb, floor=None: max(filter(None, [ka, kb, floor]), default=None)

    def bar(val, top, part, text):
        if val is None or not top:
            return '<td><span class="mval">%s</span>' % report.esc(text)
        pct = max(2.0, min(100.0, 100.0 * val / top))
        return '<td><span class="mval">%s</span><i class="mbar" style="--w:%.1f%%;--c:var(--%s)" aria-hidden="true"></i>' % (report.esc(text), pct, part)

    fps_top = max_pair(a.get("fps"), b.get("fps"))
    low_top = max_pair(a.get("fps_low"), b.get("fps_low"))
    cpu_w_top = max_pair(a.get("cpu_w"), b.get("cpu_w"))
    cpu_c_top = max_pair(a.get("cpu_c"), b.get("cpu_c"), 100)
    gpu_c_top = max_pair(a.get("gpu_c"), b.get("gpu_c"), 87)
    la, lb = report.headline(a), report.headline(b)      # what each report says at its top

    row_defs = [
        ("Played", '<td><span class="mval">%s</span>' % report.esc(report.clock(a["seconds"])),
         '<td><span class="mval">%s</span>' % report.esc(report.clock(b["seconds"])),
         _delta_text(0, (b["seconds"] - a["seconds"]) / 60, " min")),
        ("Usual frame rate", bar(a.get("fps"), fps_top, "ink", num(a.get("fps"), " fps")),
         bar(b.get("fps"), fps_top, "ink", num(b.get("fps"), " fps")), _delta_text(a.get("fps"), b.get("fps"), " fps")),
        ("Slowest moments (5% low)", bar(a.get("fps_low"), low_top, "ink", num(a.get("fps_low"), " fps")),
         bar(b.get("fps_low"), low_top, "ink", num(b.get("fps_low"), " fps")), _delta_text(a.get("fps_low"), b.get("fps_low"), " fps")),
        ("Card power", bar(a.get("gpu_w"), gpu_cap, "gpu", num(a.get("gpu_w"), " W")),
         bar(b.get("gpu_w"), gpu_cap, "gpu", num(b.get("gpu_w"), " W")), _delta_text(a.get("gpu_w"), b.get("gpu_w"), " W")),
        ("Card power limit", bar(gpu_lim_a, gpu_cap, "gpu", num(gpu_lim_a, " W")),
         bar(gpu_lim_b, gpu_cap, "gpu", num(gpu_lim_b, " W")), _delta_text(gpu_lim_a, gpu_lim_b, " W")),
        ("Card load", bar(a.get("gpu"), 100, "gpu", num(a.get("gpu"), "%")),
         bar(b.get("gpu"), 100, "gpu", num(b.get("gpu"), "%")), _delta_text(a.get("gpu"), b.get("gpu"), "%")),
        ("Card, hottest", bar(a.get("gpu_c"), gpu_c_top, "gpu", num(a.get("gpu_c"), " °C")),
         bar(b.get("gpu_c"), gpu_c_top, "gpu", num(b.get("gpu_c"), " °C")), _delta_text(a.get("gpu_c"), b.get("gpu_c"), " °C")),
        ("Processor power", bar(a.get("cpu_w"), cpu_w_top, "cpu", num(a.get("cpu_w"), " W")),
         bar(b.get("cpu_w"), cpu_w_top, "cpu", num(b.get("cpu_w"), " W")), _delta_text(a.get("cpu_w"), b.get("cpu_w"), " W")),
        ("Processor, hottest", bar(a.get("cpu_c"), cpu_c_top, "cpu", num(a.get("cpu_c"), " °C")),
         bar(b.get("cpu_c"), cpu_c_top, "cpu", num(b.get("cpu_c"), " °C")), _delta_text(a.get("cpu_c"), b.get("cpu_c"), " °C")),
        ("Main finding",
         '<td><span class="mval">%s</span>' % report.esc("%s, %s" % (la["title"], report.share(la["share"])) if la else "Too short to judge"),
         '<td><span class="mval">%s</span>' % report.esc("%s, %s" % (lb["title"], report.share(lb["share"])) if lb else "Too short to judge"),
         "–"),
    ]
    rows_html = "".join('<tr><th scope="row">%s%s%s<td class="delta">%s' % (report.esc(name), ca, cb, report.esc(delta)) for name, ca, cb, delta in row_defs)

    lim_blocks = []
    for lbl, s in ((label_a, a), (label_b, b)):
        lims = report.together(s.get("limits") or [])
        if not lims:
            continue
        seg = "".join('<i style="--w:%.4f;--c:%s"></i>' % (l["share"], report.color(l["code"])) for l in lims)
        keys = "".join('<span><i class="sw" style="--c:%s"></i>%s %s</span>' % (report.color(l["code"]), report.esc(l["title"]), report.share(l["share"])) for l in lims[:4])
        lim_blocks.append('<div class="blk"><div class="blk-h"><b>%s</b><span>%s</span></div>'
                          '<div class="split" aria-hidden="true">%s</div><div class="keys">%s</div></div>' % (
                              report.esc(lbl), report.esc(report.length(s["seconds"])), seg, keys))
    limits_html = '<div><h3>What limited the frame rate</h3>%s</div>' % "".join(lim_blocks) if lim_blocks else ""

    env = max(((s.get("cpu_w") or 0) + max(s.get("gpu_w") or 0, (s.get("usual") or {}).get("gpu_lim") or 0) for s in (a, b)), default=0)
    budget_html = ""
    if env > 0 and any(s.get("cpu_w") is not None or s.get("gpu_w") is not None for s in (a, b)):
        b_blocks = []
        for lbl, s in ((label_a, a), (label_b, b)):
            cw, gw, gl = s.get("cpu_w") or 0, s.get("gpu_w") or 0, (s.get("usual") or {}).get("gpu_lim")
            txt = " · ".join(filter(None, [
                "%.0f W CPU" % cw if s.get("cpu_w") is not None else "",
                "%.0f W card" % gw if s.get("gpu_w") is not None else "",
                "limit %.0f W" % gl if gl else ""]))
            tick = '<em class="tick" style="--x:%.2f%%" title="Card power limit"></em>' % min(100.0, 100.0 * (cw + gl) / env) if gl else ""
            b_blocks.append('<div class="blk"><div class="blk-h"><b>%s</b><span>%s</span></div>'
                            '<div class="budget-bar" aria-hidden="true"><i class="b-cpu" style="--w:%.2f%%"></i><i class="b-gpu" style="--w:%.2f%%"></i>%s</div></div>' % (
                                report.esc(lbl), report.esc(txt), min(100.0, 100.0 * cw / env), min(100.0, 100.0 * gw / env), tick))
        budget_html = ('<div><h3>Shared power budget</h3>%s'
                       '<div class="keys"><span><i class="sw" style="--c:var(--cpu)"></i>Processor</span>'
                       '<span><i class="sw" style="--c:var(--gpu)"></i>Graphics card</span>'
                       '<span class="tick-key"><i></i>Card limit</span></div></div>' % "".join(b_blocks))

    pre_a, pre_b = _pre_titles(a), _pre_titles(b)
    pre_html = ""
    if pre_a is not None or pre_b is not None:
        def pre_list(lbl, d):
            if d is None:
                return '<div><h3>%s</h3><p class="soft">No check from before this game.</p></div>' % report.esc(lbl)
            if not d:
                return '<div><h3>%s</h3><p class="soft">Nothing was in the way.</p></div>' % report.esc(lbl)
            other = pre_b if d is pre_a else pre_a
            items = "".join("<li>%s<span>%s</span></li>" % (
                report.esc(t), "In both sessions" if other is not None and t in other else "Only in this session") for t in d)
            return '<div><h3>%s</h3><ul class="pre-list">%s</ul></div>' % (report.esc(lbl), items)
        pre_html = '<section class="pre-diff"><h3>Before each game</h3><div class="pre-grid">%s%s</div></section>' % (
            pre_list(label_a, pre_a), pre_list(label_b, pre_b))

    summary_txt = _summary_sentence(a, b, label_a, label_b)
    caveat = ("Clock, power, and temperature can be compared directly. Frame rate depends heavily on the scene, map, and settings unless both sessions tested the same scene."
              if same_game else "These are two different games, so frame rates and limits reflect different workloads as well as any %s." % (
                  "laptop tweaks" if a.get("laptop", True) or b.get("laptop", True) else "tweaks to the PC"))
    fill = {
        "title": report.esc(title),
        "heading": report.esc(heading),
        "meta": report.esc("%s vs %s" % (report.date(a["start"]), report.date(b["start"]))),
        "light": ";".join("--%s:%s" % c for c in look.LIGHT.items()),
        "dark": ";".join("--%s:%s" % c for c in look.DARK.items()),
        "a_head": head_a,
        "b_head": head_b,
        "rows": rows_html,
        "caveat": report.esc(caveat),
        "summary": '<p class="summary">%s</p>' % report.esc(summary_txt) if summary_txt else "",
        "limits": limits_html,
        "budget": budget_html,
        "pre_diff": pre_html,
    }
    return re.sub(r"\{\{(\w+)\}\}", lambda m: fill[m[1]], PAGE)
