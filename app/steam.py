"""Finds the running Steam game on Linux.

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
    "services.exe", "plugplay.exe", "svchost.exe", "explorer.exe", "rpcss.exe", "tabtip.exe", "conhost.exe", "start.exe", "cmd.exe", "winemenubuilde",
    "xalia.exe", "steam.exe", "iscriptevaluato", "gameoverlayui", "steamwebhelper", "fossilize_repla",
}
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
            return re.sub("[\u00ae\u2122]", "", name[0]).strip()
    return ""


class Finder:
    """As games.Finder: picks the game out of the running programs, and stays with it."""
    REAL = 100e6                                        # bytes; what uses less is still starting, or a small game after SMALL seconds
    SMALL, HOLD = 30, 8                                 # seconds; HOLD: before a much larger program below the same `reaper` takes over, as after a launcher

    def __init__(self):
        self.apps = {}                                  # (pid, created) of a `reaper`: [number, name or None if it wasn't looked up]
        self.since = {}                                 # (pid, created) of what may be a game: when it was first seen
        self.current = self.larger = None               # (pid, created) of the game; (that of a larger program, since when)
        self.family, self.name = set(), ""              # the game's processes, with all that it has started
        self.number = None                              # Steam's own for the game: unlike the program's name, it's always the same

    def configure(self, never, always, wanted=None):
        """Corrections by the user aren't there on Linux yet."""

    def end(self, p):
        self.current, self.family = None, set()

    def same(self, p, q):
        return p.pid == q.pid or p.pid in self.family and q.pid in self.family

    def title(self, p):
        return self.name or games.stem(p.name)

    def running(self):
        """Has Steam started a game, whether or not it has got as far as being recognized?"""
        return any(number and number not in NOT_GAMES for number, _ in self.apps.values())

    def find(self, procs, load, vram, fg_pid, fg_covers, now, memory=None):
        """The game's Proc, or None. Which program is in front, and what each one uses of the graphics card, isn't known here."""
        key = lambda p: (p.pid, p.created)
        reapers = {key(p): p for p in procs.values() if p.name == "reaper"}
        self.apps = {k: self.apps.get(k) or [app_id(p.pid), None] for k, p in reapers.items()}
        below = {}
        if any(number for number, _ in self.apps.values()):
            for p in procs.values():
                below.setdefault(p.parent, []).append(p)
        found, since = [], {}                           # (the game's program, its reaper, everything below that)
        for k, p in reapers.items():
            if not self.apps[k][0] or self.apps[k][0] in NOT_GAMES:
                continue
            family, more = {p.pid: p}, [p]
            while more:
                new = [q for q in below.get(more.pop().pid, ()) if q.pid not in family]
                family.update((q.pid, q) for q in new)
                more += new
            for q in family.values():
                if beside(q.name):
                    continue
                since[key(q)] = self.since.get(key(q), now)
                if q.private >= self.REAL or now - since[key(q)] >= self.SMALL or key(q) == self.current:
                    found.append((q, k, family))
        self.since = since
        if not found:
            self.current = self.larger = None
            self.family, self.name = set(), ""
            return None
        best = max(found, key=lambda x: x[0].private)
        kept = next((x for x in found if key(x[0]) == self.current), None)
        if kept and best[0].private < 2 * kept[0].private:
            best = kept
        if not kept or best is kept:
            self.larger = None
        else:
            if not self.larger or self.larger[0] != key(best[0]):
                self.larger = key(best[0]), now
            if now - self.larger[1] < self.HOLD:
                best = kept
        p, k, family = best
        if self.apps[k][1] is None:
            self.apps[k][1] = app_name(self.apps[k][0])
        self.current, self.family, (self.number, self.name) = key(p), set(family), self.apps[k]
        return p
