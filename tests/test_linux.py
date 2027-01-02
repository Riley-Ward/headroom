"""The Linux part, tried with the made-up files of a laptop with an Intel processor and an NVIDIA card.
The files look as the kernel's and systemd's sources and documents say. They don't prove that a real laptop has the same."""
import base64
import contextlib
import fnmatch
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from app import desktop, games, ghelper, linux, probe, rules, sampler, steam, sticks, vendors

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECRET = "PF0SECRET"
CPU, PCI, DRM = "/sys/devices/system/cpu/", "/sys/bus/pci/devices/", "/sys/class/drm/"
RAPL, LIMIT = "/sys/class/powercap/intel-rapl:0", "/sys/class/firmware-attributes/lenovo-wmi-other-0/attributes/ppt_pl1_spl/"
CARD, INSIDE = PCI + "0000:01:00.0", PCI + "0000:00:02.0"


def stat(pid, name, ticks, flags=0x400000, started=5000, pages=1000, parent=0, session=0, terminal=0):
    """A program's `stat`: 52 fields, of which the 2nd is the name, the 4th the program that started it, the 6th its session, the 7th its terminal, the 9th the flags, the 14th and 15th the time, the 22nd the start, the 24th the memory."""
    f = ["0"] * 52
    f[0], f[1], f[2], f[3], f[8], f[13], f[14], f[21], f[23] = str(pid), "(%s)" % name, "S", str(parent), str(flags), str(ticks), "0", str(started), str(pages)
    f[5], f[6] = str(session), str(terminal)
    return " ".join(f)


# What GNOME and Cinnamon keep their settings in
DCONF = {k: base64.b64decode(v) for k, v in (("GNOME_DARK", (
    "R1ZhcmlhbnQAAAAAAAAAABgAAAA4AQAAAAAAKAoAAAAAAAAAAgAAAAIAAAADAAAAAwAAAAMAAAAEAAAABAAAAAcAAAAJAAAA1LUCAP////84AQAAAQBMADwBAABAAQAA/h+efwYAAABAAQAADwB2AF"
    "ABAABTAQAAeE5VEwQAAABTAQAADQB2AGABAACQAQAAS1CQCwAAAACQAQAABABMAJQBAACYAQAANyxwnAgAAACYAQAABgBMAKABAACkAQAAuYj92ggAAACkAQAACABMAKwBAACwAQAAOcU7TwUAAACw"
    "AQAACgBMALwBAADIAQAAmke3lgYAAADIAQAADAB2ANgBAADmAQAAsLckMAMAAADmAQAABgBMAOwBAAD0AQAAnwmHMwYAAAD0AQAACQB2AAACAAAMAgAALwAAAAMAAABjbG9jay1zaG93LWRhdGUAAQ"
    "BiZmF2b3JpdGUtYXBwc2ZpcmVmb3guZGVza3RvcABvcmcuZ25vbWUuTmF1dGlsdXMuZGVza3RvcAAQKwBhc29yZy8IAAAAc2hlbGwvAAACAAAAZGVza3RvcC8GAAAAaW50ZXJmYWNlLwAAAQAAAAcA"
    "AAAJAAAAY29sb3Itc2NoZW1lAAAAAHByZWZlci1kYXJrAABzZ25vbWUvBQAAAAQAAABndGstdGhlbWUAAABZYXJ1LWRhcmsAAHM=")), ("GNOME_LIGHT", (
    "R1ZhcmlhbnQAAAAAAAAAABgAAAAAAQAAAAAAKAgAAAAAAAAAAgAAAAUAAAAGAAAABwAAAAgAAAAIAAAACAAAABDHrcEBAAAAAAEAAAcATAAIAQAADAEAALC3JDAGAAAADAEAAAYATAAUAQAAHAEAAP"
    "HDA0wAAAAAHAEAAAwAdgAoAQAANgEAALmI/doBAAAANgEAAAgATABAAQAARAEAADnFO08DAAAARAEAAAoATABQAQAAVAEAAJpHt5YEAAAAVAEAAAwAdgBgAQAAbwEAAEtQkAsHAAAAbwEAAAQATAB0"
    "AQAAeAEAANS1AgD/////eAEAAAEATAB8AQAAgAEAAFB0eXhpcy8AAgAAAGdub21lLwAAAAAAAAMAAABjb2xvci1zY2hlbWVwcmVmZXItZGFyawAAc2Rlc2t0b3AvAAAEAAAAaW50ZXJmYWNlLwAABQ"
    "AAAGNvbG9yLXNjaGVtZXByZWZlci1saWdodAAAc29yZy8AAQAAAC8AAAAGAAAA")), ("MINT_DARK", (
    "R1ZhcmlhbnQAAAAAAAAAABgAAAA4AQAAAAAAKAoAAAAAAAAAAQAAAAEAAAACAAAAAgAAAAMAAAAGAAAABwAAAAcAAAAJAAAA1LUCAP////84AQAAAQBMADwBAABAAQAA9pf7mgcAAABAAQAACgBMAE"
    "wBAABQAQAAdqFwngUAAABQAQAABwBMAFgBAABcAQAAV2e76QIAAABcAQAADAB2AGgBAAB2AQAAS1CQCwAAAAB2AQAABABMAHwBAACEAQAAtTxpvQgAAACEAQAABQBMAIwBAACQAQAA/EAAzQEAAACQ"
    "AQAACQB2AKABAACzAQAANlvKTAkAAACzAQAACABMALwBAADAAQAAsp7lMAQAAADAAQAAAgBMAMQBAADIAQAALV1ZmAQAAADIAQAACQBMANQBAADYAQAALwAAAAQAAABpbnRlcmZhY2UvAAAGAAAAcG"
    "9ydGFsLwADAAAAY29sb3Itc2NoZW1lcHJlZmVyLWRhcmsAAHNvcmcvAAAJAAAACAAAAGFwcHMvAAAAAgAAAGd0ay10aGVtZQAAAAAAAABNaW50LVktRGFyay1BcXVhAABzZGVza3RvcC8AAQAAAHgv"
    "AAAFAAAAY2lubmFtb24vAAAABwAAAA==")), ("MINT_LIGHT", (
    "R1ZhcmlhbnQAAAAAAAAAABgAAADIAAAAAAAAKAYAAAAAAAAAAQAAAAMAAAAFAAAABQAAAAYAAAA2W8pMAgAAAMgAAAAIAEwA0AAAANQAAABLUJALBAAAANQAAAAEAEwA2AAAANwAAAAtXVmYAQAAAN"
    "wAAAAJAEwA6AAAAOwAAAD8QADNBQAAAOwAAAAJAHYA+AAAAAYBAADUtQIA/////wYBAAABAEwACAEAAAwBAAD2l/uaAAAAAAwBAAAKAEwAGAEAABwBAABkZXNrdG9wLwUAAABvcmcvAgAAAGNpbm5h"
    "bW9uLwAAAAAAAABndGstdGhlbWUAAABNaW50LVktQXF1YQAAcy8AAQAAAGludGVyZmFjZS8AAAMAAAA=")))}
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
    CPU + "cpu0/thermal_throttle/package_throttle_total_time_ms": "0", CPU + "cpu1/thermal_throttle/package_throttle_total_time_ms": "0",
    RAPL + "/name": "package-0", RAPL + "/energy_uj": None, RAPL + "/constraint_0_name": "long_term", RAPL + "/constraint_0_power_limit_uw": "80000000",
    "/sys/class/powercap/intel-rapl:0:0/name": "core", "/sys/class/powercap/intel-rapl-mmio:0/name": "package-0",
    "/sys/firmware/acpi/platform_profile": "performance", "/sys/firmware/acpi/platform_profile_choices": "low-power balanced performance",
    LIMIT + "current_value": "80", LIMIT + "min_value": "55", LIMIT + "max_value": "115",
    LIMIT.replace("ppt_pl1_spl", "gpu_nv_ctgp") + "current_value": "65", LIMIT.replace("ppt_pl1_spl", "gpu_nv_ctgp") + "min_value": "0",
    LIMIT.replace("ppt_pl1_spl", "gpu_nv_ctgp") + "max_value": "0",             # as a real one says it: there's nothing to choose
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
    "/sys/module/nvidia/version": "620.85.02", "/usr/lib/systemd/system/nvidia-powerd.service": "[Unit]",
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

    def raw(self, path, most=0):
        return self.read(path) or b""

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
        all_of.enter_context(mock.patch.dict(os.environ, DISPLAY="", WAYLAND_DISPLAY=""))      # not this PC's own desktop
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
        self.assertEqual((p[2].name, p[1].name, p[1].threads), ("Linux kernel", "systemd", None))           # one of the kernel's own threads
        self.assertEqual(p[700].threads, {700: 600 * linux.TICK, 701: 400 * linux.TICK})
        self.assertEqual(p[0].cpu100ns, 8100 * linux.TICK)          # what ran nothing, for PCs with more than 64 threads

    def test_odd_files_of_programs(self):
        """None of this may end the reading, or show as something else than it is."""
        with on_linux({"/proc/700/stat": stat(700, "two\nlines \x1b[31m", 1000, pages=50000), "/proc/700/statm": "90000 20000 50000 1 0 1 0",
                       "/proc/700/task/701/stat": stat(701, "render", "none"), "/proc/700/task/x/stat": stat(702, "x", 5)}):
            p = linux.processes(700)[700]
        self.assertEqual((p.name, p.private, list(p.threads)), ("two lines [31m", 0, [700]))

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

    def test_two_power_meters(self):
        """A server has one for each processor. If one can't be read for a moment, the other one's numbers aren't its own."""
        two = RAPL[:-1] + "1"
        with on_linux({RAPL + "/energy_uj": "5000000", two + "/name": "package-1", two + "/energy_uj": "100000000"}) as made:
            c, watts = linux.Counters(), []
            for first, second in ((15, 105), (None, 110), (35, 115), (45, 120)):
                made.clock[0] += 1
                made.files.update({RAPL + "/energy_uj": first and str(first * 10 ** 6), two + "/energy_uj": str(second * 10 ** 6)})
                watts.append(sampler.Sampler._cpu(c.read())["cpu_w"])
        self.assertEqual(watts, [15, None, None, 15])

    def test_a_heat_sensor_that_can_not_be_read(self):
        """AMD's processors can have two. The first one is the better one, but only if it says something."""
        at = "/sys/class/hwmon/hwmon5/"
        amd = {at + "name": "k10temp", at + "temp1_label": "Tctl", at + "temp1_input": "71000", at + "temp2_label": "Tdie", at + "temp2_input": "61000"}
        for more, want in (({}, 61), ({at + "temp2_input": None}, 71)):
            with on_linux({**amd, **more}) as made:
                c = linux.Counters()
                made.clock[0] += 1
                self.assertEqual(sampler.Sampler._cpu(c.read())["cpu_c"], want)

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
            self.assertEqual(linux.power(), {"ac": True, "batt": None, "saver": False, "batt_w": None})    # no battery isn't one at 0 W

    def test_a_usb_port_is_no_charger_that_is_missing(self):
        """Many PCs list their USB-C ports among the chargers, with 0 as long as nothing comes in through them."""
        port = {"/sys/class/power_supply/ucsi-source-psy-USBC000:001/type": "USB", "/sys/class/power_supply/ucsi-source-psy-USBC000:001/online": "0"}
        with mock.patch.object(linux, "files", Made(port)):     # a desktop PC runs on mains, whatever is said of its ports
            self.assertTrue(linux.power()["ac"])
        mouse = {p: v for p, v in LEGION.items() if "hidpp_battery" in p}
        with mock.patch.object(linux, "files", Made({**port, **mouse})):
            self.assertEqual(linux.power(), {"ac": True, "batt": None, "saver": False, "batt_w": None})
        off = {**port, "/sys/class/power_supply/ACAD/online": "0"}
        with on_linux({**off, "/sys/class/power_supply/BAT0/status": "Discharging"}):
            self.assertFalse(linux.power()["ac"])
        with on_linux(off):                                     # a battery that fills up has a charger, even one that isn't listed
            self.assertTrue(linux.power()["ac"])
        for doing, on in (("Discharging", False), ("Charging", True), ("Full", True)):          # a laptop that lists no charger at all
            with on_linux({"/sys/class/power_supply/ACAD/type": None, "/sys/class/power_supply/BAT0/status": doing}):
                self.assertEqual(linux.power()["ac"], on)
        with on_linux({**off, "/sys/class/power_supply/ucsi-source-psy-USBC000:001/online": "2", "/sys/class/power_supply/BAT0/status": "Not charging"}):
            self.assertTrue(linux.power()["ac"])                # 2: a charger that lets the laptop choose its voltage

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
                           ("NUM_DEVICES=2\nD0_SIZE=17179869184\nD0_TYPE=DDR5\nD0_FORM_FACTOR=SODIMM\nD1_SIZE=0\nD1_FORM_FACTOR=SODIMM", ([False], None)),       # no stick of 0 GB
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


