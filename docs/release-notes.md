Headroom 0.1.1 is a small update that changes where your reports are kept if Headroom was installed with winget (the installer that comes with Windows 11), in order to prepare for making it available there. If you downloaded 0.1.0 from this page, everything else works the same, so there's no need to update.

When winget upgrades or removes a program like Headroom, it deletes the program's entire folder, which is also where Headroom would normally keep your reports and settings. Because of this, a copy that was installed with winget now keeps them in `%LOCALAPPDATA%\Headroom\data` instead. For any other copy, they stay in the `data` folder next to the program.

## Installing it

1. Download `Headroom-windows-x64.zip` below.
2. Right-click it and choose **Extract All**.
3. Open the `Headroom` folder inside of what you extracted, and run `Headroom.exe`.

If you'd like to replace an older version and keep your reports, copy the `data` folder from the old `Headroom` folder into the new one.

Since Headroom isn't code-signed yet, Windows may say **Windows protected your PC** the first time you run it. If you downloaded the zip from this page, you can click **More info** and then **Run anyway**. If Windows blocks it completely, [the README](https://github.com/Riley-Ward/headroom#if-windows-warns-you) explains what you can do instead.

If you run into a bug, or feel that a feature is missing, you can [let me know here](https://github.com/Riley-Ward/headroom/issues/new/choose).
