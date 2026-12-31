"""The first look at a Linux laptop, tried with made-up files and with stand-ins for the X server and the Wayland desktop.
The stand-ins follow the published protocols. They don't prove that a real desktop answers the same way."""
import fnmatch
import os
import re
import socket
import struct
import threading
import time
import unittest
from unittest import mock

from tools import headroom_look as look

SECRET = "PF0SECRET"


class Made(look.Files):
    def __init__(self, files):
        self.files = files

    def read(self, path):
        v = self.files.get(path)
        return v(path) if callable(v) else v

    def find(self, pattern):
        """As a shell does it: a star stays within its part of the path, and folders count too."""
        n, every = pattern.count("/"), set()
        for p in self.files:
            every.add("/".join(p.split("/")[:n + 1]))
        parts = pattern.split("/")
        return sorted(p for p in every if len(p.split("/")) == len(parts) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(p.split("/"), parts)))

    def there(self, path):
        return path in self.files


CPU = "/sys/devices/system/cpu/"
RAPL, WMI = "/sys/class/powercap/intel-rapl:0", "/sys/class/firmware-attributes/lenovo-wmi-other-0/attributes/"
LEGION = {
    "/etc/os-release": 'NAME="CachyOS Linux"\nPRETTY_NAME="CachyOS"\nID=cachyos',
    "/sys/class/dmi/id/sys_vendor": "LENOVO", "/sys/class/dmi/id/product_name": "82RB", "/sys/class/dmi/id/product_version": "Legion 5 15IAH7H",
    "/sys/class/dmi/id/product_serial": None, "/sys/module/nvidia/version": "620.85.02",
    "/proc/cpuinfo": "processor\t: 0\nmodel name\t: 12th Gen Intel(R) Core(TM) i7-12700H\nprocessor\t: 1\nmodel name\t: 12th Gen Intel(R) Core(TM) i7-12700H",
    CPU + "cpufreq/policy0/scaling_driver": "intel_pstate", CPU + "cpufreq/policy0/scaling_governor": "powersave",
    CPU + "cpufreq/policy0/energy_performance_preference": "balance_performance",
    CPU + "cpufreq/policy0/scaling_cur_freq": "3100000", CPU + "cpufreq/policy1/scaling_cur_freq": "4600000",
    CPU + "cpufreq/policy0/base_frequency": "2300000", CPU + "intel_pstate/no_turbo": "0",
    CPU + "cpu0/thermal_throttle/package_throttle_count": "12", CPU + "cpu1/thermal_throttle/package_throttle_count": "12",
    RAPL + "/name": "package-0", RAPL + "/energy_uj": None, RAPL + "/constraint_0_name": "long_term", RAPL + "/constraint_0_power_limit_uw": "115000000",
    "/sys/class/powercap/intel-rapl:0:0/name": "core",
    "/sys/firmware/acpi/platform_profile": "balanced", "/sys/firmware/acpi/platform_profile_choices": "low-power balanced performance custom",
    WMI + "ppt_pl1_spl/current_value": "95", WMI + "ppt_pl1_spl/default_value": "95", WMI + "ppt_pl1_spl/min_value": "55", WMI + "ppt_pl1_spl/max_value": "115",
    WMI + "dgpu_didvid/current_value": "1234",
    "/sys/class/firmware-attributes/thinklmi/attributes/SecureBoot/current_value": "Enable",
    "/sys/class/power_supply/BAT0/type": "Battery", "/sys/class/power_supply/BAT0/status": "Discharging", "/sys/class/power_supply/BAT0/capacity": "77",
    "/sys/class/power_supply/BAT0/voltage_now": "15000000", "/sys/class/power_supply/BAT0/current_now": "2000000", "/sys/class/power_supply/BAT0/serial_number": SECRET,
    "/sys/class/power_supply/ACAD/type": "Mains", "/sys/class/power_supply/ACAD/online": "1",
    "/sys/class/power_supply/hidpp_battery_0/type": "Battery", "/sys/class/power_supply/hidpp_battery_0/scope": "Device",
    "/sys/class/hwmon/hwmon0/name": "coretemp", "/sys/class/hwmon/hwmon0/temp1_input": "81000", "/sys/class/hwmon/hwmon0/temp1_label": "Package id 0",
    "/sys/class/hwmon/hwmon0/temp1_max": "100000", "/sys/class/hwmon/hwmon0/temp2_input": "79000", "/sys/class/hwmon/hwmon0/temp2_label": "Core 0",
    "/sys/class/hwmon/hwmon0/temp3_input": "80000", "/sys/class/hwmon/hwmon0/temp3_label": "Core 4",
    "/sys/class/hwmon/hwmon1/name": "nvme",
    "/proc/meminfo": "MemTotal:       16777216 kB\nMemFree: 1 kB\nMemAvailable:    8388608 kB",
    "/run/udev/data/+dmi:id": "I:1\nE:MEMORY_DEVICE_0_SIZE=17179869184\nE:MEMORY_DEVICE_0_TYPE=DDR5\nE:MEMORY_DEVICE_0_FORM_FACTOR=SODIMM\n"
                              "E:MEMORY_DEVICE_0_DATA_WIDTH=64\nE:MEMORY_DEVICE_0_SERIAL_NUMBER=%s\nE:MEMORY_DEVICE_1_PRESENT=0" % SECRET,
    "/proc/pressure/cpu": "some",
    "/sys/class/drm/card1/device/uevent": "DRIVER=i915\nPCI_ID=8086:46A6", "/sys/class/drm/card1/device/power/runtime_status": "active",
    "/sys/class/drm/card1/gt/gt0/rps_act_freq_mhz": "350",
    "/sys/class/drm/card1-eDP-1/status": "connected", "/sys/class/drm/card1-eDP-1/modes": "2560x1440\n2560x1440",
    "/sys/class/drm/card2/device/uevent": "DRIVER=nvidia\nPCI_ID=10DE:24A0", "/sys/class/drm/card2/device/power/runtime_status": "suspended",
    "/sys/class/drm/card2/device/gpu_busy_percent": "must not be asked",
    "/sys/bus/pci/devices/0000:01:00.0/vendor": "0x10de", "/sys/bus/pci/devices/0000:01:00.0/class": "0x030000",
    "/sys/bus/pci/devices/0000:01:00.0/power/runtime_status": "suspended",
    "/sys/bus/pci/devices/0000:01:00.1/vendor": "0x10de", "/sys/bus/pci/devices/0000:01:00.1/class": "0x040300",
}


