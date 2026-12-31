"""Every reading Headroom takes, through Windows' own libraries and NVIDIA's NVML.

Read-only and without admin rights. Nothing here opens a handle on another
process: names, paths, CPU and thread times come from the system-wide list, so a
game with anti-cheat is never touched.
"""
import ctypes as C
import ctypes.wintypes as W
import os
import struct
import sys
import uuid
import winreg



def system(name, kind="WinDLL", **how):
    """One of Windows' or the graphics driver's libraries, from System32 only: a file of the same name that lies
    beside Headroom is never loaded instead."""
    return getattr(C, kind)(name, winmode=0x800, **how)


ntdll = system("ntdll")
kernel32 = system("kernel32", use_last_error=True)
user32 = system("user32")
gdi32 = system("gdi32")
pdh = system("pdh")
powrprof = system("powrprof")

user32.GetForegroundWindow.restype = W.HWND
user32.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
user32.MonitorFromWindow.argtypes = [W.HWND, W.DWORD]
user32.MonitorFromWindow.restype = W.HANDLE
user32.GetMonitorInfoW.argtypes = [W.HANDLE, C.c_void_p]
user32.GetWindowRect.argtypes = [W.HWND, C.POINTER(W.RECT)]
kernel32.LocalFree.argtypes = [C.c_void_p]
kernel32.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p, W.DWORD, W.DWORD, W.HANDLE]
kernel32.CreateFileW.restype = W.HANDLE
kernel32.ReadFile.argtypes = [W.HANDLE, C.c_void_p, W.DWORD, C.POINTER(W.DWORD), C.c_void_p]
kernel32.CloseHandle.argtypes = [W.HANDLE]


# ---------------------------------------------------------------- processes

class Proc:
    __slots__ = ("pid", "name", "cpu100ns", "created", "private", "io", "threads")

    def __init__(self, pid, name, cpu, created, private, io, threads):
        self.pid, self.name, self.cpu100ns = pid, name, cpu
        self.created, self.private, self.io, self.threads = created, private, io, threads


_spi_size = 1 << 20


def processes(threads_of=None):
    """{pid: Proc} for everything running; per-thread times only for `threads_of`."""
    global _spi_size
    need = W.ULONG()
    while True:
        buf = C.create_string_buffer(_spi_size)
        status = ntdll.NtQuerySystemInformation(5, buf, _spi_size, C.byref(need)) & 0xFFFFFFFF
        if status == 0xC0000004:                       # buffer too small
            _spi_size = max(need.value, _spi_size) + (1 << 18)
            continue
        if status:
            raise OSError("process list failed: 0x%08X" % status)
        break
    raw, base, out, off = buf.raw, C.addressof(buf), {}, 0
    while True:
        nxt, nthreads, private = struct.unpack_from("<IIq", raw, off)
        created, user, kern, nlen = struct.unpack_from("<qqqH", raw, off + 32)
        name_ptr, = struct.unpack_from("<Q", raw, off + 64)
        pid, = struct.unpack_from("<Q", raw, off + 80)
        read_b, write_b = struct.unpack_from("<qq", raw, off + 232)
        if nlen and name_ptr:
            at = name_ptr - base
            name = raw[at:at + nlen].decode("utf-16-le", "replace")
        else:
            name = "Idle" if pid == 0 else "System"
        threads = None
        if pid and pid == threads_of:
            threads = {}
            for i in range(nthreads):
                t = off + 256 + 80 * i
                k, u = struct.unpack_from("<qq", raw, t)
                tid, = struct.unpack_from("<Q", raw, t + 48)
                threads[tid] = k + u
        out[pid] = Proc(pid, name, user + kern, created, private, read_b + write_b, threads)
        if not nxt:
            return out
        off += nxt


_drives = None


def _dos_drives():
    out = []
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        b = C.create_unicode_buffer(512)
        if kernel32.QueryDosDeviceW(letter + ":", b, 512):
            out.append((b.value + "\\", letter + ":\\"))
    return out


