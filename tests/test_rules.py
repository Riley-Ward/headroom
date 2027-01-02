"""The diagnoses, the advice, and the check before a game, tried with made-up samples."""
import inspect, itertools, random, re, unittest
from tests.fake import FACTS, app, run, sample
from tests.test_ghelper import MODES
from tests.test_rules_linux import on
from app import rules


def code(ss, facts=FACTS, base=None):
    return rules.limiter(ss, facts, base)[0]


POWER = dict(held={"power": 0.95}, gpu_w=128.0)


class Limiter(unittest.TestCase):
    def setUp(self):
        random.seed(1)

    def test_power_limit(self):
        ss = run(**POWER)
        self.assertEqual(code(ss), "gpu_power")
        self.assertEqual(rules.explain("gpu_power", ss, FACTS)["level"], "info")      # full power is not a fault

    def test_low_power_mode_is_worth_fixing(self):
        ss = run(held={"power": 1.0}, gpu_w=54.0, gpu_lim=55.0)
        self.assertEqual(code(ss), "gpu_power")
        x = rules.explain("gpu_power", ss, FACTS)
        self.assertEqual(x["level"], "warn")
        self.assertIn("130 W", x["advice"])
        self.assertIn("low_budget", rules.contributors(ss, FACTS, {}, "gpu_power"))

    def test_heat(self):
        self.assertEqual(code(run(held={"swtherm": 0.6}, gpu_c=86)), "gpu_heat")
        self.assertEqual(code(run(held={"hwtherm": 0.1}, gpu_c=80)), "gpu_heat")

    def test_thermal_flag_on_a_cool_card_is_not_called_heat(self):
        ss = run(held={"swtherm": 0.9, "power": 0.9}, gpu_c=51, gpu_w=60.0)
        self.assertEqual(code(ss), "gpu_held")
        self.assertIn("51 °C", rules.explain("gpu_held", ss, FACTS)["detail"])

    def test_slowed_below_its_limit(self):
        self.assertEqual(code(run(held={"power": 1.0}, gpu_w=70.0)), "gpu_held")

    def test_full_and_unhindered(self):
        self.assertEqual(code(run()), "gpu_full")

    def test_cap_beats_processor(self):
        # a limiter that spins keeps one thread full: still a cap
        ss = run(gpu=45, g=lambda i: {"fps": 60 + random.uniform(-.3, .3), "thread": 0.98})
        self.assertEqual(code(ss), "cap")
        self.assertIn("60 fps", rules.explain("cap", ss, FACTS)["detail"])

    def test_a_game_that_never_runs_faster(self):
        """Elden Ring stays at 60 fps whatever is set, so the advice about more frames may change nothing."""
        fixed = " Some games, such as Elden Ring, never go above 60 fps, whatever you set."
        def says(rate, hz=360, **kw):
            ss = run(40, gpu=62, g=lambda i: {"fps": rate(i), "thread": .83}, **kw)
            self.assertEqual(code(ss), "cap")
            return rules.explain("cap", ss, dict(FACTS, refresh=(2560, 1600, hz, 360)))["advice"]
        even = lambda fps: lambda i: fps + (-1) ** i * .1
        for hz, after in ((360, " Your screen can show up to 360."), (60, "")):
            self.assertTrue(says(even(60), hz).endswith("for a better picture, raise the graphics settings." + fixed + after), hz)
        for fps in (30, 59, 120, 360):
            self.assertNotIn("Elden Ring", says(even(fps)), fps)
        self.assertNotIn("Elden Ring", says(lambda i: 60 + (i % 3 == 0) * 5.0))             # it does run faster at times
        ss = run(40, gpu=20, g=lambda i: {"fps": 60.0, "thread": .2})
        menu = rules.explain("cap", ss, FACTS)["advice"]
        self.assertIn(" Many games cap their menus and loading screens, and some, such as Elden Ring, never go above 60 fps at all.", menu)
        self.assertNotIn(fixed, menu)
        ss = run(20, gpu=20, g=lambda i: {"fps": 120.0, "thread": .2})
        self.assertIn(" Many games cap their menus and loading screens. Your", rules.explain("cap", ss, FACTS)["advice"])

    def test_cap_names(self):
        for fps, words in ((360, "screen's 360 Hz"), (327.3, "Reflex"), (60, "60 fps"), (143.9, "144 fps")):
            self.assertIn(words, rules.cap_name(fps, 360) or "", fps)
        self.assertIsNone(rules.cap_name(111, 360))

    def test_uneven_rate_is_no_cap(self):
        self.assertIsNone(rules.find_cap(run(g=lambda i: {"fps": 60 + random.uniform(-8, 8)}), FACTS))

    def test_processor_thread(self):
        self.assertEqual(rules.limiter(run(gpu=62, g=lambda i: {"thread": 0.97, "fps": 140 + random.uniform(-9, 9)}), FACTS),
                         ("cpu_thread", "high"))
        self.assertEqual(rules.limiter(run(gpu=62, g=lambda i: {"thread": 0.8, "fps": 140 + random.uniform(-9, 9)}), FACTS),
                         ("cpu_thread", "medium"))

    def test_all_cores(self):
        self.assertEqual(code(run(gpu=60, cpu=96.0)), "cpu_full")
        self.assertEqual(code(run(gpu=60, cpu=96.0, apps=[app("HandBrake", cpu=7)])), "bg_cpu")

    def test_unclear_is_said(self):
        self.assertEqual(rules.limiter(run(gpu=60), FACTS), ("waiting", "low"))

    def test_no_frame_rate(self):
        self.assertEqual(code(run(gpu=40, g={"fps": None, "thread": 0.95})), "cpu_thread")

    def test_video_memory(self):
        ss = run(vram=16_900_000_000, g={"shared": 900_000_000})
        self.assertEqual(code(ss, base={"shared": 200_000_000}), "vram")
        self.assertNotEqual(code(run(vram=16_900_000_000), base={"shared": 200_000_000}), "vram")   # full, but nothing spilled

    def test_paging(self):
        self.assertEqual(code(run(ram_free=9e8, pages_in=4000)), "paging")
        self.assertNotEqual(code(run(pages_in=9000)), "paging")                       # loading a level is not paging

    def test_power_source(self):
        self.assertEqual(code(run(ac=False)), "battery")
        self.assertEqual(code(run(held={"brake": 0.3})), "gpu_brake")
        self.assertIn("charger", rules.contributors(run(batt_w=-14.0), FACTS))
        self.assertNotIn("charger", rules.contributors(run(batt_w=20.0), FACTS))

    def test_wrong_chip(self):
        self.assertEqual(code(run(gpu=1, g={"igpu": 95.0, "gpu": 0.0})), "wrong_gpu")

    def test_processor_heat(self):
        self.assertEqual(code(run(gpu=62, zone_reason=1)), "cpu_heat")
        self.assertEqual(code(run(gpu=62, zone_passive=70)), "cpu_heat")

    def test_other_apps(self):
        self.assertEqual(code(run(apps=[app("obs64", gpu=30)])), "bg_gpu")
        ss = run(apps=[app("MsMpEng", cpu=2.5)])
        self.assertIn("bg_cpu", rules.contributors(ss, FACTS))
        self.assertIn("Defender", rules.explain("bg_cpu", ss, FACTS)["detail"])

    def test_full_power_is_not_held_back(self):
        # on some cards (seen on an RTX 5080 Laptop) the "thermal" counter always equals the power counter
        both = dict(held={"power": 0.95, "swtherm": 0.95}, gpu_w=128.0)
        self.assertEqual(code(run(gpu_c=72, **both)), "gpu_power")
        self.assertEqual(code(run(gpu_c=85, **both)), "gpu_power")
        self.assertEqual(code(run(gpu_c=85, held={"power": 0.95, "swtherm": 0.95}, gpu_w=95.0)), "gpu_heat")
        self.assertEqual(code(run(gpu_c=60, held={"power": 0.95, "swtherm": 0.95}, gpu_w=95.0)), "gpu_held")
        self.assertEqual(code(run(gpu_c=60, held={"power": 0.95}, gpu_w=None)), "gpu_power")  # unknown watts are not 0 W

    def test_one_hitch_does_not_hide_a_cap(self):
        ss = run(gpu=45, g=lambda i: {"fps": 50 if i == 18 else 60 + random.uniform(-.3, .3), "thread": 0.98})
        self.assertEqual(code(ss), "cap")

    def test_flat_is_not_always_a_cap(self):
        flat = lambda fps, by, **g: lambda i: dict(g, fps=fps + random.uniform(-by, by))
        self.assertEqual(code(run(gpu=62, g=flat(137, 1.2, thread=0.98))), "cpu_thread")      # standing still, waiting for one core
        self.assertEqual(code(run(gpu=62, cpu=97.0, g=flat(137, 1.2))), "cpu_full")
        self.assertEqual(code(run(gpu=62, g=flat(241, 4, thread=0.98))), "cpu_thread")        # near 240 by chance
        low = run(gpu=92, gpu_w=54.0, gpu_lim=55.0, held={"power": 1.0}, g=flat(71, 0.5))
        self.assertEqual(code(low), "gpu_power")
        self.assertEqual(rules.limiter(run(gpu=62, g=flat(137, 0.5, thread=0.5)), FACTS), ("cap", "medium"))   # a cap without a known name
        self.assertIn("just under", rules.cap_name(141, 144))

    # a real game that was capped at 240 fps, with a core that looks full all the same. Its hitches go below the cap, but nothing goes above it
    HITCHES = [237.6, 232.7, 226.8, 240.5, 238.9, 239.5, 238.6, 235.7, 239.4, 239.3, 240.4, 240.3, 238.8, 172.8, 172.1, 236.2, 242.4, 240.3, 237.5, 240.4,
               240.6, 219.9, 240.1, 239.6, 240.3, 240.4, 239.7, 212.7, 239.6, 240.4, 240.0, 240.0, 239.2]

    def test_hitches_do_not_hide_a_cap(self):
        says = lambda rates, **kw: rules.limiter(run(len(rates), gpu=14, g=lambda i: {"fps": rates[i], "thread": 0.96}), FACTS, **kw)
        for n in range(20, len(self.HITCHES) + 1):
            self.assertEqual(says(self.HITCHES[:n]), ("cap", "medium"), n)
        back = [None, 234.8, 235.9, 186.0, 240.0, 239.7, 240.1, 239.4, 239.7, 239.9, 239.7, 239.7, 240.6]       # the same game after Alt-Tab
        self.assertEqual({says(back[:n], soon=True) for n in range(9, 14)}, {("reading", "low")})
        over = [f + 9 * (i % 6 == 0) for i, f in enumerate(self.HITCHES)]                   # a free rate goes above it as well
        self.assertEqual({says(over[:n])[0] for n in range(20, len(over) + 1)}, {"cpu_thread"})
        free = [[random.gauss(240, by) for _ in range(20)] for by in (3.5, 5, 9) for _ in range(100)]
        self.assertLess(sum(says(v)[0] == "cap" for v in free), 15)

    def test_hitches_near_a_cap_do_not_hide_their_cause(self):
        """Heat, the processor's power limit and full cores cause hitches by themselves. A frame rate that is only mostly at a cap said that nothing is wrong."""
        says = lambda soon=False, n=25, **kw: rules.limiter(run(n, gpu=60, g=lambda i: {"fps": 180.0 if i % 3 == 2 else 240 + random.uniform(-.5, .5), "thread": 0.7}, **kw), FACTS, soon=soon)[0]
        self.assertEqual(says(), "cap")
        for kw, code in ((dict(zone_reason=1, zone_passive=85, cpu_c=95.0), "cpu_heat"), (dict(cpu_w=45.0, cpu_lim=45.0, mode="Balanced"), "cpu_power"), (dict(cpu=92.0), "cpu_full")):
            self.assertEqual((says(**kw), says(True, 10, **kw)), (code, code))

    def test_the_power_limit_of_a_card_that_does_not_look_full(self):
        """In a real game at 1,000 fps, the card was at its power limit for a minute, but never more than 81% busy."""
        light = dict(gpu=lambda i: 75 + random.randint(-6, 6), gpu_w=127.1)
        at = lambda fps=1040, thread=0.66, **kw: run(**dict(light, **kw), g=lambda i: {"fps": fps + random.uniform(-.05, .05) * fps, "thread": thread})
        self.assertEqual(rules.limiter(at(), FACTS), ("gpu_power", "medium"))
        self.assertEqual(code(at(gpu_w=105.0)), "waiting")                                  # 81% of what it may use
        self.assertEqual(code(at(gpu=30)), "waiting")                                       # hardly any load at full power: one of the two is read wrong
        self.assertEqual(code(at(gpu_w=None)), "waiting")
        self.assertEqual(code(at(thread=0.97)), "cpu_thread")
        self.assertEqual(code(run(**light, g={"fps": 360, "thread": 0.5})), "cap")
        # more power is no answer if the limit was lowered because of heat, or if another program uses it
        self.assertEqual(rules.limiter(at(fps=310, gpu_c=87, gpu_w=88.0, gpu_lim=90.0, held={"swtherm": 0.5}), FACTS, {"gpu_lim": 130.0})[0], "waiting")
        self.assertEqual(code(at(fps=310, apps=[app("obs64", gpu=30)])), "waiting")
        x = rules.explain("gpu_power", at(fps=300), FACTS)
        self.assertIn("uses 127 W of the 130 W", x["detail"])
        self.assertIn("only 7", x["detail"])                                                # 75% busy, more or less
        self.assertNotIn("normal", x["detail"])
        after = rules.explain("gpu_power", at(fps=150, gpu=51, gpu_w=76.0, gpu_lim=127.0), FACTS)       # a verdict outlasts its load by a few seconds
        self.assertNotIn("sets its speed", after["detail"])
        low = at(fps=300, gpu_w=79.0, gpu_lim=80.0)
        self.assertEqual(rules.explain("gpu_power", low, FACTS)["level"], "warn")
        self.assertIn("low_budget", rules.contributors(low, FACTS, {}, code(low)))

    def test_more_frames_than_the_screen_can_show(self):
        fast = lambda fps, **kw: run(20, gpu=35, boost=0, cpu_top=2700, g=lambda i: {"fps": (fps(i) if callable(fps) else fps) + random.uniform(-40, 40), "thread": 0.88}, **kw)
        x = rules.explain("cpu_thread", fast(1236), FACTS)
        self.assertEqual(x["level"], "ok")
        for words, where in (("360 Hz", "detail"), ("one processor core", "detail"), ("Nothing needs changing", "advice"), ("(If Frame Generation is on, ", "advice")):
            self.assertIn(words, x[where])
        self.assertNotIn("shadows", x["advice"])
        self.assertEqual([rules.say(x), rules.say(x, True)], ["The game runs faster than your screen can show", "The game ran faster than your screen can show"])
        self.assertNotIn("boost_off", rules.contributors(fast(1236), FACTS, {}, "cpu_thread"))
        # below twice the refresh rate, with a slow part, or on an unknown screen, all is as it was
        for ss, facts in ((fast(600), FACTS), (fast(lambda i: 1900 if i % 10 < 7 else 150), FACTS), (fast(1236), dict(FACTS, refresh=None)),
                          (fast(150), dict(FACTS, refresh=(2560, 1440, 60, 360)))):           # a screen that is only set too low
            x = rules.explain("cpu_thread", ss, facts)
            self.assertEqual((x["level"], "shadows" in x["advice"], rules.say(x)), ("warn", True, "One processor core holds the game back"))
            self.assertIn("boost_off", rules.contributors(ss, facts, {}, "cpu_thread"))
        for fault in ("gpu_heat", "cpu_heat", "battery", "wrong_gpu", "gpu_brake", "vram", "paging", "gpu_held", "bg_cpu", "bg_gpu"):      # worth fixing at any frame rate
            self.assertEqual(rules.explain(fault, fast(1236), FACTS)["level"], rules.LEVEL[fault], fault)
            self.assertEqual(rules.say(rules.explain(fault, fast(1236), FACTS)), rules.SAY[fault][0])

    def test_a_slow_part_of_a_very_fast_game(self):
        """A tenth of a whole game is enough to be worth a word. But not if the player has set a cap for that time: nothing was slow then."""
        def fine(slow, rate):
            ss = run(200, gpu=35, g=lambda i: {"fps": rate(i) if i < slow else 1300 + random.uniform(-90, 90), "thread": 0.88})
            return rules.explain("cpu_thread", ss, FACTS)["level"] == "ok"
        uneven, capped = lambda i: 150 + random.uniform(-40, 40), lambda i: 240 + random.uniform(-.5, .5)
        self.assertEqual([fine(n, uneven) for n in (0, 16, 24, 38, 60)], [True, True, False, False, False])
        self.assertEqual([fine(n, capped) for n in (24, 38, 60)], [True, True, False])
        self.assertFalse(fine(38, lambda i: 190 + random.uniform(-.5, .5)))     # just as even, but nobody sets a cap there

    # the first seconds of a real game at 60 fps. Windows counts whole frames, so a steady rate is never quite even, and the first second in front has none
    STEADY = [None, 59.8, 58.8, 60.3, 60.0, 59.2, 61.1, 59.6, 60.2, 59.2, 60.3, 60.1, 59.3, 61.2, 60.3, 59.2, 60.3, 59.9, 60.4, 59.2]

    def test_a_cap_after_a_few_seconds(self):
        """Each look at another window starts the seconds in front anew. Until a cap was sure, the processor got the blame."""
        facts = dict(FACTS, refresh=(2560, 1600, 60, 165))
        def says(n, rate=lambda i: self.STEADY[i], soon=True, gpu=62, thread=0.83):
            away = run(20, g={"fg": False, "fps": None})
            return rules.limiter(away + run(n, 120, gpu=gpu, g=lambda i: {"fps": rate(i), "thread": thread}), facts, soon=soon)
        self.assertEqual([says(n, soon=False)[0] for n in range(6, 17)], ["cpu_thread"] * 10 + ["cap"])
        self.assertEqual([says(n) for n in (5, 6, 16)], [("reading", "low"), ("cap", "medium"), ("cap", "high")])
        self.assertEqual({says(n)[0] for n in range(7, 16)}, {"cap", "reading"})                         # not always even enough to say so, but never the processor
        even, uneven = lambda i: 60 + (-1) ** i * 0.1 if i else None, lambda i: 57 + i * 7 % 11 if i else None
        self.assertEqual({says(n, even) for n in range(6, 16)}, {("cap", "medium")})
        self.assertEqual({says(n, uneven) for n in range(6, 16)}, {("cpu_thread", "medium")})            # around 60 by chance, and told as soon as before
        self.assertEqual({says(n, lambda i: 83 if i else None) for n in range(6, 16)}, {("cpu_thread", "medium")})      # even, but at no known cap
        self.assertEqual(says(8, even, thread=0.95), ("reading", "low"))                                 # a nearly full core may be the reason as well
        self.assertEqual(says(8, thread=0.95), ("reading", "low"))                                       # this game really was at a cap
        self.assertEqual(says(8, uneven, thread=0.95), ("cpu_thread", "high"))
        self.assertEqual(says(8, even, gpu=98)[0], "gpu_full")
        late = lambda first, rate: lambda i: rate(i) if i >= first else None
        self.assertEqual([says(9, late(k, uneven))[0] for k in (9, 8, 5, 4)], ["cpu_thread", "reading", "reading", "cpu_thread"])   # without any rate, nothing is worth waiting for
        self.assertEqual([says(9, late(k, even))[0] for k in (6, 5)], ["reading", "cap"])

    def test_a_few_seconds_count_only_until_there_are_enough(self):
        """With 15 frame rates, or in a game that stands still, all is judged as it always was."""
        facts = dict(FACTS, refresh=(2560, 1600, 60, 165))
        for _ in range(400):
            thread, gpu, by, still = random.choice((.5, .7, .83, .95)), random.choice((40, 62, 88, 98)), random.choice((.1, .7, 1.4, 6)), random.randrange(12)
            n = random.randrange(20, 40)
            ss = run(n, gpu=gpu, g=lambda i: {"thread": thread, "fps": 0.0 if n - 1 - still <= i < n - 1 else 60 + random.uniform(-by, by)})
            self.assertEqual(rules.limiter(ss, facts, soon=True), rules.limiter(ss, facts), (thread, gpu, by, still))

    # half a minute of a real game that was capped at 120: a sharp lower edge, and stray seconds above it
    JUMPY = [120.1, 119.7, 122.4, 140.8, 144.6, 128.2, 126.5, 123.7, 122.7, 120.1, 128.8, 139.4, 121.9, 123.5, 121.4,
             120.5, 119.5, 121.3, 119.4, 120.7, 120.2, 121.3, 121.7, 121.2, 120.1, 123.2, 123.5, 119.0, 119.4, 120.0]

    def jumpy(self, rate=lambda f: f, **g):
        return run(30, gpu=28, g=lambda i: dict({"thread": 0.79}, fps=rate(self.JUMPY[i]), **g))

    def test_a_cap_that_the_rate_jumps_over(self):
        ss = self.jumpy()
        ss[12]["game"]["fps"] = 62.0                    # a hitch doesn't hide it
        self.assertIsNone(rules.find_cap(ss[:20], FACTS))
        self.assertEqual(rules.limiter(ss, FACTS), ("cap", "medium"))
        self.assertIn("keeps coming back to 120 fps (a 120 fps cap)", rules.explain("cap", ss, FACTS)["detail"])

    def test_a_full_processor_is_no_cap_that_the_rate_jumps_over(self):
        full = [dict(s, game=dict(s["game"], thread=0.97)) for s in self.jumpy(lambda f: f + (f > 121) * 2)]
        self.assertEqual(code(full), "cpu_thread")

    def test_a_free_rate_near_a_cap_is_no_cap(self):
        edge = lambda rate: rules.edge_cap(run(30, g=lambda i: {"fps": rate(i)}), FACTS)
        self.assertIsNotNone(edge(lambda i: self.JUMPY[i]))
        self.assertIsNone(edge(lambda i: 240 - self.JUMPY[i]))                      # the same, upside down: 120 is the most, not the least
        self.assertIsNone(edge(lambda i: self.JUMPY[i] - 9))                        # a sharp edge at 111, which is no cap
        self.assertIsNone(edge(lambda i: self.JUMPY[i] if i < 20 else 158.0 + i % 5))                   # lifted ten seconds ago
        self.assertIsNone(edge(lambda i: 60.0 if i < 18 else 118.0))                # a menu, and then the game
        self.assertIsNone(edge(lambda i: 119.5 + i * 0.18))                         # it only drifts by, up or down
        self.assertIsNone(edge(lambda i: 125 - i * 0.18))
        self.assertIsNone(edge(lambda i: (130 if i < 15 else 120) + i % 2))         # one area of the game, and then another
        self.assertTrue(all(edge(lambda i: self.JUMPY[(i + k) % 30]) for k in range(30)))
        taken = sum(bool(edge(lambda i: random.gauss(123, 5))) for _ in range(300))
        self.assertLessEqual(taken, 6)

    def test_only_a_pc_with_room_to_spare_is_at_a_cap_it_jumps_over(self):
        jumpy = lambda thread=0.7, **kw: code(run(30, g=lambda i: {"thread": thread, "fps": self.JUMPY[i]}, **dict({"gpu": 28}, **kw)))
        self.assertEqual(jumpy(), "cap")
        for kw in (dict(gpu=92, gpu_w=118.0), dict(gpu=91, gpu_w=None, gpu_lim=None), dict(thread=0.88), dict(cpu=82.0),
                   dict(cpu_limit=70, cpu_top=2000)):
            self.assertNotEqual(jumpy(**kw), "cap", kw)

    def test_the_caps_of_a_whole_game(self):
        part = lambda n, rate: run(n, gpu=28, g=lambda i: {"thread": 0.7, "fps": rate(i)})
        play = part(300, lambda i: self.JUMPY[i % 30])
        for end in (part(30, lambda i: 60.0), part(20, lambda i: 144.0)):           # a menu or another cap at the end is not the cap of the game
            self.assertIn("keeps coming back to 120 fps (a 120 fps cap)", rules.explain("cap", play + end, FACTS)["detail"])
        self.assertIn("sits at 137 fps (a steady cap)", rules.explain("cap", part(60, lambda i: 137.0), FACTS)["detail"])

    def test_a_cap_is_told_with_the_load_of_now(self):
        jumpy = lambda i: {"thread": 0.7, "fps": self.JUMPY[i % 30]}
        ss = run(27, gpu=99, g=jumpy) + run(3, 127, gpu=28, g=lambda i: jumpy(27 + i))
        self.assertEqual(code(ss), "cap")
        self.assertIn("is only 28% busy", rules.explain("cap", ss, FACTS, None, rules.latest(ss))["detail"])
        self.assertIn("runs at a low clock", rules.explain("cap", ss, FACTS)["detail"])      # a report tells of all these seconds

    def test_what_is_over_is_not_listed_any_more(self):
        loud = dict(apps=[app("obs64", cpu=5, gpu=15)], disk=95.0, disk_ms=30.0, dpc=9.0, cpu_c=99.0, zone_reason=1, ram_free=1e9)
        busy = run(10, gpu=98, **loud)
        self.assertLessEqual({"bg_gpu", "bg_cpu", "disk", "dpc", "cpu_slowed", "ram_low"}, set(rules.contributors(busy, FACTS, {}, "gpu_full")))
        self.assertEqual(rules.contributors(busy[:7] + run(3, 107, gpu=40, g=lambda i: {"thread": 0.96}), FACTS, {}, "cpu_thread"), [])

    def test_a_verdict_does_not_return_to_what_is_over(self):
        now = lambda i: {"thread": 0.96}
        for old in (dict(zone_reason=1), dict(held={"brake": 0.5}), dict(held={"hwtherm": 0.2}), dict(ram_free=1e9, pages_in=4000)):
            ss = run(12, gpu=100, g=now, **old) + run(10, 112, gpu=40, g=now)
            self.assertEqual([code(ss[:12 + n]) for n in range(3, 11)], ["cpu_thread"] * 8, old)
            self.assertEqual([len(rules.latest(ss[:12 + n])) for n in range(2, 11)], [10, 3, 4, 5, 6, 7, 8, 9, 10])

    def test_one_second_is_no_verdict(self):
        light = dict(gpu=40, g=lambda i: {"thread": 0.6})
        for blip in (dict(pages_in=3000, ram_free=1.2e9), dict(held={"hwtherm": 0.06})):
            calm = {"ram_free": 1.2e9} if "ram_free" in blip else {}
            ss = run(7, gpu=98, **calm) + run(1, 107, **light, **blip) + run(2, 108, **light, **calm)
            self.assertEqual(code(ss), "waiting", blip)

    def test_dlss_only_for_nvidia(self):
        say = lambda code, vendor: rules.explain(code, run(10), dict(FACTS, gpu_vendor=vendor))["advice"]
        for code in ("gpu_full", "cpu_full", "cpu_thread"):
            self.assertIn("DLSS", say(code, 0x10DE))
            self.assertIn("DLSS", say(code, None))      # a game recorded by an older Headroom may not tell
            for vendor in (0x1002, 0x8086):
                self.assertNotIn("DLSS", say(code, vendor))
                self.assertIn("FSR", say(code, vendor))

    def test_the_processors_short_name(self):
        for name, short in (("Intel(R) Core(TM) Ultra 9 285H", "Core Ultra 9 285H"), ("Intel(R) Core(TM) i7-10750H CPU @ 2.60GHz", "Core i7-10750H"),
                            ("AMD Ryzen 9 8945HS w/ Radeon 780M Graphics", "Ryzen 9 8945HS"), ("AMD Ryzen 5 5600H with Radeon Graphics", "Ryzen 5 5600H"),
                            ("AMD Ryzen AI 9 HX 370 w/ Radeon 890M", "Ryzen AI 9 HX 370"), ("AMD Ryzen 7 5800X 8-Core Processor", "Ryzen 7 5800X"), ("", "")):
            self.assertEqual(rules.chip({"cpu_name": name}), short)

    def test_where_to_look_for_a_cap(self):
        advice = lambda vendor: rules.explain("cap", run(20, gpu=40, g=lambda i: {"fps": 60.0}), dict(FACTS, gpu_vendor=vendor))["advice"]
        self.assertIn("(in the game's settings, or in the NVIDIA app or Control Panel)", advice(0x10DE))
        self.assertIn("(in the game's settings, or in AMD Software)", advice(0x1002))
        self.assertIn("(in the game's settings);", advice(None))

    def test_a_limit_ends_with_its_load(self):
        full, light = dict(gpu=100, gpu_w=123.0, gpu_lim=126.0), dict(gpu=41, gpu_w=78.0, gpu_lim=126.0)
        after = lambda n, **new: run(12, g=lambda i: {"thread": 0.97}, **full) + run(n, 112, g=lambda i: {"thread": 0.97}, **dict(light, **new))
        self.assertEqual([code(after(n)) for n in (0, 1, 2, 3, 4, 5, 10)], ["gpu_power"] * 3 + ["cpu_thread"] * 4)      # as in a real game
        self.assertEqual(code(after(3, gpu=lambda i: (41, 95, 41)[i])), "gpu_power")        # one light second or two are no change
        ss = after(3)
        self.assertIn("(41% busy)", rules.explain("cpu_thread", rules.latest(ss), FACTS)["detail"])
        self.assertEqual(len(rules.latest(after(0))), rules.WINDOW)
        menu = run(12, gpu=40, g=lambda i: {"thread": 0.97}) + run(3, 112, gpu=40, g=lambda i: {"thread": 0.3, "fps": 60.0 + 20 * i})
        self.assertEqual(code(menu), "waiting")                                              # not a full core any more

    def test_cap_on_a_card_that_slowed_its_clock(self):
        ss = run(gpu=95, gpu_mhz=1100, gpu_w=45.0, g=lambda i: {"fps": 60 + random.uniform(-.2, .2)})
        self.assertEqual(rules.limiter(ss, FACTS), ("cap", "medium"))
        self.assertIn("low clock (1100 MHz)", rules.explain("cap", ss, FACTS)["detail"])

    def test_a_very_warm_processor_is_mentioned(self):
        also = lambda warm: rules.contributors(run(cpu_c=warm, **POWER), FACTS, {}, "gpu_power")
        self.assertIn("cpu_hot", also(97))
        for warm in 96, None:
            self.assertNotIn("cpu_hot", also(warm))
        self.assertNotIn("cpu_hot", rules.contributors(run(cpu_c=99), FACTS, {}, "cpu_heat"))      # which already says so

    def test_heat_is_not_blamed_when_it_sets_nothing(self):
        ss = run(zone_reason=1, **POWER)                                                      # the card is the limit
        self.assertEqual(code(ss), "gpu_power")
        self.assertIn("cpu_slowed", rules.contributors(ss, FACTS, {}, "gpu_power"))
        ss = run(gpu=60, gpu_c=85, gpu_w=80.0, held={"swtherm": 0.3}, g=lambda i: {"thread": 0.98})
        self.assertEqual(code(ss), "cpu_thread")

    def test_promised_memory_is_not_used_memory(self):
        self.assertEqual(code(run(commit=93.0, ram_free=14e9, pages_in=2000)), "gpu_full")

    def test_a_lowered_limit_is_not_called_the_best(self):
        ss = run(gpu_lim=118.0, gpu_w=117.0, held={"power": 1.0})
        self.assertNotIn("as fast as", rules.explain("gpu_power", ss, FACTS, {"gpu_lim": 130.0})["advice"])
        self.assertIn("as fast as", rules.explain("gpu_power", ss, FACTS, {"gpu_lim": 119.0})["advice"])

    def test_advice_names_what_can_be_closed(self):
        ss = run(ram_free=9e8, pages_in=4000, apps=[app("Memory Compression", ram=5e9), app("brave", ram=2e9)])
        self.assertIn("biggest: brave", rules.explain("paging", ss, FACTS)["advice"])
        self.assertIn("Full screen", rules.explain("bg_gpu", run(apps=[app("dwm", gpu=12)]), FACTS)["advice"])
        x = rules.explain("bg_cpu", run(apps=[app("HandBrake", cpu=7), app("MsMpEng", cpu=.4)]), FACTS)
        self.assertNotIn("Windows is updating", x["advice"])

    def test_not_in_front(self):
        self.assertEqual(code(run(g={"fg": False})), "away")
        self.assertEqual(code(run(20, g={"fg": False}) + run(3, start=120)), "reading")

    def test_seconds_from_before_alt_tab_do_not_count(self):
        ss = run(20, ac=False) + run(2, start=120, g={"fg": False}) + run(8, start=122)
        self.assertEqual(code(ss), "gpu_full")

    def test_missing_readings(self):
        none = dict(gpu=None, gpu_w=None, gpu_lim=None, gpu_c=None, gpu_mhz=None, vram=None, vram_total=None, cpu_c=None,
                    cpu_w=None, cpu_mhz=None, gpu_target=None, boost=None, cpu_top=None, cpu_base=None)
        bare = dict(FACTS, refresh=None, gpu_max_w=None)
        ss = run(**none, g={"thread": None, "fps": None})
        c, _ = rules.limiter(ss, bare)
        for k in list(rules.NAME):                       # no text may fail for want of a sensor
            rules.explain(k, ss, bare)
            rules.explain(k, [], bare)
        rules.contributors(ss, bare, {}, c)
        rules.precheck(run(game=False, **none), bare)

    def test_every_code_has_name_and_level(self):
        self.assertFalse(set(rules.LEVEL) - set(rules.NAME))
        found = {f: set(re.findall(r'(?:return \(?|else \(?|append\(|insert\(0, )"(\w+)"', inspect.getsource(f))) - {"high", "medium", "low"} for f in (rules.limiter, rules.contributors)}
        self.assertTrue(all(len(codes) > 15 for codes in found.values()), found)
        for codes in found.values():
            self.assertEqual(codes - set(rules.LEVEL), set())
        self.assertEqual(found[rules.limiter] - set(rules.SAY), {"none", "away", "reading"})
        for k in rules.NAME:
            x = rules.explain(k, run(), FACTS)
            for part in (x["title"], x["detail"], x["advice"]):
                self.assertNotIn("None", part)


