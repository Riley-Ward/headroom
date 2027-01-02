"""What `rules` says differently on Linux. The findings are the same, but the settings that help have other names and places there.

As in `rules`, these are pure functions over samples and facts, so all of it is tested on any system.
"""
import re

FAST = "Performance", "Maximum power"                   # the laptop's power modes with nothing to gain above them
SURE = 10                                               # seconds without a window, until a game surely draws elsewhere
DISPLAYS = "System Settings > Display & Monitor", "Settings > Displays", "your desktop's display settings"           # in KDE, GNOME, and others
KNOWN = {                                               # names have 15 letters at most
    "linux kernel": "with its drivers", "kwin_wayland": "KDE drawing the desktop", "kwin_x11": "KDE drawing the desktop",
    "plasmashell": "KDE's desktop", "gnome-shell": "GNOME's desktop", "xwayland": "windows of older programs", "xorg": "draws the desktop",
    "baloo_file": "KDE indexing files for search", "baloo_file_extr": "KDE indexing files for search",
    "localsearch-3": "GNOME indexing files for search", "tracker-miner-f": "GNOME indexing files for search",
    "packagekitd": "installing updates", "pacman": "installing programs", "pamac-daemon": "installing programs",
    "steamwebhelper": "Steam's window", "fossilize_repla": "Steam preparing shaders", "obs": "OBS recording or streaming",
}
SYSTEM = {"linux kernel", "kwin_wayland", "kwin_x11", "plasmashell", "gnome-shell", "xwayland", "xorg", "systemd", "pipewire", "wireplumber"}
ENDS = {"baloo_file", "baloo_file_extr", "localsearch-3", "tracker-miner-f", "packagekitd", "pacman", "pamac-daemon", "fossilize_repla"}       # by themselves

from .rules import SAVING, chip, gb, med, vals          # noqa: E402 (on Linux, that file wants the names above)


def _where(facts, kde, gnome, other):
    """The way to a setting on this desktop."""
    desktop = (facts.get("desktop") or "").lower()
    return kde if "kde" in desktop else gnome if "gnome" in desktop else other


def _laptop(ss):
    """A PC without a battery has no charger and no battery icon either."""
    return not ss or bool(vals(ss, "batt"))


def faster(facts, laptop=True):
    """How to choose the fastest power mode, as the middle of a sentence, or "" if it's on already."""
    if facts.get("power_mode") in FAST:
        return ""
    key, other = facts.get("mode_key"), "in your desktop's power settings"
    return "choose Performance %s%s" % (
        _where(facts, "under the battery icon in the system tray" if laptop else other, "in Settings > Power", other),
        ", or press %s until it's on" % key if key else "")


def _elsewhere(ss):
    """Was the game started by something other than Steam? If nothing tells, Steam is the best guess."""
    return any(s.get("game") and s["game"].get("steam", "") is None for s in ss)


PREFIX = "(Lutris calls this Command prefix, and Heroic Wrapper command)"               # as both name it in their settings


def _one_game(ss, facts):
    """CachyOS brings a small program that does it for as long as a game runs."""
    if not (facts.get("linux") or "").startswith("CachyOS"):
        return ""
    return " To use it only while a game runs, put %s." % (
        "game-performance in front of the game's command " + PREFIX if _elsewhere(ss) else "game-performance %command% into the game's launch options in Steam")


def faster_mode(ss, facts):
    """For a processor that holds the game back; it follows other advice. A draining battery would only be empty sooner."""
    how = faster(facts)
    if not how or not vals(ss, "batt") or sum(vals(ss, "batt_w")) <= -3 * len(vals(ss, "batt_w")):
        return ""
    now = facts.get("power_mode")
    return " %s can also hold the processor back, so %s." % ("The laptop's power mode (%s)" % now if now else "A quiet power mode", how) + _one_game(ss, facts)


def close_cpu(names):
    """What to do about programs that keep the processor busy; the busiest one is first."""
    if names and names[0] in ENDS:
        return "This ends by itself: let it finish, or play later. Close the other apps you don't need."
    if names and all(n in SYSTEM for n in names):
        return "This is the system itself; restarting the PC often clears it."
    return "Close the ones you don't need before you play."


OLDER = re.compile(r"\bGTX\b|\bRTX 20[678]0\b")       # NVIDIA's cards from before Dynamic Boost; the RTX 2050 is a later one


