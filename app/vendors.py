"""Optional read-only GPU telemetry for Intel (IGCL / ControlLib.dll) and AMD (ADLX / amdadlx64.dll).

Struct layouts, calling conventions, enums, and vtable slot indices match:
- Intel IGCL: `intel/drivers.gpu.control-library` `include/igcl_api.h` (CTL API 1.1)
- AMD ADLX:   `GPUOpen-LibrariesAndSDKs/ADLX` `SDK/Include/{ADLX,ISystem,IPerformanceMonitoring,ADLXDefines}.h`

Strictly read-only (never calls tuning/set APIs, never requests admin rights).
If a DLL is absent, fails to initialize, or omits a sensor, callers fall back cleanly to PDH/DXGI.
"""
import ctypes as C
import struct

from . import winapi

# ---------------------------------------------------------------- Intel IGCL (ControlLib.dll)

_CTL_INIT_FLAG_USE_LEVEL_ZERO = 1
_CTL_FREQ_DOMAIN_GPU = 0
_CTL_TEMP_SENSORS_GPU = 1
_CTL_THROTTLE_PWR = 0x1 | 0x2 | 0x4            # AVE_PWR_CAP | BURST_PWR_CAP | CURRENT_LIMIT: all everyday limits
_CTL_THROTTLE_THERM = 0x8                      # THERMAL_LIMIT
_CTL_THROTTLE_PSU = 0x10                       # PSU_ALERT: only this one is an emergency
_CTL_DATA_FIELDS = {
    0: "data8", 1: "datau8", 2: "data16", 3: "datau16", 4: "data32",
    5: "datau32", 6: "data64", 7: "datau64", 8: "datafloat", 9: "datadouble",
}


class _CtlAppId(C.Structure):
    _fields_ = [("Data1", C.c_uint32), ("Data2", C.c_uint16), ("Data3", C.c_uint16), ("Data4", C.c_uint8 * 8)]


class _CtlInitArgs(C.Structure):
    _fields_ = [
        ("Size", C.c_uint32), ("Version", C.c_uint8),
        ("AppVersion", C.c_uint32), ("flags", C.c_uint32),
        ("SupportedVersion", C.c_uint32), ("ApplicationUID", _CtlAppId),
    ]


class _CtlFwVersion(C.Structure):
    _fields_ = [("major", C.c_uint64), ("minor", C.c_uint64), ("build", C.c_uint64)]


class _CtlBdf(C.Structure):
    _fields_ = [("bus", C.c_uint8), ("device", C.c_uint8), ("function", C.c_uint8)]


class _CtlDevProps(C.Structure):
    _fields_ = [
        ("Size", C.c_uint32), ("Version", C.c_uint8),
        ("pDeviceID", C.c_void_p), ("device_id_size", C.c_uint32),
        ("device_type", C.c_uint32), ("supported_subfunction_flags", C.c_uint32),
        ("driver_version", C.c_uint64), ("firmware_version", _CtlFwVersion),
        ("pci_vendor_id", C.c_uint32), ("pci_device_id", C.c_uint32), ("rev_id", C.c_uint32),
        ("num_eus_per_sub_slice", C.c_uint32), ("num_sub_slices_per_slice", C.c_uint32), ("num_slices", C.c_uint32),
        ("name", C.c_char * 100), ("graphics_adapter_properties", C.c_uint32),
        ("Frequency", C.c_uint32), ("pci_subsys_id", C.c_uint16), ("pci_subsys_vendor_id", C.c_uint16),
        ("adapter_bdf", _CtlBdf), ("num_xe_cores", C.c_uint32), ("reserved", C.c_char * 108),
    ]


class _CtlDataVal(C.Union):
    _fields_ = [
        ("data8", C.c_int8), ("datau8", C.c_uint8), ("data16", C.c_int16), ("datau16", C.c_uint16),
        ("data32", C.c_int32), ("datau32", C.c_uint32), ("data64", C.c_int64), ("datau64", C.c_uint64),
        ("datafloat", C.c_float), ("datadouble", C.c_double),
    ]


