"""Which running program is the game."""
import glob
import json
import os
import re
import threading
try:
    import winreg
except ImportError:                                     # on Linux; there, nothing below that needs it is used
    winreg = None

from .pc import winapi

# Programs that sit in game folders or draw full screen without being a game.
NOT_GAMES = {
    "explorer", "dwm", "applicationframehost", "searchhost", "startmenuexperiencehost", "shellexperiencehost",
    "textinputhost", "lockapp", "systemsettings", "taskmgr", "photos", "python", "pythonw", "headroom",
    "chrome", "msedge", "msedgewebview2", "brave", "firefox", "opera", "vivaldi", "arc", "zen", "librewolf", "floorp",
    "waterfox", "thorium", "chromium",
    "steam", "steamwebhelper", "steamservice", "gameoverlayui", "epicgameslauncher", "epicwebhelper",
    "eosoverlayrenderer-win64-shipping", "battle.net", "agent", "riotclientservices", "riotclientux",
    "riotclientuxrender", "riot client", "leagueclient", "leagueclientux", "leagueclientuxrender",
    "eadesktop", "ealauncher", "ubisoftconnect", "upc", "galaxyclient", "minecraftlauncher", "minecraft",
    "xboxpcapp", "xboxpcappft", "gamebar", "gamebarftserver", "xboxgamebarwidgets", "gameinputsvc",
    "nvidia app", "nvidia overlay", "nvcontainer", "nvidia share", "obs64", "obs32", "discord", "discordptb", "discordcanary",
    "overwolf", "overwolfbrowser", "modrinth app", "robloxstudiobeta", "spotify", "vlc", "mpv", "potplayer64", "potplayermini64",
    "mpc-hc64", "mpc-be64", "kodi", "plex", "video.ui", "microsoft.media.player", "microsoft.photos",
    "furmark", "3dmark", "cinebench", "occt", "superposition", "heaven", "msi-kombustor-x64", "losslessscaling", "lively",
    "parsec", "parsecd", "moonlight", "geforcenow", "mstsc", "msrdc",       # what they show is drawn by another PC
    "anydesk", "teamviewer", "rustdesk", "nxplayer", "nxclient", "vncviewer", "tvnviewer", "wfica32", "dcvviewer",
    "remotemks", "remoteplay", "chiaki", "steamlink", "sunshine",
    "vmware", "vmware-vmx", "virtualbox", "virtualboxvm", "vmconnect", "qemu-system-x86_64",
    "mpc-hc", "mpc-be", "smplayer", "kmplayer", "wmplayer", "stremio", "jellyfinmediaplayer", "jellyfin-desktop", "plexhtpc",
    "wallpaper32", "wallpaper64", "webwallpaper32", "webwallpaper64", "ui32", "vrcompositor", "vrserver",
    "vrmonitor", "vgtray", "vgc", "easyanticheat", "easyanticheat_eos", "beservice",
    "rainmeter", "sucrose", "deskscapes", "desktophut", "translucenttb",
    "furmark_gui", "furmark_gl", "furmark_vk", "msi_kombustor", "gravitymark", "basemarkgpu", "novabench",
    "geekbench6", "performancetest", "aida64", "hwinfo64", "gpu-z", "cpuz", "cpuz_x64", "msiafterburner", "rtss",
    "capframex", "presentmon", "presentmon_x64",
    "3dmarktimespy", "3dmarkicfworkload", "3dmarkicfdemo", "3dmarkspeedway", "3dmarksteelnomad",
    "3dmarkportroyal", "3dmarkwildlife", "3dmarknightraid", "3dmarksolarbay", "3dmarkdxrfeaturetest",
    "radeonsoftware", "amdrsserv", "amdow", "steelseriesgg", "steelseriesggclient", "nzxt cam", "icue",
    "armourycrate", "g-helper", "ghelper", "playnite.desktopapp", "playnite.fullscreenapp", "launchbox", "bigbox",
    "heroic", "skif", "streamlabs desktop", "streamlabs obs", "xsplit.core", "xsplit.broadcaster",
    "bdcam", "bdcam_admin", "fraps", "medal", "sharex", "screentogif", "nvidia broadcast", "nvidia broadcast ui",
    "crashreportclient", "crashpad_handler", "unitycrashhandler64", "unitycrashhandler32", "curseforge",
    "code", "claude", "windowsterminal", "powerpnt", "winword", "excel", "zoom", "ms-teams",
    "acrobat", "acrord32", "figma", "sldworks", "matlab", "acad", "acadlt", "revit", "inventor", "fusion360",
    "rhino", "sketchup", "freecad", "zbrush", "cinema 4d", "cnext", "ugraf", "parametric", "kicad", "paraview",
    "keyshot", "lumion", "twinmotion", "twinmotioncookededitor-win64-shipping",
    "adobe substance 3d painter", "substance painter", "adobe substance 3d designer", "substance 3d designer",
    "illustrator", "indesign", "affinityphoto2", "affinitydesigner2", "clipstudiopaint", "inkscape", "aseprite",
    "paintdotnet", "kdenlive", "shotcut", "openshot", "hitfilm", "filmora", "wondershare filmora", "camtasia",
    "camtasiastudio", "adobe media encoder", "topaz video ai", "natron",
    "blender", "resolve", "photoshop", "capcut", "adobe premiere pro", "afterfx", "lightroom", "krita", "gimp", "gimp-2.10",
    "gimp-3", "gimp-3.0", "maya", "3dsmax", "houdini", "houdinifx", "unity", "unrealeditor", "ue4editor",
    "godot", "godot.windows.opt.tools.64", "gamemaker", "creationkit", "sfm", "hammer", "defold", "cocoscreator",
    "slack", "webex",
}
# "Valley" is a game on Steam as well as a benchmark by Unigine. It counts only in a game library, and not in a benchmark's folder.
BENCHMARK = re.compile(r"unigine|benchmark", re.I)
# A launcher shares its folder with games; these words give it away.
HELPER = re.compile(r"launcher|(crash|bug|error)_?-?(report|handler|pad)|helper|install|setup|updat|anticheat|anti-cheat|redist|overlay"
                    r"|bootstrap|webview|cefprocess", re.I)