def _faster_card(facts, laptop):
    """The same as a whole sentence, for a card that could do with more power."""
    how = faster(facts, laptop)
    return how and how[0].upper() + how[1:] + (", with the original charger." if laptop else ".")


def more_watts(ss, facts, lim):
    """How to give the graphics card more power."""
    laptop = _laptop(ss)
    said = _faster_card(facts, laptop)
    service = laptop and facts.get("gpu_vendor") == 0x10DE and facts.get("dynamic_boost") is False and not OLDER.search(facts.get("gpu_name") or "")
    if service:                                         # Windows' driver does this by itself
        return said + " " * bool(said) + "NVIDIA's Dynamic Boost can raise the limit%s (RTX 30 and newer), but its service isn't " % (" too" if said else "") + (
            "set up on this system. NVIDIA's driver manual explains how, under \"Dynamic Boost on Linux\"." if facts.get("boost_service") is False else
            "running. To start it for good: sudo systemctl enable --now nvidia-powerd")
    return said + _one_game(ss, facts) if said else (
        "The laptop is already in its fastest usual power mode (%s), so the laptop itself is holding the card at %.0f W. "
        "Heat, a busy processor or a weak charger can cause this." if laptop else
        "This PC is already in its fastest usual power mode (%s), so the card holds itself at %.0f W. Heat can cause this.") % (facts["power_mode"], lim)


def unread(facts, so):
    """(detail, advice) for a graphics card without readings. `so`: what follows from that."""
    maker = {0x1002: "AMD", 0x8086: "Intel"}.get(facts.get("gpu_vendor"))
    if facts.get("gpu_vendor") != 0x10DE:
        return "Headroom can't read %s on Linux yet, so %s." % (maker + " graphics" if maker else "this graphics card", so), ""
    return ("Headroom gets no answer from NVIDIA's own driver, so %s." % so,
            "If the driver was just updated, restart the PC. With another driver, such as Nouveau, the card can't be read.")


OFFLOAD = "__NV_PRIME_RENDER_OFFLOAD", "1", "__GLX_VENDOR_LIBRARY_NAME", "nvidia"            # as NVIDIA's manual says it; this works on every system


def _on_wayland(ss):
    """Is this a Windows game that the X server knows no window of? For a few seconds, that's also so while a game starts."""
    last = [(s.get("game") or {}).get("unseen") for s in ss[-SURE:]]
    return len(last) == SURE and all(last)


def no_rate(ss):
    """Why the chart has no frame rate."""
    if _on_wayland([s for s in ss if s.get("code") not in ("none", "away", "starting", "reading")]):
        return "With a Windows game, this usually comes from Proton's setting PROTON_ENABLE_WAYLAND=1. Set it to 0 to see the frame rate."
    return "It can be only while the game draws through the X server, as most do."


