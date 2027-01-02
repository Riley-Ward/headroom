"""One reading of the whole machine per second, as a plain dict."""
import os
import re
import threading
import time

from . import games, ghelper, sticks, vendors
from .pc import winapi

GAP = 6.0                       # a longer pause (sleep, freeze) makes the differences meaningless
TOO_FAST = 100_000              # frames per second that no game reaches: the count went back instead
STUCK = 30                      # seconds, both calm and busy, after which a sensor that never moved is no sensor
DRAWS = ("3D", "Graphics", "Compute", "Cuda")           # engines a game needs; video has parts of its own
# Windows' power meters for the whole processor: RAPL_Package0_PKG, one for each package. Their parts (_PP0, _DRAM, _CORE) would count twice.
PKG_ENERGY = re.compile(r"_PKG$|(?:^|_)PACKAGE(?:_?\d+)?$", re.I)
# Many AMD laptops have these instead. They measure the same thing, so only the first one counts; the last leaves out the built-in graphics.
AMD_ENERGY = ("current socket power", "socket power", "apu power", "cpu power")


def _first(rows, default=None):
    return rows[0][1] if rows else default


def _whose(name):
    """(pid, luid) from the name of one of Windows' graphics counters."""
    p = name.split("_")
    try:
        return int(p[1]), (int(p[3], 16), int(p[4], 16))
    except (IndexError, ValueError):
        return None, None


def _plain(name):
    """A card's name without the marks that Windows writes and the driver's library may not."""
    return " ".join(re.sub(r"\((tm|r)\)|[™®]", " ", name.lower()).split())


def _built_in(card):
    """AMD's names for graphics inside a processor end in "Graphics" (Radeon 780M Graphics) or have a number of their own (610M to 890M,
    8040S to 8060S). RX and Pro cards and the old Vega M are none, whatever the end of the name says.
    How much memory they have says little: a laptop can set 4 GB or more aside for them."""
    name = _plain(card["name"])
    if card["vendor"] != 0x1002 or "vega m " in name or re.search(r"\b(rx \d|pro (?:w|wx|v)\s?\d)", name):
        return False
    return name.endswith("graphics") or bool(re.search(r"\bradeon (?:[678]\d0m|80\d0s)\b", name))


def _in_processor(card):
    """Whether these graphics are surely part of the processor. An Intel name that isn't known to be may be a card:
    Arc A370M, B580, and Pro B50, Iris Xe MAX, and whatever comes next."""
    return _built_in(card) or card["vendor"] == 0x8086 and "xe max" not in _plain(card["name"]) and bool(
        re.search(r"\b(uhd|hd graphics|iris|intel graphics|arc graphics|arc (pro )?1\d\d[tv]|arc b3\d\d)\b", _plain(card["name"])))


def _listed(alt, cards):
    """Windows' entry for the card that Intel's or AMD's library reads, or None if Windows doesn't list that card."""
    if alt.luid and any(alt.luid):
        return next((a for a in cards if a["luid"] == alt.luid), None)
    mine = [a for a in cards if a["vendor"] == (0x1002 if alt.source == "adlx" else 0x8086)]
    kind, size = getattr(alt, "integrated", None), getattr(alt, "vram_total", None) or 0
    fits = [a for a in mine if kind is None or _built_in(a) == kind]            # a card is never the processor's graphics
    short = lambda name: _plain(name).removeprefix("amd ").removesuffix(" graphics")
    named = ([a for a in fits + mine if _plain(a["name"]) == _plain(alt.name)]
             or [a for a in fits if short(a["name"]) == short(alt.name)])
    sized = [a for a in fits if size and abs(a["vram"] - size) <= 0.1 * size]
    return named[0] if named else sized[0] if len(sized) == 1 else None