def text(rows):
    return "\n".join("%s: %s" % r for r in rows)


class Parts(unittest.TestCase):
    f = Made(LEGION)

    def setUp(self):
        if os.name == "nt":                             # there, Python looks for the C library in its own program file, and the Microsoft Store's Python may not be opened
            p = mock.patch.object(look.platform, "libc_ver", lambda: ("", ""))
            p.start()
            self.addCleanup(p.stop)

    def test_model_and_driver_are_told_even_if_the_card_sleeps(self):
        said = text(look.system(self.f))
        self.assertIn("Model: LENOVO / 82RB / Legion 5 15IAH7H", said)
        self.assertIn("NVIDIA driver: 620.85.02", said)
        self.assertIn("NVIDIA driver: not loaded", text(look.system(Made({}))))

    def test_processor(self):
        said = text(look.processor(self.f))
        for part in ("i7-12700H", "Threads: 2", "4600 MHz", "2300 MHz (base_frequency), can't be read (acpi_cppc)", "no_turbo 0, boost can't be read", "package_throttle_count: highest 12"):
            self.assertIn(part, said)

    def test_power(self):
        said = text(look.power(self.f))
        for part in ("Meter package-0 (intel-rapl:0): energy closed to users; limits: long_term 115 W", "Power mode: balanced of: low-power",
                     "ppt_pl1_spl: now 95, normal 95, from 55 to 115", "Battery: Discharging, 77%, 30.0 W", "Mains: online 1"):
            self.assertIn(part, said)
        for part in ("core", "didvid", "SecureBoot", "hidpp"):
            self.assertNotIn(part, said)
        self.assertEqual(said.count("Battery"), 1)

    def test_an_open_energy_meter_is_told(self):
        self.assertIn("energy open to everyone", text(look.power(Made({**LEGION, RAPL + "/energy_uj": "123"}))))

    def test_heat(self):
        said = text(look.heat(self.f))
        self.assertIn("coretemp: Package id 0 81, 2 cores, highest 80", said)
        self.assertIn("Others: nvme", said)

    def test_memory_without_serial_numbers(self):
        said = text(look.memory(self.f))
        for part in ("Memory: 16.0 GB, 8.0 GB free", "Slot 0: 16 GB DDR5 SODIMM 64 bits", "Slot 1: empty", "cpu yes, memory no, io no"):
            self.assertIn(part, said)

    def test_a_sleeping_card_is_left_alone(self):
        said = text(look.cards(self.f))
        self.assertIn("Card 1: i915, id 8086:46A6, active, screens: eDP-1", said)
        self.assertIn("rps_act_freq_mhz 350", said)
        self.assertIn("Card 2: nvidia, id 10DE:24A0, suspended", said)
        self.assertNotIn("must not", said)
        load = mock.Mock(side_effect=AssertionError)
        self.assertIn("asleep", text(look.nvidia(self.f, load)))

    def test_nvidia_awake(self):
        class Lib:
            """Answers as NVIDIA's library does: 0 for good, 3 for "not supported"."""
            ended = False

            def __getattr__(self, name):
                numbers = {"nvmlDeviceGetPowerUsage": 98500, "nvmlDeviceGetEnforcedPowerLimit": 140000, "nvmlDeviceGetTemperature": 74, "nvmlDeviceGetClockInfo": 1890}
                if name == "nvmlDeviceGetTemperatureThreshold":
                    return lambda h, which, v: 3
                if name in numbers:
                    def number(*a):
                        a[-1]._obj.value = numbers[name]
                        return 0
                    return number
                if name == "nvmlShutdown":
                    return lambda: setattr(self, "ended", True)
                if name in ("nvmlInit_v2", "nvmlDeviceGetHandleByIndex_v2"):
                    return lambda *a: 0
                if name in ("nvmlDeviceGetName", "nvmlSystemGetDriverVersion"):
                    def word(*a):
                        a[-2].value = b"NVIDIA GeForce RTX 3070 Laptop GPU" if "Name" in name else b"620.85.02"
                        return 0
                    return word
                if name == "nvmlDeviceGetUtilizationRates":
                    def util(h, u):
                        u[0] = 97
                        return 0
                    return util
                if name == "nvmlDeviceGetFieldValues":
                    def fields(h, many, arr):
                        for x in arr:
                            # a number of 32 bits leaves the rest as it was
                            x.ret, x.val = (0, 0xABCD << 32 | {185: 1000, 186: 12490}[x.id]) if x.id in (185, 186) else (3, 0)
                        return 0
                    return fields
                if name.startswith("nvmlDeviceGet"):
                    return lambda *a: 3
                raise AttributeError(name)
        lib, awake = Lib(), Made({**LEGION, "/sys/bus/pci/devices/0000:01:00.0/power/runtime_status": "active"})
        said = text(look.nvidia(awake, lambda: lib))
        for part in ("RTX 3070 Laptop GPU, driver 620.85.02", "Load: 97%", "98.5 W of 140 W (normal can't be read", "74 °C, its own target can't be read", "average of a second 1.0 W, this moment 12.5 W", "power no"):
            self.assertIn(part, said)
        self.assertTrue(lib.ended)

    def test_nothing_private_and_nothing_fails(self):
        out = []
        for make in (look.system, look.processor, look.power, look.heat, look.cards, look.nvidia, look.memory):
            for files in (LEGION, {}):                  # {}: a computer that tells nothing at all
                look.section("x", lambda: make(Made(files)), out.append)
        self.assertNotIn(SECRET, "\n".join(out))
        self.assertNotIn("Failed", "\n".join(out))

    def test_a_failure_names_no_file(self):
        out = []
        look.section("x", lambda: open("/home/somebody/secret"), out.append)
        self.assertRegex(out[1], r"^  Failed: FileNotFoundError in line \d+$")


