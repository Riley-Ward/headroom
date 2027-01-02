"""What the readings mean. Pure functions over samples: no Windows calls, so all of it is tested.

`limiter` names the one thing that sets the frame rate right now; `contributors`
lists what else is taking performance; `precheck` judges the PC before a game.
Causes that look alike are checked in a fixed order: a capped game and a
CPU-limited one both leave the graphics card idle, so the cap is ruled out first.
"""
import re
import sys
from statistics import median

WINDOW = 10             # seconds a verdict looks back on
CAP_WINDOW = 20         # a frame cap needs longer to show
EDGE_WINDOW = 30        # and one that the frame rate keeps jumping over needs longer still
REST = 6                # seconds after which a menu shows
SETTLE = 30             # seconds after a game appears before a verdict counts (loading)
CHANGED = 3             # seconds after which a clear change of load starts a new verdict
PRECHECK = 30           # seconds the check before a game looks back on

GPU_FULL = 93           # % busy from which the graphics card is the limit
UNTOUCHED = 0.99        # of the graphics card's normal power limit: nobody has lowered it, apart from rounding
PLENTY = 2              # times the screen's highest refresh rate from which more frames are of hardly any use
GB = 2 ** 30              # shown as "GB", as Windows and games do

KNOWN = {
    "msmpeng": "Windows Defender scanning", "tiworker": "Windows installing updates",
    "trustedinstaller": "Windows installing updates", "mousocoreworker": "Windows Update",
    "wuauclt": "Windows Update", "searchindexer": "Windows indexing files for search",
    "searchprotocolhost": "Windows indexing files for search", "onedrive": "syncing files",
    "compattelrunner": "Windows collecting diagnostics", "dwm": "Windows drawing the desktop",
    "system": "Windows itself and its drivers", "audiodg": "Windows sound effects",
    "memory compression": "Windows compressing memory", "steam": "maybe downloading",
    "epicgameslauncher": "maybe downloading", "battle.net": "maybe downloading",
    "wmiprvse": "a program asking Windows for system data", "obs64": "OBS recording or streaming",
    "msedgewebview2": "web panels inside other apps", "vmmem": "a virtual machine or WSL",
    "vmmemwsl": "WSL (Linux on Windows)",
    "wallpaper32": "animated desktop wallpaper", "wallpaper64": "animated desktop wallpaper",
    "webwallpaper32": "animated desktop wallpaper", "webwallpaper64": "animated desktop wallpaper",
    "docker": "Docker containers", "vmcompute": "virtual machine host",
    "epicwebhelper": "Epic Games Launcher", "riotclientux": "Riot Client",
    "nvidia broadcast": "NVIDIA Broadcast", "overwolf": "Overwolf overlay",
    "razer synapse": "Razer Synapse", "icue": "Corsair iCUE",
    "armourycrate": "ASUS Armoury Crate", "adb": "Android Debug Bridge",
    "qbittorrent": "torrent client",
}
SYSTEM = {"system", "dwm", "memory compression", "registry", "csrss", "audiodg", "svchost", "explorer",
          "secure system", "wmiprvse"}
SAVING = "Best power efficiency", "Low power", "Quiet"   # power modes that aren't made for games: Windows' own, and laptops' on Linux


# ---------------------------------------------------------------- helpers

def vals(ss, key, game=False):
    out = []
    for s in ss:
        src = s.get("game") if game else s
        v = src.get(key) if src else None
        if v is not None:
            out.append(v)
    return out


def med(ss, key, default=None, game=False):
    v = vals(ss, key, game)
    return median(v) if v else default


def mean(v):
    v = list(v)
    return sum(v) / len(v) if v else 0.0


def held(ss, key):
    return mean(s["held"].get(key, 0) for s in ss)


def steady(v):
    """The mean of what must not be judged by a single second: with only a few values, as if the seconds before them had been calm."""
    v = list(v)
    return sum(v) / max(len(v), 6)


def top_apps(ss, key, least, n=3):
    """[(name, average)] of the apps that used the most of `key`; a second without the app counts as 0."""
    tot = {}
    for s in ss:
        for a in s["apps"]:
            tot[a["name"]] = tot.get(a["name"], 0) + a[key]
    rows = sorted(((k, v / len(ss)) for k, v in tot.items()), key=lambda r: -r[1]) if ss else []
    return [r for r in rows if r[1] >= least][:n]


def others(ss, key):
    """Average use by everything but the game."""
    return mean(sum(a[key] for a in s["apps"]) for s in ss)


def _movers(ss, least):
    """Who reads and writes most. Windows also counts data that never touches a drive (between programs, or
    from files kept in memory), so an app that moved more than the drives did is not named."""
    moved = mean(vals(ss, "disk_bps"))
    rows = [r for r in top_apps(ss, "io", least, 99) if r[1] <= 1.2 * moved][:3]
    return "Reading and writing most: %s." % listing(rows, lambda v: "%.0f MB/s" % (v / 1e6)) if rows else ""


def label(name):
    why = KNOWN.get(name.lower())
    return "%s (%s)" % (name, why) if why else name


def listing(rows, fmt):
    return ", ".join("%s %s" % (label(n), fmt(v)) for n, v in rows)


def pct_cpu(ss):
    cores = ss[-1]["cores"] if ss else 1
    return lambda v: "%.0f%%" % max(1, 100 * v / cores)


def gb(v):
    return "%.1f GB" % (v / GB)


def fastest(facts):
    """The highest refresh rate of the screen, even if it's set to a lower one."""
    return max((facts.get("refresh") or (0, 0, 0, 0))[2:])


def plenty(ss, facts):
    """Whether the game draws far more frames than the screen can show. A fast menu must not hide a slow game, so most seconds have to agree."""
    hz, v = fastest(facts), vals(ss, "fps", True)
    slow = [f for f in v if f < hz]
    enough = bool(hz) and len(v) >= max(1, len(ss) / 2) and median(v) >= PLENTY * hz and len(slow) <= 0.2 * len(v)
    if enough and len(slow) > max(2, 0.1 * len(v)):     # a tenth of a whole game is worth a word, unless the player has set a cap for that time
        at = median(slow)
        even = [f for f in slow if abs(f - at) <= max(0.75, 0.01 * at)] if cap_name(at, hz) else []
        return len(even) >= 0.6 * len(slow) and len(slow) - len(even) <= 0.1 * len(v)
    return enough


def is_laptop(ss):
    """A PC without a battery is taken for a desktop PC: nobody can lift it, and it has no charger and no power budget that its parts share."""
    return not ss or bool(vals(ss, "batt"))


def normal_limit(facts, laptop):
    """The power limit that the graphics card has by itself, in watts, or None if it isn't known or says nothing.
    On a desktop PC, the highest limit is only there for overclocking, and can be far above the normal one (600 and 450 W).
    A laptop's card goes above its normal limit without anybody's doing (80 and 130 W), so there only the highest one counts."""
    return None if laptop else facts.get("gpu_base_w")


def low_limit(ss, facts, laptop):
    """Whether the graphics card may use clearly less power than it could. Below the normal limit, somebody has lowered it."""
    lim, normal, top = med(ss, "gpu_lim"), normal_limit(facts, laptop), facts.get("gpu_max_w")
    if not lim:
        return False
    return lim < UNTOUCHED * normal if normal else bool(top) and lim <= 0.75 * top


def heat_at(ss):
    return (med(ss, "gpu_target") or 87) - 3


# ---------------------------------------------------------------- what G-Helper's modes allow

BUSY_CPU = 35           # watts from which the processor clearly takes power from the graphics card
LOW_CPU = 30            # watts: a mode that gives the processor less is not made for games


def mode_now(ss, facts):
    """The G-Helper mode in use for most of these samples, or None."""
    names = vals(ss, "mode")
    name = max(set(names), key=lambda n: (names.count(n), n == names[-1])) if names else None
    return next((m for m in facts.get("ghelper") or () if m["name"] == name), None)


def slow_mode(ss, facts):
    m = mode_now(ss, facts)
    return bool(m) and (m["base"] == 2 or (m["cpu_w"] or LOW_CPU) < LOW_CPU)


def other_modes(ss, facts, fits=lambda m: True):
    """G-Helper's other modes that suit games and pass `fits`, at most two: "Balanced or Turbo"."""
    now = mode_now(ss, facts)
    return " or ".join([m["name"] for m in facts.get("ghelper") or () if m is not now and m["base"] != 2
                        and (m["cpu_w"] or LOW_CPU) >= LOW_CPU and fits(m)][:2])


def cpu_at_limit(ss):
    """The processor limit from G-Helper that its power has settled at, in watts, or None."""
    watts = vals(ss, "cpu_w")
    for key in ("cpu_lim", "cpu_burst"):
        lim = med(ss, key)
        if lim and watts and sum(0.97 * lim <= w <= 1.07 * lim for w in watts) >= 0.8 * len(ss):
            return lim
    return None


def clock_at_limit(ss):
    """The clock limit of G-Helper's mode at which the graphics card runs, in MHz, or None."""
    lim, mhz = med(ss, "gpu_cap"), med(ss, "gpu_mhz")
    return lim if lim and mhz and abs(mhz - lim) <= max(20, 0.015 * lim) else None