class _CtlItem(C.Structure):
    _fields_ = [("bSupported", C.c_bool), ("units", C.c_uint32), ("type", C.c_uint32), ("value", _CtlDataVal)]


class _CtlPsuInfo(C.Structure):
    _fields_ = [("bSupported", C.c_bool), ("psuType", C.c_uint32), ("energyCounter", _CtlItem), ("voltage", _CtlItem)]


class _CtlPowerTelemetry(C.Structure):
    _fields_ = [
        ("Size", C.c_uint32), ("Version", C.c_uint8),
        ("timeStamp", _CtlItem), ("gpuEnergyCounter", _CtlItem), ("gpuVoltage", _CtlItem),
        ("gpuCurrentClockFrequency", _CtlItem), ("gpuCurrentTemperature", _CtlItem),
        ("globalActivityCounter", _CtlItem), ("renderComputeActivityCounter", _CtlItem),
        ("mediaActivityCounter", _CtlItem),
        ("gpuPowerLimited", C.c_bool), ("gpuTemperatureLimited", C.c_bool),
        ("gpuCurrentLimited", C.c_bool), ("gpuVoltageLimited", C.c_bool), ("gpuUtilizationLimited", C.c_bool),
        ("vramEnergyCounter", _CtlItem), ("vramVoltage", _CtlItem),
        ("vramCurrentClockFrequency", _CtlItem), ("vramCurrentEffectiveFrequency", _CtlItem),
        ("vramReadBandwidthCounter", _CtlItem), ("vramWriteBandwidthCounter", _CtlItem),
        ("vramCurrentTemperature", _CtlItem),
        ("vramPowerLimited", C.c_bool), ("vramTemperatureLimited", C.c_bool),
        ("vramCurrentLimited", C.c_bool), ("vramVoltageLimited", C.c_bool), ("vramUtilizationLimited", C.c_bool),
        ("totalCardEnergyCounter", _CtlItem),
        ("psu", _CtlPsuInfo * 5), ("fanSpeed", _CtlItem * 5),
        ("gpuVrTemp", _CtlItem), ("vramVrTemp", _CtlItem), ("saVrTemp", _CtlItem),
        ("gpuEffectiveClock", _CtlItem), ("gpuOverVoltagePercent", _CtlItem),
        ("gpuPowerPercent", _CtlItem), ("gpuTemperaturePercent", _CtlItem),
        ("vramReadBandwidth", _CtlItem), ("vramWriteBandwidth", _CtlItem),
    ]


class _CtlFreqProps(C.Structure):
    _fields_ = [
        ("Size", C.c_uint32), ("Version", C.c_uint8), ("type", C.c_uint32),
        ("canControl", C.c_bool), ("min", C.c_double), ("max", C.c_double),
    ]


class _CtlFreqState(C.Structure):
    _fields_ = [
        ("Size", C.c_uint32), ("Version", C.c_uint8),
        ("currentVoltage", C.c_double), ("request", C.c_double),
        ("tdp", C.c_double), ("efficient", C.c_double), ("actual", C.c_double),
        ("throttleReasons", C.c_uint32),
    ]


class _CtlTempProps(C.Structure):
    _fields_ = [("Size", C.c_uint32), ("Version", C.c_uint8), ("type", C.c_uint32), ("maxTemperature", C.c_double)]


class _CtlPowerProps(C.Structure):
    _fields_ = [
        ("Size", C.c_uint32), ("Version", C.c_uint8), ("canControl", C.c_bool),
        ("defaultLimit", C.c_int32), ("minLimit", C.c_int32), ("maxLimit", C.c_int32),
    ]


class _CtlSustained(C.Structure):
    _fields_ = [("enabled", C.c_bool), ("power", C.c_int32), ("interval", C.c_int32)]


class _CtlBurst(C.Structure):
    _fields_ = [("enabled", C.c_bool), ("power", C.c_int32)]


