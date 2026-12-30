# Headroom

Headroom tells you what's holding your games back on a Windows laptop.

Open it before you play and it points out what's worth fixing first, like a browser hogging your video memory or a charger that can't keep up. Leave it running and it works out what limits your frame rate during the game: the graphics card, one busy processor core, heat, a power limit, a frame cap. When you close the game, you get a report.

It only reads. It doesn't change any settings, touch your games, ask for admin rights, draw an overlay, or go online.

![Headroom during a game, showing that one processor core is the limit, what to do about it, and the last five minutes of frame rate](docs/now.png)

*Sample data. The orange bar is what's holding this game back.*

## Getting it

Download `Headroom-windows-x64.zip` from the [latest release](https://github.com/Riley-Ward/headroom/releases/latest), unzip it into a normal folder, and run `Headroom.exe`. Don't start it from inside the zip.

Headroom is made for 64-bit Windows 11. Windows 10 may work, but it hasn't been tried.

### If Windows warns you

The first time you start it, Windows may show a blue box that says **Windows protected your PC**. It does that with programs it hasn't seen on many PCs, and Headroom is new and isn't code-signed yet. If you got the zip from the link above, click **More info**, then **Run anyway**.

If Windows blocks it completely, that's probably Smart App Control, a Windows 11 feature that only lets through programs it knows or that are signed. Leave it on and run the source instead.

### Running the source

This also works if you'd just rather not run a download from someone you don't know. All it needs is 64-bit [Python 3.13](https://www.python.org/downloads/):

```powershell
git clone https://github.com/Riley-Ward/headroom
cd headroom
python headroom.pyw
```

No Git? Click **Code**, then **Download ZIP** at the top of this page, unzip it, and double-click `headroom.pyw`.

## Using it

Start Headroom, then start your game. You can minimize it. It finds most games by itself, waits 30 seconds for the game to load, and then tells you what the limit is and what you can do about it.

- **Now** shows what's in the way before a game, and what's limiting it during one. If you Alt-Tab out to look, the last result from the game stays on screen.
- **Programs** shows what everything else on your PC is using. If Headroom missed your game, point at it here and click **This is my game**.
- **Reports** keeps a report for every game longer than a minute. Click one to open it in your browser, or use **Compare** to put two side by side, for example before and after you changed a setting.
- **Settings** has the light and dark themes, where your reports are kept, and what Headroom can read on your PC.

Orange always means the processor and blue the graphics card. A usage bar only gets its color once that part is at its limit.

## What it looks for

- **Graphics card:** fully used, at its power limit, too hot, held back by the laptop, out of video memory, switched off, or not the one the game is running on.
- **Processor:** one core full, all cores full, too hot, at its power limit, capped in speed, or with boost turned off.
- **Power:** running on battery, a charger that's too weak, or a quiet or power-saving mode.
- **Everything else:** a frame cap, a screen below its top refresh rate, low memory, a busy drive, slow drivers, or other programs getting in the way.

## Will it work on my laptop?

The basics should work with any graphics hardware. How much detail you get depends on what the driver shares.

| Graphics | What you get | Tested? |
|---|---|---|
| NVIDIA | Everything: load, power and its limit, temperature, clock, video memory | Yes |
| Intel, built into the processor | Load, power and clock. Video memory isn't shown, because it's shared with the rest of the PC | Yes |
| Intel Arc cards | Load, power and its limit, temperature, clock and video memory | Not yet |
| AMD cards | Load, power, temperature, clock and video memory, but not the power limit or why a card slows down | Not yet |
| AMD, built into the processor | Load, power, temperature and clock. No video memory, for the same reason as Intel | Not yet |
| Anything else | Load and video memory, from Windows itself | Partly |

AMD and Arc support is written from the makers' own documentation, but nobody has run it on the real thing. If you have one of these, [sharing your hardware info](#bugs-ideas-and-hardware-info) would help a lot.

**ASUS laptops with G-Helper** get a bit more. Headroom reads G-Helper's settings file, so it can tell you when a mode is slowing a game down and which of your other modes would do better. It never changes anything there, and you don't need G-Helper to use Headroom.

## Good to know

- **The frame rate is an estimate.** It's measured once a second, so very short stutters don't show up, and the extra frames from DLSS or FSR Frame Generation are counted too. It only works when the game fills the screen, in fullscreen or borderless.
- **The processor temperature is approximate.** It comes from a sensor on the motherboard. Reading the processor's own sensors takes a driver with admin rights, and Headroom doesn't install one.
- **Some heat can't be seen.** Many laptops don't report how hot the video memory gets, and that can be why a card slows down.
- **After a graphics driver update, restart Headroom.** Until then it may miss some of the card's readings.
- **On battery, some readings are blank.** Headroom leaves an unused graphics card alone so it can sleep. Its power and temperature show up once a program uses it.

## Anti-cheat

Headroom doesn't do the things that usually upset anti-cheat software. It has no driver, doesn't open or read game processes, injects nothing, and draws nothing over the game. Still, no anti-cheat maker has approved it, and only one has been tried:

| Anti-cheat | Games | Tried? |
|---|---|---|
| Blizzard | Overwatch | Yes, no problems so far |
| VAC, Easy Anti-Cheat, BattlEye, RICOCHET, EA Javelin | Counter-Strike 2, Fortnite, Apex Legends, Rainbow Six Siege, Call of Duty, Battlefield and others | Not yet |
| Riot Vanguard, FACEIT | Valorant, League of Legends, FACEIT matches | Not yet. These are the strictest, so close Headroom before you play |

If you want to be careful, use the check before the game and then close Headroom.

## Your data

Everything stays on your PC, in a `data` folder next to the program. If that folder can't be written to, or you started Headroom from a temporary folder, it goes in `%LOCALAPPDATA%\Headroom\data` instead. **Settings** shows which one is in use. To remove Headroom, delete its folder and, if it's there, `%LOCALAPPDATA%\Headroom`.

[SECURITY.md](SECURITY.md) lists every Windows function, registry key and file it uses, who approves releases, and how to check a download.

## Bugs, ideas and hardware info

The best way to reach me is [a new issue](https://github.com/Riley-Ward/headroom/issues/new/choose) here on GitHub. You need a free account, and anyone can read what you post.

- **Something's wrong?** Tell me what Headroom said and what you expected. If it blamed the wrong part, I'd like to know about that too.
- **Something's missing?** Tell me what you'd like it to do.
- **Want to help it work on more laptops?** Share your hardware info. I can only test on the hardware I have, so this is how AMD and Arc support gets checked.

To share your hardware info, start a game if you can, then switch to Headroom, go to **Settings** and click **Share your hardware info**. It shows you the whole report: your laptop's model, its parts, which sensors work, and what they read at that moment. It leaves out your name, your files, and your programs and games. Headroom doesn't send it anywhere. If you're happy with it, copy it and paste it into the form.

## Working on it

There's nothing to install besides Python 3.13.

```powershell
python headroom.pyw --check 15                # the check before a game, as text
python headroom.pyw --watch 60                # follow an open game, as text
python headroom.pyw --probe [file] [--json]   # the hardware report
python headroom.pyw --version
python -m unittest                            # all tests, about 40 seconds
```

A few tests compare the readings with Windows' own tools, so they keep one processor core busy for a few seconds. The window tests run on a hidden desktop.

| File | What it does |
|---|---|
| `app/winapi.py`, `app/vendors.py` | Read Windows, NVIDIA, Intel and AMD |
| `app/ghelper.py` | Reads G-Helper's settings |
| `app/sampler.py` | Takes one reading of everything per second |
| `app/games.py` | Works out which program is the game |
| `app/rules.py` | Decides what the limit is, and what to say about it |
| `app/session.py` | Records a game and sums it up |
| `app/report.py`, `app/report.html`, `app/compare.py` | Write the reports and comparisons |
| `app/probe.py` | The hardware report |
| `app/ui.py`, `app/ink.py`, `app/look.py` | The window, its chart and its colors |

GitHub Actions runs the tests and builds the download with PyInstaller. See [ci.yml](.github/workflows/ci.yml).

## License

[MIT](LICENSE). Headroom uses the NVIDIA, Intel and AMD libraries that come with your graphics driver and doesn't include any of them. Product names belong to their owners, and none of these companies is involved with this project.
