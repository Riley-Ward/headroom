"""The Linux part, tried with the made-up files of a laptop with an Intel processor and an NVIDIA card.
The files look as the kernel's and systemd's sources and documents say. They don't prove that a real laptop has the same."""
import contextlib
import fnmatch
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from app import games, ghelper, linux, probe, sampler, sticks, vendors

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECRET = "PF0SECRET"
CPU, PCI, DRM = "/sys/devices/system/cpu/", "/sys/bus/pci/devices/", "/sys/class/drm/"
RAPL, LIMIT = "/sys/class/powercap/intel-rapl:0", "/sys/class/firmware-attributes/lenovo-wmi-other-0/attributes/ppt_pl1_spl/"
CARD, INSIDE = PCI + "0000:01:00.0", PCI + "0000:00:02.0"


def stat(pid, name, ticks, flags=0x400000, started=5000, pages=1000):
    """A program's `stat`: 52 fields, of which the 2nd is the name, the 9th the flags, the 14th and 15th the time, the 22nd the start, the 24th the memory."""
    f = ["0"] * 52
    f[0], f[1], f[2], f[8], f[13], f[14], f[21], f[23] = str(pid), "(%s)" % name, "S", str(flags), str(ticks), "0", str(started), str(pages)
    return " ".join(f)