def fixed_drives():
    """["C:\\", …]: the built-in and external drives, without sticks, discs and network folders."""
    return [d for d in (chr(65 + i) + ":\\" for i in range(26)) if kernel32.GetDriveTypeW(d) == 3]


def process_path(pid):
    """Full path of a process, asked of the system rather than of the process."""
    global _drives
    name = C.create_unicode_buffer(2048)
    info = struct.pack("<QHHIQ", pid, 0, 4094, 0, C.addressof(name))
    raw = C.create_string_buffer(info, len(info))
    if ntdll.NtQuerySystemInformation(88, raw, len(info), None):
        return ""
    for again in (False, True):                         # a drive may have been connected since the last look
        if again or _drives is None:
            _drives = _dos_drives()
        for dev, drive in _drives:
            if name.value.lower().startswith(dev.lower()):
                return drive + name.value[len(dev):]
    return name.value


def cpu_times():
    """(idle, total) in 100 ns over all cores."""
    i, k, u = C.c_ulonglong(), C.c_ulonglong(), C.c_ulonglong()
    kernel32.GetSystemTimes(C.byref(i), C.byref(k), C.byref(u))
    return i.value, k.value + u.value              # kernel time includes idle


# ---------------------------------------------------------------- counters

class _Val(C.Structure):
    _fields_ = [("status", W.DWORD), ("pad", W.DWORD), ("d", C.c_double)]


class _Item(C.Structure):
    _fields_ = [("name", C.c_wchar_p), ("v", _Val)]


class Counters:
    """Windows performance counters; a counter this PC lacks is simply absent."""
    PATHS = {
        "gpu_engine": r"\GPU Engine(*)\Utilization Percentage",
        "gpu_mem": r"\GPU Process Memory(*)\Dedicated Usage",
        "gpu_shared": r"\GPU Process Memory(*)\Shared Usage",
        "energy": r"\Energy Meter(*)\Power",
        "zone_temp": r"\Thermal Zone Information(*)\High Precision Temperature",
        "zone_reason": r"\Thermal Zone Information(*)\Throttle Reasons",
        "zone_passive": r"\Thermal Zone Information(*)\% Passive Limit",
        "cpu_mhz": r"\Processor Information(_Total)\Actual Frequency",
        "core_mhz": r"\Processor Information(*)\Actual Frequency",
        "core_base": r"\Processor Information(*)\Processor Frequency",
        "cpu_perf": r"\Processor Information(*)\% Processor Performance",
        "cpu_limit": r"\Processor Information(_Total)\% Performance Limit",
        "cpu_flags": r"\Processor Information(_Total)\Performance Limit Flags",
        "dpc": r"\Processor Information(_Total)\% DPC Time",
        "disk_idle": r"\PhysicalDisk(*)\% Idle Time",
        "disk_lat": r"\PhysicalDisk(*)\Avg. Disk sec/Transfer",
        "disk_bytes": r"\PhysicalDisk(_Total)\Disk Bytes/sec",
        "pages_in": r"\Memory\Pages Input/sec",
    }

    def __init__(self):
        self.q, self.c = C.c_void_p(), {}
        if pdh.PdhOpenQueryW(None, None, C.byref(self.q)):
            self.q = None
            return
        for key, path in self.PATHS.items():
            h = C.c_void_p()
            if pdh.PdhAddEnglishCounterW(self.q, path, None, C.byref(h)) == 0:
                self.c[key] = h
        pdh.PdhCollectQueryData(self.q)

    def read(self):
        if self.q is None:
            return {}
        if pdh.PdhCollectQueryData(self.q):
            return {}
        return {k: self._array(h) for k, h in self.c.items()}

    @staticmethod
    def _array(h):
        fmt = 0x200 | 0x8000                            # double, not capped at 100
        size, n = W.DWORD(0), W.DWORD(0)
        pdh.PdhGetFormattedCounterArrayW(h, fmt, C.byref(size), C.byref(n), None)
        if not size.value:
            return []
        buf = C.create_string_buffer(size.value + 4096)
        size.value += 4096
        if pdh.PdhGetFormattedCounterArrayW(h, fmt, C.byref(size), C.byref(n), buf):
            return []
        items = C.cast(buf, C.POINTER(_Item))
        return [(items[i].name or "", items[i].v.d) for i in range(n.value)
                if items[i].v.status in (0, 1)]

    def close(self):
        if self.q is not None:
            pdh.PdhCloseQuery(self.q)
            self.q = None


