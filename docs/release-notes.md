Headroom 0.1.4 fixes a wrong diagnosis. In one of my own Overwatch sessions, the frame rate was held at 120 fps, but Headroom mostly blamed a single processor core, even though that core was only around 79% busy. The frame rate kept jumping above 120 for a second at a time (up to about 131), and Headroom only recognized a frame cap if the frame rate was nearly flat. It now also recognizes a frame rate that keeps coming back to a common cap and hardly ever drops just below it.

It takes around half a minute of play for Headroom to notice a cap like this, so it may still say something else until then. Games you've already recorded keep the diagnosis they had; only games you play from now on are affected. If Headroom tells you that a frame cap is the limit and you're sure that you don't have one set, please [let me know](https://github.com/Riley-Ward/headroom/issues/new/choose).

Headroom's diagnosis also follows a sudden change within about three seconds now. Before this, it could keep saying that the graphics card was running at full power for a few seconds after its load had already dropped, or blame the processor while you were already in a menu. The same goes for the list of what else is in the way. When it finds a frame cap, it also tells you where to look for it (the game's settings, as well as the NVIDIA app, NVIDIA Control Panel, or AMD Software). On laptops that can switch the screen from one graphics chip to the other, a wrong frame rate could show up for a second right after the switch, which shouldn't happen anymore.

I also rewrote parts of the README and SECURITY.md in order to make them clearer.

## Installing it

1. Download `Headroom-windows-x64.zip` below.
2. Right-click it and choose **Extract All**.
3. Open the `Headroom` folder inside of what you extracted, and run `Headroom.exe`.

If you'd like to replace an older version and keep your reports, copy the `data` folder from the old `Headroom` folder into the new one.

Since Headroom isn't code-signed yet, Windows may say **Windows protected your PC** the first time you run it. If you downloaded the zip from this page, you can click **More info** and then **Run anyway**. If Windows blocks it completely, [the README](https://github.com/Riley-Ward/headroom#if-windows-warns-you) explains what you can do instead.

If you run into a bug, or feel that a feature is missing, you can [let me know here](https://github.com/Riley-Ward/headroom/issues/new/choose).
