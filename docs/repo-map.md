# Headroom repository map

Start with [README.md](../README.md) for the user workflow, [headroom.pyw](../headroom.pyw) for startup and command-line modes, and [app/rules.py](../app/rules.py) for how Headroom decides what is limiting performance.

The [system design guide](system-design.md) starts with a black-box diagram and works inward to the sampling loop, session tracker, and report files.

## File tree

```text
headroom/
├── headroom.pyw                  Desktop and command-line entry point
├── headroom.ico                  Windows app icon
├── AGENTS.md                     Points agents to this map
├── README.md                     Installation, usage, and supported hardware
├── SECURITY.md                   System access and release verification
├── LICENSE                       MIT license
├── .gitignore
├── app/                          Application code
│   ├── __init__.py               Version and project metadata
│   ├── ui.py                     Desktop window and pages
│   ├── ink.py                    Smooth chart rendering
│   ├── look.py                   Colors and themes
│   ├── sampler.py                Collects a system sample about once a second
│   ├── games.py                  Identifies the game process
│   ├── winapi.py                 Windows and NVIDIA telemetry
│   ├── vendors.py                Intel and AMD GPU telemetry
│   ├── sticks.py                 Installed memory module layout
│   ├── ghelper.py                Reads ASUS G-Helper settings
│   ├── probe.py                  Hardware and sensor diagnostics
│   ├── rules.py                  Diagnoses bottlenecks and generates advice
│   ├── session.py                Tracks games and saves session summaries
│   ├── report.py                 Builds the HTML session report
│   ├── report.html               Session report template
│   ├── since.py                  Compares with the previous run of the same game
│   └── compare.py                Builds a side-by-side report comparison
├── tests/                        Unit, compatibility, and live Windows tests
│   ├── __init__.py
│   ├── fake.py                   Sample data for tests and UI previews
│   ├── window.py                 Hidden-desktop test helper
│   ├── test_compare.py
│   ├── test_games.py
│   ├── test_ghelper.py
│   ├── test_live.py
│   ├── test_look.py
│   ├── test_probe.py
│   ├── test_rules.py
│   ├── test_sampler.py
│   ├── test_session.py
│   ├── test_since.py
│   ├── test_sticks.py
│   ├── test_vendors.py
│   └── test_windows10.py
├── tools/                        Build and development scripts
│   ├── build-requirements.txt    Packaging dependencies
│   ├── icon.py                   Generates the Windows icon
│   ├── live_ui.py                Runs a short desktop smoke test
│   ├── shot.py                   Captures screenshots with sample data
│   └── version_info.py           Generates Windows executable metadata
├── docs/
│   ├── now.png                   Screenshot of the Now page
│   ├── release-notes.md
│   ├── repo-map.md               This map
│   └── system-design.md          System boundary, data flow, and session lifecycle
└── .github/
    ├── ISSUE_TEMPLATE/
    │   ├── bug.yml
    │   ├── config.yml
    │   ├── hardware.yml
    │   └── idea.yml
    └── workflows/
        └── ci.yml                Windows tests and portable build
```

## How a reading becomes a report

```mermaid
flowchart LR
    A[Windows and GPU sensors] --> B[sampler.py]
    B --> C[session.py tracks the game]
    C --> D[rules.py diagnoses the bottleneck]
    D --> E[ui.py shows the live result]
    C --> F[report.py builds the saved report]
```

- For a concrete diagnosis, read [`limiter()` in rules.py](../app/rules.py#L328) alongside [test_rules.py](../tests/test_rules.py).
- For the saved report, follow [session.py](../app/session.py) into [report.py](../app/report.py) and [report.html](../app/report.html).
- Headroom creates `data/` at runtime for settings and reports. [README.md](../README.md#your-data) explains where to find it on Windows.
