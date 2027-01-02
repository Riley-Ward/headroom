Headroom 0.1.6 gives advice that fits desktop PCs as well. Until now, it treated every PC like a laptop, so it could tell you to lift it or to check the original charger. Any PC without a battery now counts as a desktop PC, and gets advice about things like dust and power cables instead (what it says on a laptop hasn't changed).

On a desktop PC with an NVIDIA card, it also compares the card's power limit with its normal one, rather than with the highest one that it can be set to. That one is only there for overclocking, so a card that nobody had changed could get a warning about a low power limit. If somebody did lower the limit, Headroom still says so. Older reports get the new advice once you open them, but their power limit is still compared with the highest one, since the normal one wasn't recorded back then.

In reports, a drop right next to a menu now has its real start and length (the menu's seconds used to count as part of it), and a slow stretch just before a menu is no longer left out. Headroom also no longer says that nothing needs changing in a very fast game if a longer part of it was slow.

Without a frame rate, Headroom can't tell a busy processor core from a frame cap. It only said so at the top of a report and in its explanation, and now the lists, the comparison and the chart say it as well.

On Linux, a second window of the same program (such as a video) could replace the game's frame rate, so the game's own window now comes first.

There are also a few smaller fixes: the frame rate no longer jumps for a second when Windows reassigns a screen, a damaged file no longer breaks the Reports page, an empty recording no longer replaces a report, and the list of reports stays in place when you compare two of them.

## Installing it on Windows

1. Download `Headroom-windows-x64.zip` below.
2. Right-click it and choose **Extract All**.
3. Open the `Headroom` folder inside of what you extracted, and run `Headroom.exe`.

If you'd like to replace an older version and keep your reports, copy the `data` folder from the old `Headroom` folder into the new one. Version 0.1.3 and the ones before it have a security issue that was fixed in 0.1.4, so I'd recommend updating if you still use one of those.

Since Headroom isn't code-signed yet, Windows may say **Windows protected your PC** the first time you run it. If you downloaded the zip from this page, you can click **More info** and then **Run anyway**. If Windows blocks it completely, [the README](https://github.com/Riley-Ward/headroom#if-windows-warns-you) explains what you can do instead.

## Installing it on Linux

If you already have an older version, rename its `Headroom` folder first, so that the files of both don't get mixed. If you'd like to keep your reports, copy the `data` folder from it into the new one afterwards.

1. Download `Headroom-linux-x64.tar.gz` below.
2. Open a terminal in the folder that you downloaded it to, and run these two commands:

```bash
tar xf Headroom-linux-x64.tar.gz
./Headroom/headroom
```

Leave the terminal open while you play, since Headroom closes along with it. You don't have to install anything else, but it does need a 64-bit Intel or AMD processor and a fairly recent system, such as Arch, CachyOS, Fedora 39, Ubuntu 24.04, Debian 13, or anything newer than those.

If you run into a bug, or feel that a feature is missing, you can [let me know here](https://github.com/Riley-Ward/headroom/issues/new/choose).
