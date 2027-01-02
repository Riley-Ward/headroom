# Security

Since Headroom is an executable program from the internet, I think it's only fair that you're able to see exactly what it does. This page lists everything that it uses on your PC, all of which can be checked against the code. In short, Headroom only reads information, runs with normal user permissions, and never asks for admin rights or goes online.

If you find a security problem, please report it through [this private form](https://github.com/Riley-Ward/headroom/security/advisories/new) rather than as a public issue, so that it can be fixed before other people are able to misuse it.

## What it doesn't do

Headroom does not:

- Ask for admin rights.
- Open, read, or change other programs. It never calls `OpenProcess`, `ReadProcessMemory`, `WriteProcessMemory`, or `VirtualQueryEx` on them, nor `ptrace` or `process_vm_readv` on Linux.
- Inject code, hook anything, edit game files, or draw an overlay.
- Install a driver, a scheduled task, or anything that starts with Windows or Linux.
- Change settings in Windows or Linux, the graphics driver, your power plan, or G-Helper.
- Use the network. Reports and comparisons are single files that load nothing from the internet.
- Collect anything about you. The hardware report is only made when you open the **Hardware** page or run `--probe`, and it leaves out usernames, file paths, serial numbers, programs, and games. The laptop's model and the names of its power sensors are included exactly as the manufacturer wrote them. The window shows you all of it, and it only leaves your PC if you choose to post it yourself. The reports of your games are different: they name other programs that were running at the time, as well as your G-Helper modes, since either of those can be what slowed the game down. They stay on your PC too, but look through one before you share it, and keep the raw data next to it (`.jsonl.gz` and `.json`) to yourself, as it lists more programs than the report does.

## Libraries and functions

This section is fairly long, as it's meant to be a complete list. It's about Windows, whereas Linux has [its own section](#the-linux-version). The tables are sorted by file, so any of the names in them can be searched for in the code.

Apart from Python itself, every library is loaded from Windows' own `System32` folder. This means that if a file with the same name is placed next to Headroom (whether by accident or on purpose), it will be ignored. The same goes for the scripts of the window itself (Tcl and Tk), which are only loaded from Headroom's own folder.

### `app/winapi.py`

| Library | Functions | Why |
|---|---|---|
| `ntdll.dll` | `NtQuerySystemInformation` (classes `5`, `88`) | Process/thread CPU, memory, I/O totals, and exe paths from system tables instead of opening handles on processes. |
| `kernel32.dll` | `GetSystemTimes` | Overall CPU usage. |
| `kernel32.dll` | `QueryDosDeviceW`, `GetDriveTypeW` | Turn NT device paths into drive letters and find fixed drives. |
| `kernel32.dll` | `GetSystemPowerStatus` | AC vs battery, battery percent, Energy saver flag. |
| `kernel32.dll` | `GlobalMemoryStatusEx` | RAM and commit charge usage. |
| `kernel32.dll` | `CreateFileW` (read-only `0x80000000`, share mode `7`), `ReadFile`, `CloseHandle` | Read G-Helper's `config.json` without blocking G-Helper from saving over it. |
| `kernel32.dll` | `LocalFree` | Free the buffer returned by `PowerGetActiveScheme`. |
| `kernel32.dll` | `GetCurrentProcess`, `SetPriorityClass` | Set Headroom's own priority to below normal (`0x4000`). |
| `user32.dll` | `GetForegroundWindow`, `GetWindowThreadProcessId`, `MonitorFromWindow`, `GetMonitorInfoW`, `GetWindowRect`, `EnumWindows`, `IsWindowVisible`, `IsHungAppWindow` | Find the active window/PID and whether it fills its monitor, and notice when a game has closed its window. |
| `user32.dll` | `EnumDisplaySettingsW`, `EnumDisplayDevicesW` | Go through the displays to find the main one, and read its name, graphics chip, resolution, current Hz, and max Hz. |
| `gdi32.dll` | `D3DKMTOpenAdapterFromGdiDisplayName`, `D3DKMTCloseAdapter`, `D3DKMTQueryStatistics` (type `7`) | Estimate frames reaching the active display via Windows' undocumented `VidPnSource` counter, and see which graphics chip that display is wired to. |
| `pdh.dll` | `PdhOpenQueryW`, `PdhAddEnglishCounterW`, `PdhCollectQueryData`, `PdhGetFormattedCounterArrayW`, `PdhCloseQuery` | Performance counters (GPU engines/memory, Energy Meter, ACPI thermal zones, CPU frequency/flags/DPC, disk stats, memory pages/sec). |
| `powrprof.dll` | `CallNtPowerInformation` (level `5`) | Battery charge/discharge rate in watts. |
| `powrprof.dll` | `PowerGetEffectiveOverlayScheme`, `PowerGetActiveScheme`, `PowerReadACValueIndex`, `PowerReadDCValueIndex` | Read active Windows power mode and CPU boost setting. |
| `dxgi.dll` | `CreateDXGIFactory1` (COM `EnumAdapters1`, `GetDesc1`, `Release`) | List display adapters, vendor IDs, LUIDs, and dedicated VRAM. |
| `nvml.dll` (optional) | `nvmlInit_v2`, `nvmlShutdown`, `nvmlDeviceGetHandleByIndex_v2`, `nvmlDeviceGetName`, `nvmlDeviceGetPowerManagementLimitConstraints`, `nvmlDeviceGetPowerManagementDefaultLimit`, `nvmlDeviceGetMaxClockInfo`, `nvmlSystemGetDriverVersion`, `nvmlDeviceGetFieldValues` (IDs `74`, `269`, `270`, `271`), `nvmlDeviceGetUtilizationRates`, `nvmlDeviceGetMemoryInfo`, `nvmlDeviceGetCurrentClocksEventReasons` / `nvmlDeviceGetCurrentClocksThrottleReasons`, `nvmlDeviceGetPowerUsage`, `nvmlDeviceGetEnforcedPowerLimit`, `nvmlDeviceGetTemperature`, `nvmlDeviceGetTemperatureThreshold`, `nvmlDeviceGetClockInfo` | Read NVIDIA GPU metrics and throttle counters when present. On battery, a card that no program is drawing on isn't asked, so that it can sleep. |

### `app/vendors.py` (optional, non-NVIDIA GPUs)

| Library | Functions | Why |
|---|---|---|
| `ControlLib.dll` (Intel IGCL, optional) | `ctlInit`, `ctlClose`, `ctlEnumerateDevices`, `ctlGetDeviceProperties`, `ctlPowerTelemetryGet`, `ctlEnumFrequencyDomains`, `ctlFrequencyGetProperties`, `ctlFrequencyGetState`, `ctlEnumTemperatureSensors`, `ctlTemperatureGetProperties`, `ctlEnumPowerDomains`, `ctlPowerGetProperties`, `ctlPowerGetLimits` | Read Intel GPU load, energy-derived power, clock, throttle flags, and (where exposed) temperature/power limits. Never calls `*Set*` or tuning APIs. |
| `amdadlx64.dll` (AMD ADLX, optional) | `ADLXQueryFullVersion`, `ADLXInitialize`, `ADLXTerminate`, and read-only pure-C vtable methods on `IADLXSystem`, `IADLXGPUList`, `IADLXGPU`, `IADLXPerformanceMonitoringServices`, `IADLXGPUMetricsSupport`, and `IADLXGPUMetrics` | Read AMD GPU load, power (TBP/GPU), edge/hotspot temp, clock, and VRAM. Never opens tuning/set services. |

Both of these libraries come with your graphics driver, and neither is included with Headroom.

### `app/sticks.py`

| Library | Functions | Why |
|---|---|---|
| `kernel32.dll` | `GetSystemFirmwareTable` (`RSMB`) | See whether only one memory slot is in use, along with the size, type, and speed of the memory. |

Windows can only hand over this list as a whole, and it can also contain serial numbers, so Headroom skips those, and doesn't save or show any part of the list other than the memory's size, type, speed, width, and slots.

### `app/ink.py`

| Library | Functions | Why |
|---|---|---|
| `gdiplus.dll` | `GdiplusStartup`, `GdipCreateBitmapFromScan0`, `GdipGetImageGraphicsContext`, `GdipSetSmoothingMode`, `GdipSetPixelOffsetMode`, `GdipGraphicsClear`, `GdipCreatePen1`, `GdipSetPenLineJoin`, `GdipSetPenDashArray`, `GdipDrawLines`, `GdipDeletePen`, `GdipDeleteGraphics`, `GdipDisposeImage` | Draw smooth chart lines into an in-memory bitmap for Headroom's window. |

### `app/ui.py`

| Library | Functions | Why |
|---|---|---|
| `user32.dll` | `SetProcessDpiAwarenessContext`, `GetDpiForWindow`, `GetSystemMetrics` | Per-monitor DPI scaling and keeping restored window bounds on screen. |
| `shell32.dll` | `SetCurrentProcessExplicitAppUserModelID` | Set the taskbar AppUserModelID (`Headroom`). |
| `dwmapi.dll` | `DwmSetWindowAttribute` (attributes `19`, `20`, `35`, `36`) | Match the window title bar to the light/dark theme. |

### `headroom.pyw`

| Library | Functions | Why |
|---|---|---|
| `kernel32.dll` | `CreateMutexW` | Single-instance lock (`Headroom-one-window`). |
| `user32.dll` | `SetProcessDpiAwarenessContext`, `FindWindowW`, `IsIconic`, `ShowWindow`, `SetForegroundWindow`, `MessageBoxW` | DPI-aware CLI checks, focusing an already-open window on second launch, or showing a startup error if `pythonw.exe` hides it. |

The tests also call `CreateDesktopW` and `SetThreadDesktop`, to keep their windows on a hidden desktop. The app itself never does.

## Registry keys

Headroom only reads these, and never changes them.

- `HKLM\SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios\HypervisorEnforcedCodeIntegrity` (`Enabled`)
- `HKCU\Software\Microsoft\Windows\CurrentVersion\GameDVR` (`HistoricalCaptureEnabled`)
- `HKLM\HARDWARE\DESCRIPTION\System\CentralProcessor\0` (`ProcessorNameString`)
- `HKLM\HARDWARE\DESCRIPTION\System\BIOS` (`SystemManufacturer`, `SystemProductName`, `SystemFamily`), for the laptop's model in the hardware report
- `HKCU\System\GameConfigStore\Children\*` (`MatchedExeFullPath`)
- `HKLM` (64-bit and 32-bit views) and `HKCU` `SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*` (`Publisher`, `DisplayName`, `InstallLocation`)
- `HKCU\Software\Valve\Steam` (`SteamPath`)
- `HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize` (`AppsUseLightTheme`)

## Files

- **Read, besides its own `data` folder:**
  - `<SteamPath>\steamapps\libraryfolders.vdf`
  - `%PROGRAMDATA%\Epic\EpicGamesLauncher\Data\Manifests\*.item`
  - G-Helper `config.json` (next to `GHelper.exe` if present, otherwise `%APPDATA%\GHelper\config.json`), via `winapi.read_shared`.
  - `report.html` and `headroom.ico`, which come with Headroom.
- **Also looked up:** where Windows keeps its program and temporary folders (`%ProgramFiles%`, `%ProgramFiles(x86)%`, `%LOCALAPPDATA%`, `%TEMP%`, and `%TMP%`). This is how Headroom recognizes games by their folder, and how it can tell that it was started from a temporary one. It also looks at the name of the folder that its own folder is in, as well as whether winget's list of installed files (`RileyWard.Headroom_Microsoft.Winget.Source_8wekyb3d8bbwe.db`) is in there, in order to tell whether winget installed it.
- **Written:**
  - `config.json`, `error.log`, `sessions\*` and `comparisons\*` in the `data` folder next to the program. If that can't be written to, or the program was started from a temporary folder, they go in `%LOCALAPPDATA%\Headroom\data`. The same goes for a copy that was installed with winget, since winget deletes the program's entire folder (including anything saved in it) whenever it upgrades or removes a program like this one. While `config.json` or an older report is being replaced, the new version is briefly saved next to it with `.new` added to its name, and a new comparison has that ending too until it's complete.
  - `.write_test`, which is made and deleted each time the window opens, to see whether the folder can be written to.
  - The file you name yourself with `--probe <file>`.
- **Deleted (only files that Headroom made itself):**
  - The record of a game that lasted less than a minute, or that you said wasn't a game.
  - The raw `.jsonl` record of a game, once it has been turned into a report and a compressed copy.
  - Any `.new` file that couldn't be finished.
  - Reports that you delete on the **Reports** page.
- **Only when you click:**
  - A report, comparison or folder is opened with `os.startfile`.
  - **See if there's a newer version**, **Report a bug or suggest something**, and **Open the form** open a GitHub page in your browser, also with `os.startfile`. The links are always the same and say nothing about your PC.
  - The clipboard is written by **Copy path** and **Copy the report**.

## The Linux version

The Linux version follows the same rules as the one for Windows: it only reads information, and it never asks for `root`. Anything that only an administrator is allowed to read simply stays blank. What it uses is different though, so it has a list of its own here.

### Libraries

| File | Library | Functions | Why |
|---|---|---|---|
| `app/nvml.py` | `libnvidia-ml.so.1` (optional) | The same `nvml` functions as [on Windows](#appwinapipy) | Read NVIDIA GPU metrics. A card that is asleep isn't asked, and one that has nothing to do is left alone so that it can fall asleep. |
| `app/desktop.py` | `libX11.so.6` | `XOpenDisplay`, `XResourceManagerString`, `XCloseDisplay` | See how large the desktop wants text to be. |
| `app/desktop.py` | `libcairo.so.2` (optional) | `cairo_image_surface_create_for_data`, `cairo_surface_status`, `cairo_surface_flush`, `cairo_surface_destroy`, `cairo_create`, `cairo_destroy`, `cairo_set_source_rgb`, `cairo_paint`, `cairo_set_line_width`, `cairo_set_line_join`, `cairo_set_dash`, `cairo_move_to`, `cairo_line_to`, `cairo_stroke` | Draw smooth chart lines into an in-memory picture for Headroom's window. |

All three are the system's own. The download only includes what a desktop might not have: Python, Tcl and Tk (which draw the window), and the `libXft`, `libXss`, and `libffi` libraries that those need.

### Connections

Programs on Linux talk to the screen through local sockets (files that lead to another program on the same PC), and Headroom does this as well. It doesn't open any other kind of connection, so nothing goes to another computer. Both of these are in `app/screens.py`:

- The X server (`/tmp/.X11-unix/X*`, or the abstract socket of the same name if that one doesn't answer, with the key for this PC in `~/.Xauthority` or wherever `XAUTHORITY` says it is) is asked which window is in front, which program each window belongs to, how large the one in front is and which screen it's on, and when it shows a new frame. Headroom doesn't ask for the titles or contents of windows, nor for what you type in them. The requests are `QueryExtension`, `InternAtom`, `GetAtomName`, `GetProperty` (only `_NET_ACTIVE_WINDOW` and `_NET_CLIENT_LIST`), `GetGeometry`, `QueryTree`, and `TranslateCoordinates`, along with `QueryClientIds` (X-Resource), `SelectInput` (Present), and `GetMonitors` (RANDR), as well as `QueryVersion` of those three.
- The Wayland desktop (the socket that `WAYLAND_DISPLAY` names) is asked for the name, resolution, and refresh rate of each screen (`wl_output`), and for nothing else.

The window itself is also drawn through the X server, as is the case with any program that uses Tk.

### Files that it reads

In this table, a `*` stands for any name or number.

| Folder | Files | Why |
|---|---|---|
| `/proc/` | `stat`, `meminfo`, `vmstat`, `diskstats`, `cpuinfo` | Load of the processor, memory, and drives, as well as the processor's name. |
| `/proc/*/` | `stat`, `statm` | Name, processor time, and memory of each running program. |
| `/proc/*/task/*/` | `stat` | Processor time of each thread, which is only read for the game. |
| `/proc/*/` | `cmdline` | Only read for `reaper`, the small program that Steam starts each game with, because it contains the game's number. |
| `/sys/devices/system/cpu/cpufreq/` | `policy*/scaling_cur_freq`, `policy*/scaling_max_freq`, `policy*/cpuinfo_max_freq`, `policy*/base_frequency`, `policy*/boost`, `boost`, `policy0/scaling_driver`, `policy0/scaling_governor`, `policy0/energy_performance_preference` | Clock speeds, and whether CPU boost is on. |
| `/sys/devices/system/cpu/` | `intel_pstate/no_turbo`, `intel_pstate/max_perf_pct`, `cpu*/acpi_cppc/nominal_freq`, `cpu*/thermal_throttle/*` | The same for other processors, and whether heat has slowed them down. |
| `/sys/class/hwmon/hwmon*/` | `name`, `temp*_label`, `temp*_input` | Temperature of the processor. |
| `/sys/class/powercap/intel-rapl:*/` | `name`, `energy_uj`, `constraint_*_name`, `constraint_*_power_limit_uw` | Power usage of the processor (if users are allowed to read it) and its limits. |
| `/sys/class/power_supply/*/` | `type`, `scope`, `status`, `online`, `capacity`, `voltage_now`, `current_now`, `power_now` | Charger and battery. |
| `/sys/class/drm/` | `card*-*/status`, `card*-*/enabled`, `card*-*/modes`, `card*-*/edid`, `card*/device/uevent` | Which screens are connected, which graphics chip they're wired to, and which refresh rates they can do. A screen's `edid` can contain its serial number, which Headroom skips. |
| `/sys/bus/pci/devices/*/` | `class`, `vendor`, `device`, `mem_info_vram_total`, `power/runtime_status`, `power/control`, `drm/card*/card*-*/status` | Which graphics chips there are, and whether they're asleep. |
| `/sys/block/*/` | `device` | Tell real drives from virtual ones (it's only checked whether this exists). |
| `/sys/class/dmi/id/` | `sys_vendor`, `product_name`, `product_version`, `product_family` | The laptop's model. |
| `/sys/firmware/acpi/` | `platform_profile`, `platform_profile_choices` | The laptop's power mode. |
| `/sys/class/firmware-attributes/*/attributes/*/` | `current_value`, `min_value`, `max_value` | Power and temperature limits that Lenovo and ASUS laptops offer, for the hardware report. |
| `/sys/module/nvidia/` | `version` | Version of NVIDIA's driver. |
| `/usr/lib/systemd/system/` | `nvidia-powerd.service` | Whether the system has a service for NVIDIA's Dynamic Boost. |
| `/etc/systemd/system/` | `nvidia-powerd.service` | The same, if someone has set it up by hand. |
| `/run/udev/data/` | `+pci:*`, `+dmi:id` | Names of the graphics chips, and the memory sticks. The second one also contains serial numbers, which Headroom skips as it does on Windows. |
| `/etc/` | `os-release` | Name of the distribution. |

Besides these, it reads the following in your home folder:

- `steamapps/libraryfolders.vdf` and `steamapps/appmanifest_*.acf` in Steam's folder (`~/.local/share/Steam`, `~/.steam/steam`, `~/.var/app/com.valvesoftware.Steam/.local/share/Steam`, or `~/snap/steam/common/.local/share/Steam`) and in the library folders that are named there, for the name of the game.
- `kdeglobals` and `gtk-3.0/settings.ini` in `~/.config` (and `kdeglobals` in `/etc/xdg` if you haven't changed anything), for whether your desktop is dark or light. GNOME and Cinnamon keep this in `dconf/user` instead, which is a single file with all of their settings, and Headroom only looks up that one (`color-scheme` or `gtk-theme`).

The system's own libraries read a few other files by themselves, such as the fonts.

### Files that it writes

These are the same [as on Windows](#files), except that the second place for the `data` folder is `~/.local/share/headroom` (or `headroom` in the folder that `XDG_DATA_HOME` names, if you've set that). There's also an empty file named `.headroom-one-window` in the folder that `XDG_RUNTIME_DIR` names (or in your home folder if there is none), which keeps a second window from opening.

When you click on a report, folder, or link, Headroom starts `xdg-open`, which then opens it with the program that you've chosen for it. This is the only other program that Headroom ever starts.

## Anti-cheat and the Windows warning

Headroom gets its readings from Windows and the graphics driver, and never from the game itself. That being said, there is no official approval from any anti-cheat, and Overwatch is the only game with anti-cheat that I've used it with. The [README](README.md#anti-cheat) goes into more detail on this.

The download also isn't code-signed yet, so Windows may warn you about it or block it. If that happens, the README explains [what you can do](README.md#if-windows-warns-you).

## Code signing policy

Though releases aren't signed yet, this is how each of them is made:

- GitHub Actions builds the release from the tagged source, following [these steps](.github/workflows/ci.yml). Nobody (including me) uploads a build from their own PC.
- I ([Riley Ward](https://github.com/Riley-Ward)) maintain the code, review any changes from other people, and approve every release.
- PyInstaller (which packages it) and the steps from GitHub are pinned to exact versions, so an update to one of them can't change the download without me noticing. Python itself is the newest version of 3.13, in order to get its security fixes.
- Headroom doesn't send any information to other computers.

Since you don't need Python to run the download, the parts of it that Headroom uses are included. Python's own modules for network connections and encryption (such as `_socket` and OpenSSL) are left out, as Headroom never uses them. The one exception is `_socket` in the Linux version, which has to be there because it's also how a program talks to the screen.

## Checking a download

Each release lists the SHA-256 of its files, which is essentially a fingerprint that changes if anything in the file does. To check that your copy matches it, run this in the folder you downloaded it to:

```powershell
Get-FileHash Headroom-windows-x64.zip
```

On Linux, the command is this one:

```bash
sha256sum Headroom-linux-x64.tar.gz
```

The [releases page](https://github.com/Riley-Ward/headroom/releases) and winget (as `RileyWard.Headroom`) are the only places where I publish Headroom, so if you find it anywhere else, it didn't come from me.
