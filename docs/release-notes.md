Headroom 0.1.3 compares each game with the last time you played it. The report now tells you what was set differently since then (the G-Helper mode, processor boost, the graphics driver, or your screen's refresh rate, for example), as well as whether the frame rate changed by more than it already does within a single game. It won't say that a setting is the reason for a difference, since another map or scene can change the frame rate just as much. Both games need to have lasted for more than about five minutes in order for this to work, and since Headroom can't see the game's own settings, you'd still have to keep those in mind yourself. Reports from older versions get the comparison as well, once you open them in Headroom.

There are also two new things that it looks for. If only one of your memory slots is in use, Headroom now tells you, since this slows down games that wait for the processor. It also notices when your graphics card draws the game, but the screen runs through the processor's built-in graphics. This can cost a few frames (mostly at high frame rates), so Headroom suggests what you could try instead.

In order to know about your memory, Headroom reads a list that Windows gets from your laptop's firmware. That list can also contain serial numbers, which Headroom skips, and [SECURITY.md](https://github.com/Riley-Ward/headroom/blob/main/SECURITY.md) says exactly what it uses.

Aside from that, Headroom is better at telling games apart from other programs, such as benchmarks, video players, and remote desktops. If you use G-Helper and have set a fan curve of your own, Headroom no longer suggests Turbo for its stronger fans, and suggests a steeper curve instead. **Settings** also has a link to the newest version now, since Headroom never goes online and can't tell you about updates by itself.

Since I still only have my own ASUS laptop to test on, and neither of them has come up on it yet, these two new warnings have only been checked with made-up readings so far. If something seems off on yours, please let me know, and if you're willing to share your hardware info in [this form](https://github.com/Riley-Ward/headroom/issues/new?template=hardware.yml), that would be a big help too.

## Installing it

1. Download `Headroom-windows-x64.zip` below.
2. Right-click it and choose **Extract All**.
3. Open the `Headroom` folder inside of what you extracted, and run `Headroom.exe`.

If you'd like to replace an older version and keep your reports, copy the `data` folder from the old `Headroom` folder into the new one.

Since Headroom isn't code-signed yet, Windows may say **Windows protected your PC** the first time you run it. If you downloaded the zip from this page, you can click **More info** and then **Run anyway**. If Windows blocks it completely, [the README](https://github.com/Riley-Ward/headroom#if-windows-warns-you) explains what you can do instead.

If you run into a bug, or feel that a feature is missing, you can [let me know here](https://github.com/Riley-Ward/headroom/issues/new/choose).
