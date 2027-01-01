# Headroom system design

## 1. Black box

Headroom is a local desktop app for Windows, with an early version for Linux, that helps a player answer what is limiting their game performance. It reads system telemetry, shows a live diagnosis, and saves a report the player can open later.

```mermaid
flowchart LR
    PLAYER["Player"] -->|"Starts Headroom and can identify the game"| HEADROOM["Headroom"]
    SYSTEM["Windows or Linux, and GPU drivers"] -->|"System load, frame counts, power and temperatures"| HEADROOM
    GHELPER["G-Helper, when running (Windows only)"] -->|"Power mode and settings"| HEADROOM
    HEADROOM -->|"Live findings and suggested changes"| PLAYER
    HEADROOM -->|"Reports and recorded samples"| DISK["Local files"]
    DISK -->|"Open report"| BROWSER["Browser"]
```

The operating system provides information about the game's process and window (on Linux, the window part comes from the X server). Headroom reads settings and leaves any tuning changes to the player. Reports are self-contained HTML files. [README](../README.md) · [System access inventory](../SECURITY.md)

## 2. Inside the app

```mermaid
flowchart TD
    START["headroom.pyw"] -->|"Starts desktop app"| UI["ui.py · Tkinter window"]
    UI -->|"Starts sampler thread"| LOOP["sampler.py · Loop and Sampler"]
    SOURCES["Windows or Linux, GPU drivers, memory layout, running G-Helper"] -->|"Readings and settings"| LOOP
    LOOP -->|"Window, process and GPU activity"| FINDER["games.py or steam.py · Finder"]
    FINDER -->|"Detected game, if any"| LOOP
    LOOP -->|"Sample and hardware facts through App._sink"| TRACKER["session.py · Tracker"]
    TRACKER -->|"Recent samples and session baseline"| RULES["rules.py · Checks and diagnosis"]
    RULES -->|"Findings, confidence and advice"| TRACKER
    TRACKER -->|"Latest view"| UI
    TRACKER -->|"Session ends"| FINISH["session.py · finish"]
    FINISH -->|"Summary, samples and prior-session context"| REPORT["report.py · HTML rendering"]
    FINISH -->|"Writes rendered HTML, summary and samples"| FILES["Local session files"]
    FILES -->|"Saved sessions"| UI
```

- **Sampling.** `Sampler.read()` combines system counters, optional vendor telemetry, and the detected game into a sample about once a second. `facts()` supplies hardware and settings context such as display refresh rate. On Windows, the FPS estimate comes from display counters when the foreground game fills its monitor. On Linux, it comes from the frames that the X server reports for the foreground window. [sampler.py](../app/sampler.py) · [games.py](../app/games.py)
- **Windows and Linux.** `pc.py` picks the system readings: `winapi.py` on Windows, `linux.py` on Linux. Both offer the same functions and units, so the rest of the app can use either one. On Linux, `screens.py` counts frames, `steam.py` finds the game (one from Steam, or one the player has chosen), `rules_linux.py` replaces the wording that only fits Windows, and `desktop.py` covers what the window needs. `nvml.py` reads NVIDIA cards on both systems. AMD and Intel graphics are only read on Windows so far. [pc.py](../app/pc.py) · [winapi.py](../app/winapi.py) · [linux.py](../app/linux.py) · [screens.py](../app/screens.py) · [steam.py](../app/steam.py) · [rules_linux.py](../app/rules_linux.py) · [desktop.py](../app/desktop.py) · [nvml.py](../app/nvml.py)
- **Diagnosis.** `Tracker` keeps recent samples and a baseline for the current game. The rules look for patterns such as a saturated game thread while the GPU has capacity. They return a primary diagnosis with confidence, plus any contributing factors and advice. The rules operate on samples and facts, which makes them testable with synthetic readings. [session.py](../app/session.py) · [rules.py](../app/rules.py) · [test_rules.py](../tests/test_rules.py)
- **Presentation.** The sampling thread updates `Tracker.view` through `App._sink()`. The Tkinter event loop reads that snapshot to refresh the window while sampling continues in the background. `--check` and `--watch` (Windows only so far) reuse the sampling and diagnosis code for terminal output. `--probe` produces a hardware snapshot. [ui.py](../app/ui.py) · [headroom.pyw](../headroom.pyw) · [probe.py](../app/probe.py)

## 3. One game session

```mermaid
flowchart TD
    PRE["No game · run pre-game checks"] -->|"Game detected"| STARTING["Start session · collect readings"]
    STARTING -->|"Warm-up passes"| PLAY["Foreground play · update the diagnosis"]
    PLAY -->|"Player switches away"| AWAY["Game still open · keep last active diagnosis visible"]
    STARTING -->|"Player switches away"| AWAY
    AWAY -->|"Player returns after warm-up"| PLAY
    AWAY -->|"Player returns during warm-up"| STARTING
    STARTING -->|"Session ends"| FINISH["Finalize session"]
    PLAY -->|"Session ends"| FINISH
    AWAY -->|"Session ends"| FINISH
    FINISH --> KEEP{"Keep this recording?"}
    KEEP -->|"At least 60 seconds and not discarded"| SAVE["Save HTML report, summary and compressed samples"]
    KEEP -->|"Too short or discarded"| DROP["Remove temporary recording"]
    SAVE -->|"Continue monitoring"| PRE
    DROP -->|"Continue monitoring"| PRE
```

During warm-up, most diagnoses wait for roughly 30 seconds of readings, including time spent in another window. Away from the game, Headroom keeps the last active result visible when one is available. During recording, the desktop app appends readings to a line-delimited JSON file. On startup it tries to finalize recordings left unfinished by a previous run. [session.py](../app/session.py) · [rules.py](../app/rules.py) · [ui.py](../app/ui.py)

## 4. What stays on disk

```text
data/
├── config.json                  App preferences and game detection overrides
├── error.log                    Diagnostic details if something goes wrong
├── sessions/
│   ├── <session>.jsonl          In-progress recording
│   ├── <session>.jsonl.gz       Compressed samples for a completed session
│   ├── <session>.json          Session summary for listing and comparison
│   └── <session>.html          Browser-ready report
└── comparisons/
    └── compare_<timestamp>_<game>.html   Side-by-side report created on request
```

The launcher usually chooses `data/` beside the app. It uses `%LOCALAPPDATA%\Headroom\data` when the app folder is unwritable or considered temporary, including a WinGet install. On Linux, that second place is `headroom` in `$XDG_DATA_HOME`, which is usually `~/.local/share/headroom`. `since.py` supplies the comparison with the most recent earlier session of the same game that has at least five minutes of frame rates. The current session needs that as well. `compare.py` renders two sessions the player selects. [headroom.pyw](../headroom.pyw) · [session.py](../app/session.py) · [since.py](../app/since.py) · [compare.py](../app/compare.py)