class _CtlPeak(C.Structure):
    _fields_ = [("powerAC", C.c_int32), ("powerDC", C.c_int32)]


class _CtlPowerLimits(C.Structure):
    _fields_ = [("Size", C.c_uint32), ("Version", C.c_uint8),
                ("sustained", _CtlSustained), ("burst", _CtlBurst), ("peak", _CtlPeak)]


def _ctl_val(item):
    if not item.bSupported:
        return None
    field = _CTL_DATA_FIELDS.get(item.type)
    return getattr(item.value, field) if field else None


def _version(v):
    """Windows' driver version, four numbers of 16 bits in one, as Device Manager shows it."""
    return ".".join(str(v >> shift & 0xFFFF) for shift in (48, 32, 16, 0)) if v else ""


class IntelGpu:
    """Read-only Intel GPU telemetry via ControlLib.dll (IGCL 1.1)."""
    source = "igcl"
    broken = False                                      # it crashed once: not tried again until the next start

    def __init__(self, target_luid=None):
        self.ok, self.lib, self.api, self.h = False, None, C.c_void_p(), C.c_void_p()
        self.name, self.driver, self.max_w, self.base_w, self.max_mhz = "", "", None, None, None
        self.luid, self.freq_h, self.temp_target = None, None, None
        self.integrated, self.power_h = None, None
        self._prev, self._tel_ver = None, 1
        if self.broken:
            return
        try:
            self.lib = winapi.system("ControlLib.dll", "CDLL")
            args = _CtlInitArgs(Size=C.sizeof(_CtlInitArgs), Version=0, AppVersion=(1 << 16) | 1, flags=_CTL_INIT_FLAG_USE_LEVEL_ZERO)
            if self.lib.ctlInit(C.byref(args), C.byref(self.api)):
                return
            cnt = C.c_uint32(0)
            if self.lib.ctlEnumerateDevices(self.api, C.byref(cnt), None) or not cnt.value:
                self.close()
                return
            handles = (C.c_void_p * cnt.value)()
            if self.lib.ctlEnumerateDevices(self.api, C.byref(cnt), handles):
                self.close()
                return
            chosen = None
            for i in range(cnt.value):
                h = C.c_void_p(handles[i])
                luid_buf = (C.c_uint8 * 8)()
                dp = _CtlDevProps(Size=C.sizeof(_CtlDevProps), Version=2, pDeviceID=C.cast(luid_buf, C.c_void_p), device_id_size=8)
                if self.lib.ctlGetDeviceProperties(h, C.byref(dp)):
                    continue
                if dp.pci_vendor_id != 0x8086:
                    continue
                lo, hi = struct.unpack("<Ii", bytes(luid_buf))
                luid = (hi, lo)
                discrete = not bool(dp.graphics_adapter_properties & 1)
                cand = (luid == target_luid, discrete, h, dp, luid)
                if chosen is None or cand[:2] > chosen[:2]:
                    chosen = cand
            if not chosen:
                self.close()
                return
            _, _, self.h, dp, self.luid = chosen
            self.name = dp.name.decode(errors="replace").strip()
            self.max_mhz = int(dp.Frequency) if dp.Frequency else None
            self.integrated = bool(dp.graphics_adapter_properties & 1)
            self.driver = _version(dp.driver_version)
            self._init_domains()
            # Probe telemetry struct version (1 includes effective clock / power %, else 0).
            t = _CtlPowerTelemetry(Size=C.sizeof(_CtlPowerTelemetry), Version=1)
            if self.lib.ctlPowerTelemetryGet(self.h, C.byref(t)):
                t = _CtlPowerTelemetry(Size=C.sizeof(_CtlPowerTelemetry), Version=0)
                if self.lib.ctlPowerTelemetryGet(self.h, C.byref(t)):
                    self.close()
                    return
                self._tel_ver = 0
            self.ok = True
        except (OSError, AttributeError, ValueError) as e:
            if self.lib and not isinstance(e, AttributeError):          # not a missing library but a crash inside it
                type(self).broken = True
            self.close()

    def _init_domains(self):
        fc = C.c_uint32(0)
        if not self.lib.ctlEnumFrequencyDomains(self.h, C.byref(fc), None) and fc.value:
            fh = (C.c_void_p * fc.value)()
            if not self.lib.ctlEnumFrequencyDomains(self.h, C.byref(fc), fh):
                for j in range(fc.value):
                    fp = _CtlFreqProps(Size=C.sizeof(_CtlFreqProps))
                    if not self.lib.ctlFrequencyGetProperties(C.c_void_p(fh[j]), C.byref(fp)) and fp.type == _CTL_FREQ_DOMAIN_GPU:
                        self.freq_h = C.c_void_p(fh[j])
                        if fp.max > 0:
                            self.max_mhz = round(fp.max)
                        break
        tc = C.c_uint32(0)
        if not self.lib.ctlEnumTemperatureSensors(self.h, C.byref(tc), None) and tc.value:
            th = (C.c_void_p * tc.value)()
            if not self.lib.ctlEnumTemperatureSensors(self.h, C.byref(tc), th):
                most = {}
                for j in range(tc.value):
                    tp = _CtlTempProps(Size=C.sizeof(_CtlTempProps))
                    if not self.lib.ctlTemperatureGetProperties(C.c_void_p(th[j]), C.byref(tp)) and 40 <= tp.maxTemperature <= 130:
                        most.setdefault(tp.type, round(tp.maxTemperature))
                self.temp_target = most.get(_CTL_TEMP_SENSORS_GPU, most.get(0))         # 0: all sensors together
        pc = C.c_uint32(0)
        if not self.lib.ctlEnumPowerDomains(self.h, C.byref(pc), None) and pc.value:
            ph = (C.c_void_p * pc.value)()
            if not self.lib.ctlEnumPowerDomains(self.h, C.byref(pc), ph):
                pp = _CtlPowerProps(Size=C.sizeof(_CtlPowerProps))
                if not self.lib.ctlPowerGetProperties(C.c_void_p(ph[0]), C.byref(pp)):
                    self.power_h = C.c_void_p(ph[0])
                    if pp.defaultLimit > 0:             # maxLimit is what overclocking could reach, not what is allowed
                        self.base_w = self.max_w = pp.defaultLimit / 1000.0

    def _limit(self):
        """The power limit in force, in watts, or the card's standard one."""
        if self.power_h:
            pl = _CtlPowerLimits(Size=C.sizeof(_CtlPowerLimits))
            if not self.lib.ctlPowerGetLimits(self.power_h, C.byref(pl)) and pl.sustained.enabled and pl.sustained.power > 0:
                return pl.sustained.power / 1000.0
        return self.base_w

    def read(self):
        if not self.ok:
            return {}
        try:
            return self._read()
        except (OSError, AttributeError, ValueError):   # a crash inside the driver's library: Windows' counters take over
            self.ok, type(self).broken = False, True
            return {}

    def _read(self):
        t = _CtlPowerTelemetry(Size=C.sizeof(_CtlPowerTelemetry), Version=self._tel_ver)
        if self.lib.ctlPowerTelemetryGet(self.h, C.byref(t)):
            return {}
        ts = _ctl_val(t.timeStamp)
        energy = _ctl_val(t.gpuEnergyCounter)
        act = _ctl_val(t.renderComputeActivityCounter)  # what games use; the global one also counts video
        if act is None:
            act = _ctl_val(t.globalActivityCounter)
        gpu_w = gpu = None
        first = self._prev is None                      # load and watts are differences: there is none yet
        if self._prev and ts is not None:
            pts, pe, pa = self._prev
            dt = ts - pts
            if dt > 0.1:
                if energy is not None and pe is not None and energy >= pe:
                    w = (energy - pe) / dt
                    if 0 <= w < 800:
                        gpu_w = round(w, 1)
                if act is not None and pa is not None and act >= pa:
                    gpu = round(min(100.0, max(0.0, 100.0 * (act - pa) / dt)), 1)
        if ts is not None:
            self._prev = (ts, energy, act)
        clk = _ctl_val(t.gpuCurrentClockFrequency)
        temp = _ctl_val(t.gpuCurrentTemperature)
        reasons = 0
        if t.gpuPowerLimited or t.gpuCurrentLimited:
            reasons |= winapi.R_POWER
        if t.gpuTemperatureLimited:
            reasons |= winapi.R_SWTHERM
        if self.freq_h:
            fs = _CtlFreqState(Size=C.sizeof(_CtlFreqState))
            if not self.lib.ctlFrequencyGetState(self.freq_h, C.byref(fs)):
                if clk is None and fs.actual > 0:
                    clk = fs.actual
                if fs.throttleReasons & _CTL_THROTTLE_PWR:
                    reasons |= winapi.R_POWER
                if fs.throttleReasons & _CTL_THROTTLE_THERM:
                    reasons |= winapi.R_SWTHERM
                if fs.throttleReasons & _CTL_THROTTLE_PSU:
                    reasons |= winapi.R_BRAKE
        return {
            "gpu": gpu,
            "gpu_w": gpu_w,
            "gpu_lim": self._limit(),
            "gpu_c": round(temp) if temp is not None and 0 < temp < 140 else None,
            "gpu_target": self.temp_target,
            "gpu_mhz": round(clk) if clk is not None and clk > 0 else None,
            "reasons": reasons,
            "vram": None,
            "vram_total": None,
            "held": {},
            "first": first,
        }

    def close(self):
        if self.lib and self.api.value:
            try:
                self.lib.ctlClose(self.api)
            except (OSError, AttributeError):
                pass
        self.api = C.c_void_p()
        self.h = C.c_void_p()
        self.freq_h = self.power_h = None
        self.ok = False


