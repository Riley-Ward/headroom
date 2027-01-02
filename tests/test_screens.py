"""The window in front, its frames, and the screens' rates, tried with stand-ins for the X server and the Wayland desktop.
Then the whole way from such a desktop to the verdict. The stand-ins follow the published protocols; they don't prove that a real desktop answers the same way.
Runs on every system."""
import contextlib
import os
import socket
import struct
import threading
import unittest
from unittest import mock

from app import linux, rules, sampler, screens, session
from tests.test_linux import CARD, DRM, INSIDE, LEGION, Library, on_linux, stat, steam_game

ROOT, GAME, INNER, OTHER, DESK, TINY = 1, 0x400001, 0x400002, 0x800001, 0xA00001, 0xC00001
HOLDER, BESIDE = 0x400003, 0x400004                     # where Wine puts the window that a game draws in, if it can't be inside the game's own
BASE, MASK = 0x600000, 0x1FFFFF
ATOMS = {b"_NET_ACTIVE_WINDOW": 300, b"_NET_CLIENT_LIST": 301, b"eDP-1": 401, b"HDMI-A-1": 402}
MAJOR = {b"Present": 150, b"X-Resource": 151, b"RANDR": 140, b"XWAYLAND": 152}


def take(s, n):
    out = b""
    while len(out) < n:
        more = s.recv(n - len(out))
        if not more:
            raise EOFError
        out += more
    return out