class Sampler:
    def __init__(self, never=(), always=()):
        self.pdh, self.frames = winapi.Counters(), winapi.FrameCounter()
        self._find_card()
        if winapi.LINUX:
            from . import steam                         # nothing on Windows needs it
            self.finder = steam.Finder(never, always)
        else:
            self.finder = games.Finder(winapi.process_path, never, always)
        self.cores = os.cpu_count() or 1
        self.settings, self.settings_at = winapi.settings(), time.monotonic()
        self.sticks = sticks.read_layout()              # nobody changes them while the PC runs
        self.memory = sticks.summary(*self.sticks, winapi.memory()["ram_total"])
        self.ghelper, self.gh = ghelper.GHelper(), None
        self.prev = None
        self.game_pid = None
        self.game_display = None
        self.windowed, self.unseen = (None, None), 0    # the last game seen in front, as (pid, created), and its window; readings without one
        self.draws = None, 0, 0, 0                      # only on Linux: the game, since when (or the last work for the card), seconds in a row with work for it, and without
        self.zones = {}                                 # thermal zone: [first reading, calm seconds, busy seconds, has moved]
        self.raw = {}                                   # Windows' counters as last read, for the hardware report

    def _find_card(self):
        self.nv, self.mute = winapi.Nvidia(), False
        self.misses = 0                                 # seconds in a row without an answer from the card
        self.drawn = 2                                  # seconds in a row, up to two, in which a program drew on it
        cards = [a for a in winapi.adapters() if not a["soft"]]
        self.cards = {a["luid"] for a in cards}
        self.inside = {a["luid"]: a["name"] for a in cards if _in_processor(a)}
        has_nv = any(a["vendor"] == 0x10DE for a in cards)
        self.lost = not ((self.nv.ok or getattr(self.nv, "resting", False)) and has_nv)          # both must know the NVIDIA card
        mine = [a for a in cards if a["vendor"] == 0x10DE]              # with two, the one that the driver's library reads
        self.nv_luid = next((a["luid"] for a in mine if self.nv.ok and a["name"].endswith(self.nv.name)), mine[0]["luid"] if mine else None)
        if self.nv_luid is None and cards:              # no NVIDIA card: the one with the most memory
            self.nv_luid = max(cards, key=lambda a: (not _built_in(a), a["vram"]))["luid"]
        picked = next((a for a in cards if a["luid"] == self.nv_luid), None)
        if not self.nv.ok and picked:
            alt = (vendors.AmdGpu() if picked["vendor"] == 0x1002
                   else vendors.IntelGpu(target_luid=picked["luid"]) if picked["vendor"] == 0x8086 else None)
            if alt and alt.ok:
                # AMD's library picks by itself: Windows' counters must be about the same card, and a card
                # that Windows no longer lists has been switched off. A card that Windows lists, but the library
                # doesn't, is still the main one: the library must not talk of the processor's graphics instead
                mine = _listed(alt, cards)
                if mine and (mine is picked or _built_in(picked) or not getattr(alt, "integrated", None)):
                    self.nv, picked, self.nv_luid = alt, mine, mine["luid"]
                else:
                    alt.close()
        self.built_in = bool(picked and _built_in(picked))
        self.nv_name, self.nv_vendor = (picked["name"], picked["vendor"]) if picked else ("", None)
        self.nv_vram_total = int(picked["vram"]) if picked and picked.get("vram") else None

    def _chip(self):
        """Is the main "card" only the graphics built into the processor?"""
        if self.nv.ok and not hasattr(self.nv, "source"):
            return False                                # NVIDIA makes none
        known = getattr(self.nv, "integrated", None) if self.nv.ok else None
        return known if known is not None else self.built_in or 0 < (self.nv_vram_total or 0) < 1e9

    def _sure(self):
        """Is it certain which card is the main one? Only then can a game be on the wrong one."""
        return not self.lost or (self.nv.ok and not self.mute and getattr(self.nv, "integrated", None) is False)

    def _off(self):
        """G-Helper has switched the graphics card off; what is left is the processor's own graphics.
        A card that still answers for sure, in a box outside the laptop, counts as on."""
        return bool(self.gh and self.gh["eco"]) and not self._sure()

    def _look_again(self):
        """Has the graphics card changed, or was it not found yet?"""
        if {a["luid"] for a in winapi.adapters() if not a["soft"]} != self.cards:
            return True
        if self.mute and hasattr(self.nv, "source"):    # AMD's or Intel's library has gone quiet, maybe only for a moment
            return True
        return not self._off() and (not self.nv.ok or getattr(self.nv, "source", "nvml") == "nvml")

    def facts(self):
        """What does not change from second to second."""
        s, nv = dict(self.settings), None if self._off() else self.nv      # nothing is said of a card that is off
        src = "" if nv is None else getattr(nv, "source", "nvml") if nv.ok else ("pdh" if self.nv_luid is not None else "")
        s.update(gpu_name=getattr(self.nv, "name", "") or self.nv_name, gpu_vendor=self.nv_vendor,
                 gpu_max_w=getattr(nv, "max_w", None),
                 gpu_base_w=None if hasattr(nv, "source") else getattr(nv, "base_w", None),       # only NVIDIA's library tells both: Intel's `max_w` is the normal limit already
                 gpu_max_mhz=getattr(nv, "max_mhz", None),
                 gpu_driver=getattr(nv, "driver", ""),
                 gpu_source=src, memory=self.memory,
                 ghelper=self.gh and self.gh["modes"])
        return s

    def _gpu_total_pdh(self, d):
        """Task-Manager-style adapter load and VRAM from PDH for AMD / Intel GPUs when NVML isn't available."""
        def split(name):
            p = name.split("_")
            try:
                return (int(p[3], 16), int(p[4], 16))
            except (IndexError, ValueError):
                return None
        totals, vram = {}, 0.0
        for name, v in d.get("gpu_engine", ()):
            if v <= 0.05 or split(name) != self.nv_luid:
                continue
            engine, _, kind = name.partition("_phys_")[2].partition("_engtype_")
            if not kind.startswith(DRAWS):
                continue
            totals[engine] = totals.get(engine, 0.0) + v
        for name, v in d.get("gpu_mem", ()):
            if split(name) == self.nv_luid:
                vram += v
        gpu = round(min(100.0, max(totals.values())), 1) if totals else (0.0 if d.get("gpu_engine") else None)
        return gpu, int(vram) if d.get("gpu_mem") else None

    def _gpu_by_pid(self, d):
        """Share of the main card per process (its busiest engine, as Task Manager counts), and VRAM."""
        eng, other, vram, shared = {}, {}, {}, {}
        for name, v in d.get("gpu_engine", ()):
            if v <= 0.05:
                continue
            pid, luid = _whose(name)
            if pid is None:
                continue
            engine, _, kind = name.partition("_phys_")[2].partition("_engtype_")
            if not kind.startswith(DRAWS):
                continue
            to = (eng if luid == self.nv_luid else other).setdefault(pid, {})
            to[engine] = to.get(engine, 0) + v          # a card can have several engines of one type
        for key, to in (("gpu_mem", vram), ("gpu_shared", shared)):
            for name, v in d.get(key, ()):
                pid, luid = _whose(name)
                if pid is not None and luid == self.nv_luid:
                    to[pid] = to.get(pid, 0) + v
        top = lambda e: {pid: min(100.0, max(k.values())) for pid, k in e.items()}
        return top(eng), top(other), vram, shared

    def _memory_by_pid(self, d):
        """Graphics memory per process, wherever it draws. Graphics built into the processor have hardly any of
        their own: what a game uses there is the PC's memory, which Windows calls shared."""
        out, card = {}, None if self._chip() else self.nv_luid
        for key in ("gpu_mem", "gpu_shared"):
            for name, v in d.get(key, ()):
                pid, luid = _whose(name)
                if pid is not None and (key == "gpu_mem" or luid != card):
                    out[pid] = out.get(pid, 0) + v
        return out

    def read(self):
        """A sample, or None for the first call and after a pause."""
        now = time.monotonic()
        if now - self.settings_at > 30:
            self.settings, self.settings_at = winapi.settings(), now
            if self.game_pid and self.game_display and self.game_display != self.settings.get("display"):
                ref = winapi.refresh(self.game_display)
                if ref:
                    self.settings.update(display=self.game_display, refresh=ref, display_card=winapi.display(self.game_display)[1])
            self.frames.forget()
            if self.lost and self._look_again():        # switched off or on since, or its driver restarted
                self.nv.close()
                self._find_card()
        self.settings["power_mode"] = winapi.power_mode()       # G-Helper changes it along with its own mode
        procs = winapi.processes(self.game_pid)
        limits = (getattr(self.nv, "base_w", None), getattr(self.nv, "max_w", None)) if not hasattr(self.nv, "source") else (None, None)
        self.gh = self.ghelper.state(procs, *limits)    # its modes are about the NVIDIA card
        off, power = self._off(), winapi.power()
        t = time.monotonic()
        # Windows' own total covers no more than 64 threads; the time in which nothing ran is in the process list too
        idle, total = winapi.cpu_times() if self.cores <= 64 else (procs[0].cpu100ns, int(t * 1e7) * self.cores)
        d = self.raw = self.pdh.read()
        asleep = not off and self._asleep(d, power)
        nv = {} if off or asleep else self.nv.read()
        if off or asleep:
            self.misses = 0
        elif not nv.get("first"):                       # Intel's first answer has nothing to compare with yet
            self.mute = all(nv.get(k) is None for k in ("gpu", "gpu_c", "gpu_w", "gpu_mhz"))
            self.misses = self.misses + 1 if nv.get("gpu") is None and nv.get("gpu_c") is None else 0
            # a card that is just waking up can miss a second; one that G-Helper switches off is gone at once
            self.lost = self.lost or self.misses >= (1 if self.gh and self.gh["eco"] else 3)
        desk = self.frames if winapi.LINUX else winapi  # on Linux, one connection to the X server tells all of this
        hwnd, fg_pid = desk.foreground()
        device, covers = desk.window_monitor(hwnd) if hwnd else ("", False)
        flips, flips_at = self.frames.count(device), self.frames.at if winapi.LINUX else time.monotonic()
        cur = {"t": t, "procs": procs, "idle": idle, "total": total, "held": nv.get("held", {}),
               "device": device, "flips": flips, "flips_at": flips_at, "source": self.frames.source(device), "shown": None}
        prev, self.prev = self.prev, cur
        gpu3d, gpu_other, vram, shared = self._gpu_by_pid(d)
        load = {pid: max(gpu3d.get(pid, 0), gpu_other.get(pid, 0)) for pid in set(gpu3d) | set(gpu_other)}
        game = self.finder.find(procs, load, vram, fg_pid, covers, t, self._memory_by_pid(d))
        front = bool(game and fg_pid in procs and self.finder.same(game, procs[fg_pid]))
        if winapi.LINUX:
            self.frames.follow(hwnd if front else None)
            unknown = bool(game) and not self.frames.knows(self.finder.family)
            front = front or unknown                    # a game without a window there may well be in front
            unseen = unknown and self.frames.x is not None and self.finder.on_wine(procs)
        if game and self._closing(game, hwnd if front else None, procs, load):
            self.finder.end(game)
            game = None
        self.game_pid = game.pid if game else None
        if not game:
            self.game_display = None
        if front and covers:                            # only then the display's frames are the game's
            cur["shown"] = (game.pid, device)
        if front and device:
            self.game_display = device
            if device != self.settings["display"]:
                self.settings.update(display=device, refresh=winapi.refresh(device), display_card=winapi.display(device)[1])     # the game's own screen counts
            if prev is not None and flips is not None and flips == prev["flips"] and device == prev["device"]:
                self.frames.forget(device)              # not one new frame: the laptop may have switched the screen to its other chip
                if self.frames.source(device) != cur["source"]:
                    cur.update(source=self.frames.source(device), flips=self.frames.count(device), flips_at=time.monotonic())
        if prev is None or not 0.2 < t - prev["t"] < GAP:
            return None
        dt = t - prev["t"]

        # CPU time per program, in cores
        rows, game_cpu, kin = {}, 0.0, []
        for pid, p in procs.items():
            if pid == 0 or pid == os.getpid():
                continue
            q = prev["procs"].get(pid)
            same = q is not None and q.created == p.created
            cpu = max(0, p.cpu100ns - q.cpu100ns) / 1e7 / dt if same else 0.0
            io = max(0, p.io - q.io) / dt if same else 0.0
            if game and self.finder.same(game, p):
                game_cpu += cpu
                kin.append(pid)
                continue
            r = rows.setdefault(games.stem(p.name), [0.0, 0.0, 0.0, 0.0, 0.0, 0])
            r[0] += cpu
            r[1] += gpu3d.get(pid, 0)
            r[2] += vram.get(pid, 0)
            r[3] += p.private
            r[4] += io
            r[5] += 1
        pdh_gpu = pdh_vram = None
        need_pdh = not self._off() and self.nv_luid is not None and (nv.get("gpu") is None or nv.get("vram") is None)
        if need_pdh:
            pdh_gpu, pdh_vram = self._gpu_total_pdh(d)
        used = nv.get("vram") if nv.get("vram") is not None else pdh_vram
        fg_name = games.stem(procs[fg_pid].name) if fg_pid in procs else None
        apps = []
        for name, (cpu, g, v, ram, io, n) in rows.items():
            if used is not None and v > used:
                v = 0.0                                 # Windows' per-app figure can grow falsely
            if cpu >= 0.05 or g >= 1 or v >= 200e6 or ram >= 300e6 or io >= 5e6 or (name == fg_name and (ram >= 50e6 or cpu >= 0.01)):
                apps.append({"name": name, "cpu": round(cpu, 2), "gpu": round(min(g, 100), 1), "vram": int(v),
                             "ram": int(ram), "io": int(io), "n": n})

        me, me0 = procs.get(os.getpid()), prev["procs"].get(os.getpid())
        s = {"t": round(time.time(), 2), "dt": round(dt, 2), "cores": self.cores, "apps": apps,
             "own_cpu": round((me.cpu100ns - me0.cpu100ns) / 1e7 / dt, 3) if me and me0 else 0}
        span = total - prev["total"]
        s["cpu"] = round(max(0.0, min(100.0, 100 * (1 - (idle - prev["idle"]) / span))), 1) if span > 0 else 0.0
        s.update(self._cpu(dict(d, zone_temp=self._live_zones(d.get("zone_temp", ()), s["cpu"]))))
        s.update({k: nv.get(k) for k in ("gpu", "gpu_w", "gpu_lim", "gpu_c", "gpu_target", "gpu_mhz", "vram", "vram_total")})
        if need_pdh:
            if s.get("gpu") is None and pdh_gpu is not None:
                s["gpu"] = pdh_gpu
            if s.get("vram") is None and pdh_vram is not None:
                s["vram"] = pdh_vram
            if s.get("vram_total") is None and self.nv_vram_total:
                s["vram_total"] = self.nv_vram_total
        if self._chip():                                # it uses the PC's memory; the little of its own is always full
            s["vram"] = s["vram_total"] = None
        if asleep:
            s["asleep"] = True
        s["reasons"] = nv.get("reasons", 0)
        s["held"] = self._held(prev["held"], cur["held"], dt, s["reasons"])
        s.update(winapi.memory())
        s.update(power)
        s.update(self._modes(s))
        s["pages_in"] = round(_first(d.get("pages_in"), 0))
        s.update(self._disk(d))
        s["game"] = None
        if game:
            s["game"] = self._game(game, kin, prev, cur, dt, game_cpu, gpu3d, gpu_other if self._sure() else {}, vram, shared)
            s["game"].update(fg=front, covers=front and covers)
            if winapi.LINUX:
                other = self._elsewhere(s["game"], s["gpu"], asleep)
                s["game"].update(on_card=s["gpu"], elsewhere=other if len(self.cards) > 1 else None, steam=self.finder.number, unseen=unseen)
        elif winapi.LINUX:
            self.draws = None, 0, 0, 0
            s["starting"] = self.finder.running()       # what's busy now may already be the game
        return s

    def _asleep(self, d, power):
        """On battery an unused card switches itself off, and asking it anything would wake it up.
        Windows' own counters tell without the card whether a program draws on it."""
        self.drawn, before = 2, self.drawn
        if winapi.LINUX:                                # there, the system itself tells
            game, since, worked, quiet = self.draws     # a game may need it, but if it seems not to, only letting go shows whether the card can sleep
            needed = game is not None and quiet < self._patience() - winapi.Nvidia.IDLE and (worked == self.USED or time.monotonic() - since < self.LOADS)
            return hasattr(self.nv, "rests") and self.nv.rests(needed)
        if power["ac"] or self.game_pid or not self.nv.ok or self._chip() or not d.get("gpu_engine"):
            return False
        if self.gh and self.gh["eco"]:                  # it is being switched off: only asking shows that it is gone
            return False
        if self.nv_luid is None or not self._sure():
            return False
        self.drawn = min(2, before + 1) if self._gpu_by_pid(d)[0] else 0
        return self.drawn < 2                           # a program that draws for one second now and then doesn't count

    LOADS = 120                                         # seconds in which a new game may still be loading

    USED = 5                                            # seconds in a row with work for the card, until it's taken for the game's
    DOUBT, LONG = 45, 120                               # seconds in a row without any, until the game may be on the other chip: at first, and if it seemed to use the card

    def _patience(self):
        return self.LONG if self.draws[2] >= self.USED else self.DOUBT

    def _elsewhere(self, game, load, asleep):
        """Does another chip draw this game? "surely", "probably", or None if that isn't known. Linux tells how much the card has to do, but not who for.
        A card that sleeps draws nothing, so frames that come then are another chip's. But one that is awake can also show 0% in an intro, a menu or a light game,
        so that alone has to last. It counts sooner if the card can't sleep, because then there won't be a better sign."""
        who, since, worked, quiet = self.draws
        if game["pid"] != who:
            who, since, worked, quiet = game["pid"], time.monotonic(), 0, 0
        frames = (game["fps"] or 0) >= 20               # without them, the game is only loading
        if frames and load is not None and not asleep:
            if load:
                since, worked, quiet = time.monotonic(), min(worked + 1, self.USED), 0
            else:
                worked, quiet = worked if worked == self.USED else 0, quiet + 1
                if quiet >= self.LONG:
                    worked = 0                          # all that work was for another program
        self.draws = who, since, worked, quiet
        if not frames:
            return None
        if asleep and self.nv.sleeps():
            return "surely"
        return "probably" if quiet >= self.LONG or quiet >= self._patience() and not self.nv.may_sleep() else None

    def _live_zones(self, zones, cpu):
        """The thermal zones without those that show the same number at rest and under load: some laptops
        report a fixed one, and it would hide the real sensor or look like heat."""
        out = []
        for name, v in zones:
            z = self.zones.setdefault(name, [v, 0, 0, False])
            z[1] += cpu <= 15
            z[2] += cpu >= 30
            z[3] = z[3] or v != z[0]
            if z[3] or min(z[1], z[2]) < STUCK:
                out.append((name, v))
        return out

    @staticmethod
    def _held(a, b, dt, reasons):
        """Share of the last second each limit held the GPU's clocks down."""
        bits = {"power": winapi.R_POWER, "swtherm": winapi.R_SWTHERM, "hwtherm": winapi.R_HWTHERM,
                "brake": winapi.R_BRAKE}
        out = {}
        for k, bit in bits.items():
            grown = b[k] - a[k] if k in a and k in b else -1
            if 0 <= grown <= 1.5e9 * dt + 5e8:          # believable: no more than the time that passed
                out[k] = round(min(1.0, grown / 1e9 / dt), 2)
            else:
                out[k] = 1.0 if reasons & bit else 0.0
        return out

    @staticmethod
    def _disk(d):
        """The busiest drive: a total over all of them could hide a full one behind an idle one."""
        idle, slow = dict(d.get("disk_idle", ())), dict(d.get("disk_lat", ()))
        one = min([n for n in idle if n != "_Total"] or idle, key=idle.get, default=None)
        moved = _first(d.get("disk_bytes"))
        return {"disk": round(max(0.0, min(100.0, 100 - idle.get(one, 100))), 1), "disk_ms": round(1000 * slow.get(one, 0), 1),
                "disk_bps": None if moved is None else int(moved)}

    @staticmethod
    def _cpu(d):
        meters = {n.lower(): v for n, v in d.get("energy", ())}
        watts = [v / 1000 for n, v in meters.items() if PKG_ENERGY.search(n)]
        if not any(watts):
            watts = [meters[n] / 1000 for n in AMD_ENERGY if meters.get(n)][:1]
        zones = [v / 10 - 273.15 for _, v in d.get("zone_temp", ()) if v > 2732]
        reasons = 0
        for _, v in d.get("zone_reason", ()):
            reasons |= int(v)
        w = sum(watts) if watts else None
        cores = lambda key: {n: v for n, v in d.get(key, ()) if "_Total" not in n}
        mhz, base, perf = cores("core_mhz"), cores("core_base"), cores("cpu_perf")
        if not any(mhz.values()):                       # no "Actual Frequency" here: the rated speed times how much of it is in use
            mhz = {n: v * perf[n] / 100 for n, v in base.items() if n in perf}
        return {"cpu_w": round(w, 1) if w is not None and 0 < w < 400 else None,
                "cpu_c": round(max(zones), 1) if zones and max(zones) < 130 else None,
                "zone_reason": reasons,
                "zone_passive": round(min([v for _, v in d.get("zone_passive", ())] or [100])),
                "cpu_mhz": round(_first(d.get("cpu_mhz"), 0) or (sum(mhz.values()) / len(mhz) if mhz else 0)) or None,
                "cpu_top": round(max(mhz.values(), default=0)) or None,           # the fastest core now
                "cpu_base": round(max(base.values(), default=0)) or None,         # the rated speed, without boost
                "cpu_perf": round(dict(d.get("cpu_perf") or ()).get("_Total", 100)),
                "cpu_limit": round(_first(d.get("cpu_limit"), 100)),
                "cpu_flags": int(_first(d.get("cpu_flags"), 0)),
                "dpc": round(_first(d.get("dpc"), 0), 2)}

    def _modes(self, s):
        """What G-Helper's present mode sets, as far as it says, and Windows' processor boost setting."""
        m = self.gh["mode"] if self.gh else {}
        caps = [c for c in (s["gpu_target"], m.get("gpu_c")) if c]
        return {"mode": m.get("name"), "cpu_lim": m.get("cpu_w"), "cpu_burst": m.get("cpu_burst_w"),
                "gpu_target": min(caps) if caps else None, "gpu_cap": m.get("gpu_mhz"), "eco": self.gh["eco"] if self.gh else False,
                "boost": winapi.cpu_boost(s["ac"])}

    def _via(self, cur):
        """The processor's graphics if the game's screen is wired to them and not to the card that draws the game,
        "" if it's wired to that card, and None if Windows doesn't say, it's a chip of another kind, or the game's own load on either chip isn't known for sure."""
        if not self._sure():
            return None
        at = self.frames.card(cur["device"])
        return "" if at is not None and at == self.nv_luid else self.inside.get(at)

    def _closing(self, game, in_front, procs, load):
        """Has the game closed its window? It can go on running for long after that: Overwatch did for 17 seconds."""
        gone, (known, window) = False, self.windowed
        if in_front:
            self.windowed = (game.pid, game.created), in_front
        elif known == (game.pid, game.created):         # else its window may belong to another program, as with some games from Microsoft's store
            own = {pid for pid, p in procs.items() if self.finder.same(game, p)}
            gone = max(load.get(pid, 0) for pid in own) < 3 and not winapi.has_window(own, window)
        self.unseen = self.unseen + 1 if gone else 0
        return self.unseen >= 2                         # some games close their window for a moment, to open another one

    def _game(self, g, kin, prev, cur, dt, cpu, gpu3d, gpu_other, vram, shared):
        every = lambda of: sum(of.get(pid, 0) for pid in kin)               # all processes of the game
        out = {"pid": g.pid, "exe": g.name, "name": self.finder.title(g),
               "cpu": round(cpu, 2), "gpu": round(min(100, every(gpu3d)), 1),
               "igpu": round(min(100, every(gpu_other)), 1), "vram": int(every(vram)),
               "via": self._via(cur) if cur["shown"] else None, "shared": int(every(shared)), "ram": int(sum(cur["procs"][pid].private for pid in kin)), "thread": None, "fps": None}
        q = prev["procs"].get(g.pid)
        if q is not None and q.created == g.created and q.threads is not None and g.threads:
            grown = [v - q.threads.get(tid, v) for tid, v in g.threads.items()]
            out["thread"] = round(min(1.0, max(grown) / 1e7 / dt), 2)
        steady = cur["shown"] is not None and cur["shown"] == prev["shown"]
        # each output of each graphics chip has its own count: across a change, the difference says nothing
        if steady and cur["source"] == prev["source"] and cur["flips"] is not None and prev["flips"] is not None:
            n = (cur["flips"] - prev["flips"]) & 0xFFFFFFFF
            fps = n / (cur["flips_at"] - prev["flips_at"])
            if fps < TOO_FAST:                          # else the count started anew
                out["fps"] = round(fps, 1)
        return out

    def close(self):
        self.nv.close()
        self.pdh.close()
        if winapi.LINUX:
            self.frames.close()


class Loop(threading.Thread):
    """Reads once a second and hands every sample to `sink` (called on this thread)."""

    def __init__(self, sink, never=(), always=(), every=1.0, on_error=None):
        super().__init__(daemon=True, name="sampler")
        self.sink, self.every, self.never, self.always = sink, every, never, always
        self.on_error = on_error or (lambda e: None)
        self.stop = threading.Event()
        self.sampler = None

    def run(self):
        try:
            self.sampler = Sampler(self.never, self.always)
        except Exception as e:                          # noqa: BLE001 - shown to the user
            self.on_error(e)
            return
        due = time.monotonic()
        failures = 0
        while not self.stop.is_set():
            try:
                s = self.sampler.read()
                if s:
                    self.sink(s, self.sampler.facts())
                    failures = 0
            except Exception as e:                      # noqa: BLE001 - one bad reading must not end the watch
                failures += 1
                self.sampler.prev = None
                if failures in (3, 60):
                    self.on_error(e)
            due = max(due + self.every, time.monotonic() + 0.3)
            self.stop.wait(due - time.monotonic())
        self.sampler.close()
