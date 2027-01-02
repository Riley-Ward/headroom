Headroom 0.1.5 is the first version that also runs on Linux, with a download of its own. It's still an early version there, but it finds the limit in the same way as on Windows, and makes the same kind of report once you close the game. For Windows, this release mostly fixes mistakes in the diagnosis and in the reports, and makes the window a bit easier to use.

## The Linux version

So far, it has only run next to real games on two PCs, both with CachyOS, an Intel processor (CPU), and an NVIDIA card. One is a Lenovo Legion 5 with an RTX 5070, which ran Headroom from the source next to Elden Ring, and the other is a desktop PC with an RTX 4070, which used the download. Everything else has only been tested on virtual machines with a stand-in for a game, so I'd treat what it says with a bit more caution than on Windows, at least for now.

There are also some differences to know about before you try it. Only games from Steam are found automatically, so for any others (such as those from Lutris or Heroic), you have to click **This is my game** on the **Programs** page once. NVIDIA cards are the only graphics cards (GPUs) that it can read so far; with AMD or Intel graphics, you'd still get the frame rate and the processor's readings, but Headroom often can't tell what the limit is. It also can't see settings that were made with programs like G-Helper. [The README](https://github.com/Riley-Ward/headroom#what-is-different-on-linux) lists the rest of the differences.

As on Windows, Headroom only reads information and never goes online. It doesn't need your password either, and won't start if you run it with `sudo`. If you try it, [sharing your hardware info](https://github.com/Riley-Ward/headroom#bugs-ideas-and-hardware-info) would help a lot, since that's the best way for me to find out whether it works on other laptops.

## Fixes for frame caps, drops, and very fast games

These fixes, as well as the changes to the reports and the window below, are in both versions.

If you Alt-Tabbed out of a game with a frame cap, Headroom could blame a single processor core for a while after you came back. It needs about 15 seconds with the game in front to be sure of a cap, and each look at another window started those over, so in a short game, the wrong diagnosis could make up a large part of the report. It now says that a frame cap is probably the limit after a few steady seconds, or that it's still reading if it isn't sure yet. If your game sits at 60 fps, the advice also mentions that some games, such as Elden Ring, never go above that, whatever you set.

The list of the biggest drops in a report was also missing some real ones. This happened in games with a frame cap, if the drop only lasted for a few seconds, as well as in games that spent about half of their time or more in menus. It can still happen if menus take up more than about three quarters of the time, since Headroom can't tell those apart from a game that simply runs at a cap. In addition, the chart sometimes marked the second before a drop rather than the drop itself, which it doesn't do anymore.

The other fixes come from one of my own games, a light one that ran at 1,000 to 2,000 fps on a 360 Hz screen. Frame rates of 2,000 and up were missing from the chart and the average, and when the graphics card was at its power limit without being fully busy, Headroom said that the cause was unclear. It now names the power limit in most of those cases. It also suggested lowering settings for more frames, even though the screen couldn't have shown them, so once a game runs at twice your screen's highest refresh rate or more, it now says that nothing needs changing (problems such as heat are still pointed out). Lastly, if a game at a frame cap keeps a processor core busy, short hitches could make Headroom blame that core instead of the cap, which should now happen far less often.

If you open an older report in Headroom, its drops are corrected as well, and if the game ran far faster than your screen, the report now says so. Which limit it names stays the way it was recorded though, so the fixes for Alt-Tab, hitches, and the power limit only affect games that you play from now on. Frame rates that were left out of an older recording can't be brought back either.

## Reports and the window

If something like a crash damages the recording of a game, Headroom no longer deletes it, and in most cases it can still make a report from it. Printed reports now show every column of the data and need far fewer pages (this has only been checked in Edge).

While you're looking at Headroom with the game in the background, the numbers above the chart now show the last seconds of the game, rather than those of the desktop. On the **Reports** page, you can sort by game or by main finding, and the links for comparing two reports stay in sight while you scroll. A saved comparison also has the names of its games in its file name. Lastly, there are a few short hints in the window, such as how to correct Headroom if it follows something that isn't a game, and **Settings** lists the keys that you can use.

Before a game, Headroom also no longer asks you to fix the graphics card's load if the card is practically idle. Idle cards slow themselves down so much that drawing a large desktop can look like a lot of work; on one PC, it showed 37% load, even though the card only used 23 of its 200 W.

Most of this was tested with made-up games and a few of my recorded Overwatch sessions, rather than while playing. If something seems wrong, please [let me know](https://github.com/Riley-Ward/headroom/issues/new/choose).

If you'd like to know how Headroom works, or want to change something about it, there's now [a guide to the code](https://github.com/Riley-Ward/headroom/blob/main/docs/reading-the-code.md), as well as a [system design](https://github.com/Riley-Ward/headroom/blob/main/docs/system-design.md) that was started by [apramodk](https://github.com/apramodk).

## Installing it on Windows

1. Download `Headroom-windows-x64.zip` below.
2. Right-click it and choose **Extract All**.
3. Open the `Headroom` folder inside of what you extracted, and run `Headroom.exe`.

If you'd like to replace an older version and keep your reports, copy the `data` folder from the old `Headroom` folder into the new one. Version 0.1.3 and the ones before it have a security issue that was fixed in 0.1.4, so I'd recommend updating if you still use one of those.

Since Headroom isn't code-signed yet, Windows may say **Windows protected your PC** the first time you run it. If you downloaded the zip from this page, you can click **More info** and then **Run anyway**. If Windows blocks it completely, [the README](https://github.com/Riley-Ward/headroom#if-windows-warns-you) explains what you can do instead.

## Installing it on Linux

1. Download `Headroom-linux-x64.tar.gz` below.
2. Open a terminal in the folder that you downloaded it to, and run these two commands:

```bash
tar xf Headroom-linux-x64.tar.gz
./Headroom/headroom
```

Leave the terminal open while you play, since Headroom closes along with it. You don't have to install anything else, but it does need a 64-bit Intel or AMD processor and a fairly recent system, such as Arch, CachyOS, Fedora 39, Ubuntu 24.04, Debian 13, or anything newer than those.

If you run into a bug, or feel that a feature is missing, you can [let me know here](https://github.com/Riley-Ward/headroom/issues/new/choose).