LEGION = {
    "/etc/os-release": 'NAME="CachyOS Linux"\nPRETTY_NAME="CachyOS"\nID=cachyos',
    "/sys/class/dmi/id/sys_vendor": "LENOVO", "/sys/class/dmi/id/product_name": "83XX", "/sys/class/dmi/id/product_version": "Legion 5 15XXX10",
    "/sys/class/dmi/id/product_family": "Legion 5 15XXX10", "/sys/class/dmi/id/product_serial": SECRET,
    "/proc/cpuinfo": "processor\t: 0\nmodel name\t: Intel(R) Core(TM) i7-14700HX\nflags\t: fpu",
    "/proc/stat": "cpu  1000 0 500 8000 100 20 80 0 300 0\ncpu0 1 2 3 4 5 6 7 8 9 0",
    CPU + "cpufreq/policy0/scaling_cur_freq": "3100000", CPU + "cpufreq/policy10/scaling_cur_freq": "4600000",
    CPU + "cpufreq/policy0/scaling_max_freq": "5500000", CPU + "cpufreq/policy0/cpuinfo_max_freq": "5500000",
    CPU + "cpufreq/policy0/base_frequency": "2100000", CPU + "cpufreq/policy10/base_frequency": "1500000",
    CPU + "cpufreq/policy0/scaling_driver": "intel_pstate", CPU + "cpufreq/policy0/scaling_governor": "powersave",
    CPU + "intel_pstate/no_turbo": "0", CPU + "intel_pstate/max_perf_pct": "100",
    CPU + "cpu0/thermal_throttle/package_throttle_count": "12", CPU + "cpu1/thermal_throttle/package_throttle_count": "13",
    RAPL + "/name": "package-0", RAPL + "/energy_uj": None, RAPL + "/constraint_0_name": "long_term", RAPL + "/constraint_0_power_limit_uw": "80000000",
    "/sys/class/powercap/intel-rapl:0:0/name": "core", "/sys/class/powercap/intel-rapl-mmio:0/name": "package-0",
    "/sys/firmware/acpi/platform_profile": "performance", "/sys/firmware/acpi/platform_profile_choices": "low-power balanced performance",
    LIMIT + "current_value": "80", LIMIT + "min_value": "55", LIMIT + "max_value": "115",
    "/sys/class/firmware-attributes/thinklmi/attributes/SecureBoot/current_value": "Enable",
    "/sys/class/power_supply/ACAD/type": "Mains", "/sys/class/power_supply/ACAD/online": "1",
    "/sys/class/power_supply/BAT0/type": "Battery", "/sys/class/power_supply/BAT0/status": "Charging", "/sys/class/power_supply/BAT0/capacity": "77",
    "/sys/class/power_supply/BAT0/voltage_now": "15000000", "/sys/class/power_supply/BAT0/current_now": "2000000", "/sys/class/power_supply/BAT0/serial_number": SECRET,
    "/sys/class/power_supply/hidpp_battery_0/type": "Battery", "/sys/class/power_supply/hidpp_battery_0/scope": "Device", "/sys/class/power_supply/hidpp_battery_0/capacity": "5",
    "/sys/class/hwmon/hwmon0/name": "nvme", "/sys/class/hwmon/hwmon0/temp1_input": "30000", "/sys/class/hwmon/hwmon0/temp1_label": "Composite",
    "/sys/class/hwmon/hwmon5/name": "coretemp", "/sys/class/hwmon/hwmon5/temp1_input": "81000", "/sys/class/hwmon/hwmon5/temp1_label": "Package id 0",
    "/sys/class/hwmon/hwmon5/temp2_input": "99000", "/sys/class/hwmon/hwmon5/temp2_label": "Core 0",
    "/proc/meminfo": "MemTotal:       32000000 kB\nMemFree: 1 kB\nMemAvailable:    8000000 kB\nSwapTotal: 32000000 kB\nSwapFree: 32000000 kB\nHugePages_Total: 0",
    "/proc/vmstat": "pgpgin 5\npswpin 100\nworkingset_refault_file 50",
    "/proc/diskstats": " 259 0 nvme0n1 100 0 2000 50 100 0 4000 150 0 300 200\n 259 1 nvme0n1p1 100 0 2000 50 100 0 4000 150 0 300 200\n 252 0 zram0 900 0 9000 9 0 0 0 0 0 9 9",
    "/sys/block/nvme0n1/device": "",
    "/run/udev/data/+dmi:id": "I:1\nE:MEMORY_ARRAY_NUM_DEVICES=2\n" + "".join(
        "E:MEMORY_DEVICE_%d_%s\n" % (n, x) for n in (0, 1) for x in (
            "SIZE=17179869184", "TYPE=DDR5", "FORM_FACTOR=SODIMM", "DATA_WIDTH=64", "SPEED_MTS=5600", "CONFIGURED_SPEED_MTS=5600", "SERIAL_NUMBER=" + SECRET)),
    INSIDE + "/class": "0x030000", INSIDE + "/vendor": "0x8086", INSIDE + "/device": "0xa788", INSIDE + "/power/runtime_status": "active",
    CARD + "/class": "0x030000", CARD + "/vendor": "0x10de", CARD + "/device": "0x2d58", CARD + "/power/runtime_status": "active",
    PCI + "0000:01:00.1/class": "0x040300", PCI + "0000:01:00.1/vendor": "0x10de", PCI + "0000:01:00.1/device": "0x22eb",
    "/run/udev/data/+pci:0000:01:00.0": "E:ID_PCI_CLASS_FROM_DATABASE=Display controller\nE:ID_MODEL_FROM_DATABASE=GB205M [GeForce RTX 5070 Max-Q / Mobile]",
    "/run/udev/data/+pci:0000:00:02.0": "E:ID_MODEL_FROM_DATABASE=Raptor Lake-S UHD Graphics",
    "/sys/module/nvidia/version": "620.85.02",
    DRM + "card1/device/uevent": "DRIVER=i915\nPCI_SLOT_NAME=0000:00:02.0", DRM + "card2/device/uevent": "DRIVER=nvidia\nPCI_SLOT_NAME=0000:01:00.0",
    DRM + "card1-eDP-1/status": "connected", DRM + "card1-eDP-1/enabled": "enabled", DRM + "card2-HDMI-A-1/status": "disconnected",
    "/proc/1/stat": stat(1, "systemd", 100), "/proc/2/stat": stat(2, "kworker/0:1", 50, flags=0x208040),
    "/proc/700/stat": stat(700, "odd (na) me", 1000, pages=50000), "/proc/700/statm": "90000 50000 20000 1 0 1 0",
    "/proc/700/task/700/stat": stat(700, "odd (na) me", 600), "/proc/700/task/701/stat": stat(701, "render", 400),
}