# ---------------------------------------------------------------- AMD ADLX (amdadlx64.dll)

_ADLX_GPUTYPE_INTEGRATED, _ADLX_GPUTYPE_DISCRETE = 1, 2
# reading in IADLXGPUMetrics: the question in IADLXGPUMetricsSupport whether this card has it
_ADLX_METRICS = {4: 3, 5: 4, 7: 6, 8: 7, 9: 8, 10: 9, 12: 11}
ADLX_NAMES = {4: "load", 5: "clock", 7: "temperature", 8: "hotspot", 9: "chip power", 10: "board power", 12: "video memory"}     # for the hardware report
_ADLX_FINE = (0, 1, 2)                         # ADLX_OK, ALREADY_ENABLED, ALREADY_INITIALIZED (ADLX_SUCCEEDED in ADLXDefines.h)


def _adlx_call(obj, slot, restype, argtypes, *args):
    table = C.cast(obj, C.POINTER(C.POINTER(C.c_void_p)))[0]
    if not table[slot]:
        raise ValueError("no function in slot %d" % slot)
    fn = C.WINFUNCTYPE(restype, C.c_void_p, *argtypes)(table[slot])
    return fn(obj, *args)


def _adlx_release(obj):
    if obj and obj.value:
        try:
            _adlx_call(obj, 1, C.c_long, [])
        except (OSError, ValueError):
            pass
        obj.value = None


