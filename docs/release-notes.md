Headroom 0.1.4 fixes a wrong diagnosis. In one of my own Overwatch sessions, the frame rate was held at 120 fps, but Headroom mostly blamed a single processor core, even though that core was only around 79% busy. The frame rate kept jumping above 120 for a second at a time (up to about 131), and Headroom only recognized a frame cap if the frame rate was nearly flat. It now also recognizes a frame rate that keeps coming back to a common cap and hardly ever drops just below it.

It takes around half a minute of play for Headroom to notice a cap like this, so it may still say something else until then. Games you've already recorded keep the diagnosis they had; only games you play from now on are affected. If Headroom tells you that a frame cap is the limit and you're sure that you don't have one set, please [let me know](https://github.com/Riley-Ward/headroom/issues/new/choose).

Headroom's diagnosis also follows a sudden change within about three seconds now. Before this, it could keep saying that the graphics card was running at full power for a few seconds after its load had already dropped, or blame the processor while you were already in a menu. The same goes for the list of what else is in the way. When it finds a frame cap, it also tells you where to look for it (the game's settings, as well as the NVIDIA app, NVIDIA Control Panel, or AMD Software). On laptops that can switch the screen from one graphics chip to the other, a wrong frame rate could show up for a second right after the switch, which shouldn't happen anymore.

Headroom also notices sooner that you've closed a game. Some games keep running in the background for a while after their window has closed (Overwatch did for 17 seconds when I tried it), and Headroom used to wait for that before it finished the report. It now goes by the window, so the report should be there a few seconds after you've closed the game.

There are also a few fixes for laptops that I can't test on myself. On many laptops with an AMD processor (CPU), Windows lists the processor's power under different names than it does with Intel, so Headroom likely couldn't show it; it knows those names now. It's also better at telling an AMD graphics card (GPU) apart from the graphics built into the processor, and it no longer suggests DLSS if you have an AMD or Intel graphics card, since DLSS only works on NVIDIA's. On Windows 10, the advice now points to where the settings are in that version. If you have a laptop with AMD or Windows 10, [sharing your hardware info](https://github.com/Riley-Ward/headroom#bugs-ideas-and-hardware-info) would help me find out whether all of this works.

This version fixes a security issue as well. If there was a folder called `lib` right next to the `Headroom` folder, Headroom would run certain script files from it when it started, so a harmful file that ended up there (from another download, for example) would have been run too. It now only runs its own. All of the earlier versions have this issue, so I'd recommend updating, even if the rest of this doesn't matter to you.

I also rewrote parts of the README and SECURITY.md in order to make them clearer.

## Installing it

1. Download `Headroom-windows-x64.zip` below.
2. Right-click it and choose **Extract All**.
3. Open the `Headroom` folder inside of what you extracted, and run `Headroom.exe`.

If you'd like to replace an older version and keep your reports, copy the `data` folder from the old `Headroom` folder into the new one.

Since Headroom isn't code-signed yet, Windows may say **Windows protected your PC** the first time you run it. If you downloaded the zip from this page, you can click **More info** and then **Run anyway**. If Windows blocks it completely, [the README](https://github.com/Riley-Ward/headroom#if-windows-warns-you) explains what you can do instead.

If you run into a bug, or feel that a feature is missing, you can [let me know here](https://github.com/Riley-Ward/headroom/issues/new/choose).