class Precheck(unittest.TestCase):
    def test_ready(self):
        c = rules.precheck(run(30, game=False), dict(FACTS, memory_integrity=False))
        self.assertEqual((c["level"], c["title"]), ("ok", "Ready to play"))

    def find(self, word, **kw):
        c = rules.precheck(run(30, game=False, **kw), FACTS)
        hit = [i for i in c["items"] if word in i["title"] + i["detail"]]
        self.assertTrue(hit, (word, c))
        self.assertNotEqual(c["level"], "ok")
        return hit[0]

    def test_load_before_the_game(self):
        x = self.find("Processor already", cpu=31.0, apps=[app("HandBrake", cpu=4.2)])
        self.assertEqual(x["level"], "bad")
        self.assertIn("HandBrake 26%", x["detail"])
        self.find("Graphics card already", gpu=35, gpu_w=45.0, apps=[app("wallpaper64", gpu=33)])
        self.find("video memory already", vram=6e9, apps=[app("brave", vram=2e9)])
        self.find("of memory free", ram_free=3e9, apps=[app("chrome", ram=9e9)])
        self.find("Drive", disk=70.0, disk_bps=1e8, apps=[app("steam", io=9e7)])

    def test_a_card_at_rest_is_free(self):
        """It runs so slowly that drawing the desktop alone took 37% of a real card, at 23 of 200 W. Both real PCs were told to fix that."""
        says = lambda **kw: [(x["level"], x["title"], x["detail"]) for x in rules.precheck(run(30, game=False, **kw), FACTS)["items"] if x["title"].startswith("Graphics card")]
        for load, watts, limit in ((37, 23.0, 200.0), (35, 29.0, 130.0)):
            self.assertEqual(says(gpu=load, gpu_w=watts, gpu_lim=limit), [("ok", "Graphics card is free", "%d%% busy, but it only draws %.0f of %.0f W." % (load, watts, limit))])
        self.assertEqual(says(gpu=3, gpu_w=24.0), [("ok", "Graphics card is free", "3% busy, 24 W.")])
        # a program at work, also on a card that may use far more, or the watts can't tell
        for load, watts, limit in ((35, 62.0, 200.0), (60, 95.0, 450.0), (35, 45.0, 450.0), (80, 48.0, 200.0), (85, 30.0, 130.0), (50, 0.0, 130.0), (35, None, 130.0), (35, 23.0, None)):
            self.assertEqual([x[:2] for x in says(gpu=load, gpu_w=watts, gpu_lim=limit)], [("bad", "Graphics card already %d%% busy" % load)], (load, watts, limit))

    def test_the_watts_show_the_limit_when_the_counter_does_not(self):
        ss = run(gpu=99, gpu_w=lambda i: 118 + i % 5, gpu_lim=124.5, gpu_mhz=1900, reasons=4)     # seconds of real play
        self.assertEqual(rules.limiter(ss, FACTS), ("gpu_power", "high"))

    def test_nearly_full_card_at_its_power_limit(self):
        for thread in (0.8, 0.5):
            for fps in (lambda i: 120 + random.uniform(-.3, .3), lambda i: 120 + random.uniform(-9, 9)):
                ss = run(gpu=88, gpu_w=126.0, held={"power": 0.3}, g=lambda i: {"thread": thread, "fps": fps(i)})
                self.assertEqual(code(ss), "gpu_power")

    def test_without_a_frame_rate_a_cap_is_possible(self):
        ss = run(gpu=40, g={"fps": None, "thread": 0.95})
        self.assertEqual(rules.limiter(ss, FACTS), ("cpu_thread", "medium"))
        for facts in (FACTS, dict(FACTS, linux="CachyOS", desktop="KDE")):
            x = rules.explain("cpu_thread", ss, facts)
            self.assertIn("frame cap can look the same", x["detail"])
            self.assertEqual([rules.say(x), rules.say(x, True)], ["One processor core or a frame cap holds the game back", "One processor core or a frame cap held the game back"])
            self.assertTrue(x["advice"].startswith("First see if a frame cap is on, such as V-Sync"), x["advice"])
            self.assertIn("If there is none, lower view distance", x["advice"])
        # with a frame rate, a cap would have shown
        x = rules.explain("cpu_thread", run(gpu=40, g=lambda i: {"fps": 88 + i * 7 % 23, "thread": 0.95}), FACTS)
        self.assertEqual(rules.say(x, True), "One processor core held the game back")
        self.assertTrue(x["advice"].startswith("Lower view distance"), x["advice"])

    def test_data_that_never_touched_the_drive_names_nobody(self):
        # reading files kept in memory and talking to other programs counts as reading and writing too
        x = self.find("Drive", disk=70.0, disk_bps=3e7, apps=[app("python", io=4.5e8), app("steam", io=2.5e7)])
        self.assertIn("steam", x["detail"])
        self.assertNotIn("python", x["detail"])

    def test_one_app_filling_one_core(self):
        # 1 of 16 cores is only 6%, but it is the core a game's main thread may want
        self.find("Processor already", cpu=8.0, apps=[app("stuck", cpu=1.0)])

    def test_state_of_the_laptop(self):
        self.find("battery", ac=False)
        self.find("Charger", batt_w=-12.0)
        self.find("Low power limit", gpu_lim=60.0)
        self.find("Already hot", gpu_c=78)

    def test_measuring(self):
        self.assertEqual(rules.precheck(run(3, game=False), FACTS)["level"], "wait")

    def test_adaptive_cpu_threshold(self):
        self.assertEqual(rules.busy_cpu_threshold({"gpu_max_w": 60}), 20.0)
        self.assertEqual(rules.busy_cpu_threshold({"gpu_max_w": 130}), 35.0)
        self.assertEqual(rules.busy_cpu_threshold({"gpu_max_w": 175}), 47.0)
        self.assertEqual(rules.busy_cpu_threshold({}), rules.BUSY_CPU)
        # Non-G-Helper laptop with high CPU draw reducing GPU limit
        ss = run(20, mode=None, boost=6, cpu_w=46.0, gpu_lim=100.0, gpu_w=98.0)
        x = rules.explain("gpu_power", ss, dict(FACTS, ghelper=None))
        self.assertIn("taking power", x["advice"])
        self.assertIn("boost", x["advice"])

    def test_a_quiet_mode_may_hold_the_processor_back(self):
        """Without G-Helper nobody knows the processor's power limit, so the laptop's faster mode is worth a try."""
        for how in (dict(cpu=45.0, g={"thread": .97}), dict(cpu=95.0)):
            ss = run(20, gpu=60, gpu_w=60.0, cpu_w=45.0, **how)
            code = rules.limiter(ss, FACTS)[0]
            self.assertIn(code, ("cpu_thread", "cpu_full"))
            self.assertIn("fastest one in the laptop's own app", rules.explain(code, ss, FACTS)["advice"])
            ss = [dict(s, mode="Balanced") for s in ss]     # with it the limit is known, and this is not it
            self.assertNotIn("own app", rules.explain(code, ss, dict(FACTS, ghelper=MODES))["advice"])
            for power, advised in ((dict(batt_w=-12.0), False), (dict(batt_w=-2.0), True), (dict(batt_w=20.0), True), (dict(batt=None), False)):
                ss = run(20, gpu=60, gpu_w=60.0, cpu_w=45.0, **how, **power)    # a charger that can't keep up; no battery to be seen
                self.assertEqual(rules.limiter(ss, FACTS)[0], code)
                self.assertEqual("own app" in rules.explain(code, ss, FACTS)["advice"], advised, (code, power))

    def test_a_screen_behind_the_built_in_graphics(self):
        with_ = lambda g={}, code="gpu_full", **kw: "detour" in rules.contributors(run(20, g=lambda i: dict({"via": "Iris Xe"}, **g), **kw), FACTS, {}, code)
        self.assertTrue(with_())
        self.assertTrue(with_(code="cpu_thread"))
        for no in (with_({"via": ""}), with_({"via": None}), with_({"gpu": 2.0, "igpu": 90.0}), with_({"gpu": 0.1}, code="waiting"), with_(ac=False), with_(code="cap"), with_(code="wrong_gpu")):
            self.assertFalse(no)
        self.assertNotIn("detour", rules.contributors(run(20), FACTS, {}, "gpu_full"))          # games saved before 0.1.3 know nothing of it
        self.assertFalse("detour" in rules.contributors(run(20, g=lambda i: {"via": "Iris Xe" if i < 15 else ""}), FACTS, {}, "gpu_full"))     # the laptop has switched
        said = lambda facts=FACTS, **kw: rules.explain("detour", run(20, g=lambda i: {"via": "Iris Xe"}, **kw), facts)
        self.assertIn("built-in graphics (Iris Xe) put each frame on the screen", said()["detail"])
        self.assertIn("graphics (Intel Arc 140T GPU) put", rules.explain("detour", run(20, g=lambda i: {"via": "Intel(R) Arc(TM) 140T GPU (16GB)"}), FACTS)["detail"])
        self.assertIn("MUX switch", said()["advice"])
        self.assertIn("rather than into the mainboard", said(batt=None)["advice"])
        self.assertIn("In G-Helper, try Ultimate", said(dict(FACTS, ghelper=[{"name": "Turbo"}]))["advice"])

    def test_only_one_memory_stick(self):
        one = {"sticks": 1, "slots": 2, "gb": 16.0, "soldered": False, "alone": True}
        said = lambda memory: [(i["level"], i["detail"]) for i in rules.precheck(run(20, game=False), dict(FACTS, memory=memory))["items"] if "memory slot" in i["title"]]
        (level, detail), = said(one)
        self.assertEqual(level, "info")
        self.assertIn("All 16 GB sit in 1 of 2 slots", detail)
        self.assertEqual(rules.precheck(run(20, game=False), dict(FACTS, memory=one))["title"], rules.precheck(run(20, game=False), FACTS)["title"])     # nothing to fix before playing
        for memory in (None, dict(one, sticks=2, alone=False)):
            self.assertEqual(said(memory), [])
        ss = run(20, gpu=60, gpu_w=60.0, g=lambda i: {"thread": 0.97})
        for code, facts, advised in (("cpu_thread", dict(FACTS, memory=one), True), ("cpu_full", dict(FACTS, memory=one), True), ("gpu_full", dict(FACTS, memory=one), False),
                                     ("cpu_thread", dict(FACTS, memory=None), False), ("cpu_thread", FACTS, False)):       # games saved before 0.1.3 know nothing of it
            self.assertEqual("only 1 of 2 slots" in rules.explain(code, ss, facts)["advice"], advised, code)

    def test_no_advice_to_use_what_is_not_there(self):
        """These four come from G-Helper itself; every other text must do without it."""
        for how in ({}, dict(gpu_lim=80.0, gpu_w=79.0, boost=0, cpu_top=2650, cpu_c=99, gpu_c=87), dict(ac=False, saver=True),
                    dict(gpu_w=None, gpu_lim=None, gpu_c=None, gpu_mhz=None, cpu_w=None, cpu_c=None)):
            for code in set(rules.NAME) - {"gpu_off", "slow_mode", "cpu_power", "gpu_clock"}:
                x = rules.explain(code, run(20, **how), FACTS)
                self.assertNotIn("G-Helper", x["title"] + x["detail"] + x["advice"], code)

    def test_audit_phase5_rules(self):
        # Non-G-Helper CPU throttling promoted into limiter() and no raw flags integer shown
        ss_cpu = run(15, gpu=55, cpu=45.0, cpu_limit=70, cpu_flags=4, cpu_base=3200, cpu_top=2200, mode=None)
        self.assertEqual(rules.limiter(ss_cpu, dict(FACTS, ghelper=None))[0], "cpu_capped")
        msg = rules.explain("cpu_capped", ss_cpu, dict(FACTS, ghelper=None))["detail"]
        self.assertNotIn("flags", msg.lower())
        # PDH mode softens gpu_full wording
        pdh_full = rules.explain("gpu_full", run(15, gpu=98, gpu_w=None, gpu_lim=None, gpu_c=None), dict(FACTS, gpu_source="pdh"))
        self.assertNotIn("nothing is holding it back", pdh_full["detail"])
        # Full-TDP gpu_power uses plain positive title
        fp = rules.explain("gpu_power", run(15, gpu=98, gpu_w=125.0, gpu_lim=128.0), FACTS, {"gpu_lim": 128.0})
        self.assertEqual(fp["title"], "Graphics card running at full power")
        # Absolute VRAM spill caught even without base growth
        ss_vram = run(15, vram=15.5e9, vram_total=16e9, g={"shared": 2.0e9})
        self.assertEqual(rules.limiter(ss_vram, FACTS, {"shared": 2.0e9})[0], "vram")
        # High commit charge triggers ram_low
        ss_commit = run(15, ram_free=2e9, ram_total=16e9, commit=97.0)
        self.assertIn("ram_low", rules.contributors(ss_commit, FACTS, {}, "gpu_full"))
        self.assertIn("commit", rules.explain("ram_low", ss_commit, FACTS)["detail"].lower())

    def test_promised_memory_alone_is_no_shortage(self):
        # a real game: 97% of the commit limit for half an hour with 4.3 GB free, and nothing was wrong
        self.assertNotIn("ram_low", rules.contributors(run(15, ram_free=4.3e9, commit=97.0), FACTS, {}, "gpu_full"))
        self.assertIn("ram_low", rules.contributors(run(15, ram_free=2.2e9, commit=60.0), FACTS, {}, "gpu_full"))

    def test_how_little_memory_is_little(self):
        for total, free, commit, low in ((8, .9, 60, True), (8, 1.3, 60, False), (8, 2.3, 97, False), (8, 1.1, 97, True),
                                         (16, 1.2, 60, True), (16, 1.6, 60, False), (16, 2.3, 97, True), (16, 2.6, 97, False),
                                         (32, 2.4, 60, True), (32, 2.8, 60, False), (64, 2.9, 60, True), (64, 5.0, 60, False)):
            w = run(15, ram_total=total * rules.GB, ram_free=free * rules.GB, commit=float(commit))
            self.assertEqual("ram_low" in rules.contributors(w, FACTS, {}, "gpu_full"), low, (total, free, commit))

    def test_a_hard_cap_counts_with_the_work_spread_out(self):
        for thread, cpu, limit in ((.58, 30.0, 40), (.59, 39.0, 25), (.3, 24.0, 60)):
            w = run(15, gpu=55, cpu=cpu, cpu_limit=limit, cpu_base=3000, cpu_top=1200, mode=None, g={"thread": thread})
            self.assertEqual(rules.limiter(w, dict(FACTS, ghelper=None))[0], "cpu_capped", (thread, cpu, limit))
        light = run(15, gpu=55, cpu=8.0, cpu_limit=60, cpu_base=3000, cpu_top=1200, mode=None, g={"thread": .2})
        self.assertNotEqual(rules.limiter(light, dict(FACTS, ghelper=None))[0], "cpu_capped")

    def test_intels_watts_are_not_the_whole_cards(self):
        w = run(held={"power": 1.0}, gpu_w=78.0, gpu_lim=100.0)
        self.assertEqual((code(w), code(w, dict(FACTS, gpu_source="igcl"))), ("gpu_held", "gpu_power"))

    def test_an_unknown_clock_is_not_a_low_one(self):
        w = run(25, gpu=97, gpu_w=60.0, gpu_mhz=None, g={"fps": 60})
        self.assertEqual(code(w), "gpu_full")

    def test_a_resting_processor_is_not_capped(self):
        flags = dict(cpu_flags=4, cpu_base=2900, mode=None)
        calm = run(15, gpu=55, cpu=18.0, cpu_top=2400, g={"thread": 0.35}, **flags)
        self.assertEqual(rules.limiter(calm, FACTS)[0], "waiting")
        self.assertNotIn("cpu_capped", rules.contributors(calm, FACTS, {}, "waiting"))
        fast = run(15, gpu=98, cpu=45.0, cpu_top=4500, **flags)                 # flagged, but faster than rated
        self.assertNotIn("cpu_capped", rules.contributors(fast, FACTS, {}, "gpu_full"))
        slow = run(15, gpu=98, cpu=45.0, cpu_top=2200, **flags)
        self.assertIn("cpu_capped", rules.contributors(slow, FACTS, {}, "gpu_full"))
        text = rules.explain("cpu_capped", slow, FACTS)["detail"]
        self.assertIn("now 2.2 GHz of its rated 2.9", text)
        self.assertNotIn("100%", text)

    def test_a_copied_heat_counter_is_no_heat(self):
        both = {"swtherm": 0.9, "power": 0.9}
        self.assertEqual(code(run(held=both, gpu_c=84, gpu_w=118.0)), "gpu_power")          # 91% of its limit, 3 degrees to go
        self.assertEqual(code(run(held=both, gpu_c=87, gpu_w=118.0)), "gpu_heat")
        self.assertEqual(code(run(held={"swtherm": 0.9}, gpu_c=84, gpu_w=118.0)), "gpu_heat")       # no copy: it means heat

    def test_a_limit_that_was_lowered_to_cool_the_card(self):
        before, hot = {"gpu_lim": 130.0}, dict(gpu_c=86, gpu_target=87, gpu_w=65.0, gpu_lim=69.0)
        said = lambda base=before, **kw: rules.limiter(run(**dict(hot, held={"swtherm": 0.9}, **kw)), FACTS, base)[0]
        self.assertEqual(said(), "gpu_heat")
        self.assertEqual(said(base={"gpu_lim": 70.0}), "gpu_power")             # a quiet mode's limit was that low before
        self.assertEqual(said(base={}), "gpu_power")
        self.assertEqual(rules.limiter(run(**dict(hot, gpu_c=70), held={"swtherm": 0.9}), FACTS, before)[0], "gpu_power")
        self.assertEqual(rules.limiter(run(**hot, held={"swtherm": 0.9, "power": 0.9}), FACTS, before)[0], "gpu_power")     # may be only a copy

    def test_a_limit_that_has_just_been_raised(self):
        up = lambda i: 80.0 if i < 20 else 130.0        # the card uses all it may, before and after
        w = run(25, held={"power": 0.9}, gpu_lim=up, gpu_w=lambda i: 0.97 * up(i) if i != 20 else 90.0)
        self.assertEqual(code(w), "gpu_power")

    def test_small_cards_spill_before_they_are_full(self):
        spill = lambda total, part, more: code(run(vram=part * total * rules.GB, vram_total=total * rules.GB, g={"shared": 3e8 + more}), base={"shared": 3e8})
        self.assertEqual((spill(8, .925, 2e9), spill(6, .89, 1.2e9)), ("vram", "vram"))
        for total, part, more in ((8, .925, 4e8), (8, .8, 2e9), (16, .925, 2e9)):
            self.assertNotEqual(spill(total, part, more), "vram", (total, part, more))
        full = run(vram=15.5e9, vram_total=16e9, g={"shared": 2e9})
        self.assertEqual(rules.limiter(full, FACTS, {"shared": 2e9}), ("vram", "medium"))   # nothing has grown: only probably

    def test_reading_back_memory_by_the_size_of_the_pc(self):
        for total, free, slow in ((64, 3.0, False), (64, 1.2, True), (32, 1.4, True), (16, .7, True), (16, 1.2, False), (8, .55, True)):
            w = run(ram_total=total * rules.GB, ram_free=free * rules.GB, pages_in=3000)
            self.assertEqual(code(w) == "paging", slow, (total, free))

    def test_a_laptops_own_chip_passes_the_picture_on(self):
        chip = lambda card, own: code(run(gpu=card, g={"gpu": card, "igpu": own, "thread": 0.3}))
        self.assertNotEqual(chip(4, 32), "wrong_gpu")
        self.assertEqual((chip(6, 90), chip(0, 60)), ("wrong_gpu", "wrong_gpu"))

    def test_a_boosting_processor_is_not_capped(self):
        busy = dict(gpu=97, cpu=45.0, cpu_limit=99, cpu_base=2900, mode=None)
        self.assertNotIn("cpu_capped", rules.contributors(run(15, cpu_top=4500, **busy), FACTS, {}, "gpu_full"))
        self.assertIn("cpu_capped", rules.contributors(run(15, cpu_top=2900, **busy), FACTS, {}, "gpu_full"))

    def test_amds_driver_gives_no_reason(self):
        text = rules.explain("gpu_full", run(gpu=98, gpu_w=30.0, gpu_lim=None, gpu_c=99), dict(FACTS, gpu_source="adlx"))["detail"]
        self.assertNotIn("nothing is holding it back", text)
        self.assertIn("30 W, 99 °C", text)

    def test_on_battery(self):
        w = run(9, gpu_w=115.0, cpu_w=42.0) + run(1, 109, ac=False, gpu_w=31.0, cpu_w=14.0, gpu_lim=45.0)
        self.assertIn("(now 31 W and 14 W)", rules.explain("battery", w, FACTS)["detail"])
        low = run(15, ac=False, gpu_lim=45.0)
        self.assertEqual({"low_budget", "budget_cut"} & set(rules.contributors(low, FACTS, {"gpu_lim": 130.0}, "battery")), set())

    def test_the_check_and_the_verdict_agree(self):
        titles = lambda **kw: [i["title"] for i in rules.precheck(run(15, game=False, **kw), FACTS)["items"]]
        slowed = "Processor is being slowed down"
        self.assertNotIn(slowed, titles(zone_reason=2))
        self.assertNotIn(slowed, titles(zone_reason=lambda i: int(i == 12)))
        self.assertIn(slowed, titles(zone_reason=1))
        gone = titles(eco=True, gpu=lambda i: 3 if i < 10 else None)                        # switched off a moment ago
        self.assertIn("Graphics card switched off", gone)
        self.assertNotIn("Graphics card is free", gone)
        idle = rules.precheck(run(15, game=False, boost=0, cpu_top=1200), FACTS)["items"]
        self.assertNotIn("fastest core", " ".join(i["detail"] for i in idle))               # it has nothing to do
        full = rules.precheck(run(15, game=False, vram=16.5e9, vram_total=16e9), FACTS)["items"]
        self.assertNotIn("Leaves -", " ".join(i["detail"] for i in full))

    def test_what_cant_be_read_is_not_called_zero(self):
        chip = dict(gpu_w=None, gpu_lim=None, gpu_c=None, gpu_mhz=None, gpu_target=None, vram=None, vram_total=None, mode=None)
        facts = dict(FACTS, gpu_max_w=None, gpu_max_mhz=None, gpu_source="pdh")
        texts = [i["title"] + i["detail"] + i["advice"] for load in (3, 40)
                 for i in rules.precheck(run(15, game=False, cpu_c=88.0, **dict(chip, gpu=load)), facts)["items"]]
        limited = run(15, **dict(chip, gpu=98, gpu_w=14.0), held={"power": 1.0})
        self.assertEqual(rules.limiter(limited, facts)[0], "gpu_power")
        texts += [" ".join(map(str, rules.explain(c, limited, facts).values())) for c in ("gpu_power", "gpu_full", "battery")]
        texts += [rules.explain("gpu_heat", run(15, **dict(chip, gpu=98, gpu_c=90)), facts)["detail"]]
        texts += [" ".join(map(str, rules.explain("gpu_power", run(15, **dict(chip, gpu=98)), facts).values()))]
        for missing in ("gpu_w", "gpu_c", "gpu_mhz", "cpu_w"):                  # a card that lacks a single sensor
            some = run(15, **dict(gpu=98, gpu_w=60.0, gpu_lim=100.0, gpu_c=72, gpu_mhz=2000, cpu_w=40.0) | {missing: None})
            texts += [" ".join(map(str, rules.explain(c, some, f, {"gpu_lim": 125.0}).values())) for c in ("gpu_full", "gpu_power", "gpu_held", "gpu_heat", "budget_cut")
                      for f in (FACTS, dict(FACTS, gpu_max_w=100.0)) if (c, missing) not in (("gpu_held", "gpu_w"), ("gpu_heat", "gpu_c"))]
        for t in texts:
            self.assertNotRegex(t, r"(?<![\d.])0 (W|°C|MHz)", t)
        self.assertTrue(any("Processor sensor 88 °C" in t for t in texts))