# Java runs many things; in these folders it runs a game
JAVA_GAMES = re.compile(r"minecraft|curseforge|prismlauncher|multimc|modrinth|atlauncher|gdlauncher|lunarclient|badlion|feather", re.I)


def stem(name):
    return name[:-4] if name.lower().endswith(".exe") else name


def _reg_games():
    """Programs Windows itself has recorded as games."""
    out, root = set(), r"System\GameConfigStore\Children"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, root) as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                try:
                    with winreg.OpenKey(k, winreg.EnumKey(k, i)) as c:
                        out.add(winreg.QueryValueEx(c, "MatchedExeFullPath")[0].lower())
                except OSError:
                    pass
    except OSError:
        pass
    return out


MAKERS = re.compile(r"blizzard|riot games|ubisoft|electronic arts|activision|gog\.com", re.I)
LAUNCHERS = {"battle.net", "riot client", "riot vanguard", "ubisoft connect", "ea app", "gog galaxy"}


def _installed():
    """{folder: name} of the games that Battle.net, Riot, Ubisoft, EA and GOG have listed under Windows' installed apps."""
    out = {}
    for root, view in ((winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
                       (winreg.HKEY_CURRENT_USER, 0)):
        try:
            with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", 0, winreg.KEY_READ | view) as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    try:
                        with winreg.OpenKey(k, winreg.EnumKey(k, i), 0, winreg.KEY_READ | view) as c:
                            maker, name, at = (str(winreg.QueryValueEx(c, n)[0]).strip()
                                               for n in ("Publisher", "DisplayName", "InstallLocation"))
                    except OSError:
                        continue
                    if MAKERS.search(maker) and at and name.lower() not in LAUNCHERS:
                        out[at] = name
        except OSError:
            pass
    return out


def _libraries():
    """(folders in which a program is most likely a game, {a game's own folder: its name})."""
    names = _installed()
    programs, programs86 = os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    dirs = [programs + f for f in (r"\Epic Games", r"\EA Games", r"\Rockstar Games", r"\HoYoPlay\games")]
    if os.environ.get("LOCALAPPDATA"):
        names[os.environ["LOCALAPPDATA"] + r"\Roblox\Versions"] = "Roblox"
    dirs += [d + f for d in winapi.fixed_drives() for f in ("XboxGames", "Riot Games", "GOG Games", "Games")]
    steam = programs86 + r"\Steam"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            steam = winreg.QueryValueEx(k, "SteamPath")[0].replace("/", "\\")
    except OSError:
        pass
    dirs.append(steam + r"\steamapps\common")
    try:
        with open(steam + r"\steamapps\libraryfolders.vdf", encoding="utf-8", errors="replace") as f:
            for p in re.findall(r'"path"\s+"([^"]+)"', f.read()):
                dirs.append(p.replace("\\\\", "\\") + r"\steamapps\common")
    except OSError:
        pass
    for item in glob.glob(os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "Epic", "EpicGamesLauncher", "Data", "Manifests", "*.item")):
        try:
            with open(item, encoding="utf-8") as f:
                d = json.load(f)
            names[str(d.get("InstallLocation") or "")] = str(d.get("DisplayName") or "")
        except (OSError, ValueError, AttributeError, RecursionError):
            pass
    tidy = lambda d: os.path.normpath(d).lower().rstrip("\\") + "\\"
    names = {tidy(d): re.sub("[\u00ae\u2122]", "", n).strip() for d, n in names.items() if d}
    # an entry that names no folder of its own would make everything in there a game: a whole drive, or C:\Users
    shared = [tidy(d) for d in (programs, programs86, *map(os.environ.get, ("SystemRoot", "PROGRAMDATA", "USERPROFILE"))) if d]
    names = {d: n for d, n in names.items() if d.count("\\") > 1 and not any(s.startswith(d) for s in shared)}
    return sorted({tidy(d) for d in dirs if d} | set(names)), {d: n for d, n in names.items() if n}


