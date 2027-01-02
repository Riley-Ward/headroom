"""Windows 10 compatibility checks with missing APIs, counters, fonts and registry keys mocked out."""
import contextlib
import ctypes as C
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from unittest import mock

from app import games, probe, report, rules, sampler, session, sticks, ui, vendors, winapi
from tests.fake import FACTS, run

LUID = (0, 0x1234)


def _engine(pid, kind, luid=LUID, n=0):
    return "pid_%d_luid_0x%08X_0x%08X_phys_0_eng_%d_engtype_%s" % (pid, luid[0], luid[1], n, kind)


def _full_pdh():
    return {
        "gpu_engine": [(_engine(12, "3D"), 62.0)],
        "gpu_mem": [(_engine(12, "x"), 3e9)],
        "gpu_shared": [(_engine(12, "x"), 2e8)],
        "energy": [("RAPL_Package0_PKG", 35000.0)],
        "zone_temp": [("TZ00", 3481.5)],
        "zone_reason": [("TZ00", 0.0)],
        "zone_passive": [("TZ00", 100.0)],
        "cpu_mhz": [("_Total", 3400.0)],
        "core_mhz": [("0,0", 4100.0), ("0,1", 3200.0), ("0,_Total", 3400.0)],
        "core_base": [("0,0", 2900.0), ("0,1", 2900.0), ("0,_Total", 2900.0)],
        "cpu_perf": [("0,0", 141.0), ("0,1", 110.0), ("0,_Total", 117.0), ("_Total", 117.0)],
        "cpu_limit": [("_Total", 100.0)],
        "cpu_flags": [("_Total", 0.0)],
        "dpc": [("_Total", 0.4)],
        "disk_idle": [("0 C:", 96.0), ("_Total", 96.0)],
        "disk_lat": [("0 C:", 0.001), ("_Total", 0.001)],
        "disk_bytes": [("_Total", 4e6)],
        "pages_in": [("", 12.0)],
    }


class _NoCard:
    ok = False
    broken = False

    def read(self):
        return {}

    def close(self):
        pass


class _NvCard(_NoCard):
    ok, name, driver, max_w, base_w, max_mhz = True, "RTX 3060 Laptop GPU", "560.94", 115.0, 80.0, 2100

    def read(self):
        return {"gpu": 96, "gpu_w": 100.0, "gpu_lim": 115.0, "gpu_c": 73, "gpu_target": 87, "gpu_mhz": 1850,
                "vram": 4 * 2 ** 30, "vram_total": 6 * 2 ** 30, "reasons": 0, "held": {}}


class _FakePdh:
    """Emulates winapi.Counters with `missing` counter keys absent."""

    def __init__(self, missing=(), open_fails=False, collect_fails=False, data=None):
        self.missing, self.open_fails, self.collect_fails = set(missing), open_fails, collect_fails
        self.data = _full_pdh() if data is None else data
        self.q = None if open_fails else object()
        self.c = {} if open_fails else {k: k for k in winapi.Counters.PATHS if k not in self.missing}

    def read(self):
        if self.q is None or self.collect_fails:
            return {}
        return {k: v for k, v in self.data.items() if k in self.c}

    def close(self):
        self.q = None


