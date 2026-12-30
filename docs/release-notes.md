Headroom 0.1.2 is a better fit for laptops that don't use [G-Helper](https://github.com/seerge/g-helper), and it gives the hardware info a tab of its own, since that used to be behind a small link in Settings that was easy to miss.

If G-Helper isn't running, Settings no longer has an empty section for its modes, and the check before a game doesn't mention it anymore. The advice has changed a little as well. Headroom can only read the processor's power limit through G-Helper, so without it, a quiet performance mode looks the same as a processor that's simply full. Because of this, when the processor is the limit, Headroom now also suggests trying the fastest mode in your laptop's own app (unless the battery is draining or can't be read). If you do use G-Helper, all of this works the same as before.

The new **Hardware** tab is between Reports and Settings, and it shows the same report as before. The list of what Headroom is able to read is part of that report, so it's no longer in Settings as well. If you'd like to share the report with me, you can copy it there, and Headroom still doesn't send it anywhere. If you use the keyboard shortcuts, Ctrl+4 now opens Hardware, and Settings has moved to Ctrl+5.

Since I still only have my own ASUS laptop to test on, the changes for other laptops have only been checked with made-up readings. If something seems off on yours, please let me know, and if you're willing to share your hardware info in [this form](https://github.com/Riley-Ward/headroom/issues/new?template=hardware.yml), that would be a big help too.

## Installing it

1. Download `Headroom-windows-x64.zip` below.
2. Right-click it and choose **Extract All**.
3. Open the `Headroom` folder inside of what you extracted, and run `Headroom.exe`.

If you'd like to replace an older version and keep your reports, copy the `data` folder from the old `Headroom` folder into the new one.

Since Headroom isn't code-signed yet, Windows may say **Windows protected your PC** the first time you run it. If you downloaded the zip from this page, you can click **More info** and then **Run anyway**. If Windows blocks it completely, [the README](https://github.com/Riley-Ward/headroom#if-windows-warns-you) explains what you can do instead.

If you run into a bug, or feel that a feature is missing, you can [let me know here](https://github.com/Riley-Ward/headroom/issues/new/choose).
