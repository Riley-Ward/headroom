"""What Headroom says on Linux, for every finding, desktop and power mode. Runs on every system."""
import itertools
import random
import re
import unittest
from unittest import mock

from app import rules, rules_linux
from tests.fake import FACTS, app, run

LINUX = dict({k: v for k, v in FACTS.items() if k != "windows"}, linux="CachyOS, kernel 7.4.1-2-cachyos", desktop="KDE", power_mode="Balanced", mode_key="Fn+Q", dynamic_boost=True, boost_service=True,
             gpu_vendor=0x10DE, gpu_source="nvml", ghelper=None, background_recording=False, memory_integrity=False)
# These come from G-Helper's settings alone, which don't exist on Linux
NOT_THERE = {"gpu_off", "slow_mode", "cpu_power", "gpu_clock"}
# What only Windows has, or calls so
FOREIGN = re.compile(r"Windows|G-Helper|Control Panel|NVIDIA app|AMD Software|own app\b|taskbar|[Ss]aver|Best performance|admin|commit limit|None|nan|%[sd]|  |\.\.|, ,|\(\)")


def on(**facts):
    return dict(LINUX, **facts)


def played(**kw):
    return run(**dict(dict(batt=80, batt_w=0.0, mode=None, eco=None), **kw))


class Wording(unittest.TestCase):
    def setUp(self):
        random.seed(1)
        both = mock.patch.multiple(rules, KNOWN={**rules.KNOWN, **rules_linux.KNOWN}, SYSTEM=rules.SYSTEM | rules_linux.SYSTEM)     # as it is there
        both.start()
        self.addCleanup(both.stop)

    def sound(self, x, *where):
        for part in ("title", "detail", "advice"):
            self.assertIsNone(FOREIGN.search(x[part]), (*where, x[part]))
            if x[part] and part != "title":
                self.assertRegex(x[part].strip(), r"^[A-Z0-9\"].*([.\"]|nvidia-powerd)$", where)

    def test_every_finding(self):
        """No text may name what isn't there on Linux, whatever the desktop, the power mode and the readings."""
        said = set()
        ways = itertools.product(("KDE", "GNOME", "ubuntu:GNOME", "COSMIC", ""), ("Balanced", "Performance", "Low power", "Quiet", "Custom", "Maximum power", ""),
                                 (("Fn+Q", True, 0x10DE), ("", False, 0x10DE), ("", False, 0x1002), ("", None, None)), ("CachyOS, kernel 7", "Ubuntu 24.04, kernel 6"))
        readings = [played(), played(batt=None), played(ac=False, batt_w=-40.0), played(batt_w=-9.0, gpu_lim=80.0, gpu_w=78.0), played(gpu=40, g={"fps": None, "thread": .95}), played(gpu_lim=None, gpu_w=None, gpu_c=None),
                    played(gpu=None, gpu_w=None, gpu_c=None, gpu_mhz=None, vram=None), played(commit=98, ram_free=3e8, cpu_limit=60, boost=0, cpu_base=2100.0, cpu_top=2100.0),
                    played(apps=[app("Linux kernel", cpu=2.0), app("kwin_wayland", cpu=1.0, gpu=9)]), played(apps=[app("baloo_file", cpu=2.0), app("firefox", cpu=1.0, ram=3e9)])]
        for (desktop, mode, (key, boost, maker), system), (i, ss) in itertools.product(ways, enumerate(readings)):
            facts = on(desktop=desktop, power_mode=mode, mode_key=key, dynamic_boost=boost, gpu_vendor=maker, linux=system)
            for code in set(rules.LEVEL) - NOT_THERE - (set() if mode in rules.SAVING else {"power_mode"}):
                x = rules.explain(code, ss, facts, {"gpu_lim": 130})
                if (x["detail"], x["advice"]) not in said:
                    said.add((x["detail"], x["advice"]))
                    self.sound(x, code, desktop, mode, i)
        self.assertGreater(len(said), 300)

    def test_what_comes_from_ghelper_is_never_found(self):
        some = random.Random(4).choice
        for _ in range(1500):
            ss = played(gpu=some([None, 20, 70, 97]), gpu_w=some([None, 40.0, 100.0, 129.0]), gpu_lim=some([None, 60.0, 130.0]), cpu=some([5.0, 60.0, 97.0]), cpu_w=some([None, 30.0, 90.0]), ac=some([True, True, False]),
                        cpu_limit=some([100, 60]), boost=some([None, 0, 1]), g={"fps": some([None, 60, 140]), "thread": some([.2, .97])}, held={"power": some([0, 1]), "swtherm": some([0, 0, .9])})
            facts = on(power_mode=some(["Low power", "Performance", ""]))
            code, _ = rules.limiter(ss, facts)
            self.assertFalse(({code} | set(rules.contributors(ss, facts, {}, code))) & NOT_THERE)

    def test_the_check_before_a_game(self):
        for mode, extra in itertools.product(("Low power", "Balanced", "Performance", ""), (
                {}, dict(ac=False, batt_w=-30.0), dict(cpu=40.0, apps=[app("Linux kernel", cpu=3.0)]), dict(cpu=40.0, apps=[app("packagekitd", cpu=3.0), app("firefox", cpu=2.0, ram=4e9)]),
                dict(boost=0, cpu_base=2100.0, cpu_top=2000.0, gpu_lim=60.0), dict(ram_free=1e9, gpu_c=80, cpu_c=95, zone_passive=50), dict(gpu=40, vram=7e9, disk=60))):
            for facts in (on(power_mode=mode), on(power_mode=mode, desktop="GNOME", mode_key="", dynamic_boost=False, refresh=(2560, 1600, 60, 165))):
                x = rules.precheck(played(n=30, game=False, **extra), facts)
                self.assertGreaterEqual(len(x["items"]), 3)
                for item in x["items"]:
                    self.sound(item, mode, extra)

    def test_a_card_that_was_not_checked_before_a_game(self):
        none = dict(gpu=None, gpu_w=None, gpu_lim=None, gpu_c=None, gpu_mhz=None, vram=None, vram_total=None)
        check = lambda facts, **kw: rules.precheck(played(n=30, game=False, **dict(none, **kw)), facts)
        for vendor, says in ((0x1002, "can't read AMD graphics on Linux yet"), (0x8086, "can't read Intel graphics on Linux yet"), (0x10DE, "NVIDIA's own driver"), (None, "can't read")):
            x = check(on(gpu_vendor=vendor, gpu_source="pdh"))
            item, = [i for i in x["items"] if i["title"] == "Graphics card not checked"]
            self.assertEqual((item["level"], says in item["detail"]), ("info", True), item)
            self.assertEqual(x["title"], "Ready to play, apart from the graphics card")
        self.assertNotIn("not checked", str(check(on(), asleep=True)))                  # nothing uses a card that sleeps
        self.assertNotIn("not checked", str(rules.precheck(played(n=30, game=False), on())))
        self.assertNotIn("not checked", str(rules.precheck(played(n=30, game=False, **none), FACTS)))           # Windows is as before

    def test_seconds_that_speak_for_the_other_chip(self):
        """Most of the last ten have to, so that it's over soon after the card has work again."""
        said = lambda n, how: rules.limiter(played(gpu=0, g=lambda i: {"elsewhere": how if i >= 60 - n else None}, n=60), on())
        self.assertEqual([said(n, "surely")[0] == "wrong_gpu" for n in (0, 3, 7, 8, 10)], [False, False, False, True, True])
        self.assertEqual([said(10, how) for how in ("surely", "probably")], [("wrong_gpu", "high"), ("wrong_gpu", "medium")])

    def test_a_card_without_readings(self):
        none = dict(gpu=None, gpu_w=None, gpu_lim=None, gpu_c=None, gpu_mhz=None, vram=None, vram_total=None)
        said = lambda facts, **kw: rules.limiter(played(**dict(none, **kw)), facts)
        self.assertEqual(said(FACTS), ("waiting", "low"))                               # Windows is as before
        self.assertIn("can't be read here, or it is off", rules.explain("waiting", played(**none), FACTS)["detail"])
        self.assertEqual(said(on()), ("unread", "low"))
        self.assertEqual(said(on(), asleep=True), ("reading", "low"))                   # frames come, so it will soon show which chip draws them
        self.assertEqual([said(on(), asleep=True, g={"fps": fps}) for fps in (None, 5)], [("waiting", "low")] * 2)
        x = rules.explain("waiting", played(**dict(none, asleep=True)), on())
        self.assertEqual(x["detail"], "Nothing uses the graphics card right now. The game may still be loading, or it runs on the processor's built-in graphics.")

    def test_a_busy_card_before_a_game(self):
        """Nobody tells which program it is, so nothing may sound as if Headroom had looked."""
        for facts, detail, advice in ((on(), "Which program it is can't be read on Linux yet. It draws 40 W.", "If your game is already running, choose it under Programs. Else close programs that draw a lot, or pause video and animated wallpapers."),
                                      ({}, "No single app stands out. It draws 40 W.", "Close these, or pause video and animated wallpapers.")):
            x = next(i for i in rules.precheck(played(n=30, game=False, gpu=40, gpu_w=40.0, apps=[]), facts)["items"] if i["title"].startswith("Graphics card already"))
            self.assertEqual((x["detail"], x["advice"]), (detail, advice))

    def test_a_power_mode_that_saves(self):
        for mode in ("Low power", "Quiet"):
            self.assertIn("power_mode", rules.contributors(played(), on(power_mode=mode)))
            self.assertIn("The laptop is set to save power (power mode: %s)." % mode, [i["detail"] for i in rules.precheck(played(n=30, game=False), on(power_mode=mode))["items"]])
        for mode in ("Balanced", "Performance", "Custom", ""):
            self.assertNotIn("power_mode", rules.contributors(played(), on(power_mode=mode)))

    def test_the_way_to_the_power_mode(self):
        says = lambda **facts: rules.explain("power_mode", played(), on(**dict(dict(power_mode="Low power"), **facts)))["advice"]
        self.assertEqual(says(), "While you play, choose Performance under the battery icon in the system tray, or press Fn+Q until it's on. "
                                 "To use it only while a game runs, put game-performance %command% into the game's launch options in Steam.")
        self.assertEqual(says(mode_key="", linux="Fedora Linux 44, kernel 7", desktop="GNOME"), "While you play, choose Performance in Settings > Power.")
        self.assertEqual(says(mode_key="", linux="Pop!_OS, kernel 7", desktop="COSMIC"), "While you play, choose Performance in your desktop's power settings.")

    def test_more_power_for_the_card(self):
        ss = played(held={"power": 1.0}, gpu_w=79.0, gpu_lim=80.0)
        self.assertEqual(rules.limiter(ss, LINUX)[0], "gpu_power")
        says = lambda ss=ss, **facts: rules.explain("gpu_power", ss, on(**facts))["advice"]
        self.assertIn("The card can get up to 130 W. Choose Performance under the battery icon", says())
        self.assertNotIn("nvidia-powerd", says())
        self.assertRegex(says(dynamic_boost=False), "^The card can get up to 130 W. Choose Performance .*NVIDIA's Dynamic Boost can raise the limit too .*sudo systemctl enable --now nvidia-powerd$")
        self.assertEqual(says(dynamic_boost=False, power_mode="Performance").count("Performance"), 0)       # it's on already
        for mode in ("Balanced", "Performance"):        # Ubuntu 24.04 has the program, but no service that the command could start
            missing = says(dynamic_boost=False, boost_service=False, power_mode=mode)
            self.assertNotIn("systemctl", missing)
            self.assertIn("NVIDIA's Dynamic Boost can raise the limit", missing)
            self.assertRegex(missing, r"its service isn't set up on this system\. NVIDIA's driver manual explains how, under \"Dynamic Boost on Linux\"\.$")
        self.assertIn("already in its fastest usual power mode (Performance), so the laptop itself is holding the card at 80 W", says(power_mode="Performance"))
        self.assertNotIn("nvidia-powerd", says(dynamic_boost=False, gpu_vendor=0x1002))
        for name, has in (("NVIDIA GeForce RTX 2060", False), ("NVIDIA GeForce RTX 2080 Super with Max-Q Design", False), ("NVIDIA GeForce GTX 1660 Ti", False), ("NVIDIA GeForce RTX 2050", True),
                          ("NVIDIA GeForce RTX 3060 Laptop GPU", True), ("NVIDIA RTX 2000 Ada Generation Laptop GPU", True), ("TU116M [GeForce GTX 1660 Ti Mobile]", False), ("", True)):
            self.assertEqual("nvidia-powerd" in says(dynamic_boost=False, gpu_name=name), has, name)        # cards that can't do it aren't told to start it
        self.assertNotIn("nvidia-powerd", says(played(held={"power": 1.0}, gpu_w=79.0, gpu_lim=80.0, batt=None), dynamic_boost=False))      # only laptops have it

    def test_a_pc_without_a_battery(self):
        """It has no charger, and no battery icon."""
        for desktop, mode, lim in itertools.product(("KDE", "GNOME", "COSMIC"), ("Balanced", "Low power", "Performance"), (80.0, None)):
            ss = played(batt=None, batt_w=None, held={"power": 1.0}, gpu_w=lim and 79.0, gpu_lim=lim, boost=0, cpu_limit=60)
            for code in ("gpu_power", "low_budget", "boost_off", "cpu_capped", "power_mode", "cpu_thread"):
                x = rules.explain(code, ss, on(desktop=desktop, power_mode=mode, dynamic_boost=False), {"gpu_lim": 130})
                self.sound(x, code, desktop, mode, lim)
                self.assertNotRegex(x["advice"], r"battery|charger|[Ll]aptop|Fn\+Q", (code, desktop, mode))       # the key is one of a laptop's
                if code == "power_mode":
                    self.assertTrue(x["detail"].startswith("This PC is set to save power"), x["detail"])
        self.assertIn("so first choose Performance under the battery icon in the system tray, or press Fn+Q until it's on.",
                      rules.explain("boost_off", played(boost=0), on(power_mode="Low power"))["advice"])

    def test_a_processor_that_holds_the_game_back(self):
        ss = played(gpu=62, g={"thread": .97, "fps": None})
        self.assertEqual(rules.limiter(ss, LINUX)[0], "cpu_thread")
        self.assertIn("The laptop's power mode (Balanced) can also hold the processor back, so choose Performance", rules.explain("cpu_thread", ss, LINUX)["advice"])
        for quiet, facts in ((ss, on(power_mode="Performance")), (played(batt=None), LINUX), (played(batt_w=-20.0), LINUX)):
            self.assertNotIn("Performance", rules.explain("cpu_thread", quiet, facts)["advice"])

    def test_the_wrong_chip(self):
        says = lambda **facts: rules.explain("wrong_gpu", played(), on(**facts))["advice"]
        self.assertIn("put prime-run %command% into the launch options", says())
        self.assertIn("nvidia-prime", says(linux="Arch Linux, kernel 7.4.1"))
        for system in ("Ubuntu 24.04.3 LTS, kernel 6.17", "Fedora Linux 45, kernel 7.4", "Linux Mint 22.3", "Debian GNU/Linux 13", "a system without a name", ""):
            said = says(linux=system or True)            # only Arch and CachyOS have a package with prime-run
            self.assertIn("put __NV_PRIME_RENDER_OFFLOAD=1 __GLX_VENDOR_LIBRARY_NAME=nvidia %command% into the launch options", said, system)
            self.assertNotIn("prime-run", said, system)
            self.assertNotIn("nvidia-prime", said, system)
        self.assertIn("DRI_PRIME=1 %command%", says(gpu_vendor=0x1002))
        self.assertNotIn("prime-run", says(gpu_vendor=0x1002))

    def test_boost_is_off(self):
        ss = played(gpu=60, boost=0, cpu_base=2100.0, cpu_top=2100.0)
        says = lambda mode: rules.explain("boost_off", ss, on(power_mode=mode))["advice"]
        self.assertRegex(says("Low power"), "^A power-saving mode can switch boost off, so first choose Performance")
        self.assertIn("TuneD", says("Performance"))

    def test_a_game_that_proton_draws_on_wayland(self):
        """Its frames can't be counted, and nobody would guess which setting that comes from."""
        def advice(fps=None, unseen=True, steam="1245620"):
            x = rules.explain("cpu_thread", played(gpu=43, g={"thread": .97, "fps": fps, "unseen": unseen, "steam": steam}), on())
            self.sound(x, fps, unseen, steam)
            return x["advice"]
        self.assertIn("in Steam and put PROTON_ENABLE_WAYLAND=0 %command% into the launch options", advice())
        self.assertIn("HDR", advice())
        self.assertTrue(advice().startswith("First see if a frame cap is on"))
        self.assertIn("set the environment variable PROTON_ENABLE_WAYLAND to 0", advice(steam=None))
        self.assertNotIn("Steam", advice(steam=None))
        for other in (advice(unseen=False), advice(unseen=None), advice(fps=97)):              # made for Linux, or its frames do come
            self.assertNotIn("PROTON", other)
        with_it = lambda **g: [dict(s, code=code) for s in played(g=dict({"fps": None, "unseen": True}, **g)) for code in ("cpu_thread",)]
        self.assertIn("PROTON_ENABLE_WAYLAND=1", rules_linux.no_rate(with_it()))
        loading = [dict(s, code="reading") for s in with_it()]
        for ss in (with_it(unseen=False), loading, loading + with_it()[:5], [], [{"game": None, "code": "none"}]):     # a game that starts has no window yet either
            self.assertEqual(rules_linux.no_rate(ss), "It can be only while the game draws through the X server, as most do.")

    def test_a_game_from_elsewhere(self):
        """It has no launch options in Steam."""
        facts, seen = on(), 0
        for steam, there, gone in (("620", "Steam", "Lutris"), (None, "Lutris", "Steam")):
            ss = [{"game": {"steam": steam, "fps": 60}, "batt": 80, "batt_w": 0}] * 5
            for f in (dict(facts, gpu_vendor=0x10DE), dict(facts, gpu_vendor=0x1002)):
                advice = rules_linux.words("wrong_gpu", "", "", ss, f)[1]
                self.assertEqual("Steam" in advice, steam is not None, advice)
                self.assertIn("prime-run" if f["gpu_vendor"] == 0x10DE else "DRI_PRIME", advice)
                elsewhere = rules_linux.words("wrong_gpu", "", "", ss, dict(f, linux="Ubuntu 24.04.3 LTS"))[1]
                self.assertEqual("Steam" in elsewhere, steam is not None, elsewhere)
                self.assertNotIn("prime-run", elsewhere)
                self.assertIn("__GLX_VENDOR_LIBRARY_NAME" if f["gpu_vendor"] == 0x10DE else "DRI_PRIME", elsewhere)
            cachy = dict(facts, linux="CachyOS", power_mode="Balanced")
            for advice in (rules_linux.faster_mode(ss, cachy), rules_linux.more_watts(ss, cachy, 60), rules_linux.words("power_mode", "", "", ss, cachy)[1]):
                self.assertIn("game-performance", advice)
                self.assertIn(there, advice)
                self.assertNotIn(gone, advice)
                seen += 1
            cap = rules_linux.words("cap", "", "raise the cap; for a better picture, raise the graphics settings", ss, facts)[1]
            self.assertEqual("launch options in Steam" in cap, steam is not None, cap)
            self.assertIn("Gamescope", cap)
        self.assertEqual(seen, 6)
        self.assertIn("Steam", rules_linux.words("power_mode", "", "", [{"game": None}], dict(facts, linux="CachyOS", power_mode="Low power"))[1])

    def test_a_frame_cap(self):
        for maker in (0x10DE, 0x1002, 0x8086, None):
            says = rules.explain("cap", played(gpu=45, g=lambda i: {"fps": 60 + random.uniform(-.3, .3)}), on(gpu_vendor=maker))["advice"]
            self.assertIn("(in the game's settings), and look for a limit in MangoHud, Gamescope or the launch options in Steam, if you use them; for a better picture", says)

    def test_a_game_that_never_runs_faster(self):
        """Elden Ring stays at 60 fps on any screen, so a higher refresh rate or another setting may change nothing."""
        game = lambda fps, **kw: played(n=40, **{**dict(gpu=62, g=lambda i: {"fps": fps + (-1) ** i * .1, "thread": .83}), **kw})
        def says(ss, hz, most=165, **facts):
            facts = on(refresh=(2560, 1600, hz, most), **facts)
            self.assertEqual(rules.limiter(ss, facts)[0], "cap")
            x = rules.explain("cap", ss, facts)
            self.sound(x, hz)
            return x["advice"]
        fixed = "Some games, such as Elden Ring, never go above 60 fps, whatever you set."
        self.assertRegex(says(game(60), 60), r"^Your screen can do 165 Hz .* raise the graphics settings\. %s$" % re.escape(fixed))
        self.assertTrue(says(game(60), 165).endswith("raise the graphics settings. %s Your screen can show up to 165." % fixed))
        self.assertTrue(says(game(60), 60, 60).startswith("Nothing is wrong. "))
        self.assertIn(fixed, says(game(60), 60, 60))
        for fps in (58, 59, 60):                        # 59 is where Reflex stops, just under the screen's rate: that's still the screen
            self.assertRegex(says(game(fps), 60), r"^Your screen can do 165 Hz at this resolution, so choose that first")
        self.assertNotIn("165 Hz at this", says(game(30), 60))
        menu = says(game(60, gpu=20, g=lambda i: {"fps": 60.0, "thread": .2}), 165)
        self.assertIn(" Many games cap their menus and loading screens, and some, such as Elden Ring, never go above 60 fps at all. Your screen", menu)
        self.assertNotIn(fixed, menu)
        for ss, hz in ((game(120), 120), (game(120), 165), (game(59), 60), (game(30), 60), (game(72), 144), (game(165), 165),
                       (game(60, g=lambda i: {"fps": 60 + (i % 3 == 0) * 5.0, "thread": .5}), 165)):         # the last one does run faster at times
            self.assertNotIn("Elden Ring", says(ss, hz), hz)
        late = lambda i: {"fps": 65.0 if i % 3 == 0 and i < 30 else 60.0, "thread": .5}        # while playing, what it did half a minute ago counts as well
        ss = game(60, g=late)
        self.assertNotIn("Elden Ring", rules.explain("cap", ss, on(), None, ss[-5:])["advice"])
        over = lambda i: {"fps": 60.0 if i % 9 < 4 else 62.0, "thread": .5}                     # a cap that it keeps jumping over is none of the game's own
        self.assertIn("keeps coming back to 60 fps", rules.explain("cap", game(60, g=over), on(refresh=(2560, 1600, 165, 165)))["detail"])
        self.assertNotIn("Elden Ring", says(game(60, g=over), 165))
        hitch = lambda i: {"fps": {7: 31.0, 8: 66.0}.get(i, 60.0), "thread": .5}                # one hitch hides nothing
        self.assertIn(fixed, says(game(60, g=hitch), 60))

    def test_a_cap_after_a_few_seconds(self):
        """Only while playing, and only an even rate at a known cap."""
        facts, even = on(refresh=(2560, 1600, 60, 165)), lambda i: {"fps": 60 + (-1) ** i * .1, "thread": .83}
        says = lambda n, g=even, soon=True, **kw: rules.limiter(played(n=n, gpu=62, g=g, **kw), facts, soon=soon)
        self.assertEqual([says(n) for n in (5, 6, 14)], [("reading", "low"), ("cap", "medium"), ("cap", "medium")])
        self.assertEqual(says(20), ("cap", "high"))
        self.assertEqual([says(n, soon=False)[0] for n in (6, 14, 15)], ["cpu_thread", "cpu_thread", "cap"])        # as a report judges
        late = lambda first, rate=60: lambda i: {"fps": rate if i >= first else None, "thread": .83}
        self.assertEqual([says(8, late(k))[0] for k in (8, 7, 5, 4)], ["cpu_thread", "reading", "reading", "cap"])  # without any frame rate, nothing is worth waiting for
        self.assertEqual([says(9, late(k, 83))[0] for k in (5, 4)], ["reading", "cpu_thread"])                      # even, but at no known cap
        self.assertEqual(says(8, lambda i: {"fps": 60, "thread": .95}), ("reading", "low"))                         # a nearly full core may be the reason as well
        self.assertEqual(says(8, lambda i: {"fps": 97 + i * 7 % 23, "thread": .95}), ("cpu_thread", "high"))
        self.assertEqual(rules.limiter(played(n=8, gpu=98, g=even), facts, soon=True)[0], "gpu_full")

    def test_what_a_program_is(self):
        self.assertEqual(rules.label("Linux kernel"), "Linux kernel (with its drivers)")
        self.assertTrue(all(len(n) <= 15 and n == n.lower() for n in {*rules_linux.KNOWN, *rules_linux.SYSTEM, *rules_linux.ENDS}))       # the kernel tells no more letters
        says = lambda *names: rules.explain("bg_cpu", played(apps=[app(n, cpu=3 - i) for i, n in enumerate(names)]), LINUX)["advice"]
        self.assertIn("ends by itself", says("baloo_file", "firefox"))
        self.assertIn("the system itself", says("Linux kernel", "kwin_wayland"))
        self.assertEqual(says("firefox", "baloo_file"), "Close the ones you don't need before you play.")


class Windows(unittest.TestCase):
    def test_the_names_stay_apart(self):
        """Windows' own words don't change because of Linux."""
        if not rules.sys.platform.startswith("linux"):
            self.assertFalse(set(rules_linux.KNOWN) & set(rules.KNOWN) or rules_linux.SYSTEM & rules.SYSTEM)
        says = lambda *names: rules.explain("bg_cpu", played(apps=[app(n, cpu=3 - i) for i, n in enumerate(names)]), FACTS)["advice"]
        self.assertEqual(says("System", "dwm"), "This is Windows itself; restarting the PC often clears it.")
        self.assertIn("Windows is updating or scanning", says("TiWorker", "chrome"))
        self.assertEqual(says("chrome", "System"), "Close the ones you don't need before you play.")


if __name__ == "__main__":
    unittest.main()
