"""Every reading Headroom takes on Linux: the counterpart of winapi.py, with the same functions, names and units.

Read-only and without root. Nearly everything comes from files that the kernel keeps open to every user. Of other programs,
only `stat` and `statm` are read, which the kernel fills in by itself. What is behind its permission check for debuggers
(`exe`, `io`, `fdinfo`) or comes out of a program's own memory (`cmdline`) is left alone, so a game with anti-cheat is never touched.
The one exception is the command line of Steam's `reaper`, which starts the games: steam.py finds the running game with it.

The window in front, the frame rate and the screens' rates come from the desktop: see screens.py.
Graphics cards from AMD and Intel are named, but not read. What is read of AMD's processors was never tried on one.
"""
import ctypes as C
import glob
import os
import platform
import re
import time

from . import nvml, screens
from .nvml import R_BRAKE, R_HWTHERM, R_IDLE, R_POWER, R_SWTHERM      # noqa: F401 - the rest takes them from here

LINUX = True
CPU = "/sys/devices/system/cpu/"
TICK = 10 ** 7 // (os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100)         # the kernel counts in these; Headroom in 100 ns
PAGE = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096


class Files:
    """Every file is read through here, so that the tests can put made-up ones in their place."""

    def read(self, path, most=1 << 20):
        """The text of a file, "" if it's empty, or None if it isn't there or isn't open to this user."""
        try:
            with open(path, "rb") as f:
                return f.read(most).decode("utf-8", "replace").strip("\0\n ")
        except OSError:
            return None

    def raw(self, path, most=1 << 16):
        """The bytes of a file, or b""."""
        try:
            with open(path, "rb") as f:
                return f.read(most)
        except OSError:
            return b""

    def find(self, pattern):
        """The files that fit, with 10 after 9."""
        return sorted(glob.glob(pattern), key=lambda p: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", p)])

    def names(self, folder):
        try:
            return os.listdir(folder)
        except OSError:
            return []

    def there(self, path):
        return os.path.exists(path)


files = Files()


def _num(path):
    try:
        return int(files.read(path) or "")
    except ValueError:
        return None


def _nums(paths):
    return [v for v in map(_num, paths) if v is not None]


def _tidy(said, most=60):
    """One short line without control characters."""
    return " ".join("".join(c if c.isprintable() else " " for c in said or "").split())[:most]


def system(name, kind="CDLL", **how):
    """Only for Windows' libraries, which vendors.py asks for."""
    raise OSError("%s is a library for Windows" % name)


# ---------------------------------------------------------------- processes

class Proc:
    __slots__ = ("pid", "name", "cpu100ns", "created", "private", "io", "threads", "parent", "typed")

    def __init__(self, pid, name, cpu, created, private, io, threads, parent=0, typed=False):
        self.pid, self.name, self.cpu100ns, self.parent = pid, name, cpu, parent
        self.typed = typed                              # the first program of a terminal: the shell that the user types into
        self.created, self.private, self.io, self.threads = created, private, io, threads


_KERNEL = 0x00200000                                    # PF_KTHREAD: one of the kernel's own threads
_BIG = 50e6                                             # bytes; below this, nobody asks how much memory a program uses


def _stat(said):
    """(name, the other fields) of a `stat` file. The name can have spaces and brackets of its own."""
    a, b = said.find("("), said.rfind(")")
    return said[a + 1:b], said[b + 2:].split()


def processes(threads_of=None):
    """{pid: Proc} for everything running; per-thread times only for `threads_of`."""
    out = {0: Proc(0, "Idle", cpu_times()[0], 0, 0, 0, None)}
    for n in files.names("/proc"):
        said = files.read("/proc/%s/stat" % n) if n.isdigit() else None
        if not said:
            continue                                    # no program, or it has just ended
        try:
            pid, (name, f) = int(n), _stat(said)
            parent, flags, cpu, created, private = int(f[1]), int(f[6]), int(f[11]) + int(f[12]), int(f[19]), int(f[21]) * PAGE
            typed = f[3] == n and f[4] != "0"           # it leads its session, and that has a terminal
            if private >= _BIG:                         # without what it shares with others
                m = (files.read("/proc/%s/statm" % n) or "").split()
                private = max(0, int(m[1]) - int(m[2])) * PAGE if len(m) > 2 else private
        except (IndexError, ValueError):
            continue
        threads = {}
        if pid == threads_of:
            for t in files.names("/proc/%s/task" % n):
                f = _stat(files.read("/proc/%s/task/%s/stat" % (n, t)) or "")[1]
                if len(f) > 12 and (t + f[11] + f[12]).isdigit():
                    threads[int(t)] = (int(f[11]) + int(f[12])) * TICK
        # how much a program reads and writes isn't open to everyone, so it stays 0
        name = "Linux kernel" if flags & _KERNEL else name if name.isprintable() else _tidy(name)
        out[pid] = Proc(pid, name, cpu * TICK, created, private, 0, threads if pid == threads_of else None, parent, typed)
    return out


def process_path(pid):
    """Not asked: the link to a program's file is behind the permission check for debuggers."""
    return ""


def _cpu_line():
    """[user, nice, system, idle, iowait, irq, softirq, steal] over all cores, since the start. Guests are in `user` already."""
    f = (files.read("/proc/stat") or "").split("\n", 1)[0].split()[1:9]
    return [int(x) for x in f] + [0] * (8 - len(f))


def cpu_times():
    """(idle, total) in 100 ns over all cores."""
    f = _cpu_line()
    return (f[3] + f[4]) * TICK, sum(f) * TICK


# ---------------------------------------------------------------- counters

class Counters:
    """What Windows' performance counters give, under the same names and in the same units. What this PC lacks is absent."""
    HOT = 0.2                                           # of the time slowed down by heat; laptops touch their limit for a moment all the time

    def __init__(self):
        self.c = {}
        policies = files.find(CPU + "cpufreq/policy*")
        self.mhz = [(p.rsplit("policy", 1)[1], p + "/scaling_cur_freq") for p in policies]
        self.allowed, self.highest = ([p + "/" + k for p in policies] for k in ("scaling_max_freq", "cpuinfo_max_freq"))
        self.base = self._rated(policies)
        self.heat = self._sensor()
        self.meters = [z for z in files.find("/sys/class/powercap/intel-rapl:*") if z.count(":") == 1       # AMD's processors have it by this name too
                       and (files.read(z + "/name") or "").startswith("package") and files.read(z + "/energy_uj") is not None]
        # The time, and not how often: the kernel counts every short peak as well, even one that cost nothing
        self.slowed = files.find(CPU + "cpu*/thermal_throttle/*_throttle_total_time_ms")
        self.disks = {}
        self.prev = self._grown()

    @staticmethod
    def _rated(policies):
        """[(core, MHz)]: the speed without boost, which not every kernel and processor tells."""
        out = [(p.rsplit("policy", 1)[1], v / 1000) for p in policies for v in _nums([p + "/base_frequency"])]
        out = out or [(p.split("/cpu")[-1].split("/")[0], v) for p in files.find(CPU + "cpu*/acpi_cppc/nominal_freq") for v in _nums([p]) if v]
        name = re.search(r"@ ([\d.]+)GHz", cpu_name())  # Intel's older ones have it in their name
        return out or ([("0", float(name[1]) * 1000)] if name else [])

    @staticmethod
    def _sensor():
        """The file of the processor's own heat sensor: the whole chip, as its maker counts it."""
        for h in files.find("/sys/class/hwmon/hwmon*"):
            wanted = {"coretemp": ("Package id 0",), "k10temp": ("Tdie", "Tctl"), "zenpower": ("Tdie", "Tctl")}.get(files.read(h + "/name"), ())
            labels = {files.read(p): p for p in files.find(h + "/temp*_label")} if wanted else {}
            for w in wanted:
                at = labels.get(w, "").replace("_label", "_input")
                if at and _num(at) is not None:
                    return at
        return None

    def _whole(self, name):
        """Is it a whole drive, and not a part of one, a disc, or something that only looks like a drive?"""
        if name not in self.disks:
            self.disks[name] = not name.startswith("sr") and files.there("/sys/block/%s/device" % name)
        return self.disks[name]

    def _grown(self):
        """What only counts up. The differences between two readings are what matters."""
        disks = {}
        for line in (files.read("/proc/diskstats") or "").split("\n"):
            f = line.split()
            if len(f) > 12 and self._whole(f[2]):       # requests, 512 bytes each, ms of all requests together, ms with any
                n = [int(x) for x in f[3:13]]
                disks[f[2]] = n[0] + n[4], n[2] + n[6], n[3] + n[7], n[9]
        vm = dict(line.split(None, 1) for line in (files.read("/proc/vmstat") or "").split("\n") if " " in line)
        return {"t": time.monotonic(), "cpu": _cpu_line(), "disks": disks, "energy": {z: v for z in self.meters for v in _nums([z + "/energy_uj"])},
                "slowed": {p: v for p in self.slowed for v in _nums([p])},
                # memory that was pushed out and is needed again: programs' own, and files'
                "pages": sum(int(vm.get(k, 0)) for k in ("pswpin", "workingset_refault_file"))}

    def read(self):
        a, b = self.prev, self._grown()
        dt = b["t"] - a["t"]
        out = {"core_mhz": [(n, v / 1000) for n, p in self.mhz for v in _nums([p])], "core_base": self.base}
        if out["core_mhz"]:
            out["cpu_mhz"] = [("_Total", sum(v for _, v in out["core_mhz"]) / len(out["core_mhz"]))]
        heat = _num(self.heat) if self.heat else None
        if heat is not None:
            out["zone_temp"] = [("Processor", heat / 100 + 2731.5)]                 # tenths of a kelvin, as Windows has it
        top, rated = self._ceiling(), max((v for _, v in self.base), default=0)
        if top and rated:
            out["cpu_limit"] = [("_Total", min(100.0, 100 * top / rated))]          # below 100 only if not even the rated speed is allowed
        if dt > 0:
            self.prev = b
            spent = [y - x for x, y in zip(a["cpu"], b["cpu"])]
            if sum(spent) > 0:
                out["dpc"] = [("_Total", 100 * max(0, spent[5] + spent[6]) / sum(spent))]          # drivers' own work
            both = {n: [y - x for x, y in zip(a["disks"][n], v)] for n, v in b["disks"].items() if n in a["disks"]}
            if both:
                out["disk_idle"] = [(n, max(0.0, 100 - v[3] / 10 / dt)) for n, v in both.items()]
                out["disk_lat"] = [(n, v[2] / 1000 / v[0] if v[0] > 0 else 0.0) for n, v in both.items()]
                out["disk_bytes"] = [("_Total", max(0, sum(v[1] for v in both.values())) * 512 / dt)]
            out["pages_in"] = [("_Total", max(0, b["pages"] - a["pages"]) / dt)]
            if max((v - a["slowed"].get(p, v) for p, v in b["slowed"].items()), default=0) >= self.HOT * 1000 * dt:
                out["zone_reason"] = [("Processor", 1)]                             # Windows' number for heat
            watts = [(y - a["energy"][z]) / 1000 / dt for z, y in b["energy"].items()] if a["energy"].keys() == b["energy"].keys() else []
            if watts and min(watts) >= 0:               # below 0: a meter has started again from the beginning
                out["energy"] = [("RAPL_Package%d_PKG" % i, w) for i, w in enumerate(watts)]
        self.c.update(dict.fromkeys(k for k, v in out.items() if v))
        return out

    def _ceiling(self):
        """The highest speed in MHz that Linux' settings allow any core."""
        allowed, highest = _nums(self.allowed), _nums(self.highest)
        share = _num(CPU + "intel_pstate/max_perf_pct")
        if not allowed or not highest:
            return None
        return min(max(allowed), max(highest) * (share if share is not None else 100) / 100) / 1000

    def close(self):
        pass


# ---------------------------------------------------------------- graphics

def _cards():
    """{place on the PCI bus: (maker, device)} of all graphics chips."""
    out = {}
    for d in files.find("/sys/bus/pci/devices/*"):
        if (files.read(d + "/class") or "").startswith("0x03"):
            try:
                out[d.rsplit("/", 1)[1]] = int(files.read(d + "/vendor") or "", 16), int(files.read(d + "/device") or "", 16)
            except ValueError:
                pass
    return out


def _sleeps(place):
    return files.read("/sys/bus/pci/devices/%s/power/runtime_status" % place) in ("suspended", "suspending")


def _luid(place):
    """Two numbers for a place such as 0000:01:00.0, as Windows has two for each card."""
    domain, bus, rest = place.split(":")
    device, part = rest.split(".")
    return int(domain, 16), int(bus, 16) << 8 | int(device, 16) << 3 | int(part, 16)


def _card_name(place, maker, device):
    """The name from the list of hardware that comes with systemd. It is known without asking the card, which may be asleep."""
    said = re.search(r"^E:ID_MODEL_FROM_DATABASE=(.+)$", files.read("/run/udev/data/+pci:" + place) or "", re.M)
    if not said:
        return "%s %04X" % ({0x10DE: "NVIDIA", 0x1002: "AMD", 0x8086: "Intel"}.get(maker, "Unknown"), device)
    sold_as = re.search(r"\[([^\[\]]+)\]$", said[1])    # GB205M [GeForce RTX 5070 Max-Q / Mobile]
    return _tidy(sold_as[1] if sold_as else said[1])


def adapters():
    """[{name, vendor, vram, luid, soft}]. The memory is 0 if it isn't known."""
    return [{"name": _card_name(place, maker, device), "vendor": maker, "luid": _luid(place), "soft": False,
             "vram": 0 if _sleeps(place) else _num("/sys/bus/pci/devices/%s/mem_info_vram_total" % place) or 0}
            for place, (maker, device) in _cards().items()]


class Nvidia(nvml.Nvidia):
    """A card that sleeps isn't asked anything, because that would wake it up. As long as the driver's library is open, it can't even
    fall asleep. So Headroom lets go of a card that has had nothing to do for a while, and comes back when something else has woken it up."""
    IDLE, SETTLE, KEEP = 10, 30, 300                    # seconds: without work, until it's let go; for the driver to put it to sleep; to stay if it doesn't
    resting = False                                     # it sleeps or is about to, and that's why `ok` is False
    mine, left, stay = (), None, 0                      # its places on the PCI bus; when it was let go; until when it isn't

    def __init__(self):
        self.busy, self.resting = time.monotonic(), False       # busy: when it last had something to do
        super().__init__()

    def load(self):
        self.mine = [place for place, (maker, _) in _cards().items() if maker == 0x10DE]
        self.resting = any(map(_sleeps, self.mine))
        if self.resting or not self.mine:
            raise OSError("no NVIDIA card is awake")
        return C.CDLL("libnvidia-ml.so.1")

    def read(self):
        out = super().read()
        if out.get("gpu") != 0:                         # a card that doesn't answer isn't idle either
            self.busy = time.monotonic()
        return out

    def may_sleep(self):
        """Whether Linux lets it sleep at all. A card that has a screen of its own can't."""
        at = ["/sys/bus/pci/devices/" + place for place in self.mine]
        return all(files.read(d + "/power/control") == "auto" for d in at) and not any(
            files.read(p) == "connected" for d in at for p in files.find(d + "/drm/card*/card*-*/status"))

    def rests(self, needed=False):
        """Whether to leave the card alone. To be asked once a second, before `read`. `needed`: a game may be drawing on it."""
        now = time.monotonic()
        if self.ok:
            if needed:                                  # with nothing to do for a while, as in a loading screen, but it can't sleep anyway
                self.busy = now
            if now - self.busy < self.IDLE or now < self.stay or not self.may_sleep():
                return False
            self.close()
            self.resting, self.left = True, now
            return True
        if not self.resting:                            # no card or no driver
            return False
        if any(map(_sleeps, self.mine)):
            self.left = None
            return True
        if needed:
            self.left = None
        if self.left is not None:
            if now - self.left < self.SETTLE:
                return True
            self.stay, self.left = now + self.KEEP, None        # another program keeps it awake, so asking it costs nothing
        self.__init__()
        return self.resting

    def sleeps(self):
        """Is it surely asleep, and not only let go?"""
        return self.resting and self.left is None


# ---------------------------------------------------------------- displays

def display(name=None):
    """(name, graphics chip) of the screen in use. With several, only the desktop knows which one is the main one: (None, "")."""
    on = [p[:-len("/status")] for p in files.find("/sys/class/drm/card*-*/status")
          if files.read(p) == "connected" and files.read(p[:-len("status")] + "enabled") != "disabled"]
    on = [p.rsplit("/", 1)[1] for p in on]
    if name is None and len(on) == 1 or name in on:
        name = name or on[0]
        return name, next((a["name"] for a in adapters() if a["luid"] == _wired_to(name)), "")
    return None, ""


def _wired_to(device):
    """The graphics chip that has this screen, as `adapters` numbers them."""
    said = files.read("/sys/class/drm/%s/device/uevent" % device.split("-")[0]) if device else None
    place = re.search(r"^PCI_SLOT_NAME=(\w+:\w+:\w+\.\w+)$", said or "", re.M)
    return _luid(place[1]) if place else None


def refresh(device=None):
    """(width, height, Hz now, the most Hz that the screen can do at that size), or None if the desktop doesn't say."""
    now = screens.modes()
    here = now.get(device.split("-", 1)[1]) if device else None
    if not here and len(now) == 1:
        here, = now.values()
    if not here:
        return None
    w, h, hz = here
    at = "/sys/class/drm/%s/" % device
    # the kernel lists each size once for every mode that the cable and the chip can carry, too
    listed = (files.read(at + "modes") or "").split("\n").count("%dx%d" % (w, h)) if device else 0
    return w, h, round(hz), max(round(hz), screens.most(files.raw(at + "edid"), w, h, listed) if listed else 0)


def has_window(pids, main=None):
    return True                                         # a game is over when it ends


class FrameCounter(screens.Frames):
    """The window in front and its frames, and which chip a screen is wired to."""
    card = source = staticmethod(_wired_to)

    def window_monitor(self, window):
        """(screen, True): the frames belong to the window here, so they are the game's even if it doesn't fill the screen."""
        on = [p for p in files.find("/sys/class/drm/card*-%s/status" % glob.escape(self.screen(window) or "?")) if files.read(p) == "connected"]
        return on[0].split("/")[-2] if len(on) == 1 else "", True


# ---------------------------------------------------------------- power, memory, settings

def power():
    out, plugs, amount, cells = {"ac": True, "batt": None, "saver": False, "batt_w": None}, [], [], []
    for s in files.find("/sys/class/power_supply/*"):
        if files.read(s + "/scope") == "Device":        # a mouse or a headset
            continue
        kind, doing = files.read(s + "/type"), files.read(s + "/status")
        if kind in ("Mains", "USB"):
            plugs.append((_num(s + "/online") or 0) > 0)        # 2: the laptop chooses the voltage by itself
        elif kind == "Battery":
            cells.append(doing)
            amount += _nums([s + "/capacity"])
            volt, amp, watt = (_num(s + "/" + k) for k in ("voltage_now", "current_now", "power_now"))
            w = abs(watt) / 1e6 if watt is not None else abs(volt * amp) / 1e12 if volt is not None and amp is not None else 0.0
            out["batt_w"] = (out["batt_w"] or 0.0) + {"Discharging": -w, "Charging": w}.get(doing, 0.0)     # below 0: draining
    # A USB-C port with nothing in it counts as a charger that isn't plugged in, and desktop PCs have such ports too
    if cells:
        out["ac"] = any(plugs) or ("Charging" in cells if plugs else "Discharging" not in cells)
    if amount:
        out["batt"] = round(sum(amount) / len(amount))
    return out


def memory():
    m = {k: int(v) * 1024 for k, v in re.findall(r"^(\w+):\s+(\d+) kB", files.read("/proc/meminfo") or "", re.M)}
    get = lambda k: m.get(k, 0)
    room = get("MemTotal") + get("SwapTotal")
    # Linux promises programs as much as they like, so what counts is how much of memory and swap is in use
    return {"ram_total": get("MemTotal"), "ram_free": get("MemAvailable"),
            "commit": 100 * (room - get("MemAvailable") - get("SwapFree")) / room if room else 0}


OVERLAYS = {}                                           # Windows' power modes, which only G-Helper's settings name
MODES = {"low-power": "Low power", "quiet": "Quiet", "cool": "Cool", "balanced": "Balanced", "balanced-performance": "Balanced performance",
         "performance": "Performance", "max-power": "Maximum power", "custom": "Custom"}


def power_mode():
    """The laptop's own power mode, the one that desktops and the maker's key change."""
    said = files.read("/sys/firmware/acpi/platform_profile") or ""
    return MODES.get(said, _tidy(said, 30))


def cpu_boost(ac=True):
    """0: the processor may not run faster than rated. 1: it may. None: unknown."""
    off = _num(CPU + "intel_pstate/no_turbo")
    if off is not None:
        return 0 if off else 1
    on = _nums([CPU + "cpufreq/boost"]) or _nums(files.find(CPU + "cpufreq/policy*/boost"))
    return max(on) if on else None


def cpu_name():
    name = re.search(r"^model name\s*:\s*(.+)$", files.read("/proc/cpuinfo", 4096) or "", re.M)
    return _tidy(name[1], 80) if name else ""


def model():
    """Maker and model of this PC, as its firmware says. The serial numbers are open to root only, and aren't asked for."""
    out = []
    for n in ("sys_vendor", "product_name", "product_version", "product_family"):
        s = _tidy(files.read("/sys/class/dmi/id/" + n))
        if s and s.lower() not in " ".join(out).lower():
            out.append(s)
    return " ".join(out)[:120]


_SOLDERED, _SLOTTED = ("Chip", "TSOP", "Row Of Chips", "Die"), ("DIMM", "SODIMM")
_NO_MEMORY = ("ROM", "Flash", "EEPROM", "FEPROM", "EPROM", "Logical non-volatile device")
_UNCLEAR = ("Other", "Unknown", "Reserved", "<OUT OF SPEC>")


def memory_sticks():
    """(sticks, slots) as sticks.layout gives them. The firmware's own list is open to root only, but systemd reads it at every
    start and keeps the result here. It has serial numbers, makers and part numbers too: these are passed over."""
    said = files.read("/run/udev/data/+dmi:id") or ""
    slots = {}
    for n, k, v in re.findall(r"^E:MEMORY_DEVICE_(\d+)_(PRESENT|SIZE|FORM_FACTOR|TYPE|DATA_WIDTH|SPEED_MTS|CONFIGURED_SPEED_MTS)=(.*)$", said, re.M):
        slots.setdefault(int(n), {})[k] = v
    counted = re.search(r"^E:MEMORY_ARRAY_NUM_DEVICES=(\d+)$", said, re.M)
    out, sure = [], bool(counted) and int(counted[1]) == len(slots)
    for _, s in sorted(slots.items()):
        if s.get("PRESENT") == "0":
            continue
        kind, form = s.get("TYPE", ""), s.get("FORM_FACTOR", "")
        if kind in _NO_MEMORY or not s.get("SIZE", "").isdigit() or not int(s["SIZE"]):
            sure = False
            continue
        number = lambda k: int(s[k]) if s.get(k, "").isdigit() and int(s[k]) else None
        # LPDDR is soldered, except on the new modules (LPCAMM2), a form that systemd's list doesn't know
        fixed = form in _SOLDERED or kind.startswith(("LPDDR", "HBM")) and form not in _SLOTTED + _UNCLEAR
        out.append({"gb": int(s["SIZE"]) / 2 ** 30, "type": "" if kind in _UNCLEAR else _tidy(kind, 20), "width": number("DATA_WIDTH"),
                    "soldered": True if fixed else False if form in _SLOTTED else None,
                    "rated": number("SPEED_MTS"), "runs": number("CONFIGURED_SPEED_MTS")})
    return out, len(slots) if sure and slots else None


def read_shared(path, most=1 << 20):
    """The bytes of another program's file."""
    with open(path, "rb") as f:
        out = f.read(most)
    if len(out) >= most:
        raise OSError("file larger than %d bytes: %s" % (most, path))
    return out


def fixed_drives():
    return []


def _which():
    """"CachyOS, kernel 7.4.1-2-cachyos"."""
    name = re.search(r'^PRETTY_NAME="?([^"\n]*)"?$', files.read("/etc/os-release") or "", re.M)
    return "%s, kernel %s" % (_tidy(name[1], 40) if name else "Linux", _tidy(platform.release(), 40))


def settings():
    """Settings that matter to games. Slow-changing: read once in a while."""
    dev, card = display()
    return {"display": dev, "display_card": card, "refresh": refresh(dev), "power_mode": power_mode(), "linux": _which(),
            "desktop": _tidy(os.environ.get("XDG_CURRENT_DESKTOP"), 40), "mode_key": "Fn+Q" if re.search(r"LENOVO.*\b(Legion|LOQ)\b", model(), re.I) else "",
            "dynamic_boost": dynamic_boost(), "boost_service": boost_service(),
            "memory_integrity": False, "background_recording": False, "cpu_name": cpu_name(), "cores": os.cpu_count() or 1}


def dynamic_boost():
    """Is NVIDIA's service running that gives a laptop's card more power while the processor needs less?"""
    return any(p.name == "nvidia-powerd" for p in processes().values())


def boost_service():
    """Could that service be started? Some systems bring the program along, but leave its service file among the documentation, such as Ubuntu 24.04.
    One that someone has switched off for good (masked) is empty."""
    return any(files.read(p) for p in ("/usr/lib/systemd/system/nvidia-powerd.service", "/etc/systemd/system/nvidia-powerd.service"))


def details():
    """What only the report for Linux tells: {name: value}. As everywhere in the report: no serial numbers, people, programs or games."""
    first = CPU + "cpufreq/policy0/"
    said = lambda *paths: ", ".join(_tidy(v) for v in map(files.read, paths) if v)
    zone, others = "/sys/class/powercap/intel-rapl:0", []
    limits = ["%s %.0f W" % (_tidy(files.read(p)), v / 1e6) for p in files.find(zone + "/constraint_*_name") for v in _nums([p.replace("_name", "_power_limit_uw")])]
    for a in files.find("/sys/class/firmware-attributes/*/attributes/*"):
        maker, name = a.split("/")[-3], a.split("/")[-1]
        if maker.startswith(("lenovo-wmi", "asus-armoury")) and re.match(r"ppt_|nv_|gpu_(nv_|temp|mode|mux)|cpu_temp", name):
            now, low, high = (_num(a + "/" + k) for k in ("current_value", "min_value", "max_value"))
            others.append("%s %s%s" % (name, now, " (%s to %s)" % (low, high) if None not in (low, high) and low < high else ""))
    most = lambda what: max(_nums(files.find(CPU + "cpu*/thermal_throttle/" + what)), default=None)
    held = ["%s %d times%s" % (k, n, ", %.1f s in all" % (ms / 1000) if ms is not None else "") for k, n, ms in (
        (k, most(k + "_throttle_count"), most(k + "_throttle_total_time_ms")) for k in ("core", "package")) if n is not None]
    meter = files.read(zone + "/name") is not None and ("open" if files.read(zone + "/energy_uj") is not None else "closed to users")
    cards = ["%s: %s" % ({0x10DE: "NVIDIA", 0x1002: "AMD", 0x8086: "Intel"}.get(maker, "another maker"), "asleep" if _sleeps(place) else "awake")
             for place, (maker, _) in _cards().items()]
    return {k: v for k, v in (
        ("Desktop", _tidy(", ".join(filter(None, map(os.environ.get, ("XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE")))))),
        ("NVIDIA driver", said("/sys/module/nvidia/version")),
        ("NVIDIA's Dynamic Boost service", files.there("/sys/module/nvidia") and ("running" if dynamic_boost() else "not running" if boost_service() else "not set up")),
        ("Cards", ", ".join(cards)),
        ("Clock driver", said(first + "scaling_driver", first + "scaling_governor", first + "energy_performance_preference")),
        ("Power modes", said("/sys/firmware/acpi/platform_profile_choices")),
        ("Processor's power meter", meter),
        ("Processor's power limits", ", ".join(limits)),
        ("Laptop's own limits", ", ".join(others)),
        ("Slowed by heat since the start", "; ".join(held))) if v}


def lower_own_priority():
    """Give way to the game: this process only."""
    try:
        os.nice(5)
    except (AttributeError, OSError):
        pass