class MissingCounters(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def _run_session(self, pdh_obj, nvidia=_NvCard, frames_ok=True, adapters=None, overlay=True,
                     boost=True, power_ok=True, reg_missing=False, rsmb=True, base_data=None):
        clock = [1000.0]
        cpu_tick = [0]
        flips = [100]

        class Frames:
            def forget(self, device=None):
                pass

            def card(self, device):
                return LUID if frames_ok else None

            source = card

            def count(self, device):
                if not frames_ok:
                    return None
                flips[0] += 90
                return flips[0]

        def procs(threads_of=None):
            cpu_tick[0] += 1
            return {
                0: winapi.Proc(0, "Idle", cpu_tick[0] * 10000000, 0, 0, 0, None),
                12: winapi.Proc(12, "Game.exe", cpu_tick[0] * 6000000, 1, 2_000_000_000, 1_000_000,
                                {1: cpu_tick[0] * 5000000} if threads_of == 12 else None),
            }

        def fake_reg(root, path, name, default=None):
            return default if reg_missing else (0 if name in ("Enabled", "HistoricalCaptureEnabled") else "Test CPU")

        if adapters is None:
            adapters = [{"name": "NVIDIA GeForce RTX 3060 Laptop GPU", "vendor": 0x10DE,
                         "vram": 6 * 2 ** 30, "luid": LUID, "soft": False}]

        with contextlib.ExitStack() as stack:
            for p in (
                mock.patch.object(winapi, "Counters", return_value=pdh_obj),
                mock.patch.object(winapi, "FrameCounter", Frames),
                mock.patch.object(winapi, "Nvidia", nvidia),
                mock.patch.object(vendors, "AmdGpu", _NoCard),
                mock.patch.object(vendors, "IntelGpu", _NoCard),
                mock.patch.object(winapi, "adapters", return_value=adapters),
                mock.patch.object(winapi, "processes", side_effect=procs),
                mock.patch.object(winapi, "cpu_times", side_effect=lambda: (cpu_tick[0] * 10_000_000, cpu_tick[0] * 16_000_000)),
                mock.patch.object(winapi, "process_path", return_value=r"C:\Games\RPG\Game.exe"),
                mock.patch.object(winapi, "foreground", return_value=(1, 12)),
                mock.patch.object(winapi, "window_monitor", return_value=(r"\\.\DISPLAY1", True)),
                mock.patch.object(winapi, "display", return_value=(r"\\.\DISPLAY1", "RTX 3060")),
                mock.patch.object(winapi, "refresh", return_value=(1920, 1080, 144, 144)),
                mock.patch.object(winapi, "power_mode", return_value="Balanced" if overlay else ""),
                mock.patch.object(winapi, "cpu_boost", return_value=2 if boost else None),
                mock.patch.object(winapi, "power", return_value={"ac": True, "batt": 90 if power_ok else None, "saver": False, "batt_w": 0.0}),
                mock.patch.object(winapi, "memory", return_value={"ram_total": 16 * 2 ** 30, "ram_free": 9 * 2 ** 30, "commit": 45.0}),
                mock.patch.object(winapi, "reg", side_effect=fake_reg),
                mock.patch.object(sticks, "_raw", return_value=b""),
                mock.patch("app.sampler.time.monotonic", side_effect=lambda: clock[0]),
                mock.patch("app.sampler.time.time", side_effect=lambda: 1.79e9 + clock[0]),
            ):
                stack.enter_context(p)
            s = sampler.Sampler()
            stack.callback(s.close)
            s.ghelper.state = lambda *a: None
            self.assertIsNone(s.read())                  # first call builds baseline
            tracker = session.Tracker(self.dir)
            stack.callback(tracker.close)
            last = None
            for _ in range(70):
                clock[0] += 1.0
                sample = s.read()
                self.assertIsNotNone(sample)
                if base_data is not None:
                    sample = dict(sample, **base_data)
                last = sample
                tracker.add(sample, s.facts())
            rep_data = probe.report(s.facts(), last, s)
            rep_text = probe.text(probe.lines(rep_data))
            self.assertTrue(rep_text.startswith("Headroom hardware report"))
            path = tracker.close()
            page = ""
            if last["game"] is not None:
                self.assertIsNotNone(path)
                self.assertTrue(os.path.exists(path))
                with open(path, encoding="utf-8") as f:
                    page = f.read()
                self.assertIn(report.MARK, page)
            else:
                self.assertIsNone(path)
            return s, last, tracker.view, rep_data, page

    def test_each_individual_counter_missing_still_works(self):
        for key in winapi.Counters.PATHS:
            with self.subTest(missing=key):
                sub = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, sub)
                old_dir, self.dir = self.dir, sub
                try:
                    _, sample, _, _, page = self._run_session(_FakePdh(missing={key}))
                finally:
                    self.dir = old_dir
                self.assertIsNotNone(sample["game"])
                self.assertIn("</html>", page)
                if key == "energy":
                    self.assertIsNone(sample["cpu_w"])
                elif key == "zone_temp":
                    self.assertIsNone(sample["cpu_c"])

    def test_missing_energy_thermal_and_speed_counters(self):
        pdh = _FakePdh(missing={"energy", "zone_temp", "zone_reason", "zone_passive",
                                "cpu_mhz", "core_mhz", "cpu_limit", "cpu_flags"})
        _, sample, _, rep_data, page = self._run_session(pdh)
        self.assertIsNone(sample["cpu_w"])
        self.assertIsNone(sample["cpu_c"])
        self.assertEqual((sample["cpu_limit"], sample["cpu_flags"]), (100, 0))
        # Without Actual Frequency, Sampler falls back to core_base * cpu_perf / 100
        self.assertEqual(sample["cpu_top"], round(2900.0 * 141.0 / 100))
        self.assertEqual(rep_data["capabilities"]["CPU power"], "Unavailable (no Energy Meter)")
        self.assertEqual(rep_data["capabilities"]["CPU temp"], "Unavailable")
        self.assertIn("</html>", page)

    def test_missing_all_gpu_and_cpu_counters_with_no_vendor_dll(self):
        pdh = _FakePdh(missing=set(winapi.Counters.PATHS))
        adapters = [{"name": "AMD Radeon RX 6600M", "vendor": 0x1002, "vram": 8 * 2 ** 30, "luid": LUID, "soft": False}]
        _, sample, _, rep_data, page = self._run_session(pdh, nvidia=_NoCard, adapters=adapters, frames_ok=False)
        self.assertIsNone(sample["gpu"])
        self.assertIsNone(sample["game"])
        self.assertEqual(rep_data["capabilities"]["GPU load"], "Unavailable (no GPU telemetry)")
        self.assertEqual(page, "")

    def test_pdh_open_failure_and_collect_failure(self):
        for kw in ({"open_fails": True}, {"collect_fails": True}):
            with self.subTest(**kw):
                sub = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, sub)
                old_dir, self.dir = self.dir, sub
                try:
                    _, sample, _, _, page = self._run_session(_FakePdh(**kw))
                finally:
                    self.dir = old_dir
                self.assertIsNone(sample["cpu_w"])
                self.assertIsNone(sample["cpu_c"])
                # Without gpu_engine or gpu_mem, Headroom cannot detect a game automatically.
                self.assertIsNone(sample["game"])
                self.assertEqual(page, "")

    def test_missing_frame_counter_writes_honest_report(self):
        _, sample, _, _, page = self._run_session(_FakePdh(), frames_ok=False)
        self.assertIsNotNone(sample["game"])
        self.assertIsNone(sample["game"]["fps"])
        self.assertIn("Drops can't be shown", page)
        self.assertNotIn("never fell", page)

    def test_pdh_add_counter_rejecting_individual_paths(self):
        fake_pdh = mock.Mock()
        fake_pdh.PdhOpenQueryW.return_value = 0
        fake_pdh.PdhCollectQueryData.return_value = 0
        fake_pdh.PdhCloseQuery.return_value = 0

        def add_counter(q, path, user, out):
            if "Energy Meter" in path or "Actual Frequency" in path or "Performance Limit Flags" in path:
                return 0xC0000BB8                     # PDH_CSTATUS_NO_OBJECT
            out._obj.value = 1
            return 0

        fake_pdh.PdhAddEnglishCounterW.side_effect = add_counter
        with mock.patch.object(winapi, "pdh", fake_pdh):
            c = winapi.Counters()
            self.assertNotIn("energy", c.c)
            self.assertNotIn("cpu_mhz", c.c)
            self.assertNotIn("core_mhz", c.c)
            self.assertNotIn("cpu_flags", c.c)
            self.assertIn("gpu_engine", c.c)
            c.close()

    def test_frame_counter_handles_d3dkmt_failure(self):
        fc = winapi.FrameCounter()
        gdi_bad_open = mock.Mock(D3DKMTOpenAdapterFromGdiDisplayName=mock.Mock(return_value=0xC000000D))
        with mock.patch.object(winapi, "gdi32", gdi_bad_open):
            self.assertIsNone(fc.count(r"\\.\DISPLAY1"))
            self.assertIsNone(fc.card(r"\\.\DISPLAY1"))
        fc2 = winapi.FrameCounter()
        gdi_bad_stat = mock.Mock(
            D3DKMTOpenAdapterFromGdiDisplayName=mock.Mock(return_value=0),
            D3DKMTCloseAdapter=mock.Mock(return_value=0),
            D3DKMTQueryStatistics=mock.Mock(return_value=0xC000000D),
        )
        with mock.patch.object(winapi, "gdi32", gdi_bad_stat):
            self.assertIsNone(fc2.count(r"\\.\DISPLAY1"))
            self.assertNotIn(r"\\.\DISPLAY1", fc2.where)