class Made(linux.Files):
    def __init__(self, files):
        self.files, self.asked = dict(files), set()

    def read(self, path, most=0):
        self.asked.add(path)
        return self.files.get(path)

    def find(self, pattern):
        """As a shell does it: a star stays within its part of the path, and folders count too."""
        parts = pattern.split("/")
        every = {"/".join(p.split("/")[:len(parts)]) for p in self.files if p.count("/") >= len(parts) - 1}
        return sorted(p for p in every if all(fnmatch.fnmatchcase(a, b) for a, b in zip(p.split("/"), parts)))

    def names(self, folder):
        return sorted({p[len(folder) + 1:].split("/")[0] for p in self.files if p.startswith(folder + "/")})

    def there(self, path):
        return path in self.files


@contextlib.contextmanager
def on_linux(changes=()):
    """Headroom as on Linux, with the made-up files. A file that changes to None is one that can't be read."""
    made, clock = Made({**LEGION, **dict(changes)}), [1000.0]
    made.clock = clock
    with contextlib.ExitStack() as all_of:
        for m in (sampler, games, ghelper, vendors, sticks, probe):
            all_of.enter_context(mock.patch.object(m, "winapi", linux))
        all_of.enter_context(mock.patch.object(linux, "files", made))
        all_of.enter_context(mock.patch("time.monotonic", lambda: clock[0]))
        yield made


class Library:
    """Answers as NVIDIA's library does: 0 for good, 3 for "not supported"."""
    NUMBERS = {"nvmlDeviceGetPowerUsage": 98500, "nvmlDeviceGetEnforcedPowerLimit": 115000, "nvmlDeviceGetTemperature": 74, "nvmlDeviceGetClockInfo": 1890}

    def __getattr__(self, name):
        def call(*a):
            if name in self.NUMBERS:
                a[-1]._obj.value = self.NUMBERS[name]
            elif name == "nvmlDeviceGetName":
                a[1].value = b"NVIDIA GeForce RTX 5070 Laptop GPU"
            elif name == "nvmlSystemGetDriverVersion":
                a[0].value = b"620.85.02"
            elif name == "nvmlDeviceGetUtilizationRates":
                a[1][0] = 97
            elif name == "nvmlDeviceGetMemoryInfo":
                a[1][0], a[1][2] = 8 * 2 ** 30, 6 * 2 ** 30
            elif name in ("nvmlDeviceGetTemperatureThreshold", "nvmlDeviceGetFieldValues"):
                return 3
            return 0
        return call


