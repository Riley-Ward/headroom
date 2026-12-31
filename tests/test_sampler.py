"""The sampler with made-up sensors: what it counts, and what it does when something goes away."""
import os, sys, threading, unittest
from unittest import mock
from app import games, sampler, vendors, winapi

LUID = (0, 0x1234)


def engine(pid, kind, luid=LUID, n=0):
    return "pid_%d_luid_0x%08X_0x%08X_phys_0_eng_%d_engtype_%s" % (pid, luid[0], luid[1], n, kind)


class Off:
    """winapi.Nvidia without a card."""
    ok = False

    def read(self):
        return {}

    def close(self):
        pass


class Card(Off):
    ok, name, max_w, base_w, max_mhz = True, "RTX", 130.0, 80.0, 3090

    def read(self):
        return {"gpu": 5, "gpu_c": 40, "gpu_w": 20.0, "gpu_lim": 130.0, "gpu_target": 87, "held": {}}


class Sampler(unittest.TestCase):
    def patch(self, **new):
        for name, value in new.items():
            self.addCleanup(setattr, winapi, name, getattr(winapi, name))
            setattr(winapi, name, value)

    def test_recording_and_video_are_not_load_on_the_card(self):
        s = sampler.Sampler.__new__(sampler.Sampler)
        s.nv_luid = LUID
        main, other, _, _ = s._gpu_by_pid({"gpu_engine": [
            (engine(1, "3D"), 96.0), (engine(2, "3D"), 1.5), (engine(2, "VideoEncode", n=4), 28.0),
            (engine(3, "VideoDecode", n=5), 22.0), (engine(4, "Compute_0", n=6), 40.0), (engine(5, "3D", (0, 9)), 60.0)]})
        self.assertEqual(main, {1: 96.0, 2: 1.5, 4: 40.0})
        self.assertEqual(other, {5: 60.0})

    def test_two_engines_of_one_type_are_not_added_up(self):
        s = sampler.Sampler.__new__(sampler.Sampler)
        s.nv_luid = LUID
        self.assertEqual(s._gpu_by_pid({"gpu_engine": [(engine(1, "Compute_0", n=3), 30.0), (engine(1, "Compute_0", n=4), 25.0),
                                                       (engine(1, "3D"), 20.0)]})[0], {1: 30.0})

    def test_energy_meter_matches_intel_and_amd_package_only(self):
        d = {"energy": [
            ("RAPL_Package0_PKG", 25000.0),
            ("RAPL_Package0_PP0", 15000.0),
            ("RAPL_Package0_DRAM", 3000.0),
            ("RAPL_Package0_GFX", 2000.0),
            ("Package_0", 18000.0),
            ("Package_0_Core", 9000.0),
        ]}
        self.assertAlmostEqual(sampler.Sampler._cpu(d)["cpu_w"], 43.0, delta=0.1)
        self.assertIsNone(sampler.Sampler._cpu({"energy": [("RAPL_Package0_PP0", 15000.0)]})["cpu_w"])

    def test_pdh_fallback_for_non_nvidia_gpu(self):
        self.addCleanup(setattr, vendors, "AmdGpu", vendors.AmdGpu)
        self.addCleanup(setattr, vendors, "IntelGpu", vendors.IntelGpu)
        vendors.AmdGpu = lambda *a, **kw: Off()
        vendors.IntelGpu = lambda *a, **kw: Off()
        self.patch(Nvidia=Off, adapters=lambda: [{"name": "AMD Radeon RX 7700S", "vendor": 0x1002, "vram": 8 * 2 ** 30, "luid": LUID, "soft": False}])
        s = sampler.Sampler()
        self.addCleanup(s.close)
        s.ghelper.state = lambda *a: None
        s.pdh.read = lambda: {
            "gpu_engine": [(engine(1, "3D"), 42.0), (engine(2, "3D"), 30.0), (engine(2, "VideoDecode", n=4), 50.0)],
            "gpu_mem": [(engine(1, "x"), 3e9), (engine(2, "x"), 1e9)],
        }
        s.read()
        x = self.second_later(s)
        self.assertEqual((x["gpu"], x["vram"], x["vram_total"], x["gpu_w"]), (72.0, int(4e9), 8 * 2 ** 30, None))
        self.assertEqual((s.facts()["gpu_source"], s.facts()["gpu_name"]), ("pdh", "AMD Radeon RX 7700S"))
        # In Eco mode, the dGPU is intentionally switched off: keep gpu=None so gpu_off fires.
        s.ghelper.state = lambda *a: {"mode": {}, "modes": [], "eco": True}
        self.assertIsNone(self.second_later(s)["gpu"])

    def test_the_busiest_drive_counts(self):
        d = sampler.Sampler._disk({"disk_idle": [("0 C:", 99.0), ("1 D:", 4.0), ("_Total", 51.5)], "disk_bytes": [("", 5e7)],
                                   "disk_lat": [("0 C:", 0.0001), ("1 D:", 0.03), ("_Total", 0.02)]})
        self.assertEqual(d, {"disk": 96.0, "disk_ms": 30.0, "disk_bps": 50000000})
        self.assertEqual(sampler.Sampler._disk({}), {"disk": 0.0, "disk_ms": 0.0, "disk_bps": None})

    def test_a_drive_connected_later_is_known(self):
        self.patch(_drives=[])
        same = {sys.executable.lower(), os.path.realpath(sys.executable).lower(), getattr(sys, "_base_executable", "").lower()}
        path = winapi.process_path(os.getpid()).lower()
        self.assertTrue(path in same or "\\windowsapps\\pythonsoftwarefoundation" in path, path)     # the Store's python is an alias

    @staticmethod
    def second_later(s):
        t = s.prev["t"] + 1.0
        with mock.patch("app.sampler.time.monotonic", return_value=t):
            return s.read()

    wired = LUID                                        # the chip that the game's screen hangs on

    def play(self, covers, front=11):
        """Two seconds of a game whose window (11) and drawing (12) are two processes of one program."""
        proc = lambda pid, cpu: winapi.Proc(pid, "Game.exe", cpu, 1, 1e9, 0, None)
        now, self.flips = [0], 0

        class Frames:
            def forget(self, device=None):
                pass

            def card(_, device):
                return self.wired

            def count(_, device):
                self.flips += 100
                return self.flips
        shown = {"device": "S", "covers": covers}
        self.patch(Nvidia=Card, FrameCounter=Frames,
                   adapters=lambda: [{"name": "RTX", "vendor": 0x10DE, "vram": 9, "luid": LUID, "soft": False}],
                   foreground=lambda: (1, front), window_monitor=lambda h: ("S", shown["covers"]),
                   process_path=lambda pid: "C:\\Games\\RPG\\Game.exe" if pid < 20 else "C:\\x.exe", refresh=lambda d=None: (9, 9, 60, 60),
                   processes=lambda t=None: (now.__setitem__(0, now[0] + 1),
                                             {11: proc(11, now[0] * 5e6), 12: proc(12, now[0] * 2e6), 21: winapi.Proc(21, "x.exe", 0, 1, 0, 0, None)})[1])
        s = sampler.Sampler()
        self.addCleanup(s.close)
        s.nv_luid = LUID
        s.pdh.read = lambda: {"gpu_engine": [(engine(12, "3D"), 60.0)], "gpu_mem": [(engine(12, "x"), 2e9)]}
        s.read()
        return s, shown, self.second_later(s)

    def test_a_game_of_two_processes_is_in_front(self):
        s, shown, x = self.play(True)
        g = x["game"]
        self.assertEqual((g["pid"], g["fg"], g["covers"], g["gpu"], g["vram"], g["ram"]), (12, True, True, 60.0, int(2e9), int(2e9)))
        self.assertAlmostEqual(g["cpu"], 0.7, delta=0.05)
        self.assertNotIn("Game", [a["name"] for a in x["apps"]])         # not a background app beside itself
        self.assertAlmostEqual(g["fps"], 100, delta=5)

    def test_frames_of_a_window_are_the_desktops(self):
        s, shown, x = self.play(False)
        self.assertEqual((x["game"]["fg"], x["game"]["covers"], x["game"]["fps"]), (True, False, None))
        shown["covers"] = True                          # it fills the screen from now on
        self.assertEqual([self.second_later(s)["game"]["fps"] is None for _ in range(2)], [True, False])
        self.assertFalse(self.play(True, 21)[2]["game"]["fg"])

    def test_a_touch_of_the_card_does_not_hide_load_elsewhere(self):
        s, _, _ = self.play(True)
        asked = []
        s.finder.find = lambda *a: asked.append(a)
        chip, card = (0, 9), LUID
        s.pdh.read = lambda: {"gpu_engine": [(engine(12, "3D", chip), 95.0), (engine(12, "3D", card), 0.1), (engine(13, "3D", card), 7.0)],
                              "gpu_mem": [(engine(12, "x", chip), 1e8), (engine(12, "x", card), 2e7)],
                              "gpu_shared": [(engine(12, "x", chip), 7e8), (engine(12, "x", card), 5e8)]}
        self.second_later(s)
        self.assertEqual(asked[0][1], {12: 95.0, 13: 7.0})
        self.assertEqual(asked[0][6], {12: 1e8 + 2e7 + 7e8})            # a real card's shared memory is not its own
        s.nv, s.built_in, s.nv_luid = Off(), True, chip                 # the built-in graphics are all there is
        self.assertEqual(s._memory_by_pid(s.pdh.read())[12], 1e8 + 7e8 + 2e7 + 5e8)

    def test_more_than_64_threads(self):
        s, _, _ = self.play(True)
        real, s.cores, idle = winapi.processes, 128, [0]

        def procs(t=None):                              # 32 of the 128 threads are busy
            idle[0] += int(96 * 1e7)
            return {**real(t), 0: winapi.Proc(0, "Idle", idle[0], 0, 0, 0, None)}
        self.patch(processes=procs, cpu_times=lambda: (0, idle[0]))
        self.second_later(s)
        self.assertAlmostEqual(self.second_later(s)["cpu"], 25, delta=0.5)

    def test_of_two_nvidia_cards_the_one_that_is_read(self):
        other = {"name": "NVIDIA GeForce RTX 2060", "vendor": 0x10DE, "vram": 6 * 2 ** 30, "luid": (0, 7), "soft": False}
        mine = dict(self.RTX, name="NVIDIA GeForce RTX")                # the library calls it "RTX"
        for cards in ([other, mine], [mine, other]):
            self.assertEqual(self.laptop(cards, nvidia=Card)[0].nv_luid, LUID)
        self.assertEqual(self.laptop([other], nvidia=Card)[0].nv_luid, (0, 7))      # named otherwise, but the only one

    def test_what_windows_does_not_say_is_unknown(self):
        self.patch(kernel32=mock.Mock(GetSystemPowerStatus=lambda p: 0))
        x = winapi.power()
        self.assertEqual((x["ac"], x["batt"], x["saver"]), (True, None, False))
        self.patch(user32=mock.Mock(EnumDisplaySettingsW=lambda device, i, p: i == -1))
        self.assertIsNone(winapi.refresh("x"))          # a remote screen at "0 Hz" isn't one below its top rate

    def test_a_screen_wired_to_the_other_chip(self):
        self.assertEqual(self.play(True)[2]["game"]["via"], "")
        s, shown, _ = self.play(True)
        s.inside = {(0, 5): "Iris Xe"}
        for self.wired, says in (((0, 5), "Iris Xe"), ((0, 6), None), (None, None), (LUID, "")):      # (0, 6): a second card, or a virtual screen
            self.assertEqual(self.second_later(s)["game"]["via"], says)
        self.wired, s._sure = (0, 5), lambda: False     # then the game's load on the other chip isn't measured either
        self.assertIsNone(self.second_later(s)["game"]["via"])
        s._sure, shown["covers"] = lambda: True, False
        self.assertIsNone(self.second_later(s)["game"]["via"])

    def test_which_graphics_are_part_of_the_processor(self):
        chip = lambda name, vendor: sampler._in_processor({"name": name, "vendor": vendor, "vram": 1})
        for name in ("Intel(R) UHD Graphics 770", "Intel(R) Iris(R) Xe Graphics", "Intel(R) Arc(TM) Graphics", "Intel(R) Arc(TM) 140T GPU (16GB)", "Intel(R) Arc(TM) B390 GPU",
                     "Intel(R) Graphics", "Intel(R) HD Graphics 630", "Intel(R) Arc(TM) Pro 140T GPU"):
            self.assertTrue(chip(name, 0x8086), name)
        for name in ("Intel(R) Arc(TM) A370M Graphics", "Intel(R) Arc(TM) A770 Graphics", "Intel(R) Arc(TM) B580 Graphics", "Intel(R) Arc(TM) Pro A40 Graphics", "Intel(R) Arc(TM) Pro B50 Graphics",
                     "Intel(R) Arc(TM) A370E Graphics", "Intel(R) Iris(R) Xe MAX Graphics", "Intel(R) Data Center GPU Flex 170", "Intel(R) Arc(TM) C580 Graphics"):
            self.assertFalse(chip(name, 0x8086), name)
        self.assertTrue(chip("AMD Radeon(TM) 780M Graphics", 0x1002))
        self.assertFalse(chip("AMD Radeon RX 7900 XTX", 0x1002) or chip("NVIDIA GeForce RTX 5080 Laptop GPU", 0x10DE))

    def test_a_screen_without_new_frames_is_looked_up_again(self):
        s, _, _ = self.play(True)
        s.frames.forget, seen = lambda device=None: seen.append(device), []
        self.second_later(s)
        s.frames.count = lambda device: 7
        self.second_later(s)
        self.assertEqual(seen, [])
        self.second_later(s)
        self.assertEqual(seen, ["S"])

    def test_the_count_of_another_chip_is_no_frame_rate(self):
        s, _, _ = self.play(True)
        other = (0, 5)
        chip, count = [LUID], {LUID: 100, other: 900}
        s.frames.count, s.frames.card = lambda device: count[chip[0]], lambda device: chip[0]
        fps = lambda: self.second_later(s)["game"]["fps"]
        fps()
        self.assertEqual(fps(), 0)                      # a frozen picture on the same chip
        s.frames.forget = lambda device=None: chip.__setitem__(0, other)        # the lookup finds that the screen now hangs on the other chip
        self.assertIsNone(fps())
        count[other] += 120
        self.assertAlmostEqual(fps(), 120, delta=1)     # only that one second is lost
        chip[0] = LUID                                  # back again, found by the lookup of every 30 seconds
        count[LUID] = count[other] + 850
        self.assertIsNone(fps())
        count[LUID] += 120
        self.assertAlmostEqual(fps(), 120, delta=1)

    def test_a_screen_that_moved_is_looked_up_again(self):
        f, opened = winapi.FrameCounter(), []
        self.patch(gdi32=mock.Mock(D3DKMTOpenAdapterFromGdiDisplayName=lambda p: opened.append(1) or 0, D3DKMTQueryStatistics=lambda b: 1))
        self.assertEqual([f.count("S"), f.count("S"), len(opened)], [None, None, 2])

    def test_a_card_switched_on_later_is_found(self):
        self.addCleanup(setattr, vendors, "AmdGpu", vendors.AmdGpu)
        self.addCleanup(setattr, vendors, "IntelGpu", vendors.IntelGpu)
        vendors.AmdGpu = lambda *a, **kw: Off()
        vendors.IntelGpu = lambda *a, **kw: Off()
        cards = [{"name": "Intel", "vendor": 0x8086, "vram": 1, "luid": (0, 1), "soft": False}]
        self.patch(Nvidia=Off, adapters=lambda: list(cards))
        s = sampler.Sampler()
        self.addCleanup(s.close)
        s.ghelper.state = lambda *a: None
        s.read()
        self.assertEqual((s.nv_luid, s.lost), ((0, 1), True))
        cards.append({"name": "RTX", "vendor": 0x10DE, "vram": 9, "luid": LUID, "soft": False})
        winapi.Nvidia = Card
        s.settings_at -= 31
        s.read()
        self.assertEqual((s.nv_luid, s.lost, s.facts()["gpu_max_w"]), (LUID, False, 130.0))

    def test_a_card_windows_does_not_list_yet_is_looked_up_again(self):
        s, _, x = self.play(True)
        self.assertFalse(s.lost)
        s.nv_luid, s.lost = (0, 1), True                # NVIDIA's library knew the card before Windows did
        self.assertEqual(self.second_later(s)["game"]["igpu"], 0)       # no "Wrong graphics chip" meanwhile
        self.patch(adapters=lambda: [{"name": "Intel", "vendor": 0x8086, "vram": 1, "luid": (0, 1), "soft": False}])
        s._find_card()
        self.assertTrue(s.nv.ok and s.lost)

    ARC = {"name": "Intel Arc", "vendor": 0x8086, "vram": 128 * 2 ** 20, "luid": (0, 1), "soft": False}
    RTX = {"name": "RTX", "vendor": 0x10DE, "vram": 16 * 2 ** 30, "luid": LUID, "soft": False}

    def laptop(self, cards, nvidia=Off, eco=False, ac=True, **backend):
        """A laptop with these cards. `backend` describes what Intel's or AMD's library says of the main one."""
        asked = []

        class Chip(Off):
            source, ok, name, luid, integrated, reading = "igcl", True, "Intel Arc", (0, 1), True, {"gpu": 16.0, "gpu_c": None, "gpu_w": 3.0}

            def __init__(self, *a, **kw):
                vars(self).update(backend)

            def read(self):
                asked.append(1)
                return dict(self.reading)
        for name in ("AmdGpu", "IntelGpu"):
            self.addCleanup(setattr, vendors, name, getattr(vendors, name))
            setattr(vendors, name, Chip)
        plugged = {"ac": ac, "batt": 80, "saver": False, "batt_w": 0.0}
        self.patch(Nvidia=nvidia, adapters=lambda: list(cards), power=lambda: dict(plugged))
        s = sampler.Sampler()
        self.addCleanup(s.close)
        s.mode = {"mode": {}, "modes": [], "eco": eco}
        s.ghelper.state = lambda *a: s.mode
        s.pdh.read = lambda: {"gpu_engine": [(engine(1, "3D", (0, 1)), 9.0)], "gpu_mem": [(engine(1, "x", (0, 1)), 120e6)]}
        s.read()
        return s, asked, plugged

    def test_in_eco_the_processors_graphics_are_not_the_card(self):
        cards = [self.ARC]
        s, asked, _ = self.laptop(cards, eco=True)
        x = self.second_later(s)
        self.assertEqual((x["gpu"], x["gpu_w"], x["vram"], x["eco"], s.facts()["gpu_source"], asked), (None, None, None, True, "", []))
        cards.append(self.RTX)                          # Standard again: found at the next look, not before
        winapi.Nvidia, s.mode["eco"] = Card, False
        s.settings_at -= 31
        s.read()
        self.assertEqual((s.nv_luid, s.lost, s.facts()["gpu_source"]), (LUID, False, "nvml"))

    def test_a_card_that_goes_away_is_off_at_once(self):
        class Gone(Card):
            here = True

            def read(self):
                return Card.read(self) if Gone.here else {"gpu": None, "gpu_c": None, "held": {}}
        cards = [self.ARC, self.RTX]
        s, _, plugged = self.laptop(cards, nvidia=Gone)
        self.assertEqual(self.second_later(s)["gpu"], 5)
        Gone.here, plugged["ac"], s.mode["eco"] = False, False, "auto"          # unplugged, with G-Helper's Optimized setting
        self.assertIsNone(self.second_later(s)["gpu"])
        cards.pop()
        winapi.Nvidia = Off
        s.settings_at -= 31
        self.assertIsNone(self.second_later(s)["gpu"])
        self.assertEqual((s.nv_luid, s.facts()["gpu_source"], s.facts()["gpu_max_w"]), ((0, 1), "", None))

    def test_an_amd_or_arc_card_that_goes_away_is_off_at_once(self):
        card = {"name": "Radeon RX 7700S", "vendor": 0x1002, "vram": 8 * 2 ** 30, "luid": LUID, "soft": False}
        for source, vendor, luid in (("adlx", 0x1002, None), ("igcl", 0x8086, LUID)):
            for gone in ({}, {"gpu": None, "gpu_c": None, "gpu_w": None, "gpu_mhz": None, "held": {}}):
                with self.subTest(source=source, gone=gone):
                    s, asked, _ = self.laptop([self.ARC, dict(card, vendor=vendor)], source=source, name="Radeon RX 7700S", luid=luid, integrated=False)
                    self.assertEqual((self.second_later(s)["gpu"], s._sure()), (16.0, True))
                    s.mode["eco"], s.nv.reading = "auto", gone
                    self.assertEqual((self.second_later(s)["gpu"], s._off(), s.facts()["gpu_source"]), (None, True, ""))
                    before = len(asked)
                    self.second_later(s)
                    self.assertEqual(len(asked), before)                    # not asked again every second
                    self.assertTrue(s._look_again())                        # but looked for again, in case it was only a moment

    def test_a_card_that_misses_a_second_is_not_lost(self):
        class Waking(Card):
            silent = 0

            def read(self):
                Waking.silent -= 1
                return {"gpu": None, "gpu_c": None, "held": {}} if Waking.silent >= 0 else Card.read(self)
        s, _, _ = self.laptop([self.ARC, self.RTX], nvidia=Waking)
        for silent, lost in ((1, False), (2, False), (3, True)):
            Waking.silent = silent
            for _ in range(silent):
                self.second_later(s)
            self.assertEqual((s.lost, self.second_later(s)["gpu"]), (lost, 5))

    def test_amds_library_and_windows_mean_the_same_card(self):
        chip = {"name": "AMD Radeon(TM) 780M Graphics", "vendor": 0x1002, "vram": 4 * 2 ** 30, "luid": (0, 2), "soft": False}
        card = {"name": "AMD Radeon(TM) RX 7600S", "vendor": 0x1002, "vram": 4 * 2 ** 30, "luid": LUID, "soft": False}
        big = dict(card, vram=8 * 2 ** 30)
        amd = dict(source="adlx", luid=None, integrated=False)
        for cards, name, size, want in (
                ([chip, card], "AMD Radeon RX 7600S", 4, (LUID, "adlx", True)),         # written differently, and equal in size
                ([chip, big], "Radeon Something", 8, (LUID, "adlx", True)),             # another name: the size tells
                ([chip, card], "Radeon Something", 4, (LUID, "adlx", True)),            # both 4 GB, but only one is a card
                ([chip, card], "Radeon Something", 6, (LUID, "pdh", False)),            # can't be told: Windows' counters only
                ([chip], "AMD Radeon RX 7600S", 8, ((0, 2), "pdh", False)),             # switched off, which AMD's library hasn't noticed
                ([chip], "AMD Radeon RX 7600S", 4, ((0, 2), "pdh", False)),             # the same, and equal in size
                ([dict(chip, name="AMD Radeon(TM) Graphics"), dict(big, name="AMD Radeon")], "AMD Radeon", 8, (LUID, "adlx", True)),
                ([dict(big, name="AMD Radeon(TM) RX Vega M GH Graphics")], "Radeon RX Vega M GH Graphics", 8, (LUID, "adlx", True))):
            with self.subTest(name=name, cards=len(cards), size=size):
                s, _, _ = self.laptop(cards, name=name, vram_total=size * 2 ** 30, **amd)
                self.assertEqual((s.nv_luid, s.facts()["gpu_source"], s._sure()), want)
        x = self.second_later(self.laptop([chip], ok=False)[0])                 # 4 GB set aside for it, and no library of AMD's
        self.assertEqual((x["vram"], x["vram_total"]), (None, None))

    def test_the_built_in_one_is_found_as_well(self):
        chip = {"name": "AMD Radeon(TM) 780M Graphics", "vendor": 0x1002, "vram": 4 * 2 ** 30, "luid": (0, 2), "soft": False}
        for name in ("AMD Radeon 780M", "AMD Radeon 780M Graphics", "Something"):
            s, _, _ = self.laptop([chip], source="adlx", luid=None, integrated=True, name=name, vram_total=4 * 2 ** 30)
            self.assertEqual((s.nv_luid, s.facts()["gpu_source"], s._sure(), s._chip()), ((0, 2), "adlx", False, True), name)

    def test_intels_first_answer_is_no_silence(self):
        card = {"name": "Arc", "vendor": 0x8086, "vram": 16 * 2 ** 30, "luid": LUID, "soft": False}
        nothing = {"gpu": None, "gpu_c": None, "gpu_w": None, "gpu_mhz": None, "held": {}}
        s, _, _ = self.laptop([self.ARC, card], eco="auto", luid=LUID, integrated=False, reading=dict(nothing, first=True))
        self.assertEqual((s.mute, s._off(), s.facts()["gpu_source"]), (False, False, "igcl"))
        s.nv.reading = nothing                          # but from then on it is
        self.second_later(s)
        self.assertEqual((s.mute, s._off()), (True, True))

    def test_misses_from_before_a_rest_do_not_count(self):
        class Waking(Card):
            silent = 0

            def read(self):
                Waking.silent -= 1
                return {"gpu": None, "gpu_c": None, "held": {}} if Waking.silent >= 0 else Card.read(self)
        s, _, plugged = self.laptop([self.ARC, self.RTX], nvidia=Waking)
        Waking.silent = 2
        self.second_later(s), self.second_later(s)
        plugged["ac"] = False
        self.assertTrue(self.second_later(s)["asleep"])
        plugged["ac"], Waking.silent = True, 1
        self.second_later(s)
        self.assertEqual((s.lost, s.misses), (False, 1))

    def test_built_in_graphics_have_no_video_memory_to_fill(self):
        for backend in ({}, {"ok": False}):             # with Intel's library, and with Windows' counters alone
            s, _, _ = self.laptop([self.ARC], **backend)
            x = self.second_later(s)
            self.assertEqual((x["vram"], x["vram_total"], x["gpu"] is None), (None, None, False), backend)

    def test_a_game_on_the_wrong_chip_shows_without_nvidia(self):
        card = {"name": "Radeon", "vendor": 0x1002, "vram": 8 * 2 ** 30, "luid": LUID, "soft": False}
        for integrated, sure in ((False, True), (True, False), (None, False)):
            s, _, _ = self.laptop([self.ARC, card], source="adlx", name="Radeon", luid=None, integrated=integrated)
            self.assertEqual((s.nv_luid, s.lost, s._sure()), (LUID, True, sure))

    def test_an_unused_card_is_left_asleep_on_battery(self):
        class Awake(Card):
            asked = 0

            def read(self):
                Awake.asked += 1
                return Card.read(self)
        s, _, plugged = self.laptop([self.ARC, self.RTX], nvidia=Awake, ac=False)
        x = self.second_later(s)
        self.assertEqual((Awake.asked, x["asleep"], x["gpu"], x["gpu_w"], s.lost), (0, True, 0.0, None, False))
        idle, draws = s.pdh.read, lambda: {"gpu_engine": [(engine(1, "3D"), 9.0)]}
        for _ in range(3):                              # drawing for one second now and then is no use of the card
            s.pdh.read = draws
            self.assertEqual((self.second_later(s)["gpu"], Awake.asked), (9.0, 0))
            s.pdh.read = idle
            self.assertEqual((self.second_later(s)["gpu"], Awake.asked), (0.0, 0))
        s.pdh.read = draws                              # a program that goes on drawing: it is awake anyway
        self.assertEqual([self.second_later(s)["gpu"] for _ in range(2)], [9.0, 5])
        self.assertEqual(Awake.asked, 1)
        s.pdh.read, plugged["ac"] = (lambda: {"gpu_engine": [(engine(1, "3D", (0, 1)), 9.0)]}), True
        self.assertEqual((self.second_later(s)["gpu"], Awake.asked), (5, 2))

    def test_a_backend_that_stops_answering_is_replaced(self):
        s, _, _ = self.laptop([self.ARC], reading={})
        self.assertTrue(s.mute and s._look_again())
        s, _, _ = self.laptop([self.ARC])
        self.assertFalse(s._look_again())               # it works, and there is no other card

    def test_a_fixed_thermal_zone_is_no_sensor(self):
        s, _, _ = self.laptop([self.ARC])
        fixed, real = ("TZ00", 3682.0), lambda c: ("THRM", 2731.5 + 10 * c)
        seen = lambda c, cpu: [n for n, _ in s._live_zones([fixed, real(c)], cpu)]
        for i in range(40):
            self.assertEqual(seen(50, 5), ["TZ00", "THRM"])                     # at rest both may stand still
        out = [seen(60 + i % 9, 60) for i in range(40)]
        self.assertEqual((out[0], out[-1]), (["TZ00", "THRM"], ["THRM"]))
        fixed = ("TZ00", 3600.0)
        self.assertEqual(seen(60, 60), ["TZ00", "THRM"])                        # it moves after all

    def test_clock_without_the_actual_frequency(self):
        d = {"core_base": [("0,0", 2900.0), ("0,1", 2300.0), ("0,_Total", 2900.0)],
             "cpu_perf": [("0,0", 150.0), ("0,1", 100.0), ("0,_Total", 125.0), ("_Total", 125.0)]}
        x = sampler.Sampler._cpu(d)
        self.assertEqual((x["cpu_top"], x["cpu_mhz"], x["cpu_base"], x["cpu_perf"]), (4350, 3325, 2900, 125))
        x = sampler.Sampler._cpu(dict(d, core_mhz=[("0,0", 4100.0)], cpu_mhz=[("_Total", 3000.0)]))
        self.assertEqual((x["cpu_top"], x["cpu_mhz"]), (4100, 3000))
        self.assertIsNone(sampler.Sampler._cpu({})["cpu_top"])

    def test_errors_while_recording_reach_the_window(self):
        class Fine:
            prev = 1

            def __init__(self, *a):
                pass

            def read(self):                             # like the real one: nothing to compare with after an error
                p, self.prev = self.prev, 1
                return {"n": 1} if p else None

            def facts(self):
                return {}

            def close(self):
                pass
        real, seen, done = sampler.Sampler, [], threading.Event()
        self.addCleanup(setattr, sampler, "Sampler", real)
        sampler.Sampler = Fine

        def sink(*a):
            raise OSError("broken")
        loop = sampler.Loop(sink, every=0, on_error=lambda e: (seen.append(str(e)), done.set()))
        loop.start()
        self.assertTrue(done.wait(8))
        loop.stop.set()
        loop.join(4)
        self.assertEqual(seen, ["broken"])


if __name__ == "__main__":
    unittest.main()