class Driver(Library):
    """NVIDIA's driver as its manual describes it: the card falls asleep some time after the last program has let go of it, and any use wakes it up."""

    def __init__(self, made, load=0, others=0, falls=5):
        self.made, self.load, self.others, self.falls = made, load, others, falls      # others: how many other programs have it open
        self.mine, self.since, self.woken = 0, made.clock[0], 0

    def __getattr__(self, name):
        def call(*a):
            if name == "nvmlShutdown":
                self.mine, self.since = 0, self.made.clock[0]
                return 0
            self.woken += self.asleep()
            self.mine, self.since = 1, self.made.clock[0]
            r = Library.__getattr__(self, name)(*a)
            if name == "nvmlDeviceGetUtilizationRates":
                a[1][0] = self.load
            return r
        return call

    def asleep(self):
        return not self.mine and not self.others and self.made.clock[0] - self.since >= self.falls

    def second(self):
        self.made.clock[0] += 1
        if self.mine or self.others:
            self.since = self.made.clock[0]
        self.made.files[CARD + "/power/runtime_status"] = "suspended" if self.asleep() else "active"


def steam_game(number, name, below, reaper=9000):
    """The files of a running Steam game and of its place in the library. below: [(pid, name, parent, MB)]"""
    out = {"/proc/%d/stat" % reaper: stat(reaper, "reaper", 0, parent=1),
           "/proc/%d/cmdline" % reaper: "/home/u/.local/share/Steam/ubuntu12_32/reaper\0SteamLaunch\0AppId=%s\0--\0/home/u/x/steam-launch-wrapper\0--\0%s" % (number, SECRET),
           "~/.local/share/Steam/steamapps/appmanifest_%s.acf" % number: '"AppState"\n{\n\t"appid"\t\t"%s"\n\t"name"\t\t"%s"\n\t"installdir"\t\t"X"\n}' % (number, name)}
    for pid, program, parent, mb in below:
        out["/proc/%d/stat" % pid] = stat(pid, program, 0, parent=parent, pages=mb * 10 ** 6 // linux.PAGE)
        out["/proc/%d/statm" % pid] = "9 %d 0 1 0 1 0" % (mb * 10 ** 6 // linux.PAGE)
    return {p.replace("~", os.path.expanduser("~")): v for p, v in out.items()}


PROTON = [(9001, "steam-launch-wr", 9000, 1), (9002, "srt-bwrap", 9001, 2), (9003, "pv-adverb", 9002, 5), (9004, "python3", 9003, 30), (9005, "steam.exe", 9004, 12),
          (9006, "wineserver", 9000, 40), (9007, "services.exe", 9000, 9), (9008, "explorer.exe", 9000, 20), (9009, "winedevice.exe", 9000, 8)]


class Steam(unittest.TestCase):
    """The running Steam game, by the processes below Steam's `reaper`. The shape is that of the real one with Wine."""

    def finds(self, files, seconds=1, finder=None):
        """The game's (pid, title) after some seconds with these files, and the finder."""
        with on_linux(files) as made:
            f = finder or steam.Finder()
            for t in range(seconds):
                p = f.find(linux.processes(), {}, {}, 0, False, 1000 + t)
            self.asked = made.asked
        return (p.pid, f.title(p)) if p else None, f

    def test_a_windows_game(self):
        found, f = self.finds(steam_game(1245620, "ELDEN RING\u2122", PROTON + [(9100, "GameThread", 9005, 6000), (9101, "UnityCrashHandl", 9100, 200)]))
        self.assertEqual(found, (9100, "ELDEN RING"))
        self.assertEqual(f.number, "1245620")
        self.assertEqual(f.family, {9000, *range(9001, 9010), 9100, 9101})      # all that it has started counts as the game
        self.assertNotIn(700, f.family)

    def test_only_steams_own_command_line_is_read(self):
        self.finds(steam_game(1245620, "X", PROTON + [(9100, "GameThread", 9005, 6000)]), 5)
        self.assertEqual({p for p in self.asked if re.match(r"/proc/\d+/(?!stat$|statm$)", p)}, {"/proc/9000/cmdline"})

    def test_a_game_for_linux(self):
        self.assertEqual(self.finds(steam_game(620, "Portal 2", [(9001, "steam-launch-wr", 9000, 1), (9002, "portal2.sh", 9001, 2), (9003, "portal2_linux", 9002, 900)]))[0], (9003, "Portal 2"))

    def test_what_is_still_starting_is_no_game(self):
        found, f = self.finds(steam_game(5, "X", PROTON), 100)
        self.assertEqual((found, f.running()), (None, True))    # but what is busy now is no longer from before the game
        for none in ({}, steam_game(250820, "SteamVR", []), {**steam_game(5, "X", []), "/proc/9000/cmdline": "reaper\0--config\0x"}):
            self.assertFalse(self.finds(none)[1].running())
        starting = steam_game(5, "X", PROTON + [(9100, "Game.exe", 9005, 40)])
        self.assertIsNone(self.finds(starting, 10)[0])
        self.assertEqual(self.finds(starting, 31)[0], (9100, "X"))              # it's just small

    def test_from_the_launcher_to_the_game(self):
        launcher = (9100, "PlayLauncher.ex", 9005, 700)
        self.assertIsNone(self.finds(steam_game(5, "X", PROTON + [launcher]), 40)[0])
        first = (9100, "start_protected", 9005, 150)            # one that can't be told by its name
        found, f = self.finds(steam_game(5, "X", PROTON + [first]))
        self.assertEqual(found[0], 9100)
        both = steam_game(5, "X", PROTON + [first, (9200, "Game.exe", 9100, 3000)])
        self.assertEqual(self.finds(both, 1, f)[0][0], 9100)
        self.assertEqual(self.finds(both, 20, f)[0][0], 9200)
        self.assertEqual(self.finds(steam_game(5, "X", PROTON + [(9200, "Game.exe", 9000, 3000)]), 1, f)[0][0], 9200)
        other = steam_game(5, "X", PROTON + [(9200, "Game.exe", 9000, 3000), (9300, "Movie.exe", 9200, 4000)])
        self.assertEqual(self.finds(other, 60, f)[0][0], 9200)  # not much larger: it stays

    def test_a_large_launcher(self):
        """The game doesn't have to be twice as large once it's the one in front."""
        both = steam_game(5, "X", PROTON + [(9100, "start_protected", 9005, 400), (9200, "Game.exe", 9100, 700)])
        f = steam.Finder()
        self.assertEqual(self.follow(f, steam_game(5, "X", PROTON + [(9100, "start_protected", 9005, 400)]), 1, 0), [9100])
        self.assertEqual(self.follow(f, both, 30, 1), [9100] * 30)              # nobody tells what's in front
        self.assertEqual(self.follow(f, both, 30, 31, front=9100), [9100] * 30)
        self.assertEqual(self.follow(f, both, 20, 61, front=9200), [9100] * 8 + [9200] * 12)
        self.assertEqual(self.follow(f, both, 20, 81, front=9100), [9200] * 20)

    def test_what_runs_beside_a_game(self):
        """Also when the kernel has cut the name off after 15 letters."""
        for name in ("UnityCrashHandler64.exe", "UnityCrashHandler32.exe", "CrashReportClient.exe", "crashpad_handler", "SocialClubHelper.exe", "RockstarErrorHandler.exe",
                     "RockstarService.exe", "EpicGamesLauncher.exe", "EpicWebHelper.exe", "UbisoftGameLauncher.exe", "UplayWebCore.exe", "upc.exe", "EADesktop.exe",
                     "EABackgroundService.exe", "QtWebEngineProcess.exe", "UnrealCEFSubProcess.exe", "CefSharp.BrowserSubprocess.exe", "EasyAntiCheat_EOS.exe", "BEService.exe",
                     "vc_redist.x64.exe", "DXSETUP.exe", "dotNetFx40_Full_x86_x64.exe", "REDprelauncher.exe", "GameOverlayUI.exe", "Paradox Launcher.exe",
                     "steam-launch-wrapper", "steam-runtime-launcher-interface-0", "pressure-vessel-adverb", "wine64-preloader", "iscriptevaluator.exe", "gamescope-wl", "winemenubuilder.exe"):
            with self.subTest(name):
                self.assertTrue(steam.beside(name[:15]))
                self.assertIsNone(self.finds(steam_game(5, "X", PROTON + [(9100, name[:15], 9005, 300)]), 40)[0])
        for name in ("GameThread", "Main Thread", "eldenring.exe", "witcher3.exe", "Cyberpunk2077.exe", "CrashBandicootNSaneTrilogy.exe", "SandFall-Win64-Shipping.exe", "hl2_linux",
                     "Baldurs Gate 3", "bg3_dx11.exe", "Overcooked2.exe", "Overwatch.exe", "HandOfFate2.exe", "stardewvalley", "Hades2.exe", "GTA5_Enhanced.exe", "RDR2.exe",
                     "OuterWilds.exe", "Bootleg Steamer.exe", "ReportOut", "java", "dota2", "cs2", "Rocket League"):
            with self.subTest(name):
                self.assertFalse(steam.beside(name[:15]))

    def test_a_crash_handler_that_stays_behind(self):
        both = PROTON + [(9100, "Game.exe", 9005, 3000), (9101, "UnityCrashHandl", 9100, 4)]
        found, f = self.finds(steam_game(5, "X", both), 40)
        self.assertEqual(found[0], 9100)
        self.assertIsNone(self.finds(steam_game(5, "X", [x for x in both if x[0] != 9100]), 40, f)[0])

    def test_the_game_closes(self):
        found, f = self.finds(steam_game(5, "X", PROTON + [(9100, "Game.exe", 9005, 3000)]))
        self.assertEqual((self.finds(steam_game(5, "X", PROTON), 1, f)[0], f.family, f.number), (None, set(), None))
        self.assertIsNone(self.finds({}, 1, f)[0])
        self.assertEqual(self.finds(steam_game(7, "Next", [(9500, "next", 9400, 3000)], reaper=9400), 1, f)[0], (9500, "Next"))

    def test_what_is_no_steam_game(self):
        game = [(9100, "Game.exe", 9000, 3000)]
        for said in ("reaper\0--config\0x", "", None, "reaper\0AppId=5\0--\0x", "reaper\0SteamLaunch\0--\0x\0AppId=5", "reaper\0--\0SteamLaunch\0AppId=5",
                     "reaper\0SteamLaunch\0AppId=../../5\0--\0x", "reaper\0SteamLaunch\0AppId=\0--\0x", "reaper\0SteamLaunch\0AppId=\u0665\0--\0x"):
            with self.subTest(said):
                self.assertIsNone(self.finds({**steam_game(5, "X", game), "/proc/9000/cmdline": said}, 40)[0])
        self.assertIsNone(self.finds(steam_game(250820, "SteamVR", game), 40)[0])
        self.assertIsNone(self.finds(steam_game(365670, "Blender", [(9100, "blender", 9000, 3000)]), 40)[0])
        self.assertIsNone(self.finds({"/proc/800/stat": stat(800, "Game.exe", 0, pages=10 ** 6), "/proc/800/statm": "9 1000000 0"}, 40)[0])       # not from Steam

    def test_where_the_name_comes_from(self):
        home, game = os.path.expanduser("~"), [(9100, "A Long Game Nam", 9000, 3000)]
        files = steam_game(5, "X", game)
        at = home + "/.local/share/Steam/steamapps/"
        del files[at + "appmanifest_5.acf"]
        self.assertEqual(self.finds(files)[0][1], "A Long Game Nam")            # one from elsewhere that was added to Steam
        files[at + "libraryfolders.vdf"] = '"libraryfolders"\n{\n"0"\n{\n"path"\t\t"%s/.local/share/Steam"\n}\n"1"\n{\n"path"\t\t"/mnt/My Games"\n"apps"\n{\n"5"\t"1"\n}\n}\n}' % home
        files["/mnt/My Games/steamapps/appmanifest_5.acf"] = '"AppState"\n{\n"name"\t\t"The \\"Best\\" Game\u00ae: Part 2 \u2122"\n}'
        self.assertEqual(self.finds(files)[0][1], 'The "Best" Game: Part 2')
        self.assertEqual(self.finds(steam_game(5, "Two\n lines \x1b[31mred", game))[0][1], "Two lines [31mred")
        for root in (".steam/steam", ".var/app/com.valvesoftware.Steam/.local/share/Steam"):
            files = {**steam_game(5, "X", game), at + "appmanifest_5.acf": None, "%s/%s/steamapps/appmanifest_5.acf" % (home, root): '"name"\t"Here"'}
            self.assertEqual(self.finds(files)[0][1], "Here")

    def runs(self, *programs, more=None):
        """The files of programs from elsewhere: (pid, name, parent, megabytes)."""
        out = dict(more or {})
        for pid, name, parent, mb in programs:
            out["/proc/%d/stat" % pid] = stat(pid, name, 0, parent=parent, pages=mb * 10 ** 6 // linux.PAGE)
            out["/proc/%d/statm" % pid] = "9 %d 0" % (mb * 10 ** 6 // linux.PAGE)
        return out

    def follow(self, f, files, seconds, start, front=0):
        """The pids that the finder follows, second by second, with this program in front."""
        out = []
        with on_linux(files) as made:
            for t in range(seconds):
                p = f.find(linux.processes(), {}, {}, front, False, start + t)
                out.append(p and p.pid)
        self.asked = made.asked
        return out

    def test_a_game_from_elsewhere(self):
        """Only once the user has said so, and then with what starts it and Wine's own programs."""
        files = self.runs((800, "lutris", 1, 200), (810, "lutris-wrapper:", 800, 20), (811, "bash", 810, 2), (820, "Overwatch.exe", 811, 5000), (821, "helper.exe", 820, 30),
                          (830, "wineserver", 1, 40), (831, "services.exe", 1, 10), (900, "browser", 1, 900))
        self.assertEqual(self.follow(steam.Finder(), files, 60, 0), [None] * 60)
        f = steam.Finder((), ("overwatch",))
        self.assertEqual(self.follow(f, files, 3, 0), [820] * 3)
        self.assertFalse([p for p in self.asked if re.match(r"/proc/\d+/(?!stat$|statm$)", p)])         # nobody's command line
        self.assertEqual((f.title(linux.Proc(820, "Overwatch.exe", 0, 0, 0, 0, None)), f.number), ("Overwatch", None))
        self.assertEqual(f.family, {810, 811, 820, 821, 830, 831})              # without the launcher and the browser
        self.assertFalse(f.running())
        self.assertEqual(self.follow(f, self.runs((800, "lutris", 1, 200)), 1, 3), [None])
        self.assertEqual((f.family, f.name, f.number), (set(), "", None))

    def test_a_game_started_in_a_terminal(self):
        """What else was started in the same terminal is no part of it."""
        files = self.runs((800, "konsole", 1, 200), (811, "bash", 800, 5), (815, "start.sh", 811, 2), (820, "game", 815, 3000), (830, "browser", 811, 900), (840, "headroom", 811, 90))
        files["/proc/811/stat"] = stat(811, "bash", 0, parent=800, session=811, terminal=34816)
        for pid, name in ((815, "sh"), (830, "browser"), (840, "headroom")):
            files["/proc/%d/stat" % pid] = stat(pid, name, 0, parent=811, pages=9, session=811, terminal=34816)
        f = steam.Finder((), ("game",))
        self.assertEqual(self.follow(f, files, 1, 0), [820])
        self.assertEqual(f.family, {815, 820})                                  # the script that starts it is, and the shell that the user types into isn't

    def test_a_script_apart_from_any_terminal(self):
        """A desktop starts programs in sessions of their own as well, but nobody types into those."""
        files = self.runs((815, "start.sh", 1, 2), (820, "game", 815, 3000))
        files["/proc/815/stat"] = stat(815, "sh", 0, parent=1, pages=9, session=815)
        f = steam.Finder((), ("game",))
        self.assertEqual(self.follow(f, files, 1, 0), [820])
        self.assertEqual(f.family, {815, 820})

    def test_a_small_game_that_was_just_chosen(self):
        files = self.runs((820, "celeste", 1, 30))
        f = steam.Finder()
        f.configure((), ("celeste",), "celeste")
        self.assertEqual(self.follow(f, files, 2, 0), [820] * 2)                # the user has said so: nothing to wait for
        self.assertEqual(self.follow(steam.Finder((), ("celeste",)), files, 32, 0), [None] * 30 + [820] * 2)

    def test_what_was_just_chosen_replaces_the_game(self):
        both = self.runs((820, "Small.exe", 1, 300), more=steam_game(5, "X", [(9100, "Game.exe", 9000, 3000)]))
        f = steam.Finder()
        self.assertEqual(self.follow(f, both, 2, 0), [9100] * 2)
        f.configure((), ("small",), "small")
        self.assertEqual(self.follow(f, both, 3, 2, front=820), [820] * 3)
        self.assertEqual(self.follow(f, both, 30, 5, front=9100), [820] * 8 + [9100] * 22)     # from now on it's a game like any other
        f.configure((), ("small", "game"), "game")
        self.assertEqual(self.follow(f, both, 2, 40), [9100] * 2)               # it was the game already
        f = steam.Finder((), ("small",))
        self.follow(f, both, 1, 0, front=820)
        self.follow(f, both, 6, 1, front=9100)
        f.configure((), ("small",), "small")
        self.assertEqual(self.follow(f, both, 9, 7, front=9100), [820] * 9)     # a new choice, and a new wait: what was in front before doesn't count

    def test_two_games_at_once(self):
        """Whichever is in front for a while. What else is in front changes nothing."""
        both = self.runs((820, "Small.exe", 1, 300), (900, "browser", 1, 900), more=steam_game(5, "X", [(9100, "Game.exe", 9000, 3000)]))
        f = steam.Finder((), ("small",))
        self.assertEqual(self.follow(f, both, 1, 0, front=820), [820])
        self.assertEqual(self.follow(f, both, 60, 1, front=900), [820] * 60)
        self.assertEqual(self.follow(f, both, 5, 61, front=9100), [820] * 5)    # only for a moment
        self.assertEqual(self.follow(f, both, 5, 66, front=820), [820] * 5)
        self.assertEqual(self.follow(f, both, 10, 71, front=9100), [820] * 8 + [9100] * 2)
        self.assertEqual(self.follow(f, both, 20, 81), [9100] * 20)
        f = steam.Finder((), ("small",))
        self.follow(f, both, 1, 0, front=820)
        self.assertEqual(self.follow(f, both, 10, 1), [820] * 8 + [9100] * 2)   # nobody tells what's in front: the much larger one

    def test_two_games_from_elsewhere(self):
        both = self.runs((820, "One.exe", 1, 3000), (840, "Two.exe", 1, 3000), (850, "Two.exe", 1, 2000))
        f = steam.Finder((), ("one", "two"))
        self.assertEqual(self.follow(f, both, 1, 0, front=820), [820])
        self.assertEqual(self.follow(f, both, 30, 1, front=820), [820] * 30)
        self.assertEqual(self.follow(f, both, 10, 31, front=840), [820] * 8 + [840] * 2)
        self.assertEqual(self.follow(f, both, 10, 41, front=850), [840] * 8 + [850] * 2)        # the same program, started twice
        self.assertEqual(f.family, {850})

    def test_not_everything_that_runs_is_the_game(self):
        """Where the system's first program is a shell, as in a container, all others are below it."""
        f = steam.Finder((), ("game",))
        self.assertEqual(self.follow(f, self.runs((1, "bash", 0, 5), (820, "game", 1, 3000), (900, "browser", 1, 900)), 1, 0), [820])
        self.assertEqual(f.family, {820})

    def test_a_steam_game_that_is_none(self):
        """It goes by the name from Steam's library: another game's program may have the same name."""
        files = steam_game(5, "Soundpad", PROTON + [(9100, "GameThread", 9005, 3000)])
        f = steam.Finder(("soundpad",))
        self.assertEqual(self.follow(f, files, 40, 0), [None] * 40)
        self.assertFalse(f.running())
        self.assertEqual(f.denied, {"gamethread": "soundpad"})
        self.assertEqual(self.finds(steam_game(7, "Another", [(9100, "GameThread", 9000, 3000)]), 1, steam.Finder(("soundpad",)))[0], (9100, "Another"))
        f.configure((), (), "soundpad")                 # it is one after all
        self.assertEqual((self.follow(f, files, 1, 40), f.denied), ([9100], {}))
        f = steam.Finder(("soundpad",))
        both = {**files, **steam_game(7, "Larger", [(9500, "Larger.exe", 9400, 9000)], reaper=9400)}
        self.assertEqual(self.follow(f, both, 2, 0), [9500] * 2)
        f.configure((), (), "soundpad")
        self.assertEqual(self.follow(f, both, 2, 2), [9100] * 2)                # at once, although another game is open
        self.assertEqual(self.follow(steam.Finder(("gamethread",)), files, 1, 0), [9100])       # that was another game, from elsewhere
        f = steam.Finder(("soundpad",), ("gamethread",))
        self.assertEqual(self.follow(f, files, 40, 0), [None] * 40)             # the game's name counts more than its program's
        unnamed = steam_game(5, "X", [(9100, "Tool.exe", 9000, 3000)])
        del unnamed[os.path.expanduser("~") + "/.local/share/Steam/steamapps/appmanifest_5.acf"]
        self.assertEqual(self.follow(steam.Finder(("tool",)), unnamed, 40, 0), [None] * 40)

    def test_a_steam_game_whose_program_looks_like_none(self):
        for number, name in ((5, "MyLauncher.exe"), (250820, "vrmonitor")):
            with self.subTest(name):
                files = steam_game(number, "X", PROTON + [(9100, name, 9005, 3000)])
                self.assertEqual(self.follow(steam.Finder(), files, 40, 0), [None] * 40)
                self.assertEqual(self.finds(files, 1, steam.Finder((), (steam.word(name),)))[0], (9100, "X"))
        both = steam_game(5, "X", [(9100, "Movie.exe", 9000, 4000), (9200, "Game.exe", 9000, 500)])
        self.assertEqual(self.finds(both, 1, steam.Finder((), ("game",)))[0], (9200, "X"))      # the user knows better than the size

    def test_a_game_that_never_comes(self):
        """What Steam has started long ago isn't starting any more, and what's busy then counts as "before the game" again."""
        f = steam.Finder()
        for t, starting in ((0, True), (119, True), (121, False)):
            self.follow(f, steam_game(5, "X", PROTON), 1, t)
            self.assertEqual(f.running(), starting, t)
        f, files = steam.Finder(), steam_game(5, "X", PROTON + [(9100, "Game.exe", 9005, 3000)])
        self.follow(f, files, 300, 0)
        self.follow(f, steam_game(5, "X", PROTON), 1, 300)
        self.assertTrue(f.running())                    # it's just closing: what's busy now is still the game's
        self.follow(f, steam_game(5, "X", PROTON), 1, 450)
        self.assertFalse(f.running())

    def test_programs_that_start_each_other_in_a_circle(self):
        files = self.runs((820, "game", 821, 3000), (821, "bash", 820, 5))      # a number that was used again
        self.assertEqual(self.follow(steam.Finder((), ("game",)), files, 1, 0), [820])

    def test_what_can_be_chosen(self):
        for name in ("GameThread", "Overwatch", "java", "browser", "MyLauncher"):
            self.assertTrue(steam.choosable(name), name)
        for name in ("python3", "bash", "reaper", "services", "wineserver", "Proton", "lutris-wrapper:"):       # as the window names them, without ".exe"
            self.assertFalse(steam.choosable(name), name)

    def test_the_library_is_read_once(self):
        f, files = steam.Finder(), steam_game(5, "X", [(9100, "Game.exe", 9000, 3000)])
        with mock.patch.object(steam, "app_name", side_effect=steam.app_name) as name, mock.patch.object(steam, "app_id", side_effect=steam.app_id) as number:
            self.finds(files, 50, f)
        self.assertEqual((name.call_count, number.call_count), (1, 1))

    def test_the_whole_reading(self):
        below = PROTON + [(9100, "GameThread", 9005, 6000)]
        with on_linux(steam_game(1245620, "ELDEN RING", below)) as made:
            made.files["/proc/9100/task/9100/stat"] = made.files["/proc/9100/task/9150/stat"] = stat(9100, "GameThread", 0)
            s, said = sampler.Sampler(), []
            for n in range(4):
                made.clock[0] += 1
                made.files["/proc/stat"] = "cpu  %d 0 0 %d 0 0 0 0 0 0" % (1000 + n * 400, 8000 + n * 400)
                for pid, name, parent, mb, ticks in [(9100, "GameThread", 9005, 6000, 250), (9006, "wineserver", 9000, 40, 50), (700, "browser", 1, 900, 100)]:
                    made.files["/proc/%d/stat" % pid] = stat(pid, name, n * ticks, parent=parent, pages=mb * 10 ** 6 // linux.PAGE)
                made.files["/proc/9100/task/9100/stat"], made.files["/proc/9100/task/9150/stat"] = stat(9100, "GameThread", n * 60), stat(9150, "Render", n * 95)
                said.append(s.read())
        g = said[-1]["game"]
        self.assertEqual((g["name"], g["pid"], g["cpu"], g["thread"]), ("ELDEN RING", 9100, 3.0, .95))          # with its part of Wine
        self.assertAlmostEqual(g["ram"] / 1e6, 6000 + 4.1 + sum(mb for *_, mb in PROTON), delta=1)            # 4.1: the reaper
        self.assertEqual([a["name"] for a in said[-1]["apps"]], ["browser"])

    def test_the_whole_reading_with_corrections(self):
        """The sampler hands them on from the start."""
        files = self.runs((820, "Overwatch.exe", 1, 5000), (830, "wineserver", 1, 40), (900, "browser", 1, 900), more=steam_game(5, "Soundpad", [(9100, "Soundpad.exe", 9000, 9000)]))
        with on_linux(files) as made:
            s = sampler.Sampler(("soundpad",), ("overwatch",))
            for n in range(3):
                made.clock[0] += 1
                x = s.read()
        self.assertEqual((x["game"]["name"], x["game"]["pid"], x["game"]["steam"]), ("Overwatch", 820, None))


class Advice(unittest.TestCase):
    """What the advice needs to know of this PC (tests/test_rules_linux.py has the advice itself)."""

    def test_the_key_for_the_power_mode(self):
        dmi = "/sys/class/dmi/id/"
        for vendor, version, key in (("LENOVO", "Legion 5 15XXX10", "Fn+Q"), ("LENOVO", "LOQ 15IRX9", "Fn+Q"), ("LENOVO", "ThinkPad X1 Carbon", ""), ("ASUSTeK", "Legion of Sun", ""), (None, None, "")):
            with on_linux({dmi + "sys_vendor": vendor, dmi + "product_version": version, dmi + "product_family": version}):
                self.assertEqual(linux.settings()["mode_key"], key, version)

    def test_the_desktop(self):
        for said in ("KDE", "ubuntu:GNOME", None):
            with on_linux(), mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": said or ""}):
                self.assertEqual(linux.settings()["desktop"], said or "")

    def test_nvidias_service(self):
        with on_linux():
            self.assertIs(linux.settings()["dynamic_boost"], False)
        with on_linux({"/proc/900/stat": stat(900, "nvidia-powerd", 5)}):
            self.assertIs(linux.settings()["dynamic_boost"], True)
            made = linux.files.files
            made["/sys/module/nvidia"] = ""
            self.assertEqual(linux.details()["NVIDIA's Dynamic Boost service"], "running")
            del made["/proc/900/stat"]
            self.assertEqual(linux.details()["NVIDIA's Dynamic Boost service"], "not running")
            self.assertIs(linux.settings()["boost_service"], True)
            del made["/sys/module/nvidia"], made["/sys/module/nvidia/version"]
            self.assertNotIn("NVIDIA's Dynamic Boost service", linux.details())
        gone = {"/sys/module/nvidia": "", "/usr/lib/systemd/system/nvidia-powerd.service": None}          # as on Ubuntu 24.04, which leaves it among the documentation
        with on_linux(gone):
            self.assertEqual(linux.details()["NVIDIA's Dynamic Boost service"], "not set up")
            self.assertIs(linux.settings()["boost_service"], False)
        with on_linux({**gone, "/etc/systemd/system/nvidia-powerd.service": "[Unit]"}):         # someone has copied it
            self.assertEqual(linux.details()["NVIDIA's Dynamic Boost service"], "not running")
            self.assertIs(linux.settings()["boost_service"], True)
        with on_linux({**gone, "/etc/systemd/system/nvidia-powerd.service": ""}):               # and this is a switched off one
            self.assertIs(linux.settings()["boost_service"], False)
        with on_linux({**gone, "/proc/900/stat": stat(900, "nvidia-powerd", 5)}):
            self.assertEqual(linux.details()["NVIDIA's Dynamic Boost service"], "running")

    def test_the_cards_normal_limit(self):
        """On a desktop PC, it decides whether the limit is low. NVIDIA's library tells it on Linux as well."""
        for told, want in (({"nvmlDeviceGetPowerManagementDefaultLimit": 200000}, 200.0), ({}, None)):
            library = Library()
            library.NUMBERS = {**Library.NUMBERS, **told}
            with on_linux(), mock.patch.object(linux.C, "CDLL", lambda name: library):
                self.assertEqual(sampler.Sampler().facts()["gpu_base_w"], want)

    def test_it_reaches_the_rules(self):
        """From this PC's files to the sentence."""
        with on_linux({"/sys/firmware/acpi/platform_profile": "low-power"}), mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "KDE"}):
            facts = sampler.Sampler().facts()
        says = rules.explain("power_mode", [], facts)
        self.assertEqual(says["detail"], "The laptop is set to save power (power mode: Low power).")
        self.assertIn("choose Performance under the battery icon in the system tray, or press Fn+Q until it's on. To use it only while a game runs", says["advice"])


class Sleep(unittest.TestCase):
    """A window that stays open all day must not keep the graphics card awake."""

    @contextlib.contextmanager
    def card(self, changes=(), **how):
        with on_linux({CARD + "/power/control": "auto", **dict(changes)}) as made:
            driver = Driver(made, **how)
            with mock.patch.object(linux.C, "CDLL", lambda name: driver):
                yield driver, linux.Nvidia()

    def seconds(self, driver, nv, n):
        """What Headroom shows in each of these seconds: the load, or None while it leaves the card alone."""
        out = []
        for _ in range(n):
            driver.second()
            out.append(None if nv.rests() else nv.read().get("gpu"))
        return out

    def test_an_unused_card_falls_asleep_and_is_never_woken(self):
        with self.card() as (driver, nv):
            said = self.seconds(driver, nv, 3600)
            self.assertEqual(said, [0] * 9 + [None] * 3591)
            self.assertEqual((driver.asleep(), driver.woken, nv.ok, nv.name), (True, 0, False, "RTX 5070 Laptop GPU"))

    def test_let_go_is_not_yet_asleep(self):
        with self.card() as (driver, nv):
            said = [(self.seconds(driver, nv, 1)[0], nv.sleeps(), driver.asleep()) for _ in range(20)]
            self.assertEqual(said, [(0, False, False)] * 9 + [(None, False, False)] * 5 + [(None, True, True)] * 6)

    def test_it_is_back_as_soon_as_a_game_uses_the_card(self):
        with self.card() as (driver, nv):
            self.seconds(driver, nv, 60)
            driver.others, driver.load = 1, 90
            self.assertEqual(self.seconds(driver, nv, 600), [90] * 600)
            driver.others, driver.load = 0, 0                       # and the game closes again
            said = self.seconds(driver, nv, 60)
            self.assertEqual((said[0], said[-1], driver.asleep(), driver.woken), (0, None, True, 0))

    def test_a_short_game_right_after_it_fell_asleep(self):
        with self.card() as (driver, nv):
            self.seconds(driver, nv, 20)
            self.assertTrue(driver.asleep())
            driver.others, driver.load = 1, 90
            self.assertEqual(self.seconds(driver, nv, 20), [90] * 20)
            driver.others, driver.load = 0, 0
            self.assertEqual(self.seconds(driver, nv, 40)[12:], [None] * 28)        # and it may sleep again at once

    def test_a_card_that_works_is_never_let_go(self):
        with self.card(load=1) as (driver, nv):
            self.assertEqual(self.seconds(driver, nv, 600), [1] * 600)

    def test_a_card_that_another_program_keeps_awake(self):
        with self.card(others=1) as (driver, nv):
            said = self.seconds(driver, nv, 3600)
        self.assertLess(said.count(None) / 3600, 0.1)               # seldom without a reading for nothing
        self.assertGreater(said.count(None), 60)                    # but it's tried again: the other program may have gone

    def test_a_card_that_can_not_sleep_is_not_let_go(self):
        for changes in ({CARD + "/power/control": "on"}, {CARD + "/power/control": None}, {CARD + "/drm/card2/card2-HDMI-A-1/status": "connected"}):
            with self.subTest(changes), self.card(changes) as (driver, nv):
                self.assertEqual(self.seconds(driver, nv, 120), [0] * 120)

    def test_asleep_from_the_start(self):
        with self.card({CARD + "/power/runtime_status": "suspended"}) as (driver, nv):
            driver.since = -1000
            self.assertEqual((self.seconds(driver, nv, 60), driver.woken), ([None] * 60, 0))
            driver.others, driver.load = 1, 50
            self.assertEqual(self.seconds(driver, nv, 3), [50] * 3)

    def test_the_whole_reading(self):
        """Through the sampler, which looks for a lost card every 30 seconds: one that rests isn't lost."""
        with self.card() as (driver, _):
            s, said = sampler.Sampler(), []
            for _ in range(200):
                driver.second()
                said.append(s.read() or {})
            self.assertEqual((said[5]["gpu"], said[-1]["gpu"], said[-1]["asleep"], driver.woken, driver.asleep()), (0, None, True, 0, True))
            self.assertEqual(s.facts()["gpu_name"], "RTX 5070 Laptop GPU")
            driver.others, driver.load = 1, 90
            driver.second()
            x = s.read()
            self.assertEqual((x["gpu"], x.get("asleep")), (90, None))


class WhoDraws(unittest.TestCase):
    """Whether another chip draws the game in front, told from the card's sleep and load and the game's frames."""

    def setUp(self):
        self.s, self.clock, self.asleep, self.let_go, self.can = object.__new__(sampler.Sampler), 1000, False, False, True
        self.s.draws, self.s.nv, self.s.drawn, self.asked = (None, 0, 0, 0), mock.Mock(spec=["rests", "sleeps", "may_sleep"]), 2, []
        self.s.nv.rests, self.s.nv.sleeps = lambda needed: self.asked.append(needed) or self.asleep or self.let_go, lambda: self.asleep
        self.s.nv.may_sleep = lambda: self.can
        for p in (mock.patch.object(sampler, "winapi", linux), mock.patch("time.monotonic", lambda: self.clock)):
            p.start()
            self.addCleanup(p.stop)

    def second(self, load, fps, pid=7):
        """(whether the card was said to be needed, whether another chip draws the game)"""
        self.clock += 1
        away = self.s._asleep({}, {})
        return self.asked[-1], self.s._elsewhere({"pid": pid, "fps": fps}, None if away else load, away)

    def many(self, n, *what):
        return [self.second(*what) for _ in range(n)]

    def test_a_game_on_the_card(self):
        self.assertEqual([self.second(*x) for x in ((0, None), (0, None), (40, 60), (1, 60), (0, 60), (0, None), (40, 60))], [(False, None)] + [(True, None)] * 6)
        self.many(10, 40, 60)
        self.clock += 1000
        self.assertEqual(self.many(500, 0, None), [(True, None)] * 500)                 # however long it stands still
        self.assertEqual(self.many(100, 0, 60), [(True, None)] * 100)                   # a menu
        self.second(1, 60)
        said = self.many(130, 0, 60)                                                    # frames all the time, and never any load: that was another program's
        self.assertEqual([x for _, x in said], [None] * 119 + ["probably"] * 11)
        self.assertEqual([x for x, _ in said], [True] * 110 + [False] * 20)             # in time for the card to be let go of then
        self.can = False
        self.assertEqual([self.second(1, 60)[1]] + [x for _, x in self.many(46, 0, 60)], [None] * 45 + ["probably"] * 2)       # and what it did before no longer counts

    def test_a_game_on_the_other_chip(self):
        said = self.many(45, 0, 60)
        self.assertEqual(said, [(False, None)] + [(True, None)] * 34 + [(False, None)] * 10)
        self.let_go = True
        self.assertEqual(self.many(5, 0, 60), [(False, None)] * 5)                      # let go of, but is it asleep?
        self.asleep = True
        self.assertEqual(self.second(0, 60), (False, "surely"))
        self.assertEqual([self.second(0, fps)[1] for fps in (None, 0, 19, 20)], [None, None, None, "surely"])          # without frames, it's loading

    def test_a_card_that_can_not_sleep(self):
        self.can = False
        self.assertEqual([x for _, x in self.many(50, 0, 60)], [None] * 44 + ["probably"] * 6)
        self.assertEqual(self.second(0, 60, pid=8)[1], None)                            # another game may be elsewhere
        self.assertEqual(self.second(3, 60, pid=8)[1], None)

    def test_a_little_work_now_and_then(self):
        """Another program's: it never lasts."""
        self.can = False
        for _ in range(10):
            self.many(3, 30, 60)
            self.many(10, 0, 60)
        self.assertEqual([x for _, x in self.many(40, 0, 60)], [None] * 34 + ["probably"] * 6)

    def test_a_card_that_another_program_keeps_awake(self):
        self.assertEqual([x for _, x in self.many(130, 0, 60)], [None] * 119 + ["probably"] * 11)
        self.let_go = True                                                              # from time to time, Headroom looks whether it can sleep now
        self.assertEqual(self.many(30, 0, 60), [(False, "probably")] * 30)

    def test_a_game_of_which_nothing_is_known(self):
        said = [x for x, _ in self.many(200, 0, None)]                                  # no frame rate, and no load
        self.assertEqual((said[1:sampler.Sampler.LOADS], said[-20:]), ([True] * (sampler.Sampler.LOADS - 1), [False] * 20))
        self.let_go = True
        self.assertEqual(self.second(0, 60), (False, None))     # nobody has looked since
        self.asleep = True
        self.assertEqual(self.second(0, 60), (False, "surely"))         # what sleeps draws nothing

    def test_a_very_light_game_is_not_let_go(self):
        self.assertEqual({x for x, _ in [self.second((0, 0, 1)[n % 3], 60) for n in range(500)][1:]}, {True})

    def test_after_the_game(self):
        with on_linux(steam_game(1245620, "A Game", [(9100, "GameThread", 9000, 9000)])) as made, mock.patch.object(linux.C, "CDLL", lambda name: Library()):
            s = sampler.Sampler()
            for t in range(6):
                made.clock[0] += 1
                if t == 3:
                    self.assertEqual(s.draws[0], 9100)
                    for p in [p for p in made.files if p.startswith("/proc/9")]:
                        del made.files[p]
                s.read()
            self.assertEqual(s.draws, (None, 0, 0, 0))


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
                     "GPU load: NVML (620.85.02)", "CPU temp: The processor's own sensor", "Frame rate: The X server (the window in front)", "X server: doesn't answer", "CPU power: Unavailable (no power meter that is open to users)",
                     "Desktop: KDE, wayland", "Clock driver: intel_pstate, powersave", "Processor's power limits: long_term 80 W", "Laptop's own limits: gpu_nv_ctgp 65, ppt_pl1_spl 80 (55 to 115)",
                     "Slowed by heat since the start: package 13 times, 0.0 s in all", "Cards: Intel: awake, NVIDIA: awake"):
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
        self.assertNotIn("None", said.replace("None (the PC's power mode)", ""))       # no battery either


class Desktop(unittest.TestCase):
    """What the window asks of a Linux desktop. The window itself is in test_live_linux."""

    def test_the_scale(self):
        for said, want in (("Xft.antialias:\t1\nXft.dpi:\t144\nXft.rgba:\trgb", 1.5), ("Xft.dpi: 192.0", 2), ("Xft.dpi:\t72", 1), ("Xft.dpi:\t0", 1), ("", 1), ("*Xft.dpi.x: 144", 1)):
            root = mock.Mock()
            with self.subTest(said), mock.patch.object(desktop, "_resources", return_value=said):
                self.assertEqual(desktop.scale(root), want)
                self.assertEqual(root.tk.call.called, want != 1 or "72" in said)        # Tk must reckon with the same number as the font library

    def test_dark_or_light(self):
        kde = "[General]\nColorScheme=%s\n\n[Colors:View]\nBackgroundNormal=0,0,0\n\n[Colors:Window]\nBackgroundAlternate=9,9,9\nBackgroundNormal=%s\n"
        env = {"XDG_CONFIG_HOME": "/c", "XDG_CONFIG_DIRS": "/etc/xdg/cachy:/etc/xdg"}
        for files, want in (({"/c/kdeglobals": kde % ("CachyOSNord", "35,38,41")}, True), ({"/c/kdeglobals": kde % ("Dark", "239,240,241")}, False),
                            ({"/c/kdeglobals": "[General]\nColorScheme=BreezeDark"}, True), ({"/etc/xdg/cachy/kdeglobals": "[General]\nColorScheme=BreezeDark"}, True),
                            ({"/c/kdeglobals": "[General]\nColorScheme=BreezeLight", "/etc/xdg/kdeglobals": "[General]\nColorScheme=BreezeDark"}, False),
                            ({"/c/kdeglobals": "[Colors:Window]\nForegroundNormal=1,1,1\n[Colors:Header]\nBackgroundNormal=0,0,0"}, False),
                            ({"/c/gtk-3.0/settings.ini": "[Settings]\ngtk-application-prefer-dark-theme=true"}, True), ({}, False)):
            with self.subTest(files), mock.patch.object(linux, "files", Made(files)), mock.patch.dict(os.environ, env):
                self.assertIs(desktop.dark(), want)

    def test_dark_or_light_in_gnome_and_cinnamon(self):
        """They keep it in a file of their own kind. These were made by `dconf compile` 0.40, the program that belongs to it."""
        at = "/c/dconf/user"
        for desk, name, want in (("ubuntu:GNOME", "GNOME_DARK", True), ("GNOME", "GNOME_LIGHT", False), ("X-Cinnamon", "MINT_DARK", True), ("X-Cinnamon", "MINT_LIGHT", False),
                                 ("GNOME", "MINT_DARK", False), ("KDE", "GNOME_DARK", False), ("", "GNOME_DARK", False)):
            with self.subTest(desk, file=name), mock.patch.object(linux, "files", Made({at: DCONF[name]})), \
                    mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "/c", "XDG_CONFIG_DIRS": "/x", "XDG_CURRENT_DESKTOP": desk}):
                self.assertIs(desktop.dark(), want)
        both = {at: DCONF["GNOME_LIGHT"], "/c/kdeglobals": "[General]\nColorScheme=BreezeDark", "/c/gtk-3.0/settings.ini": "gtk-application-prefer-dark-theme=1"}
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "/c", "XDG_CURRENT_DESKTOP": "GNOME"}):
            for files, want in ((both, False), ({**both, at: b""}, True)):      # the desktop's own word counts first, and what KDE left behind only if it says nothing
                with mock.patch.object(linux, "files", Made(files)):
                    self.assertIs(desktop.dark(), want)

    def test_a_damaged_settings_file(self):
        raw, some = DCONF["GNOME_DARK"], random.Random(3)
        self.assertEqual(desktop.setting(raw, "/org/gnome/desktop/interface/color-scheme"), "prefer-dark")
        self.assertIsNone(desktop.setting(raw, "/org/gnome/desktop/interface/clock-show-date"))             # not a text
        self.assertIsNone(desktop.setting(raw, "/org/gnome/desktop/interface/color"))
        for n in range(len(raw)):
            desktop.setting(raw[:n], "/org/gnome/desktop/interface/color-scheme")
        for _ in range(3000):
            odd = bytearray(raw)
            for _ in range(some.randint(1, 8)):
                odd[some.randrange(len(odd))] = some.choice((0, 1, 127, 255, some.randrange(256)))
            said = desktop.setting(bytes(odd), "/org/gnome/desktop/interface/color-scheme")
            self.assertTrue(said is None or isinstance(said, str))

    def test_the_icon(self):
        found = desktop.icons(os.path.join(HERE, "headroom.ico"))
        self.assertEqual(len(found), 7)
        self.assertTrue(all(x.startswith(b"\x89PNG") and x.endswith(b"IEND\xaeB`\x82") for x in found))
        self.assertEqual(int.from_bytes(found[0][16:20], "big"), 256)               # the largest first
        self.assertEqual(desktop.icons(os.path.join(HERE, "none.ico")), [])

    def test_what_it_starts(self):
        with open(desktop.__file__, encoding="utf-8") as f:
            code = f.read()
        self.assertEqual(re.findall(r"Popen\((\[[^\]]*\])", code), ['["xdg-open", path]'])

    def test_what_it_starts_gets_the_systems_libraries(self):
        """The download puts its own first for itself. A browser with those could fail."""
        made = {"LD_LIBRARY_PATH": "/x/_internal:/mine", "LD_LIBRARY_PATH_ORIG": "/mine", "TCL_LIBRARY": "/x/_internal/_tcl_data", "TK_LIBRARY": "/x", "_PYI_ARCHIVE_FILE": "/x/headroom", "HOME": "/h"}
        with mock.patch.dict(os.environ, made, clear=True):
            self.assertEqual(desktop.outside(), made)   # run from its source, it has changed nothing
            with mock.patch.object(sys, "frozen", True, create=True):
                self.assertEqual(desktop.outside(), {"LD_LIBRARY_PATH": "/mine", "HOME": "/h"})
                del os.environ["LD_LIBRARY_PATH_ORIG"]
                self.assertEqual(desktop.outside(), {"HOME": "/h"})
                with mock.patch.object(desktop.subprocess, "Popen") as start:
                    start.return_value.wait.return_value = 0
                    desktop.open_path("https://example.org/x", None)
                self.assertEqual(start.call_args[1]["env"], {"HOME": "/h"})

    def test_what_cant_be_opened(self):
        """A report that nobody can show must not just do nothing."""
        for ended, took, said in ((0, 1, []), (3, 1, ["this desktop knows no program for it"]), (4, 9, ["this desktop knows no program for it"]), (4, 900, []), (1, 1, [])):
            why, now = [], iter((50, 50 + took))
            with self.subTest(ended=ended, took=took), mock.patch.object(desktop.subprocess, "Popen") as start, mock.patch.object(desktop, "time", mock.Mock(monotonic=lambda: next(now))), \
                    mock.patch.object(desktop.threading, "Thread", lambda target, daemon: mock.Mock(start=target)):
                start.return_value.wait.return_value = ended                        # the last one is what a browser ended with after a while
                desktop.open_path("https://example.org/x", why.append)
                self.assertEqual((start.call_args[0][0], why), (["xdg-open", "https://example.org/x"], said))
        with mock.patch.object(desktop.subprocess, "Popen", side_effect=FileNotFoundError(2, "No such file or directory")) as start:
            with self.assertRaisesRegex(OSError, "No such file") as e:              # the report itself is gone
                desktop.open_path("/none/at/all.html", None)
            self.assertFalse(start.called)
            with self.assertRaises(OSError) as e:
                desktop.open_path("https://example.org/x", None)
            self.assertIn("comes with the package xdg-utils", e.exception.strerror)

    def test_told_to_end(self):
        """When the terminal closes in which it was started, the record of a game is still finished."""
        there, told = {1: "before", 2: "before", 15: "before"}, []
        has = mock.Mock(SIGINT=2, SIGTERM=15, SIGHUP=1, SIG_IGN="ignored", SIG_DFL="default", getsignal=there.get, signal=there.__setitem__)
        with mock.patch.object(desktop, "signal", has):
            desktop.when_told_to_end(lambda: told.append(1))
            self.assertTrue(all(callable(there[n]) for n in (1, 2, 15)))
            there[1](1, None)
            self.assertEqual((told, there[1]), ([1], "default"))                    # the second time, it ends at once
            there[1] = "ignored"                        # as after `nohup`: then closing the terminal shall not end it
            desktop.when_told_to_end(None)
            self.assertEqual(there[1], "ignored")

    def test_what_it_starts_and_reaches(self):
        with open(desktop.__file__, encoding="utf-8") as f:
            code = f.read()
        for word in ("os.system", "shell=", "socket", "urllib", "http"):
            self.assertNotIn(word, code)

    @unittest.skipIf(os.name == "nt", "Windows has no fcntl")
    def test_one_window(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = desktop.OnlyOne(d), desktop.OnlyOne(d)
            self.assertEqual((a.first(), a.called(), b.first(), a.called(), a.called()), (True, False, False, True, False))
            a.file.close()                              # as when it ends, however it ends
            c = desktop.OnlyOne(d)
            self.assertTrue(c.first())
            with mock.patch.object(desktop.os, "utime", side_effect=FileNotFoundError):        # it's being cleaned away right now
                self.assertFalse(desktop.OnlyOne(d).first())
            c.file.close()
            self.assertTrue(desktop.OnlyOne(d + "/none").first())                   # no such folder: better two windows than none


class SecurityPage(unittest.TestCase):
    """SECURITY.md promises a complete list of what Headroom uses on Linux."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(HERE, "SECURITY.md"), encoding="utf-8") as f:
            cls.page = f.read().split("\n## The Linux version\n")[1].split("\n## ")[0]
        cls.code = ""
        for name in ("desktop", "linux", "nvml", "screens", "steam"):
            with open(os.path.join(HERE, "app", name + ".py"), encoding="utf-8") as f:
                cls.code += f.read()

    def files(self):
        for folder, names in re.findall(r"^\| `(/[^`]*/)` \| ([^|]+) \|", self.page, re.M):
            for name in re.findall("`([^`]+)`", names):
                yield folder + name

    def listed(self, path):
        star = lambda p: re.escape(p).replace(r"\*", "[^/]*")
        return any(re.fullmatch(star(p), path) for p in self.files())

    def test_every_file(self):
        self.assertGreater(len(list(self.files())), 50)
        with on_linux() as made, mock.patch.object(linux.C, "CDLL", lambda name: Library()):
            s = sampler.Sampler()
            for _ in range(20):
                made.clock[0] += 1
                s.read()
            s.facts()
            probe.report(s.facts(), s.read() or {}, s)
            linux.details()
            linux.processes(700)
            linux.refresh("card1-eDP-1")
            linux.FrameCounter().window_monitor(1)
            steam.app_id(700)
        asked = {p for p in made.asked if p.startswith(("/proc", "/sys", "/run", "/etc", "/usr"))}
        self.assertGreater(len(asked), 60)
        self.assertEqual({p for p in asked if not self.listed(p)}, set())
        for p in ("/proc/700/mem", "/proc/700/environ", "/sys/class/dmi/id/product_serial"):
            self.assertFalse(self.listed(p))

    def test_every_folder_in_the_code(self):
        said = set(re.findall(r'"(/(?:proc|sys|run|etc|usr)/[^"%*]*)', self.code))
        self.assertGreater(len(said), 20)
        for path in said:
            with self.subTest(path):
                self.assertTrue(self.listed(path) or any(p.startswith(path.rstrip("0123456789")) for p in self.files()) or path == "/etc/xdg")
        for root in steam.ROOTS:
            self.assertIn("`~/%s`" % root, self.page)

    def test_every_library_and_function(self):
        used = set(re.findall(r'CDLL\("([^"]+)"', self.code))
        self.assertEqual(used, {"libX11.so.6", "libcairo.so.2", "libnvidia-ml.so.1"})
        functions = {"cairo_" + n for n in re.findall(r'\("(\w+)", \((?:p|i|d)[,)]', self.code)} | set(re.findall(r"\bx\.(X[A-Z]\w+)", self.code))
        self.assertEqual(len(functions), 17, functions)
        self.assertEqual({n for n in used | functions if "`%s`" % n not in self.page}, set())
        with open(os.path.join(HERE, "SECURITY.md"), encoding="utf-8") as f:
            page = f.read()
        self.assertEqual({n for n in re.findall(r"\bnvml[A-Z]\w+", self.code) if "`%s`" % n not in page}, set())

    def test_the_other_places(self):
        """The second socket of the X server, and the folder that someone chose for the files of programs."""
        self.assertIn('"\\0/tmp/.X11-unix/X"', self.code)
        self.assertIn("abstract socket", self.page)
        with open(os.path.join(HERE, "headroom.pyw"), encoding="utf-8") as f:
            self.assertIn('"XDG_DATA_HOME"', f.read())
        self.assertIn("`XDG_DATA_HOME`", self.page)
        for name in ("kdeglobals", "dconf/user", "gtk-3.0/settings.ini"):
            self.assertIn('/%s"' % name, self.code)
            self.assertIn("`%s`" % name, self.page)

    def test_what_is_asked_of_the_x_server(self):
        names = {14: "GetGeometry", 15: "QueryTree", 16: "InternAtom", 17: "GetAtomName", 20: "GetProperty", 40: "TranslateCoordinates", 98: "QueryExtension",
                 "res, 4": "QueryClientIds", "present, 3": "SelectInput", "randr, 42": "GetMonitors"}
        self.assertIn("`QueryVersion` of those three", self.page)               # what all extensions are asked first
        found = re.findall(r"\.(?:ask|tell)\((?:self\.(\w+, \d+)|(\d+))", self.code)
        self.assertEqual({a or int(b) for a, b in found}, set(names))
        for name in names.values():
            self.assertIn("`%s`" % name, self.page)
        self.assertEqual(set(re.findall(r'atom\(b"(\w+)"\)', self.code)), {"_NET_ACTIVE_WINDOW", "_NET_CLIENT_LIST"})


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
        r = self.run_it("from app import compare, desktop, games, ghelper, look, probe, report, rules, sampler, session, since, sticks, ui, vendors\n"
                        "print(sampler.winapi.__name__, 'app.winapi' in sys.modules, 'app.ink' in sys.modules, *[p for p, _ in ui.PAGES])")
        self.assertEqual((r.stdout.strip(), r.stderr), ("app.linux False False now programs reports hardware settings", ""))

    def test_the_command(self):
        go = "sys.argv = ['headroom.pyw'%s]\nrunpy.run_path(%r, run_name='__main__')" % ("%s", os.path.join(HERE, "headroom.pyw"))
        r = self.run_it(go % ", '--probe', '--json'")
        self.assertEqual(r.stderr, "")
        self.assertIn("linux", json.loads(r.stdout))
        r = self.run_it(go % ", '--check'")                     # not ready, and says so
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("only the window and the hardware report work so far", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        for more in ("", ", '--probe'"):
            r = self.run_it("os.geteuid = lambda: 0\n" + go % more)
            self.assertIn("needs no root rights", r.stderr)
            self.assertEqual((r.returncode, r.stdout), (1, ""))

    def test_how_it_is_started(self):
        """The command that it names is the one that was typed, wherever the download lies."""
        at = os.path.join(HERE, "headroom.pyw")         # not by runpy, which puts a name of its own in place of the command
        go = "sys.argv = [%%r, %%r]\nsys.frozen = %%r\nexec(compile(open(%r, encoding='utf-8').read(), %r, 'exec'), {'__name__': '__main__', '__file__': %r})" % (at, at, at)
        for argv0, frozen, want in (("./Headroom/headroom", True, "./Headroom/headroom"), ("headroom.pyw", False, "python3 headroom.pyw"), ("/opt/Headroom/headroom", True, "/opt/Headroom/headroom")):
            for flag, code in (("--check", 1), ("--help", 0), ("-h", 0)):
                with self.subTest(argv0, flag=flag):
                    r = self.run_it(go % (argv0, flag, frozen))
                    self.assertEqual(r.returncode, code, r.stderr)
                    said = r.stdout if code == 0 else r.stderr
                    self.assertIn(want + " --probe", said)
                    self.assertIn("only the window and the hardware report work so far", said)

    @unittest.skipIf(os.name == "nt", "the folder is another one on Windows")
    def test_where_the_reports_are_kept(self):
        """The rules for XDG_DATA_HOME say that one that isn't a whole path doesn't count."""
        go = "print(runpy.run_path(%r, run_name='headroom')['data_dir']('/tmp/Headroom'))" % os.path.join(HERE, "headroom.pyw")
        for chosen, want in (("/srv/mine", "/srv/mine/headroom"), ("mine", "/home/x/.local/share/headroom"), ("", "/home/x/.local/share/headroom")):
            r = self.run_it("os.environ.update(HOME='/home/x', XDG_DATA_HOME=%r)\n" % chosen + go)
            self.assertEqual((r.stdout.strip(), r.stderr), (want, ""))

    def test_without_a_desktop(self):
        """As in a text console or over SSH. Nothing is broken then, so there's nothing to report."""
        go = ("sys.argv = ['headroom.pyw']\nimport tkinter, types\nfrom app import desktop\ndesktop.OnlyOne.first = lambda self: True\n"
              "def App(*a, **k):\n    raise tkinter.TclError(%r)\n"
              "sys.modules['app.ui'] = types.SimpleNamespace(App=App)\nrunpy.run_path(%r, run_name='__main__')")
        for why in ("no display name and no $DISPLAY environment variable", "couldn't connect to display \":7\""):
            r = self.run_it(go % (why, os.path.join(HERE, "headroom.pyw")))
            self.assertEqual((r.returncode, r.stdout), (1, ""))
            self.assertIn("Headroom needs a desktop for its window", r.stderr)
            self.assertNotIn("has stopped", r.stderr)

    def test_without_tk(self):
        """Many Linux systems leave it out of Python. That must be said, not end in a list of errors."""
        go = "sys.argv = ['headroom.pyw']\nrunpy.run_path(%r, run_name='__main__')" % os.path.join(HERE, "headroom.pyw")
        r = self.run_it("sys.modules['tkinter'] = None\nfrom app import desktop\ndesktop.OnlyOne.first = lambda self: True\n" + go)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("in the package tk", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