class Finder:
    """Picks the game out of the running programs, and stays with it until it closes or
    until another game has been in front instead of it for a while.

    A program counts as the game when the user named it, or when it is a known
    game (Windows' own list, or a game library's folder) that is really using
    the graphics card, or when it fills the screen and loads the card for a
    while without being on the list of programs that are never games.
    """
    HOLD = 8            # seconds an unknown full-screen program must load the card, or another game be in front
    LONG = 30           # seconds before an unknown program replaces a game that is still open

    def __init__(self, path_of, never=(), always=()):
        self.path_of = path_of
        self._lock = threading.Lock()
        # On Linux, games aren't recognized yet
        self.known, (self.libs, self.names) = (set(), ([], {})) if winapi.LINUX else (_reg_games(), _libraries())
        self.never, self.always = {n.lower() for n in never}, {n.lower() for n in always}
        self.paths, self.since = {}, {}
        self.current = None                             # (pid, created)
        self.over = None                                # the Proc of a game that has closed its window, but still runs
        self.wanted = None                              # the program the user has just named

    def configure(self, never, always, wanted=None):
        with self._lock:
            self.never = {n.lower() for n in never}
            self.always = {n.lower() for n in always}
            self.wanted = wanted.lower() if wanted else None
            if wanted:
                self.over = None

    def end(self, p):
        """This game has closed its window. It's no game any more until it's in front again, however long it goes on running."""
        self.over, self.current, self.since = p, None, {}

    def path(self, p):
        key = (p.pid, p.created)
        if key not in self.paths:
            self.paths[key] = self.path_of(p.pid)
        return self.paths[key]

    def same(self, p, q):
        """Two processes of one program: some games have their window in one and draw in another."""
        return p.pid == q.pid or (p.name == q.name and self.path(p) != "" and self.path(p).lower() == self.path(q).lower())

    def listed(self, p, never=None, always=None):
        name = stem(p.name).lower()
        if never is None or always is None:
            with self._lock:
                never, always = set(self.never), set(self.always)
        if name in always:
            return True
        if name in never or name in NOT_GAMES or HELPER.search(name):
            return False
        path = self.path(p).lower()
        if name == "valley":
            return not BENCHMARK.search(path) and any(path.startswith(d) for d in self.libs)
        return (path in self.known or any(path.startswith(d) for d in self.libs)
                or name in ("javaw", "java") and bool(JAVA_GAMES.search(path)))

    def find(self, procs, gpu3d, vram, fg_pid, fg_covers, now, memory=None):
        """The game's Proc, or None. gpu3d and vram are per pid; memory is, too: all that a program uses to draw."""
        memory = vram if memory is None else memory
        with self._lock:
            never, always, wanted_name = set(self.never), set(self.always), self.wanted
        wanted = wanted_name if wanted_name and any(
            stem(procs[i].name).lower() == wanted_name for i in set(gpu3d) | set(vram)
            if i in procs and (gpu3d.get(i, 0) >= 3 or vram.get(i, 0) >= 250e6)) else None
        front, kept, over = procs.get(fg_pid), None, self.over
        if over and not any(self.same(over, p) for p in procs.values()):
            over = self.over = None
        if over and front and self.same(over, front):   # it's back, with a new window or as a new process
            p = procs.get(over.pid)
            if p and p.created == over.created:
                self.current = p.pid, p.created
            over = self.over = None
        if self.current:
            p = procs.get(self.current[0])
            name = stem(p.name).lower() if p else None
            if p and p.created == self.current[1] and name not in never and wanted in (None, name):
                kept = p
                if wanted:
                    with self._lock:
                        if self.wanted == wanted_name:
                            self.wanted = None          # chosen; from now on it is a game like any other
                if wanted or front is None or self.same(p, front):
                    self.since = {}
                    return p
            else:
                self.current, self.since = None, {}
        best, since = None, {}
        for pid in set(gpu3d) | set(vram) | {fg_pid}:
            p = procs.get(pid)
            if not p or pid < 8 or over and self.same(over, p):
                continue
            load, mem, name = gpu3d.get(pid, 0), vram.get(pid, 0), stem(p.name).lower()
            ahead = front is not None and self.same(p, front)
            if self.listed(p, never, always):
                fits, wait = load >= 3 or mem >= 250e6, 0           # less is still a menu, or hardly started
                score = 1000 + load + (500 if ahead else 0) + (5000 if name == wanted else 0)
                if kept:                                # a small tool's window is not the next game
                    fits, wait = ahead and load >= (3 if fg_covers else 10), self.HOLD
            else:
                fits = (ahead and fg_covers and load >= 25 and memory.get(pid, 0) >= 400e6
                        and name not in NOT_GAMES and name not in never and name != "valley")
                score, wait = load, self.LONG if kept else self.HOLD
            if not fits:
                continue
            since[pid] = self.since.get(pid, now)
            if now - since[pid] >= wait and (best is None or score > best[0]):
                best = (score, p)
        self.since = since
        if len(self.paths) > 4000:
            self.paths.clear()
        if best:
            self.current, self.since = (best[1].pid, best[1].created), {}
            with self._lock:
                if self.wanted and self.wanted == stem(best[1].name).lower():
                    self.wanted = None                  # chosen; it must not come back over a later game
            return best[1]
        return kept

    def title(self, p):
        """A readable name: the launcher's, or the game's own folder, which says more than its exe."""
        path = self.path(p)
        own = max((d for d in self.names if path.lower().startswith(d)), key=len, default=None)
        if own:
            return self.names[own]
        for d in self.libs:
            if path.lower().startswith(d):
                rest = path[len(d):].split("\\")
                if len(rest) > 1 and not rest[0].startswith("_"):
                    return rest[0]
                return os.path.basename(d.rstrip("\\")).title() if rest[0].startswith("_") else stem(p.name)
        return stem(p.name)
