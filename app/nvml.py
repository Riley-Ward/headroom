"""NVIDIA's own library (NVML), which has the same functions on Windows and on Linux. Read-only."""
import ctypes as C

R_IDLE, R_POWER, R_SWTHERM, R_HWTHERM, R_BRAKE = 0x1, 0x4, 0x20, 0x40, 0x80


class _Field(C.Structure):
    _fields_ = [("id", C.c_uint), ("scope", C.c_uint), ("ts", C.c_longlong),
                ("lat", C.c_longlong), ("vtype", C.c_uint), ("ret", C.c_uint),
                ("val", C.c_ulonglong)]


class Nvidia:
    """The first NVIDIA GPU. `ok` is False when there is none. `load` finds the library: winapi.py and linux.py add it."""
    # NVML's counters of how long each limit has held the clocks down, in nanoseconds
    FIELDS = (("power", 74), ("swtherm", 269), ("hwtherm", 270), ("brake", 271))

    broken = False                                      # it crashed once: not tried again until the next start

    def __init__(self):
        self.ok, self.n, self.h = False, None, C.c_void_p()
        self.name, self.driver, self.max_w, self.base_w, self.max_mhz = "", "", None, None, None
        if self.broken:
            return
        try:
            self.n = self.load()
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