def words(code, detail, advice, ss, facts):
    """(detail, advice) for Linux. What isn't named here is the same on both systems."""
    n = lambda key, d=0: med(ss, key, d) or 0
    laptop = _laptop(ss)
    if code == "boost_off":
        advice = ("A power-saving mode can switch boost off, so first %s." % faster(facts, laptop) if facts.get("power_mode") in SAVING else
                  "The BIOS or a program that saves power (such as TuneD, TLP or auto-cpufreq) may have switched it off. Look there for \"boost\" or \"turbo\".")
    elif code == "wrong_gpu":
        nvidia = facts.get("gpu_vendor") == 0x10DE
        short = nvidia and str(facts.get("linux")).startswith(("Arch", "CachyOS"))          # others have no prime-run, and a game wouldn't start with it
        first = "prime-run" if short else "%s=%s %s=%s" % OFFLOAD if nvidia else "DRI_PRIME=1"
        advice = ("In Steam, open the game's Properties and put %s %%command%% into the launch options." % first if not _elsewhere(ss) else
                  "In the settings of the program that starts the game, " + (
                      "put prime-run in front of the game's command %s." % PREFIX if short else
                      "set the environment variables %s to %s and %s to %s." % OFFLOAD if nvidia else "set the environment variable DRI_PRIME to 1."))
        if short:
            advice += " It comes with the package nvidia-prime."
        if any(s["game"].get("elsewhere") == "probably" for s in ss if s.get("game")) and not any(s["game"].get("elsewhere") == "surely" for s in ss if s.get("game")):
            detail = "The %s has had nothing to do for a while, although the game shows frames. So the game is probably running on the processor's built-in graphics." % (
                facts.get("gpu_name") or "graphics card")
    elif code == "cpu_thread" and not vals(ss, "fps", True) and _on_wayland(ss):
        advice += " To see the frame rate, %s, then start the game again. This can turn HDR off in the game." % (
            "set the environment variable PROTON_ENABLE_WAYLAND to 0 in the settings of the program that starts the game" if _elsewhere(ss) else
            "open the game's Properties in Steam and put PROTON_ENABLE_WAYLAND=0 %command% into the launch options (if it's there with a 1, change that to 0)")
    elif code == "unread":
        detail, advice = unread(facts, "it can't tell what sets the frame rate")
    elif code == "waiting" and ss and ss[-1].get("asleep"):
        detail = "Nothing uses the graphics card right now. The game may still be loading, or it runs on the processor's built-in graphics."
    elif code in ("cpu_heat", "cpu_slowed"):
        detail = detail.replace("Windows reports that it is slowing the processor", "Linux reports that the processor is slowed", 1)
    elif code == "paging":
        detail = "Only %s of memory is free, and Linux keeps bringing back memory that it had to push out, which causes stutter." % gb(n("ram_free"))
    elif code == "cap":
        advice = advice.replace("in the game's settings, or in the NVIDIA app or Control Panel", "in the game's settings", 1).replace(
            "in the game's settings, or in AMD Software", "in the game's settings", 1).replace(
            "; for a better picture", ", and look for a limit in %s, if you use them; for a better picture" % (
                "MangoHud or Gamescope" if _elsewhere(ss) else "MangoHud, Gamescope or the launch options in Steam"), 1)
        _, _, now, most = facts.get("refresh") or (0, 0, 0, 0)
        if most > now and ("your screen's" in detail or "just under %d Hz" % now in detail):        # the screen itself is the cap, and it can do more
            advice = advice.replace("Nothing is wrong. For more frames, raise", "Your screen can do %d Hz at this resolution, so choose that first (%s). If the frame rate doesn't "
                                    "follow, raise" % (most, _where(facts, *DISPLAYS)), 1)
    elif code == "gpu_power" and not n("gpu_lim"):
        how = _faster_card(facts, laptop)
        advice = (how + " " if how else "") + "Lower graphics settings%s help." % (" also" if how else "")
    elif code == "gpu_full":
        detail = detail.replace(" without admin drivers", "", 1)
    elif code == "bg_gpu":
        advice = advice.replace("This is Windows drawing the desktop along with the game.", "This is the desktop, which is drawn along with the game.", 1)
    elif code == "refresh":
        advice = _where(facts, *DISPLAYS)[0].upper() + _where(facts, *DISPLAYS)[1:] + ": choose the higher refresh rate."
    elif code == "detour" and laptop:
        advice = ("See if the laptop's BIOS can connect the screen straight to the graphics card (often called discrete graphics or a MUX switch). "
                  "This uses more battery, so switch back afterwards. An external screen may only need another port.")
    elif code == "ram_low" and n("commit") >= 95:
        detail = "Only %s of memory is free, and memory and swap together are %.0f%% full." % (gb(n("ram_free")), n("commit"))
    elif code == "cpu_capped":
        limit, rated = n("cpu_limit", 100), n("cpu_base")
        detail = "Linux's settings let the %s run at no more than %.0f%% of its rated speed%s." % (
            chip(facts) or "processor", limit, " (%.1f GHz)" % (rated / 1000) if rated else "")
        how = faster(facts, laptop)
        advice = how[0].upper() + how[1:] + "." if how else "A program that saves power (such as TuneD, TLP or auto-cpufreq) may have set this limit."
    elif code == "dpc":
        advice = "Drivers come with the system on Linux, so install its updates; try without USB devices you don't need."
    elif code == "power_mode":
        detail = "%s is set to save power (power mode: %s)." % ("The laptop" if laptop else "This PC", facts.get("power_mode"))
        advice = "While you play, %s." % faster(facts, laptop) + _one_game(ss, facts)
    return detail, advice