class Desk:
    """An X server with a game, the window that it draws in, another program and the desktop itself. `show` finishes frames."""

    def __init__(self):
        self.windows = {ROOT: (0, (0, 0, 4480, 1600), 0), GAME: (ROOT, (0, 0, 2560, 1600), 9100), INNER: (GAME, (0, 0, 2560, 1600), 9100),
                        OTHER: (ROOT, (2700, 100, 800, 600), 700), DESK: (ROOT, (0, 0, 2560, 1600), 1), TINY: (ROOT, (0, 0, 10, 10), 700)}
        self.front, self.managed, self.missing = GAME, [GAME, OTHER], ()
        self.monitors = [(b"eDP-1", 0, 0, 2560, 1600), (b"HDMI-A-1", 2560, 0, 1920, 1080)]
        self.refuse, self.silent, self.connections, self.asked, self.wrong, self.ids = False, False, 0, set(), [], set()
        self.lock, self.s, self.watched, self.seq = threading.Lock(), None, {}, 0

    def connect(self, path):
        if self.silent:
            raise ConnectionRefusedError(path)
        ours, theirs = socket.socketpair()
        ours.settimeout(5)
        self.connections += 1
        self.s, self.watched, self.seq, self.ids = theirs, {}, 0, set()
        threading.Thread(target=self.run, args=(theirs,), daemon=True).start()
        return ours

    def hang_up(self):
        self.s.shutdown(socket.SHUT_RDWR)
        self.s.close()

    def show(self, window, n, kind=0, mode=1, last=0.0, apart=0.0, event=1):
        """That many finished frames, told to whoever watches this window, as xserver's present_event.c does it."""
        with self.lock:
            if window in self.watched:                  # all at once: Linux takes only a few hundred small messages that nobody has read yet
                self.s.sendall(b"".join(struct.pack("<BBHIHBBIIIQQ", 35, MAJOR[b"Present"], self.seq, 2, event, kind, mode, self.watched[window], window, 0,
                                                    round(1e6 * max(0, last - (n - 1 - i) * apart)), 0) for i in range(n)))

    def run(self, s):
        try:
            self.serve(s)
        except (EOFError, OSError):
            pass
        finally:
            s.close()

    def reply(self, extra=0, body=b"", more=b""):
        more += b"\0" * (-len(more) % 4)
        with self.lock:
            self.s.sendall(struct.pack("<BBHI", 1, extra, self.seq, len(more) // 4) + body.ljust(24, b"\0") + more)

    def error(self, code, about):
        with self.lock:
            self.s.sendall(struct.pack("<BBHI", 0, code, self.seq, about) + b"\0" * 24)

    def serve(self, s):
        _, _, _, name, secret = struct.unpack("<BxHHHHxx", take(s, 12))
        self.secret = take(s, name + -name % 4 + secret + -secret % 4)[-16:]
        if self.refuse:
            s.sendall(struct.pack("<BBHHH", 0, 3, 11, 0, 1) + b"no!\0")
            return
        maker = b"The X.Org Foundation"
        body = struct.pack("<IIIIHHBB", 12401015, BASE, MASK, 0, len(maker), 65535, 1, 2) + b"\0" * 10 + maker + b"\0" * 16 + struct.pack("<I", ROOT) + b"\0" * 36
        s.sendall(struct.pack("<BBHHH", 1, 0, 11, 0, len(body) // 4) + body)
        names = {v: k for k, v in ATOMS.items()}
        while True:
            op, extra, long = struct.unpack("<BBH", take(s, 4))
            body = take(s, 4 * long - 4)
            first = struct.unpack_from("<I", body)[0] if len(body) >= 4 else 0
            with self.lock:
                self.seq = self.seq + 1 & 0xFFFF
            self.asked.add((op, extra) if op > 127 else op)
            at = self.windows.get(first)
            if op == 98:                                # QueryExtension
                name = body[4:4 + (first & 0xFFFF)]
                major = 0 if name in self.missing else MAJOR.get(name, 0)
                self.reply(body=struct.pack("<BBBB", bool(major), major, 0, 0))
            elif op == 16:                              # InternAtom
                name = body[4:4 + (first & 0xFFFF)]
                self.wrong += [] if extra == 1 else [("a new name", name)]              # it only asks, and adds none
                self.reply(body=struct.pack("<I", 0 if name in self.missing else ATOMS.get(name, 0)))
            elif op == 17 and first in names:           # GetAtomName
                self.reply(body=struct.pack("<H", len(names[first])), more=names[first])
            elif op == 20:                              # GetProperty
                what, most = struct.unpack_from("<I", body, 4)[0], struct.unpack_from("<I", body, 16)[0]
                self.wrong += [] if first == ROOT and what in (300, 301) else [("property", first, what)]
                said = [self.front] * bool(self.front) if what == 300 else self.managed
                said = said[:most]
                self.reply(32 if said else 0, struct.pack("<III", 33 if said else 0, 0, len(said)), struct.pack("<%dI" % len(said), *said))
            elif not at and op in (14, 15, 40):
                self.error(3, first)
            elif op == 15:                              # QueryTree
                kids = [w for w, (parent, _, _) in self.windows.items() if parent == first]
                self.reply(body=struct.pack("<IIH", ROOT, 0, len(kids)), more=struct.pack("<%dI" % len(kids), *kids))
            elif op == 14:                              # GetGeometry
                self.reply(24, struct.pack("<IhhHHH", ROOT, *at[1], 0))
            elif op == 40:                              # TranslateCoordinates
                dx, dy = struct.unpack_from("<hh", body, 8)
                self.reply(1, struct.pack("<Ihh", 0, at[1][0] + dx, at[1][1] + dy))
            elif op in (150, 140) and extra == 0:       # which version
                self.reply(body=struct.pack("<II", 1, 5))
            elif op == 140 and extra == 42:             # GetMonitors
                self.reply(body=struct.pack("<III", 0, len(self.monitors), len(self.monitors)), more=b"".join(
                    struct.pack("<IBBHhhHHIII", ATOMS[n], 0, 1, 1, x, y, w, h, 340, 190, 77) for n, x, y, w, h in self.monitors))
            elif op == 150 and extra == 3:              # SelectInput
                event, window, mask = struct.unpack("<III", body)
                if mask:
                    self.wrong += [] if mask == 2 and event & ~MASK == BASE and event not in self.ids else [("select", event, window, mask)]
                    self.ids.add(event)
                if window not in self.windows:
                    self.error(3, window)
                    continue
                with self.lock:
                    if mask:
                        self.watched[window] = event
                    elif self.watched.get(window) == event:
                        del self.watched[window]
            elif op == 151 and extra == 0:
                self.reply(body=struct.pack("<HH", 1, 2))
            elif op == 151 and extra == 4:              # QueryClientIds
                window = struct.unpack_from("<I", body, 4)[0]
                pid = self.windows.get(window, (0, 0, 0))[2]
                self.reply(body=struct.pack("<I", bool(pid)), more=struct.pack("<IIII", window & ~MASK, 2, 4, pid) if pid else b"")
            else:
                self.wrong.append(("request", op, extra))
                self.error(1, 0)


@contextlib.contextmanager
def at(desk, display=":0", **env):
    with mock.patch.object(screens, "_connect", desk.connect), mock.patch.dict(os.environ, {"DISPLAY": display, "XAUTHORITY": os.devnull, **env}):
        yield desk


class Counting(unittest.TestCase):
    def setUp(self):
        self.desk = Desk()
        cm = at(self.desk)
        cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        self.clock = 1000.0
        p = mock.patch("time.monotonic", lambda: self.clock)
        p.start()
        self.addCleanup(p.stop)
        self.f = screens.Frames()
        self.addCleanup(self.f.close)
        self.addCleanup(lambda: self.assertEqual(self.desk.wrong, []))          # nothing but what it may ask, whatever a test does

    def second(self, *shown, window=GAME):
        """One second as the sampler sees it: these frames, then the count, then what is followed next."""
        self.f.foreground()                             # has an answer, so all that was asked before is done
        for w, n in shown:
            self.desk.show(w, n)
        self.clock += 1
        out = self.f.count()
        self.f.follow(window)
        return out

    def test_the_window_in_front(self):
        self.assertEqual(self.f.foreground(), (GAME, 9100))
        self.assertEqual(self.f.screen(GAME), "eDP-1")
        self.assertEqual(self.f.screen(OTHER), "HDMI-A-1")
        self.desk.front = OTHER
        self.assertEqual(self.f.foreground(), (OTHER, 700))
        self.desk.front = 0                             # as when a program is in front that draws on Wayland directly
        self.assertEqual(self.f.foreground(), (None, 0))
        self.desk.front = 0x999                         # it has just closed
        self.assertEqual(self.f.foreground(), (0x999, 0))
        self.assertEqual(self.f.screen(0x999), "")
        self.assertEqual(self.desk.connections, 1)

    def test_frames(self):
        got = [self.second((INNER, 60), (GAME, 2), (OTHER, 500)) for _ in range(5)]
        self.assertEqual(got[:2], [None, None])         # it only just began to look
        self.assertEqual([b - a for a, b in zip(got[2:], got[3:])], [60, 60])

    def test_only_frames(self):
        """Answers to programs that wait for the screen come the same way, and other programs' frames don't come at all."""
        self.second()
        self.second((INNER, 60))
        before = self.second((INNER, 60))
        self.desk.show(INNER, 100, kind=1)
        self.desk.show(INNER, 100, event=2)             # "this picture is free again"
        self.desk.watched[OTHER] = 1                    # one more that was on its way when Headroom stopped following that window
        self.desk.show(OTHER, 500)
        del self.desk.watched[OTHER]
        self.desk.show(INNER, 30, mode=2)               # skipped by the screen, but drawn by the game
        self.assertEqual(self.second((INNER, 30)) - before, 60)
        self.assertEqual(set(self.desk.watched), {GAME, INNER})
        self.second(window=None)
        self.f.foreground()
        self.assertEqual(self.desk.watched, {})         # nothing of a game that isn't in front

    def test_a_window_without_frames(self):
        self.assertEqual([self.second() for _ in range(4)], [None] * 4)                   # not "0 fps"
        self.assertEqual([self.second((GAME, 2)) for _ in range(4)], [None] * 4)          # a few frames that some helper draws aren't the game's
        self.second((INNER, 50))
        a = self.second((INNER, 50))
        self.assertEqual(self.second() - a, 0)          # now it's known that they come this way, so none is none

    def test_the_time_between_frames(self):
        """The readings and the frames don't keep step: with 60 fps, some seconds hold 59 or 61. From frame to frame, it's 60 all the same."""
        shown, before, got, plain = 1000.004, None, [], []
        for t in range(12):
            n = int((self.clock + 1 + (0, -0.02, -0.005)[t % 3] - shown) * 60)
            shown += n / 60
            self.f.foreground()
            self.desk.show(INNER, n, last=shown, apart=1 / 60)
            self.clock += 1
            total = self.f.count()
            self.f.follow(GAME)
            if total and before:
                got.append((total - before[0]) / (self.f.at - before[1]))
                plain.append(total - before[0])
            before = total and (total, self.f.at)
        self.assertGreater(max(plain) - min(plain), 0)
        self.assertLess(max(abs(x - 60) for x in got[1:]), 0.05, got)

    def test_the_time_after_a_hitch(self):
        for t in range(4):
            self.second((INNER, 60))
        self.f.foreground()
        self.desk.show(INNER, 5, last=self.clock + 0.1, apart=1 / 60)           # five frames, then nothing for most of a second
        self.clock += 1
        self.f.count()
        self.assertEqual(self.f.at, self.clock)
        for last in (0, self.clock + 5, self.clock - 100):                      # a server that keeps another time
            self.desk.show(INNER, 60, last=last)
            self.f.foreground()
            self.clock += 1
            self.f.count()
            self.assertEqual(self.f.at, self.clock)

    def test_a_single_frame_after_a_hitch(self):
        """While a game loads, a frame or two can come right after a reading, and then none for a second. That's 1 or 2 fps, and not 200."""
        for t in range(4):
            self.second((INNER, 60))
        for n in (1, 2, 3, 5, 12):
            self.second()                               # nothing for a second
            before, total = self.f.at, self.f.total
            self.f.foreground()
            self.desk.show(INNER, n, last=self.clock + 0.005 * n, apart=0.005)
            self.clock += 1
            self.f.count()
            self.f.follow(GAME)
            self.assertEqual(round((self.f.total - total) / (self.f.at - before)), n)
        slow = []                                       # and a game that really shows a frame every 0.7 seconds keeps its time
        for t in range(12):
            due = [x for x in (2000 + 0.7 * k for k in range(40)) if 2000 + t < x <= 2001 + t]
            self.clock = 2000 + t
            self.f.foreground()
            before, total = self.f.at, self.f.total
            if due:
                self.desk.show(INNER, len(due), last=due[-1], apart=0.7)
            self.clock += 1
            self.f.count()
            slow.append((self.f.total - total) / (self.f.at - before))
        self.assertLess(max(slow[2:]), 1.6)

    def test_a_new_window_inside(self):
        """Games make a new one when the resolution changes. Its first second isn't whole."""
        for _ in range(4):
            a = self.second((INNER, 60))
        del self.desk.windows[INNER]
        self.desk.windows[0x400009] = (GAME, (0, 0, 2560, 1600), 9100)
        self.assertIsNone(self.second((INNER, 25)))     # nor is the last second of the old one: no game fell to 25 fps there
        self.assertGreater(a, 0)
        self.f.foreground()
        self.assertIsNone(self.second((0x400009, 40)))
        b = self.second((0x400009, 60))
        self.assertEqual(self.second((0x400009, 60)) - b, 60)

    def test_a_new_window_in_front(self):
        """The same when the game makes its outer window anew."""
        for _ in range(4):
            self.assertIsNot(self.second((INNER, 60)), 0)
        new = 0x400010
        del self.desk.windows[INNER], self.desk.windows[GAME]
        self.desk.windows[new] = (ROOT, (0, 0, 2560, 1600), 9100)
        self.desk.front = new
        self.assertIsNone(self.second((INNER, 12), window=new))
        self.assertIsNone(self.second((new, 40), window=new))
        b = self.second((new, 60), window=new)
        self.assertEqual(self.second((new, 60), window=new) - b, 60)

    def holder(self, *inside):
        self.desk.windows[HOLDER] = (ROOT, (0, 0, 1, 1), 9100)
        for w in inside:
            self.desk.windows[w] = (HOLDER, (0, 0, 2560, 1600), 9100)

    def test_frames_in_a_window_beside_the_games_own(self):
        """Wine, and so Proton, does this if the picture has to be scaled, or if the game's window has others in it."""
        del self.desk.windows[INNER]
        self.holder(BESIDE)
        got = [self.second((BESIDE, 60), (OTHER, 500)) for _ in range(5)]
        self.assertEqual(got[:2], [None, None])
        self.assertEqual([b - a for a, b in zip(got[2:], got[3:])], [60, 60])
        self.assertEqual(set(self.desk.watched), {GAME, HOLDER, BESIDE})         # nothing of another program
        del self.desk.windows[BESIDE], self.desk.watched[BESIDE]
        self.holder(0x400009)
        got = [self.second((BESIDE, 20))]                                       # it was made anew, so this second isn't whole
        got += [self.second((0x400009, 60)) for _ in range(4)]
        self.assertEqual(got[:2], [None, None])
        self.assertEqual([b - a for a, b in zip(got[2:], got[3:])], [60, 60])
        del self.desk.windows[0x400009], self.desk.watched[0x400009]
        self.second()
        self.holder(0x400010)                                                   # and if that takes a while, there's no more than a second of 0
        got = [self.second((0x400010, 60)) for _ in range(6)]
        self.assertEqual([b - a for a, b in zip(got[2:], got[3:])], [60, 60, 60])
        self.second(window=None)
        self.f.foreground()
        self.assertEqual(self.desk.watched, {})

    def test_frames_that_move_beside_the_window(self):
        """In the middle of a game, and back again. That must not look like a game that stands still."""
        got = [self.second((INNER, 60)) for _ in range(8)]
        self.holder(INNER)
        got += [self.second((INNER, 60)) for _ in range(8)]
        self.desk.windows[INNER] = (GAME, (0, 0, 2560, 1600), 9100)
        got += [self.second((INNER, 60)) for _ in range(8)]
        steps = [b - a for a, b in zip(got[2:], got[3:]) if a is not None and b is not None]
        self.assertEqual(set(steps), {60}, got)
        self.assertLessEqual(got[2:].count(None), 2, got)

    def test_another_window_of_the_same_program(self):
        """A second one that shows more frames, such as a video, says nothing about the game, whenever it opens."""
        second = 0x400020
        for when in ("before", "after a second without frames", "after something inside has closed"):
            with self.subTest(when):
                self.desk.windows.pop(second, None)
                self.second(window=None)
                if when == "before":
                    self.desk.windows[second] = (ROOT, (0, 0, 800, 600), 9100)
                got = [self.second((INNER, 60), (second, 120)) for _ in range(5)]
                self.desk.windows[second] = (ROOT, (0, 0, 800, 600), 9100)
                if when == "after a second without frames":
                    got.append(self.second((second, 120)))
                elif when != "before":
                    self.desk.windows[0x400021] = (GAME, (0, 0, 9, 9), 9100)
                    got.append(self.second((INNER, 60), (second, 120)))
                    del self.desk.windows[0x400021]
                got += [self.second((INNER, 60), (second, 120)) for _ in range(5)]
                self.assertIsNone(got[1])
                steps = [b - a for a, b in zip(got[2:], got[3:])]
                self.assertEqual(steps, [60, 60, 0 if "without" in when else 60, 60, 60, 60, 60, 60][:len(steps)], got)

    def test_a_desktop_with_very_many_windows(self):
        """The newest come last in the server's list."""
        del self.desk.windows[INNER]
        for i in range(300):
            self.desk.windows[0xA00000 + i] = (ROOT, (0, 0, 10, 10), 700)
        self.holder(BESIDE)
        got = [self.second((BESIDE, 60)) for _ in range(5)]
        self.assertEqual([b - a for a, b in zip(got[2:], got[3:])], [60, 60])

    def test_a_window_beside_that_closes_within_a_second(self):
        """Its last second isn't whole, and the first one of the next isn't either, but that's all."""
        del self.desk.windows[INNER]
        self.holder(BESIDE)
        for _ in range(4):
            self.second((BESIDE, 60))
        self.desk.show(BESIDE, 30)
        self.f.foreground()
        del self.desk.windows[BESIDE], self.desk.watched[BESIDE]
        self.holder(0x400009)
        got = [self.second()] + [self.second((0x400009, 60)) for _ in range(3)]
        self.assertEqual(got[:2], [None, None])
        self.assertEqual(got[3] - got[2], 60)

    def test_windows_beside_are_only_looked_for_without_frames(self):
        """With frames, that's once at the start. It asks about every window on the desktop, so a program that never shows any is asked less often."""
        looks, real = [], screens.X.beside
        with mock.patch.object(screens.X, "beside", lambda x, w: looks.append(self.clock) or real(x, w)):
            for _ in range(30):
                self.second((INNER, 60))
            self.assertEqual(len(looks), 1, looks)
            for i in range(5):                          # not for each small one that closes either
                self.desk.windows[0x400021] = (GAME, (0, 0, 9, 9), 9100)
                self.second((INNER, 60))
                del self.desk.windows[0x400021]
                self.second((INNER, 60))
            self.assertEqual(len(looks), 1, looks)
            looks.clear()
            for _ in range(20):
                self.second(window=OTHER)
            self.assertIn(len(looks), (4, 5), looks)

    def test_another_window(self):
        for _ in range(4):
            self.second((INNER, 60))
        self.second((INNER, 60), window=OTHER)
        self.assertIsNone(self.second((OTHER, 30), window=OTHER))
        a = self.second((OTHER, 30), window=OTHER)
        self.assertEqual(self.second((OTHER, 30), (INNER, 60), window=OTHER) - a, 30)
        self.assertEqual([self.second(window=DESK) for _ in range(4)][1:], [None] * 3)          # what was learned about one window says nothing about the next

    def test_a_server_that_has_just_started(self):
        """KDE starts the X server for the first program that needs it, which can be Headroom. The names for the window in front come a moment later."""
        self.desk.missing = tuple(ATOMS)
        self.assertEqual((self.f.foreground(), self.f.knows({9100})), ((None, 0), False))
        self.desk.missing = ()
        self.clock += 10
        self.assertEqual((self.f.foreground(), self.f.knows({9100})), ((GAME, 9100), True))
        self.assertEqual(self.desk.connections, 1)

    def test_whose_windows(self):
        self.assertTrue(self.f.knows({5, 9100}))
        self.assertFalse(self.f.knows({5, 6}))
        self.desk.managed.append(TINY)
        self.desk.windows[TINY] = (ROOT, (0, 0, 10, 10), 5)
        self.assertFalse(self.f.knows({5}))             # it doesn't ask every second
        self.clock += 5
        self.assertTrue(self.f.knows({5}))

    def test_a_server_that_goes_and_comes_back(self):
        for _ in range(3):
            self.second((INNER, 60))
        self.desk.hang_up()
        self.assertEqual((self.f.foreground(), self.f.count(), self.f.screen(GAME), self.f.knows({9100})), ((None, 0), None, "", False))
        self.assertEqual(self.desk.connections, 1)      # it isn't asked over and over
        self.clock += 31
        got = [self.second((INNER, 60)) for _ in range(5)]
        self.assertEqual((self.desk.connections, got[-1] - got[-2]), (2, 60))

    def test_no_server(self):
        self.desk.silent = True
        self.assertEqual((self.f.foreground(), self.f.count(), self.f.about()), ((None, 0), None, "doesn't answer"))
        for display in ("", "elsewhere:0", "localhost:10.0", "tcp/host:1"):
            self.clock += 31
            self.desk.silent = False
            with mock.patch.dict(os.environ, DISPLAY=display):          # one on another computer is never asked
                self.assertEqual(self.f.foreground(), (None, 0))
        self.assertEqual(self.desk.connections, 0)

    def test_a_server_that_refuses_or_knows_less(self):
        self.desk.refuse = True
        self.assertEqual(self.f.foreground(), (None, 0))
        self.desk.refuse, self.clock = False, self.clock + 31
        self.desk.missing = b"Present", b"X-Resource", b"RANDR"
        self.assertEqual((self.f.foreground(), self.f.screen(GAME), self.f.knows({9100})), ((GAME, 0), "", False))
        self.assertEqual([self.second((INNER, 60)) for _ in range(4)], [None] * 4)
        self.assertEqual(self.f.about(), "Xwayland, doesn't tell of frames")

    def test_an_answer_that_makes_no_sense(self):
        self.f.foreground()
        with self.desk.lock:
            self.desk.s.sendall(b"\x01" + b"\xff" * 31 + b"\0" * 10)            # it promises far more than it sends
        self.f.x.s.settimeout(0.2)
        self.assertEqual(self.f.foreground(), (None, 0))
        self.assertIsNone(self.f.x)

    def test_an_answer_that_is_far_too_long(self):
        """It isn't waited for, and no memory is set aside for it."""
        x = screens.X.__new__(screens.X)
        x.s, x.buf = mock.Mock(recv=mock.Mock(side_effect=AssertionError("it goes on reading"))), bytearray(struct.pack("<BBHI", 1, 0, 1, 1 << 20) + b"\0" * 24)
        with self.assertRaises(OSError):
            x._next()

    def test_the_report_asks_nothing(self):
        """The window's own thread makes the report, while the sampler's uses the connection."""
        self.assertEqual((self.f.about(), self.desk.connections), ("doesn't answer", 0))
        self.f.foreground()
        with mock.patch.object(self.f, "_with", side_effect=AssertionError), mock.patch.object(self.f.x, "s", None):
            self.assertEqual(self.f.about(), "Xwayland, tells of frames")
        self.desk.hang_up()
        self.f.foreground()
        self.assertEqual(self.f.about(), "doesn't answer")

    def test_the_proof(self):
        entry = lambda number, secret, kind=256, of=b"pc": b"".join([struct.pack(">H", kind)] + [struct.pack(">H", len(p)) + p for p in (of, number, b"MIT-MAGIC-COOKIE-1", secret)])
        known = lambda raw, number: [x[1][:1] for x in screens.cookies(raw, number, b"pc")]
        self.assertEqual(screens.cookies(entry(b"0", b"a" * 16) + entry(b"1", b"b" * 16), b"1", b"pc"), [(b"MIT-MAGIC-COOKIE-1", b"b" * 16)])
        self.assertEqual(known(entry(b"1", b"b" * 16)[:-3], b"7"), [])
        others = entry(b"0", b"x" * 16, 0, b"\xc0\xa8\1\2") + entry(b"0", b"y" * 16, 6, b"\0" * 16) + entry(b"0", b"z" * 16, 256, b"laptop")
        self.assertEqual(known(others + entry(b"0", b"a" * 16), b"0"), [b"a"])              # the keys of other computers are nobody else's business
        self.assertEqual(known(others + entry(b"", b"w" * 16, 65535, b""), b"0"), [b"w"])    # one that is meant for every computer
        with mock.patch("builtins.open", mock.mock_open(read_data=entry(b"0", b"s" * 16))), mock.patch.object(screens.socket, "gethostname", return_value="pc", create=True):
            self.f.foreground()
        self.assertEqual(self.desk.secret, b"s" * 16)


def short(clock, w, more_w, h, more_h, flags=0x18):
    """A mode as in a screen's description: 18 bytes, the clock in 10 kHz."""
    return struct.pack("<H", clock) + bytes((w & 255, more_w & 255, w >> 8 << 4 | more_w >> 8, h & 255, more_h & 255, h >> 8 << 4 | more_h >> 8)) + b"\0" * 9 + bytes((flags,))


def long(clock, w, more_w, h, more_h, flags=0):
    return (clock - 1).to_bytes(3, "little") + bytes((flags,)) + struct.pack("<8H", w - 1, more_w - 1, 7, 31, h - 1, more_h - 1, 2, 5)


def edid(*modes, more=()):
    """A screen's description with these modes, and with more blocks of 128 bytes."""
    text = b"\0\0\0\xfc\0Panel".ljust(18, b" ")         # what isn't a mode has no clock
    first = b"\0\xff\xff\xff\xff\xff\xff\0" + b"\x30\xae" + b"\x10" * 44 + (b"".join(modes) + text * 4)[:72]
    return first.ljust(126, b"\0") + bytes((len(more), 0)) + b"".join(m.ljust(128, b"\0") for m in more)


def shown_as(kind, *modes):
    """The newer description: a block with modes, after one of another kind."""
    other, body = b"\x21\0\x04abcd", b"".join(modes)
    data = other + bytes((kind, 0, len(body))) + body
    return bytes((0x70, 0x20, len(data), 0, 0)) + data


AT60, AT165 = short(28500, 2560, 160, 1600, 146), short(65535, 2560, 80, 1600, 46)         # 60.0 Hz and 150.8 Hz: more doesn't fit into 16 bits
LAPTOP = edid(AT60, more=[shown_as(0x22, long(746_962, 2560, 160, 1600, 66))])               # 165 Hz


def rates(*a):
    return sorted(hz for hz, _ in screens.described(*a))


class Rates(unittest.TestCase):
    def test_every_place_where_a_rate_can_stand(self):
        self.assertEqual(rates(edid(AT60, AT165), 2560, 1600), [60, 151])
        self.assertEqual(rates(LAPTOP, 2560, 1600), [60, 165])
        self.assertEqual(rates(edid(AT60, more=[shown_as(0x03, long(74_696, 2560, 160, 1600, 66))]), 2560, 1600), [60, 165])
        cta = b"\x02\x03\x08\0" + b"data" + AT165 + short(14850, 1920, 280, 1080, 45)
        self.assertEqual(rates(edid(AT60, more=[cta]), 2560, 1600), [60, 151])
        self.assertEqual(rates(edid(AT60, more=[cta]), 1920, 1080), [60])

    def test_what_is_no_rate_at_this_size(self):
        self.assertEqual(rates(LAPTOP, 1920, 1200), [])
        self.assertEqual(rates(edid(short(7425, 1920, 280, 540, 22, 0x98)), 1920, 540), [])                # interlaced
        for broken in (b"", None, b"\0" * 128, LAPTOP[:100], LAPTOP[:140], LAPTOP[:128] + b"\x70\x20\xff" + b"\x22\0\xff" * 41 + b"\0\0", LAPTOP[:128] + b"\x02\x03\x7f" + b"\xff" * 125,
                       LAPTOP[:128] + b"\x02\x03\x04" + b"\xff" * 125):
            self.assertIsInstance(rates(broken, 2560, 1600), list)

    def asked(self, *outputs, version=4):
        """What `modes` makes of a Wayland desktop with these screens: (name, flags, w, h, mHz)."""
        ours, theirs = socket.socketpair()
        ours.settimeout(5)
        self.addCleanup(theirs.close)
        word = lambda t: struct.pack("<I", len(t) + 1) + t + b"\0" * (4 - len(t) % 4)
        send = lambda who, op, body: theirs.sendall(struct.pack("<IHH", who, op, 8 + len(body)) + body)
        bound, self.bound = [], []

        def desktop():
            try:
                while True:
                    who, op, size = struct.unpack("<IHH", take(theirs, 8))
                    body = take(theirs, size - 8)
                    if (who, op) == (1, 1):
                        send(2, 0, struct.pack("<I", 4) + word(b"wl_compositor") + struct.pack("<I", 6))
                        for i in range(len(outputs)):
                            send(2, 0, struct.pack("<I", 5 + i) + word(b"wl_output") + struct.pack("<I", version))
                    elif (who, op) == (1, 0):
                        for new, (name, *ways) in bound:
                            send(new, 0, struct.pack("<iiiii", 0, 0, 340, 190, 0) + word(b"BOE") + word(b"panel") + struct.pack("<i", 0))
                            for way in ways:
                                send(new, 1, struct.pack("<Iiii", *way))
                            if version >= 4:
                                send(new, 4, word(name))
                            send(new, 2, b"")
                        bound.clear()
                        send(struct.unpack("<I", body)[0], 0, struct.pack("<I", 1))
                    else:
                        number, new = struct.unpack("<I", body[:4])[0], struct.unpack("<I", body[-4:])[0]
                        self.bound.append((number, struct.unpack("<I", body[-8:-4])[0]))
                        bound.append((new, outputs[number - 5]))
            except (OSError, EOFError):
                pass
        threading.Thread(target=desktop, daemon=True).start()
        with mock.patch.object(screens, "_connect", return_value=ours) as connect, mock.patch.dict(os.environ, WAYLAND_DISPLAY="wayland-0", XDG_RUNTIME_DIR="/run/user/1"):
            found = screens.modes()
            self.assertEqual(connect.call_args[0][0].replace("\\", "/"), "/run/user/1/wayland-0")
        return found

    def test_the_mode_in_use(self):
        self.assertEqual(self.asked((b"eDP-1", (2, 2560, 1600, 165000), (1, 2560, 1600, 60002)), (b"HDMI-A-1", (3, 1920, 1080, 143981), (0, 1920, 1080, 60000))),
                         {"eDP-1": (2560, 1600, 60.002), "HDMI-A-1": (1920, 1080, 143.981)})
        self.assertEqual(self.bound, [(5, 4), (6, 4)])
        self.assertEqual(list(self.asked((b"eDP-1", (3, 2560, 1600, 60002)), version=2).values()), [(2560, 1600, 60.002)])       # an older one doesn't say the name
        self.assertEqual(self.asked(), {})

    def test_no_desktop_or_one_that_hangs_up(self):
        with mock.patch.dict(os.environ, WAYLAND_DISPLAY=""):
            self.assertEqual(screens.modes(), {})
        ours, theirs = socket.socketpair()
        theirs.close()
        with mock.patch.object(screens, "_connect", return_value=ours), mock.patch.dict(os.environ, WAYLAND_DISPLAY="wayland-0"):
            self.assertEqual(screens.modes(), {})

    def refresh(self, now, device="card1-eDP-1", **files):
        with on_linux({DRM + "card1-eDP-1/edid": LAPTOP, DRM + "card1-eDP-1/modes": "2560x1600\n2560x1600\n1920x1200", **{DRM + "card1-eDP-1/" + k: v for k, v in files.items()}}), \
                mock.patch.object(screens, "modes", return_value=now):
            return linux.refresh(device)

    def test_now_and_the_most(self):
        self.assertEqual(self.refresh({"eDP-1": (2560, 1600, 60.002), "DP-1": (1, 1, 1)}), (2560, 1600, 60, 165))
        self.assertEqual(self.refresh({"eDP-1": (2560, 1600, 165.002)}), (2560, 1600, 165, 165))
        self.assertEqual(self.refresh({"screen 4": (2560, 1600, 60.002)}), (2560, 1600, 60, 165))                # the only one there is
        self.assertEqual(self.refresh({"eDP-1": (2560, 1600, 60.0)}, modes="2560x1600\n1920x1200"), (2560, 1600, 60, 60))        # the cable can't carry more
        self.assertEqual(self.refresh({"eDP-1": (2560, 1600, 60.0)}, edid=None), (2560, 1600, 60, 60))
        # A screen that says it can do 60 and 144 Hz, and as a television also 24, 30, 50 and 60. Linux lists 24, 30 and 60 twice, for films from America
        short_ones = b"\x02\x03\x09\0" + bytes((0x44, 16, 32, 0x80 | 31, 34))
        wide = edid(short(14850, 1920, 280, 1080, 45), short(35640, 1920, 280, 1080, 45), more=[short_ones])
        for n, most in ((7, 60), (3, 60), (8, 144)):    # with 7, all of them but 144 Hz, which the cable can't carry
            self.assertEqual(self.refresh({"eDP-1": (1920, 1080, 60.0)}, modes="\n".join(["1920x1080"] * n + ["1280x720"] * 4), edid=wide), (1920, 1080, 60, most))
        free = wide[:24] + b"\x11" + wide[25:]          # one that takes any rate, for which Linux makes up one more
        self.assertEqual([screens.most(free, 1920, 1080, n) for n in (8, 9)], [60, 144])
        # In 4K: a mode of its own with 60 Hz beside television's, the same in the shape of a cinema's screen, and one with fewer colours
        body = bytes((0x43, 97, 107, 118)) + bytes((0xE2, 0x0E, 96))
        four = edid(short(53325, 3840, 160, 2160, 62), more=[bytes((2, 3, 4 + len(body), 0)) + body, shown_as(0x03, long(107_568, 3840, 80, 2160, 127))])
        self.assertEqual(rates(four, 3840, 2160), [60, 120])
        # below 120 Hz: its own with 60, television's with 60 twice, and twice in the other shape, 50, and 24, 25, 30 of an older list, of which 24 and 30 twice
        self.assertEqual([screens.most(four, 3840, 2160, n) for n in (1, 6, 7, 11, 12)], [0, 0, 60, 60, 120])
        for broken in (b"", LAPTOP[:100], LAPTOP[:128] + b"\x02\x03\xff\0" + b"\xff" * 124, LAPTOP[:128] + b"\x02\x03\x05\0\x5f" + b"\xff" * 123, LAPTOP[:128] + b"\x02\x03\x7f\0" + b"\0" * 124):
            self.assertIsInstance(screens.most(broken, 1920, 1080, 5), int)
        self.assertEqual(self.refresh({"eDP-1": (2560, 1600, 144.0)}, edid=edid(AT60)), (2560, 1600, 144, 144))
        self.assertIsNone(self.refresh({}))
        self.assertIsNone(self.refresh({"DP-1": (1, 1, 1), "DP-2": (1, 1, 1)}))
        self.assertIsNone(self.refresh({"DP-1": (1, 1, 1), "DP-2": (1, 1, 1)}, None))


FAMILY = [(9001, "steam-launch-wr", 9000, 1), (9002, "wineserver", 9000, 40), (9100, "GameThread", 9001, 9000)]
TICKS = 10 ** 7 // linux.TICK                           # in a second


class Card(Library):
    """A card that is far from full: 55% busy, 57.5 of 105 W, 60 °C."""
    load, watts, limit, heat = 55, 57500, 105000, 60

    def __getattr__(self, name):
        self.NUMBERS = {"nvmlDeviceGetPowerUsage": self.watts, "nvmlDeviceGetEnforcedPowerLimit": self.limit, "nvmlDeviceGetTemperature": self.heat, "nvmlDeviceGetClockInfo": 1867}
        if name == "nvmlDeviceGetUtilizationRates":
            return lambda h, to: to.__setitem__(0, self.load) or 0
        if name == "nvmlDeviceGetPowerManagementLimitConstraints":
            def most(h, low, high):
                high._obj.value = 115000
                return 0
            return most
        return super().__getattr__(name)


class Verdict(unittest.TestCase):
    """A laptop with a Steam game in front, read once a second: from the kernel's files, the driver and the desktop to the words in the window."""

    def play(self, seconds=60, fps=60, thread=.88, rest=0, desk=None, files=(), card=Card, hz=60.002, each=None):
        """The tracker's view after that many seconds. `fps` can be a function of the second, and can give the times of the last frame and between two as well.
        `each` can change things in every second: (second, files, desk)."""
        desk = desk or Desk()
        self.views, tracker = [], session.Tracker()
        # steady, but not to the frame, as when 60 of them don't fit exactly between two readings
        rate = fps if callable(fps) else lambda t: fps + (0, 0, -1, 0, 1, 0, 0, -2, 1, 1)[t % 10] * bool(fps)
        game = steam_game(1245620, "A Game", FAMILY)
        with on_linux({**game, "/proc/9100/task/9100/stat": stat(9100, "x", 0), DRM + "card1-eDP-1/edid": LAPTOP, DRM + "card1-eDP-1/modes": "2560x1600\n2560x1600", **dict(files)}) as made, \
                at(desk, XDG_CURRENT_DESKTOP="KDE"), mock.patch.object(linux.C, "CDLL", mock.Mock(side_effect=lambda name: card())), \
                mock.patch.object(screens, "modes", side_effect=lambda: {"eDP-1": (2560, 1600, hz)}), mock.patch("time.time", lambda: 1.7e9 + made.clock[0]), \
                mock.patch.object(sampler.os, "cpu_count", return_value=20):
            s = sampler.Sampler()
            for t in range(seconds):
                made.clock[0] += 1
                busy = t * TICKS
                made.files["/proc/stat"] = "cpu  %d 0 0 %d 0 0 0 0 0 0" % (busy * (4 + rest), busy * (16 - rest))
                made.files["/proc/9100/stat"] = stat(9100, "GameThread", int(busy * 3.6), parent=9001, pages=9 * 10 ** 9 // linux.PAGE)
                made.files["/proc/9100/task/9100/stat"] = stat(9100, "x", int(busy * thread))
                if each:
                    each(t, made.files, desk)
                s.frames.foreground()                   # has an answer, so all that was asked before is done
                shows = rate(t)
                n, last, apart = shows if isinstance(shows, tuple) else (shows, 0, 0)
                desk.show(INNER, n, last=last, apart=apart)
                desk.show(DESK, 2)
                x = s.read()
                if x:
                    self.views.append(tracker.add(x, s.facts()))
            self.asked = made.asked
            s.close()
            self.assertIsNone(s.frames.x)               # it leaves no connection behind
        self.assertEqual(desk.wrong, [])
        return tracker.view

    def test_a_frame_cap_at_the_screens_rate(self):
        """As a real laptop reported it: 60 fps on a screen that runs at 60 Hz, with a card and a processor that have time to spare."""
        v = self.play()
        self.assertEqual((v["mode"], v["code"], v["conf"]), ("game", "cap", "high"))
        g = v["sample"]["game"]
        self.assertAlmostEqual(g["fps"], 60, delta=2)
        self.assertEqual((g["name"], g["fg"], g["covers"], g["thread"], g["via"]), ("A Game", True, True, .88, "Raptor Lake-S UHD Graphics"))
        self.assertEqual(v["facts"]["refresh"], (2560, 1600, 60, 165))
        self.assertIn("sits at 60 fps (your screen's 60 Hz)", v["main"]["detail"])
        self.assertIn("only 55% busy", v["main"]["detail"])
        also = {x["code"]: x for x in v["also"]}
        self.assertEqual(also["refresh"]["detail"], "The screen runs at 60 Hz; at this resolution it can do 165 Hz.")
        self.assertTrue(v["main"]["advice"].startswith("Your screen can do 165 Hz at this resolution, so choose that first (System Settings > Display & Monitor). If the frame rate "
                                                       "doesn't follow, raise the cap or turn off V-Sync (in the game's settings), and look for a limit in MangoHud"), v["main"]["advice"])
        self.assertTrue(self.play(hz=60, files={DRM + "card1-eDP-1/edid": edid(AT60)})["main"]["advice"].startswith("Nothing is wrong. For more frames, raise the cap"))
        self.assertEqual(also["refresh"]["advice"], "System Settings > Display & Monitor: choose the higher refresh rate.")

    def test_a_steady_rate_stays_steady(self):
        """The readings don't keep step with the frames, so the seconds hold 59, 60 or 61 of them."""
        shown, plain = [None], []

        def frames(t):
            now = sampler.time.monotonic()
            shown[0] = shown[0] or now - 1
            n = int((now - (0, .02, .005, .012)[t % 4] - shown[0]) * 60)
            shown[0] += n / 60
            plain.append(n)
            return n, shown[0], 1 / 60
        v = self.play(fps=frames, thread=.95)
        self.assertEqual({59, 60, 61} - set(plain), set())
        got = [x["sample"]["game"]["fps"] for x in self.views[-25:]]
        self.assertLess(max(abs(x - 60) for x in got), 0.1, got)
        self.assertEqual(v["code"], "cap")

    def test_a_cap_below_the_screens_rate(self):
        v = self.play(fps=40)
        self.assertEqual(v["code"], "cap")
        self.assertTrue(v["main"]["advice"].startswith("Nothing is wrong. For more frames, raise the cap"), v["main"]["advice"])           # a faster screen wouldn't change it

    def test_a_cap_and_a_full_core(self):
        """At the screen's rate for sure, with a hitch now and then: a core that is nearly full doesn't change the verdict."""
        v = self.play(fps=lambda t: 57 if t % 10 == 7 else 60, thread=.95)
        self.assertEqual({x["code"] for x in self.views[-25:]}, {"cap"})
        self.assertEqual(v["conf"], "medium")

    def test_a_cap_shows_soon_after_each_look_elsewhere(self):
        """As with the first real game: 60 fps at a 60 Hz screen, and a few looks at Headroom's own window. Each time, the processor was blamed until the cap was sure."""
        def looks(t, files, desk):
            desk.front = OTHER if t >= 40 and t % 40 < 15 else GAME
        hitch = lambda t: 57 if t % 12 == 7 else 60
        self.play(seconds=210, fps=hitch, thread=.83, each=looks)
        codes = [v["code"] for v in self.views]
        self.assertEqual(set(codes), {"starting", "away", "reading", "cap"})
        self.assertGreater(codes.count("cap"), 75)                              # of the 100 seconds in front; each time, a few pass until something can be said
        self.play(seconds=210, fps=hitch, thread=.95, each=looks)               # a core that is nearly full may be the reason, so it waits until it's sure
        self.assertEqual(set(v["code"] for v in self.views), {"starting", "away", "reading", "cap"})
        self.play(seconds=210, fps=lambda t: 57 + t * 7 % 11, thread=.83, each=looks)
        self.assertEqual(set(v["code"] for v in self.views), {"starting", "away", "reading", "cpu_thread"})     # around 60 by chance isn't a cap

    def test_a_cap_after_a_look_elsewhere_is_told_with_its_own_rate(self):
        def looks(t, files, desk):
            desk.front = OTHER if 50 <= t < 55 else GAME
        v = self.play(seconds=67, fps=lambda t: 60 if t >= 55 else 97 + t * 7 % 23, thread=.83, hz=165, each=looks)
        self.assertEqual((v["code"], v["conf"]), ("cap", "medium"))
        self.assertIn("sits at 60 fps (a 60 fps cap)", v["main"]["detail"])

    def test_a_card_at_its_limit(self):
        class Full(Card):
            load, watts, limit = 98, 79000, 80000
        v = self.play(fps=lambda t: 97 + t * 7 % 23, card=Full, hz=165, files={"/sys/firmware/acpi/platform_profile": "balanced"})
        self.assertEqual(v["code"], "gpu_power")
        self.assertIn("The card can get up to 115 W. Choose Performance under the battery icon in the system tray, or press Fn+Q", v["main"]["advice"])
        also = {x["code"]: x for x in v["also"]}
        self.assertIn("(Raptor Lake-S UHD Graphics) put each frame on the screen", also["detour"]["detail"])
        self.assertNotIn("refresh", also)

    def test_one_full_core(self):
        v = self.play(fps=lambda t: 97 + t * 7 % 23, thread=.97, hz=165)
        self.assertEqual((v["code"], v["conf"]), ("cpu_thread", "high"))
        v = self.play(fps=0, thread=.97, hz=165)        # without the frame rate, it could be a cap as well, and it says so
        self.assertEqual((v["code"], v["conf"], v["sample"]["game"]["fps"]), ("cpu_thread", "medium", None))
        self.assertIn("a frame cap can look the same", v["main"]["detail"])

    def sleeper(self, load, others=lambda t: False, falls=5):
        """(card, each) for a card that Linux puts to sleep some seconds after the last program has let go of it.
        `load`: a function of the second. `others`: whether another program, or the game itself, has it open then."""
        state = {"open": False, "since": 0, "load": 0}

        class Sleeps(Card):
            def __getattr__(self, name):
                if name == "nvmlShutdown":
                    return lambda: state.update(open=False) or 0
                if name == "nvmlDeviceGetUtilizationRates":
                    return lambda h, to: to.__setitem__(0, state["load"]) or 0
                state["open"] = True
                return super().__getattr__(name)

        def each(t, files, desk):
            state["load"] = load(t)
            if state["open"] or state["load"] or others(t):
                state["since"] = t
            files[CARD + "/power/runtime_status"] = "suspended" if t - state["since"] >= falls else "active"
        return dict(card=Sleeps, each=each, files={CARD + "/power/control": "auto"}, hz=165)

    def codes(self):
        return [x.get("code") for x in self.views]

    def test_the_wrong_chip(self):
        def none():
            raise OSError
        class Idle(Card):
            load = 0
        v = self.play(seconds=80, **self.sleeper(lambda t: 0))
        self.assertEqual((v["code"], v["conf"]), ("wrong_gpu", "high"))                         # the card is asleep, and the game shows frames
        self.assertIn("prime-run %command%", v["main"]["advice"])
        self.assertIn("The game is running on", v["main"]["detail"])
        self.assertEqual(self.codes()[-20:], ["wrong_gpu"] * 20)
        self.assertNotIn("waiting", self.codes())                                               # nor while Headroom waits for it to fall asleep
        v = self.play(seconds=80, card=Idle, hz=165)                                            # this one can't sleep, so a doubt is left
        self.assertEqual((v["code"], v["conf"]), ("wrong_gpu", "medium"))
        self.assertIn("prime-run %command%", v["main"]["advice"])
        self.assertIn("probably", v["main"]["detail"])
        self.assertEqual(self.codes()[-20:], ["wrong_gpu"] * 20)
        v = self.play(files={CARD + "/power/runtime_status": "suspended"}, card=none, hz=165)
        self.assertEqual((v["code"], v["conf"]), ("wrong_gpu", "high"))
        self.assertNotEqual(self.play(card=Idle, fps=0)["code"], "wrong_gpu")                   # loading: no frames, no load
        only = {p: None for p in LEGION if p.startswith(INSIDE)}
        self.assertNotEqual(self.play(seconds=80, card=Idle, files=only)["code"], "wrong_gpu")  # there's no other one

    def test_an_idle_card_is_not_the_wrong_chip(self):
        """The game draws on the card, but has next to nothing for it to do. The game has it open, so it never sleeps."""
        free = lambda t: 97 + t * 7 % 23
        calm = lambda when: lambda t: 60 if when(t) else free(t)
        for name, seconds, load, fps in (
                ("an intro at 0%", 90, lambda t: 0 if t < 30 else 55, calm(lambda t: t < 30)),
                ("an intro at 1%", 90, lambda t: 1 if t < 30 else 55, calm(lambda t: t < 30)),
                ("a light game at 1%", 200, lambda t: 1, 60),
                ("a light game at 0 to 2%", 200, lambda t: (0, 1, 0, 0, 2, 0, 0, 0, 1)[t % 9], 60),
                ("a menu at 0%", 130, lambda t: 0 if 50 <= t < 75 else 99, calm(lambda t: 50 <= t < 75)),
                ("a long menu at 0%", 190, lambda t: 0 if 50 <= t < 150 else 99, calm(lambda t: 50 <= t < 150)),
                ("a menu in a light game", 190, lambda t: 0 if 90 <= t < 150 else 3, 60)):
            for can_sleep in (True, False):
                with self.subTest(name, can_sleep=can_sleep):
                    how = self.sleeper(load, others=lambda t: True)
                    if not can_sleep:
                        how["files"] = {}
                    self.play(seconds=seconds, fps=fps, **how)
                    self.assertNotIn("wrong_gpu", self.codes())
                    self.assertNotIn(None, [x["sample"]["gpu"] for x in self.views])            # and it's read all the time

    def test_another_program_does_not_hide_the_wrong_chip(self):
        """What the card does for others says nothing about the game."""
        v = self.play(seconds=110, **self.sleeper(lambda t: 40 if t == 20 else 0))
        self.assertEqual((v["code"], v["conf"]), ("wrong_gpu", "high"))
        v = self.play(seconds=200, **self.sleeper(lambda t: 30 if 15 <= t < 40 else 0))         # a longer time of work looks like the game's own
        self.assertEqual((v["code"], v["conf"]), ("wrong_gpu", "high"))
        self.assertNotIn("wrong_gpu", self.codes()[:150])
        v = self.play(seconds=200, **self.sleeper(lambda t: 0, others=lambda t: True))          # it has the card open, as MangoHud does, so it stays awake
        self.assertEqual((v["code"], v["conf"]), ("wrong_gpu", "medium"))
        self.assertNotIn("wrong_gpu", self.codes()[:120])

    def test_back_from_a_rest(self):
        """An intro long enough for Headroom to let go of the card, which the game then uses."""
        self.play(seconds=150, fps=lambda t: 60 if t < 50 else 97 + t * 7 % 23, **self.sleeper(lambda t: 0 if t < 50 else 55, others=lambda t: True))
        self.assertNotIn("wrong_gpu", self.codes())
        self.assertNotIn("waiting", self.codes())
        self.assertEqual({x["sample"]["gpu"] for x in self.views[-60:]}, {55})

    def test_graphics_that_can_not_be_read(self):
        """AMD's and Intel's on Linux, or NVIDIA's without its driver."""
        def none():
            raise OSError
        intel = {p: None for p in LEGION if p.startswith(CARD)}
        amd = {CARD + "/vendor": "0x1002", CARD + "/mem_info_vram_total": str(8 * 2 ** 30), "/run/udev/data/+pci:0000:01:00.0": "E:ID_MODEL_FROM_DATABASE=Navi 33 [Radeon RX 7600M XT]"}
        for files, who in ((intel, "can't read Intel graphics on Linux yet"), (amd, "can't read AMD graphics on Linux yet"), ({}, "NVIDIA's own driver")):
            for fps in (60, lambda t: 97 + t * 7 % 23):
                with self.subTest(who):
                    v = self.play(card=none, files=files, fps=fps)
                    self.assertEqual((v["code"], v["conf"], v["main"]["title"]), ("unread", "low", "Graphics card can't be read"))
                    self.assertIn(who, v["main"]["detail"])
                    self.assertNotIn("off", v["main"]["detail"].split())
                    self.assertNotIn("waiting", self.codes())

    def test_a_loading_screen_is_not_the_wrong_chip(self):
        """The card has nothing to do for 15 seconds, so Headroom lets go of it, and then the game goes on."""
        class Loads(Card):
            pass

        def each(t, files, desk):
            Loads.load = 0 if 45 <= t < 60 else 55
        self.play(seconds=110, card=Loads, fps=lambda t: 0 if 45 <= t < 60 else 97 + t * 7 % 23, hz=165, each=each, files={CARD + "/power/control": "auto"})
        self.assertNotIn("wrong_gpu", {x["code"] for x in self.views})
        self.assertEqual({x["sample"]["gpu"] for x in self.views[-48:]}, {55})                   # and it's read all the time
        self.assertEqual({x["sample"]["gpu"] for x in self.views}, {0, 55})

    def test_a_game_that_starts_right_after_the_card_was_let_go(self):
        class Loads(Card):
            pass
        game = {}

        def each(t, files, desk):
            Loads.load = 55 if t >= 25 else 0
            for p in [p for p in files if p.startswith(("/proc/9", "/proc/8"))] if t < 20 else ():
                game[p] = files.pop(p)
            if t == 20:
                files.update((p, v) for p, v in game.items() if p not in files)
            desk.front = GAME if t >= 20 else 0
        self.play(seconds=80, card=Loads, fps=lambda t: 97 + t * 7 % 23 if t >= 20 else 0, hz=165, each=each, files={CARD + "/power/control": "auto"})
        self.assertIn("pre", {x["mode"] for x in self.views[:18]})
        self.assertEqual(self.views[-1]["mode"], "game")
        self.assertNotIn("wrong_gpu", {x.get("code") for x in self.views})
        self.assertEqual({x["sample"]["gpu"] for x in self.views[-45:]}, {55})

    def test_another_window_in_front(self):
        def switch(t, files, desk):
            desk.front = OTHER if t >= 50 else GAME
            if t == 58:
                self.assertEqual(desk.watched, {})      # another program's frames are none of Headroom's business
        v = self.play(each=switch)
        self.assertEqual(v["code"], "away")
        self.assertEqual(v["last_active"]["code"], "cap")
        self.assertIsNone(v["sample"]["game"]["fps"])

        def wayland(t, files, desk):                    # one that the X server doesn't know
            desk.front = 0 if t >= 50 else GAME
        self.assertEqual(self.play(each=wayland)["code"], "away")

    def test_a_game_that_the_x_server_does_not_know(self):
        """It draws on Wayland directly: nobody says whether it's in front, so it's judged, but without a frame rate."""
        desk = Desk()
        desk.front, desk.managed = 0, [OTHER]
        v = self.play(desk=desk)
        self.assertEqual((v["sample"]["game"]["fg"], v["sample"]["game"]["fps"], v["code"]), (True, None, "cpu_thread"))
        self.assertTrue(v["sample"]["game"]["unseen"])                                          # Wine runs beside it, so it's Proton's setting
        self.assertIn("PROTON_ENABLE_WAYLAND=0 %command%", v["main"]["advice"])
        made_for_linux = [p for p in FAMILY if p[1] != "wineserver"]
        with mock.patch(__name__ + ".FAMILY", made_for_linux):
            desk = Desk()
            desk.front, desk.managed = 0, [OTHER]
            v = self.play(desk=desk)
        self.assertEqual((v["code"], v["sample"]["game"]["unseen"]), ("cpu_thread", False))
        self.assertNotIn("PROTON", v["main"]["advice"])
        with mock.patch(__name__ + ".FAMILY", FAMILY + [(9003, "gamescope-wl", 9001, 90)]):     # it has an X server of its own, and the game's window is there
            desk = Desk()
            desk.front, desk.managed = 0, [OTHER]
            v = self.play(desk=desk)
        self.assertEqual((v["code"], v["sample"]["game"]["unseen"]), ("cpu_thread", False))
        desk = Desk()
        desk.silent = True                              # no X server answers, so nothing is known about the game's window
        v = self.play(desk=desk)
        self.assertEqual((v["code"], v["sample"]["game"]["unseen"]), ("cpu_thread", False))
        self.assertFalse(self.play()["sample"]["game"]["unseen"])

    def test_heat_by_the_time_it_cost(self):
        spent = linux.CPU + "cpu3/thermal_throttle/package_throttle_total_time_ms"
        often = linux.CPU + "cpu3/thermal_throttle/package_throttle_count"

        def hot(ms):
            def each(t, files, desk):
                files[spent], files[often] = str(t * ms), str(t * 50)
            return each
        free = lambda t: 97 + t * 7 % 23
        self.assertEqual(self.play(fps=free, thread=.97, hz=165, files={spent: "0"}, each=hot(400))["code"], "cpu_heat")
        self.assertIn("Linux reports that the processor is slowed because of heat (sensor at 81 °C", self.views[-1]["main"]["detail"])
        self.assertEqual(self.play(fps=free, thread=.97, hz=165, files={spent: "0"}, each=hot(20))["code"], "cpu_thread")          # fifty times a second, but hardly any time

    def test_the_screen_of_the_game(self):
        """The game moves to the other screen, which is wired to the card."""
        def move(t, files, desk):
            if t >= 40:
                desk.windows[GAME] = ROOT, (2600, 0, 1800, 1000), 9100
        v = self.play(each=move, files={DRM + "card2-HDMI-A-1/status": "connected", DRM + "card2-HDMI-A-1/enabled": "enabled"})
        self.assertEqual((v["facts"]["display"], v["sample"]["game"]["via"]), ("card2-HDMI-A-1", ""))
        self.assertEqual(self.views[20]["facts"]["display"], "card1-eDP-1")

    def test_nothing_private(self):
        self.play()
        self.assertEqual({p for p in self.asked if "/proc/" in p and "cmdline" in p}, {"/proc/9000/cmdline"})
        self.assertFalse([p for p in self.asked if p.endswith(("/exe", "/io", "/environ", "/maps", "/mem", "/comm")) or "fdinfo" in p])


if __name__ == "__main__":
    unittest.main()