class Readings(unittest.TestCase):
    def test_programs(self):
        with on_linux():
            p = linux.processes(700)
        self.assertEqual((p[700].name, p[700].cpu100ns, p[700].private), ("odd (na) me", 1000 * linux.TICK, 30000 * linux.PAGE))
        self.assertEqual((p[2].name, p[1].name, p[1].threads), ("System", "systemd", None))           # one of the kernel's own threads
        self.assertEqual(p[700].threads, {700: 600 * linux.TICK, 701: 400 * linux.TICK})
        self.assertEqual(p[0].cpu100ns, 8100 * linux.TICK)          # what ran nothing, for PCs with more than 64 threads

    def test_a_program_that_ends_while_it_is_read(self):
        with on_linux({"/proc/700/stat": None, "/proc/1/stat": "1 (sys"}):
            self.assertEqual(sorted(linux.processes(700)), [0, 2])

    def test_only_what_the_kernel_tells_everyone_is_read_of_programs(self):
        with on_linux() as made:
            linux.processes(700)
        of_programs = {re.sub(r"\d+", "N", p) for p in made.asked if re.match(r"/proc/\d", p)}
        self.assertEqual(of_programs, {"/proc/N/stat", "/proc/N/statm", "/proc/N/task/N/stat"})

    def test_nothing_is_ever_written_or_started(self):
        with open(linux.__file__, encoding="utf-8") as f:
            code = f.read()
        self.assertEqual(set(re.findall(r"\bopen\([^)]*\)", code)), {'open(path, "rb")'})
        for word in ("subprocess", "os.system", "popen", "socket", "ptrace", "import requests", "urllib", "kill("):
            self.assertNotIn(word, code)

    def test_real_files(self):
        with tempfile.TemporaryDirectory() as d:
            for n, text in (("cpu10", b"7\n"), ("cpu9", b"\xff\0"), ("cpu", b"")):
                with open(os.path.join(d, n), "wb") as f:
                    f.write(text)
            here, f = d.replace("\\", "/"), linux.Files()
            self.assertEqual([os.path.basename(p) for p in f.find(here + "/cpu*")], ["cpu", "cpu9", "cpu10"])
            self.assertEqual([f.read(here + "/" + n) for n in ("cpu10", "cpu9", "cpu", "none")], ["7", "\ufffd", "", None])
            self.assertEqual((sorted(f.names(here)), f.names(here + "/none"), f.there(here + "/cpu"), f.there(here + "/none")), (["cpu", "cpu10", "cpu9"], [], True, False))

    def test_processor(self):
        with on_linux() as made:
            c = linux.Counters()
            made.clock[0] += 2
            made.files["/proc/stat"] = "cpu  1100 0 550 8000 100 40 110 0 300 0"
            d = c.read()
            self.assertEqual(linux.cpu_times(), (8100 * linux.TICK, 9900 * linux.TICK))         # guests count once
        self.assertEqual(d["core_mhz"], [("0", 3100), ("10", 4600)])
        self.assertEqual(max(v for _, v in d["core_base"]), 2100)
        self.assertEqual(d["cpu_limit"], [("_Total", 100)])
        self.assertAlmostEqual(d["dpc"][0][1], 25)
        self.assertAlmostEqual(d["zone_temp"][0][1] / 10 - 273.15, 81)                          # the whole chip, not one core, and not the drive
        self.assertNotIn("energy", d)

    def test_a_speed_limit_is_not_the_same_as_boost_switched_off(self):
        for allowed, share, want in (("2100000", "100", 100), ("1050000", "100", 50), ("5500000", "19", 50), ("5500000", None, 100)):
            with on_linux({CPU + "cpufreq/policy0/scaling_max_freq": allowed, CPU + "intel_pstate/max_perf_pct": share}):
                self.assertAlmostEqual(linux.Counters().read()["cpu_limit"][0][1], want, delta=0.3)

    def test_the_rated_speed_where_it_can_be_found(self):
        none = {CPU + "cpufreq/policy0/base_frequency": None, CPU + "cpufreq/policy10/base_frequency": None}
        for more, want in (({CPU + "cpu0/acpi_cppc/nominal_freq": "3800"}, [("0", 3800)]), ({}, []),
                           ({"/proc/cpuinfo": "model name\t: Intel(R) Core(TM) i7-9750H CPU @ 2.60GHz"}, [("0", 2600)])):
            with on_linux({**none, **more}):
                self.assertEqual(linux.Counters().base, want)

    def test_an_open_power_meter_is_used(self):
        with on_linux({RAPL + "/energy_uj": "5000000"}) as made:
            c = linux.Counters()
            made.clock[0] += 2
            made.files[RAPL + "/energy_uj"] = "95000000"
            self.assertEqual(sampler.Sampler._cpu(c.read())["cpu_w"], 45)
            made.clock[0] += 1
            made.files[RAPL + "/energy_uj"] = "100"             # it has started again from the beginning
            self.assertNotIn("energy", c.read())

    def test_drives_and_memory(self):
        with on_linux() as made:
            c = linux.Counters()
            made.clock[0] += 2
            made.files["/proc/diskstats"] = " 259 0 nvme0n1 200 0 4000 250 200 0 6000 350 0 1300 900\n 252 0 zram0 9000 0 9000 9 0 0 0 0 0 9999 9"
            made.files["/proc/vmstat"] = "pswpin 1100\nworkingset_refault_file 1050"
            d = c.read()
            said = sampler.Sampler._disk(d)
            m = linux.memory()
        self.assertEqual(said, {"disk": 50.0, "disk_ms": 2.0, "disk_bps": 4000 * 512 // 2})
        self.assertEqual(d["pages_in"], [("_Total", 1000)])
        self.assertEqual((m["ram_total"], m["ram_free"], round(m["commit"], 1)), (32000000 * 1024, 8000000 * 1024, 37.5))

    def test_power(self):
        off = {"/sys/class/power_supply/ACAD/online": "0", "/sys/class/power_supply/BAT0/status": "Discharging"}
        with on_linux():
            self.assertEqual(linux.power(), {"ac": True, "batt": 77, "saver": False, "batt_w": 30.0})
        with on_linux(off):
            self.assertEqual(linux.power(), {"ac": False, "batt": 77, "saver": False, "batt_w": -30.0})
        with on_linux({**off, "/sys/class/power_supply/ucsi/type": "USB", "/sys/class/power_supply/ucsi/online": "1"}):
            self.assertTrue(linux.power()["ac"])                # charged by USB-C, which may still not be enough
        with mock.patch.object(linux, "files", Made({})):       # a desktop PC
            self.assertEqual(linux.power(), {"ac": True, "batt": None, "saver": False, "batt_w": 0.0})

    def test_boost_and_power_mode(self):
        with on_linux():
            self.assertEqual((linux.cpu_boost(), linux.power_mode()), (1, "Performance"))
        with on_linux({CPU + "intel_pstate/no_turbo": "1", "/sys/firmware/acpi/platform_profile": "something-new"}):
            self.assertEqual((linux.cpu_boost(), linux.power_mode()), (0, "something-new"))
        amd = {CPU + "intel_pstate/no_turbo": None}
        with on_linux({**amd, CPU + "cpufreq/boost": "0"}):
            self.assertEqual(linux.cpu_boost(), 0)
        with on_linux({**amd, CPU + "cpufreq/policy0/boost": "1"}):
            self.assertEqual(linux.cpu_boost(), 1)
        with on_linux(amd):
            self.assertIsNone(linux.cpu_boost())

    def test_memory_sticks(self):
        with on_linux():
            found, slots = sticks.read_layout()
            self.assertEqual(sticks.read(), found)
        self.assertEqual((found[0], len(found), slots), ({"gb": 16.0, "soldered": False, "type": "DDR5", "rated": 5600, "runs": 5600, "width": 64}, 2, 2))
        for said, want in (("NUM_DEVICES=2\nD0_SIZE=17179869184\nD0_TYPE=DDR5\nD0_FORM_FACTOR=SODIMM\nD1_PRESENT=0", ([False], 2)),
                           ("NUM_DEVICES=1\nD0_SIZE=17179869184\nD0_TYPE=LPDDR5\nD0_FORM_FACTOR=Row Of Chips", ([True], 1)),
                           ("NUM_DEVICES=1\nD0_SIZE=17179869184\nD0_TYPE=LPDDR5\nD0_FORM_FACTOR=<OUT OF SPEC>", ([None], 1)),       # LPCAMM2 can be taken out
                           ("NUM_DEVICES=2\nD0_SIZE=17179869184\nD0_TYPE=DDR5\nD0_FORM_FACTOR=SODIMM\nD1_FORM_FACTOR=SODIMM", ([False], None)),        # the size of one is unknown
                           ("NUM_DEVICES=3\nD0_SIZE=17179869184\nD0_TYPE=DDR5\nD0_FORM_FACTOR=SODIMM", ([False], None)),
                           ("NUM_DEVICES=2\nD0_SIZE=1073741824\nD0_TYPE=Unknown\nD1_SIZE=16106127360\nD1_TYPE=Unknown", ([None, None], 2)),     # GitHub's virtual machines
                           ("", ([], None))):
            said = re.sub(r"^D(\d)", r"E:MEMORY_DEVICE_\1", said, flags=re.M).replace("NUM_DEVICES", "E:MEMORY_ARRAY_NUM_DEVICES")
            with on_linux({"/run/udev/data/+dmi:id": said}):
                found, slots = sticks.read_layout()
                self.assertEqual(([x["soldered"] for x in found], slots), want, said)

    def test_which_chip_the_screen_is_wired_to(self):
        with on_linux():
            self.assertEqual(linux.display(), ("card1-eDP-1", "Raptor Lake-S UHD Graphics"))
            self.assertEqual(linux.FrameCounter().card("card2-HDMI-A-1"), (0, 0x100))
        with on_linux({DRM + "card2-HDMI-A-1/status": "connected"}):        # which of the two is the main one, only the desktop knows
            self.assertEqual(linux.display(), (None, ""))
            self.assertEqual(linux.display("card2-HDMI-A-1")[1], "GeForce RTX 5070 Max-Q / Mobile")
        with on_linux({DRM + "card2-HDMI-A-1/status": "connected", DRM + "card1-eDP-1/enabled": "disabled"}):       # the lid is closed
            self.assertEqual(linux.display()[0], "card2-HDMI-A-1")


class Report(unittest.TestCase):
    def report(self, changes=(), library=Library):
        with on_linux(changes) as made, mock.patch.object(linux.C, "CDLL", mock.Mock(side_effect=lambda name: library())) as load, \
                mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "KDE", "XDG_SESSION_TYPE": "wayland"}), mock.patch.object(linux.platform, "release", lambda: "7.4.1-2-cachyos"):
            s = sampler.Sampler()
            self.assertIsNone(s.read())
            made.clock[0] += 1
            made.files["/proc/stat"] = "cpu  1100 0 500 8060 140 20 80 0 300 0"
            d = probe.report(s.facts(), s.read(), s)
            s.close()
        return d, probe.text(probe.lines(d)), made, load

    def test_awake(self):
        d, said, _, load = self.report()
        for part in ("Model: LENOVO 83XX Legion 5 15XXX10\n", "Linux: CachyOS, kernel 7.4.1-2-cachyos", "Processor: Intel(R) Core(TM) i7-14700HX",
                     "Memory sticks: 2 x 16 GB DDR5 at 5600 MT/s, 64 bits wide; 2 slots", "Raptor Lake-S UHD Graphics (maker 0x8086); GeForce RTX 5070 Max-Q / Mobile (maker 0x10DE)",
                     "Card in use: RTX 5070 Laptop GPU, driver 620.85.02",
                     "Screen driven by: Raptor Lake-S UHD Graphics", "Power mode: Performance", "Power: plugged in", "Card load: 97%", "Card power: 98.5 W of 115 W",
                     "Card temp: 74 °C", "Video memory: 6.0 GB of 8.0 GB", "Processor load: 50%", "Processor temp: 81 °C", "Fastest core: 4600 MHz, rated 2100 MHz", "Battery: 30.0 W",
                     "GPU load: NVML (620.85.02)", "CPU temp: The processor's own sensor", "Frame rate: Not on Linux yet", "CPU power: Unavailable (no power meter that is open to users)",
                     "Desktop: KDE, wayland", "Clock driver: intel_pstate, powersave", "Processor's power limits: long_term 80 W", "Laptop's own limits: ppt_pl1_spl 80 (55 to 115)",
                     "Slowed by heat since the start: package 13 times", "Cards: Intel: awake, NVIDIA: awake"):
            self.assertIn(part, said)
        for part in ("Windows", "G-Helper", "None,", "0.0 GB", "SecureBoot"):
            self.assertNotIn(part, said)
        load.assert_called_with("libnvidia-ml.so.1")

    def test_nothing_about_the_owner(self):
        d, said, made, _ = self.report()
        for x in (said, json.dumps(d)):
            for secret in (SECRET, "odd (na) me", "systemd", "nvme0n1", "/proc", "/sys"):
                self.assertNotIn(secret, x)
        self.assertFalse([p for p in made.asked if re.search(r"serial|uuid|/(exe|io|fdinfo|cmdline|environ|maps|mem|comm|cwd)$", p)])

    def test_a_sleeping_card_is_left_alone(self):
        d, said, made, load = self.report({CARD + "/power/runtime_status": "suspended", CARD + "/mem_info_vram_total": "1"})
        load.assert_not_called()
        self.assertNotIn(CARD + "/mem_info_vram_total", made.asked)
        self.assertIn("GPU sensors: Asleep; read once a program uses the card", said)
        self.assertIn("Card in use: GeForce RTX 5070 Max-Q / Mobile", said)
        self.assertIn("NVIDIA driver: 620.85.02", said)
        self.assertNotIn("GPU load", said)
        self.assertNotIn("battery;", said)

    def test_a_pc_without_nvidia_or_its_library(self):
        def missing():
            raise OSError("libnvidia-ml.so.1: cannot open shared object file")
        self.assertIn("GPU load: Unavailable", self.report(library=missing)[1])
        only = {p: None for p in LEGION if p.startswith((CARD, PCI + "0000:01:00.1"))}
        _, said, _, load = self.report(only)
        load.assert_not_called()                                # Windows' libraries by Intel and AMD aren't looked for either
        self.assertIn("Card in use: Raptor Lake-S UHD Graphics", said)

    def test_hardly_anything_can_be_read(self):
        with on_linux() as made:
            made.files.clear()
            s = sampler.Sampler()
            s.read()
            made.clock[0] += 1
            said = probe.text(probe.lines(probe.report(s.facts(), s.read(), s)))
        self.assertIn("Linux: Linux, kernel", said)
        self.assertNotIn("None", said.replace("None (the laptop's power mode)", ""))


