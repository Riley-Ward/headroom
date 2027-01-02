# Reading the code

This page is for anyone who wants to find out how Headroom works, or to change something about it, without having seen the code before. It lists every file, follows one second through the program, and says where to look for the changes that people are most likely to make. The [system design](system-design.md) shows the same program as diagrams, as well as what is kept on your disk.

You don't need to read all of it first. Nearly everything is passed around as one plain dictionary with the readings of a single second (a "sample"), so once you know [what's in a sample](#what-is-in-a-sample), you can start with whichever part you're interested in.

- [The files](#the-files)
- [One second, from start to finish](#one-second-from-start-to-finish)
- [What is in a sample](#what-is-in-a-sample)
- [Short names](#short-names)
- [Where to change something](#where-to-change-something)
- [Adding a new finding](#adding-a-new-finding)
- [Trying your change](#trying-your-change)
- [What has to stay true](#what-has-to-stay-true)

## The files

```text
headroom/
├── headroom.pyw                    Starts Headroom: the window, or one of the text commands
│
├── app/                            The program itself
│   │
│   │   Reading the PC
│   ├── sampler.py                  Puts the readings of one second together, as a "sample"
│   ├── pc.py                       Picks winapi.py or linux.py, depending on the system
│   ├── winapi.py                   Everything that is read from Windows
│   ├── linux.py                    The same readings on Linux, under the same names
│   ├── screens.py                  Linux: the window in front, its frames, and the screens
│   ├── nvml.py                     NVIDIA cards, on both systems
│   ├── vendors.py                  AMD and Intel graphics, on Windows
│   ├── sticks.py                   The memory sticks
│   ├── ghelper.py                  The settings in G-Helper, on Windows
│   │
│   │   Finding the game
│   ├── games.py                    Windows: which of the running programs is the game
│   ├── steam.py                    Linux: the same, mostly by looking at what Steam has started
│   │
│   │   Deciding what the limit is
│   ├── rules.py                    Every diagnosis, its wording, and the check before a game
│   ├── rules_linux.py              What has to be worded differently on Linux
│   │
│   │   Recording and reporting
│   ├── session.py                  Follows a game from start to end, records it, and sums it up
│   ├── report.py                   Fills in the report of a game
│   ├── report.html                 The page that it fills in, with its styles and scripts
│   ├── since.py                    The part of a report called "Compared with last time"
│   ├── compare.py                  The page that puts two reports side by side
│   ├── probe.py                    The hardware report
│   │
│   │   The window
│   ├── ui.py                       All of its pages, and what happens when you click something
│   ├── ink.py                      Draws the lines of the chart, on Windows
│   ├── desktop.py                  What the window needs from a Linux desktop instead
│   ├── look.py                     The colors
│   │
│   └── __init__.py                 The version number
│
├── tests/
│   ├── fake.py                     Makes up samples, which most of the tests are built on
│   ├── test_rules.py               The diagnoses
│   ├── test_rules_linux.py         Their wording on Linux
│   ├── test_sampler.py             Putting a sample together, with made-up sensors
│   ├── test_games.py               Finding the game on Windows
│   ├── test_ghelper.py             G-Helper's settings, and what they change about a diagnosis
│   ├── test_vendors.py             AMD and Intel graphics
│   ├── test_sticks.py              The memory sticks
│   ├── test_linux.py               The readings on Linux, and finding a game from Steam
│   ├── test_screens.py             Linux: the window in front, its frames, and the screens
│   ├── test_session.py             Recording a game
│   ├── test_records_linux.py       The same for games on Linux
│   ├── test_since.py               "Compared with last time"
│   ├── test_compare.py             Comparing two reports
│   ├── test_look.py                What the window and the report show
│   ├── test_probe.py               The hardware report, and where the data folder goes
│   ├── test_windows10.py           What Windows 10 doesn't have
│   ├── test_docs.py                Whether this page still matches the code
│   ├── test_headroom_look.py       The script for a first look at a Linux laptop
│   ├── test_live.py                Headroom's readings next to those of Windows' own tools
│   ├── test_live_linux.py          The same on a real Linux, as well as its window and download
│   ├── window.py                   Opens the window for test_look.py, where nobody sees it
│   ├── window_linux.py             The same for test_live_linux.py
│   └── __init__.py
│
├── tools/
│   ├── shot.py                     Takes pictures of every page of the window, with a made-up game
│   ├── live_ui.py                  Opens the real window for 9 seconds, where nobody sees it
│   ├── headroom_look.py            Shows what could be read on a Linux laptop
│   ├── build_linux.sh              Builds the download for Linux
│   ├── build-requirements.txt      What building a download needs (Headroom itself needs nothing)
│   ├── version_info.py             What Windows shows in the properties of Headroom.exe
│   └── icon.py                     Draws headroom.ico
│
├── docs/
│   ├── reading-the-code.md         This page
│   ├── system-design.md            The same program as diagrams, and what is kept on your disk
│   ├── release-notes.md            The text of the newest release
│   └── now.png                     The picture in the README
│
├── .github/
│   ├── workflows/ci.yml            What GitHub tests and builds
│   └── ISSUE_TEMPLATE/             The forms for bugs, ideas and hardware reports
│
├── README.md
├── SECURITY.md                     Everything that Headroom reads or calls, and why
├── AGENTS.md                       Tells AI tools where to find these pages
├── LICENSE
└── headroom.ico
```

## One second, from start to finish

This is what happens once a second while the window is open. If you open the files next to it, you'll have seen the most important parts of Headroom by the end.

1. **The program starts.** `main()` in [headroom.pyw](../headroom.pyw) works out where the data goes and opens the window, which is the class `App` in [ui.py](../app/ui.py). `App` starts a second thread, the `Loop` at the end of [sampler.py](../app/sampler.py), so that the window never has to wait for a sensor.
2. **Everything is read.** Once a second, `Loop.run()` calls `Sampler.read()`. It asks Windows or Linux, the graphics driver, and G-Helper for their current numbers. Many of them only ever count up (such as the processor time of a program), so what matters is the difference to the second before, which is also why the very first reading doesn't give a sample yet.
3. **The game is found.** In the middle of that, `Finder.find()` in [games.py](../app/games.py) picks the program that is the game, or none. On Linux, the `Finder` in [steam.py](../app/steam.py) does this instead.
4. **The sample is handed over.** `App._sink()` passes it on to `Tracker.add()` in [session.py](../app/session.py), together with the "facts", which are the things that rarely change, such as the name of the graphics card or the refresh rate of the screen.
5. **The limit is decided.** Without a game, `precheck()` in [rules.py](../app/rules.py) looks for anything that would be in the way of one. With a game, `limiter()` names the one thing that holds the frame rate back, and how sure it is. `contributors()` adds what else is in the way, and `explain()` turns each of these into a title, the reason, and some advice. In the first 30 seconds (`SETTLE`), the window only says that it's waiting for the game to load, unless it's something that loading has nothing to do with, such as the laptop running on battery.
6. **It's written down.** The `Tracker` adds the sample to the recording of the game, which is a text file with one line per second, and puts the newest result into `Tracker.view`.
7. **The window is drawn.** Twice a second, `App.tick()` checks whether there's a new `view`. If so, the whole page is drawn anew, by `App.draw_check()` before a game and `App.draw_game()` during one.

Once the game has been gone for three seconds, `finish()` in [session.py](../app/session.py) sums up the recording with `summarize()`, and `html()` in [report.py](../app/report.py) makes the report out of that. If Headroom was closed by a crash or a power cut before it got there, `recover()` catches up on it at the next start.

## What is in a sample

These are the keys you'll come across most often. All of them are put together in `Sampler.read()`, and `sample()` in [fake.py](../tests/fake.py) has a complete one to look at.

| Key | What it is |
|---|---|
| `t`, `dt` | When it was taken, and how many seconds have passed since the one before |
| `cpu`, `cpu_w`, `cpu_c`, `cpu_top` | The processor: load in %, watts, °C, and the clock of its fastest core in MHz |
| `gpu`, `gpu_w`, `gpu_c`, `gpu_mhz` | The same for the graphics card |
| `gpu_lim` | How many watts the card is allowed to use right now |
| `held` | What slowed the card down, each as a share of the second from 0 to 1 (`power`, `swtherm` and `hwtherm` for heat, `brake`) |
| `vram`, `vram_total`, `ram_free`, `ram_total` | Video memory and memory, in bytes |
| `ac`, `batt`, `batt_w` | Whether the laptop is plugged in, how full the battery is in %, and the watts that go into it (or out of it, if it's below 0) |
| `mode`, `boost` | The mode that G-Helper is in, and the setting for processor boost |
| `apps` | The other programs that are doing something, each with its `cpu` (in cores, so 1.0 is one full core), `gpu`, `vram`, `ram` and `io` |
| `game` | `None`, or a dictionary of its own (see below) |
| `code`, `conf`, `also` | The diagnosis, how sure it is, and what else is in the way. `Tracker` adds these three. |

And within `game`:

| Key | What it is |
|---|---|
| `name`, `exe`, `pid` | Its name, and the program that it is |
| `fg`, `covers` | Whether it's in front, and whether it fills the screen |
| `fps` | The frame rate |
| `thread` | How busy the busiest thread of the game is, from 0 to 1. Near 1, the game is waiting for one processor core. |
| `cpu`, `gpu` | What the game itself uses, in cores and in % |

If a sensor can't be read, its value is nearly always `None` rather than 0, because a card that uses 0 W and a card that doesn't say how much it uses are two very different things.

## Short names

The code uses the same few short names all over the place, which makes it a lot easier to read once you know them:

| Name | What it stands for |
|---|---|
| `s`, `ss` | One sample, and a list of them (oldest first) |
| `g` | The `game` of a sample |
| `w` | The latest few seconds, which a diagnosis is based on |
| `facts` | What rarely changes: the names of the parts, their highest limits (and the normal power limit of the graphics card, `gpu_base_w`), the screen, the power mode |
| `base` | What was normal when the game started, such as the power limit that the card had then |
| `code` | The short name of a finding, such as `cpu_thread` or `gpu_power`. `NAME` in [rules.py](../app/rules.py) has all of them. |
| `v` | What the window shows at the moment (`Tracker.view`) |
| `c` | The canvas that a page is drawn on |
| `fs`, `sm`, `xs` | The font sizes in [ui.py](../app/ui.py): normal, small, and very small |
| `winapi` | The readings of this system, which means that on Linux, it's [linux.py](../app/linux.py) (see [pc.py](../app/pc.py)) |

## Where to change something

| If you want to change | Look at | Its tests |
|---|---|---|
| When Headroom blames something | `limiter()` and `contributors()` in [rules.py](../app/rules.py). The numbers that are used more than once are at the top of that file, and the rest are right in the conditions. | [test_rules.py](../tests/test_rules.py) |
| What it says about it, or its advice | `explain()` in [rules.py](../app/rules.py), and `words()` in [rules_linux.py](../app/rules_linux.py) for Linux. That one only replaces parts of some sentences, so if you reword one of those, it has to be changed there as well (the tests for Linux notice it, and they also run on Windows). Some sentences are different ones on a desktop PC, which is any PC without a battery (`is_laptop()` in [rules.py](../app/rules.py)). | [test_rules.py](../tests/test_rules.py), [test_rules_linux.py](../tests/test_rules_linux.py) |
| When a power limit counts as low | `low_limit()` in [rules.py](../app/rules.py). A desktop PC's graphics card is compared with its normal limit, and a laptop's with the highest one that it can have, as a laptop raises the limit by itself. | [test_rules.py](../tests/test_rules.py) |
| The check before a game | `precheck()` in [rules.py](../app/rules.py) | [test_rules.py](../tests/test_rules.py) |
| The description of a program in the background | `KNOWN` in [rules.py](../app/rules.py) or [rules_linux.py](../app/rules_linux.py). The names are in lowercase and without `.exe`, and Linux cuts them off after 15 letters. | [test_rules.py](../tests/test_rules.py), [test_rules_linux.py](../tests/test_rules_linux.py) |
| A program that is taken for a game, but isn't one | `NOT_GAMES` in [games.py](../app/games.py), or `TOOLS` in [steam.py](../app/steam.py), with the names written in the same way | [test_games.py](../tests/test_games.py), [test_linux.py](../tests/test_linux.py) |
| A reading, or a new one | [winapi.py](../app/winapi.py) or [linux.py](../app/linux.py), then `Sampler.read()` in [sampler.py](../app/sampler.py), and the lists in [SECURITY.md](../SECURITY.md). If it should be in the hardware report, it also belongs in `READINGS` and `lines()` in [probe.py](../app/probe.py), and if a diagnosis uses it, in `sample()` in [fake.py](../tests/fake.py). | [test_sampler.py](../tests/test_sampler.py), [test_linux.py](../tests/test_linux.py), [test_probe.py](../tests/test_probe.py) |
| A page of the window | The function in [ui.py](../app/ui.py) that is named after it, such as `App.draw_programs()` or `App.draw_settings()`. Most of them arrange things differently in a wide window, so look at both. | [test_look.py](../tests/test_look.py) |
| The report of a game | `html()` in [report.py](../app/report.py), and [report.html](../app/report.html), where every `{{name}}` is filled in from the list called `fill` in `html()`. If older reports should get the change as well, raise the number in `MARK`, and they'll be made anew when they're opened. | [test_look.py](../tests/test_look.py) |
| The numbers in a report | `summarize()` in [session.py](../app/session.py) | [test_session.py](../tests/test_session.py) |
| "Compared with last time" | `changes()` and `verdict()` in [since.py](../app/since.py) | [test_since.py](../tests/test_since.py) |

## Adding a new finding

Let's say that Headroom should point it out when the battery is nearly empty, even though the laptop is plugged in. Everything for this is in [rules.py](../app/rules.py):

1. Think of a code for it, such as `low_charge`.
2. Add the condition to `contributors()`, or to `limiter()` if it's something that can hold the frame rate back all by itself. The order in `limiter()` matters, as the first one that fits is the one that gets the blame.
3. Give it a title in `NAME`, and say how serious it is in `LEVEL`. Anything that `limiter()` can return also needs its two sentences in `SAY`, one for the window and one for the report, as well as a place in `part()` if it's about the processor or the graphics card.
4. Write the reason and the advice in `explain()`. If the advice would be a different one on Linux, that one belongs in `words()` in [rules_linux.py](../app/rules_linux.py). If it only makes sense for a laptop, write another one for desktop PCs as well, and choose between them with `laptop`.
5. Add a test to [test_rules.py](../tests/test_rules.py), ideally one with the finding, one that is just short of it, and one where the reading is missing (`None`). Then run [test_rules_linux.py](../tests/test_rules_linux.py) as well, which checks the text of every finding for things that only Windows has.

The window and the reports pick it up from there by themselves.

## Finding out why a game wasn't recorded

There are only a few possible reasons, and it's easiest to go through them in this order:

1. **The records are in another folder.** They're usually in `data/sessions`, next to the program, but `data_dir()` in [headroom.pyw](../headroom.pyw) chooses another place if Headroom can't write there or was started from a temporary folder. **Settings** shows which one it is.
2. **It was never taken for a game.** While a game is running, **Programs** says which one Headroom is following. On Windows, `Finder.listed()` in [games.py](../app/games.py) knows the games that are in a game library's folder or on Windows' own list. Any other program has to fill the screen and keep the graphics card busy for a few seconds, and `Finder.find()` has the exact numbers for that. On Linux, [steam.py](../app/steam.py) only finds what was started by Steam, and anything else has to be chosen once under **Programs**.
3. **It's on a list of programs that are never games.** Those are `NOT_GAMES` and `HELPER` in [games.py](../app/games.py), `TOOLS` and `MORE` in [steam.py](../app/steam.py), and `never` in `config.json`, which is where the corrections made under **Programs** are kept (it's one folder above the records).
4. **It was too short.** Anything under a minute (`SHORT` in [session.py](../app/session.py)) is deleted once the game closes. The same goes for a game that was marked with "This is not a game" while it was running.
5. **It couldn't be saved.** The window says so at the top, and the text comes from `Tracker.problem`. If something went wrong within Headroom itself, `error.log` has the details (it's next to `config.json`).

## Trying your change

You don't need a game for this, and in most cases not even a laptop, since the diagnoses only look at samples, and those can be made up. This is a game that waits for a single processor core (start `python` in the folder of Headroom to try it):

```python
from tests.fake import FACTS, run
from app import rules

game = run(20, gpu=60, g={"thread": 0.97})              # 20 seconds: the card at 60%, one thread at 97%
print(rules.limiter(game, FACTS))                       # ('cpu_thread', 'high')
print(rules.explain("cpu_thread", game, FACTS)["detail"])
```

If you've recorded a real game this way (by starting Headroom from the same folder), you can also ask the rules about any part of it, which shows whether your change would have said something else:

```python
import glob
from app import rules, session

newest = sorted(glob.glob("data/sessions/*.jsonl.gz"))[-1]
head, ss = session.load(newest)
middle = len(ss) // 2
part = ss[middle - 15:middle + 15]                      # the half minute in the middle of the game
print(head["game"], rules.limiter(part, part[-1]["facts"]))
```

While you're working on something, it's quicker to only run the tests that belong to it, and all of them at the end:

```powershell
python -m unittest tests.test_rules                      # one file
python -m unittest tests.test_rules.Limiter.test_heat    # a single test
python -m unittest                                       # all of them
```

On Windows, `python tools/shot.py <folder>` saves a picture of every page of the window to a folder that already exists, so you can look at a change to the window without having to play something first. And `python headroom.pyw --watch 60` prints what Headroom thinks of the game that's currently open, second by second, together with the readings behind it.

If you open a pull request, GitHub runs the tests on Windows and on Linux, and builds both downloads.

## What has to stay true

Some things hold for all of the code, and any change should leave them that way:

- **It only reads.** Headroom doesn't change any settings and needs no admin rights. It also never opens a game's process, injects anything into it, or draws over it, because that's what [anti-cheat](../README.md#anti-cheat) looks for.
- **It stays on your PC.** Nothing uses the network, and a report is a single file that loads nothing from the internet.
- **It only needs Python.** There's nothing to install besides Python itself, for the program as well as for its tests (though some Linux systems keep Tk, the part of Python for windows, in a package of its own).
- **[SECURITY.md](../SECURITY.md) is complete.** Everything that Headroom reads or calls is listed there, so a new reading has to be added to it.
- **It says so if it isn't sure.** If a reading is missing, whatever depends on it is left out, and a diagnosis that's only likely gets a "(probably)".
- **Old recordings still open.** They don't have the keys that were added later, so anything that reads them has to work without.