# ---------------------------------------------------------------- NVIDIA

R_IDLE, R_POWER, R_SWTHERM, R_HWTHERM, R_BRAKE = 0x1, 0x4, 0x20, 0x40, 0x80


class _Field(C.Structure):
    _fields_ = [("id", C.c_uint), ("scope", C.c_uint), ("ts", C.c_longlong),
                ("lat", C.c_longlong), ("vtype", C.c_uint), ("ret", C.c_uint),
                ("val", C.c_ulonglong)]


class Nvidia:
    """The first NVIDIA GPU. `ok` is False when there is none."""
    # NVML's counters of how long each limit has held the clocks down, in nanoseconds
    FIELDS = (("power", 74), ("swtherm", 269), ("hwtherm", 270), ("brake", 271))

    broken = False                                      # it crashed once: not tried again until the next start

    def __init__(self):
        self.ok, self.n, self.h = False, None, C.c_void_p()
        self.name, self.driver, self.max_w, self.base_w, self.max_mhz = "", "", None, None, None
        if self.broken:
            return
        try:
            self.n = system("nvml.dll")
            if self.n.nvmlInit_v2():
                return
            self.ok = True                              # from here on there is something to end
            if self.n.nvmlDeviceGetHandleByIndex_v2(0, C.byref(self.h)):
                self.close()                            # no card now; there may be one at the next try
                return
            self._about()
        except AttributeError:                          # a library without a function that every card needs
            self.close()
        except OSError:
            self.ok, type(self).broken = False, self.n is not None      # a crash inside it, or it isn't there at all

    def _about(self):
        name = C.create_string_buffer(96)
        self.n.nvmlDeviceGetName(self.h, name, 96)
        self.name = name.value.decode(errors="replace").replace("NVIDIA GeForce ", "")
        lo, hi = C.c_uint(), C.c_uint()
        r = self.n.nvmlDeviceGetPowerManagementLimitConstraints(self.h, C.byref(lo), C.byref(hi))
        self.max_w = hi.value / 1000 if r == 0 and hi.value else None
        self.base_w = (self._u("nvmlDeviceGetPowerManagementDefaultLimit") or 0) / 1000 or None
        self.max_mhz = self._u("nvmlDeviceGetMaxClockInfo", 0)
        drv = C.create_string_buffer(80)
        try:
            self.driver = drv.value.decode(errors="replace") if self.n.nvmlSystemGetDriverVersion(drv, 80) == 0 else ""
        except AttributeError:
            pass

    def _u(self, fn, *args):
        v = C.c_uint()
        try:
            return v.value if getattr(self.n, fn)(self.h, *args, C.byref(v)) == 0 else None
        except AttributeError:
            return None

    def _held(self):
        """{limit: cumulative ns}; limits the driver does not count are absent."""
        arr = (_Field * len(self.FIELDS))()
        for i, (_, fid) in enumerate(self.FIELDS):
            arr[i].id = fid
        try:
            if self.n.nvmlDeviceGetFieldValues(self.h, len(self.FIELDS), arr):
                return {}
        except AttributeError:                          # older drivers; `reasons` still says what holds it now
            return {}
        return {k: arr[i].val for i, (k, _) in enumerate(self.FIELDS) if arr[i].ret == 0}

    def read(self):
        if not self.ok:
            return {}
        try:
            return self._read()
        except (OSError, AttributeError):               # a crash inside the driver's library, or half of it is missing: Windows' counters take over
            self.ok, type(self).broken = False, True
            return {}

    def _read(self):
        util, mem = (C.c_uint * 2)(), (C.c_ulonglong * 3)()
        ur = self.n.nvmlDeviceGetUtilizationRates(self.h, util)
        mr = self.n.nvmlDeviceGetMemoryInfo(self.h, mem)
        reasons, rr = C.c_ulonglong(), 1
        for fn in ("nvmlDeviceGetCurrentClocksEventReasons", "nvmlDeviceGetCurrentClocksThrottleReasons"):      # new and old name
            try:
                rr = getattr(self.n, fn)(self.h, C.byref(reasons))
                break
            except AttributeError:
                pass
        mw = self._u("nvmlDeviceGetPowerUsage")
        lim = self._u("nvmlDeviceGetEnforcedPowerLimit")
        return {
            "gpu": util[0] if ur == 0 else None,
            "gpu_w": mw / 1000 if mw is not None else None,
            "gpu_lim": lim / 1000 if lim else None,
            "gpu_c": self._u("nvmlDeviceGetTemperature", 0),
            "gpu_target": (self._u("nvmlDeviceGetTemperatureThreshold", 7)     # this GPU's own target
                           or self._u("nvmlDeviceGetTemperatureThreshold", 3)
                           or self._u("nvmlDeviceGetTemperatureThreshold", 1)),
            "gpu_mhz": self._u("nvmlDeviceGetClockInfo", 0),
            "reasons": reasons.value if rr == 0 else 0,
            "vram": mem[2] if mr == 0 else None,
            "vram_total": mem[0] if mr == 0 else None,
            "held": self._held(),
        }

    def close(self):
        if self.ok:
            self.ok = False
            try:
                self.n.nvmlShutdown()
            except (OSError, AttributeError):
                pass


