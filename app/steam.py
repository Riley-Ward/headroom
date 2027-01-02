"""Finds the running game on Linux: one from Steam by itself, and any other once the user has said which program it is.

Steam starts each game through a small program of its own, `reaper SteamLaunch AppId=1245620 -- ...`, and everything that the
game starts stays below it. So only that program's command line is read, and nothing of the game but what `linux.processes` tells.
The game's name comes from Steam's library: the kernel cuts names off after 15 letters, and many games call themselves "GameThread".
"""
import os
import re

from . import games, linux

# What starts a game or runs beside it. The kernel's names have 15 letters at most.
TOOLS = {
    "reaper", "steam-launch-wr", "srt-bwrap", "pv-bwrap", "bwrap", "pv-adverb", "pressure-vessel", "steam-runtime-l", "steam-runtime-s",
    "sh", "bash", "env", "python3", "python", "proton", "umu-run", "gamescope", "gamescope-wl", "gamescopereaper", "gamemoderun", "mangohud", "mangoapp",
    "game-performanc", "wine", "wine64", "wine-preloader", "wine64-preloade", "wineserver", "wineserver64", "wineboot.exe", "winedevice.exe",
    "services.exe", "plugplay.exe", "svchost.exe", "explorer.exe", "rpcss.exe", "tabtip.exe", "conhost.exe", "start.exe", "cmd.exe", "winemenubuilder",
    "xalia.exe", "steam.exe", "iscriptevaluato", "gameoverlayui", "steamwebhelper", "fossilize_repla", "lutris-wrapper", "lutris-wrapper:", "legendary", "gogdl", "nile",
}
# What Wine runs for all Windows programs together. It's below Steam's `reaper` as well, but with other launchers it can be anywhere.
WINE = {"wineserver", "wineserver64", "wineboot.exe", "winedevice.exe", "services.exe", "plugplay.exe", "svchost.exe", "explorer.exe", "rpcss.exe", "tabtip.exe",
        "conhost.exe", "winemenubuilder", "xalia.exe"}
NOT_GAMES = {"250820"}                                  # SteamVR
LETTERS = 15                                            # of a program's name; the kernel tells no more
KNOWN = TOOLS | {x[:LETTERS] for n in games.NOT_GAMES for x in (n, n + ".exe")}
# What launchers' browsers, stores' services and installers are called
MORE = re.compile(r"webengine|webcore|cefsub|cefsharp|dotnetfx|rockstar(error|service)|eabackground", re.I)
# The words of games.HELPER, when the end of a name is cut off within them
CUT = re.compile(r"(launc?h?e?|handle?|helpe|repor|install?e?|updat|overla?|bootst?r?a?|webvie?)$", re.I)
ROOTS = (".local/share/Steam", ".steam/steam", ".var/app/com.valvesoftware.Steam/.local/share/Steam", "snap/steam/common/.local/share/Steam")
_TEXT = r'"((?:[^"\\]|\\.)*)"'


def _value(said, key):
    return [re.sub(r"\\(.)", r"\1", x) for x in re.findall(r'"%s"\s+%s' % (key, _TEXT), said or "", re.I)]


def beside(name):
    """Does this program only start a game, or run beside one?"""
    return name.lower() in KNOWN or any(x.search(name) for x in (games.HELPER, MORE)) or len(name) == LETTERS and bool(CUT.search(name))


def app_id(pid):
    """The number of the game that this `reaper` has started, or None if it isn't Steam's."""
    args = (linux.files.read("/proc/%d/cmdline" % pid, 4096) or "").split("\0")
    own = args[:args.index("--")] if "--" in args else args
    number = next((a[6:] for a in own if a.startswith("AppId=")), "")
    return number if "SteamLaunch" in own and re.fullmatch(r"[0-9]{1,20}", number) else None