class AmdGpu:
    """Read-only AMD GPU telemetry via amdadlx64.dll (ADLX pure-C vtables).

    Slot indices verified against `GPUOpen-LibrariesAndSDKs/ADLX`:
    - IADLXSystemVtbl:                        GetGPUs=1, GetPerformanceMonitoringServices=9 (no Release; ADLXTerminate frees)
    - IADLXGPUListVtbl:                       Release=1, Size=3, At_GPUList=11
    - IADLXGPUVtbl:                           Release=1, Type=5, Name=7, TotalVRAM=11
    - IADLXPerformanceMonitoringServicesVtbl: Release=1, GetCurrentGPUMetrics=18, GetSupportedGPUMetrics=21
    - IADLXGPUMetricsSupportVtbl:             Release=1, IsSupported: GPUUsage=3, GPUClockSpeed=4, GPUTemperature=6,
                                              GPUHotspotTemperature=7, GPUPower=8, GPUTotalBoardPower=9, GPUVRAM=11
    - IADLXGPUMetricsVtbl:                    Release=1, GPUUsage=4, GPUClockSpeed=5, GPUTemperature=7,
                                              GPUHotspotTemperature=8, GPUPower=9, GPUTotalBoardPower=10, GPUVRAM=12
    """
    source = "adlx"
    broken = False                                      # it crashed once: not tried again until the next start

    def __init__(self, loader=None):
        self.ok, self.lib = False, None
        self.sys_p, self.perf_p, self.gpu_p = C.c_void_p(), C.c_void_p(), C.c_void_p()
        self.name, self.driver, self.max_w, self.base_w, self.max_mhz = "", "", None, None, None
        self.vram_total, self.luid, self.integrated = None, None, None
        self.has = frozenset(_ADLX_METRICS)
        self._terminated = False
        if self.broken:
            return
        try:
            self.lib = loader() if loader else winapi.system("amdadlx64.dll", "CDLL")
            full_ver = C.c_uint64(0)
            if hasattr(self.lib, "ADLXQueryFullVersion"):
                qver = self.lib.ADLXQueryFullVersion
                qver.argtypes = [C.POINTER(C.c_uint64)]
                qver.restype = C.c_int
                if qver(C.byref(full_ver)) or not full_ver.value:
                    full_ver.value = 1 << 48               # ADLX 1.0 fallback
            else:
                full_ver.value = 1 << 48
            init = self.lib.ADLXInitialize
            init.argtypes = [C.c_uint64, C.POINTER(C.c_void_p)]
            init.restype = C.c_int
            if init(full_ver.value, C.byref(self.sys_p)) not in _ADLX_FINE or not self.sys_p.value:
                self.sys_p.value = None                 # nothing was started, so there is nothing to end
                return
            gpus = C.c_void_p()
            if _adlx_call(self.sys_p, 1, C.c_int, [C.POINTER(C.c_void_p)], C.byref(gpus)) not in _ADLX_FINE or not gpus.value:
                self.close()
                return
            try:
                count = _adlx_call(gpus, 3, C.c_uint, [])
                chosen_p, chosen_rank, chosen_type = C.c_void_p(), -1, 0
                for i in range(count):
                    gp = C.c_void_p()
                    if _adlx_call(gpus, 11, C.c_int, [C.c_uint, C.POINTER(C.c_void_p)], i, C.byref(gp)) not in _ADLX_FINE or not gp.value:
                        continue
                    gtype = C.c_int(0)
                    if _adlx_call(gp, 5, C.c_int, [C.POINTER(C.c_int)], C.byref(gtype)) not in _ADLX_FINE:
                        gtype.value = 0
                    rank = {_ADLX_GPUTYPE_DISCRETE: 2, _ADLX_GPUTYPE_INTEGRATED: 1}.get(gtype.value, 0)
                    if rank > chosen_rank:
                        _adlx_release(chosen_p)
                        chosen_p, chosen_rank, chosen_type = gp, rank, gtype.value
                    else:
                        _adlx_release(gp)
                if not chosen_p.value:
                    self.close()
                    return
                self.gpu_p = chosen_p
                self.integrated = {_ADLX_GPUTYPE_INTEGRATED: True, _ADLX_GPUTYPE_DISCRETE: False}.get(chosen_type)
            finally:
                _adlx_release(gpus)
            name_p = C.c_char_p()
            if _adlx_call(self.gpu_p, 7, C.c_int, [C.POINTER(C.c_char_p)], C.byref(name_p)) in _ADLX_FINE and name_p.value:
                self.name = name_p.value.decode(errors="replace").strip()
            vram_mb = C.c_uint(0)
            if _adlx_call(self.gpu_p, 11, C.c_int, [C.POINTER(C.c_uint)], C.byref(vram_mb)) in _ADLX_FINE and vram_mb.value:
                self.vram_total = int(vram_mb.value) * (2 ** 20)
            if _adlx_call(self.sys_p, 9, C.c_int, [C.POINTER(C.c_void_p)], C.byref(self.perf_p)) not in _ADLX_FINE or not self.perf_p.value:
                self.close()
                return
            self.has = self._supported()
            self.ok = True
        except (OSError, AttributeError, ValueError) as e:
            if self.lib and not isinstance(e, AttributeError):          # not a missing library but a crash inside it
                type(self).broken = True
            self.close()

    def _supported(self):
        """The readings this card has. Without asking, one that it lacks could pass for a zero."""
        support = C.c_void_p()
        try:
            said = _adlx_call(self.perf_p, 21, C.c_int, [C.c_void_p, C.POINTER(C.c_void_p)], self.gpu_p, C.byref(support))
        except ValueError:                              # a library without this question
            return self.has
        if said not in _ADLX_FINE or not support.value:
            return self.has
        try:
            out = set()
            for metric, slot in _ADLX_METRICS.items():
                yes = C.c_uint8(0)
                if _adlx_call(support, slot, C.c_int, [C.POINTER(C.c_uint8)], C.byref(yes)) in _ADLX_FINE and yes.value:
                    out.add(metric)
            return frozenset(out)
        finally:
            _adlx_release(support)

    def read(self):
        if not self.ok:
            return {}
        try:
            return self._read()
        except (OSError, ValueError):                   # a crash inside the driver's library: Windows' counters take over
            self.ok, type(self).broken = False, True
            return {}

    def _read(self):
        metrics = C.c_void_p()
        if _adlx_call(self.perf_p, 18, C.c_int, [C.c_void_p, C.POINTER(C.c_void_p)], self.gpu_p, C.byref(metrics)) not in _ADLX_FINE or not metrics.value:
            return {}
        try:
            def dbl(slot):
                v = C.c_double(0.0)
                return v.value if slot in self.has and _adlx_call(metrics, slot, C.c_int, [C.POINTER(C.c_double)], C.byref(v)) in _ADLX_FINE else None

            def i32(slot):
                v = C.c_int(0)
                return v.value if slot in self.has and _adlx_call(metrics, slot, C.c_int, [C.POINTER(C.c_int)], C.byref(v)) in _ADLX_FINE else None

            usage = dbl(4)
            clk = i32(5)
            temp = dbl(7)
            hot = dbl(8)
            pwr = dbl(9)
            tbp = dbl(10)
            vram_mb = i32(12)
            watts = tbp if (tbp is not None and tbp > 0) else pwr
            deg = temp if (temp is not None and 0 < temp < 140) else (hot if hot is not None and 0 < hot < 140 else None)
            return {
                "gpu": round(min(100.0, max(0.0, usage)), 1) if usage is not None else None,
                "gpu_w": round(watts, 1) if watts is not None and 0 <= watts < 1000 else None,
                "gpu_lim": None,
                "gpu_c": round(deg) if deg is not None else None,
                "gpu_target": None,
                "gpu_mhz": clk if clk is not None and clk > 0 else None,
                "reasons": 0,
                "vram": int(vram_mb) * (2 ** 20) if vram_mb is not None and vram_mb >= 0 else None,
                "vram_total": self.vram_total,
                "held": {},
            }
        finally:
            _adlx_release(metrics)

    def close(self):
        self.ok = False
        _adlx_release(self.gpu_p)
        _adlx_release(self.perf_p)
        if self.lib and self.sys_p.value and not self._terminated:
            try:
                term = self.lib.ADLXTerminate
                term.argtypes = []
                term.restype = C.c_int
                term()
            except (OSError, AttributeError):
                pass
            self._terminated = True
        self.sys_p.value = None