# As a real desktop PC has them: an i7-13700F, an RTX 4070 that may use 200 W, and a screen at 144 Hz
DESKTOP = dict(gpu_name="RTX 4070", gpu_max_w=200.0, cpu_name="Intel(R) Core(TM) i7-13700F", refresh=(5120, 1440, 144, 144))
# What only a laptop has, or only makes sense for one
PORTABLE = re.compile(r"[Ll]aptop|USB-C|battery icon|Fn\+|clear the vents|[Ll]ift|MUX|share one power|that both share|Battery saver on older|Power & battery")


class WithoutABattery(unittest.TestCase):
    """A PC without a battery is a desktop PC, on which much of the advice for laptops makes no sense."""

    def setUp(self):
        random.seed(6)

    def both(self, **facts):
        """The facts of the same PC with Windows and with Linux."""
        return dict(FACTS, **{**DESKTOP, **facts}), on(**{**DESKTOP, **facts})

    def test_no_text_is_about_a_laptop(self):
        ways = ({}, dict(gpu=98, gpu_w=198.0, gpu_lim=200.0), dict(gpu=70, gpu_w=198.0, gpu_lim=200.0), dict(gpu_lim=120.0, gpu_w=119.0, boost=0, cpu_top=2650, cpu_c=99, gpu_c=87),
                dict(gpu_lim=185.0, gpu_w=184.0, cpu_w=70.0), dict(ac=False, saver=True), dict(ac=False, eco="auto"), dict(cpu_limit=60, zone_reason=1, saver=True), dict(mode="Turbo", gpu_lim=120.0), dict(mode="Balanced", gpu_lim=150.0),
                dict(gpu_w=None, gpu_lim=None, gpu_c=None, gpu_mhz=None, cpu_w=None, cpu_c=None))
        for power, windows, helper, maker, normal in (("Balanced", 11, None, 0x10DE, None), ("Best power efficiency", 10, None, 0x1002, None), ("Low power", 11, MODES, 0x10DE, 160.0),
                                                      ("Performance", 10, MODES, 0x8086, None), ("", 11, None, 0x8086, None), ("Balanced", 11, None, 0x10DE, 190.0)):
            for facts, how in itertools.product(self.both(power_mode=power, windows=windows, ghelper=helper, gpu_vendor=maker, gpu_base_w=normal), ways):
                if facts.get("linux"):
                    facts = {k: v for k, v in facts.items() if k != "windows"} | {"ghelper": None}
                ss, idle = run(12, batt=None, **how), run(12, game=False, batt=None, **how)
                self.assertFalse(rules.is_laptop(ss))
                said = [(c, t) for c in {*rules.SAY, *rules.NAME} for x in (rules.explain(c, ss, facts, {"gpu_lim": 200.0}),)
                        for t in (x["title"], x["detail"], x["advice"], rules.say(x), rules.say(x, True), rules.called(c, False))]
                said += [("check", i[k]) for i in rules.precheck(idle, facts)["items"] for k in ("title", "detail", "advice")]
                for c, text in said:
                    self.assertIsNone(re.search("laptop", text, re.I) if c in ("charger", "battery") else PORTABLE.search(text), (c, text))
                    self.assertIsNone(re.search(r"None|%[sd]|  |\.\.|, ,", text), (c, text))

    def test_what_it_says_instead(self):
        for facts in self.both():
            says = lambda code, base=200.0, **kw: rules.explain(code, run(20, batt=None, cpu_w=90.0, **kw), facts, {"gpu_lim": base})
            x = says("gpu_power", gpu=98, gpu_w=198.0, gpu_lim=200.0)
            self.assertEqual((x["title"], x["detail"]), ("Graphics card running at full power", "The graphics card is 98% busy and uses 198 W of the 200 W it is allowed. This is normal full-power operation."))
            self.assertTrue(x["advice"].startswith("This is about as fast as this card goes. For more frames, lower the graphics settings"))
            self.assertEqual(says("gpu_power", gpu=98, gpu_w=148.0, gpu_lim=150.0)["advice"], "The card can get up to 200 W. A program that tunes the graphics card can raise its power limit, which also makes more heat.")
            x = says("low_budget", gpu_lim=120.0)
            self.assertEqual((x["detail"], x["advice"]), ("The graphics card may use 120 W; it can be allowed up to 200 W.", rules.TUNE))
            self.assertEqual(says("budget_cut", gpu_lim=150.0)["advice"], "A program that tunes the graphics card has likely changed it, so look at the power limit there.")
            self.assertEqual(says("gpu_heat", gpu_c=84)["advice"], "Clear the dust out of the graphics card and the case, and let the fans run faster if the BIOS or a program has a setting for that. "
                                                                   "Capping the frame rate also lowers heat.")
            self.assertEqual(says("cpu_heat")["advice"], "Check that the processor's cooler is free of dust and that its fan is running, let the fans run faster if the BIOS or a program has a setting for that, "
                                                         "and close other heavy apps.")
            x = says("gpu_held", gpu_w=120.0, gpu_lim=200.0, gpu_c=60)
            self.assertEqual((x["title"], rules.say(x), rules.say(x, True)), ("Graphics card held back", "The graphics card is held back", "The graphics card was held back"))
            self.assertEqual(x["detail"], "Something is holding the graphics card's power down: it uses 120 W of an allowed 200 W at only 60 °C. "
                                          "The driver gives power or heat as the reason, although the card seems to be below both limits.")
            self.assertIn("power cables are plugged firmly", x["advice"])
            self.assertIn("power supply may be too weak", says("gpu_brake")["advice"])
            self.assertTrue(says("boost_off", boost=0)["detail"].endswith("In return the PC stays cooler and quieter."))

    def test_the_limits_found_are_the_same(self):
        for how in (POWER, dict(held={"power": 1.0}, gpu_w=54.0, gpu_lim=55.0), dict(held={"swtherm": 0.6}, gpu_c=86), dict(held={"power": 1.0}, gpu_w=70.0), dict(ac=False), dict(held={"brake": 0.5}), dict(zone_reason=1, gpu=60)):
            ss, without = run(**how), run(batt=None, **how)
            self.assertEqual(rules.limiter(ss, FACTS), rules.limiter(without, FACTS))
            self.assertEqual(rules.contributors(ss, FACTS, {"gpu_lim": 130.0}), rules.contributors(without, FACTS, {"gpu_lim": 130.0}))

    def judged(self, facts, lim, base=None, batt=None):
        """What is said of a card that is full at this power limit: (the finding, what else is in the way, {what the check before a game points out: why})."""
        ss = run(20, gpu=98, gpu_w=lim - 2, gpu_lim=lim, batt=batt)
        self.assertEqual(code(ss, facts, base), "gpu_power")
        check = rules.precheck(run(20, game=False, gpu_lim=lim, batt=batt), facts)
        found = {i["title"]: i["detail"] for i in check["items"] if i["level"] in ("warn", "bad")}
        self.assertEqual(check["title"], "Almost ready: 1 thing to look at" if found else "Ready to play")
        return rules.explain("gpu_power", ss, facts, base), rules.contributors(ss, facts, base, "gpu_power"), found

    def test_a_card_at_its_normal_limit(self):
        """The highest limit is only there for overclocking, so a card that nobody has touched isn't held back, however far below it is."""
        for normal, top in ((450.0, 600.0), (320.0, 370.0), (200.0, 215.0), (200.0, 200.0), (450.0, None)):
            for facts in self.both(gpu_base_w=normal, gpu_max_w=top):
                for lim in (normal, normal - 0.1):                      # rounded somewhere on the way
                    x, also, found = self.judged(facts, lim, {"gpu_lim": normal})
                    self.assertEqual((x["level"], x["title"], also, found), ("info", "Graphics card running at full power", [], {}), (normal, top))
                    self.assertIn("uses %.0f W of the %.0f W it is allowed. This is normal full-power operation." % (lim - 2, lim), x["detail"])

    def test_a_limit_that_somebody_lowered(self):
        for normal, top, lim in ((450.0, 600.0, 360.0), (450.0, 600.0, 440.0), (320.0, 370.0, 150.0), (200.0, 215.0, 170.0)):
            for facts in self.both(gpu_base_w=normal, gpu_max_w=top):
                x, also, found = self.judged(facts, lim)
                self.assertEqual((x["level"], x["title"], also), ("warn", "Graphics card at its power limit", ["low_budget"]), (normal, lim))
                self.assertEqual(x["advice"], "The card's normal limit is %.0f W. %s" % (normal, rules.TUNED))
                self.assertEqual(found, {"Low power limit": "The graphics card may use %.0f W; its normal limit is %.0f W." % (lim, normal)})
                low = rules.explain("low_budget", run(20, gpu_lim=lim, batt=None), facts)
                self.assertEqual((low["detail"], low["advice"]), (found["Low power limit"], rules.TUNED))
                x, also, _ = self.judged(facts, lim, {"gpu_lim": normal})
                self.assertEqual((x["level"], also), ("warn", ["budget_cut" if normal - lim > 45 or normal == 200 else "low_budget"]), (normal, lim))        # in the middle of the game

    def test_a_limit_that_somebody_raised(self):
        for facts in self.both(gpu_base_w=450.0, gpu_max_w=600.0):
            for lim in (460.0, 520.0, 600.0):
                x, also, found = self.judged(facts, lim, {"gpu_lim": lim})
                self.assertEqual((x["level"], x["title"], also, found), ("info", "Graphics card running at full power", [], {}), lim)
            x, also, found = self.judged(facts, 450.0, {"gpu_lim": 600.0})                              # and then set back while playing
            self.assertEqual((x["level"], also, found), ("warn", ["budget_cut"], {}))
            self.assertEqual(x["advice"], "The card can get up to 600 W. " + rules.TUNE)

    def test_a_normal_limit_that_isnt_known(self):
        """As in records from before it was noted down: then the highest limit is all there is to go by."""
        for facts in (*self.both(gpu_max_w=600.0), *self.both(gpu_max_w=600.0, gpu_base_w=None)):
            x, also, found = self.judged(facts, 450.0)
            self.assertEqual((x["level"], also), ("warn", ["low_budget"]))
            self.assertEqual(x["advice"], "The card can get up to 600 W. " + rules.TUNE)
            self.assertEqual(found, {"Low power limit": "The graphics card may use 450 W; it can be allowed up to 600 W."})
            x, also, found = self.judged(facts, 540.0)
            self.assertEqual((x["level"], also, found), ("info", [], {}))

    def test_a_limit_that_cant_be_read(self):
        for facts in self.both(gpu_base_w=450.0, gpu_max_w=600.0):
            ss = run(20, gpu=98, gpu_lim=None, batt=None)
            self.assertEqual(rules.contributors(ss, facts, {}, "gpu_power"), [])
            x = rules.explain("gpu_power", ss, facts)
            self.assertEqual(x["title"], "Graphics card at its power limit")
            self.assertNotRegex(x["detail"] + x["advice"], r"\b(0|450) W")
            self.assertEqual(rules.precheck(run(20, game=False, gpu_lim=None, batt=None), facts)["title"], "Ready to play")

    def test_a_laptops_normal_limit_says_nothing(self):
        """80 W on a card that may use 130 W: a laptop is judged as if it weren't known."""
        slow = dict(FACTS, ghelper=MODES)
        for before in (FACTS, on(), slow):
            for normal, lim, batt in itertools.product((80.0, 130.0), (60.0, 79.0, 80.0, 97.5, 98.0, 110.0, 116.9, 117.0, 130.0, None), (80, lambda i: 80 if i == 9 else None)):
                facts, how = dict(before, gpu_base_w=normal), dict(gpu_lim=lim, batt=batt, mode="Silent" if before is slow else None)
                ss, idle = run(20, gpu=98, gpu_w=(lim or 90) - 1, **how), run(20, game=False, **how)
                for base in ({}, {"gpu_lim": 130.0}):
                    self.assertEqual(rules.limiter(ss, facts, base), rules.limiter(ss, before, base))
                    self.assertEqual(rules.contributors(ss, facts, base, "gpu_power"), rules.contributors(ss, before, base, "gpu_power"))
                    for c in ("gpu_power", "low_budget", "slow_mode", "budget_cut"):
                        self.assertEqual(rules.explain(c, ss, facts, base), rules.explain(c, ss, before, base))
                self.assertEqual(rules.precheck(idle, facts), rules.precheck(idle, before))
        self.assertEqual([self.judged(dict(FACTS, gpu_base_w=80.0), lim, batt=80)[0]["level"] for lim in (80.0, 116.0, 117.0, 130.0)], ["warn", "warn", "info", "info"])
        self.assertEqual([self.judged(dict(FACTS, gpu_base_w=80.0), lim, batt=80)[1] for lim in (80.0, 97.5, 98.0)], [["low_budget"], ["low_budget"], []])

    def test_a_battery_that_cant_be_read_for_a_moment(self):
        self.assertTrue(rules.is_laptop(run(5, batt=lambda i: 80 if i == 2 else None)))
        self.assertTrue(rules.is_laptop([]))

    def test_without_a_frame_rate_or_at_rest(self):
        """Both can also happen on a desktop PC: nobody tells the frame rate there, or its large card has nothing to do yet."""
        for facts in self.both(gpu_base_w=450.0, gpu_max_w=600.0):
            ss = run(gpu=40, g={"fps": None, "thread": 0.95}, batt=None, gpu_lim=450.0)
            x = rules.explain(rules.limiter(ss, facts)[0], ss, facts)
            self.assertEqual((rules.say(x), x["laptop"]), ("One processor core or a frame cap holds the game back", False))
            self.assertTrue(x["advice"].startswith("First see if a frame cap is on"), x["advice"])
            self.assertIsNone(PORTABLE.search(x["detail"] + x["advice"]))
            check = rules.precheck(run(20, game=False, gpu=37, gpu_w=23.0, gpu_lim=450.0, batt=None), facts)
            self.assertEqual(check["title"], "Ready to play")
            self.assertIn("37% busy, but it only draws 23 of 450 W.", [i["detail"] for i in check["items"]])

    def test_with_a_battery_nothing_has_changed(self):
        """What a laptop is told, word for word."""
        facts, linux = FACTS, on(power_mode="Performance")
        says = lambda code, facts=facts, **kw: rules.explain(code, run(20, **kw), facts, {"gpu_lim": 130.0})
        full, low = dict(gpu=98, gpu_w=128.0), dict(gpu_lim=80.0, gpu_w=79.0)
        for code, how, part, want in (
                ("gpu_power", full, "detail", "The graphics card is 98% busy and uses 128 W of the 130 W this laptop allows. This is normal full-power operation."),
                ("gpu_power", dict(full, gpu=70), "detail", "The graphics card uses 128 W of the 130 W this laptop allows. That sets its speed, although it's only 70% busy."),
                ("gpu_power", full, "advice", "This is as fast as this laptop's card goes. For more frames, lower the graphics settings or use DLSS, FSR or XeSS."),
                ("gpu_power", low, "advice", "The card can get up to 130 W. Choose the fastest performance mode in the laptop's own app, with the original charger."),
                ("gpu_power", dict(gpu_lim=None), "advice", "Choose the fastest performance mode in the laptop's own app, with the original charger. Lower graphics settings also help."),
                ("gpu_heat", {}, "advice", "Lift the back of the laptop, clear the vents, and use the laptop's strongest fan mode. Capping the frame rate also lowers heat."),
                ("cpu_heat", {}, "advice", "Lift the laptop, clear the vents, use the laptop's strongest fan mode, and close other heavy apps."),
                ("gpu_held", {}, "title", "Laptop holding the graphics card back"),
                ("gpu_held", {}, "detail", "The laptop is holding the graphics card's power down: it uses 100 W of an allowed 130 W at only 70 °C. The card and the processor (35 W) share one power and cooling budget."),
                ("gpu_held", {}, "advice", "Lift the laptop for air, use the laptop's strongest fan mode, and close apps that load the processor. The card's memory may also be warm; its sensor can't be read."),
                ("gpu_brake", {}, "advice", "Check that the original charger is connected firmly; a USB-C charger is usually too weak."),
                ("battery", dict(ac=False), "detail", "On battery the laptop allows the graphics card and processor far less power (now 100 W and 35 W)."),
                ("battery", dict(ac=False), "advice", "Plug in the laptop's own charger."),
                ("charger", dict(batt_w=-9.0), "advice", "Use the laptop's original charger rather than USB-C."),
                ("boost_off", dict(boost=0), "detail", "No processor core may run faster than its rated 2.9 GHz (fastest core: 4.8). Games that wait for one core, as many do at high frame rates, lose frames. "
                                                       "In return the laptop stays cooler and quieter, and the graphics card keeps more of the power that both share."),
                ("boost_off", dict(boost=0), "advice", "Look for processor boost in the laptop's own app. Windows' power plan has the setting too, but hides it."),
                ("budget_cut", dict(gpu_lim=100.0), "detail", "The laptop lowered the graphics card's limit to 100 W; in this game it has also been 130 W."),
                ("budget_cut", dict(gpu_lim=100.0), "advice", "This usually follows heat or a busy processor (now 35 W). Better airflow or a frame cap helps."),
                ("low_budget", low, "detail", "The graphics card may use 80 W; this laptop can give it up to 130 W."),
                ("power_mode", dict(saver=True), "advice", "Windows Settings > System > Power & battery: turn off Energy saver (Battery saver on older versions) while you play.")):
            self.assertEqual(says(code, **how)[part], want)
            self.assertNotIn("laptop", says(code, **how))       # the mark that `say` goes by
        for code, want in (("gpu_heat", "Lift the back of the laptop, clear the vents, and let the fans run faster if your laptop has a setting for that. Capping the frame rate also lowers heat."),
                           ("gpu_power", "The card can get up to 130 W. The laptop is already in its fastest usual power mode (Performance), so the laptop itself is holding the card at 80 W. "
                                         "Heat, a busy processor or a weak charger can cause this.")):
            self.assertEqual(says(code, linux, **low)["advice"], want)
        self.assertEqual([rules.say(says(c), after) for c in ("battery", "gpu_held") for after in (False, True)],
                         ["The laptop runs on battery", "The laptop ran on battery", "The laptop holds the graphics card back", "The laptop held the graphics card back"])
        check = [i["advice"] for i in rules.precheck(run(30, game=False, ac=False, zone_reason=1), FACTS)["items"]]
        self.assertIn("Plug in the laptop's own charger.", check)
        self.assertIn("Let the laptop cool down first.", check)


if __name__ == "__main__":
    unittest.main()
