# Headroom

Headroom is a small Windows program that shows you what's limiting your laptop's performance in games, so you don't have to guess.

I made it because I was annoyed. Getting good fps in Overwatch meant tweaking things in [G-Helper](https://github.com/seerge/g-helper), like CPU boost and the power limits, and basically guessing and checking: change something, play a bit, see if it helped, try something else. I just wanted to see what was actually holding my laptop back.

In one of my sessions, it turned out to be a single processor core. That was the limit for about 90% of the time I played, while the graphics card sat at 46% and wasn't even using all the power it was allowed. So giving the card a higher power limit wouldn't have done anything. CPU boost was the setting worth looking at.

It started as something just for my own laptop, and I've since cleaned it up so it should be useful on other people's too.

If you open it before you play, it tells you when something is already in the way, like a browser sitting on your video memory or a charger that can't keep up. Leave it running and it works out what's limiting the game: the graphics card, the processor, heat, a power limit, or maybe just a frame cap you forgot about. When you quit the game, you get a report to look through.

All it does is look. It won't change your settings, touch your games, ask for admin rights, draw anything over the game or go online.

![Headroom during a game, showing that one processor core is the limit, what to do about it, and the last five minutes of frame rate](docs/now.png)

*This is what it looks like during a game. The numbers are made up, but orange means the processor is the problem here.*

## Getting it

Download `Headroom-windows-x64.zip` from the [latest release](https://github.com/Riley-Ward/headroom/releases/latest), unzip it into a normal folder and run `Headroom.exe`. There's no installer. Just don't start it from inside the zip.

It's made for 64-bit Windows 11. Windows 10 might work too, but I haven't tried it.

### If Windows warns you

The first time you run it, you may get a blue box that says **Windows protected your PC**. I know that's not a great first impression. Windows does it with programs it hasn't seen on many PCs, and Headroom is brand new and not code-signed yet (I'm looking into it). If you got the zip from the link above, click **More info** and then **Run anyway**.

If Windows won't let you run it at all, that's probably Smart App Control, which blocks programs it doesn't recognize. Please don't turn that off just for this. Run the source instead, which is the next section.

### Running the source

You can also do this if you'd rather not run a download from someone you don't know, which is fair enough. All you need is 64-bit [Python 3.13](https://www.python.org/downloads/):

```powershell
git clone https://github.com/Riley-Ward/headroom
cd headroom
python headroom.pyw
```

If you don't have Git, click **Code** and then **Download ZIP** at the top of this page, unzip it, and double-click `headroom.pyw`.

## Using it

Start Headroom, start your game, and minimize Headroom if you like. It finds most games by itself. It gives the game 30 seconds to load, then tells you what the limit is and what you could do about it.

You'll spend most of your time on the **Now** page. Before a game it shows what's in the way, and during one it shows what's limiting it. When you Alt-Tab out to check, it holds on to the last result from the game, since what your PC does on the desktop isn't what you came to see.

**Programs** shows what everything else on your PC is using. It's also where you go if Headroom didn't notice your game: point at it in the list and click **This is my game**.

**Reports** has a report for every game you played for more than a minute, and they open in your browser. If you've changed a setting and want to know whether it did anything, **Compare** puts two of them side by side.

**Settings** has the light and dark themes, the folder your reports are in, and a list of what Headroom can read on your PC.

The colors mean the same thing everywhere: orange is the processor and blue is the graphics card. On the Now page, a bar stays grey until that part is actually at its limit, so if you see color, that's where to look.

## What it can spot

For the **graphics card**, it can tell whether it's fully used, at its power limit, too hot, out of video memory, held back by the laptop, or switched off. It also notices when the game is running on the wrong graphics chip. A fully used card is good news, by the way. It means nothing else is getting in its way.

For the **processor**, it looks for one core or all of them being full, heat, power limits, a capped speed, and boost being turned off.

Then there's everything around those: playing on battery, a weak charger, a quiet or power-saving mode, a frame cap, a screen that isn't running at its top refresh rate, low memory, a busy drive, slow drivers, and other programs hogging the PC.

Sometimes nothing stands out. When that happens Headroom says the cause is unclear, because I'd rather have it admit that than guess.

## Will it work on my laptop?

It should. The basics work with any graphics hardware, and how much more you get depends on what the driver is willing to share. So far I've only been able to test it on an ASUS laptop with an RTX 5080 and Intel's built-in graphics.

| Graphics | What you get | Tested? |
|---|---|---|
| NVIDIA | Everything: load, power and its limit, temperature, clock, video memory | Yes |
| Intel, built into the processor | Load, power and clock. Video memory isn't shown, because it's shared with the rest of the PC | Yes |
| Intel Arc cards | Load, power and its limit, temperature, clock and video memory | Not yet |
| AMD cards | Load, power, temperature, clock and video memory, but not the power limit or why a card slows down | Not yet |
| AMD, built into the processor | Load, power, temperature and clock. No video memory, for the same reason as Intel | Not yet |
| Anything else | Load and video memory, from Windows itself | Partly |

The AMD and Arc support is based on what those companies publish about their drivers, and I don't have either one to try it on. It could work perfectly or be off in some way I can't see from here. If you have one, [sending me your hardware info](#bugs-ideas-and-hardware-info) would help a lot.

### If you use G-Helper

G-Helper is a control app for ASUS laptops, and since tweaking it is what got me started on this, Headroom knows about it. It reads G-Helper's settings file, so it can tell you when a mode is slowing your game down and which of your other modes would do better. It never changes anything in there, and everything else works fine without G-Helper.

That same Overwatch session shows what CPU boost can do. My Balanced mode has it turned off, and the slowest moments were around 128 fps. After I switched to Turbo, which has it on, they were around 182. The processor also went from 84 to 99 °C, so it isn't a free win. Turbo also changes more than just boost, and it wasn't the same scene both times, so don't take the exact numbers too seriously.

## Good to know

- The frame rate is an estimate. Headroom counts once a second, so you won't see very short stutters, and the extra frames from DLSS or FSR Frame Generation get counted too. It also needs the game to fill the screen, in fullscreen or borderless.
- The processor temperature is only roughly right, because it comes from a sensor on the motherboard. Getting the exact one takes a driver with admin rights, and I didn't want Headroom to need that.
- Some heat is invisible. A lot of laptops don't report how hot the video memory is, and that can be the reason a card slows down.
- If you update your graphics driver, restart Headroom afterwards. Until you do, it may miss some of the card's readings.
- On battery, you may see blanks for the graphics card. Headroom leaves a card alone when nothing is using it, so that it can sleep and save power. The numbers come back once something uses it.

## Anti-cheat

I've played Overwatch with Headroom running and haven't had any problems. That's the only game with anti-cheat I've tried so far.

It should be a pretty boring program as far as anti-cheat is concerned. It has no driver, it doesn't open or read the game's process, and it doesn't inject anything or draw over the game. But no anti-cheat company has approved it, so I can't promise anything.

| Anti-cheat | Games | Tried? |
|---|---|---|
| Blizzard | Overwatch | Yes, no problems so far |
| VAC, Easy Anti-Cheat, BattlEye, RICOCHET, EA Javelin | Counter-Strike 2, Fortnite, Apex Legends, Rainbow Six Siege, Call of Duty, Battlefield and others | Not yet |
| Riot Vanguard, FACEIT | Valorant, League of Legends, FACEIT matches | Not yet. These are the strictest, so close Headroom before you play |

If you'd rather not risk your account, run the check before your game and then close Headroom. You still get that half of it.

## Your data

Everything stays on your PC, in a folder called `data` next to the program. If Headroom can't write there, or you started it from a temporary folder, it uses `%LOCALAPPDATA%\Headroom\data` instead. **Settings** tells you which one it's using.

To get rid of Headroom, delete its folder, and `%LOCALAPPDATA%\Headroom` if you have one. There's nothing else to clean up.

You don't have to take my word for any of this. [SECURITY.md](SECURITY.md) lists every Windows function, registry key and file it uses, along with how releases are made and how to check your download.

## Bugs, ideas and hardware info

The best way to reach me is to [open an issue](https://github.com/Riley-Ward/headroom/issues/new/choose) here on GitHub. You need a free account, and what you post there is public.

If something's broken, tell me what Headroom said and what you expected. I especially want to hear about it if it blamed the wrong thing, because that's the one job it has. If there's something you wish it did, tell me that too.

You can also help by sharing your hardware info. I can only test on what I own, so this is how I'll find out whether it works on AMD, on Arc, and on laptops I've never touched. Start a game if you can, switch to Headroom, and go to **Settings**, then **Share your hardware info**.

You'll see the whole report before you do anything with it: your laptop's model, its parts, which sensors work, and what they read at that moment. Your name, files, programs and games aren't in it. Headroom doesn't send it anywhere, so if you're happy with it, copy it and paste it into the form yourself.

## If you want to work on the code

It only uses what comes with Python 3.13, so there's nothing else to install.

```powershell
python headroom.pyw --check 15                # the check before a game, as text
python headroom.pyw --watch 60                # follow an open game, as text
python headroom.pyw --probe [file] [--json]   # the hardware report
python headroom.pyw --version
python -m unittest                            # all the tests, about a minute
```

The tests will keep one processor core busy for a few seconds. That's on purpose: they compare Headroom's readings with what Windows' own tools say. The ones that open windows do it on a hidden desktop, so they won't get in your way.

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

If you're wondering why it decided something, start with `app/rules.py`. GitHub runs the tests and builds the download, and the steps are in [ci.yml](.github/workflows/ci.yml).

## License

[MIT](LICENSE), so do what you like with it. Headroom uses the NVIDIA, Intel and AMD libraries that came with your graphics driver and doesn't include any of them. The product names belong to their owners, and none of those companies has anything to do with this project.
