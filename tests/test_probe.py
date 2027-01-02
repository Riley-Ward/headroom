"""Tests for anonymized sensor capability summary, probe snapshot, version, and frozen path handling."""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import app as headroom_pkg
from app import probe, vendors
from tests.fake import FACTS, app, sample

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Probe(unittest.TestCase):
    def test_capabilities_full_nvidia(self):
        f = dict(FACTS, gpu_driver="581.08", ghelper=[{"name": "Balanced", "cpu_w": None, "gpu_w": 130, "boost": 0}])
        caps = dict(probe.capabilities(f, sample(0)))
        self.assertIn("NVML (581.08)", caps["GPU load"])
        self.assertEqual(caps["GPU power"], "Yes")
        self.assertEqual(caps["CPU power"], "Yes")
        self.assertEqual(caps["CPU temp"], "Motherboard zone only")
        self.assertEqual(caps["Mode reader"], "G-Helper")

    def test_capabilities_missing_sensors_amd_or_intel_gpu(self):
        bare_s = sample(0, gpu=None, gpu_w=None, gpu_lim=None, gpu_c=None, gpu_mhz=None, vram=None, vram_total=None,
                        cpu_w=None, cpu_c=None, boost=None)
        caps = dict(probe.capabilities(dict(FACTS, gpu_name="", ghelper=None), bare_s))
        self.assertIn("Unavailable", caps["GPU load"])
        self.assertEqual(caps["GPU power"], "Unavailable")
        self.assertIn("Energy Meter", caps["CPU power"])
        self.assertEqual(caps["CPU temp"], "Unavailable")
        self.assertEqual(caps["Mode reader"], "None (Windows power mode)")

    def test_capabilities_on_linux_without_readings(self):
        bare = sample(0, gpu=None, gpu_w=None, gpu_lim=None, gpu_c=None, gpu_mhz=None, vram=None, vram_total=None)
        says = lambda vendor, **kw: dict(probe.capabilities(dict(FACTS, linux="Fedora Linux 45", gpu_source="pdh", gpu_vendor=vendor, ghelper=None), dict(bare, **kw))).get("GPU load")
        self.assertEqual([says(v) for v in (0x1002, 0x8086, 0x10DE)], ["Not on Linux yet (only NVIDIA)"] * 2 + ["Unavailable (no GPU telemetry)"])
        self.assertIsNone(says(0x10DE, asleep=True))

    def test_capabilities_pdh_fallback(self):
        s = sample(0, gpu=68.0, gpu_w=None, gpu_lim=None, gpu_c=None, gpu_mhz=None)
        caps = dict(probe.capabilities(dict(FACTS, gpu_source="pdh", ghelper=None), s))
        self.assertEqual(caps["GPU load"], "PDH (load & VRAM only)")
        self.assertEqual(caps["GPU power"], "Unavailable")

    def test_capabilities_vendor_backends(self):
        s_amd = sample(0, gpu=80.0, gpu_w=90.0, gpu_lim=None, gpu_c=74, gpu_mhz=2200)
        c_amd = dict(probe.capabilities(dict(FACTS, gpu_source="adlx", ghelper=None), s_amd))
        self.assertEqual(c_amd["GPU load"], "ADLX (AMD)")
        self.assertEqual(c_amd["GPU power"], "Yes (no limit reported)")
        s_int = sample(0, gpu=45.0, gpu_w=12.0, gpu_lim=None, gpu_c=None, gpu_mhz=1400)
        c_int = dict(probe.capabilities(dict(FACTS, gpu_source="igcl", ghelper=None), s_int))
        self.assertEqual(c_int["GPU load"], "IGCL (Intel)")
        self.assertEqual(c_int["GPU power"], "Yes (no limit reported)")
        self.assertEqual(c_int["GPU temp"], "Unavailable")

    def test_snapshot_contains_no_user_or_app_data(self):
        secret = "SecretAppName"
        f = dict(FACTS, display=r"\\.\DISPLAY5", ghelper=[{"name": "MyPrivateMode", "cpu_w": 55, "gpu_w": 130, "boost": 1}])
        s = sample(0, apps=[app(secret, cpu=2.0)], game={"pid": 9, "exe": "SecretGame.exe", "name": "SecretGame",
                                                         "fg": True, "covers": True, "shared": 0})
        text = json.dumps(probe.snapshot(f, s))
        self.assertNotIn(secret, text)
        self.assertNotIn("SecretGame", text)
        self.assertNotIn("MyPrivateMode", text)
        self.assertNotIn("DISPLAY5", text)
        self.assertNotIn("C:\\", text)

    def test_engine_types_strips_pids(self):
        raw = {"gpu_engine": [
            ("pid_12345_luid_0x00000000_0x00004b21_phys_0_eng_0_engtype_3D", 12.0),
            ("pid_99999_luid_0x00000000_0x00004b22_phys_0_eng_1_engtype_Compute", 5.0),
        ]}
        out = probe._engine_types(raw)
        self.assertEqual(out, {"adapter_count": 2, "types": ["3D", "Compute"]})
        self.assertNotIn("12345", json.dumps(out))

    def test_the_report_names_hardware_and_nothing_else(self):
        cards = [{"name": "AMD Radeon RX 7600S", "vendor": 0x1002, "vram": 8 * 2 ** 30, "soft": False, "luid": (0, 1)},
                 {"name": "SomeProgram Virtual Display", "vendor": 0x1AB8, "vram": 0, "soft": False, "luid": (0, 2)}]
        nv = mock.Mock(ok=True, source="adlx", has=frozenset(vendors._ADLX_METRICS) - {5})
        running = mock.Mock(raw={}, prev=None, pdh=mock.Mock(c={"energy": 1}), nv=nv, sticks=([], None), _off=lambda: False)
        f = dict(FACTS, gpu_source="adlx", display="SecretScreen", display_card="SecretScreen",
                 ghelper=[{"name": "SecretMode", "cpu_w": 55, "gpu_w": None, "boost": 1}])
        s = sample(0, mode="SecretMode", apps=[app("SecretApp", cpu=2.0)], g={"name": "SecretGame", "exe": "SecretGame.exe"})
        with mock.patch.object(probe.winapi, "adapters", lambda: cards), mock.patch.object(probe.vendors.IntelGpu, "broken", True):
            d = probe.report(f, s, running)
        said = probe.text(probe.lines(d))
        for x in (said, json.dumps(d)):
            self.assertNotIn("Secret", x)
            self.assertNotIn("SomeProgram", x)
        for part in ("AMD Radeon RX 7600S (8.0 GB, maker 0x1002)", "Card power: 100.0 W of 130 W", "Card clock: 2400 MHz", "Game open: yes",
                     "Driver library: adlx: load, temperature, hotspot, chip power, board power, video memory", "Crashed: igcl", "Video memory: 8.4 GB of 15.9 GB", "own limits for: processor, boost"):
            self.assertIn(part, said)

    def test_a_virtual_card_stays_unnamed_even_as_the_main_one(self):
        card = {"name": "SomeProgram Virtual Display", "vendor": 0x1AB8, "vram": 0, "soft": False, "luid": (0, 2)}
        facts = dict(FACTS, gpu_source="pdh", gpu_name=card["name"], gpu_vendor=card["vendor"])
        for now, said in (([card], "unnamed (0.0 GB, maker 0x1AB8)"), ([], "Game open")):       # also once it has gone
            with mock.patch.object(probe.winapi, "adapters", lambda: now):
                d = probe.report(facts, sample(0), mock.Mock(raw={}, prev=None, nv=None, pdh=mock.Mock(c={}), sticks=([], None), _off=lambda: False))
            for x in (probe.text(probe.lines(d)), json.dumps(d)):
                self.assertNotIn("SomeProgram", x)
            self.assertIn(said, probe.text(probe.lines(d)))

    def test_every_crashed_library_is_named(self):
        with mock.patch.object(probe.winapi.Nvidia, "broken", True), mock.patch.object(vendors.AmdGpu, "broken", True):
            d = probe.details(mock.Mock(raw={}, prev=None, nv=None, pdh=mock.Mock(c={}), sticks=([], None), _off=lambda: False))
        self.assertEqual(d["gpu_library"]["crashed"], ["nvml", "adlx"])

    def test_every_amd_reading_has_a_name(self):
        self.assertEqual(set(vendors.ADLX_NAMES), set(vendors._ADLX_METRICS))

    def test_what_is_unknown_leaves_no_loose_ends(self):
        with mock.patch.object(probe.winapi, "adapters", lambda: []):
            said = probe.text(probe.lines(probe.report({"cpu_name": ""}, {"cores": 16}, mock.Mock(raw={}, prev=None, nv=None, pdh=mock.Mock(c={}), sticks=([], None), _off=lambda: False))))
        self.assertIn("  Processor: 16 threads\n", said)
        self.assertNotIn("0 adapters", said)

    def test_a_report_with_hardly_a_reading_still_reads_well(self):
        said = probe.text(probe.lines(probe.report({}, {})))
        self.assertNotIn("None", said.replace("None (Windows power mode)", ""))
        self.assertIn("Game open: no", said)

    def test_this_pcs_report_leaves_its_owner_out(self):
        said = probe.text(probe.lines(probe.report({}, {}, mock.Mock(raw={}, prev=None, nv=None, pdh=mock.Mock(c={}), sticks=([], None), _off=lambda: False))))
        for x in ("USERNAME", "COMPUTERNAME", "USERPROFILE"):
            if len(os.environ.get(x, "")) > 3:
                self.assertNotIn(os.environ[x].lower(), said.lower())

    def test_the_model_is_said_once(self):
        for said, want in ((("LENOVO", "83F5", "Legion 5 16IRX9"), "LENOVO 83F5 Legion 5 16IRX9"),
                           (("ASUSTeK COMPUTER INC.", "ROG Strix G16 G614JV", "ROG Strix G16"), "ASUSTeK COMPUTER INC. ROG Strix G16 G614JV"),
                           (("", None, 7), "7"), ((None, None, None), "")):
            with mock.patch.object(probe.winapi, "reg", side_effect=said):
                self.assertEqual(probe.winapi.model(), want)

    def test_a_pc_that_nobody_gave_a_name(self):
        """Firmware is full of texts that were never filled in, mostly on PCs that were put together from parts."""
        running = mock.Mock(raw={}, prev=None, nv=None, pdh=mock.Mock(c={}), sticks=([], None), _off=lambda: False)
        for said, want in (("ASUS System Product Name System Version To be filled by O.E.M.", "ASUS"), ("Micro-Star International Co., Ltd. MS-7E07 1.0 Default string", "Micro-Star International Co., Ltd. MS-7E07 1.0"),
                           ("System manufacturer System Product Name", ""), ("To Be Filled By O.E.M.", ""), ("Default string", ""), ("Gigabyte Technology Co., Ltd. B760M DS3H -CF Default string", "Gigabyte Technology Co., Ltd. B760M DS3H -CF"),
                           ("LENOVO 83F5 Legion 5 16IRX9", "LENOVO 83F5 Legion 5 16IRX9"), ("System76 Oryx Pro oryp11", "System76 Oryx Pro oryp11"), ("", "")):
            with mock.patch.object(probe.winapi, "model", lambda: said):
                d = probe.report({}, {}, running)
            self.assertEqual(d["model"], want)
            self.assertEqual("  Model: " in probe.text(probe.lines(d)), bool(want))

    def test_the_power_mode_of_a_desktop_pc(self):
        reader = lambda facts=FACTS, **kw: dict(probe.capabilities(facts, sample(0, **kw)))["Mode reader"]
        linux = dict(FACTS, linux="CachyOS, kernel 7")
        self.assertEqual((reader(linux), reader(linux, batt=None)), ("None (the laptop's power mode)", "None (the PC's power mode)"))
        self.assertEqual((reader(), reader(batt=None)), ("None (Windows power mode)",) * 2)

    def test_the_forms_are_where_the_links_lead(self):
        folder = os.path.join(HERE, ".github", "ISSUE_TEMPLATE")
        self.assertTrue(os.path.exists(os.path.join(folder, "hardware.yml")))
        with open(os.path.join(HERE, "SECURITY.md"), encoding="utf-8") as f:
            self.assertIn(headroom_pkg.HOME, f.read())

    def test_the_button_copies_the_same_as_the_command(self):
        class Running:                                  # a sampler after its first readings
            raw = {"energy": [("RAPL_Package0_PKG", 1.0)], "zone_temp": [("THRM", 3281.0)],
                   "gpu_engine": [("pid_12345_luid_0x00000000_0x00004b21_phys_0_eng_0_engtype_3D", 12.0)]}
            prev = {"held": {"power": 5, "swtherm": 5}}
            pdh = mock.Mock(c={"energy": 1, "zone_temp": 2})
            sticks = [{"gb": 16.0, "soldered": False, "type": "DDR5", "rated": 5600, "runs": 5600, "width": 64}], 2
            settings, frames = {"display": "D"}, mock.Mock(card=lambda device: (0, 7) if device == "D" else None)
        card = lambda name, vendor: mock.patch.object(probe.winapi, "adapters", lambda: [{"name": name, "vendor": vendor, "vram": 0, "luid": (0, 7), "soft": False}])
        with card("SecretScreen", 0x1234):              # a virtual screen's name tells which program made it
            self.assertEqual(probe.details(Running)["screen_on"], "another maker's")
        with card("Iris Xe", 0x8086):
            self.assertIn("Screen driven by: Iris Xe", probe.text(probe.lines(probe.report(FACTS, sample(0), Running))))
        x = probe.report(FACTS, sample(0), Running)
        self.assertEqual(x["pdh"]["energy_instances"], ["RAPL_Package0_PKG"])
        self.assertAlmostEqual(x["pdh"]["thermal_zones_c"][0], 55, delta=0.1)
        self.assertEqual(x["nvml_field_check"], {"fields_ok": ["power", "swtherm"], "swtherm_equals_power": True})
        self.assertIn("adapters", x)
        self.assertNotIn("12345", json.dumps(x))
        self.assertEqual(probe.report(FACTS, sample(0)), probe.snapshot(FACTS, sample(0)))      # before the first reading
        said = probe.text(probe.lines(x))
        for part in ("Headroom hardware report\n\nThis PC\n", "Energy meters: RAPL_Package0_PKG", "Heat sensors: 55.0 °C", "Card engines: 1 adapter: 3D",
                     "Slowdown timers: power, swtherm (heat and power say the same)",
                     "Memory sticks: 1 x 16 GB DDR5 at 5600 MT/s, 64 bits wide; 2 slots", "G-Helper: not running"):                # it may well be installed: only running programs are looked at
            self.assertIn(part, said)

    def test_memory_sticks_in_words(self):
        one = {"gb": 8.0, "soldered": False, "type": "DDR5", "rated": 5600, "runs": 4800, "width": 64}
        self.assertEqual(probe._sticks([one, dict(one)], 2), "2 x 8 GB DDR5 at 4800 MT/s, 64 bits wide; 2 slots")
        self.assertEqual(probe._sticks([dict(one, soldered=True, width=None), one], None),
                         "1 x 8 GB DDR5 at 4800 MT/s, soldered + 1 x 8 GB DDR5 at 4800 MT/s, 64 bits wide; slots unclear")
        self.assertEqual(probe._sticks([{"gb": None, "soldered": None, "type": "", "rated": None, "runs": None, "width": None}], 4), "1 x unknown size; 4 slots")
        self.assertEqual(probe._sticks([], None), "")

    def test_a_card_that_is_off_is_called_off(self):
        off = sample(0, eco=True, gpu=None, gpu_w=None, gpu_c=None, gpu_mhz=None, vram=None, vram_total=None)
        self.assertIn("switched off", dict(probe.capabilities(dict(FACTS, gpu_source=""), off))["GPU load"])
        nv = mock.Mock(ok=True, source="adlx", has=frozenset(vendors._ADLX_METRICS))
        running = mock.Mock(raw={}, prev={"held": {}}, nv=nv, pdh=mock.Mock(c={}), sticks=([], None), _off=lambda: True)
        with mock.patch.object(probe.winapi, "adapters", lambda: []):
            d = probe.report(dict(FACTS, gpu_source=""), off, running)
        self.assertEqual(d["gpu_library"]["in_use"], "")
        self.assertEqual(d["gpu_library"]["has"], [])

    def test_no_fake_slowdown_timers_when_driver_reports_none(self):
        nv = mock.Mock(ok=True, source="adlx", has=frozenset({4, 5, 7, 9, 10, 12}))
        running = mock.Mock(raw={}, prev={"held": {}}, nv=nv, pdh=mock.Mock(c={}), sticks=([], None), _off=lambda: False)
        s = sample(0, gpu=97.0, gpu_w=95.0, gpu_lim=None, gpu_c=78, gpu_target=None, gpu_mhz=2200)
        with mock.patch.object(probe.winapi, "adapters", lambda: []):
            d = probe.report(dict(FACTS, gpu_source="adlx", ghelper=None), s, running)
        self.assertEqual(d["sensors"]["nvml_held_keys"], [])
        self.assertEqual(d["nvml_field_check"]["fields_ok"], [])
        self.assertNotIn("Slowdown timers", probe.text(probe.lines(d)))

    def test_a_resting_card_is_not_called_unreadable(self):
        caps = dict(probe.capabilities(FACTS, sample(0, asleep=True, gpu=0.0, gpu_w=None, gpu_c=None, gpu_mhz=None)))
        self.assertIn("Resting on battery", caps["GPU sensors"])
        self.assertNotIn("Unavailable", " ".join(v for k, v in caps.items() if k.startswith("GPU")))

    def test_snapshot_includes_version(self):
        snap = probe.snapshot(FACTS, sample(0))
        self.assertEqual(snap["version"], headroom_pkg.__version__)
        self.assertRegex(headroom_pkg.__version__, r"^\d+\.\d+\.\d+$")

    def test_cli_version_and_frozen_base_dir(self):
        entry = os.path.join(HERE, "headroom.pyw")
        r = subprocess.run([sys.executable, entry, "--version"], capture_output=True, text=True, check=True)
        self.assertEqual(r.stdout.strip(), "Headroom v%s" % headroom_pkg.__version__)
        loader = importlib.machinery.SourceFileLoader("headroom_entry_test", entry)
        spec = importlib.util.spec_from_loader(loader.name, loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        self.assertEqual(mod.base_dir(), HERE)
        fake_exe = os.path.join(HERE, "dist", "Headroom.exe")
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "executable", fake_exe):
            self.assertEqual(mod.base_dir(), os.path.dirname(fake_exe))
        temp_here = os.path.join(os.environ.get("TEMP", r"C:\Temp"), "headroom_zip_extract")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": r"C:\LocalMock"}, clear=False):
            self.assertEqual(mod.data_dir(temp_here), os.path.join(r"C:\LocalMock", "Headroom", "data"))
        bad = subprocess.run([sys.executable, entry, "--check", "abc"], capture_output=True, text=True)
        self.assertEqual((bad.returncode, "Traceback" in bad.stderr, "number of seconds" in bad.stderr), (1, False, True))

        with tempfile.TemporaryDirectory() as root:     # the same folder under two names, as with short 8.3 paths
            real, other = os.path.join(root, "Temporary Files"), os.path.join(root, "Other name")
            app_dir = os.path.join(real, "Headroom")
            os.makedirs(app_dir)
            subprocess.run(["cmd", "/c", "mklink", "/J", other, real], capture_output=True, check=True)
            try:
                for temp, fallback in ((other, True), (None, False), (os.path.join(root, "Temp"), False)):
                    env = {k: v for k, v in os.environ.items() if k not in ("TEMP", "TMP")}
                    env.update({"LOCALAPPDATA": r"C:\LocalMock"}, **({"TEMP": temp} if temp else {}))
                    with mock.patch.dict(os.environ, env, clear=True):
                        self.assertEqual(mod.data_dir(app_dir).startswith(r"C:\LocalMock"), fallback, temp)
                with open(os.path.join(app_dir, "data"), "w"):          # a file has taken the folder's name
                    pass
                with mock.patch.dict(os.environ, env, clear=True):
                    self.assertTrue(mod.data_dir(app_dir).startswith(r"C:\LocalMock"))
            finally:
                os.rmdir(other)                         # the link only

    def test_nothing_is_kept_in_a_folder_that_winget_deletes(self):
        entry = os.path.join(HERE, "headroom.pyw")
        loader = importlib.machinery.SourceFileLoader("headroom_entry_winget", entry)
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(mod)
        package = "RileyWard.Headroom_Microsoft.Winget.Source_8wekyb3d8bbwe"
        with tempfile.TemporaryDirectory() as root:
            env = {k: v for k, v in os.environ.items() if k not in ("TEMP", "TMP")}
            env["LOCALAPPDATA"] = r"C:\LocalMock"
            elsewhere = os.path.join(r"C:\LocalMock", "Headroom", "data")
            with mock.patch.dict(os.environ, env, clear=True):
                for parent, listed, moved in ((package, False, True), (package.upper(), False, True),
                                              ("RileyWard.Headroom__DefaultSource", False, True),       # from a manifest on this PC
                                              ("My programs", True, True),                              # winget install --location
                                              ("Desktop", False, False), ("Headroom-windows-x64", False, False)):
                    with self.subTest(parent=parent, listed=listed):
                        here = os.path.join(root, str(listed), parent, "Headroom")
                        os.makedirs(here, exist_ok=True)
                        if listed:
                            with open(os.path.join(os.path.dirname(here), package + ".db"), "w"):
                                pass
                        self.assertEqual(mod.data_dir(here), elsewhere if moved else os.path.join(here, "data"))
                        os.makedirs(os.path.join(here, "data"), exist_ok=True)      # even if there is one already
                        self.assertEqual(mod.data_dir(here), elsewhere if moved else os.path.join(here, "data"))
                        self.assertEqual(os.listdir(os.path.join(here, "data")), [])


if __name__ == "__main__":
    unittest.main()