class Server(threading.Thread):
    """An X server with one game: a root (1), its top window (10), the one inside that the game draws in (11), and a small one (12).
    It sends an event for each frame, to whoever has asked for them, as xserver's present_event.c does."""
    PRESENT, RES = 150, 151

    def __init__(self, s, fps=0, front=10, refuse=False, others=True):
        super().__init__(daemon=True)
        self.s, self.fps, self.front, self.refuse, self.others = s, fps, front, refuse, others
        self.asked, self.seq, self.sent, self.wrong = {}, 0, 0, []
        self.lock = threading.Lock()

    def take(self, n):
        out = b""
        while len(out) < n:
            more = self.s.recv(n - len(out))
            if not more:
                raise EOFError
            out += more
        return out

    def reply(self, extra=0, body=b"", more=b""):
        more += b"\0" * (-len(more) % 4)
        with self.lock:
            self.s.sendall(struct.pack("<BBHI", 1, extra, self.seq, len(more) // 4) + body.ljust(24, b"\0") + more)

    def play(self):
        due = time.monotonic()
        try:
            while True:
                due += 1 / self.fps
                time.sleep(max(0, due - time.monotonic()))
                self.sent += 1
                with self.lock:
                    # a frame, and what must not be counted as one: the answer to a program that waits for the screen
                    for kind, mode in ((0, 2 if self.sent % 10 == 0 else 1), (1, 0)):
                        self.s.sendall(struct.pack("<BBHIHBBIIIQQ", 35, self.PRESENT, self.seq, 2, 1, kind, mode, self.asked[11], 11, 0, 0, 0))
        except OSError:
            pass

    def run(self):
        try:
            self.serve()
        except (EOFError, OSError):
            pass

    def serve(self):
        order, major, _, name, secret = struct.unpack("<BxHHHHxx", self.take(12))
        self.take(name + -name % 4 + secret + -secret % 4)
        if self.refuse or (order, major) != (0x6C, 11):
            self.s.sendall(struct.pack("<BBHHH", 0, 3, 11, 0, 1) + b"no!\0")
            return
        maker = b"The X.Org Foundation"
        body = struct.pack("<IIIIHHBB", 12601000, 0x600000, 0x1FFFFF, 0, len(maker), 65535, 1, 2) + b"\0" * 10 + maker + b"\0" * 16 + struct.pack("<I", 1) + b"\0" * 36
        self.s.sendall(struct.pack("<BBHHH", 1, 0, 11, 0, len(body) // 4) + body)
        sizes = {1: (2560, 1440), 10: (2560, 1440), 11: (2560, 1440), 12: (100, 40)}
        while True:
            op, extra, long = struct.unpack("<BBH", self.take(4))
            body = self.take(4 * long - 4)
            self.seq += 1
            first = struct.unpack_from("<I", body)[0] if len(body) >= 4 else 0
            if op == 98:
                name = body[4:4 + (first & 0xFFFF)]
                major = {b"Present": self.PRESENT, b"X-Resource": self.RES, b"XWAYLAND": 152}.get(name, 0) if self.others or name == b"X-Resource" else 0
                self.reply(body=struct.pack("<BBBB", bool(major), major, 0, 0))
            elif op == 16:
                self.reply(body=struct.pack("<I", 300))
            elif op == 20 and first == 1:
                self.reply(32, struct.pack("<III", 33, 0, 1), struct.pack("<I", self.front))
            elif op == 15 and first in sizes:
                kids = {1: (10, 12), 10: (11,)}.get(first, ())
                self.reply(body=struct.pack("<IIH", 1, 0, len(kids)), more=struct.pack("<%dI" % len(kids), *kids))
            elif op == 3 and first in sizes:
                self.reply(body=struct.pack("<IHBBIIBBBB", 0, 1, 0, 0, 0, 0, 0, 1, 2, 0), more=b"\0" * 12)
            elif op == 14 and first in sizes:
                self.reply(24, struct.pack("<IhhHHH", 1, 0, 0, *sizes[first], 0))
            elif op == self.PRESENT and extra == 0:
                self.reply(body=struct.pack("<II", 1, 4))
            elif op == self.PRESENT and extra == 3:
                event, window, mask = struct.unpack("<III", body)
                if mask != 2 or event & ~0x1FFFFF != 0x600000 or event in self.asked.values():
                    self.wrong.append((event, window, mask))
                self.asked[window] = event
                if window == 11 and self.fps:
                    threading.Thread(target=self.play, daemon=True).start()
            elif op == self.RES and extra == 0:
                self.reply(body=struct.pack("<HH", 1, 2))
            elif op == self.RES and extra == 4:
                self.reply(body=struct.pack("<I", 1), more=struct.pack("<IIII", 0x400000, 2, 4, 4321))
            else:
                with self.lock:
                    self.s.sendall(struct.pack("<BBHI", 0, 3, self.seq, first) + b"\0" * 24)


class Frames(unittest.TestCase):
    PROC = {"/proc/4321/stat": "4321 (a (game) x.exe) S 77 1 1 0 -1 0 0 0 0 0 500 100 0 0 20 0 9 0 9000 1 1", "/proc/4321/comm": "game.exe",
            "/proc/77/stat": "77 (reaper) S 50 1 1 0 -1 0 0 0 0 0 1 1 0 0 20 0 1 0 8000 1 1", "/proc/77/comm": "reaper",
            "/proc/77/cmdline": "/home/somebody/.steam/reaper\0SteamLaunch\0AppId=2357570\0--"}

    def serve(self, **how):
        ours, theirs = socket.socketpair()
        ours.settimeout(5)
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        self.server = Server(theirs, **how)
        self.server.start()
        return ours

    def test_counts_the_frames_of_the_window_in_front(self):
        said = text(look.frames(Made(self.PROC), look.X(self.serve(fps=100)), seconds=2))
        self.assertEqual(self.server.wrong, [])
        self.assertEqual(sorted(self.server.asked), [10, 11])           # the small window is no game
        rate = float(said.split("Window of 2560 x 1440, in front: ")[1].split()[0])
        self.assertAlmostEqual(rate, 100, delta=10)
        self.assertIn("straight to the screen", said)
        self.assertRegex(said, r"skipped (1\d|2\d)\b")
        self.assertIn("In front: an X window\n", said)
        self.assertIn("Started by Steam: yes", said)
        self.assertIn("as part of a Wayland desktop", said)
        for private in ("game", "somebody", "2357570"):
            self.assertNotIn(private, said)

    def test_a_still_window_and_nothing_in_front(self):
        said = text(look.frames(Made({}), look.X(self.serve(front=0)), seconds=1))
        self.assertIn("In front: no X window", said)
        self.assertIn("Frames: none came", said)

    def test_a_server_that_cannot_tell(self):
        self.assertIn("this X server can't tell", text(look.frames(Made({}), look.X(self.serve(others=False)), seconds=1)))

    def test_refused(self):
        with self.assertRaises(PermissionError):
            look.X(self.serve(refuse=True))

    def test_not_started_by_steam(self):
        self.assertFalse(look.by_steam(Made({**self.PROC, "/proc/77/comm": "bash"}), 4321))
        self.assertFalse(look.by_steam(Made({}), 4321))

    def test_processor_use_of_a_game(self):
        ticks = {"4321": iter((1000, 1180)), "4400": iter((50, 60))}
        line = lambda path: "%s (x) S 77 1 1 0 -1 0 0 0 0 0 %d 0 0 0 20 0 9 0 9000 1 1" % ((t := path.split("/")[-2]), next(ticks[t]))
        whole = iter(("cpu  100 0 0 800 100 0 0 0 0 0\ncpu0", "cpu  300 0 0 1400 100 0 0 0 0 0\ncpu0"))
        f = Made({**self.PROC, "/proc/stat": lambda _: next(whole), "/proc/4321/task/4321/stat": line, "/proc/4321/task/4400/stat": line})
        with mock.patch.object(os, "sysconf", lambda _: 100, create=True):
            said = text(look.frames(f, look.X(self.serve()), seconds=2))
        self.assertRegex(said, r"busiest thread (8\d|90)% of a core, all (0\.9|1\.0) cores")
        self.assertIn("Whole processor: 25% busy", said)

    def test_cookies(self):
        entry = lambda number, secret: b"".join([struct.pack(">H", 256)] + [struct.pack(">H", len(p)) + p for p in (b"pc", number, b"MIT-MAGIC-COOKIE-1", secret)])
        self.assertEqual(look.cookies(entry(b"0", b"a" * 16) + entry(b"1", b"b" * 16), b"1"), [(b"MIT-MAGIC-COOKIE-1", b"b" * 16)])
        self.assertEqual(look.cookies(entry(b"1", b"b" * 16)[:-3], b"7"), [])

    def test_only_a_server_on_this_computer(self):
        for display in ("", "elsewhere:0", "localhost:10.0", "tcp/host:1"):
            with mock.patch.dict(os.environ, DISPLAY=display), self.assertRaises(OSError):
                look.x_server()


class Screens(unittest.TestCase):
    def test_the_present_mode(self):
        ours, theirs = socket.socketpair()
        ours.settimeout(5)
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        word = lambda t: struct.pack("<I", len(t) + 1) + t + b"\0" * (4 - len(t) % 4)
        send = lambda who, op, body: theirs.sendall(struct.pack("<IHH", who, op, 8 + len(body)) + body)
        bound = []

        def desktop():
            signs = 0
            try:
                while True:
                    who, op, size = struct.unpack("<IHH", theirs.recv(8, socket.MSG_WAITALL))
                    body = theirs.recv(size - 8, socket.MSG_WAITALL)
                    if (who, op) == (1, 1):
                        for n, (kind, v) in enumerate(((b"wl_compositor", 6), (b"wl_output", 4), (b"kde_output_management_v2", 12))):
                            send(2, 0, struct.pack("<I", n + 5) + word(kind) + struct.pack("<I", v))
                    elif (who, op) == (1, 0):
                        signs += 1
                        for new in bound:
                            send(new, 0, struct.pack("<iiiii", 0, 0, 340, 190, 0) + word(b"BOE") + word(b"panel") + struct.pack("<i", 0))
                            send(new, 1, struct.pack("<Iiii", 3, 2560, 1440, 165002))
                        bound.clear()
                        send(struct.unpack("<I", body)[0], 0, struct.pack("<I", signs))
                    elif (who, op) == (2, 0):
                        self.assertEqual(body[:4], struct.pack("<I", 6))
                        bound.append(struct.unpack("<I", body[-4:])[0])
            except (OSError, struct.error):
                pass
        threading.Thread(target=desktop, daemon=True).start()
        self.assertEqual(look.outputs(ours), [("Screen 1", "2560 x 1440 at 165.00 Hz"), ("The desktop also offers", "kde_output_management_v2")])


class Rules(unittest.TestCase):
    def test_reads_only(self):
        """What the friend is told must stay true: no root, no writing, no other programs, no connection to elsewhere."""
        with open(look.__file__, encoding="utf-8") as f:
            code = f.read().split('"""', 2)[2]
        for word in ("subprocess", "os.system", "popen", "AF_INET", "urllib", "http", "os.remove", "os.kill", "ptrace", "/mem\"", "environ\"", "sudo -"):
            self.assertFalse(word in code, word)
        self.assertEqual(re.findall(r'open\(.*, ("\w+")', code), ['"rb"'] * code.count("open("))      # reading, every time
        self.assertEqual(code.count("AF_UNIX"), 1)

    def test_game_files_are_only_the_open_ones(self):
        """Of the program in front, only the lines that every user may read."""
        asked = []

        class Noting(Made):
            def read(self, path):
                asked.append(path)
                return super().read(path)
        f = Noting(Frames.PROC)
        look.work(f, 4321)
        look.by_steam(f, 4321)
        self.assertEqual({p.split("/")[-1] for p in asked if p.startswith("/proc/4321/")}, {"stat", "comm"})


if __name__ == "__main__":
    unittest.main()
