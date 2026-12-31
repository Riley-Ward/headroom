"""Tests for Intel IGCL and AMD ADLX read-only GPU backends."""
import ctypes as C
import os
import time
import unittest
import unittest.mock

from app import vendors, winapi


class IntelLive(unittest.TestCase):
    def test_live_igcl_reads_without_admin(self):
        if not os.path.exists(r"C:\Windows\System32\ControlLib.dll"):
            self.skipTest("no Intel ControlLib.dll")
        g = vendors.IntelGpu()
        self.addCleanup(g.close)
        if not g.ok:
            self.skipTest("ControlLib.dll found but no Intel GPU initialized")
        self.assertEqual(g.source, "igcl")
        self.assertTrue(g.name)
        first = g.read()
        self.assertIn("gpu_mhz", first)
        time.sleep(0.5)
        second = g.read()
        self.assertIsNotNone(second["gpu_w"])
        self.assertTrue(0 <= second["gpu_w"] < 800)
        self.assertIsNotNone(second["gpu"])
        self.assertTrue(0 <= second["gpu"] <= 100)


class _Keep:
    """Builds a real COM-style C object (pointer -> pointer to vtable of C.WINFUNCTYPE callbacks)."""

    def __init__(self, funcs, size=24):
        self._cbs = []
        self._table = (C.c_void_p * size)()
        for slot, (restype, argtypes, pyfn) in funcs.items():
            cb = C.WINFUNCTYPE(restype, C.c_void_p, *argtypes)(pyfn)
            self._cbs.append(cb)
            self._table[slot] = C.cast(cb, C.c_void_p).value
        self._vptr = C.c_void_p(C.addressof(self._table))

    def ptr(self):
        return C.addressof(self._vptr)