# ---------------------------------------------------------------- adapters, displays

class LUID(C.Structure):
    _fields_ = [("lo", W.DWORD), ("hi", W.LONG)]


class _Desc1(C.Structure):
    _fields_ = [("name", W.WCHAR * 128), ("vendor", C.c_uint), ("device", C.c_uint),
                ("subsys", C.c_uint), ("rev", C.c_uint), ("vram", C.c_size_t),
                ("sysmem", C.c_size_t), ("shared", C.c_size_t), ("luid", LUID), ("flags", C.c_uint)]


def adapters():
    """[{name, vendor, vram, luid, soft}] from DXGI, released again at once."""
    out = []
    try:
        dxgi = system("dxgi")
        iid = (C.c_ubyte * 16).from_buffer_copy(
            struct.pack("<IHH", 0x770AAE78, 0xF26F, 0x4DBA) + bytes([0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87]))
        fac = C.c_void_p()
        if dxgi.CreateDXGIFactory1(C.byref(iid), C.byref(fac)):
            return out
    except OSError:
        return out

    def call(obj, index, *args):
        table = C.cast(obj, C.POINTER(C.POINTER(C.c_void_p)))[0]
        kinds = [C.c_void_p] + [t for t, _ in args]
        return C.WINFUNCTYPE(C.c_long, *kinds)(table[index])(obj, *[v for _, v in args])

    i = 0
    while True:
        a = C.c_void_p()
        if call(fac, 12, (C.c_uint, i), (C.c_void_p, C.byref(a))):
            break
        d = _Desc1()
        if call(a, 10, (C.c_void_p, C.byref(d))) == 0:
            out.append({"name": d.name, "vendor": d.vendor, "vram": d.vram,
                        "luid": (d.luid.hi, d.luid.lo), "soft": bool(d.flags & 2)})
        call(a, 2)
        i += 1
    call(fac, 2)
    return out