class PowerAndRegistry(unittest.TestCase):
    def test_power_mode_missing_export_and_error(self):
        missing = mock.Mock(spec=[])
        with mock.patch.object(winapi, "powrprof", missing):
            self.assertEqual(winapi.power_mode(), "")
        failing = mock.Mock(PowerGetEffectiveOverlayScheme=mock.Mock(return_value=2))
        with mock.patch.object(winapi, "powrprof", failing):
            self.assertEqual(winapi.power_mode(), "")

    def test_power_mode_windows10_overlay_guids(self):
        # Better battery, Better performance (null GUID), Best performance, and an unknown GUID.
        cases = (
            ("961cc777-2547-4f9d-8174-7d86181b8a7a", "Best power efficiency"),
            ("00000000-0000-0000-0000-000000000000", "Balanced"),
            ("ded574b5-45a0-4f42-8737-46345c09c238", "Best performance"),
            ("11111111-2222-3333-4444-555555555555", ""),
        )
        import uuid
        for guid, want in cases:
            raw = uuid.UUID(guid).bytes_le

            def fill(ptr):
                C.memmove(ptr, raw, 16)
                return 0

            with mock.patch.object(winapi, "powrprof", mock.Mock(PowerGetEffectiveOverlayScheme=fill)):
                self.assertEqual(winapi.power_mode(), want, guid)

    def test_cpu_boost_unavailable(self):
        with mock.patch.object(winapi, "powrprof", mock.Mock(PowerGetActiveScheme=mock.Mock(return_value=1))):
            self.assertIsNone(winapi.cpu_boost(True))
        p = mock.Mock(PowerGetActiveScheme=mock.Mock(return_value=0),
                      PowerReadACValueIndex=mock.Mock(return_value=2),
                      PowerReadDCValueIndex=mock.Mock(return_value=2))
        with mock.patch.object(winapi, "powrprof", p), mock.patch.object(winapi, "kernel32", mock.Mock(LocalFree=mock.Mock())):
            self.assertIsNone(winapi.cpu_boost(True))
            self.assertIsNone(winapi.cpu_boost(False))

    def test_missing_registry_keys_return_defaults(self):
        with mock.patch.object(winapi.winreg, "OpenKey", side_effect=FileNotFoundError):
            s = winapi.settings()
            self.assertFalse(s["memory_integrity"])
            self.assertFalse(s["background_recording"])
            self.assertEqual(s["cpu_name"], "")
            self.assertEqual(winapi.model(), "")
        with mock.patch.object(games.winreg, "OpenKey", side_effect=FileNotFoundError):
            self.assertEqual(games._reg_games(), set())

    def test_power_failures_return_safe_defaults(self):
        with mock.patch.object(winapi, "kernel32", mock.Mock(GetSystemPowerStatus=mock.Mock(return_value=0))), \
             mock.patch.object(winapi, "powrprof", mock.Mock(CallNtPowerInformation=mock.Mock(return_value=1))):
            self.assertEqual(winapi.power(), {"ac": True, "batt": None, "saver": False, "batt_w": 0.0})

    def test_optional_vendor_libraries_and_rsmb_absent(self):
        with mock.patch.object(winapi, "system", side_effect=OSError("not found")):
            self.assertFalse(winapi.Nvidia().ok)
            self.assertFalse(vendors.AmdGpu().ok)
            self.assertFalse(vendors.IntelGpu().ok)
            self.assertEqual(winapi.adapters(), [])
        with mock.patch.object(sticks, "_kernel32", mock.Mock(GetSystemFirmwareTable=mock.Mock(return_value=0))):
            self.assertEqual(sticks.read_layout(), ([], None))


