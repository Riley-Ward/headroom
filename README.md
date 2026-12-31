# Headroom

Headroom is a small Windows program that lets you easily see what's limiting your laptop's performance in games, rather than having to guess and check.

The idea for it mostly came from being annoyed. In order to get good fps in Overwatch, I was basically tweaking settings in [G-Helper](https://github.com/seerge/g-helper) (things like CPU boost and the power limits), playing for a while to see if anything had improved, and then going back to change something else. Doing it that way might tell you whether a setting helped, but it doesn't tell you what was actually holding the laptop back.

As an example, in one of my own Overwatch sessions the limit was a single processor core for about 90% of the time, while the graphics card was only 46% busy and using well under the power it was allowed. Raising the card's power limit likely wouldn't have done anything, whereas CPU boost was a setting worth looking at.

Though it started out as something just for my own laptop, I've since changed it so that it should be useful on other people's as well.

Headroom can be used both before and during a game. Before you play, it points out anything that's already taking away performance, such as a browser using a lot of video memory or a charger that can't keep up. While you play, it works out what the limit is, whether that's the graphics card, the processor, heat, a power limit, or just a frame cap that was left on. Once you close the game, it also puts together a report that you can look back on.

It's also worth noting that Headroom only reads information. It doesn't change any settings, touch your games, draw anything over them, ask for admin rights, or go online.

![Headroom during a game, showing that one processor core is the limit, what to do about it, and the last five minutes of frame rate](docs/now.png)

*Headroom during a game. The numbers are only sample data, but the orange bar shows that the processor is the limit here.*

## Getting it

Download `Headroom-windows-x64.zip` from the [latest release](https://github.com/Riley-Ward/headroom/releases/latest), right-click it, and choose **Extract All** (your desktop works fine as the place to put it). Then open the `Headroom` folder inside of what you extracted and run `Headroom.exe`, since it won't run properly from inside the zip.

Headroom is made for 64-bit Windows 11. It may work on Windows 10 as well, though I haven't tried it.

Since Headroom never goes online, it can't tell you about updates by itself, but there's a link to the newest version in **Settings**. If you'd like to replace an older version and keep your reports, copy the `data` folder from the old `Headroom` folder into the new one.

### If Windows warns you

The first time you run it, Windows may show a blue box that says **Windows protected your PC**. This is because Headroom is new and isn't code-signed yet (something I'm looking into), and Windows is cautious about programs it hasn't seen on many PCs. If you downloaded the zip from the link above, you can click **More info** and then **Run anyway**.

If Windows blocks it completely, the cause is probably Smart App Control, a Windows 11 feature that only allows programs it recognizes or that have been signed. I wouldn't recommend turning that off just to use Headroom, since you can run the source instead.

### Running the source

This is also a good option if you'd rather not run a program from someone you don't know, which is completely understandable. The only thing you need is 64-bit [Python 3.13](https://www.python.org/downloads/):

```powershell
git clone https://github.com/Riley-Ward/headroom
cd headroom
python headroom.pyw
```

If you don't have Git, you can click **Code** and then **Download ZIP** at the top of this page, unzip it, and double-click `headroom.pyw`.

## Using it

Start Headroom, and then start your game. Headroom can be minimized in the meantime, and it should find most games on its own. After giving the game 30 seconds to load, it shows you what the limit is, as well as what you can do about it.

The **Now** page is the main one. Before a game it shows anything that might get in the way, and during a game it shows what's limiting it. If you Alt-Tab out of the game to check, the last result stays on screen, since readings from the desktop wouldn't tell you much about the game itself.

The **Programs** page shows what everything else on your PC is using. If Headroom doesn't recognize your game (which is more likely with less common ones), this is also where you can point at it and click **This is my game**.

The **Reports** page keeps a report for every game that lasted more than a minute, each of which opens in your browser. The **Compare** option puts two of them side by side, which is useful for seeing whether changing a setting actually did anything.

If you've played the same game before, its report also tells you what was set differently since last time, as well as whether the frame rate changed by more than it already does within a single game (since one match can run at half the rate of another, a small difference usually doesn't mean much). Both games need to have lasted for more than about five minutes in order for this to work.

The **Hardware** page lists what's in your laptop, which of its sensors Headroom is able to read, and what they said when you opened the page. It's also where you can copy all of that if you'd like to [share it with me](#bugs-ideas-and-hardware-info).

Lastly, **Settings** has the light and dark themes, as well as the location of your reports.

Throughout the program, orange represents the processor and blue represents the graphics card. On the Now page, the usage bars stay gray until something reaches its limit, so any color there is worth paying attention to.

## What it looks for

There are a number of things that can limit a game, some of them more obvious than others.

For the graphics card, Headroom looks at whether it's fully used, at its power limit, too hot, out of video memory, held back by the laptop, or switched off, as well as whether the game is even running on it in the first place. If it says that the card is fully used, that's actually a good sign, since it means nothing else seems to be holding the card back.

For the processor, it looks at whether one core (or all of them) is full, along with heat, power limits (only if you use G-Helper), a capped speed, and boost being turned off. Headroom also tells you if only one of your memory slots is in use, since this slows down games that wait for the processor.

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

### If you use G-Helper

Since tweaking G-Helper is what led me to make this in the first place, Headroom works with it directly. By reading G-Helper's settings file (it never changes anything in it), Headroom can tell when a mode is slowing your game down, as well as which of your other modes would likely do better. If you don't use G-Helper, or don't have an ASUS laptop at all, nearly everything else works the same, but Headroom can't see which mode your laptop is in or how much power that mode gives the processor. Because of this, when the processor is what's holding a game back, it suggests trying the fastest mode in your laptop's own app (in case a quieter one is the reason), rather than telling you which setting to change.

The Overwatch session I mentioned earlier also shows the tradeoff that comes with CPU boost. In my Balanced mode, which has it turned off, the slowest moments were around 128 fps. After switching to Turbo, which has it turned on, they were around 182 fps, but the processor's highest temperature also went from 84 to 99 °C. This shouldn't be taken as a proper benchmark though, since Turbo changes more than just CPU boost and I wasn't playing the same scene both times.

## Good to know

There are a few limitations to keep in mind:

- The frame rate is only an estimate. Since it's measured once a second, very short stutters won't show up, and the extra frames from DLSS or FSR Frame Generation are counted as well. The game also has to fill the screen (either fullscreen or borderless) for it to be measured at all.
- The processor temperature is approximate, as it comes from a sensor on the motherboard rather than the processor itself. Reading the exact temperature would require a driver with admin rights, which I wanted to avoid.
- Many laptops don't report how hot the video memory gets. If that happens to be the reason a card is slowing down, Headroom has no way of seeing it.
- If you update your graphics driver while Headroom is open, you should restart it afterwards, since it may miss some of the card's readings until then.
- On battery, some of the graphics card's readings may be blank. This is intentional, as Headroom leaves the card alone when nothing is using it in order to let it sleep and save power.

## Anti-cheat

So far, Overwatch is the only game with anti-cheat that I've used Headroom with, and I haven't had any problems.

Headroom avoids the things that anti-cheat software usually has an issue with: it has no driver, doesn't open or read the game's process, and doesn't inject anything or draw over the game. Despite this, no anti-cheat company has approved it (or has likely even heard of it), so I can't guarantee anything.

| Anti-cheat | Games | Tried? |
|---|---|---|
| Blizzard | Overwatch | Yes, no problems so far |
| VAC, Easy Anti-Cheat, BattlEye, RICOCHET, EA Javelin | Counter-Strike 2, Fortnite, Apex Legends, Rainbow Six Siege, Call of Duty, Battlefield, and others | Not yet |
| Riot Vanguard, FACEIT | Valorant, League of Legends, FACEIT matches | Not yet. These are the strictest, so close Headroom before you play |

If you'd rather be safe, you can still use the check before a game and then close Headroom before you start playing.

## Your data

Everything Headroom saves stays on your PC, in a folder named `data` next to the program. If it can't write to that folder, or if it was started from a temporary one, it uses `%LOCALAPPDATA%\Headroom\data` instead (**Settings** shows which of the two is in use). To remove Headroom, delete its folder, as well as `%LOCALAPPDATA%\Headroom` if it exists.

If you'd like to verify any of this for yourself, [SECURITY.md](SECURITY.md) lists every Windows function, registry key, and file that Headroom uses, along with how releases are made and how to check your download.

## Bugs, ideas, and hardware info

The best way to contact me is by [opening an issue](https://github.com/Riley-Ward/headroom/issues/new/choose) here on GitHub, which requires a free account. Keep in mind that anything you post there is public.

If something is wrong, let me know what Headroom said and what you expected it to say, especially if it blamed the wrong part. The same goes for any features you feel are missing.

If you're willing to, you can also share your hardware info. I can only test on the hardware I have, so this is probably the best way for me to find out whether Headroom works with AMD, with Arc, and on other laptops in general. To do this, start a game (if you can), switch to Headroom, and open the **Hardware** page.

Headroom will then show you the entire report, which includes your laptop's model, its parts, which sensors work, and what they read at that moment. It doesn't include your name, files, programs, or games, and Headroom doesn't send it anywhere. If you're comfortable with sharing it, you can copy it and paste it into the form.

## Working on the code

Headroom only uses what comes with Python 3.13, so nothing else needs to be installed.

```powershell
python headroom.pyw --check 15                # the check before a game, as text
python headroom.pyw --watch 60                # follow an open game, as text
python headroom.pyw --probe [file] [--json]   # the hardware report
python headroom.pyw --version
python -m unittest                            # all the tests, about a minute
```

Some of the tests compare Headroom's readings to those of Windows' own tools, so one processor core will be kept busy for a few seconds while they run. Any windows that the tests open are on a hidden desktop, so you shouldn't notice them.

| File | What it does |
|---|---|
| `app/winapi.py`, `app/vendors.py`, `app/sticks.py` | Read Windows, NVIDIA, Intel, AMD, and the memory sticks |
| `app/ghelper.py` | Reads G-Helper's settings |
| `app/sampler.py` | Takes one reading of everything per second |
| `app/games.py` | Works out which program is the game |
| `app/rules.py` | Decides what the limit is, and what to say about it |
| `app/session.py` | Records a game and sums it up |
| `app/report.py`, `app/report.html`, `app/since.py`, `app/compare.py` | Write the reports and comparisons |
| `app/probe.py` | The hardware report |
| `app/ui.py`, `app/ink.py`, `app/look.py` | The window, its chart, and its colors |

If you're curious about how Headroom comes to its conclusions, `app/rules.py` is probably the best place to start. GitHub Actions runs the tests and builds the download, and the steps for both can be found in [ci.yml](.github/workflows/ci.yml).

## License

Headroom is released under the [MIT license](LICENSE). It uses the NVIDIA, Intel, and AMD libraries that come with your graphics driver, none of which are included here. The download also contains the parts of Python that it needs, which have [their own license](https://docs.python.org/3.13/license.html) (`PYTHON-LICENSE.txt` in the zip). All product names belong to their respective owners, and none of these companies are involved with this project.
