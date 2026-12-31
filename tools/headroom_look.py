#!/usr/bin/env python3
"""A first look at what Headroom could read on a Linux laptop. Run it as yourself, never with sudo:

    python3 headroom_look.py

It waits 15 seconds, so that you can switch to a game, then counts the game's frames for 10 seconds and prints a report.

It only reads. It changes nothing, saves nothing, sends nothing, and starts no other program. What it reads:
- files that Linux keeps open to every user: the laptop's model and parts, load, clocks, heat, power, and power modes
- NVIDIA's own library, for the graphics card (and only if the card is awake)
- the desktop: the size of the windows, which one is in front, and how many frames each one shows. Not what is in them
The report names no user, computer, game, file, or serial number, and no program except the desktop and MangoHud.
"""
import ctypes as C
import glob
import os
import platform
import re
import select
import socket
import struct
import sys
import time

WAIT, COUNT = 15, 10                    # seconds to switch to the game, and to count its frames


class Files:
    """Every file is read through here, so that the tests can put made-up ones in their place."""

    def read(self, path):
        """The text of a file, "" if it's empty, or None if it isn't there or isn't open to this user."""
        try:
            with open(path, "rb") as f:
                return f.read(1 << 20).decode("utf-8", "replace").strip("\0\n ")
        except OSError:
            return None

    def find(self, pattern):
        return sorted(glob.glob(pattern), key=lambda p: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", p)])

    def there(self, path):
        return os.path.exists(path)


def tidy(v, most=70):
    """One short line without control characters."""
    return " ".join("".join(c if c.isprintable() else " " for c in v).split())[:most]


def num(files, path, by=1):
    v = files.read(path)
    try:
        return None if v is None else int(v) / by
    except ValueError:
        return None


def show(v, unit="", digits=0):
    return "can't be read" if v is None else "%.*f%s" % (digits, v, unit)


# ---------------------------------------------------------------- the laptop and its parts

def system(f):
    said = dict(re.findall(r'^(\w+)="?([^"\n]*)"?$', f.read("/etc/os-release") or "", re.M))
    env = os.environ.get
    dmi = [f.read("/sys/class/dmi/id/" + n) or "" for n in ("sys_vendor", "product_name", "product_version", "product_family")]
    try:
        import _tkinter                                 # noqa: F401 - Python can have this part without the library that it needs
        window = "yes"
    except ImportError:
        window = "no"
    return [("Linux", said.get("PRETTY_NAME", "")), ("Kernel", platform.release()),
            ("Desktop", "%s, %s" % (env("XDG_CURRENT_DESKTOP", "unknown"), env("XDG_SESSION_TYPE", "unknown"))),
            ("Inside gamescope", "yes" if env("GAMESCOPE_WAYLAND_DISPLAY") else "no"),
            ("Python", "%s, tkinter: %s" % (platform.python_version(), window)),
            ("C library", " ".join(platform.libc_ver())),
            ("Model", tidy(" / ".join(dict.fromkeys(x for x in dmi if x)), 160)),
            ("NVIDIA driver", f.read("/sys/module/nvidia/version") or "not loaded"),       # known without asking the card, which may be asleep
            ("MangoHud", "installed" if f.there("/usr/bin/mangohud") else "not found")]


def processor(f):
    cpu, base = f.read("/proc/cpuinfo") or "", "/sys/devices/system/cpu/"
    name = re.search(r"^model name\s*:\s*(.+)$", cpu, re.M)
    policies = f.find(base + "cpufreq/policy*")
    top = lambda file, by=1000: max((v for v in (num(f, p + "/" + file, by) for p in policies) if v is not None), default=None)
    heat = {k: [v for v in (num(f, p) for p in f.find(base + "cpu*/thermal_throttle/" + k)) if v is not None]
            for k in ("core_throttle_count", "package_throttle_count", "package_throttle_total_time_ms", "package_power_limit_count")}
    rows = [("Name", name and name[1]), ("Threads", str(len(re.findall(r"^processor\s*:", cpu, re.M)))),
            ("Clock driver", f.read(base + "cpufreq/policy0/scaling_driver")),
            ("Clock mode", "%s, %s" % (f.read(base + "cpufreq/policy0/scaling_governor"), f.read(base + "cpufreq/policy0/energy_performance_preference"))),
            ("Highest clock now", "%s, by the hardware's count %s" % (show(top("scaling_cur_freq"), " MHz"), show(top("cpuinfo_avg_freq"), " MHz"))),
            ("Rated clock", "%s (base_frequency), %s (acpi_cppc)" % (show(top("base_frequency"), " MHz"), show(num(f, base + "cpu0/acpi_cppc/nominal_freq"), " MHz"))),
            ("Highest allowed clock", "%s of %s" % (show(top("scaling_max_freq"), " MHz"), show(top("cpuinfo_max_freq"), " MHz"))),
            ("Boost switches", "no_turbo %s, boost %s, max_perf_pct %s" % tuple(show(num(f, base + p)) for p in (
                "intel_pstate/no_turbo", "cpufreq/boost", "intel_pstate/max_perf_pct")))]
    return rows + [("Slowed by heat: " + k, "highest %d" % max(v)) for k, v in heat.items() if v]


def power(f):
    rows = []
    for zone in f.find("/sys/class/powercap/*:*"):
        name = f.read(zone + "/name")
        if name is None or os.path.basename(zone).count(":") > 1:       # not the parts of a processor
            continue
        limits = ["%s %s" % (f.read(c), show(num(f, c.replace("_name", "_power_limit_uw"), 1e6), " W")) for c in f.find(zone + "/constraint_*_name")]
        rows.append(("Meter %s (%s)" % (name, os.path.basename(zone)), "%s; limits: %s" % (
            "energy open to everyone" if f.read(zone + "/energy_uj") is not None else "energy closed to users", ", ".join(limits) or "none")))
    rows.append(("Power mode", "%s of: %s" % (f.read("/sys/firmware/acpi/platform_profile"), f.read("/sys/firmware/acpi/platform_profile_choices"))))
    for p in f.find("/sys/class/platform-profile/*"):
        rows.append(("Power mode from " + str(f.read(p + "/name")), "%s of: %s" % (f.read(p + "/profile"), f.read(p + "/choices"))))
    for a in f.find("/sys/class/firmware-attributes/*/attributes/*"):
        maker, name = a.split("/")[-3], a.split("/")[-1]
        if maker.startswith(("lenovo-wmi", "asus-armoury")) and re.match(r"ppt_|nv_|gpu_(nv_|temp|mode|mux)|cpu_temp|dgpu_(enable|disable|boost)", name):
            rows.append(("%s: %s" % (maker, name), "now %s, normal %s, from %s to %s" % tuple(
                f.read("%s/%s" % (a, k)) for k in ("current_value", "default_value", "min_value", "max_value"))))
    for s in f.find("/sys/class/power_supply/*"):
        if f.read(s + "/scope") == "Device":                            # a mouse or a headset
            continue
        volt, amp, watt = (num(f, s + "/" + k, 1e6) for k in ("voltage_now", "current_now", "power_now"))
        watt = watt if watt is not None else volt * amp if volt is not None and amp is not None else None
        rows.append((str(f.read(s + "/type")), "online %s" % f.read(s + "/online") if f.read(s + "/online") is not None else
                     "%s, %s%%, %s" % (f.read(s + "/status"), f.read(s + "/capacity"), show(watt, " W", 1))))
    return rows


def heat(f):
    rows, others = [], []
    for h in f.find("/sys/class/hwmon/hwmon*"):
        name, seen = str(f.read(h + "/name")), []
        if not re.match(r"coretemp|k10temp|zenpower|amdgpu|i915|xe|acpitz|lenovo|legion|ideapad|yoga|asus|thinkpad", name):
            others.append(name)
            continue
        for p in f.find(h + "/*"):
            m = re.fullmatch(r"(temp|power|fan|energy|freq)(\d+)_(input|average|cap|cap_max|max)", os.path.basename(p))
            v = num(f, p, {"temp": 1000, "power": 1e6, "fan": 1, "energy": 1e6, "freq": 1e6}[m[1]]) if m else None
            if v is not None and not (m[3] == "max" and m[1] == "temp"):
                what = f.read("%s/%s%s_label" % (h, m[1], m[2])) or m[1] + m[2]
                seen.append("%s%s %.0f" % (what, "" if m[3] == "input" else " " + m[3], v))
        # one line for all cores of one kind is enough
        cores = [s for s in seen if s.startswith("Core ")]
        seen = [s for s in seen if s not in cores] + (["%d cores, highest %s" % (len(cores), max(float(s.split()[-1]) for s in cores))] if cores else [])
        rows.append((name, ", ".join(seen) or "nothing"))
    return rows + [("Others", ", ".join(others) or "none")]


def memory(f):
    info = dict(re.findall(r"^(\w+):\s+(\d+) kB", f.read("/proc/meminfo") or "", re.M))
    gb = lambda k: show(int(info[k]) / 2 ** 20 if k in info else None, " GB", 1)
    rows = [("Memory", "%s, %s free" % (gb("MemTotal"), gb("MemAvailable")))]
    # systemd reads the firmware's list of the sticks at every start and keeps it here. It has serial numbers too: they are left out
    kept = f.read("/run/udev/data/+dmi:id")
    slots = {}
    for n, k, v in re.findall(r"^E:MEMORY_DEVICE_(\d+)_(PRESENT|SIZE|FORM_FACTOR|TYPE|DATA_WIDTH|CONFIGURED_SPEED_MTS)=(.*)$", kept or "", re.M):
        slots.setdefault(int(n), {})[k] = v
    for n, s in sorted(slots.items()):
        size = "%.0f GB" % (int(s["SIZE"]) / 2 ** 30) if s.get("SIZE", "").isdigit() else "size unknown"
        rows.append(("Slot %d" % n, "empty" if s.get("PRESENT") == "0" else tidy(" ".join(
            [size] + [s[k] for k in ("TYPE", "FORM_FACTOR") if k in s] + [t % s[k] for k, t in (("DATA_WIDTH", "%s bits"), ("CONFIGURED_SPEED_MTS", "%s MT/s")) if k in s]))))
    if not slots:
        rows.append(("Memory sticks", "not in systemd's list" if kept is not None else "systemd's list can't be read"))
    return rows + [("Waiting for processor, memory, drives", ", ".join(
        "%s %s" % (k, "yes" if f.read("/proc/pressure/" + k) is not None else "no") for k in ("cpu", "memory", "io")) + " (can be read)")]


# ---------------------------------------------------------------- graphics

def cards(f):
    rows = []
    for c in f.find("/sys/class/drm/card*"):
        if not re.fullmatch(r"card\d+", os.path.basename(c)):
            continue
        said = dict(re.findall(r"^(\w+)=(.*)$", f.read(c + "/device/uevent") or "", re.M))
        state = f.read(c + "/device/power/runtime_status")
        screens = [os.path.basename(p).split("-", 1)[1] for p in f.find(c + "-*") if f.read(p + "/status") == "connected"]
        rows.append(("Card %s" % os.path.basename(c)[4:], "%s, id %s, %s, screens: %s" % (
            said.get("DRIVER"), said.get("PCI_ID"), state, ", ".join(screens) or "none")))
        found = []
        if state != "suspended":                        # nothing is asked of a card that sleeps
            for p in ("device/gpu_busy_percent", "device/mem_info_vram_used", "device/mem_info_vram_total", "gt/gt0/rps_act_freq_mhz", "gt/gt0/rps_RP0_freq_mhz",
                      "gt/gt0/throttle_reason_status", "device/tile0/gt0/freq0/act_freq", "device/tile0/gt0/freq0/rp0_freq", "device/tile0/gt0/freq0/throttle/reasons"):
                v = f.read(c + "/" + p)
                if v is not None:
                    found.append("%s %s" % (p.split("/")[-1], tidy(v)))
        if found:
            rows.append(("  its files", ", ".join(found)))
        for p in f.find(c + "-*"):
            if f.read(p + "/status") == "connected":
                rows.append(("  screen " + os.path.basename(p).split("-", 1)[1], "largest picture %s" % ((f.read(p + "/modes") or "unknown").split("\n")[0])))
    return rows


class _Field(C.Structure):
    _fields_ = [("id", C.c_uint), ("scope", C.c_uint), ("ts", C.c_longlong), ("lat", C.c_longlong), ("vtype", C.c_uint), ("ret", C.c_uint), ("val", C.c_ulonglong)]


def nvidia(f, load=lambda: C.CDLL("libnvidia-ml.so.1")):
    mine = [os.path.dirname(p) for p in f.find("/sys/bus/pci/devices/*/vendor") if f.read(p) == "0x10de"]
    mine = [d for d in mine if (f.read(d + "/class") or "").startswith("0x03")]
    if not mine:
        return [("NVIDIA", "no card")]
    if all(f.read(d + "/power/runtime_status") == "suspended" for d in mine):
        return [("NVIDIA", "the card is asleep, so it wasn't asked. It's awake while a game runs on it")]
    try:
        n = load()
    except OSError:
        return [("NVIDIA", "the driver's library isn't there")]
    if n.nvmlInit_v2():
        return [("NVIDIA", "the driver's library doesn't start")]
    try:
        h = C.c_void_p()
        if n.nvmlDeviceGetHandleByIndex_v2(0, C.byref(h)):
            return [("NVIDIA", "the library finds no card")]

        def one(name, *args, by=1):
            v = C.c_uint()
            fn = getattr(n, name, None)
            return v.value / by if fn and fn(h, *args, C.byref(v)) == 0 else None

        def words(fn, *args):
            b = C.create_string_buffer(96)
            return b.value.decode(errors="replace") if getattr(n, fn)(*args, b, 96) == 0 else "can't be read"
        lo, hi, util, mem, why = C.c_uint(), C.c_uint(), (C.c_uint * 2)(), (C.c_ulonglong * 3)(), C.c_ulonglong()
        limits = n.nvmlDeviceGetPowerManagementLimitConstraints(h, C.byref(lo), C.byref(hi)) == 0
        used, room = n.nvmlDeviceGetUtilizationRates(h, util) == 0, n.nvmlDeviceGetMemoryInfo(h, mem) == 0
        ask = getattr(n, "nvmlDeviceGetCurrentClocksEventReasons", None) or getattr(n, "nvmlDeviceGetCurrentClocksThrottleReasons", None)
        reasons = "0x%x" % why.value if ask and ask(h, C.byref(why)) == 0 else "can't be read"
        def fields(*ids):
            arr = (_Field * len(ids))(*(_Field(id=i) for i in ids))
            good = n.nvmlDeviceGetFieldValues(h, len(ids), arr) == 0
            return [x.val if good and x.ret == 0 else None for x in arr]
        timers = zip(("power", "heat", "strong heat", "brake"), fields(74, 269, 270, 271))
        # on some laptops, the average is said to be far too low
        average, moment = (None if v is None else (v & 0xFFFFFFFF) / 1000 for v in fields(185, 186))
        return [("Card", "%s, driver %s" % (words("nvmlDeviceGetName", h), words("nvmlSystemGetDriverVersion"))),
                ("Load", show(util[0] if used else None, "%")),
                ("Power", "%s of %s (normal %s, highest %s)" % (show(one("nvmlDeviceGetPowerUsage", by=1000), " W", 1), show(one("nvmlDeviceGetEnforcedPowerLimit", by=1000), " W"),
                                                              show(one("nvmlDeviceGetPowerManagementDefaultLimit", by=1000), " W"), show(hi.value / 1000 if limits else None, " W"))),
                ("Power, two ways", "average of a second %s, this moment %s" % (show(average, " W", 1), show(moment, " W", 1))),
                ("Temperature", "%s, its own target %s, highest %s" % (show(one("nvmlDeviceGetTemperature", 0), " °C"), show(one("nvmlDeviceGetTemperatureThreshold", 7), " °C"),
                                                                       show(one("nvmlDeviceGetTemperatureThreshold", 3), " °C"))),
                ("Clock", "%s of %s" % (show(one("nvmlDeviceGetClockInfo", 0), " MHz"), show(one("nvmlDeviceGetMaxClockInfo", 0), " MHz"))),
                ("Video memory", "%s of %s" % (show(mem[2] / 2 ** 30, " GB", 1), show(mem[0] / 2 ** 30, " GB", 1)) if room else "can't be read"),
                ("Slowed down by", reasons),
                ("Slowdown timers", ", ".join("%s %s" % (k, "no" if v is None else "yes") for k, v in timers))]
    finally:
        n.nvmlShutdown()


# ---------------------------------------------------------------- screens, as a Wayland desktop tells them

def local(path):
    """A connection to a program on this computer. There's no other kind in this file."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(5)
    try:
        s.connect(path)
    except OSError:
        s.close()
        raise
    return s


def wayland():
    name = os.environ.get("WAYLAND_DISPLAY")
    if not name:
        return [("Screens", "not a Wayland desktop")]
    s = local(os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), name))
    try:
        return outputs(s)
    finally:
        s.close()


def outputs(s):
    """Reads each screen's present mode, and whether the desktop could tell more."""
    text = lambda t: struct.pack("<I", len(t) + 1) + t + b"\0" * (4 - len(t) % 4)
    send = lambda to, op, body: s.sendall(struct.pack("<IHH", to, op, 8 + len(body)) + body)
    send(1, 1, struct.pack("<I", 2))                    # everything that the desktop offers, as object 2
    send(1, 0, struct.pack("<I", 3))                    # and a sign when that's all
    buf, offers, modes, last, ends = b"", {}, {}, 3, {3}
    while ends:
        while len(buf) < 8 or len(buf) < struct.unpack_from("<H", buf, 6)[0]:
            more = s.recv(65536)
            if not more:
                raise OSError("the desktop closed the connection")
            buf += more
        who, op, size = struct.unpack_from("<IHH", buf)
        if size < 8:
            raise ValueError("not Wayland")
        body, buf = buf[8:size], buf[size:]
        if who == 2 and op == 0:
            number, long = struct.unpack_from("<II", body)
            kind = body[8:8 + long - 1].decode(errors="replace")
            version, = struct.unpack_from("<I", body, 8 + (long + 3) // 4 * 4)
            offers[kind] = version
            if kind == "wl_output":
                last += 1
                modes[last] = []
                send(2, 0, struct.pack("<I", number) + text(b"wl_output") + struct.pack("<II", 1, last))
        elif who in modes and op == 1:
            flags, w, h, rate = struct.unpack_from("<Iiii", body)
            modes[who].append("%d x %d at %.2f Hz%s" % (w, h, rate / 1000, "" if flags & 1 else " (not in use)"))
        elif who == 1 and op == 0:
            raise OSError("the desktop refused")
        elif who in ends:
            ends.discard(who)
            if who == 3 and modes:                      # the screens answer after the first sign: ask for a second one
                last += 1
                ends.add(last)
                send(1, 0, struct.pack("<I", last))
    more = [k for k in offers if re.search(r"output_(management|device)|toplevel|presentation", k)]
    return [("Screen %d" % (i + 1), ", ".join(m) or "no mode") for i, m in enumerate(modes.values())] + [("The desktop also offers", ", ".join(sorted(more)) or "nothing of use")]


# ---------------------------------------------------------------- windows and their frames, as the X server tells them

class X:
    """Just enough of the X protocol to ask about windows. `s` is a connected socket."""

    def __init__(self, s, auth=(b"", b"")):
        self.s, self.buf, self.seq, self.events, self.ids = s, b"", 0, [], 0
        pad = lambda b: b + b"\0" * (-len(b) % 4)
        self.pad = pad
        s.sendall(struct.pack("<BxHHHHxx", 0x6C, 11, 0, len(auth[0]), len(auth[1])) + pad(auth[0]) + pad(auth[1]))
        ok, _, _, _, long = struct.unpack("<BBHHH", self._take(8))
        body = self._take(4 * long)
        if ok != 1:
            raise PermissionError("the X server refused")
        self.release, self.base, _, _, maker, _, _, formats = struct.unpack_from("<IIIIHHBB", body)
        self.root, = struct.unpack_from("<I", body, 32 + (maker + 3) // 4 * 4 + 8 * formats)

    def _take(self, n):
        while len(self.buf) < n:
            more = self.s.recv(65536)
            if not more:
                raise OSError("the X server closed the connection")
            self.buf += more
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _next(self):
        m = self._take(32)
        if m[0] == 1 or m[0] & 0x7F == 35:              # answers and the newer kind of event can be longer
            m += self._take(4 * struct.unpack_from("<I", m, 4)[0])
        return m

    def tell(self, op, extra, body=b""):
        body = self.pad(body)
        self.s.sendall(struct.pack("<BBH", op, extra, 1 + len(body) // 4) + body)
        self.seq = self.seq + 1 & 0xFFFF

    def ask(self, op, extra, body=b""):
        """The answer, or None if the server reports an error, such as for a window that has just closed."""
        self.tell(op, extra, body)
        while True:
            m = self._next()
            if m[0] in (0, 1):
                if struct.unpack_from("<H", m, 2)[0] == self.seq:
                    return m if m[0] else None
            else:
                self.events.append(m)

    def waiting(self, until):
        """The events until that time, as they come."""
        while True:
            while self.events:
                yield self.events.pop(0)
            if len(self.buf) < 32:
                left = until - time.monotonic()
                if left <= 0 or not select.select([self.s], [], [], left)[0]:
                    return
            m = self._next()
            if m[0] > 1:
                yield m

    def extension(self, name):
        m = self.ask(98, 0, struct.pack("<Hxx", len(name)) + name)
        return m[9] if m and m[8] else None

    def atom(self, name):
        m = self.ask(16, 1, struct.pack("<Hxx", len(name)) + name)
        return struct.unpack_from("<I", m, 8)[0] if m else 0

    def number(self, window, atom):
        """The first number of a window's property, or None."""
        m = self.ask(20, 0, struct.pack("<IIIII", window, atom, 0, 0, 1)) if atom else None
        return struct.unpack_from("<I", m, 32)[0] if m and m[1] == 32 and len(m) >= 36 else None

    def children(self, window):
        m = self.ask(15, 0, struct.pack("<I", window))
        return struct.unpack_from("<%dI" % struct.unpack_from("<H", m, 16)[0], m, 32) if m else ()

    def size(self, window):
        """(width, height) of a window that is on the screen, or None."""
        a, g = self.ask(3, 0, struct.pack("<I", window)), self.ask(14, 0, struct.pack("<I", window))
        if not a or not g or struct.unpack_from("<H", a, 12)[0] != 1 or a[26] != 2:
            return None
        return struct.unpack_from("<HH", g, 16)

    def pid(self, window, res):
        """The process that a window belongs to, by the server's own knowledge."""
        m = self.ask(res, 4, struct.pack("<III", 1, window, 2)) if res else None
        if not m or len(m) < 48 or struct.unpack_from("<I", m, 40)[0] != 4:
            return None
        return struct.unpack_from("<I", m, 44)[0]


def cookies(raw, number):
    """(name, secret) for this display from the file that X programs prove themselves with. Never shown."""
    out, at = [], 0
    try:
        while at < len(raw):
            at += 2
            parts = []
            for _ in range(4):
                long, = struct.unpack_from(">H", raw, at)
                parts.append(raw[at + 2:at + 2 + long])
                at += 2 + long
            if parts[1] in (b"", number) and parts[2] == b"MIT-MAGIC-COOKIE-1":
                out.append((parts[2], parts[3]))
    except struct.error:
        pass
    return out


def x_server():
    m = re.fullmatch(r"(?:unix)?:(\d+)(?:\.\d+)?", os.environ.get("DISPLAY", ""))
    if not m:
        raise OSError("no X server on this computer")
    try:
        with open(os.environ.get("XAUTHORITY") or os.path.expanduser("~/.Xauthority"), "rb") as f:
            known = cookies(f.read(1 << 16), m[1].encode())
    except OSError:
        known = []
    for auth in known + [(b"", b"")]:
        s = None
        for path in ("/tmp/.X11-unix/X" + m[1], "\0/tmp/.X11-unix/X" + m[1]):
            try:
                s = local(path)
                break
            except OSError:
                pass
        if not s:
            raise OSError("the X server doesn't answer")
        try:
            return X(s, auth)
        except PermissionError:
            s.close()
    raise PermissionError("the X server refused")


def _stat(f, path):
    """(parent, processor time in ticks, start) of a process or thread, from the line that is open to every user."""
    v = (f.read(path) or "").rpartition(")")[2].split()
    return (int(v[1]), int(v[11]) + int(v[12]), v[19]) if len(v) > 19 else None


def by_steam(f, pid):
    """Whether Steam started this process: its small helper `reaper` stands above every game."""
    for _ in range(40):
        s = _stat(f, "/proc/%d/stat" % pid) if pid and pid > 1 else None
        if not s:
            return False
        if f.read("/proc/%d/comm" % pid) == "reaper" and "SteamLaunch" in (f.read("/proc/%d/cmdline" % pid) or ""):
            return True
        pid = s[0]
    return False


def work(f, pid):
    """(whole processor busy, whole, {thread: ticks}) now."""
    all_ = [int(v) for v in (f.read("/proc/stat") or "").split("\n")[0].split()[1:9]]
    threads = {p.split("/")[-2]: _stat(f, p) for p in f.find("/proc/%d/task/*/stat" % pid)} if pid else {}
    return sum(all_) - sum(all_[3:5]), sum(all_), {t: v[1] for t, v in threads.items() if v}


def windows(x):
    """[(window, its topmost one, size)] of all that are on the screen and big enough to be a game's."""
    out, look = [], [(w, w) for w in x.children(x.root)]
    while look and len(out) < 2000:
        w, top = look.pop()                             # a game often draws in a window inside its own
        size = x.size(w)
        if size and size[0] >= 320 and size[1] >= 200:
            out.append((w, top, size))
        look += [(c, top) for c in x.children(w)]
    return out


def frames(f, x, seconds=COUNT):
    """Counts the frames that the X server finishes for each window. It tells every program that asks; nothing is put into the game."""
    present, res = x.extension(b"Present"), x.extension(b"X-Resource")
    rows = [("X server", "release %d%s" % (x.release, ", as part of a Wayland desktop" if x.extension(b"XWAYLAND") else ""))]
    if not present:
        return rows + [("Frames", "this X server can't tell")]
    x.ask(present, 0, struct.pack("<II", 1, 2))
    if res:
        x.ask(res, 0, struct.pack("<BBxx", 1, 2))
    active, seen = x.atom(b"_NET_ACTIVE_WINDOW"), windows(x)
    for i, (w, _, _) in enumerate(seen):
        x.tell(present, 3, struct.pack("<III", x.base + 1 + i, w, 2))
    front = x.number(x.root, active)                    # its answer also shows that the server has done all of the above
    tops = {w: top for w, top, _ in seen}
    first = tops.get(front, front)                      # the desktop may have put a frame of its own around it
    pid = x.pid(front, res) if front else None
    before, start = work(f, pid), time.monotonic()
    count, modes = {}, {}
    for m in x.waiting(start + seconds):
        if m[0] & 0x7F == 35 and m[1] == present and struct.unpack_from("<H", m, 8)[0] == 1 and m[10] == 0:
            w, = struct.unpack_from("<I", m, 16)
            count.setdefault(w, [0] * (seconds + 1))[min(seconds, int(time.monotonic() - start))] += 1
            modes.setdefault(w, {}).setdefault(m[11], 0)
            modes[w][m[11]] += 1
    spent, after = time.monotonic() - start, work(f, pid)
    still = x.number(x.root, active) == front
    rows += [("Windows looked at", str(len(seen))),
             ("In front", ("an X window" if front in tops else "an X window that isn't on the screen") + ("" if still else ", but another one at the end") if front else "no X window")]
    if pid:
        rows.append(("Started by Steam", "yes" if by_steam(f, pid) else "no"))
        whole = after[1] - before[1]
        tick = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
        threads = [v - before[2].get(t, v) for t, v in after[2].items()]
        rows.append(("Its processor use", "busiest thread %.0f%% of a core, all %.1f cores" % (100 * max(threads, default=0) / tick / spent, sum(threads) / tick / spent)))
        rows.append(("Whole processor", "%.0f%% busy" % (100 * (after[0] - before[0]) / whole if whole > 0 else 0)))
    names = {0: "copied", 1: "straight to the screen", 2: "skipped", 3: "copied, could be better"}
    sizes = {w: size for w, _, size in seen}
    for w in sorted(count, key=lambda w: -sum(count[w]))[:6]:
        rows.append(("Window of %d x %d%s" % (*sizes.get(w, (0, 0)), ", in front" if front and tops.get(w) == first else ""), "%.1f frames per second; each second: %s; %s" % (
            sum(count[w]) / spent, " ".join(map(str, count[w][:seconds])), ", ".join("%s %d" % (names.get(k, k), v) for k, v in sorted(modes[w].items())))))
    return rows + ([] if count else [("Frames", "none came")])


def screen_frames(f):
    x = x_server()
    try:
        return frames(f, x)
    finally:
        x.s.close()


# ---------------------------------------------------------------- the report

def section(title, make, out=print):
    """One part of the report. If it fails, the others still come, and no file name is shown."""
    out("\n" + title)
    try:
        rows = make()
    except Exception as e:                              # noqa: BLE001 - whatever is odd on this laptop belongs into the report
        at = e.__traceback__
        while at.tb_next:
            at = at.tb_next
        rows = [("Failed", "%s in line %d" % (type(e).__name__, at.tb_lineno))]
    for name, value in rows:
        if value:
            out("  %s: %s" % (tidy(name), tidy(str(value), 300)))


def main():
    if not sys.platform.startswith("linux"):
        sys.exit("This is for Linux.")
    if os.geteuid() == 0:
        sys.exit("Please run this as yourself, without sudo. It's meant to show what works without it.")
    f, say = Files(), lambda line: print(line, flush=True)
    say("Headroom: a first look at this laptop. It only reads, and nothing is saved or sent.\n")
    say("Switch to your game now, and stay in it for %d seconds." % (WAIT + COUNT + 5))
    time.sleep(WAIT)
    # the game first: the readings after it are from the same moment
    section("Windows and frames", lambda: screen_frames(f), say)
    for title, make in (("Graphics card, by NVIDIA", lambda: nvidia(f)), ("Processor", lambda: processor(f)), ("Heat and fans", lambda: heat(f)), ("Power", lambda: power(f)),
                        ("Graphics", lambda: cards(f)), ("Screens", wayland), ("Memory", lambda: memory(f)), ("This laptop", lambda: system(f))):
        section(title, make, say)
    say("\nThat's all. Please copy everything above, and add which frame rate the game itself showed.")


if __name__ == "__main__":
    main()