class AmdVtableMock(unittest.TestCase):
    def test_adlx_prefers_discrete_reads_metrics_and_releases_all(self):
        events = []

        def make_gpu(name_bytes, gtype, vram_mb, tag):
            def release(_this):
                events.append(("release", tag))
                return 0

            def gpu_type(_this, out):
                out[0] = gtype
                return 0

            def name(_this, out):
                out[0] = name_bytes
                return 0

            def total_vram(_this, out):
                out[0] = vram_mb
                return 0

            return _Keep({
                1: (C.c_long, [], release),
                5: (C.c_int, [C.POINTER(C.c_int)], gpu_type),
                7: (C.c_int, [C.POINTER(C.c_char_p)], name),
                11: (C.c_int, [C.POINTER(C.c_uint)], total_vram),
            })

        igpu = make_gpu(b"AMD Radeon 780M", 1, 512, "igpu")
        dgpu = make_gpu(b"AMD Radeon RX 7700S", 2, 8192, "dgpu")
        objs = [igpu, dgpu]

        gpu_list = _Keep({
            1: (C.c_long, [], lambda _t: (events.append(("release", "list")), 0)[1]),
            3: (C.c_uint, [], lambda _t: len(objs)),
            11: (C.c_int, [C.c_uint, C.POINTER(C.c_void_p)],
                 lambda _t, i, out: (out.__setitem__(0, objs[i].ptr()), 0)[1]),
        })

        def make_metrics():
            return _Keep({
                1: (C.c_long, [], lambda _t: (events.append(("release", "metrics")), 0)[1]),
                4: (C.c_int, [C.POINTER(C.c_double)], lambda _t, o: (o.__setitem__(0, 88.4), 0)[1]),
                5: (C.c_int, [C.POINTER(C.c_int)], lambda _t, o: (o.__setitem__(0, 2240), 0)[1]),
                7: (C.c_int, [C.POINTER(C.c_double)], lambda _t, o: (o.__setitem__(0, 74.6), 0)[1]),
                8: (C.c_int, [C.POINTER(C.c_double)], lambda _t, o: (o.__setitem__(0, 86.0), 0)[1]),
                9: (C.c_int, [C.POINTER(C.c_double)], lambda _t, o: (o.__setitem__(0, 68.0), 0)[1]),
                10: (C.c_int, [C.POINTER(C.c_double)], lambda _t, o: (o.__setitem__(0, 91.2), 0)[1]),
                12: (C.c_int, [C.POINTER(C.c_int)], lambda _t, o: (o.__setitem__(0, 6144), 0)[1]),
            })

        lacks = {8}                                     # IsSupportedGPUPower: this card has only the board's power
        asked = {slot: (C.c_int, [C.POINTER(C.c_uint8)], lambda _t, o, slot=slot: (o.__setitem__(0, slot not in lacks), 0)[1])
                 for slot in (3, 4, 6, 7, 8, 9, 11)}
        support = _Keep({1: (C.c_long, [], lambda _t: (events.append(("release", "support")), 0)[1])} | asked)
        metrics = make_metrics()
        perf = _Keep({
            1: (C.c_long, [], lambda _t: (events.append(("release", "perf")), 0)[1]),
            18: (C.c_int, [C.c_void_p, C.POINTER(C.c_void_p)],
                 lambda _t, g, out: (events.append(("metrics_for", g == dgpu.ptr())), out.__setitem__(0, metrics.ptr()), 0)[2]),
            21: (C.c_int, [C.c_void_p, C.POINTER(C.c_void_p)], lambda _t, g, out: (out.__setitem__(0, support.ptr()), 0)[1]),
        })
        sys_obj = _Keep({
            1: (C.c_int, [C.POINTER(C.c_void_p)], lambda _t, out: (out.__setitem__(0, gpu_list.ptr()), 0)[1]),
            9: (C.c_int, [C.POINTER(C.c_void_p)], lambda _t, out: (out.__setitem__(0, perf.ptr()), 0)[1]),
        })

        @C.CFUNCTYPE(C.c_int, C.POINTER(C.c_uint64))
        def qver(out):
            out[0] = 2 << 48
            return 0

        @C.CFUNCTYPE(C.c_int, C.c_uint64, C.POINTER(C.c_void_p))
        def init(ver, out):
            events.append(("init", ver >> 48))
            out[0] = sys_obj.ptr()
            return 0

        @C.CFUNCTYPE(C.c_int)
        def term():
            events.append(("terminate", True))
            return 0

        class FakeLib:
            ADLXQueryFullVersion = qver
            ADLXInitialize = init
            ADLXTerminate = term

        g = vendors.AmdGpu(loader=lambda: FakeLib())
        self.assertTrue(g.ok)
        self.assertEqual((g.source, g.name, g.vram_total, g.integrated), ("adlx", "AMD Radeon RX 7700S", 8192 * 2 ** 20, False))
        x = g.read()
        self.assertEqual(x["gpu"], 88.4)
        self.assertEqual(x["gpu_mhz"], 2240)
        self.assertEqual(x["gpu_c"], 75)
        self.assertEqual(x["gpu_w"], 91.2)          # prefers GPUTotalBoardPower over GPUPower
        self.assertEqual(x["vram"], 6144 * 2 ** 20)
        self.assertEqual(x["vram_total"], 8192 * 2 ** 20)
        self.assertEqual(g.has, {4, 5, 7, 8, 10, 12})
        g.close()
        self.assertIn(("init", 2), events)
        self.assertIn(("metrics_for", True), events)
        for tag in ("igpu", "list", "metrics", "dgpu", "perf", "support"):
            self.assertIn(("release", tag), events)
        self.assertEqual(events[-1], ("terminate", True))
        lacks.update((3, 9, 11))                        # what a card lacks is unknown, whatever number comes back for it
        g = vendors.AmdGpu(loader=lambda: FakeLib())
        x = g.read()
        self.assertEqual((x["gpu"], x["gpu_w"], x["vram"], x["gpu_mhz"], x["gpu_c"]), (None, None, None, 2240, 75))
        g.close()
        perf._table[21] = None                           # a library that can't be asked: read all of them, as before
        g = vendors.AmdGpu(loader=lambda: FakeLib())
        self.assertEqual((g.ok, g.has, g.broken), (True, set(vendors._ADLX_METRICS), False))
        g.close()
        for order in ([], [igpu, dgpu]):                # no card at all, or one that can't be asked: all is given back, and before the end
            objs[:] = order
            if order:
                dgpu._table[5] = None
            events.clear()
            g = vendors.AmdGpu(loader=lambda: FakeLib())
            self.addCleanup(setattr, vendors.AmdGpu, "broken", False)
            self.assertFalse(g.ok)
            self.assertEqual((events.count(("release", "list")), events.count(("terminate", True)), events[-1]), (1, 1, ("terminate", True)))
            self.assertEqual(events.count(("release", "igpu")), len(order) // 2)
        perf._table[18] = perf._table[21]
        sys_obj._table[9] = None                         # nothing to read with at all: not tried again
        self.addCleanup(setattr, vendors.AmdGpu, "broken", False)
        self.assertEqual((vendors.AmdGpu(loader=lambda: FakeLib()).ok, vendors.AmdGpu.broken), (False, True))

    def test_adlx_fails_cleanly_when_dll_missing(self):
        def boom():
            raise OSError("missing")

        g = vendors.AmdGpu(loader=boom)
        self.assertFalse(g.ok)
        self.assertEqual(g.read(), {})
        g.close()

    def test_adlx_crash_in_the_driver_ends_it_quietly(self):
        g = vendors.AmdGpu(loader=self.boom)
        self.addCleanup(setattr, vendors.AmdGpu, "broken", False)
        g.ok, g._read = True, self.boom                 # what ctypes raises for an access violation
        self.assertEqual((g.read(), g.ok, g.read()), ({}, False, {}))
        self.assertFalse(vendors.AmdGpu(loader=lambda: 1 / 0).ok)       # not even loaded again

    def test_a_crash_while_starting_is_not_repeated(self):
        self.addCleanup(setattr, vendors.AmdGpu, "broken", False)
        self.addCleanup(setattr, vendors.IntelGpu, "broken", False)

        class Lib:
            tried = 0

            def __getattr__(self, name):                # every function of the library crashes
                def call(*a):
                    Lib.tried += 1
                    AmdVtableMock.boom()
                return type("F", (), {"__call__": lambda _, *a: call(*a)})()
        self.assertFalse(vendors.AmdGpu(loader=self.boom).ok)
        self.assertFalse(vendors.AmdGpu.broken)         # only missing: the driver may still be installed later
        self.assertEqual([vendors.AmdGpu(loader=Lib).ok for _ in range(3)], [False] * 3)
        self.assertEqual((Lib.tried, vendors.AmdGpu.broken), (1, True))
        with unittest.mock.patch.object(vendors.C, "CDLL", lambda name, **how: Lib()):
            self.assertEqual([vendors.IntelGpu().ok for _ in range(3)], [False] * 3)
        self.assertEqual((Lib.tried, vendors.IntelGpu.broken), (2, True))

    def test_adlx_already_running_is_no_error(self):
        started = []

        @C.CFUNCTYPE(C.c_int, C.c_uint64, C.POINTER(C.c_void_p))
        def init(ver, out):
            started.append(ver)
            out[0] = self.empty.ptr()
            return 2                                    # ADLX_ALREADY_INITIALIZED

        @C.CFUNCTYPE(C.c_int)
        def term():
            started.append("end")
            return 0
        self.empty = _Keep({1: (C.c_int, [C.POINTER(C.c_void_p)], lambda _t, out: (started.append("list"), 3)[1])})
        g = vendors.AmdGpu(loader=lambda: type("Lib", (), {"ADLXInitialize": init, "ADLXTerminate": term})())
        self.assertEqual((g.ok, started), (False, [1 << 48, "list", "end"]))

    @staticmethod
    def boom(*a):
        raise OSError("exception: access violation reading 0x0")


class _FakeCtl:
    """ControlLib.dll with one made-up Arc card: fills in the same structures as the real one."""

    def __init__(self, **kw):
        self.now = dict(dict(integrated=False, t=100.0, joules=0.0, busy=0.0, all_busy=0.0, current=False, power=False,
                             throttle=0, sustained=None, default=120000, highest=190000), **kw)

    @staticmethod
    def _at(p, kind):
        return C.cast(p, C.POINTER(kind)).contents

    def ctlInit(self, args, api):
        self._at(api, C.c_void_p).value = 1
        return 0

    def _one(self, _, count, out):
        self._at(count, C.c_uint32).value = 1
        if out is not None:
            out[0] = 7
        return 0
    ctlEnumerateDevices = ctlEnumFrequencyDomains = ctlEnumTemperatureSensors = ctlEnumPowerDomains = _one

    def ctlGetDeviceProperties(self, h, p):
        d = self._at(p, vendors._CtlDevProps)
        d.pci_vendor_id, d.name, d.driver_version = 0x8086, b"Intel Arc A770M", 0x0020_0000_0065_1AD4
        d.graphics_adapter_properties = int(self.now["integrated"])
        return 0

    def ctlFrequencyGetProperties(self, h, p):
        self._at(p, vendors._CtlFreqProps).max = 2050.0
        return 0

    def ctlTemperatureGetProperties(self, h, p):
        self._at(p, vendors._CtlTempProps).maxTemperature = 100.0
        return 0

    def ctlPowerGetProperties(self, h, p):
        d = self._at(p, vendors._CtlPowerProps)
        d.defaultLimit, d.maxLimit = self.now["default"], self.now["highest"]
        return 0

    def ctlPowerGetLimits(self, h, p):
        d = self._at(p, vendors._CtlPowerLimits)
        d.sustained.enabled, d.sustained.power = bool(self.now["sustained"]), self.now["sustained"] or 0
        return 0

    def ctlFrequencyGetState(self, h, p):
        d = self._at(p, vendors._CtlFreqState)
        d.actual, d.throttleReasons = 1900.0, self.now["throttle"]
        return 0

    def ctlPowerTelemetryGet(self, h, p):
        d = self._at(p, vendors._CtlPowerTelemetry)
        for item, v in ((d.timeStamp, "t"), (d.gpuEnergyCounter, "joules"), (d.renderComputeActivityCounter, "busy"),
                        (d.globalActivityCounter, "all_busy")):
            item.bSupported, item.type, item.value.datadouble = self.now[v] is not None, 9, self.now[v] or 0
        d.gpuCurrentLimited, d.gpuPowerLimited = self.now["current"], self.now["power"]
        return 0

    def ctlClose(self, api):
        return 0


class IntelFake(unittest.TestCase):
    def card(self, **kw):
        lib, real = _FakeCtl(**kw), vendors.C.CDLL
        vendors.C.CDLL = lambda name, **how: lib
        try:
            g = vendors.IntelGpu()
        finally:
            vendors.C.CDLL = real
        self.addCleanup(setattr, vendors.IntelGpu, "broken", False)
        self.assertTrue(g.ok)
        return g, lib.now

    def test_the_power_limit_is_the_one_in_force(self):
        g, now = self.card()
        self.assertEqual((g.max_w, g.read()["gpu_lim"]), (120.0, 120.0))        # not the 190 W of overclocking
        now["sustained"] = 95000
        self.assertEqual(g.read()["gpu_lim"], 95.0)

    def test_only_the_power_supplys_alarm_is_a_brake(self):
        for kw, bits in ((dict(current=True), winapi.R_POWER), (dict(power=True), winapi.R_POWER), (dict(throttle=0x4), winapi.R_POWER),
                         (dict(throttle=0x8), winapi.R_SWTHERM), (dict(throttle=0x10), winapi.R_BRAKE), ({}, 0)):
            self.assertEqual(self.card(**kw)[0].read()["reasons"], bits, kw)

    def test_load_and_watts_come_from_the_counters(self):
        g, now = self.card()
        first = g.read()
        self.assertEqual((first["gpu"], first["gpu_w"], first["first"]), (None, None, True))
        now.update(t=101.0, joules=90.0, busy=0.6, all_busy=0.9)                # the global one also counts video
        x = g.read()
        self.assertEqual((x["gpu"], x["gpu_w"], x["gpu_mhz"], x["gpu_target"]), (60.0, 90.0, 1900, 100))
        now.update(t=102.0, joules=5.0, busy=0.9)                               # the energy counter began anew
        self.assertEqual((g.read()["gpu_w"], g.ok), (None, True))
        g, now = self.card(busy=None)
        g.read()
        now.update(t=101.0, all_busy=0.4)
        self.assertEqual(g.read()["gpu"], 40.0)

    def test_what_kind_of_card_and_which_driver(self):
        self.assertEqual((self.card()[0].integrated, self.card(integrated=True)[0].integrated), (False, True))
        self.assertEqual(self.card()[0].driver, "32.0.101.6868")

    def test_the_heat_limit_is_the_chips_own(self):
        class Two(_FakeCtl):                            # first all sensors together, then the chip's
            def ctlEnumTemperatureSensors(self, _, count, out):
                self._at(count, C.c_uint32).value = 2
                if out is not None:
                    out[0], out[1] = 7, 8
                return 0

            def ctlTemperatureGetProperties(self, h, p):
                d = self._at(p, vendors._CtlTempProps)
                d.type, d.maxTemperature = (0, 110.0) if h.value == 7 else (vendors._CTL_TEMP_SENSORS_GPU, 95.0)
                return 0
        with unittest.mock.patch.object(vendors.C, "CDLL", lambda name, **how: Two()):
            self.assertEqual(vendors.IntelGpu().temp_target, 95)

    def test_a_crash_in_the_driver_ends_it_quietly(self):
        g, _ = self.card()
        g.lib.ctlPowerTelemetryGet = AmdVtableMock.boom
        self.assertEqual((g.read(), g.ok, g.read()), ({}, False, {}))
        self.assertFalse(vendors.IntelGpu().ok)


class _FakeNvml:
    """nvml.dll with one card. `without` names functions it lacks, `crash` those that crash."""

    def __init__(self, without=(), crash=()):
        self.without, self.crash, self.said = without, crash, []

    def __getattr__(self, name):
        if name in self.without or not name.startswith("nvml"):
            raise AttributeError(name)

        def call(*a):
            self.said.append(name)
            if name in self.crash:
                raise OSError("access violation")
            if name == "nvmlDeviceGetName":
                a[1].value = b"NVIDIA GeForce RTX 5080 Laptop GPU"
            elif name == "nvmlDeviceGetUtilizationRates":
                a[1][0] = 42
            elif name == "nvmlDeviceGetCurrentClocksThrottleReasons":
                C.cast(a[1], C.POINTER(C.c_ulonglong))[0] = winapi.R_POWER
            return 0
        return call


class NvidiaFake(unittest.TestCase):
    def card(self, **kw):
        self.addCleanup(setattr, winapi.Nvidia, "broken", False)
        lib = _FakeNvml(**kw)
        with unittest.mock.patch.object(winapi.C, "WinDLL", lambda name, **how: lib):
            return winapi.Nvidia(), lib

    def test_an_old_driver_still_reads(self):
        g, _ = self.card(without=("nvmlDeviceGetFieldValues", "nvmlDeviceGetCurrentClocksEventReasons", "nvmlSystemGetDriverVersion"))
        x = g.read()
        self.assertEqual((x["gpu"], x["held"], x["reasons"], g.name, g.driver), (42, {}, winapi.R_POWER, "RTX 5080 Laptop GPU", ""))

    def test_a_crash_in_the_driver_ends_it_quietly(self):
        g, lib = self.card()
        lib.crash = ("nvmlDeviceGetMemoryInfo",)
        self.assertEqual((g.read(), g.ok, g.read()), ({}, False, {}))
        g.close()
        self.assertNotIn("nvmlShutdown", lib.said)      # what has crashed is left alone
        self.assertFalse(self.card()[0].ok)             # and not started again
        winapi.Nvidia.broken = False
        g, lib = self.card(crash=("nvmlDeviceGetName",))
        self.assertEqual((g.ok, winapi.Nvidia.broken), (False, True))

    def test_half_a_library_ends_it_quietly(self):
        g, _ = self.card(without=("nvmlDeviceGetMemoryInfo",))
        self.assertEqual((g.read(), g.ok, g.read()), ({}, False, {}))

    def test_what_was_started_is_ended(self):
        g, lib = self.card(without=("nvmlDeviceGetName",))
        self.assertEqual((g.ok, winapi.Nvidia.broken, lib.said[-1]), (False, False, "nvmlShutdown"))
        g, lib = self.card(crash=("nvmlShutdown",))
        g.close()                                       # must not raise: the search for the card comes after it
        self.assertFalse(g.ok)

    def test_libraries_come_from_windows_own_folder(self):
        seen = []
        with unittest.mock.patch.object(winapi.C, "WinDLL", lambda name, **how: seen.append((name, how)) or _FakeNvml()):
            winapi.Nvidia()
        self.assertEqual(seen, [("nvml.dll", {"winmode": 0x800})])
        self.assertTrue(winapi.system("pdh").PdhOpenQueryW)


if __name__ == "__main__":
    unittest.main()