class Portable(unittest.TestCase):
    """The shared code, in a Python from which everything is gone that only Windows has."""
    WITHOUT = ("import ctypes, os, platform, sys, runpy, subprocess, glob, json, gzip, threading, html, statistics\n"
               "for n in ('WinDLL', 'windll', 'oledll', 'OleDLL', 'WinError', 'WINFUNCTYPE', 'FormatError', 'get_last_error', 'set_last_error'):\n"
               "    vars(ctypes).pop(n, None)\n"
               "sys.modules['winreg'] = sys.modules['msvcrt'] = sys.modules['_winapi'] = None\n"
               "vars(sys).pop('getwindowsversion', None)\n"
               "sys.platform = 'linux'\n"
               "sys.path.insert(0, %r)\n" % HERE)

    def run_it(self, then):
        return subprocess.run([sys.executable, "-W", "error", "-c", self.WITHOUT + then], capture_output=True, text=True, encoding="utf-8", timeout=60)

    def test_it_loads(self):
        r = self.run_it("from app import compare, games, ghelper, look, probe, report, rules, sampler, session, since, sticks, vendors\n"
                        "print(sampler.winapi.__name__, 'app.winapi' in sys.modules)")
        self.assertEqual((r.stdout.strip(), r.stderr), ("app.linux False", ""))

    def test_the_command(self):
        go = "sys.argv = ['headroom.pyw'%s]\nrunpy.run_path(%r, run_name='__main__')" % ("%s", os.path.join(HERE, "headroom.pyw"))
        r = self.run_it(go % ", '--probe', '--json'")
        self.assertEqual(r.stderr, "")
        self.assertIn("linux", json.loads(r.stdout))
        for more in ("", ", '--check'"):                        # these aren't ready, and say so
            r = self.run_it(go % more)
            self.assertEqual((r.returncode, r.stdout), (1, ""))
            self.assertIn("only the hardware report works so far", r.stderr)
            self.assertNotIn("Traceback", r.stderr)
        r = self.run_it("os.geteuid = lambda: 0\n" + go % ", '--probe'")
        self.assertIn("needs no root rights", r.stderr)
        self.assertEqual((r.returncode, r.stdout), (1, ""))


if __name__ == "__main__":
    unittest.main()