def chip(facts):
    """The processor's name without what only makes it longer. AMD's names also tell of the graphics inside."""
    return re.sub(r"\(R\)|\(TM\)|[®™]|^Intel|^AMD| CPU.*| (w/|with) .*| \d+-Core Processor.*", "", facts.get("cpu_name") or "").strip()


def _upscaling(facts):
    """What the graphics chip can do: DLSS is only for NVIDIA's."""
    return {0x1002: "FSR or XeSS", 0x8086: "XeSS or FSR"}.get(facts.get("gpu_vendor"), "DLSS, FSR or XeSS")


def _more_frames(facts):
    return {0x1002: "FSR", 0x8086: "XeSS or FSR"}.get(facts.get("gpu_vendor"), "DLSS or FSR") + " Frame Generation"


def in_front(ss, most):
    """The unbroken stretch with the game in front that `ss` ends with, at most so many seconds of it."""
    out = []
    for s in reversed(ss[-most:]):
        if not s.get("game") or not s["game"]["fg"]:
            break
        out.append(s)
    return out[::-1]


def latest(ss):
    """The seconds that a verdict is about: the last ten in front, or only those since the load clearly changed.
    Else a graphics card that went from 100% to 40% would count as the limit for five more seconds."""
    w = in_front(ss, WINDOW) or ss[-WINDOW:]
    start = 0
    for key, game, by in (("gpu", False, 25), ("thread", True, 0.3)):
        for i in range(1, len(w) - CHANGED + 1):        # the first one that fits is the change itself, so that no older second comes back
            was, now = med(w[:i], key, None, game), vals(w[i:], key, game)
            if was is not None and len(now) == len(w) - i and (min(now) >= was + by or max(now) <= was - by):
                start = max(start, i)
                break
    return w[start:]


def boost_off(ss):
    """Windows' setting says that the processor may not boost, and no core has run faster than rated."""
    setting, rated = vals(ss, "boost"), med(ss, "cpu_base")
    return bool(setting) and setting[-1] == 0 and bool(rated) and max(vals(ss, "cpu_top"), default=0) <= 1.05 * rated


# ---------------------------------------------------------------- while playing

def cap_name(fps, hz):
    """Which cap a steady frame rate matches, or None."""
    def near(x):
        return abs(fps - x) <= max(0.7, 0.01 * x)
    if hz:
        if near(hz):
            return "your screen's %d Hz" % hz
        if near(hz * 3600 / (hz + 3600)):
            return "the cap Reflex sets just under %d Hz" % hz
        if 0 < hz - fps <= max(4, 0.025 * hz):
            return "a cap just under your screen's %d Hz" % hz
    for x in (30, 40, 45, 60, 72, 75, 90, 100, 120, 144, 160, 165, 180, 200, 240, 300, 360, 400, 480, 500, 600):
        if near(x):
            return "a %d fps cap" % x
    if hz:
        for n in (2, 3, 4):
            if near(hz / n):
                return "V-Sync at 1/%d of %d Hz" % (n, hz)
    return None


def find_cap(ss, facts, least=15):
    """(fps, name or None, sure) when the frame rate is flat; `sure` when it is very flat and at a known cap."""
    v = [f for f in vals(ss[-CAP_WINDOW:], "fps", True) if f > 0]
    if len(v) < least:
        return None
    m = median(v)
    if m < 20:
        return None
    name = cap_name(m, (facts.get("refresh") or (0, 0, 0, 0))[2])
    flat = lambda by: sum(abs(f - m) <= by for f in v) >= 0.8 * len(v)      # one hitch must not hide a cap
    if flat(max(0.75, 0.01 * m)):
        return m, name, bool(name)
    if name and flat(max(1.5, 0.02 * m)):               # a known cap may wobble a little more
        return m, name, False
    return None


def hitched_cap(ss, facts, least=15):
    """(fps, name, True) of a known cap that hitches keep the frame rate from holding, or None.
    They only ever go below it. A game that runs freely near a cap goes above it just as often."""
    v = [f for f in vals(ss[-CAP_WINDOW:], "fps", True) if f > 0]
    m = median(v) if len(v) >= least else 0
    name = cap_name(m, (facts.get("refresh") or (0, 0, 0, 0))[2]) if m >= 20 else None
    by = max(0.75, 0.01 * m)
    return (m, name, True) if name and sum(abs(f - m) <= by for f in v) >= 0.6 * len(v) and sum(f > m + by for f in v) <= 1 else None