class _MonInfo(C.Structure):
    _fields_ = [("cb", W.DWORD), ("rc", W.RECT), ("work", W.RECT), ("flags", W.DWORD),
                ("device", W.WCHAR * 32)]


class _FromGdi(C.Structure):
    _fields_ = [("name", W.WCHAR * 32), ("h", C.c_uint), ("luid", LUID), ("src", C.c_uint)]


def window_monitor(hwnd):
    """(monitor device name, does the window cover all of it)."""
    mi = _MonInfo()
    mi.cb = C.sizeof(mi)
    mon = user32.MonitorFromWindow(hwnd, 2)
    if not mon or not user32.GetMonitorInfoW(mon, C.byref(mi)):
        return "", False
    r = W.RECT()
    user32.GetWindowRect(hwnd, C.byref(r))
    covers = (r.left <= mi.rc.left and r.top <= mi.rc.top
              and r.right >= mi.rc.right and r.bottom >= mi.rc.bottom)
    return mi.device, covers


def foreground():
    """(hwnd, pid) of the window in front."""
    h = user32.GetForegroundWindow()
    if not h:
        return None, 0
    pid = W.DWORD()
    user32.GetWindowThreadProcessId(h, C.byref(pid))
    return h, pid.value


_EachWindow = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
user32.EnumWindows.argtypes = [_EachWindow, W.LPARAM]
user32.IsWindowVisible.argtypes = user32.IsHungAppWindow.argtypes = [W.HWND]


