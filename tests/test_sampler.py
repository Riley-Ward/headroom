"""The sampler with made-up sensors: what it counts, and what it does when something goes away."""
import os, sys, threading, unittest
from unittest import mock
from app import games, sampler, session, vendors, winapi

LUID = (0, 0x1234)


def engine(pid, kind, luid=LUID, n=0):
    return "pid_%d_luid_0x%08X_0x%08X_phys_0_eng_%d_engtype_%s" % (pid, luid[0], luid[1], n, kind)


class Off:
    """winapi.Nvidia without a card."""
    ok = False
    broken = False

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

    def test_the_power_meters_of_amd_laptops(self):
        """Names as on real ones: a Zephyrus G14 has the first four."""
        watts = lambda *meters: sampler.Sampler._cpu({"energy": [(n, 1000.0 * w) for n, w in meters]})["cpu_w"]
        g14 = [("VDDCR_VDD Power", 5), ("VDDCR_SOC Power", 3), ("Current Socket Power", 24), ("Apu Power", 23)]
        self.assertEqual(watts(*g14), 24)               # the parts, and the same thing under a second name, don't count twice
        self.assertEqual(watts(*g14, ("rapl_package0_pkg", 25)), 25)
        self.assertEqual(watts(*g14, ("RAPL_Package0_PKG", 0)), 24)             # a meter that is there, but doesn't work
        self.assertEqual(watts(("Apu Power", 40), ("CPU Power", 15)), 40)
        self.assertEqual(watts(("CPU Power", 15)), 15)
        self.assertIsNone(watts(("VDDCR_SOC Power", 3)))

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

            def source(_, device):
                return self.wired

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

    def test_a_game_ends_with_its_window_and_not_with_its_program(self):
        """Overwatch kept a core busy for 17 seconds after its window had closed."""
        s, shown, x = self.play(True)
        t, now = session.Tracker(), {"front": 11, "open": True, "gpu": 60.0}
        self.patch(foreground=lambda: (1, now["front"]), has_window=lambda pids, main: now["open"] and (pids, main) == ({11, 12}, 1))
        s.pdh.read = lambda: {"gpu_engine": [(engine(12, "3D"), now["gpu"])], "gpu_mem": [(engine(12, "x"), 2e9)]}

        def modes(seconds, **new):
            now.update(new)
            out = []
            for _ in range(seconds):
                t.add(self.second_later(s), s.facts())
                out.append(t.game["pid"] if t.game else None)
            return out
        self.assertEqual(modes(5), [12] * 5)
        self.assertEqual(modes(30, front=21, gpu=0), [12] * 30)                 # minimized: its window is still there
        self.assertEqual(modes(10, open=False, gpu=30), [12] * 10)              # it draws, so it isn't closing
        self.assertEqual(modes(1, gpu=0) + modes(5, open=True), [12] * 6)       # a new window took the place of the old one
        self.assertEqual(modes(2, open=False) + modes(3, open=True, front=11), [12] * 5)
        self.assertEqual(modes(17, open=False, front=21), [12] * 3 + [None] * 14)
        self.assertEqual(modes(2, open=True, front=11, gpu=60), [12] * 2)       # the user has thought better of it

    def test_a_game_never_seen_in_front_is_not_over(self):
        """The window of some games from Microsoft's store belongs to another program."""
        s, _, x = self.play(True, 21)
        self.patch(has_window=lambda *a: False)
        self.assertTrue(all(self.second_later(s)["game"] for _ in range(5)))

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
        s.frames.source = s.frames.card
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

    def test_the_count_of_another_output_is_no_frame_rate(self):
        """Windows can give a screen another output of the same chip. That second showed some 45,000 fps, and the chart was flat next to it."""
        f = winapi.FrameCounter()
        s, _, _ = self.play(True)
        output, count = [0], {0: 100, 1: 45000}
        s.frames.count, s.frames.source = lambda device: count[output[0]], lambda device: (*LUID, output[0])
        def fps():
            count[output[0]] += 120
            return self.second_later(s)["game"]["fps"]
        fps()
        self.assertAlmostEqual(fps(), 120, delta=1)
        output[0] = 1
        self.assertIsNone(fps())
        self.assertAlmostEqual(fps(), 120, delta=1)     # only that one second is lost
        f.where["S"] = (5, 0, 0)
        card, source = f.card("S"), f.source("S")
        f.where["S"] = (5, 0, 1)
        self.assertEqual(f.card("S"), card)
        self.assertNotEqual(f.source("S"), source)

    def test_very_high_frame_rates(self):
        """A light game without a cap passed 2,000 fps, and all seconds above that were thrown away."""
        s, _, _ = self.play(True)
        count = [0]
        s.frames.count = lambda device: count[0]
        def fps(more):
            count[0] = more(count[0])
            return self.second_later(s)["game"]["fps"]
        fps(lambda n: 5_000_000)
        for rate in (1990, 2400, 9000):
            self.assertAlmostEqual(fps(lambda n: n + rate), rate, delta=0.02 * rate)
        self.assertIsNone(fps(lambda n: 100))           # the count started anew
        self.assertAlmostEqual(fps(lambda n: n + 2400), 2400, delta=50)
        count[0] = 2 ** 32 - 1000
        fps(lambda n: n)
        self.assertAlmostEqual(fps(lambda n: 1400), 2400, delta=50)     # it has room for 32 bits only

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
        self.assertEqual((s.nv_luid, s.lost, s.facts()["gpu_max_w"], s.facts()["gpu_base_w"]), (LUID, False, 130.0, 80.0))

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
        self.assertEqual((s.nv_luid, s.facts()["gpu_source"], s.facts()["gpu_max_w"], s.facts()["gpu_base_w"]), ((0, 1), "", None, None))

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
        s.nv.max_w = s.nv.base_w = 120.0                # the one limit that Intel's library tells is the normal one already
        self.assertEqual((s.facts()["gpu_max_w"], s.facts()["gpu_base_w"]), (120.0, None))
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