class Texts(unittest.TestCase):
    def test_the_paths_are_those_of_the_windows_in_use(self):
        say = lambda code, windows, **kw: rules.explain(code, run(3, **kw), dict(FACTS, windows=windows, refresh=(1920, 1080, 60, 144)))
        for code, kw, ten, eleven in (
                ("wrong_gpu", {}, "Display > Graphics settings: add", "Display > Graphics: add"),
                ("refresh", {}, "Advanced display settings: choose", "Advanced display: choose"),
                ("power_mode", {}, "Click the battery in the taskbar", "System > Power: choose Best performance"),
                ("power_mode", {"saver": True}, "System > Battery: turn off Battery saver", "System > Power & battery: turn off Energy saver")):
            self.assertIn(ten, say(code, 10, **kw)["advice"])
            self.assertIn(eleven, say(code, 11, **kw)["advice"])
            self.assertEqual(say(code, 11, **kw), say(code, None, **kw))        # a game recorded before 0.1.4
        self.assertEqual(say("power_mode", 10, saver=True)["detail"], "Windows' battery saver is on.")

    def test_which_windows(self):
        for build, want in ((19045, 10), (20348, 10), (22000, 11), (26300, 11)):
            with mock.patch.object(winapi.sys, "getwindowsversion", return_value=mock.Mock(build=build)):
                self.assertEqual(winapi.settings()["windows"], want)