def app_name(number):
    """The game's name as Steam's library has it, or "". Games from elsewhere that were added to Steam aren't in there."""
    home, libraries = os.path.expanduser("~"), []
    for root in ROOTS:
        root = home + "/" + root
        for d in [root] + _value(linux.files.read(root + "/steamapps/libraryfolders.vdf"), "path"):
            if d not in libraries:
                libraries.append(d)
    for d in libraries:
        name = _value(linux.files.read("%s/steamapps/appmanifest_%s.acf" % (d, number)), "name")
        if name:
            return linux._tidy(re.sub("[\u00ae\u2122]", "", name[0]), 200)
    return ""


def choosable(name):
    """Can the user say that this program is a game? With one that starts others, everything it ever starts would be the game."""
    return not {name.lower(), name.lower() + ".exe"} & TOOLS


def word(name):
    """A program's or a game's name, as the user's corrections have it."""
    return games.stem(name).lower()


class Finder:
    """As games.Finder: picks the game out of the running programs, and stays with it until it closes or another one has been in front for a while."""
    REAL = 100e6                                        # bytes; what uses less is still starting, or a small game after SMALL seconds
    SMALL, HOLD = 30, 8                                 # seconds; HOLD: before another program takes over, as after a launcher
    STARTS = 120                                        # seconds in which a program from Steam may still become a game

    def __init__(self, never=(), always=()):
        self.apps = {}                                  # (pid, created) of a `reaper`: [number, name, when it was last new or the game]
        self.since = {}                                 # (pid, created) of what may be a game: when it was first seen
        self.current = self.larger = self.rival = None  # (pid, created) of the game; (that of a larger program, since when); (what should be the game, since when)
        self.family, self.name = set(), ""              # the game's processes, with all that it has started
        self.number = None                              # Steam's own for the game: unlike the program's name, it's always the same
        self.starting, self.denied = False, {}          # denied: {a running program: what the user has said is no game, and it belongs to}
        self.done = None
        self.configure(never, always)

    def configure(self, never, always, wanted=None):
        """The user's corrections, and what was just chosen. The window's thread calls this, so it's a single step."""
        self.said = frozenset(map(word, never)), frozenset(map(word, always)), wanted and word(wanted)

    def end(self, p):
        self.current, self.family = None, set()

    def same(self, p, q):
        return p.pid == q.pid or p.pid in self.family and q.pid in self.family

    def title(self, p):
        return self.name or games.stem(p.name)

    def on_wine(self, procs):
        """Is the game a Windows program, shown on the desktop itself? Gamescope has an X server of its own, and the game's window is there."""
        return any(pid in procs and procs[pid].name.lower() in WINE for pid in self.family) and not any(p.name.startswith("gamescope") for p in procs.values())

    def running(self):
        """Has Steam started a game that isn't recognized yet, or one that is just closing?"""
        return self.starting

    def _games(self, procs, never, always, now):
        """[(which one, {pid: program that may be the game}, {pid: all that belongs to it}, Steam's number, its name)]"""
        key = lambda p: (p.pid, p.created)
        reapers = {key(p): p for p in procs.values() if p.name == "reaper"}
        self.apps = {k: self.apps.get(k) or [app_id(p.pid), None, now] for k, p in reapers.items()}
        chosen = [p for p in procs.values() if word(p.name) in always] if always else []
        below, out, steams, denied, self.starting = {}, [], set(), {}, False
        if chosen or any(app[0] for app in self.apps.values()):
            for p in procs.values():
                below.setdefault(p.parent, []).append(p)

        def tree(p):
            family, more = {p.pid: p}, [p]
            while more:
                new = [q for q in below.get(more.pop().pid, ()) if q.pid not in family]
                family.update((q.pid, q) for q in new)
                more += new
            return family

        for k, p in reapers.items():
            app = self.apps[k]
            if not app[0]:
                continue
            if app[1] is None:
                app[1] = app_name(app[0])
            family, game = tree(p), app[0] not in NOT_GAMES
            steams.update(family)
            may = {q.pid: q for q in family.values() if game and not beside(q.name)}
            names = [word(app[1])] if app[1] else [word(q.name) for q in may.values()]
            no = next((n for n in names if n in never), None)
            if no:
                denied.update((word(q.name), no) for q in family.values() if q.name.lower() not in TOOLS)
                continue
            self.starting = self.starting or game and now - app[2] < self.STARTS
            may.update((q.pid, q) for q in family.values() if word(q.name) in always)
            out.append((k, may, family, app[0], app[1]))
        self.denied = denied

        seen = set(steams)
        for p in sorted(chosen, key=lambda p: -p.private):
            if p.pid in seen:
                continue
            top, way = p, {p.pid}                       # up through what only starts it, to have what runs beside it as well
            while True:
                q = procs.get(top.parent)
                if not q or q.pid < 2 or q.pid in way or q.typed or q.name != p.name and q.name.lower() not in TOOLS:       # a terminal's shell starts all sorts of things
                    break
                top = q
                way.add(q.pid)
            family = {pid: q for pid, q in tree(top).items() if pid not in seen}
            family.update((q.pid, q) for q in procs.values() if q.name.lower() in WINE and q.pid not in seen)
            seen.update(family)
            out.append((key(top), {q.pid: q for q in family.values() if word(q.name) in always}, family, None, ""))
        return out

    def find(self, procs, load, vram, fg_pid, fg_covers, now, memory=None):
        """The game's Proc, or None. What each program uses of the graphics card isn't known here, and which one is in front (`fg_pid`) not always."""
        key, said = lambda p: (p.pid, p.created), self.said
        never, always, wanted = said
        if said is self.done:
            wanted = None                               # it was found; from now on it's a game like any other
        found, since = [], {}
        for which, may, family, number, name in self._games(procs, never, always, now):
            asked = bool(wanted) and (wanted == word(name) or any(word(q.name) == wanted for q in may.values()))
            ready = []
            for q in may.values():
                since[key(q)] = self.since.get(key(q), now)
                if asked or q.private >= self.REAL or now - since[key(q)] >= self.SMALL or key(q) == self.current:
                    ready.append(q)
            if ready:
                found.append((which, ready, family, number, name, asked))
        self.since = since
        if not found:
            self.current = self.larger = self.rival = None
            self.family, self.name, self.number = set(), "", None
            return None

        # Which game: the one just chosen, else the one so far, until another has been in front instead for a while
        size = lambda g: max(q.private for q in g[1])
        kept = next((g for g in found if any(key(q) == self.current for q in g[1])), None)
        ahead = next((g for g in found if fg_pid in g[2]), None)
        largest = max(found, key=size)
        best = next((g for g in found if g[5]), None)
        if best:
            self.done, self.rival = said, None
        elif not kept:
            best, self.rival = ahead or largest, None
        else:                                           # with nothing known to be in front, a much larger program counts as the next game
            other = ahead or (largest if not fg_pid and size(largest) >= 2 * size(kept) else kept)
            if not self.rival or self.rival[0] != other[0]:
                self.rival = other[0], now
            best = other if now - self.rival[1] >= self.HOLD else kept

        # Which of its programs: a launcher makes way for the game that it has started
        which, ready, self.family, self.number, self.name = best[0], best[1], set(best[2]), best[3], best[4]
        rank = lambda q: (word(q.name) in always, q.private)                # the user's word counts more than the size
        p, old = max(ready, key=rank), next((q for q in ready if key(q) == self.current), None)
        if old and rank(p)[0] == rank(old)[0] and p.private < 2 * old.private and p.pid != fg_pid:
            p = old
        if not old or p is old:
            self.larger = None
        else:
            if not self.larger or self.larger[0] != key(p):
                self.larger = key(p), now
            if now - self.larger[1] < self.HOLD:
                p = old
        if which in self.apps:
            self.apps[which][2] = now
        self.current = key(p)
        return p
