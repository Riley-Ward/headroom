"""Follows the PC from "no game" to "playing" and back, and keeps each game's record."""
import contextlib
import gzip
import itertools
import json
import os
import re
import shutil
import threading
import time
import zlib
from collections import Counter, deque

from . import games, rules

QUIET = {"none", "away", "starting", "reading"}         # seconds that say nothing about the game
KEEP_APPS = dict(cpu=0.1, gpu=1, vram=3e8, ram=5e8, io=5e6)
GONE = 3                                                # seconds without the game before it counts as closed
SHORT = 60                                              # shorter plays are not worth a report
NEAR = 90                                               # seconds before the game that count as "before"
STILL = 300                                             # seconds a check holds for a game that restarts itself


def _steam(x):
    return {"steam": x["steam"]} if x.get("steam") else {}


def slim(s):
    """The sample without apps that hardly do anything."""
    apps = [a for a in s["apps"] if any(a[k] >= v for k, v in KEEP_APPS.items())]
    return dict(s, apps=apps)


def who(game):
    """What tells a game from others: its program, or on Linux Steam's number for it, as names of programs are cut short there."""
    return game.get("steam") or game.get("exe")


class Tracker:
    """Feed it samples; read `view` for what to show. Thread-safe for UI reads and discard updates.
    Without a folder it judges the same way, but records nothing."""

    def __init__(self, folder=None):
        self.folder = folder
        self._lock = threading.Lock()
        self.idle, self.recent = deque(maxlen=60), deque(maxlen=300)
        self.game = self.file = self.path = None
        self.base, self.started, self.played, self.missing, self.mode = {}, 0, 0, 0, None
        self.limits, self.pre, self.closed, self.wall, self.facts = [], None, None, 0, None
        self.checked = 0                                # when the check before the game was made
        self.last = None                                # the last game that closed, as `who` tells it
        self.finished = None                            # path of the newest finished record
        self.discard = None                             # process id of a "game" the user says is none
        self.last_active = None                         # last non-quiet verdict, kept visible while Alt-Tabbed
        self.problem = ""                               # why something could not be saved, for the window
        try:
            if folder:
                os.makedirs(folder, exist_ok=True)
        except OSError as e:                            # judging works without it
            self.problem = "Games can't be recorded in %s: %s" % (folder, e.strerror or e)
        self.view = {"mode": "pre", "check": rules.precheck([], {}), "sample": None, "facts": {}, "idle_recent": ()}

    def set_discard(self, pid):
        with self._lock:
            self.discard = pid

    def add(self, s, facts):
        with self._lock:
            return self._add_locked(s, facts)

    def _add_locked(self, s, facts):
        g = s["game"]
        if self.game and (not g or g["pid"] != self.game["pid"]):
            self.missing += 1
            if self.missing < GONE and not g:
                return self.view
            self._close_locked()
        if g and not self.game:
            self._open(s, facts)
        if not g:
            self.idle.append(s)
            idle_snap = tuple(self.idle)
            self.view = {"mode": "pre", "check": rules.precheck(list(idle_snap), facts), "sample": s,
                         "facts": facts, "idle_recent": idle_snap}
            return self.view
        self.missing = 0
        if s.get("mode") != self.mode:                  # another G-Helper mode has other limits: learn them anew
            self.mode, self.limits = s.get("mode"), []
            self.base.pop("gpu_lim", None)
        # time is counted from the readings themselves: sleep and a changed clock are not play
        self.wall = s["t"]
        self.played += s["dt"]
        played = self.played
        s = dict(s, t=round(self.started + played, 2))
        self.recent.append(s)
        if played <= 60:
            self.base["shared"] = min(self.base.get("shared", g["shared"]), g["shared"])
        if (s["gpu"] or 0) >= 85 and s["gpu_lim"] and len(self.limits) < 60:
            self.limits.append(s["gpu_lim"])
            if len(self.limits) == 60:                  # what the laptop allowed when the game was fresh
                self.base["gpu_lim"] = sorted(self.limits)[30]
        ss = list(self.recent)
        code, conf = rules.limiter(ss, facts, self.base, soon=True)
        if played < rules.SETTLE and code not in ("away", "wrong_gpu", "battery"):
            code, conf = "starting", "low"
        also = [] if code in QUIET else rules.contributors(ss, facts, self.base, code)
        s = dict(s, code=code, conf=conf, also=also)
        self.recent[-1] = s
        w = seen = rules.latest(ss)
        if code == "cap":
            seen = ss[-rules.REST:] if rules.resting(ss[-rules.REST:], facts) else \
                ss[-rules.CAP_WINDOW if rules.find_cap(ss, facts) or rules.hitched_cap(ss, facts) else -rules.EDGE_WINDOW:]
            seen = rules.in_front(seen, len(seen))      # a cap can show soon after the game came back, and not as it was before
        main = rules.explain(code, seen, facts, self.base, w)
        also_ex = [rules.explain(c, w, facts, self.base) for c in also]
        if code not in QUIET:
            self.last_active = {"code": code, "conf": conf, "main": main, "also": also_ex, "recent": list(w)}
        self.view = {"mode": "game", "sample": s, "facts": facts, "played": played, "code": code, "conf": conf,
                     "main": main, "also": also_ex, "recent": list(self.recent), "pre": self.pre,
                     "last_active": self.last_active}
        if facts != self.facts:                         # settings can change during a game
            self.facts = facts
            self._write({"facts": facts})
        self._write(slim(s))
        return self.view

    def _write(self, d):
        """One line of the record. A full disk ends the record, not the judging."""
        if not self.file:
            return
        try:
            self.file.write(json.dumps(d, separators=(",", ":")) + "\n")
        except OSError as e:
            self.problem = "This game can't be recorded any further: %s" % (e.strerror or e)
            self._shut()

    def _shut(self):
        f, self.file = self.file, None
        try:
            if f:
                f.close()
        except OSError:
            pass                                        # what could not be written is lost, the rest is on the disk

    def _open(self, s, facts):
        self.game, self.started, self.played = s["game"], s["t"], -s["dt"]
        self.base, self.limits, self.missing, self.last_active = {}, [], 0, None
        self.recent.clear()
        # Only what was measured shortly before the game appeared counts as "before", and nothing from
        # when the game was already running but not recognised yet: it would be blamed for itself.
        mine = games.stem(self.game["exe"])
        before = [x for x in self.idle if s["t"] - x["t"] < NEAR and not x.get("starting") and not any(a["name"] == mine for a in x["apps"])]
        if len(before) >= 5:
            self.pre, self.checked = rules.precheck(before, facts), s["t"]
        elif self.last != who(self.game) or self.closed is None or not 0 <= s["t"] - self.closed < NEAR \
                or not 0 <= s["t"] - self.checked < STILL:
            self.pre = None                             # else the game restarted itself: the last check still holds
        self.idle.clear()
        self.problem, self.facts = "", facts
        if not self.folder:
            return
        stamp = time.strftime("%Y-%m-%d_%H%M%S", time.localtime(self.started))
        stem = first = os.path.join(self.folder, "%s_%s" % (stamp, in_a_name(self.game["name"])))
        n = 1
        while any(os.path.exists(stem + ext) for ext in (".jsonl", ".jsonl.gz", ".json", ".html")):       # the clock can show the same second twice
            n += 1
            stem = "%s_%d" % (first, n)
        self.path = stem + ".jsonl"
        try:
            os.makedirs(self.folder, exist_ok=True)
            self.file = open(self.path, "w", encoding="utf-8", buffering=1)
        except OSError as e:
            self.file = None
            self.problem = "This game can't be recorded: %s" % (e.strerror or e)
        self._write({"head": 1, "game": self.game["name"], "exe": self.game["exe"], "start": self.started,
                     "facts": facts, "pre": self.pre, **_steam(self.game)})

    def close(self):
        """Ends the record of the current game, if there is one."""
        with self._lock:
            return self._close_locked()

    def _close_locked(self):
        if not self.game:
            return None
        self._shut()
        path, game, self.game, self.missing, self.last_active = self.path, self.game, None, 0, None
        self.closed, self.last = self.wall, who(game)
        self.recent.clear()
        try:
            if game["pid"] == self.discard:
                self.closed = self.discard = None
                if path:
                    os.remove(path)
            elif path:
                self.finished = finish(path) or self.finished
        except FileNotFoundError:
            pass                                        # never written, or removed by the user
        except OSError as e:
            self.problem = "The report could not be saved (%s). Headroom tries again at its next start." % (e.strerror or e)
        return self.finished