class UiWindows10(unittest.TestCase):
    def _dummy_app(self, theme="dark"):
        a = ui.App.__new__(ui.App)
        a.config = mock.Mock(d={"theme": theme})
        a.colors = {}
        a.root = mock.Mock(wm_frame=mock.Mock(return_value="0x1234"))
        a.bar = mock.Mock(ends=(0.0, 1.0))
        return a

    def test_dwm_attribute_20_then_19_fallback(self):
        # Windows 10 2004-22H2 (19041-19045): 20 succeeds; 35 and 36 return E_INVALIDARG.
        calls = []

        def win10_22h2(hwnd, attr, ptr, size):
            calls.append((attr, C.cast(ptr, C.POINTER(C.c_int)).contents.value))
            return 0 if attr == 20 else -2147024809

        with mock.patch.object(ui, "dwmapi", mock.Mock(DwmSetWindowAttribute=win10_22h2)):
            self.assertTrue(self._dummy_app("dark").dress())
        self.assertEqual([attr for attr, _ in calls], [20, 35, 36])
        self.assertEqual(calls[0][1], 1)

        # Windows 10 1809-1909 (17763-18363): 20 fails; fallback to 19 succeeds.
        calls.clear()

        def win10_1809(hwnd, attr, ptr, size):
            calls.append((attr, C.cast(ptr, C.POINTER(C.c_int)).contents.value))
            return 0 if attr == 19 else -2147024809

        with mock.patch.object(ui, "dwmapi", mock.Mock(DwmSetWindowAttribute=win10_1809)):
            self.assertTrue(self._dummy_app("dark").dress())
        self.assertEqual([attr for attr, _ in calls], [20, 19, 35, 36])
        self.assertEqual(calls[1][1], 1)

        # Windows 10 1507-1803: 20, 19, 35 and 36 all fail without raising.
        with mock.patch.object(ui, "dwmapi", mock.Mock(DwmSetWindowAttribute=mock.Mock(return_value=-2147024809))):
            self.assertTrue(self._dummy_app("dark").dress())

    def test_dress_missing_apps_use_light_theme_defaults_to_light(self):
        a = self._dummy_app("windows")
        with mock.patch.object(ui.winreg, "OpenKey", side_effect=FileNotFoundError), \
             mock.patch.object(ui, "dwmapi", mock.Mock(DwmSetWindowAttribute=mock.Mock(return_value=0))):
            self.assertTrue(a.dress())
        self.assertIs(a.colors, ui.look.LIGHT)

    def test_get_dpi_for_window_missing_returns_zero(self):
        a = self._dummy_app()
        a.scale = 1.0
        with mock.patch.object(ui.C, "windll", mock.Mock(user32=mock.Mock(spec=[]))):
            self.assertEqual(a.dots(), 0)
            self.assertFalse(a.rescale())

    def test_app_init_splits_dpi_and_app_id_and_falls_back_to_v1_and_segoe_ui(self):
        # First case: Win10 1507/1511 where SetProcessDpiAwarenessContext is absent; AppUserModelID must still run.
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        user32_1507 = mock.Mock(spec=["GetSystemMetrics", "GetDpiForWindow"])
        user32_1507.GetSystemMetrics.side_effect = [0, 0, 1920, 1080]
        user32_1507.GetDpiForWindow.return_value = 96
        shell32 = mock.Mock()
        windll = mock.Mock(user32=user32_1507, shell32=shell32)
        with mock.patch.object(ui.C, "windll", windll), \
             mock.patch.object(ui.tk.Tk, "deiconify", lambda self: None), \
             mock.patch.object(ui.tkfont, "families", return_value=("Segoe UI", "Segoe UI Semibold")), \
             mock.patch.object(ui, "dwmapi", mock.Mock(DwmSetWindowAttribute=mock.Mock(return_value=-2147024809))):
            a = ui.App(folder, start=False)
            self.addCleanup(a.quit)
            shell32.SetCurrentProcessExplicitAppUserModelID.assert_called_once_with("Headroom")
            self.assertEqual(a.families, ["Segoe UI", "Segoe UI Semibold", "Segoe UI Semibold"])
            self.assertEqual(a.font(14, True).cget("family"), "Segoe UI Semibold")
            self.assertEqual(a.font(14, True).cget("weight"), "normal")

        # Second case: Win10 1607 where -4 (PMv2) returns 0 and -3 (PMv1) succeeds, and Segoe UI Semibold is absent.
        dpi_calls = []

        def set_dpi(arg):
            dpi_calls.append(arg.value)
            return 1 if arg.value == C.c_void_p(-3).value else 0

        user32_1607 = mock.Mock(SetProcessDpiAwarenessContext=mock.Mock(side_effect=set_dpi),
                                GetSystemMetrics=mock.Mock(side_effect=[0, 0, 1920, 1080]),
                                GetDpiForWindow=mock.Mock(return_value=96))
        windll2 = mock.Mock(user32=user32_1607, shell32=mock.Mock())
        with mock.patch.object(ui.C, "windll", windll2), \
             mock.patch.object(ui.tk.Tk, "deiconify", lambda self: None), \
             mock.patch.object(ui.tkfont, "families", return_value=("Segoe UI",)), \
             mock.patch.object(ui, "dwmapi", mock.Mock(DwmSetWindowAttribute=mock.Mock(return_value=0))):
            b = ui.App(folder, start=False)
            self.addCleanup(b.quit)
            self.assertEqual(dpi_calls, [C.c_void_p(-4).value, C.c_void_p(-3).value])
            self.assertEqual(b.families, ["Segoe UI", "Segoe UI", "Segoe UI"])
            self.assertEqual(b.font(14, True).cget("weight"), "bold")


if __name__ == "__main__":
    unittest.main()