def edge_cap(ss, facts):
    """(fps, name) of a known cap that the frame rate keeps jumping over, or None.
    In a real game at 120 fps, one second in three read 122 to 131, but hardly any just below 120. A game that
    runs freely moves both ways, so a sharp lower edge at a known cap gives it away, if the rate comes back to it all the time."""
    all_ = [f for f in vals(ss[-EDGE_WINDOW:], "fps", True) if f > 0]
    v, n = sorted(all_), len(all_)
    if n < 25:
        return None
    low = v[n // 10:2 * n // 5]                         # without the slowest tenth, which may be hitches
    m = median(low)
    name = cap_name(m, (facts.get("refresh") or (0, 0, 0, 0))[2])
    if m < 20 or not name or low[-1] - low[0] > 0.02 * m or v[-1 - n // 10] > 1.12 * m:
        return None
    if sum(0.9 * m < f < 0.985 * m for f in v) > 0.05 * n:
        return None
    thirds = (all_[i * n // 3:(i + 1) * n // 3] for i in range(3))      # else it only drifts by, or the cap has been lifted
    return (m, name) if all(any(abs(f - m) <= 0.01 * m for f in part) for part in thirds) else None


def which_cap(ss, facts):
    """(fps, name, whether it's jumped over) of the cap that most of these seconds were at. A report has the caps of a whole game together."""
    hz, found = (facts.get("refresh") or (0, 0, 0, 0))[2], []
    for i in range(0, len(ss), EDGE_WINDOW):
        part = ss[i:i + EDGE_WINDOW]
        m = med(part, "fps", 0, True)
        name, jumped = cap_name(m, hz), False
        if not name:
            m, name = edge_cap(part, facts) or (m, None)
            jumped = bool(name)
        found += [(name, jumped, m)] * len(part)
    names = [f[0] for f in found if f[0]]
    if not names:
        return med(ss, "fps", 0, True), None, False
    name = max(names, key=names.count)
    return median(m for n, _, m in found if n == name), name, mean(j for n, j, _ in found if n == name) > 0.5


def resting(ss, facts, share=0.8):
    """A menu or a loading screen: a known, steady frame rate with hardly any load. Shows within a few seconds."""
    v = [f for f in vals(ss, "fps", True) if f > 0]
    if len(v) < 2 or (med(ss, "gpu") or 0) >= 50 or med(ss, "thread", 0, True) >= 0.6:
        return False
    m = median(v)
    return bool(cap_name(m, (facts.get("refresh") or (0, 0, 0, 0))[2])) \
        and sum(abs(f - m) <= max(1.5, 0.025 * m) for f in v) >= share * len(ss)


def of_limit(ss):
    """The share of its power limit that the graphics card uses. Second by second, because the limit can change."""
    v = [s["gpu_w"] / s["gpu_lim"] for s in ss if s.get("gpu_w") is not None and s.get("gpu_lim")]
    return median(v) if v else None


def speed_capped(ss):
    """Windows reports a cap on the processor's speed while the game asks for that speed.
    A processor with little to do runs slowly by itself, and its flags then mean nothing; a limit far
    below normal counts sooner, because a game that spreads its work can be slow with no core full."""
    thread, cpu = med(ss, "thread", 0, True), med(ss, "cpu", 0)
    if thread < 0.6 and cpu < 40 and not (med(ss, "cpu_limit", 100) < 80 and (thread >= 0.4 or cpu >= 20)):
        return False
    rated, top = med(ss, "cpu_base", 0), med(ss, "cpu_top", 0)
    if rated and top > 1.05 * rated:                    # it boosts, so nothing holds it below normal
        return False
    return med(ss, "cpu_limit", 100) < 100 or bool(med(ss, "cpu_flags", 0) and rated and top < 0.9 * rated)


def ram_low(ss):
    """Little memory is left. How little is little depends on the PC, but not in proportion: 5 GB free is plenty."""
    total, free = ss[-1]["ram_total"], med(ss, "ram_free")
    if free < min(3 * GB, max(1 * GB, 0.08 * total)):
        return True
    return med(ss, "commit", 0) >= 95 and free < min(2.5 * GB, 0.15 * total)        # promised memory alone is normal


def cpu_slowed(ss):
    """Windows says that it is slowing the processor because of heat."""
    return sum(1 for s in ss if s["zone_reason"] & 1 or s["zone_passive"] < 100) >= 3


def limiter(ss, facts, base=None, soon=False):
    """(code, confidence) for the latest seconds of play. `base` is the game's early state.
    `soon`: a few even seconds already point to a cap. Only for seconds that really followed each other."""
    base = base or {}
    if not ss or not ss[-1].get("game"):
        return "none", "high"
    if not ss[-1]["game"]["fg"]:
        return "away", "high"
    cont = in_front(ss, EDGE_WINDOW)
    if len(cont) < 6:
        return "reading", "low"
    w = latest(cont)
    gpu, gpu_c = med(w, "gpu"), med(w, "gpu_c", 0)

    if gpu is None and w[-1].get("eco"):
        return "gpu_off", "high"
    # A laptop's own chip also passes the picture on to the screen, which can outweigh the card in a menu, but not tenfold
    if gpu is not None and sum(1 for s in w if s["game"]["igpu"] > max(30, 10 * s["game"]["gpu"])) >= 0.8 * len(w):
        return "wrong_gpu", "high"
    # On Linux, nobody tells which chip a program uses, but a card that sleeps doesn't draw the frames that come, see Sampler._elsewhere
    elsewhere = list(filter(None, (s["game"].get("elsewhere") for s in w)))
    if len(elsewhere) >= 0.8 * len(w):
        return "wrong_gpu", "high" if "surely" in elsewhere else "medium"
    if not w[-1]["ac"]:
        return "battery", "high"
    if steady(s["held"].get("brake", 0) for s in w) >= 0.05:
        return "gpu_brake", "high"
    # On some cards NVIDIA's "thermal" counter is a copy of its power counter, so it proves no heat by
    # itself: the temperature must agree, and a card that uses its full power is not held back by heat.
    power, therm = held(w, "power"), held(w, "swtherm")
    use = of_limit(w)
    # In a real game the counters stayed at 0 with the card at its limit (96 to 100% of it): the watts tell.
    at_limit = use is not None and use >= 0.93
    # A laptop can also cool the card by lowering its limit. Then the card is at that limit, but because of heat:
    # the thermal counter runs without the other one, and the limit is well below what it was.
    cooled = therm > power + 0.1 and med(w, "gpu_lim", 0) < 0.85 * (base.get("gpu_lim") or 0)
    hot = gpu_c >= heat_at(w) and therm >= 0.2 and (not at_limit or cooled) and (gpu or 0) >= 85
    if hot and use is not None and use >= 0.85 and power >= therm - 0.1 and gpu_c < heat_at(w) + 2:
        hot = False                                     # only the copy, just below the limit of either: that is its power
    if hot or steady(s["held"].get("hwtherm", 0) for s in w) >= 0.02:
        return "gpu_heat", "high"
    total, used, shared_now = med(w, "vram_total"), med(w, "vram", 0), med(w, "shared", 0, True)
    grown = shared_now - base.get("shared", shared_now)
    if total and (used >= 0.95 * total and grown >= 300e6 or used >= max(0.85 * total, total - 0.8e9) and grown >= 1e9):   # small cards spill sooner
        return "vram", "high"
    if total and used >= 0.96 * total and shared_now >= 1.5e9:
        return "vram", "medium"                         # it may have spilled while loading, or keep that much there anyway
    ram = w[-1]["ram_total"]
    if med(w, "ram_free") < min(1.5 * GB, max(0.8 * GB, 0.05 * ram)) and steady(vals(w, "pages_in")) >= 1000:
        return "paging", "high"

    thread, cpu = med(w, "thread", 0, True), med(w, "cpu", 0)
    if gpu is None:
        if cpu_slowed(w):
            return "cpu_heat", "high"
        if not facts.get("linux"):
            return "waiting", "low"
        if not w[-1].get("asleep"):
            return "unread", "low"
        # Headroom leaves the card alone. If frames come, it will soon show whether the card sleeps
        return "reading" if (w[-1]["game"]["fps"] or 0) >= 20 else "waiting", "low"
    if resting(w[-REST:], facts):
        return "cap", "high"
    cap = find_cap(cont, facts)
    slowed = cpu >= 88 or cpu_slowed(w) or bool(cpu_at_limit(w))        # that causes hitches by itself, and is worth more than a likely cap
    if (not cap or not cap[2]) and not slowed:
        cap = hitched_cap(cont, facts) or cap
    if gpu < GPU_FULL and not (gpu >= 85 and at_limit):
        # a limiter may spin, but a processor that is full or held back can be flat too
        full = slowed or thread >= 0.9
        if cap and (cap[2] or not full):
            return "cap", "high" if cap[1] and not full else "medium"
        # Each look at another window starts the seconds in front anew. Until there are enough, the processor would get the blame
        rates = len(vals(cont[-CAP_WINDOW:], "fps", True))
        if soon and 0 < rates < 15:
            early = find_cap(cont, facts, 4)
            if early and early[1] and (early[2] or not full):           # with more seconds, it would be a cap
                return ("cap", "medium") if early[2] and not full else ("reading", "low")
            if not slowed and hitched_cap(cont, facts, 7):
                return "reading", "low"
            if rates < 5:                               # the frame rate has only just come, and one hitch says nothing
                return "reading", "low"
        # a game that runs freely can look like this by chance, so there must be clearly room to spare
        if gpu < 80 and not full and thread < 0.85 and cpu < 75 and not speed_capped(w) and edge_cap(cont, facts):
            return "cap", "medium"
    if cap and cap[1] and gpu >= GPU_FULL and power < 0.5 and not at_limit \
            and med(w, "gpu_mhz") is not None and med(w, "gpu_mhz") < 0.7 * (facts.get("gpu_max_mhz") or 0) and not clock_at_limit(w):
        return "cap", "medium"                          # busy only because it has slowed its clock down
    bg_gpu, bg_cpu = others(w, "gpu"), 100 * others(w, "cpu") / w[-1]["cores"]
    if gpu >= GPU_FULL or (gpu >= 85 and (power >= 0.5 or at_limit)):
        conf = "high" if gpu >= GPU_FULL else "medium"
        if bg_gpu >= 20:
            return "bg_gpu", "medium"
        # Intel counts the chip's watts alone, while its limit may be the whole card's: too few watts then prove nothing
        part = facts.get("gpu_source") == "igcl"
        if (therm >= 0.2 or power >= 0.5 and not part) and use is not None and use < 0.85:
            return "gpu_held", "medium"                 # slowed below both its heat and its power limit
        if power >= 0.5 or at_limit:
            return "gpu_power", conf
        return "gpu_clock" if clock_at_limit(w) else "gpu_full", conf
    sure = "medium" if cap else "high"                  # flat, but at no known cap: that leaves a doubt
    if cpu_slowed(w):
        return "cpu_heat", sure
    if cpu >= 88 and bg_cpu >= 25:
        return "bg_cpu", "medium"
    if cpu_at_limit(w):                                 # why it is slow says more than that it is full
        return "cpu_power", sure if cpu >= 88 or thread >= 0.75 else "medium"
    rated, limit = med(w, "cpu_base", 0), med(w, "cpu_limit", 100)
    if speed_capped(w) and ((med(w, "cpu_c") or 0) >= 95 and limit < 100
                            or (limit < 95 or med(w, "cpu_flags", 0)) and rated and med(w, "cpu_top", 0) < 0.9 * rated):
        return "cpu_capped", "medium"
    if cpu >= 88:
        return "cpu_full", "high"
    if thread >= 0.9 and any(vals(w, "fps", True)):     # without a frame rate, a cap can't be ruled out
        return "cpu_thread", "high"
    if thread >= 0.75:
        return "cpu_thread", "medium"
    # Very short frames leave gaps between them, so the card doesn't look full, but its watts tell
    # (unless its limit was lowered because of heat, or another program uses it: more power is no answer to those)
    return ("gpu_power", "medium") if at_limit and gpu >= 50 and not cooled and bg_gpu < 20 else ("waiting", "low")


def detour(ss):
    """Whether the card draws the game, but the processor's graphics put it on the screen. On battery that's how it should be."""
    load = lambda g: g["gpu"] if g.get("on_card") is None else g["on_card"]      # on Linux, only the whole card's is known
    return all(s["game"].get("via") and s["ac"] and load(s["game"]) > max(10, s["game"]["igpu"]) for s in ss)


def contributors(ss, facts, base=None, code=None):
    """Codes of what else takes performance now, worst first."""
    base = base or {}
    if sum(1 for s in ss[-WINDOW:] if s.get("game")) < 6:
        return []
    w = [s for s in latest(ss) if s.get("game")]        # the same seconds as the verdict's
    out, cores = [], w[-1]["cores"]
    if all(s["ac"] for s in w) and steady(vals(w, "batt_w")) <= -3:
        out.append("charger")
    if (facts.get("refresh") or (0, 0, 0, 0))[2] < 0.9 * (facts.get("refresh") or (0, 0, 0, 0))[3]:
        out.append("refresh")
    if code not in ("wrong_gpu", "gpu_off", "cap") and detour(w):
        out.append("detour")
    if code != "bg_cpu":
        one = top_apps(w, "cpu", 0, 1)
        if others(w, "cpu") >= 0.15 * cores or (one and one[0][1] >= 1.0):
            out.append("bg_cpu")
    if code != "bg_gpu" and others(w, "gpu") >= 8:
        out.append("bg_gpu")
    total = med(w, "vram_total")
    if code != "vram" and total and med(w, "vram", 0) >= 0.93 * total:
        out.append("vram_tight")
    if code != "paging" and ram_low(w):
        out.append("ram_low")
    lim, top, low = med(w, "gpu_lim"), facts.get("gpu_max_w"), low_limit(w, facts, is_laptop(ss))
    busy, slow = (med(w, "gpu") or 0) >= 85 or code == "gpu_power", slow_mode(w, facts)
    if slow:
        out.append("slow_mode")
    cut_by = max(8, round(0.075 * top)) if top else 10
    if not w[-1]["ac"]:
        pass                                            # on battery every limit is low, and the battery is named already
    elif busy and lim and base.get("gpu_lim") and lim <= base["gpu_lim"] - cut_by:
        out.append("budget_cut")
    elif busy and low and not slow:
        out.append("low_budget")
    slowed = code != "cpu_heat" and cpu_slowed(w)
    if slowed:
        out.append("cpu_slowed")                        # true, but something else sets the frame rate
    if code not in ("cpu_heat", "cpu_capped") and not slowed and speed_capped(w):
        out.append("cpu_capped")
    if code != "cpu_heat" and not slowed and (med(w, "cpu_c") or 0) >= 97:
        out.append("cpu_hot")
    if steady(vals(w, "dpc")) >= 4:
        out.append("dpc")
    if med(w, "disk", 0) >= 80 and steady(vals(w, "disk_ms")) >= 15:
        out.append("disk")
    if w[-1]["saver"] or (facts.get("power_mode") in SAVING and not slow):
        out.append("power_mode")
    if code in ("cpu_thread", "cpu_full", "bg_cpu", "waiting", "unread") and not slow and boost_off(w):
        out.insert(0, "boost_off")                      # costs nothing while the graphics card is the limit
    return [c for c in out if c not in SPEED] if plenty(w, facts) else out


# How much each limit matters: ok = as good as it gets, info = normal, warn = worth fixing, bad = fix this;
# wait = no verdict.
LEVEL = {"none": "ok", "away": "ok", "reading": "ok", "waiting": "wait", "unread": "wait", "cap": "ok", "gpu_full": "ok",
         "gpu_power": "info", "gpu_clock": "warn", "gpu_held": "warn", "cpu_thread": "info", "cpu_full": "warn", "bg_cpu": "warn",
         "bg_gpu": "warn", "gpu_heat": "bad", "cpu_heat": "bad", "gpu_brake": "bad", "battery": "bad",
         "wrong_gpu": "bad", "vram": "bad", "paging": "bad", "charger": "bad", "refresh": "warn", "detour": "info",
         "vram_tight": "warn", "ram_low": "warn", "budget_cut": "warn", "low_budget": "warn",
         "gpu_off": "bad", "cpu_power": "warn", "slow_mode": "warn", "boost_off": "warn", "cpu_slowed": "warn",
         "cpu_capped": "warn", "cpu_hot": "info", "dpc": "warn", "disk": "warn", "power_mode": "warn"}

NAME = {"gpu_off": "Graphics card switched off", "cpu_power": "Processor at its power limit",
        "slow_mode": "Quiet mode", "boost_off": "Processor boost is off", "wrong_gpu": "Wrong graphics chip", "battery": "On battery", "gpu_brake": "Emergency power brake",
        "gpu_heat": "Graphics card too hot", "cpu_heat": "Processor too hot", "vram": "Video memory full",
        "paging": "Memory full", "cap": "Frame cap", "gpu_power": "Graphics card at its power limit",
        "gpu_clock": "Graphics card's clock is limited", "gpu_held": "Laptop holding the graphics card back", "gpu_full": "Graphics card fully used",
        "bg_gpu": "Other apps on the graphics card", "bg_cpu": "Other apps on the processor",
        "cpu_full": "Processor full", "cpu_thread": "One processor core full",
        "waiting": "Graphics card waiting, cause unclear", "unread": "Graphics card can't be read", "away": "Game not in front",
        "starting": "Starting up", "reading": "Reading", "none": "No game",
        "charger": "Charger too weak", "refresh": "Screen below its top refresh rate",
        "detour": "Screen runs through the built-in graphics",
        "vram_tight": "Video memory nearly full", "ram_low": "Memory nearly full",
        "budget_cut": "Power limit was lowered", "low_budget": "Low power limit",
        "cpu_slowed": "Processor slowed by heat", "cpu_capped": "Processor speed capped", "cpu_hot": "Processor very warm",
        "dpc": "A driver is using processor time", "disk": "Drive busy", "power_mode": "Power-saving mode"}

# What only costs frames, and is no fault by itself: nothing to change while there are more than the screen can show
SPEED = {"cpu_thread", "cpu_full", "cpu_power", "gpu_full", "gpu_power", "gpu_clock", "waiting", "boost_off", "low_budget", "budget_cut", "slow_mode"}

# The same as a sentence for the top of a page: now, and afterwards.
SAY = {"gpu_off": ("The graphics card is switched off", "The graphics card was switched off"),
       "cpu_power": ("The processor is at its power limit", "The processor was at its power limit"),
       "wrong_gpu": ("The game runs on the wrong graphics chip", "The game ran on the wrong graphics chip"),
       "battery": ("The laptop runs on battery", "The laptop ran on battery"),
       "gpu_brake": ("The graphics card is braking for lack of power", "The graphics card braked for lack of power"),
       "gpu_heat": ("The graphics card is too hot and slows down", "The graphics card got too hot and slowed down"),
       "cpu_heat": ("The processor is too hot and slows down", "The processor got too hot and slowed down"),
       "cpu_capped": ("The processor's speed is capped", "The processor's speed was capped"),
       "vram": ("Video memory is full", "Video memory was full"), "paging": ("Memory is full", "Memory was full"),
       "cap": ("A frame cap sets the frame rate", "A frame cap set the frame rate"),
       "gpu_power": ("The graphics card is at its power limit", "The graphics card was at its power limit"),
       "gpu_clock": ("The graphics card's clock is limited", "The graphics card's clock was limited"),
       "gpu_held": ("The laptop holds the graphics card back", "The laptop held the graphics card back"),
       "gpu_full": ("The graphics card is fully used", "The graphics card was fully used"),
       "bg_gpu": ("Other apps use the graphics card", "Other apps used the graphics card"),
       "bg_cpu": ("Other apps use the processor", "Other apps used the processor"),
       "cpu_full": ("The processor holds the game back", "The processor held the game back"),
       "cpu_thread": ("One processor core holds the game back", "One processor core held the game back"),
       "waiting": ("No clear limit right now", "No clear limit"),
       "unread": ("The graphics card can't be read", "The graphics card couldn't be read")}
BLIND_NAME = "One processor core or a frame cap"
BLIND = "One processor core or a frame cap holds the game back", "One processor core or a frame cap held the game back"       # without a frame rate
# What is called otherwise on a PC without a battery
PC_NAME = {"gpu_held": "Graphics card held back"}
PC_SAY = {"battery": ("The PC runs on battery", "The PC ran on battery"),
          "gpu_held": ("The graphics card is held back", "The graphics card was held back")}
ABOVE = "The game runs faster than your screen can show", "The game ran faster than your screen can show"


def called(code, laptop=True, blind=False):
    """The title of a finding, where there's nothing else to say about it. `blind`: without a frame rate."""
    return BLIND_NAME if blind and code == "cpu_thread" else not laptop and PC_NAME.get(code) or NAME.get(code, code)


def say(x, after=False):
    """The sentence for a finding of `explain`."""
    words = SAY if x.get("laptop", True) else {**SAY, **PC_SAY}
    return (ABOVE if x.get("plenty") else BLIND if x.get("blind") else words.get(x["code"], (x["title"],) * 2))[after]


def part(code):
    """Which part of the PC a limit is about: "cpu", "gpu" or "" for neither."""
    if code in ("cpu_thread", "cpu_full", "cpu_power", "cpu_heat", "cpu_capped", "bg_cpu"):
        return "cpu"
    return "gpu" if code in ("gpu_full", "gpu_power", "gpu_clock", "gpu_held", "gpu_heat", "gpu_brake", "gpu_off", "bg_gpu",
                             "wrong_gpu", "vram") else ""


def lever(main, also):
    """What is in the way besides, but would help against this very limit; it belongs beside the main finding. Or None."""
    return next((a for a in also if a["code"] == "boost_off" and part(main["code"]) == "cpu"), None)


def room(ss):
    """How full each part of the PC is: [{name, part, used (0 to 1), value, full}], only what has a known limit."""
    out = []

    def add(name, where, used, value, full):
        out.append({"name": name, "part": where, "used": round(max(0.0, min(1.0, used)), 3), "value": value, "full": used >= full})

    thread, cpu, watts, lim = med(ss, "thread", None, True), med(ss, "cpu"), med(ss, "cpu_w"), med(ss, "cpu_lim")
    if thread is not None:
        add("One processor core", "cpu", thread, "%.0f%%" % (100 * thread), 0.9)
    if cpu is not None:
        add("All processor cores", "cpu", cpu / 100, "%.0f%%" % cpu, 0.88)
    if lim and watts is not None:
        add("Processor power", "cpu", watts / lim, "%.0f of %.0f W" % (watts, lim), 0.97)
    if cpu_slowed(ss) and med(ss, "cpu_c"):             # its limit is not known, only that it has been reached
        add("Processor temperature", "cpu", 1, "%.0f °C, slowed" % med(ss, "cpu_c"), 1)
    gpu, watts, lim, heat, most = (med(ss, k) for k in ("gpu", "gpu_w", "gpu_lim", "gpu_c", "gpu_target"))
    if gpu is not None:
        add("Graphics card", "gpu", gpu / 100, "%.0f%%" % gpu, GPU_FULL / 100)
    if lim and watts is not None:
        add("Card power", "gpu", watts / lim, "%.0f of %.0f W" % (watts, lim), 0.93)
    if heat is not None:
        most = most or 87
        add("Card temperature", "gpu", heat / most, "%.0f of %.0f °C" % (heat, most), heat_at(ss) / most)
    for name, where, used, total in (("Video memory", "gpu", med(ss, "vram"), med(ss, "vram_total")),
                                     ("Memory", "", (med(ss, "ram_total") or 0) - (med(ss, "ram_free") or 0), med(ss, "ram_total"))):
        if total and used is not None:
            add(name, where, used / total, "%.1f of %.0f GB" % (used / GB, total / GB), 0.95)
    return out


def explain(code, ss, facts, base=None, now=None):
    """{code, level, title, detail, advice} in plain words, with the numbers of these samples."""
    base = base or {}
    ss = seen = ss or []
    ten = facts.get("windows") == 10                    # some names and paths are other ones than in Windows 11
    n = lambda key, game=False, d=0: med(ss, key, d, game) or 0
    has = lambda key: bool(vals(ss, key))               # what can't be read must not show as 0
    watts, lim, top = n("gpu_w"), n("gpu_lim"), facts.get("gpu_max_w") or 0
    hz = (facts.get("refresh") or (0, 0, 0, 0))
    laptop = is_laptop(ss)
    level, title, detail, advice = LEVEL.get(code, "info"), called(code, laptop), "", ""
    mode, blind = mode_now(ss, facts), False
    pc, charger = ("laptop", "laptop's own") if laptop else ("PC", "original")
    normal, low = normal_limit(facts, laptop), low_limit(ss, facts, laptop)
    if code == "gpu_off":
        detail = "In G-Helper, GPU Mode is set to Eco, so the graphics card is off and games run on the processor's built-in graphics."
        advice = "In G-Helper, choose Standard under GPU Mode, then start the game again."
        if ss and ss[-1].get("eco") == "auto" and not ss[-1]["ac"]:
            detail = "On battery, G-Helper's Optimized setting switches the graphics card off, so games run on the processor's built-in graphics."
            advice = "Plug in the %s charger; G-Helper then switches the card on again. Start the game after that." % charger
    elif code == "slow_mode":
        title = "G-Helper is in %s" % mode["name"] if mode else title
        holds = []
        if mode and mode["cpu_w"]:
            holds.append("the processor to %d W" % mode["cpu_w"])
        if low:
            holds.append("the graphics card to %.0f W" % lim)
        detail = "This mode holds %s." % " and ".join(holds) if holds else "This mode is made for quiet and battery life, not for games."
        advice = "In G-Helper, choose %s while you play." % (other_modes(ss, facts) or "a faster mode")
    elif code == "cpu_power":
        cap = cpu_at_limit(ss) or min([v for v in (n("cpu_lim"), n("cpu_burst")) if v], key=lambda v: abs(v - n("cpu_w")), default=0)
        detail = "The processor uses %.0f W, and %s allows it %.0f W. That keeps it slow, and the graphics card waits for it (%.0f%% busy)." % (
            n("cpu_w"), "G-Helper's mode " + mode["name"] if mode else "G-Helper", cap, n("gpu"))
        # a mode without a limit of its own gets the laptop's, which is only sure to be high in Turbo
        better = other_modes(ss, facts, lambda m: m["cpu_w"] > n("cpu_lim") if m["cpu_w"] else m["base"] == 1)
        advice = "In G-Helper, raise the limit under Fans + Power%s. This makes more heat and can leave the card less power." % (", or choose " + better if better else "")
    elif code == "boost_off":
        detail = "No processor core may run faster than its rated %.1f GHz%s. Games that wait for one core, as many do at high frame rates, lose frames. In return the %s stays cooler and quieter%s." % (
            n("cpu_base") / 1000, " (fastest core: %.1f)" % (n("cpu_top") / 1000) if ss and ss[-1].get("game") else "",      # idle cores are slow anyway
            pc, ", and the graphics card keeps more of the power that both share" if laptop else "")
        better = other_modes(ss, facts, lambda m: m["boost"])
        advice = (("Look for processor boost in the laptop's own app." if laptop else
                   "A program that saves power or tunes the processor may have switched it off, so look there for \"boost\".") +
                  " Windows' power plan has the setting too, but hides it.") if not mode else (
            ("G-Helper's mode %s keeps boost off. " % mode["name"] if mode["boost"] == 0 else "") + "For more frames, set CPU Boost to Enabled in G-Helper under Fans + Power"
            + (", or choose %s, where it is on." % better if better else "."))
    elif code == "wrong_gpu":
        detail = "The game is running on the processor's built-in graphics, not on the %s." % (facts.get("gpu_name") or "graphics card")
        advice = "Windows Settings > System > Display > Graphics%s: add the game and pick High performance." % (" settings" if ten else "")
    elif code == "battery":
        now = [s for s in ss if not s["ac"]]            # not the seconds before the charger was unplugged
        both = med(now, "gpu_w"), med(now, "cpu_w")
        detail = "On battery the %s allows the graphics card and processor far less power%s." % (
            pc, " (now %.0f W and %.0f W)" % both if all(both) else "")
        advice = "Plug in the %s charger." % charger
    elif code == "gpu_brake":
        detail = "The hardware is cutting the graphics card's speed sharply because of its power supply."
        advice = "Check that the original charger is connected firmly; a USB-C charger is usually too weak." if laptop else (
            "Check that the power cables are plugged firmly into the graphics card. If they are, the power supply may be too weak for this card.")
    elif code == "gpu_heat":
        now = ["%.0f MHz" % n("gpu_mhz")] * bool(n("gpu_mhz")) + ["%.0f W" % watts] * bool(watts)
        detail = "The graphics card is at %.0f °C and lowers its speed to stay near its %s °C limit%s." % (
            n("gpu_c"), "%.0f" % n("gpu_target") if n("gpu_target") else "~87", " (now %s)" % ", ".join(now) if now else "")
        advice = "%s, and %s. Capping the frame rate also lowers heat." % (
            "Lift the back of the laptop, clear the vents" if laptop else "Clear the dust out of the graphics card and the case", _fans(mode, facts, laptop))
        if mode and mode["gpu_c"] and mode["gpu_c"] < 87 and mode["gpu_c"] == n("gpu_target"):
            advice = "G-Helper's mode %s sets this limit; 87 °C is the highest it allows (Fans + Power, GPU, Temperature Target). Or: %s" % (
                mode["name"], advice[0].lower() + advice[1:])
    elif code in ("cpu_heat", "cpu_slowed"):
        read = ["sensor at %.0f °C" % n("cpu_c")] * bool(n("cpu_c")) + ["processor using %.0f W" % n("cpu_w")] * bool(n("cpu_w"))
        detail = "Windows reports that it is slowing the processor because of heat%s." % (" (%s)" % ", ".join(read) if read else "")
        advice = "%s, %s, and close other heavy apps." % (
            "Lift the laptop, clear the vents" if laptop else "Check that the processor's cooler is free of dust and that its fan is running", _fans(mode, facts, laptop))
    elif code == "vram":
        detail = "The game needs more video memory than there is (%s of %s in use), so textures move through slower memory. This causes stutter." % (
            gb(n("vram")), gb(n("vram_total")))
        advice = "Lower the texture quality one step first, then the resolution. " + _vram_apps(ss)
    elif code == "paging":
        detail = "Only %s of memory is free and Windows is reading memory back from the drive, which causes stutter." % gb(n("ram_free"))
        advice = "Close the biggest: %s." % (listing(_closable(ss), gb) or "apps you don't need")
    elif code == "cap":
        fps, name, jumped = which_cap(ss, facts)
        ss = now or ss                                  # a cap shows only over a while, but the load is told as it is now
        detail = "The frame rate %s %.0f fps (%s). The graphics card %s, so there is room to spare." % (
            "keeps coming back to" if jumped else "sits at", fps, name or "a steady cap", "is only %.0f%% busy" % n("gpu") if n("gpu") < GPU_FULL else
            "runs at a low clock (%.0f MHz)" % n("gpu_mhz"))
        app = {0x10DE: "the NVIDIA app or Control Panel", 0x1002: "AMD Software"}.get(facts.get("gpu_vendor"))
        advice = "Nothing is wrong. For more frames, raise the cap or turn off V-Sync (in the game's settings%s); for a better picture, raise the graphics settings." % (
            ", or in %s" % app if app else "")
        rates = vals(seen, "fps", True)
        fixed = "sits at 60 fps" in detail and sum(f > 63 for f in rates) <= 0.05 * len(rates)     # the game itself may stop there; then nothing above helps
        if n("gpu") < 50 and n("thread", True) < 0.6:
            advice += " Many games cap their menus and loading screens%s." % (", and some, such as Elden Ring, never go above 60 fps at all" if fixed else "")
        elif fixed:
            advice += " Some games, such as Elden Ring, never go above 60 fps, whatever you set."
        if hz[2] and fps < 0.8 * hz[2]:
            advice += " Your screen can show up to %d." % hz[2]
    elif code == "gpu_power":
        uses = "uses %.0f W of" % watts if has("gpu_w") else "has reached"
        gaps = n("gpu") < 85 and watts >= 0.93 * lim    # see the end of `limiter`
        if lim >= (UNTOUCHED * normal if normal else 0.9 * top) > 0 and lim > base.get("gpu_lim", 0) - 10:
            title, allowed = "Graphics card running at full power", "%.0f W %s" % (lim, "this laptop allows" if laptop else "it is allowed")
            detail = "The graphics card is %.0f%% busy and %s the %s. This is normal full-power operation." % (n("gpu"), uses, allowed) if not gaps else \
                "The graphics card %s the %s. That sets its speed, although it's only %.0f%% busy." % (uses, allowed, n("gpu"))
            advice = "This is %s goes. For more frames, lower the graphics settings or use %s." % (
                "as fast as this laptop's card" if laptop else "about as fast as this card", _upscaling(facts))
        elif not lim:                                   # Intel's library says that power is the limit, but not always how much
            detail = "The graphics card is %.0f%% busy%s, and its power limit sets the speed." % (n("gpu"), " and uses %.0f W" % watts if watts else "")
            advice = "Choose the fastest performance mode in %s, with the original charger. Lower graphics settings also help." % (
                "G-Helper" if mode else "the laptop's own app") if laptop else "For more frames, lower the graphics settings or use %s. %s" % (_upscaling(facts), TUNE)
        else:
            level = "warn"
            detail = "The graphics card is %.0f%% busy and %s the %.0f W it is allowed right now. Its power limit sets the speed." % (n("gpu"), uses, lim)
            advice = ("The card's normal limit is %.0f W. " % normal if normal and low else "The card can get up to %.0f W. " % top if top else "") + _more_watts(ss, facts, mode, lim)
    elif code == "gpu_clock":
        detail = "The graphics card is %.0f%% busy, but %s lets it run at no more than %.0f MHz%s." % (
            n("gpu"), "G-Helper's mode " + mode["name"] if mode else "G-Helper", clock_at_limit(ss) or n("gpu_cap"),
            ". It can go up to %.0f" % facts["gpu_max_mhz"] if facts.get("gpu_max_mhz") else "")
        better = other_modes(ss, facts, lambda m: (m["gpu_mhz"] or 9999) > n("gpu_cap") and (m["gpu_w"] or lim) >= lim)
        advice = "In G-Helper, raise the clock limit under Fans + Power, GPU%s. This makes more heat." % (", or choose " + better if better else "")
    elif code == "gpu_held":
        detail = "%s is holding the graphics card's power down: it uses %.0f W of an allowed %.0f W%s. %s" % (
            "The laptop" if laptop else "Something", watts, lim, " at only %.0f °C" % n("gpu_c") if has("gpu_c") else "",
            "The card and the processor%s share one power and cooling budget." % (" (%.0f W)" % n("cpu_w") if has("cpu_w") else "") if laptop else
            "The driver gives power or heat as the reason, although the card seems to be below both limits.")
        advice = ("Lift the laptop for air, %s, and close apps that load the processor." if laptop else
                  "Check that the power cables are plugged firmly into the graphics card, and %s.") % _fans(mode, facts, laptop) + (
                      " The card's memory may also be warm; its sensor can't be read.")
    elif code == "gpu_full":
        if facts.get("gpu_source") == "pdh" or not (has("gpu_w") or has("gpu_c")):
            detail = "The graphics card is %.0f%% busy. Power and heat can't be read on this graphics chip without admin drivers." % n("gpu")
            advice = "For more frames, lower the graphics settings or use %s. If speed feels low, check airflow and power mode." % _upscaling(facts)
        elif not (has("gpu_w") and has("gpu_c") and has("gpu_mhz")):
            bits = [fmt % n(key) for key, fmt in (("gpu_mhz", "%.0f MHz"), ("gpu_w", "%.0f W"), ("gpu_c", "%.0f °C")) if has(key)]
            detail = "The graphics card is %.0f%% busy%s." % (n("gpu"), " (%s)" % ", ".join(bits) if bits else "")
            advice = "For more frames, lower the graphics settings or use %s. Some sensors aren't exposed on this graphics chip." % _upscaling(facts)
        elif facts.get("gpu_source") == "adlx":         # AMD's library names no reason, so none must not be claimed
            detail = "The graphics card is %.0f%% busy at %.0f MHz (%.0f W, %.0f °C). AMD's driver doesn't say whether power or heat holds it back." % (n("gpu"), n("gpu_mhz"), watts, n("gpu_c"))
            advice = "For more frames, lower the graphics settings or use %s. If speed feels low, check airflow and power mode." % _upscaling(facts)
        else:
            detail = "The graphics card is %.0f%% busy at %.0f MHz and nothing is holding it back (%.0f W, %.0f °C)." % (n("gpu"), n("gpu_mhz"), watts, n("gpu_c"))
            advice = "This is the healthy case. For more frames, lower the graphics settings or use %s." % _upscaling(facts)
    elif code == "bg_gpu":
        detail = "Other apps use the graphics card while you play: %s." % (listing(top_apps(ss, "gpu", 1), lambda v: "%.0f%%" % v) or "%.0f%% together" % others(ss, "gpu"))
        advice = "Close them, or pause videos and recording."
        if all(a.lower() in SYSTEM for a, _ in top_apps(ss, "gpu", 1)) and top_apps(ss, "gpu", 1):
            advice = "This is Windows drawing the desktop along with the game. Full screen in the game's own settings usually avoids it."
    elif code == "bg_cpu":
        detail = "Other apps use %s of the processor while you play: %s." % (
            pct_cpu(ss)(others(ss, "cpu")), listing(top_apps(ss, "cpu", 0.2), pct_cpu(ss)) or "many small ones")
        advice = _close_cpu(ss, facts)
    elif code == "cpu_full":
        detail = "All processor cores are busy (%.0f%%), and the graphics card waits for them (%.0f%% busy)." % (n("cpu"), n("gpu"))
        advice = "Lower settings that load the processor: crowds, view distance, physics, ray tracing. In-game %s can help, but adds a little input delay." % _more_frames(facts) + _faster_mode(ss, mode, facts) + _second_stick(facts)
    elif code == "cpu_thread":
        detail = "The game relies mostly on one processor core (%.0f%%), so other cores can sit idle while the graphics card waits (%.0f%% busy). More cores would not help." % (100 * n("thread", True), n("gpu"))
        advice = "Lower view distance, crowds, shadows, or physics. Lower resolution or texture quality won't help here. In-game %s can, but adds a little input delay." % _more_frames(facts) + _faster_mode(ss, mode, facts) + _second_stick(facts)
        known = sum(f > 0 for f in vals(ss, "fps", True))
        if 2 * known < len(ss):
            blind, title = True, called(code, laptop, True)
            detail += " The frame rate %s, and a frame cap can look the same." % ("could only be read for part of the time" if known else "can't be read here")
            advice = ("First see if a frame cap is on, such as V-Sync or a limit in the game's settings (some games also have a fixed one), "
                      "since nothing is wrong then. If there is none, " + advice[0].lower() + advice[1:])
        if boost_off(ss):
            level = "warn"
            detail += " Processor boost is off, which makes that core slower than it could be."
    elif code == "waiting":
        detail = ("The graphics card is only %.0f%% busy, but no single cause stands out. Menus, loading, online play and uneven processor work can all look like this." % n("gpu")
                  if vals(ss, "gpu") else
                  "The graphics card can't be read here, or it is off, so Headroom can't tell what sets the frame rate.")
    elif code == "charger":
        detail = "The battery drains at %.0f W although the charger is connected." % -mean(vals(ss, "batt_w"))
        advice = "Use the %soriginal charger rather than USB-C." % ("laptop's " if laptop else "")
    elif code == "refresh":
        detail = "The screen runs at %d Hz; at this resolution it can do %d Hz." % (hz[2], hz[3])
        advice = "Windows Settings > System > Display > Advanced display%s: choose the higher rate." % (" settings" if ten else "")
    elif code == "detour":
        via = next((s["game"]["via"] for s in reversed(ss) if s.get("game") and s["game"].get("via")), "")
        via = " ".join(re.sub(r"(?i)\((R|TM|\d+ ?GB)\)", "", via).split())
        detail = "The graphics card draws the game, but the processor's built-in graphics%s put each frame on the screen. This can cost a few frames, mostly at high frame rates." % (
            " (%s)" % via if via else "")
        if not laptop:
            advice = "Plug the screen into the graphics card itself rather than into the mainboard."
        else:
            advice = ("In G-Helper, try Ultimate under GPU Mode if your laptop has it. " if facts.get("ghelper") else
                      "See if the laptop's own app can connect the screen straight to the graphics card (often called a MUX switch or discrete graphics mode). ")
            advice += "This may need a restart and uses more battery, so switch back afterwards. An external screen may only need another port."
    elif code == "vram_tight":
        detail = "%s of %s video memory is in use. A little more and the game will stutter." % (gb(n("vram")), gb(n("vram_total")))
        advice = "Lower the texture quality if you notice stutter. " + _vram_apps(ss)
    elif code == "ram_low":
        commit = n("commit")
        detail = ("Only %s of memory is free, and Windows has promised programs %.0f%% of all it can give (its commit limit)." % (gb(n("ram_free")), commit)
                  if commit >= 95 else "Only %s of memory is free." % gb(n("ram_free")))
        advice = "Close the biggest: %s." % (listing(_closable(ss), gb) or "apps you don't need")
    elif code == "budget_cut":
        detail = "%s to %.0f W; in this game it has also been %.0f W." % (
            "The laptop lowered the graphics card's limit" if laptop else "The graphics card's limit was lowered", lim, base.get("gpu_lim", 0))
        advice = "This usually follows heat or a busy processor%s. Better airflow or a frame cap helps." % (" (now %.0f W)" % n("cpu_w") if has("cpu_w") else "") if laptop else TUNED
    elif code == "low_budget":
        detail = "The graphics card may use %.0f W; %s %.0f W." % (
            lim, "this laptop can give it up to" if laptop else "its normal limit is" if normal else "it can be allowed up to", normal or top)
        advice = _more_watts(ss, facts, mode, lim)
    elif code == "cpu_capped":
        limit, now, rated = n("cpu_limit", d=100), n("cpu_top") or n("cpu_mhz"), n("cpu_base")
        bits = ["%.0f%% of normal" % limit] * (limit < 100) + ["now %.1f GHz%s" % (now / 1000, " of its rated %.1f" % (rated / 1000) if rated else "")] * bool(now)
        detail = "Windows reports a cap on the processor's speed%s, likely due to power or heat limits." % (" (%s)" % ", ".join(bits) if bits else "")
        advice = "Try a faster performance mode and better airflow."
    elif code == "cpu_hot":
        detail = "The processor's sensor reads %.0f °C. That is within limits, but close to where it slows down." % n("cpu_c")
        advice = "Better airflow gives it more room."
    elif code == "dpc":
        detail = "Drivers take %.1f%% of processor time, which can cause stutter and crackling sound." % mean(vals(ss, "dpc"))
        advice = "Update the network, sound and graphics drivers; try without USB devices you don't need."
    elif code == "disk":
        detail = "The drive is %.0f%% busy and slow to answer (%.0f ms). %s" % (
            n("disk"), mean(vals(ss, "disk_ms")), _movers(ss, 5e6))
        advice = "Pause downloads and updates while you play."
    elif code == "power_mode":
        detail = "Windows is set to save power."
        advice = "Windows Settings > System > Power: choose Best performance while you play." if not ten else (
            "Click the battery in the taskbar and move the slider to Best performance while you play." if laptop else
            "Windows Settings > System > Power & sleep > Additional power settings: choose High performance while you play.")
        if ss and ss[-1]["saver"]:                      # stays on whatever the mode
            detail = "Windows' %s saver is on." % ("battery" if ten else "energy")
            advice = "Windows Settings > System > Power%s while you play." % (
                " & battery: turn off Energy saver (Battery saver on older versions)" if laptop else ": turn off Energy saver") if not ten else (
                "Windows Settings > System > Battery: turn off Battery saver while you play.")
        elif mode and mode["power_mode"] == "Best power efficiency":    # G-Helper would set it back
            advice = "G-Helper sets this with its mode %s. Choose %s there while you play." % (
                mode["name"], other_modes(ss, facts, lambda m: m["power_mode"] != "Best power efficiency") or "another mode")
    if facts.get("linux"):
        from . import rules_linux                       # it builds on this file
        detail, advice = rules_linux.words(code, detail, advice, seen, facts)
    enough = code in SPEED and plenty(ss, facts)
    if enough:
        level, enough = "ok", "At %.0f fps, the game draws far more frames than your screen can show (%d Hz). " % (n("fps", True), fastest(facts))
        detail = enough + detail
        advice = "Nothing needs changing. More frames would only shorten the input delay a little, while a frame cap would save power and heat. " \
                 "(If Frame Generation is on, its frames are counted as well, so the game itself runs slower than this number.)"
    return {"code": code, "level": level, "title": title, "detail": detail.strip(), "advice": advice.strip(),
            **({"plenty": enough} if enough else {}), **({"blind": True} if blind else {}), **({} if laptop else {"laptop": False})}


def _faster_mode(ss, mode, facts):
    """Only G-Helper tells the processor's power limit. Without it a quiet mode looks just like a full processor.
    A faster mode would only empty a draining battery sooner, and a PC without a battery may have no such modes."""
    if facts.get("linux"):
        from . import rules_linux
        return rules_linux.faster_mode(ss, facts)
    if mode or not vals(ss, "batt") or mean(vals(ss, "batt_w")) <= -3:
        return ""
    return " A quiet performance mode can also hold the processor back, so try the fastest one in the laptop's own app."


def one_stick(facts):
    """What is known of the memory if only one slot is in use for certain, or None."""
    m = facts.get("memory")
    return m if m and m["alone"] else None


def _second_stick(facts):
    m = one_stick(facts)
    return " A second memory stick would likely help as well, since only 1 of %d slots is in use." % m["slots"] if m else ""


def _fans(mode, facts, laptop):
    if not (laptop or mode):
        return "let the fans run faster if the BIOS or a program has a setting for that"
    if facts.get("linux"):
        return "let the fans run faster if your laptop has a setting for that"
    if not mode:
        return "use the laptop's strongest fan mode"
    # Turbo has stronger fans, unless the user gave it or the mode in use a curve of their own (an older record doesn't say).
    # Where only Turbo lets the processor boost, it also makes far more heat.
    turbo = next((m for m in facts.get("ghelper") or () if m.get("n") == 1), None)
    if mode["base"] == 1 or not turbo or turbo.get("fans", True) or mode.get("fans", True) or (mode["boost"] == 0 and turbo["boost"]):
        return "set a steeper fan curve in G-Helper (Fans + Power)"
    return "choose Turbo in G-Helper for stronger fans"


def busy_cpu_threshold(facts):
    """Watts from which the processor likely takes power from the card, scaled to this laptop's GPU envelope."""
    top = (facts or {}).get("gpu_max_w")
    return max(20.0, min(55.0, round(0.27 * top))) if top else BUSY_CPU


TUNE = "A program that tunes the graphics card can raise its power limit, which also makes more heat."       # no power mode does that on a desktop PC
TUNED = "A program that tunes the graphics card has likely changed it, so look at the power limit there."


def _more_watts(ss, facts, mode, lim):
    """How to give the graphics card more power, without naming a mode that would change nothing."""
    if not (is_laptop(ss) or mode):
        return TUNED if normal_limit(facts, False) and low_limit(ss, facts, False) else TUNE
    if facts.get("linux"):
        from . import rules_linux
        return rules_linux.more_watts(ss, facts, lim)
    watts, boost, pc = med(ss, "cpu_w", 0) or 0, vals(ss, "boost"), "laptop" if is_laptop(ss) else "PC"
    busy_w = busy_cpu_threshold(facts)
    if not mode:
        max_w = facts.get("gpu_max_w") or 0
        if max_w and watts >= busy_w and boost and boost[-1] and 0.75 * max_w <= lim <= max_w - max(5, round(0.04 * max_w)):
            return ("The processor uses %.0f W, which may be taking power from the card's %.0f W envelope. "
                    "When a game fills the graphics card like this, try disabling processor boost or switching modes "
                    "in the laptop's own app, with the original charger. Switch it back on for games that wait for the processor." % (watts, max_w))
        return "Choose the fastest performance mode in the laptop's own app, with the original charger."
    allowed = mode["gpu_w"] or facts.get("gpu_max_w") or 0
    margin = max(5, round(0.04 * allowed)) if allowed else 5
    if watts >= busy_w and boost and boost[-1] and 0.75 * allowed <= lim <= allowed - margin:
        # On laptops with shared CPU+GPU budgets, CPU boost pulls watts off the card's allowed limit.
        cool = other_modes(ss, facts, lambda m: m["boost"] == 0 and (m["gpu_w"] or 0) >= lim + 5)
        return ("The processor uses %.0f W, and that comes off the card's share. When a game fills the graphics card like this, "
                "processor boost is better off: in G-Helper, set CPU Boost to Disabled under Fans + Power%s. "
                "Switch it back on for games that wait for the processor." % (
                    watts, ", or choose %s" % cool if cool else ""))
    if mode["gpu_w"] and mode["gpu_w"] >= lim + 5:
        return ("G-Helper's mode %s already allows %.0f W, so the %s itself is holding the card lower. Heat, a busy processor "
                "or a weak charger can cause this." % (mode["name"], mode["gpu_w"], pc))
    if mode["base"] == 1 and not mode["gpu_w"]:
        return ("G-Helper's mode %s leaves the card's limit to the %s, which now holds it at %.0f W. Heat, a busy processor "
                "or a weak charger can cause this." % (mode["name"], pc, lim))
    better = other_modes(ss, facts, lambda m: m["gpu_w"] >= lim + 5 if m["gpu_w"] else m["base"] == 1)
    return "In G-Helper, choose %s, with the original charger." % better if better else \
        "In G-Helper, raise GPU Power under Fans + Power, GPU, with the original charger."


def _closable(ss):
    """The programs that hold the most memory, without the parts of Windows that nobody can close."""
    return [r for r in top_apps(ss, "ram", 0.5e9, 12) if r[0].lower() not in SYSTEM][:3]


def _vram_apps(ss):
    rows = [r for r in top_apps(ss, "vram", 0.3e9) if r[0].lower() not in SYSTEM]
    return "Other apps also hold video memory: %s." % listing(rows, gb) if rows else ""


def _close_cpu(ss, facts):
    names = [n.lower() for n, _ in top_apps(ss, "cpu", 0.2)]
    if facts.get("linux"):
        from . import rules_linux
        return rules_linux.close_cpu(names)
    if names and names[0] in ("tiworker", "trustedinstaller", "mousocoreworker", "msmpeng"):       # the busiest one
        return "Windows is updating or scanning: let it finish, or play later. Close the other apps you don't need."
    if names and all(n in SYSTEM for n in names):
        return "This is Windows itself; restarting the PC often clears it."
    return "Close the ones you don't need before you play."


# ---------------------------------------------------------------- before the game

def precheck(ss, facts):
    """{level, title, items}: is the PC's performance free for a game right now?"""
    w = [s for s in ss[-PRECHECK:] if not s.get("game")]
    if len(w) < 5:
        return {"level": "wait", "title": "Measuring…", "items": [], "seconds": len(w)}
    items, laptop = [], is_laptop(w)

    def add(level, title, detail, advice=""):
        items.append({"level": level, "title": title, "detail": detail, "advice": advice})

    cpu = mean(vals(w, "cpu"))
    apps = listing(top_apps(w, "cpu", 0.15), pct_cpu(w))
    one = top_apps(w, "cpu", 0, 1)
    if cpu >= 10 or (one and one[0][1] >= 0.8):
        add("bad" if cpu >= 25 else "warn", "Processor already %.0f%% busy" % cpu,
            "Most of it: %s." % apps if apps else "Spread over many small programs.", _close_cpu(w, facts))
    else:
        add("ok", "Processor is free", "%.0f%% busy." % cpu)

    off = w[-1].get("eco") and not vals(w[-5:], "gpu")  # what was read before it was switched off says nothing now
    gpu = [] if off else vals(w, "gpu")
    if gpu:
        g, draws, lim = mean(gpu), med(w, "gpu_w"), med(w, "gpu_lim")
        # A card at rest runs so slowly that a large desktop alone looks like a lot. At a game's speed, that's hardly anything
        rests = bool(draws) and bool(lim) and draws < min(40, 0.25 * lim) and g < 50       # large cards rest at hardly more watts than small ones
        apps = listing(top_apps(w, "gpu", 1), lambda v: "%.0f%%" % v)
        if g >= 10 and not rests:
            linux = facts.get("linux")                  # nobody tells there which program it is
            add("bad" if g >= 30 else "warn", "Graphics card already %.0f%% busy" % g,
                ("Used by: %s." % apps if apps else "Which program it is can't be read on Linux yet." if linux else "No single app stands out.") +
                (" It draws %.0f W." % draws if draws is not None else ""),
                "If your game is already running, choose it under Programs. Else close programs that draw a lot, or pause video and animated wallpapers." if linux else
                "Close these, or pause video and animated wallpapers.")
        else:
            add("ok", "Graphics card is free", "%.0f%% busy, but it only draws %.0f of %.0f W." % (g, draws, lim) if g >= 10 else
                "%.0f%% busy%s." % (g, ", %.0f W" % draws if draws is not None else ""))
        used, total = med(w, "vram", 0), med(w, "vram_total", 0)
        if total:
            if used >= 0.25 * total or used >= 4e9:
                add("bad" if used >= 0.45 * total else "warn", "%s of video memory already taken" % gb(used),
                    "Leaves %s of %s for the game. %s" % (gb(max(0, total - used)), gb(total), _vram_apps(w)),
                    "Close browsers and other apps with large windows.")
            else:
                add("ok", "Video memory is free", "%s of %s in use." % (gb(used), gb(total)))
    unread = facts.get("linux") and not gpu and not w[-1].get("asleep")
    if unread:
        from . import rules_linux
        add("info", "Graphics card not checked", *rules_linux.unread(facts, "this check leaves it out"))

    free, ram = med(w, "ram_free"), w[-1]["ram_total"]
    if free < 0.25 * ram:
        add("bad" if free < 0.12 * ram else "warn", "Only %s of memory free" % gb(free),
            "Biggest: %s." % (listing(_closable(w), gb) or "many small programs"),
            "Many games want 8 to 12 GB. Close the biggest apps.")
    else:
        add("ok", "Memory is free", "%s of %s." % (gb(free), gb(ram)))

    if mean(vals(w, "disk")) >= 30:
        add("warn", "Drive %.0f%% busy" % mean(vals(w, "disk")), _movers(w, 2e6),
            "Let downloads, updates or copying finish first.")

    # Power and modes are judged from the last change on: what the user has just put right is no longer wrong.
    last, state = w[-1], lambda s: (s.get("mode"), s["ac"], s.get("eco"))
    old = next((i for i in range(len(w), 0, -1) if state(w[i - 1]) != state(last)), 0)
    now = w[old:]
    mode, slow = mode_now(now, facts), slow_mode(now, facts)
    told = lambda code: add(*[explain(code, now, facts)[k] for k in ("level", "title", "detail", "advice")])
    if off:
        told("gpu_off")
    if slow:
        told("slow_mode")
    elif mode:
        add("ok", "G-Helper is in %s" % mode["name"], "It allows the graphics card up to %.0f W." % mode["gpu_w"] if mode["gpu_w"] else "")
    if not slow and boost_off(now):
        told("boost_off")
    if not last["ac"]:
        add("bad", "Running on battery", "Games run far slower on battery.", "Plug in the %s charger." % ("laptop's own" if laptop else "original"))
    elif len(now) >= 5 and mean(vals(now, "batt_w")) <= -3:
        add("bad", "Charger too weak", "The battery drains although a charger is connected.",
            "Use the %soriginal charger rather than USB-C." % ("laptop's " if laptop else ""))
    if last["saver"] or (facts.get("power_mode") in SAVING and not slow):
        told("power_mode")
    if last["ac"] and low_limit(now, facts, laptop) and not slow:
        told("low_budget")
    if (med(w, "gpu_c") or 0) >= 70 or (med(w, "cpu_c") or 0) >= 85:
        heat = [(name, med(w, k)) for name, k in (("graphics card", "gpu_c"), ("processor sensor", "cpu_c")) if med(w, k)]
        text = ", ".join("%s %.0f °C" % h for h in heat)
        add("warn", "Already hot", "%s, before the game has started." % (text[0].upper() + text[1:]),
            "Let it cool for a few minutes and check the vents.")
    if cpu_slowed(w[-WINDOW:]):
        add("bad", "Processor is being slowed down", "%s reports throttling right now." % ("Linux" if facts.get("linux") else "Windows"),
            "Let the %s cool down first." % ("laptop" if laptop else "PC"))
    hz = facts.get("refresh")
    if hz and hz[2] < 0.9 * hz[3]:
        told("refresh")
    m = one_stick(facts)
    if m:
        add("info", "Only one memory slot in use", "All %.0f GB sit in 1 of %d slots, so the processor reaches its memory at about half the speed that two sticks allow. "
            "Games that wait for the processor lose frames that way." % (m["gb"], m["slots"]),
            "Add a second stick of the same size and speed, if your PC can be opened.")
    if facts.get("background_recording"):
        add("info", "Background recording is on", "Windows records your play all the time; this usually costs a few frames per second.",
            "Windows Settings > Gaming > Captures.")
    if facts.get("memory_integrity"):
        add("info", "Memory integrity is on", "This security feature costs a few percent in some games. Leaving it on is the safe choice.")

    order = {"bad": 0, "warn": 1, "info": 2, "ok": 3}
    items.sort(key=lambda i: order[i["level"]])
    bad, warn = (sum(i["level"] == x for i in items) for x in ("bad", "warn"))
    if bad:
        level, title = "bad", "Fix one thing before you play" if bad == 1 else "Fix %d things before you play" % bad
    elif warn:
        level, title = "warn", "Almost ready: %d thing%s to look at" % (warn, "" if warn == 1 else "s")
    else:
        level, title = "ok", "Ready to play, apart from the graphics card" if unread else "Ready to play"
    return {"level": level, "title": title, "items": items, "seconds": len(w)}


if sys.platform.startswith("linux"):                    # the programs that run there, which have other names
    from . import rules_linux
    KNOWN, SYSTEM = {**KNOWN, **rules_linux.KNOWN}, SYSTEM | rules_linux.SYSTEM
