# Security

Headroom only reads. It runs as a normal user, never asks for admin rights, and never goes online. This page lists everything it uses on your PC, so you can check that for yourself.

Found a problem? Please [open an issue](https://github.com/Riley-Ward/headroom/issues/new/choose). If it's something others could misuse, leave the details out and say that you'd like to send them privately.

## What it doesn't do

- Ask for admin rights.
- Open, read or change other programs. It never calls `OpenProcess`, `ReadProcessMemory`, `WriteProcessMemory` or `VirtualQueryEx` on them.
- Inject code, hook anything, edit game files or draw an overlay.
- Install a driver, a scheduled task or anything that starts with Windows.
- Change settings in Windows, the graphics driver, your power plan or G-Helper.
- Use the network. Reports and comparisons are single files that load nothing from the internet.
- Collect anything about you. The hardware report is only made when you open **Settings > Share your hardware info** or run `--probe`. It leaves out usernames, file paths, serial numbers, programs and games. The window shows all of it, and it only leaves your PC if you post it yourself.

## Libraries and functions

Everything that isn't part of Python is loaded from Windows' own `System32` folder. A file with the same name next to Headroom is never used instead.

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
| `user32.dll` | `GetForegroundWindow`, `GetWindowThreadProcessId`, `MonitorFromWindow`, `GetMonitorInfoW`, `GetWindowRect` | Find the active window/PID and whether it fills its monitor. |
| `user32.dll` | `EnumDisplaySettingsW`, `EnumDisplayDevicesW` | Read primary display name, resolution, current Hz, and max Hz. |
| `gdi32.dll` | `D3DKMTOpenAdapterFromGdiDisplayName`, `D3DKMTCloseAdapter`, `D3DKMTQueryStatistics` (type `7`) | Estimate frames reaching the active display via Windows' undocumented `VidPnSource` counter. |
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

These libraries come with your graphics driver. Headroom doesn't include them.

### `app/ink.py`

| Library | Functions | Why |
|---|---|---|
| `gdiplus.dll` | `GdiplusStartup`, `GdipCreateBitmapFromScan0`, `GdipGetImageGraphicsContext`, `GdipSetSmoothingMode`, `GdipSetPixelOffsetMode`, `GdipGraphicsClear`, `GdipCreatePen1`, `GdipSetPenLineJoin`, `GdipSetPenDashArray`, `GdipDrawLines`, `GdipDeletePen`, `GdipDeleteGraphics`, `GdipDisposeImage` | Draw smooth chart lines into an in-memory bitmap for Headroom's own window. |

### `app/ui.py`

| Library | Functions | Why |
|---|---|---|
| `user32.dll` | `SetProcessDpiAwarenessContext`, `GetDpiForWindow`, `GetSystemMetrics` | Per-monitor DPI scaling and keeping restored window bounds on screen. |
| `shell32.dll` | `SetCurrentProcessExplicitAppUserModelID` | Set the taskbar AppUserModelID (`Headroom`). |
| `dwmapi.dll` | `DwmSetWindowAttribute` (attributes `20`, `35`, `36`) | Match the window title bar to the light/dark theme. |

### `headroom.pyw`

| Library | Functions | Why |
|---|---|---|
| `kernel32.dll` | `CreateMutexW` | Single-instance lock (`Headroom-one-window`). |
| `user32.dll` | `SetProcessDpiAwarenessContext`, `FindWindowW`, `IsIconic`, `ShowWindow`, `SetForegroundWindow`, `MessageBoxW` | DPI-aware CLI checks, focusing an already-open window on second launch, or showing a startup error if `pythonw.exe` hides it. |

The tests also call `CreateDesktopW` and `SetThreadDesktop`, to keep their windows on a hidden desktop. The app itself never does.

## Registry keys

All of these are only read.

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
- **Written:**
  - `config.json`, `error.log`, `sessions\*` and `comparisons\*` in the `data` folder next to the program. If that can't be written to, or the program was started from a temporary folder, they go in `%LOCALAPPDATA%\Headroom\data`.
  - `.write_test`, which is made and deleted each time the window opens, to see whether the folder can be written to.
  - The file you name yourself with `--probe <file>`.
- **Only when you click:**
  - A report, comparison or folder is opened with `os.startfile`.
  - **Report a bug or suggest something** and **Open the form** open a GitHub page in your browser, also with `os.startfile`. The links are always the same and say nothing about your PC.
  - The clipboard is written by **Copy path** and **Copy the report**.

## Anti-cheat and the Windows warning

Headroom asks Windows and the graphics driver for its readings, not the game. No anti-cheat maker has approved it, though. The [README](README.md#anti-cheat) says what has been tried.

The download isn't code-signed yet, so Windows may warn you or block it. The README says [what to do then](README.md#if-windows-warns-you).

## Code signing policy

Releases aren't signed yet. This is how they're made:

- GitHub Actions builds each one from the tagged source, following [these steps](.github/workflows/ci.yml). Nobody uploads a build from their own PC.
- [Riley Ward](https://github.com/Riley-Ward) maintains the code, reviews changes from other people, and approves every release.
- Headroom doesn't send any information to other computers.

## Checking a download

The notes of each release list the zip's SHA-256, a fingerprint that changes if the file does. To compare it, run this in the folder with the zip:

```powershell
Get-FileHash Headroom-windows-x64.zip
```

Only trust downloads from [the releases page](https://github.com/Riley-Ward/headroom/releases). If you find Headroom anywhere else, it isn't from here.