def has_window(pids, main=None):
    """Does one of these programs have a window open? A minimized one counts, and so does `main`, the one that was in
    front, while it doesn't respond: Windows puts a picture in its place. If Windows doesn't say, the answer is yes."""
    found = []

    def look(hwnd, _):
        pid = W.DWORD()
        user32.GetWindowThreadProcessId(hwnd, C.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return not found                                # the first one is enough
    return not user32.EnumWindows(_EachWindow(look), 0) or bool(found) or bool(main and user32.IsHungAppWindow(main))


class FrameCounter:
    """Frames handed to a display, counted by Windows' graphics kernel.

    The counter belongs to the display, not to a process, so it only speaks for
    the game while the game is in front. Microsoft does not document it: treat
    the result as an estimate.
    """

    def __init__(self):
        self.where = {}

    def _source(self, device):
        s = self.where.get(device, "new")               # one step, because the window asks as well while the readings run
        if s == "new":
            g = _FromGdi()
            g.name = device
            ok = gdi32.D3DKMTOpenAdapterFromGdiDisplayName(C.byref(g)) == 0
            if ok:
                h = C.c_uint(g.h)
                gdi32.D3DKMTCloseAdapter(C.byref(h))
            s = self.where[device] = (g.luid.lo, g.luid.hi, g.src) if ok else None
        return s

    def forget(self, device=None):
        """Look the screens up again, or only this one."""
        if device is None:
            self.where.clear()
        else:
            self.where.pop(device, None)

    def card(self, device):
        """The (high, low) number of the graphics chip that the screen `device` is wired to, or None."""
        s = self._source(device) if device else None
        return (s[1], s[0]) if s else None

    def count(self, device):
        s = self._source(device) if device else None
        if not s:
            return None
        buf = C.create_string_buffer(808)
        struct.pack_into("<IIi", buf, 0, 7, s[0], s[1])
        struct.pack_into("<I", buf, 800, s[2])
        if gdi32.D3DKMTQueryStatistics(buf):
            self.where.pop(device, None)                # the screen has moved to another adapter: look again next time
            return None
        return struct.unpack_from("<I", buf, 24)[0]


class _DevMode(C.Structure):
    _fields_ = [("dmDeviceName", W.WCHAR * 32), ("ver", W.WORD), ("drv", W.WORD), ("size", W.WORD),
                ("extra", W.WORD), ("fields", W.DWORD), ("u", C.c_ubyte * 16), ("s", W.SHORT * 5),
                ("form", W.WCHAR * 32), ("log", W.WORD), ("bpp", W.DWORD), ("w", W.DWORD),
                ("h", W.DWORD), ("flags", W.DWORD), ("hz", W.DWORD), ("rest", W.DWORD * 8)]


def refresh(device=None):
    """(width, height, current Hz, highest Hz at this resolution), or None if Windows doesn't say."""
    d = _DevMode()
    d.size = C.sizeof(d)
    if not user32.EnumDisplaySettingsW(device, -1, C.byref(d)):
        return None
    if d.hz <= 1:                                       # "the default", as some virtual and remote screens say
        return None
    w, h, hz, best, i = d.w, d.h, d.hz, d.hz, 0
    while user32.EnumDisplaySettingsW(device, i, C.byref(d)):
        if d.w == w and d.h == h:
            best = max(best, d.hz)
        i += 1
    return w, h, hz, best


def display(name=None):
    """(name, graphics chip) of the screen `name`, or of the main one; (None, "") if there is none."""
    class M(C.Structure):
        _fields_ = [("cb", W.DWORD), ("name", W.WCHAR * 32), ("text", W.WCHAR * 128),
                    ("flags", W.DWORD), ("id", W.WCHAR * 128), ("key", W.WCHAR * 128)]
    i = 0
    while True:
        d = M()
        d.cb = C.sizeof(d)
        if not user32.EnumDisplayDevicesW(None, i, C.byref(d), 0):
            return None, ""
        if d.name == name if name else d.flags & 4:
            return d.name, d.text
        i += 1


# ---------------------------------------------------------------- power, memory, settings

class _Power(C.Structure):
    _fields_ = [("ac", C.c_ubyte), ("flag", C.c_ubyte), ("pct", C.c_ubyte), ("saver", C.c_ubyte),
                ("life", W.DWORD), ("full", W.DWORD)]


class _Battery(C.Structure):
    _fields_ = [("ac", C.c_ubyte), ("present", C.c_ubyte), ("charging", C.c_ubyte),
                ("discharging", C.c_ubyte), ("sp", C.c_ubyte * 3), ("tag", C.c_ubyte),
                ("cap", W.DWORD), ("left", W.DWORD), ("rate", W.LONG), ("est", W.DWORD),
                ("a1", W.DWORD), ("a2", W.DWORD)]


def power():
    s, b = _Power(), _Battery()
    if not kernel32.GetSystemPowerStatus(C.byref(s)):
        s.ac = s.pct = 255                              # unknown, which is not the same as an empty battery
    r = powrprof.CallNtPowerInformation(5, None, 0, C.byref(b), C.sizeof(b))
    known = r == 0 and b.present and b.rate not in (0, -2147483648)
    return {"ac": s.ac != 0, "batt": s.pct if s.pct <= 100 else None, "saver": bool(s.saver),
            "batt_w": b.rate / 1000 if known else 0.0}          # below 0: draining


class _Mem(C.Structure):
    _fields_ = [("cb", W.DWORD), ("load", W.DWORD), ("total", C.c_ulonglong), ("avail", C.c_ulonglong),
                ("commit_total", C.c_ulonglong), ("commit_avail", C.c_ulonglong),
                ("v1", C.c_ulonglong), ("v2", C.c_ulonglong), ("v3", C.c_ulonglong)]


def memory():
    m = _Mem()
    m.cb = C.sizeof(m)
    kernel32.GlobalMemoryStatusEx(C.byref(m))
    used = m.commit_total - m.commit_avail
    return {"ram_total": m.total, "ram_free": m.avail,
            "commit": 100 * used / m.commit_total if m.commit_total else 0}


OVERLAYS = {"961cc777-2547-4f9d-8174-7d86181b8a7a": "Best power efficiency",
            "00000000-0000-0000-0000-000000000000": "Balanced",
            "ded574b5-45a0-4f42-8737-46345c09c238": "Best performance"}


def power_mode():
    g = (C.c_ubyte * 16)()
    try:
        if powrprof.PowerGetEffectiveOverlayScheme(C.byref(g)):
            return ""
    except AttributeError:
        return ""
    a, b, c = struct.unpack("<IHH", bytes(g[:8]))
    t = bytes(g[8:]).hex()
    return OVERLAYS.get("%08x-%04x-%04x-%s-%s" % (a, b, c, t[:4], t[4:]), "")


_CPU_GROUP, _CPU_BOOST = ((C.c_ubyte * 16).from_buffer_copy(uuid.UUID(g).bytes_le) for g in (
    "54533251-82be-4824-96c1-47b60b740d00", "be337238-0d82-4146-a960-4f3749d470c7"))


def cpu_boost(ac=True):
    """Windows' processor boost setting in the power plan in use: 0 is off, None is unknown.

    The power modes (Best performance and so on) define no value of their own, so the plan's counts.
    """
    plan, v = C.c_void_p(), C.c_uint()
    if powrprof.PowerGetActiveScheme(None, C.byref(plan)):
        return None
    read = powrprof.PowerReadACValueIndex if ac else powrprof.PowerReadDCValueIndex
    r = read(None, plan, C.byref(_CPU_GROUP), C.byref(_CPU_BOOST), C.byref(v))
    kernel32.LocalFree(plan)
    return v.value if r == 0 else None


def read_shared(path, most=1 << 20):
    """The bytes of another program's file, opened so that the program can still replace it meanwhile.

    Python's own open() would make G-Helper's save fail if both happened at the same moment. This way only a second
    save during the same read could fail, and G-Helper's are 2 seconds apart.
    """
    h = kernel32.CreateFileW(path, 0x80000000, 7, None, 3, 0x80, None)      # read; share read, write and delete
    if h in (None, W.HANDLE(-1).value):
        raise C.WinError(C.get_last_error())
    try:
        buf, n = C.create_string_buffer(most), W.DWORD()
        if not kernel32.ReadFile(h, buf, most, C.byref(n), None):
            raise C.WinError(C.get_last_error())
        if n.value >= most:
            raise OSError("file larger than %d bytes: %s" % (most, path))
        return buf.raw[:n.value]
    finally:
        kernel32.CloseHandle(h)


def reg(root, path, name, default=None):
    try:
        with winreg.OpenKey(root, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return default


def model():
    """Maker and model of this PC, as its firmware tells Windows. The serial number isn't among these."""
    said = [str(reg(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS", n, "") or "").strip()
            for n in ("SystemManufacturer", "SystemProductName", "SystemFamily")]
    out = []
    for s in said:                                      # some makers put the model's name only in the family
        if s and s.lower() not in " ".join(out).lower():
            out.append(s)
    return " ".join(out)[:120]


def settings():
    """Windows settings that matter to games. Slow-changing: read once in a while."""
    dev, card = display()
    return {
        "display": dev, "display_card": card, "refresh": refresh(dev),
        "power_mode": power_mode(),
        "windows": 11 if sys.getwindowsversion().build >= 22000 else 10,        # the paths in Windows Settings differ
        "memory_integrity": reg(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\DeviceGuard"
                                r"\Scenarios\HypervisorEnforcedCodeIntegrity", "Enabled", 0) == 1,
        "background_recording": reg(winreg.HKEY_CURRENT_USER,
                                    r"Software\Microsoft\Windows\CurrentVersion\GameDVR",
                                    "HistoricalCaptureEnabled", 0) == 1,
        "cpu_name": (reg(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
                         "ProcessorNameString", "") or "").strip(),
        "cores": os.cpu_count() or 1,
    }


def lower_own_priority():
    """Give way to the game: below-normal priority for this process only."""
    kernel32.GetCurrentProcess.restype = W.HANDLE
    kernel32.SetPriorityClass.argtypes = [W.HANDLE, W.DWORD]
    kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), 0x4000)
