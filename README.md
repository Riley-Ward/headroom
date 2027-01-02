# Headroom

Headroom is a small program for Windows (along with an early version for Linux) that lets you easily see what's limiting your laptop's performance in games, rather than having to guess and check.

I came up with the idea for Headroom after struggling to find the optimal settings for maximizing fps in Overwatch; I was basically tweaking settings in [G-Helper](https://github.com/seerge/g-helper) (CPU boost, power limits, fan curves, etc.), playing for a while to see if anything had improved, and then going back to change something else. While this 'guess and check' strategy does eventually work, it's sometimes difficult to understand why a certain change worked (was the slowdown caused by thermal throttling? Windows power mode? overclocking?). I built Headroom because I couldn't find any program that cleanly monitored and reported potential reasons for unoptimized performance on laptops.

As an example, in one of my own Overwatch sessions the limit was a single processor core for about 90% of the time, while the graphics card was only 46% busy and using well under the power it was allowed. Raising the card's power limit likely wouldn't have done anything, whereas turning on CPU boost would likely have helped performance.

Though it started out as something just for my own laptop, I've since made updates so that it should be useful on other devices as well.

Headroom can be used both before and during a game: before you play, it points out anything that's already taking away performance, such as a browser using a lot of video memory or a charger that can't keep up. While you play, it works out what the performance limit is caused by, whether that's the graphics card, the processor, heat, a power limit, or just a frame cap that was left on. Once you close the game, it also puts together a report that you can look back on. The report has charts and graphs that show your temps, fps, and power usage, and the raw data is saved next to it.

It's also worth noting that Headroom only reads information. It doesn't change any settings, touch your games, draw anything over them, ask for admin rights, or go online. It shouldn't trigger any anti-cheat as it doesn't access anything within games, but I haven't tested it anywhere other than Overwatch so there are no guarantees.

![Headroom during a game, showing that one processor core is the limit, what to do about it, and the last five minutes of frame rate](docs/now.png)

*Headroom during a game. Numbers are only sample data, but the orange bar shows that the processor is the limit here.*

## Getting it

Download `Headroom-windows-x64.zip` from the [latest release](https://github.com/Riley-Ward/headroom/releases/latest), right-click it, and choose **Extract All** (your desktop works fine as the place to put it). Then open the `Headroom` folder inside of what you extracted and run `Headroom.exe` (it won't run properly from inside the zip).

Headroom is made for 64-bit Windows 11. I'm currently working on support for Windows 10 and potentially Windows on ARM. It may already work on them, since it starts properly on similar test machines, but I haven't tried it on a real laptop with either.

Since Headroom never goes online, it can't tell you about updates by itself, but there's a link to the newest version in **Settings**. If you'd like to replace an older version and keep your reports, copy the `data` folder from the old `Headroom` folder into the new one.

You can also install Headroom with winget (the installer that comes with Windows 11), but the version there can be older than the one on this page, since Microsoft has to accept each new one first. To see which one you'd get, run `winget show --id RileyWard.Headroom --exact`. If it isn't the [latest release](https://github.com/Riley-Ward/headroom/releases/latest), I'd recommend downloading the zip instead, especially if it's older than 0.1.4, which fixed a security issue.

```powershell
winget install --id RileyWard.Headroom --exact
```

To start it, open a new terminal, type `Headroom`, and press Enter.

### On Linux

The Linux version is still an early one, so there are [some differences](#what-is-different-on-linux), but it finds the limit in the same way and makes the same kind of report.

If you already have an older version, rename its `Headroom` folder first, so that the files of both don't get mixed. If you'd like to keep your reports, copy the `data` folder from it into the new one afterwards.

Download `Headroom-linux-x64.tar.gz` from the [latest release](https://github.com/Riley-Ward/headroom/releases/latest), and then run these two commands in the folder that you downloaded it to:

```bash
tar xf Headroom-linux-x64.tar.gz
./Headroom/headroom
```

Headroom closes along with the terminal that you started it from, so leave that open while you play. Python and the other parts that its window needs are included, so you don't have to install anything or enter a password. It does need a PC with a 64-bit Intel or AMD processor and a fairly recent system, such as Arch, CachyOS, Fedora 39, Ubuntu 24.04, Debian 13, or anything newer than those (it's glibc 2.38 that decides this, if you'd like to check). If yours is older, you'd have to run the source instead, with a newer version of Python than the one it comes with.

### If Windows warns you

The first time you run it, Windows may show a blue box that says **Windows protected your PC**. This is because Headroom is new and isn't code-signed yet (something I'm looking into), and Windows is cautious about programs it hasn't seen on many PCs. If you downloaded the zip from the link above, you can click **More info** and then **Run anyway**.

If Windows blocks it completely, the cause is probably Smart App Control (SAC), a Windows 11 feature that only allows programs it recognizes or that have been signed. I don't recommend turning SAC off just to use Headroom, since you can run the source instead. Instructions on how to do so are below.

### Running the source

This route of install should avoid triggering Windows SAC. The only thing you need is 64-bit [Python 3.13](https://www.python.org/downloads/):

```powershell
git clone https://github.com/Riley-Ward/headroom
cd headroom
python headroom.pyw
```

If you don't have Git, you can click **Code** and then **Download ZIP** at the top of this page, unzip it, and double-click `headroom.pyw` (on Linux, you'd open a terminal in the unzipped folder and run the command below instead).

On Linux, the command for starting it is `python3 headroom.pyw`, and Python 3.12 or newer will do. Many distributions keep the part of Python that opens windows in a package of its own, which is `tk` on Arch and CachyOS, `python3-tk` on Ubuntu and Debian, and `python3-tkinter` on Fedora.

## Using it

Start Headroom, and then start your game. Headroom can be minimized in the meantime, and it should find most games on its own. After giving the game 30 seconds to load, Headroom will attempt to show you the limiting factor(s) as well as what you can do about it.

The **Now** page is the main hub of the application. Before a game it shows anything that might get in the way, and during a game it shows any performance limits. If you Alt-Tab out of the game to check, the last result pulled stays on screen, since readings from the desktop wouldn't give you any information about the game itself.

The **Programs** page shows what everything else on your PC is using. If Headroom doesn't recognize your game (which is more likely with less common games), this is also where you can point at it and click **This is my game** to assign it.

The **Reports** page keeps a report for every game that lasted more than a minute, each of which opens in your browser. The **Compare** option puts two of them side by side, which is useful for seeing whether changing a setting actually had any effect. If you'd like to share a report, look through it first, since it also names other programs that were running while you played.

If you've played the same game before, its report also tells you what was set differently since last time, as well as whether the frame rate changed by more than it already does within a single game. Both games need to have lasted for more than about five minutes in order for this function to work.

The **Hardware** page lists what's in your laptop, which of its sensors Headroom is able to read, and a snapshot of what those sensors displayed at the moment you opened the page. It's also where you can copy all of that if you'd like to [share it with me](#bugs-ideas-and-hardware-info). Any and all data points help development (n=1 for laptops right now), but I am specifically interested in laptops with AMD CPUs and GPUs, or laptops with AMD CPUs and NVIDIA GPUs. While Headroom should theoretically work on those devices, I have no direct way to test it.

Lastly, **Settings** has the light and dark themes, as well as the location of your reports.

Throughout the program, orange represents the processor (CPU) and blue represents the graphics card (GPU). On the Now page, the usage bars stay gray until something reaches its limit, so any color there is worth paying attention to.

## What it looks for

For the graphics card, Headroom looks at whether it's fully used, at its power limit, too hot, out of video memory, held back by the laptop, or switched off, as well as whether the game is even running on it in the first place. If it says that the card is fully used, that's actually a good sign, since it means nothing else seems to be holding it back.

For the processor, it looks at whether one core (or all of them) is full (many games heavily saturate a single core and leave the rest idle, meaning the clock speed of the saturated core is extremely important), along with heat, power limits (only if you use G-Helper), a capped speed, and CPU boost being turned off. Headroom also tells you if only one of your memory slots is in use, since this slows down games that wait for the processor.

Outside of those two, it also looks for playing on battery, a weak charger, a quiet or power-saving mode, a frame cap, a screen that isn't at its highest refresh rate or runs through the built-in graphics, low memory, a busy drive, slow drivers, and other programs getting in the way.

Even with all of that, there are times when nothing clearly stands out. In those cases Headroom says that the cause is unclear, which seems better to me than having it guess.

## Will it work on my laptop?

Most likely, yes. The basics should work with any graphics hardware, though the amount of detail depends on how much the driver shares. So far, I've only been able to test it on my own ASUS laptop, which has an RTX 5080 and Intel's built-in graphics.

| Graphics | What you get | Tested? |
|---|---|---|
| NVIDIA | Everything: load, power and its limit, temperature, clock, and video memory | Yes |
| Intel, built into the processor | Load, power, and clock. Video memory isn't shown, because it's shared with the rest of the PC | Yes |
| Intel Arc cards | Load, power and its limit, temperature, clock, and video memory | Not yet |
| AMD cards | Load, power, temperature, clock, and video memory, but not the power limit or why a card slows down | Not yet |
| AMD, built into the processor | Load, power, temperature, and clock. No video memory, for the same reason as Intel | Not yet |
| Anything else | Load and video memory, from Windows itself | Partly |

The support for AMD and Arc is based on the documentation those companies provide, since I don't have either of them to test on. It may work perfectly, or it may get some of the readings (or all of them) wrong. If you have a laptop with one of these, [sharing your hardware info](#bugs-ideas-and-hardware-info) would be a big help.

The table is for Windows, since NVIDIA cards are the only ones that Headroom can read on Linux so far.

### What is different on Linux

So far, the Linux version has only run next to real games on two PCs, both with CachyOS, an Intel processor, and an NVIDIA card: a Lenovo Legion 5 with an RTX 5070 (from the source, next to Elden Ring), and a desktop PC with an RTX 4070 (with the download). Everything else has been tested on virtual machines with a stand-in for a game, so treat what it says with a bit more caution than on Windows. These are the differences that I know of:

- Only games from Steam are found automatically. For any others, such as those from Lutris or Heroic, you have to click **This is my game** on the **Programs** page once.
- AMD and Intel graphics can't be read yet. Headroom still shows the frame rate and the processor's readings with them, but it often can't tell what the limit is.
- The frame rate comes from the X server, which counts the frames of the game's own window. Because of this, the game doesn't have to fill the screen, but games that draw on Wayland directly have no frame rate, so Headroom can't tell a frame cap from a busy processor core with them. Most games don't do that, but some of those made for Linux do, and so do Windows games if Wayland is turned on for Proton (with `PROTON_ENABLE_WAYLAND=1`). If a Windows game from Steam shows no frame rate, put `PROTON_ENABLE_WAYLAND=0 %command%` into its launch options (or change the 1 to 0 if the setting is already there) and start the game again. This can turn HDR off in that game, though.
- The processor's temperature is from its own sensor, so it's more exact than on Windows. Its power usage usually isn't shown, as Linux normally only lets administrators see it.
- `--check` and `--watch` don't work yet, and Headroom can't see settings that were made with programs like G-Helper.
- It hasn't been tried in the Steam Deck's gaming mode.

### If you use G-Helper

Since tweaking G-Helper is what led me to make this in the first place, Headroom works with it directly. By reading G-Helper's settings file (but never changing anything), Headroom can tell when a mode is slowing your game down, as well as which of your other modes would likely do better. If you don't use G-Helper, or don't have an ASUS laptop at all, nearly everything else works the same, but Headroom can't see which mode your laptop is in or how much power that mode gives the processor. Because of this, when the processor is what's holding a game back, it suggests trying the fastest mode in your laptop's own app (in case a quieter one is the reason), rather than telling you which specific settings to change.

The Overwatch session I mentioned earlier also shows the tradeoff that comes with CPU boost. In my Balanced mode, which has it turned off, the slowest moments were around 128 fps. After switching to Turbo, which has it turned on, the slowest moments were around 182 fps, but the processor's highest temperature also went from 84 to 99 °C. Turbo changes more than just CPU boost, so not all of the difference comes from that.

## Good to know

There are a few limitations to keep in mind:

- The frame rate is only an estimate. Since it's measured once a second, very short stutters won't show up, and the extra frames from DLSS or FSR Frame Generation are counted as well. On Windows, the game also has to fill the screen (either fullscreen or borderless) for it to be measured at all, whereas on Linux it can be in a window as well.
- On Windows, the processor temperature is approximate, as it comes from a sensor on the motherboard rather than the processor itself. Reading the exact temperature would require a driver with admin rights, which I specifically wanted to avoid. Linux lets any program read the processor's own sensor, so the temperature is more exact there.
- Many laptops don't report how hot the video memory gets. If that happens to be the reason a card is slowing down, Headroom has no way of seeing it.
- If you update your graphics driver while Headroom is open, you should restart it afterwards, as it may miss some of the card's readings until then.
- On battery, some of the graphics card's readings may be blank. This is intentional, as Headroom leaves the card alone when nothing is using it in order to let it sleep and save power.

## Anti-cheat

So far, Overwatch is the only game with anti-cheat that I've used Headroom with, and I haven't had any problems.

Headroom avoids the things that anti-cheat software usually has an issue with: it has no driver, doesn't open or read the game's process, and doesn't inject anything or draw over the game. Despite this, no anti-cheat company has approved it (or has likely even heard of it), so I can't guarantee anything.

| Anti-cheat | Games | Tried? |
|---|---|---|
| Blizzard | Overwatch | Yes, no problems so far |
| VAC, Easy Anti-Cheat, BattlEye, RICOCHET, EA Javelin | Counter-Strike 2, Fortnite, Apex Legends, Rainbow Six Siege, Call of Duty, Battlefield, and others | Not yet |
| Riot Vanguard, FACEIT | Valorant, League of Legends, FACEIT matches | Not yet. These are the strictest, so close Headroom before you play |

The table is about Windows. None of these have been tested on purpose with the Linux version, although it avoids the same things.

If you'd rather be safe, you can still use the check before a game and then close Headroom before you start playing.

## Your data

Everything Headroom saves stays on your PC, in a folder named `data` next to the program. If it can't write to that folder, or if it was started from a temporary one or installed with winget, it uses `%LOCALAPPDATA%\Headroom\data` instead (**Settings** shows which of the two is in use). On Linux, that second folder is `~/.local/share/headroom`. To remove Headroom, delete its folder (or run `winget uninstall --id RileyWard.Headroom --exact` if you installed it with winget), as well as `%LOCALAPPDATA%\Headroom` or `~/.local/share/headroom` if it exists.

If you'd like to verify any of this for yourself, [SECURITY.md](SECURITY.md) lists every system function, registry key, and file that Headroom uses, along with how releases are made and how to check/verify your download.

## Bugs, ideas, and hardware info

The best way to contact me is by [opening an issue](https://github.com/Riley-Ward/headroom/issues/new/choose) here on GitHub, which requires a free account. Keep in mind that anything you post there is public.

If something is wrong, let me know what Headroom said and what you expected it to say, especially if you know it blamed the wrong issue. The same goes for any features you feel are missing.

If you're willing to, you can also share your hardware info. I can only test on the hardware I have, so this is the best way for me to find out whether Headroom works with AMD, with Arc, and on other laptops in general. To do this, start a game, switch to Headroom, and open the **Hardware** page.

Headroom will then show you the entire report, which includes your laptop's model, its parts, which sensors work, and what they read at that moment. It doesn't include your name, files, programs, or games, and Headroom doesn't send it anywhere. If you're comfortable with sharing it, you can copy it and paste it into the form. Opening the page DOES NOT send anything or save the report to a file.

## Working on the code

If you'd like to know how Headroom works, or want to change something about it, start with [Reading the code](docs/reading-the-code.md). It lists every file, follows one second through the program, explains the short names that the code is full of, and says where to look for the most likely changes. There's also a [system design](docs/system-design.md) with diagrams.

```text
headroom.pyw   Starts Headroom
app/           The program itself
tests/         The tests
tools/         Takes pictures of the window, and builds the downloads
docs/          The two guides above, and the release notes
```

Headroom only uses what comes with Python 3.13, so nothing else needs to be installed.

```powershell
python headroom.pyw --check 15                # the check before a game, as text
python headroom.pyw --watch 60                # follow an open game, as text
python headroom.pyw --probe [file] [--json]   # the hardware report
python headroom.pyw --version
python -m unittest                            # all the tests, about two minutes
```

On Linux, the command is `python3`, and `--check` and `--watch` don't work there yet.

Some of the tests compare Headroom's readings to those of Windows' own tools, so one processor core will be kept busy for a few seconds while they run. Any windows that the tests open are on a hidden desktop, so you shouldn't notice them.

If you're curious about how Headroom comes to its conclusions, `app/rules.py` is the best place to start. Within that file, you can find the criteria for each diagnosis the app gives.

GitHub Actions runs the tests and builds the download; steps for both can be found in [ci.yml](.github/workflows/ci.yml). The Linux download is built by [build_linux.sh](tools/build_linux.sh), which should run on Ubuntu 24.04, since what's built on a newer system doesn't start on an older one.

## License

Headroom is released under the [MIT license](LICENSE). It uses the NVIDIA, Intel, and AMD libraries that come with your graphics driver, none of which are included here. The download also contains the parts of Python that it needs, which have [their own license](https://docs.python.org/3.13/license.html) (`PYTHON-LICENSE.txt` in the download). On Linux, a few other libraries for the window come with it as well, and the `licenses` folder has the license of each one. All product names and copyrights belong to their respective owners; none of the above companies are involved in, associated with, or participating in this project.
