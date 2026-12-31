# Security

Since Headroom is an executable program from the internet, I think it's only fair that you're able to see exactly what it does. This page lists everything that it uses on your PC, all of which can be checked against the code. In short, Headroom only reads information, runs with normal user permissions, and never asks for admin rights or goes online.

If you find a security problem, please report it through [this private form](https://github.com/Riley-Ward/headroom/security/advisories/new) rather than as a public issue, so that it can be fixed before other people are able to misuse it.

## What it doesn't do

Headroom does not:

- Ask for admin rights.
- Open, read, or change other programs. It never calls `OpenProcess`, `ReadProcessMemory`, `WriteProcessMemory`, or `VirtualQueryEx` on them.
- Inject code, hook anything, edit game files, or draw an overlay.
- Install a driver, a scheduled task, or anything that starts with Windows.
- Change settings in Windows, the graphics driver, your power plan, or G-Helper.
- Use the network. Reports and comparisons are single files that load nothing from the internet.
- Collect anything about you. The hardware report is only made when you open the **Hardware** page or run `--probe`, and it leaves out usernames, file paths, serial numbers, programs, and games. The laptop's model and the names of its power sensors are included exactly as the manufacturer wrote them. The window shows you all of it, and it only leaves your PC if you choose to post it yourself. The reports of your games are different: they name other programs that were running at the time, as well as your G-Helper modes, since either of those can be what slowed the game down. They stay on your PC too, but look through one before you share it, and keep the raw data next to it (`.jsonl.gz` and `.json`) to yourself, as it lists more programs than the report does.

## Libraries and functions

This section is fairly long, as it's meant to be a complete list. The tables are sorted by file, so any of the names in them can be searched for in the code.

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
  - `config.json`, `error.log`, `sessions\*` and `comparisons\*` in the `data` folder next to the program. If that can't be written to, or the program was started from a temporary folder, they go in `%LOCALAPPDATA%\Headroom\data`. The same goes for a copy that was installed with winget, since winget deletes the program's entire folder (including anything saved in it) whenever it upgrades or removes a program like this one. While `config.json` or an older report is being replaced, the new version is briefly saved next to it with `.new` added to its name.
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

## Anti-cheat and the Windows warning

Headroom gets its readings from Windows and the graphics driver, and never from the game itself. That being said, there is no official approval from any anti-cheat, and Overwatch is the only game with anti-cheat that I've used it with. The [README](README.md#anti-cheat) goes into more detail on this.

The download also isn't code-signed yet, so Windows may warn you about it or block it. If that happens, the README explains [what you can do](README.md#if-windows-warns-you).

## Code signing policy

Though releases aren't signed yet, this is how each of them is made:

- GitHub Actions builds the release from the tagged source, following [these steps](.github/workflows/ci.yml). Nobody (including me) uploads a build from their own PC.
- I ([Riley Ward](https://github.com/Riley-Ward)) maintain the code, review any changes from other people, and approve every release.
- PyInstaller (which packages it) and the steps from GitHub are pinned to exact versions, so an update to one of them can't change the download without me noticing. Python itself is the newest version of 3.13, in order to get its security fixes.
- Headroom doesn't send any information to other computers.

Since you don't need Python to run the download, the parts of it that Headroom uses are included. Python's own modules for network connections and encryption (such as `_socket` and OpenSSL) are left out, as Headroom never uses them.

## Checking a download

Each release lists the SHA-256 of its zip, which is essentially a fingerprint that changes if anything in the file does. To check that your copy matches it, run this in the folder you downloaded the zip to:

```powershell
Get-FileHash Headroom-windows-x64.zip
```

The [releases page](https://github.com/Riley-Ward/headroom/releases) is the only place where I publish Headroom, so if you find it anywhere else, it didn't come from me.