class AmdLaptops(unittest.TestCase):
    """End-to-end checks for the three AMD laptop layouts, with specs from Notebookcheck reviews."""

    IGPU = (0, 0x101)
    DGPU = (0, 0x202)

    def _run(self, model, cards, cpu_name, cores, ram_gb, refresh, nv_cls, alt_cfg, pdh_fn, wired,
             fps=90, cpu_base=4000.0, core_mhz=4750.0, cpu_limit=100.0, cpu_flags=0, boost=2, energy=()):
        import json, tempfile
        from app import probe, report, session

        class Alt:
            ok = False
            broken = False
            source = "adlx"

            def __init__(self, *a, **kw):
                if alt_cfg:
                    self.ok = True
                    vars(self).update(alt_cfg)

            def read(self):
                return dict(alt_cfg.get("reading", {})) if alt_cfg else {}

            def close(self):
                pass

        class Frames:
            def forget(self, device=None):
                pass

            def source(self, device):
                return self.card(device)

            def card(self, device):
                return wired

            def count(self, device):
                self.n = getattr(self, "n", 0) + int(fps)
                return self.n

        class FakePdh:
            def __init__(self):
                self.c = {"gpu_engine": 1, "gpu_mem": 1, "gpu_shared": 1, "zone_temp": 1,
                          "core_mhz": 1, "core_base": 1, "cpu_perf": 1, "cpu_limit": 1, "cpu_flags": 1}
                if energy:
                    self.c["energy"] = 1

            def read(self):
                base = pdh_fn()
                base.setdefault("energy", energy)
                base.setdefault("zone_temp", [("THRM", 2731.5 + 820)])
                base.setdefault("zone_reason", [("THRM", 0)])
                base.setdefault("zone_passive", [("THRM", 100)])
                base.setdefault("core_mhz", [("0,%d" % i, core_mhz if i == 0 else core_mhz - 400) for i in range(cores)])
                base.setdefault("core_base", [("0,%d" % i, cpu_base) for i in range(cores)])
                base.setdefault("cpu_perf", [("0,%d" % i, 100.0 * core_mhz / cpu_base) for i in range(cores)]
                                + [("_Total", 100.0 * (core_mhz - 300) / cpu_base)])
                base.setdefault("cpu_limit", [("_Total", cpu_limit)])
                base.setdefault("cpu_flags", [("_Total", cpu_flags)])
                base.setdefault("dpc", [("_Total", 0.4)])
                base.setdefault("disk_idle", [("0 C:", 98.0)])
                base.setdefault("disk_lat", [("0 C:", 0.001)])
                base.setdefault("disk_bytes", [("_Total", 1e6)])
                base.setdefault("pages_in", [("", 5)])
                return base

            def close(self):
                pass

        tick = [0]

        def procs(threads_of=None):
            tick[0] += 1
            t = tick[0]
            return {
                0: winapi.Proc(0, "Idle", t * int((cores - 4.0) * 1e7), 0, 0, 0, None),
                1234: winapi.Proc(1234, "witcher3.exe", t * int(4.0 * 1e7), 100, int(7e9), t * int(1e6),
                                  {1: t * int(0.85 * 1e7), 2: t * int(0.5 * 1e7)}),
            }

        with mock.patch.object(winapi, "Nvidia", nv_cls), \
             mock.patch.object(winapi, "adapters", lambda: list(cards)), \
             mock.patch.object(winapi, "Counters", FakePdh), \
             mock.patch.object(winapi, "FrameCounter", Frames), \
             mock.patch.object(winapi, "processes", procs), \
             mock.patch.object(winapi, "process_path", lambda pid: r"C:\Games\SteamLibrary\steamapps\common\The Witcher 3\bin\x64\witcher3.exe"), \
             mock.patch.object(winapi, "foreground", lambda: (1, 1234)), \
             mock.patch.object(winapi, "window_monitor", lambda h: (r"\\.\DISPLAY1", True)), \
             mock.patch.object(winapi, "cpu_times", lambda: (tick[0] * int((cores - 4.0) * 1e7), tick[0] * int(cores * 1e7))), \
             mock.patch.object(winapi, "memory", lambda: {"ram_total": ram_gb * 2 ** 30, "ram_free": int(ram_gb * 0.5 * 2 ** 30), "commit": 55.0}), \
             mock.patch.object(winapi, "power", lambda: {"ac": True, "batt": 95, "saver": False, "batt_w": 0.0}), \
             mock.patch.object(winapi, "cpu_boost", lambda ac=True: boost), \
             mock.patch.object(winapi, "model", lambda: model), \
             mock.patch.object(winapi, "settings", lambda: {"display": r"\\.\DISPLAY1", "display_card": "", "refresh": refresh,
                                                            "power_mode": "Balanced", "memory_integrity": True,
                                                            "background_recording": False, "cpu_name": cpu_name, "cores": cores}), \
             mock.patch.object(vendors, "AmdGpu", Alt), \
             mock.patch.object(vendors, "IntelGpu", Alt):
            s = sampler.Sampler()
            self.addCleanup(s.close)
            s.ghelper.state = lambda *a: None
            with tempfile.TemporaryDirectory() as tmp:
                tr = session.Tracker(tmp)
                try:
                    t0 = 1000.0
                    with mock.patch("app.sampler.time.monotonic", return_value=t0):
                        s.read()
                    last = None
                    for i in range(1, 75):
                        with mock.patch("app.sampler.time.monotonic", return_value=t0 + i):
                            x = s.read()
                        if x:
                            last = x
                            tr.add(x, s.facts())
                    facts = s.facts()
                    view = tr.view
                    hw = probe.report(facts, last, s)
                    hw_text = probe.text(probe.lines(hw))
                finally:
                    path = tr.close()
                with open(path[:-5] + ".json", encoding="utf-8") as f:
                    summary = json.load(f)
                with open(path, encoding="utf-8") as f:
                    page = f.read()
                return s, facts, last, view, hw, hw_text, summary, page

    def test_amd_gpu_classification_and_matching(self):
        for name, want in (
            ("AMD Radeon(TM) 780M Graphics", True),
            ("AMD Radeon(TM) 780M", True),
            ("AMD Radeon 890M", True),
            ("AMD Radeon(TM) 8060S Graphics", True),
            ("AMD Radeon(TM) 8050S", True),
            ("AMD Radeon(TM) 680M", True),
            ("AMD Radeon(TM) 610M Graphics", True),
            ("AMD Radeon(TM) Graphics", True),
            ("AMD Radeon(TM) RX Vega 8 Graphics", True),
            ("AMD Radeon RX 7700S", False),
            ("AMD Radeon™ RX 7700S", False),
            ("AMD Radeon(TM) RX 6600M Graphics", False),
            ("AMD Radeon(TM) RX 5600M Graphics", False),
            ("AMD Radeon(TM) RX 5500M Graphics", False),
            ("AMD Radeon PRO W7500 Graphics", False),
            ("AMD Radeon Pro WX 3200 Graphics", False),
            ("AMD Radeon(TM) RX Vega M GH Graphics", False),
        ):
            self.assertEqual(sampler._built_in({"name": name, "vendor": 0x1002, "vram": 4 * 2 ** 30}), want, name)
        cards = [{"name": "AMD Radeon(TM) 780M", "vendor": 0x1002, "vram": 4 * 2 ** 30, "luid": self.IGPU, "soft": False},
                 {"name": "AMD Radeon™ RX 7700S", "vendor": 0x1002, "vram": 8 * 2 ** 30, "luid": self.DGPU, "soft": False}]
        from types import SimpleNamespace
        alt = SimpleNamespace(source="adlx", luid=None, integrated=False, name="Radeon RX 7700S", vram_total=0)
        self.assertEqual(sampler._listed(alt, cards)["luid"], self.DGPU)

    def test_adlx_igpu_only_does_not_replace_listed_amd_dgpu(self):
        cards = [{"name": "AMD Radeon(TM) 780M Graphics", "vendor": 0x1002, "vram": 4 * 2 ** 30, "luid": self.IGPU, "soft": False},
                 {"name": "AMD Radeon RX 7700S", "vendor": 0x1002, "vram": 8 * 2 ** 30, "luid": self.DGPU, "soft": False}]
        alt_cfg = {"name": "AMD Radeon 780M Graphics", "integrated": True, "luid": None, "vram_total": 4 * 2 ** 30,
                   "has": frozenset({4, 5, 7, 9}), "reading": {"gpu": 12.0, "gpu_w": 8.0, "gpu_c": 52, "gpu_mhz": 800}}
        s, facts, *_ = self._run(
            "Framework Laptop 16", cards, "AMD Ryzen 9 7940HS w/ Radeon 780M Graphics", 16, 32, (2560, 1600, 165, 165),
            Off, alt_cfg, lambda: {"gpu_engine": [(engine(1234, "3D", self.DGPU), 97.0)], "gpu_mem": [(engine(1234, "x", self.DGPU), int(6e9))], "gpu_shared": []},
            self.IGPU)
        self.assertEqual((s.nv_luid, facts["gpu_source"], facts["gpu_name"], s._sure()), (self.DGPU, "pdh", "AMD Radeon RX 7700S", False))

    def test_zephyrus_g14_8945hs_rtx_4070(self):
        # Notebookcheck: ASUS ROG Zephyrus G14 GA403UI (Ryzen 9 8945HS, RTX 4070 Laptop GPU 90 W, 2880x1800 120 Hz, 32 GB)
        class Nv4070:
            ok = True
            broken = False
            name = "RTX 4070 Laptop GPU"
            driver = "566.36"
            max_w = 90.0
            base_w = 70.0
            max_mhz = 1605

            def read(self):
                return {"gpu": 97.0, "gpu_w": 88.5, "gpu_lim": 90.0, "gpu_c": 76, "gpu_target": 87, "gpu_mhz": 1950,
                        "reasons": winapi.R_POWER, "vram": int(6.2 * 2 ** 30), "vram_total": 8 * 2 ** 30, "held": {}}

            def close(self):
                pass

        cards = [{"name": "AMD Radeon(TM) 780M Graphics", "vendor": 0x1002, "vram": 512 * 2 ** 20, "luid": self.IGPU, "soft": False},
                 {"name": "NVIDIA GeForce RTX 4070 Laptop GPU", "vendor": 0x10DE, "vram": 8 * 2 ** 30, "luid": self.DGPU, "soft": False}]
        pdh = lambda: {"gpu_engine": [(engine(1234, "3D", self.DGPU), 97.0), (engine(1234, "3D", self.IGPU), 10.0)],
                       "gpu_mem": [(engine(1234, "x", self.DGPU), int(6.2 * 2 ** 30))], "gpu_shared": []}
        s, facts, last, view, hw, hw_text, summary, page = self._run(
            "ASUSTeK ROG Zephyrus G14 GA403UI", cards, "AMD Ryzen 9 8945HS w/ Radeon 780M Graphics", 16, 32,
            (2880, 1800, 120, 120), Nv4070, None, pdh, self.IGPU, fps=85,
            energy=[("RAPL_Package0_PKG", 35000.0), ("RAPL_Package0_PP0", 22000.0)])
        self.assertEqual((view["code"], last["cpu_w"], s._sure()), ("gpu_power", 35.0, True))
        self.assertEqual(last["game"]["via"], "AMD Radeon(TM) 780M Graphics")
        self.assertIn("detour", [a["code"] for a in view["also"]])
        self.assertIn("Screen driven by: AMD Radeon(TM) 780M Graphics", hw_text)
        self.assertNotIn("Slowdown timers", hw_text)
        self.assertEqual(hw["sensors"]["nvml_held_keys"], [])
        self.assertIn("AMD Ryzen 9 8945HS w/ Radeon 780M Graphics", hw_text)
        self.assertIn("RTX 4070 Laptop GPU", page)

    def test_framework_16_7940hs_rx_7700s(self):
        # Notebookcheck: Framework Laptop 16 (Ryzen 9 7940HS, RX 7700S 100 W, 2560x1600 165 Hz, 32 GB)
        cards = [{"name": "AMD Radeon(TM) 780M Graphics", "vendor": 0x1002, "vram": 512 * 2 ** 20, "luid": self.IGPU, "soft": False},
                 {"name": "AMD Radeon RX 7700S", "vendor": 0x1002, "vram": 8 * 2 ** 30, "luid": self.DGPU, "soft": False}]
        alt_cfg = {"name": "AMD Radeon RX 7700S", "integrated": False, "luid": None, "vram_total": 8 * 2 ** 30,
                   "has": frozenset(vendors._ADLX_METRICS),
                   "reading": {"gpu": 98.0, "gpu_w": 98.0, "gpu_lim": None, "gpu_c": 79, "gpu_target": None,
                               "gpu_mhz": 2200, "reasons": 0, "vram": int(6.5 * 2 ** 30), "vram_total": 8 * 2 ** 30, "held": {}}}
        pdh = lambda: {"gpu_engine": [(engine(1234, "3D", self.DGPU), 98.0), (engine(1234, "3D", self.IGPU), 12.0)],
                       "gpu_mem": [(engine(1234, "x", self.DGPU), int(6.5 * 2 ** 30))], "gpu_shared": []}
        s, facts, last, view, hw, hw_text, summary, page = self._run(
            "Framework Laptop 16", cards, "AMD Ryzen 9 7940HS w/ Radeon 780M Graphics", 16, 32,
            (2560, 1600, 165, 165), Off, alt_cfg, pdh, self.IGPU, fps=99)
        self.assertEqual((view["code"], facts["gpu_source"], s._sure()), ("gpu_full", "adlx", True))
        self.assertIn("AMD's driver doesn't say", view["main"]["detail"])
        self.assertNotIn("nothing is holding it back", view["main"]["detail"])
        self.assertIn("detour", [a["code"] for a in view["also"]])
        self.assertIn("GPU load: ADLX (AMD)", hw_text)
        self.assertNotIn("Slowdown timers", hw_text)
        # Game mistakenly running on Radeon 780M must trigger wrong_gpu.
        pdh_wrong = lambda: {"gpu_engine": [(engine(1234, "3D", self.DGPU), 2.0), (engine(1234, "3D", self.IGPU), 92.0)],
                             "gpu_mem": [(engine(1234, "x", self.IGPU), int(400 * 2 ** 20))], "gpu_shared": []}
        self.assertEqual(self._run(
            "Framework Laptop 16", cards, "AMD Ryzen 9 7940HS w/ Radeon 780M Graphics", 16, 32,
            (2560, 1600, 165, 165), Off, alt_cfg, pdh_wrong, self.IGPU, fps=35)[3]["code"], "wrong_gpu")

    def test_framework_13_7840u_radeon_780m_only(self):
        # Notebookcheck: Framework Laptop 13 (Ryzen 7 7840U, Radeon 780M, 2256x1504 60 Hz, 16 GB, 4 GB UMA reserve)
        cards = [{"name": "AMD Radeon(TM) 780M Graphics", "vendor": 0x1002, "vram": 4 * 2 ** 30, "luid": self.IGPU, "soft": False}]
        alt_cfg = {"name": "AMD Radeon 780M Graphics", "integrated": True, "luid": None, "vram_total": 4 * 2 ** 30,
                   "has": frozenset({4, 5, 7, 8, 9, 12}),
                   "reading": {"gpu": 97.0, "gpu_w": 20.0, "gpu_lim": None, "gpu_c": 76, "gpu_target": None,
                               "gpu_mhz": 2600, "reasons": 0, "vram": int(3.2 * 2 ** 30), "vram_total": 4 * 2 ** 30, "held": {}}}
        pdh = lambda: {"gpu_engine": [(engine(1234, "3D", self.IGPU), 97.0)],
                       "gpu_mem": [(engine(1234, "x", self.IGPU), int(3.2 * 2 ** 30))],
                       "gpu_shared": [(engine(1234, "x", self.IGPU), int(4.5 * 2 ** 30))]}
        s, facts, last, view, hw, hw_text, summary, page = self._run(
            "Framework Laptop 13", cards, "AMD Ryzen 7 7840U w/ Radeon 780M Graphics", 16, 16,
            (2256, 1504, 60, 60), Off, alt_cfg, pdh, self.IGPU, fps=42, cpu_base=3300.0, core_mhz=3900.0)
        self.assertTrue(s._chip())
        self.assertIsNone(last["vram"])
        self.assertIsNone(last["vram_total"])
        self.assertEqual(s._memory_by_pid(pdh())[1234], int(3.2 * 2 ** 30) + int(4.5 * 2 ** 30))
        self.assertEqual((view["code"], facts["gpu_source"]), ("gpu_full", "adlx"))
        self.assertNotIn("detour", [a["code"] for a in view["also"]])
        self.assertNotIn("Slowdown timers", hw_text)
        self.assertIn("GPU clock & VRAM: Partial", hw_text)


if __name__ == "__main__":
    unittest.main()