# ---------------------------------------------------------------- records on disk

def load(path):
    """(head, samples); a line cut off by a crash is skipped. Each sample carries the settings of its time."""
    op = gzip.open if path.endswith(".gz") else open
    head, facts, ss, seen = None, {}, [], {}
    same = lambda f: seen.setdefault(json.dumps(f, sort_keys=True), f)      # settings that come back count together
    with op(path, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                d = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(d, dict):
                continue
            if "head" in d:
                head, facts = d, same(d["facts"])
            elif "facts" in d:
                facts = same(d["facts"])
            else:
                ss.append(dict(d, facts=facts))
    return head, ss


# what a broken file can cause
DAMAGED = OSError, EOFError, zlib.error, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, RecursionError


def finish(path):
    """Turns a plain record into summary, report and compressed data. None if it was too short to keep, or its first line is damaged."""
    from . import report
    head, ss = load(path)
    if not ss or played(ss) < SHORT:
        os.remove(path)
        return None
    if not head:                                        # no report without the game's name and settings, but its seconds aren't ours to delete
        return None
    stem = path[:-len(".jsonl")]
    summary = summarize(head, ss)
    page = report.html(summary, ss, last_time(os.path.dirname(path), summary))
    with open(stem + ".html", "w", encoding="utf-8", errors="replace") as f:       # Windows allows half a character in a name
        f.write(page)
    with gzip.open(stem + ".jsonl.gz", "wb") as z, open(path, "rb") as f:       # as it is: what a crash left at its end may be no text
        shutil.copyfileobj(f, z)
    with open(stem + ".json", "w", encoding="utf-8") as f:
        json.dump(summary, f)
    os.remove(path)
    return stem + ".html"


def current(s):
    """Path of a finished game's report; made anew from its record first if an older Headroom wrote it."""
    from . import report
    path = s["report"]
    try:
        with open(path, encoding="utf-8") as f:
            if report.MARK in f.read(600):
                return path
    except (OSError, UnicodeDecodeError):               # the second: it's damaged
        pass
    stem = os.path.splitext(path)[0]
    try:
        head, ss = load(stem + ".jsonl.gz")
        if not ss:
            raise ValueError("no samples")
        new = summarize(head, ss)
        # each is complete before it takes the old one's place; the report last, as it says that all is done
        for name, text in ((stem + ".json", json.dumps(new)), (path, report.html(new, ss, last_time(os.path.dirname(path), new)))):
            with open(name + ".new", "w", encoding="utf-8", errors="replace") as f:
                f.write(text)
            os.replace(name + ".new", name)
    except DAMAGED:
        for name in (stem + ".json.new", path + ".new"):
            with contextlib.suppress(OSError):
                os.remove(name)                         # the old report is still better than none
    return path


def in_a_name(game, most=40):
    """What a game is called within the name of a file."""
    return (re.sub(r"[^\w\- ]+", "", game).strip()[:most] or "game").replace(" ", "-")


def played(ss):
    return sum(s["dt"] for s in ss)


def recover(folder):
    """Finishes records left open by a crash or a power cut."""
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith(".jsonl"):
            try:
                finish(os.path.join(folder, name))
            except DAMAGED:
                pass                                    # damaged beyond use; it stays where it is


NEEDED = {"game", "start", "seconds", "judged", "limits", "also", "facts", "fps"}      # what the list of reports and a comparison read


def _fits(x):
    """Whether all that the list of reports and a comparison read is there and of the right kind. It always is, unless the file is damaged or somebody has changed it."""
    number = lambda v: isinstance(v, (int, float))
    found = lambda v: isinstance(v, list) and all(isinstance(i, dict) and {"code", "level", "title", "share"} <= i.keys() for i in v)
    return isinstance(x, dict) and NEEDED <= x.keys() and isinstance(x["game"], str) and isinstance(x["facts"], dict) and found(x["limits"]) and found(x["also"]) \
        and all(number(x[k]) for k in ("start", "seconds", "judged")) and all(x.get(k) is None or number(x[k]) for k in ("fps", "fps_low", "gpu_c", "cpu_c", "gpu_w", "cpu_w"))


_known = {}                                             # path of a summary: (its file's stamp, the summary)


def sessions(folder):
    """Summaries of the finished games, newest first. Only files that are new or changed are read again."""
    out = []
    for name in sorted(os.listdir(folder), reverse=True) if os.path.isdir(folder) else []:
        if name.endswith(".json"):
            path = os.path.join(folder, name)
            try:
                st = os.stat(path)
                stamp = st.st_mtime_ns, st.st_size, st.st_ino       # a file replaced within one tick differs by the last
                was, x = _known.get(path, (None, None))             # the window and the end of a game both come here
                if was != stamp:
                    with open(path, encoding="utf-8") as f:
                        x = json.load(f)
                    if not _fits(x):
                        raise ValueError("not a summary")
                    _known[path] = stamp, x
            except (OSError, ValueError, RecursionError):
                _known.pop(path, None)
                continue
            out.append(dict(x, report=path[:-5] + ".html"))
    return out


GENERIC = {"game", "java", "javaw", "client", "launcher", "main", "app", "application", "player", "start", "nw",
           "gamethread", "main thread", "mainthread", "main_thread", "renderthread"}                # names that say nothing of the game


def _passed_over(error):
    """An earlier game can't be compared. That must not cost the new one its report. The tests watch this, so that no mistake hides here."""


def last_time(folder, s):
    """The part of a report that compares the game `s` with the last time it was played; "" if there is nothing to compare."""
    from . import since
    if not s["fps_range"] or s["game"].lower() in GENERIC and not s.get("steam"):
        return ""
    # Steam's number is enough, as the name that goes with it can change, or be unreadable once
    same = lambda x: x.get("steam") == s["steam"] if s.get("steam") else (x["game"], who(x)) == (s["game"], who(s))
    before = lambda x: same(x) and isinstance(x["start"], (int, float)) and x["start"] < s["start"]
    for x in sorted(filter(before, sessions(folder)), key=lambda x: -x["start"]):       # the files are named by the clock on the wall, which can be set back
        try:
            x = _with_range(x)
            if x["fps_range"] and before(x):            # else it was too short, or in a window: look further back
                return since.html(x, s)
        except Exception as e:
            _passed_over(e)
    return ""


def _with_range(x):
    """The summary `x`, made anew from its record if a Headroom before 0.1.3 wrote it. Kept, so that it's done only once."""
    if "play" in x:
        return x
    stem = os.path.splitext(x["report"])[0]
    try:
        head, ss = load(stem + ".jsonl.gz")
        if not ss:
            raise ValueError("no samples")
        new = summarize(head, ss)
    except DAMAGED as e:
        new = dict(x, play=0, fps_range=None)
        if isinstance(e, OSError) and not isinstance(e, gzip.BadGzipFile):
            return new                                  # perhaps only in use by another program: try again next time
    was = _known.get(stem + ".json")
    if was:
        _known[stem + ".json"] = was[0], new
    return new


def summarize(head, ss):
    """The whole game in a few numbers and findings."""
    judged = [s for s in ss if s["code"] not in QUIET]

    def facts(part):                                    # the settings that were in force for most of it
        ids = Counter(id(s["facts"]) for s in part)
        return next((s["facts"] for s in reversed(part) if ids[id(s["facts"])] == max(ids.values())), head["facts"])

    time_on = Counter(s["code"] for s in judged)
    def base(part):                                     # the highest limit in the same G-Helper modes
        modes = {s.get("mode") for s in part}
        return {"gpu_lim": max(rules.vals([s for s in judged if s.get("mode") in modes], "gpu_lim"), default=0),
                "shared": min(rules.vals(ss[:60], "shared", True), default=0)}
    total = len(judged) or 1
    def main_mode_part(part):
        modes = Counter(s.get("mode") for s in part)
        if len(modes) <= 1:
            return part
        top_mode = modes.most_common(1)[0][0]
        return [s for s in part if s.get("mode") == top_mode]

    limits = []
    for code, n in time_on.most_common():
        part = [s for s in judged if s["code"] == code]
        # explain using the dominant mode so gpu_w and gpu_lim stay consistent across mode switches
        fit = main_mode_part(part)
        x = rules.explain(code, fit, facts(fit), base(fit))
        if sum(s["conf"] == "medium" for s in part) > n / 2:
            x["title"] += " (probably)"
        x["share"], x["room"] = n / total, rules.room(fit)      # the same seconds as in the text
        limits.append(x)
    also, free = [], [s for s in judged if s["code"] != "cap"]
    # A game far above what the screen can show loses nothing that could be seen. It may have been at a cap before
    needless = rules.SPEED if free and rules.plenty(free, facts(free)) else ()
    for code, n in Counter(c for s in judged for c in s["also"] if c not in needless).most_common():
        if n >= max(10, 0.05 * total):
            part = [s for s in judged if code in s["also"]]
            fit = main_mode_part(part)
            x = rules.explain(code, fit, facts(fit), base(fit))
            x["share"], x["room"] = n / total, rules.room(fit)
            also.append(x)
    rank = {"bad": 0, "warn": 1, "info": 2, "ok": 3}
    also.sort(key=lambda x: (rank[x["level"]], -x["share"]))

    def judge(run):                                     # a drop's own cause; a cap shows only over 15 real seconds
        f, b = facts(run), base(run)
        v = [x for x in rules.vals(run, "fps", True) if x > 0]
        slower = bool(v) and min(v) < 0.75 * rules.median(v)            # coming from a menu is faster than the menu, not slower
        if rules.resting(run, f, 0.8 if slower else 0.6):
            return "cap"
        if len(run) >= 15:                              # before that, a recorded "cap" still tells of the time before the drop
            return "cap" if sum(s["code"] == "cap" for s in run) > len(run) / 2 else rules.limiter(run[-20:], f, b)[0]
        busy = (rules.med(run, "gpu") or 0) >= 80 or rules.med(run, "thread", 0, True) >= 0.8
        if len(run) >= 5 and not busy:                  # a short cutscene: only a flat, well-known rate with room to spare
            long = (run * 3)[:15]
            cap = rules.find_cap(long, f)
            if cap and cap[2] and rules.limiter(long, f, b) == ("cap", "high"):
                return "cap"
        return rules.limiter((run * 5)[:10], f, b)[0]   # too few for a cap to be seen in them

    drops, menus = dips(judged, judge, lambda part: rules.resting(part, facts(part)))
    play = [s for s in judged if id(s) not in menus]
    fps = sorted(rules.vals(play, "fps", True))
    boost, ac = rules.vals(play, "boost"), rules.vals(play, "ac")
    return {
        "game": head["game"], "exe": head["exe"], **_steam(head), "start": head["start"], "seconds": played(ss),
        "judged": len(judged), "facts": facts(ss), "pre": head["pre"], "limits": limits, "also": also,
        "fps": rules.median(fps) if fps else None, "fps_low": fps[int(0.05 * len(fps))] if fps else None,
        "gpu_c": max(rules.vals(judged, "gpu_c"), default=None), "cpu_c": max(rules.vals(judged, "cpu_c"), default=None),
        "gpu_w": rules.med(play, "gpu_w"), "cpu_w": rules.med(play, "cpu_w"), "gpu": rules.med(play, "gpu"),
        "usual": {k: rules.med(play, k) for k in ("gpu", "gpu_w", "gpu_lim", "gpu_c", "cpu_c", "cpu_w", "cpu")},
        "dips": drops, "modes": by_mode(play),
        "play": len(play), "capped": sum(s["code"] == "cap" for s in play) / (len(play) or 1),
        "fps_range": moved(play), "cpu_top": rules.med(play, "cpu_top"),
        "boost": sum(map(bool, boost)) / len(boost) if boost else None,         # for what share of the game it was on
        "battery": 1 - sum(map(bool, ac)) / len(ac) if ac else None, "laptop": rules.is_laptop(ss),
    }


def moved(ss):
    """[low, high] that the frame rate moved between: medians of whole minutes, without the outermost tenth. None under five minutes."""
    fps = rules.vals(ss, "fps", True)
    minutes = sorted(rules.median(fps[i:i + 60]) for i in range(0, len(fps) - 59, 60))
    if len(minutes) < 5:
        return None
    cut, usual = len(minutes) // 10, rules.median(fps)
    if not cut and len(minutes) >= 7:                   # too few to leave out a tenth, but one minute far off all others says little
        for odd, near, rest in ((minutes[0], minutes[1], minutes[1:]), (minutes[-1], minutes[-2], minutes[:-1])):
            if abs(odd - near) > 2 * (rest[-1] - rest[0]):
                minutes = rest
                break
    return [min(minutes[cut], usual), max(minutes[-1 - cut], usual)]


def with_boost(ss):
    """[(sample, whether processor boost was on)]. Where that couldn't be read, it was as before in the same G-Helper mode, or as it turns out to be.
    None if it's never known."""
    known = lambda s: s.get("boost") is not None
    last = {s.get("mode"): bool(s["boost"]) for s in reversed(ss) if known(s)}
    out = []
    for s in ss:
        if known(s):
            last[s.get("mode")] = bool(s["boost"])
        out.append((s, last.get(s.get("mode"))))
    return out


def by_mode(ss):
    """What the game did in each G-Helper mode, in the order of use; empty without G-Helper.
    A mode in which the user switched processor boost on or off counts as two. All of a mode's numbers are of the same seconds."""
    parts, ss = {}, with_boost(ss)
    many = Counter((s.get("mode"), on) for s, on in ss)                     # a few seconds are only the change itself
    both = {m for m, _ in many if min(many[m, True], many[m, False]) >= 10}
    for s, on in ss:
        if s.get("mode"):
            name = s["mode"] + (", boost %s" % ("on" if on else "off") if s["mode"] in both else "")
            parts.setdefault(name, []).append(s)        # its own name stays with it as well: see `since`
    out = []
    for name, p in parts.items():
        fps, codes = sorted(rules.vals(p, "fps", True)), Counter(s["code"] for s in p).most_common()
        out.append({"name": name, "mode": p[0]["mode"], "seconds": len(p), "code": codes[0][0], "codes": codes,
                    "fps": rules.median(fps) if fps else None, "fps_low": fps[int(0.05 * len(fps))] if fps else None,
                    **{k: rules.med(p, k) for k in ("cpu", "gpu", "gpu_mhz", "gpu_w", "gpu_lim", "cpu_w", "cpu_top")},
                    "cpu_c": max(rules.vals(p, "cpu_c"), default=None), "gpu_c_max": max(rules.vals(p, "gpu_c"), default=None)})
    return out


def dips(ss, judge, calm):
    """(up to five moments when the frame rate fell well below its usual level, and what was going on;
    ids of the samples in menus and other capped stretches, which are no drops).

    `judge` names the limit for a few samples. The recorded verdict looks back over ten seconds, so
    during a short drop it still tells of the time before. `calm` says if they look like a menu.
    """
    near, step = 300, 10                                # five minutes each way, or a long drop becomes the usual
    rest = {id(s) for i in range(0, len(ss), 5) if calm(ss[i:i + 5]) for s in ss[i:i + 5]}
    others = (list(part) for still, part in itertools.groupby(ss, lambda s: id(s) in rest) if not still)
    lasting = {id(s) for part in others if len(part) >= 30 for s in part}       # a loading screen without a cap is over sooner
    out, run, menus, gap = [], [], set(), False
    level = []
    for i in range(0, len(ss), step):
        part = ss[max(0, i - near):i + near]
        around, busy = rules.vals(part, "fps", True), rules.vals([s for s in part if id(s) in lasting], "fps", True)
        usual = rules.median(around) if len(around) >= 20 else None
        if usual and len(busy) >= len(around) / 4:          # else the calm part is the game itself
            usual = max(usual, rules.median(busy))              # long menus would hide the drops. A calm game's busy scenes don't lower it
        level.append(usual)

    def cut(code):
        """Takes a menu right before or after the drop off it. A loading screen comes after a menu, or between two, so what is hidden with one stays so.
        But if the game was clearly slow for a while before the menu opened, that was while playing."""
        nonlocal first
        still = rules.med([s for s in run if id(s) in rest], "fps", None, True)
        if not still:
            return code
        like = [abs(s["game"]["fps"] - still) <= max(1.5, 0.025 * still) for s in run]
        a = like.index(True) if True in like else len(run)
        if code == "cap":
            keep = (0, a) if a >= 5 and rules.med(run[:a], "fps", 0, True) < 0.75 * still else None
        else:
            keep = (like.index(False), len(run) - like[::-1].index(False)) if False in like else None
        if not keep:
            return "cap"
        if keep == (0, len(run)):
            return code
        menus.update(map(id, run[:keep[0]] + run[keep[1]:]))
        run[:] = run[keep[0]:keep[1]]
        first += keep[0]
        return judge(run) if len(run) >= 2 else "cap"

    def flush():
        if len(run) >= 2:
            code = cut(judge(run))
            low = min(run, key=lambda s: s["game"]["fps"])
            apps = [a for a in low["apps"] if a["cpu"] >= 1.0]
            before = ss[max(0, first - 60):first]
            if code == "cap":
                menus.update(map(id, run))
            else:                                       # what was there before the drop as well doesn't explain it
                old = {c for c, n in Counter(c for s in before for c in s["also"]).items() if n >= len(before) / 2}
                out.append({"t": run[0]["t"], "end": run[-1]["t"], "low": low["t"], "seconds": len(run), "fps": low["game"]["fps"],
                            "usual": usual, "code": code, "also": [c for c in low["also"] if c != code and c not in old],
                            "app": max(apps, key=lambda a: a["cpu"])["name"] if apps else None})
        run.clear()

    usual = first = 0
    for i, s in enumerate(ss):
        f, usual_now = s["game"]["fps"], level[i // step]
        if f is not None and usual_now and usual_now >= 25 and f < 0.6 * usual_now:
            if not run:
                usual, first = usual_now, i
            run.append(s)
            gap = False
        elif run and not gap:
            gap = True                                  # one good second doesn't end a drop
        else:
            flush()
    flush()
    out.sort(key=lambda d: d["fps"] / d["usual"])
    return sorted(out[:5], key=lambda d: d["t"]), menus
