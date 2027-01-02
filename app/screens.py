"""What a Linux desktop tells its programs: which window is in front, how many frames it shows, and how fast the screens run.

Two connections on this PC, the same that every program with a window has: to the X server, which nearly all games draw through
(under Wayland that's Xwayland), and for a moment to the Wayland desktop. Nothing is put into the game, and nothing of it is read.
Of windows, only their place, their size and the process they belong to are asked for, never a title, a picture or a key press.
"""
import os
import re
import select
import socket
import struct
import time

PATIENCE = 2                                            # seconds until an answer counts as missing
LONGEST = 1 << 20                                       # bytes of an answer; those that Headroom asks for have a few thousand at most


def _connect(path):
    """There's no other kind of connection in Headroom."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(PATIENCE)
    try:
        s.connect(path)
    except OSError:
        s.close()
        raise
    return s


# ---------------------------------------------------------------- the X server

class X:
    """Just enough of the X protocol to ask about windows. `s` is a connected socket."""

    def __init__(self, s, auth=(b"", b"")):
        self.s, self.buf, self.seq, self.events, self.names = s, bytearray(), 0, [], {}
        s.sendall(struct.pack("<BxHHHHxx", 0x6C, 11, 0, len(auth[0]), len(auth[1])) + self.pad(auth[0]) + self.pad(auth[1]))
        ok, _, _, _, long = struct.unpack("<BBHHH", self._take(8))
        body = self._take(4 * long)
        if ok != 1:
            raise PermissionError("the X server refused")
        self.release, self.id, _, _, maker, _, _, formats = struct.unpack_from("<IIIIHHBB", body)
        self.root, = struct.unpack_from("<I", body, 32 + (maker + 3) // 4 * 4 + 8 * formats)
        self.present, self.res, self.randr = map(self.extension, (b"Present", b"X-Resource", b"RANDR"))
        for major, body in ((self.present, struct.pack("<II", 1, 2)), (self.res, struct.pack("<BBxx", 1, 2)), (self.randr, struct.pack("<II", 1, 5))):
            if major:                                   # each wants to know first which version is spoken
                self.ask(major, 0, body)
        self.atoms = {}

    @staticmethod
    def pad(b):
        return b + b"\0" * (-len(b) % 4)

    def _take(self, n):
        while len(self.buf) < n:
            more = self.s.recv(65536)
            if not more:
                raise OSError("the X server closed the connection")
            self.buf += more
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def _next(self):
        m = self._take(32)
        if m[0] == 1 or m[0] & 0x7F == 35:              # answers and the newer kind of event can be longer
            long = 4 * struct.unpack_from("<I", m, 4)[0]
            if long > LONGEST:
                raise OSError("the X server's answer makes no sense")
            m += self._take(long)
        return m

    def tell(self, op, extra, body=b""):
        body = self.pad(body)
        self.s.sendall(struct.pack("<BBH", op, extra, 1 + len(body) // 4) + body)
        self.seq = self.seq + 1 & 0xFFFF

    def ask(self, op, extra, body=b""):
        """The answer, or None if the server reports an error, such as for a window that has just closed."""
        self.tell(op, extra, body)
        while True:
            m = self._next()
            if m[0] in (0, 1):
                if struct.unpack_from("<H", m, 2)[0] == self.seq:
                    return m if m[0] else None
            else:
                self.events.append(m)

    def frames(self):
        """[(window, second)] of all frames that have been finished since the last time."""
        while len(self.buf) >= 32 or select.select([self.s], [], [], 0)[0]:
            m = self._next()
            if m[0] > 1:
                self.events.append(m)
        out = [(struct.unpack_from("<I", m, 16)[0], struct.unpack_from("<Q", m, 24)[0] / 1e6) for m in self.events
               if m[0] & 0x7F == 35 and m[1] == self.present and len(m) >= 40 and struct.unpack_from("<H", m, 8)[0] == 1 and m[10] == 0]
        self.events.clear()
        return out

    def extension(self, name):
        m = self.ask(98, 0, struct.pack("<Hxx", len(name)) + name)
        return m[9] if m and m[8] else None

    def atom(self, name):
        """The number of a name, or 0 as long as no program has used it: the desktop itself may only just have started."""
        if not self.atoms.get(name):
            m = self.ask(16, 1, struct.pack("<Hxx", len(name)) + name)
            self.atoms[name] = struct.unpack_from("<I", m, 8)[0] if m else 0
        return self.atoms[name]

    def named(self, atom):
        if atom not in self.names:
            m = self.ask(17, 0, struct.pack("<I", atom))
            self.names[atom] = m[32:32 + struct.unpack_from("<H", m, 8)[0]].decode(errors="replace") if m else ""
        return self.names[atom]

    def numbers(self, window, atom, most=256):
        """The numbers in a window's property."""
        m = self.ask(20, 0, struct.pack("<IIIII", window, atom, 0, 0, most)) if atom else None
        return struct.unpack_from("<%dI" % min(most, struct.unpack_from("<I", m, 16)[0]), m, 32) if m and m[1] == 32 else ()

    def tree(self, window, most=64):
        """The window with all that are inside it: a game often draws in one inside its own."""
        out, more = [], [window]
        while more and len(out) < most:
            w = more.pop(0)
            m = self.ask(15, 0, struct.pack("<I", w))
            if m:
                out.append(w)
                more += struct.unpack_from("<%dI" % struct.unpack_from("<H", m, 16)[0], m, 32)
        return out

    def beside(self, window, most=256):
        """The windows of the same process that aren't inside this one. Wine, and so Proton, lets a game draw in such a window if the picture has to be
        scaled or if the game's own window has others in it, and then copies each frame over."""
        pid, m = self.pid(window), self.ask(15, 0, struct.pack("<I", self.root))
        n = struct.unpack_from("<H", m, 16)[0] if m and pid else 0
        near = struct.unpack_from("<%dI" % min(most, n), m, 32 + 4 * max(0, n - most)) if n else ()         # the newest and the topmost come last
        return [w for top in near if top != window and self.pid(top) == pid for w in self.tree(top)]

    def pid(self, window):
        """The process that a window belongs to, by the server's own knowledge, or 0."""
        m = self.ask(self.res, 4, struct.pack("<III", 1, window, 2)) if self.res else None
        if not m or len(m) < 48 or struct.unpack_from("<I", m, 40)[0] != 4:
            return 0
        return struct.unpack_from("<I", m, 44)[0]

    def watch(self, window, on=None):
        """Asks to be told of each frame of this window, or not any more (`on`: the number that this gave)."""
        if on is None:
            self.id += 1
        self.tell(self.present, 3, struct.pack("<III", on or self.id, window, 0 if on else 2))
        return self.id

    def screen(self, window):
        """The name of the screen that shows the middle of this window, such as eDP-1, or ""."""
        size = self.ask(14, 0, struct.pack("<I", window)) if self.randr else None
        if not size:
            return ""
        w, h = struct.unpack_from("<HH", size, 16)
        at, all_ = self.ask(40, 0, struct.pack("<IIhh", window, self.root, w // 2, h // 2)), self.ask(self.randr, 42, struct.pack("<IBxxx", self.root, 1))
        if not at or not all_:
            return ""
        x, y = struct.unpack_from("<hh", at, 12)
        place = 32
        for _ in range(struct.unpack_from("<I", all_, 12)[0]):
            name, _, _, outputs, left, top, wide, high = struct.unpack_from("<IBBHhhHH", all_, place)
            if left <= x < left + wide and top <= y < top + high:
                return self.named(name)
            place += 24 + 4 * outputs
        return ""


LOCAL, ANY = 256, 65535                                 # kinds of keys: for a computer by its name, and for every one. Others are for an address in the network


def cookies(raw, number, host):
    """(name, secret) for this display of this computer, from the file that X programs prove themselves with. Never shown or kept.
    The file can have the keys of other computers too, which this one's X server must not get to see."""
    out, at = [], 0
    try:
        while at < len(raw):
            kind, = struct.unpack_from(">H", raw, at)
            at += 2
            parts = []
            for _ in range(4):
                long, = struct.unpack_from(">H", raw, at)
                parts.append(raw[at + 2:at + 2 + long])
                at += 2 + long
            if (kind == ANY or kind == LOCAL and parts[0] == host) and parts[1] in (b"", number) and parts[2] == b"MIT-MAGIC-COOKIE-1":
                out.append((parts[2], parts[3]))
    except struct.error:
        pass
    return out


def x_server():
    """A connection to the X server of this desktop. One on another computer is never asked."""
    m = re.fullmatch(r"(?:unix)?:(\d+)(?:\.\d+)?", os.environ.get("DISPLAY", ""))
    if not m:
        raise OSError("no X server on this computer")
    try:
        with open(os.environ.get("XAUTHORITY") or os.path.expanduser("~/.Xauthority"), "rb") as f:
            known = cookies(f.read(1 << 16), m[1].encode(), os.fsencode(socket.gethostname()))
    except OSError:
        known = []
    for auth in known + [(b"", b"")]:
        s = None
        for path in ("/tmp/.X11-unix/X" + m[1], "\0/tmp/.X11-unix/X" + m[1]):
            try:
                s = _connect(path)
                break
            except OSError:
                pass
        if not s:
            raise OSError("the X server doesn't answer")
        try:
            return X(s, auth)
        except PermissionError:
            s.close()
        except BaseException:
            s.close()
            raise
    raise PermissionError("the X server refused")


class Frames:
    """The window in front, and the frames of the one that is followed. One connection, for one thread."""
    AGAIN, LOOK = 30, 5                                 # seconds: until a server that didn't answer is tried again; between two looks at all windows
    ENOUGH = 10                                         # frames in one second that show that a window's frames really come this way

    def __init__(self):
        self.x, self.again, self.said = None, 0.0, "doesn't answer"
        self._forget()

    def _forget(self):
        self.window = None                                          # the one that is followed
        self.others, self.few, self.sought = [], True, None         # the same program's windows beside it; do hardly any frames come? when those were looked for
        self.kept, self.total, self.sure = {}, 0, False             # window: [the number it's watched by, its frames, those at the last count or None, the last one's time]
        self.at = time.monotonic()                                  # the moment that the last count is about
        self.owners, self.asked = set(), None

    def _with(self, what, nothing):
        """What the function makes of the X server, or `nothing` if there's none that answers."""
        try:
            if not self.x:
                if time.monotonic() < self.again:
                    return nothing
                self.x = x = x_server()
                self.said = "%s, %s" % ("Xwayland" if x.extension(b"XWAYLAND") else "X.Org", "tells of frames" if x.present else "doesn't tell of frames")
            return what(self.x)
        except (OSError, AttributeError, struct.error, IndexError):         # AttributeError: a system without this kind of connection
            self.close()
            self.said = "doesn't answer"
            self.again = time.monotonic() + self.AGAIN
            return nothing

    def foreground(self):
        """(window, its process), or (None, 0). A program that draws on Wayland directly isn't seen here."""
        def look(x):
            w = next(iter(x.numbers(x.root, x.atom(b"_NET_ACTIVE_WINDOW"), 1)), 0)
            return (w, x.pid(w)) if w else (None, 0)
        return self._with(look, (None, 0))

    def screen(self, window):
        return self._with(lambda x: x.screen(window), "")

    def knows(self, pids):
        """Does one of these processes have a window here? Only then does "another one is in front" say something about it."""
        now = time.monotonic()
        if self.asked is None or now - self.asked >= self.LOOK:
            self.asked = now
            self.owners = self._with(lambda x: {x.pid(w) for w in x.numbers(x.root, x.atom(b"_NET_CLIENT_LIST"))}, set()) - {0}
        return not self.owners.isdisjoint(pids)

    def _beside(self, x, window, tree):
        """The windows that the game may draw in although they aren't inside its own. While frames come, nobody has to look for them;
        if they came and have stopped, that's done every second, since the game may just have made its window anew."""
        if window != self.window:
            self.others, self.few, self.sought = [], True, None
        now = time.monotonic()
        if tree and self.few and (self.sure or self.sought is None or now - self.sought >= self.LOOK):
            self.sought, self.others = now, x.beside(window)
        self.others = [w for w in self.others if w not in tree]
        return self.others

    def follow(self, window):
        """From now on, counts the frames of this window, and of those inside it or beside it. None: of no window."""
        def look(x):
            tree = x.tree(window) if window and x.present else []
            tree += self._beside(x, window, tree)
            for w in set(self.kept) - set(tree):
                x.watch(w, self.kept.pop(w)[0])
            if not self.kept:
                self.total, self.sure = 0, False
            for w in tree:
                if w not in self.kept:
                    self.kept[w] = [x.watch(w), 0, None, 0.0]
        if window or self.kept:
            self._with(look, None)
        self.window = window

    def count(self, device=None):
        """The frames of the followed window so far, or None if they aren't known (yet), as when the game has just made its window anew."""
        since, self.at = self.at, time.monotonic()
        now = self.at

        def look(x):
            for w, t in x.frames():
                if w in self.kept:
                    self.kept[w][1] += 1
                    self.kept[w][3] = t
            def most(windows):
                k = [(w, *self.kept[w][1:]) for w in windows if w in self.kept]
                return (*max(((n - before, t, w) for w, n, before, t in k if before is not None), default=(None, 0, None)),
                        max((n for _, n, before, _ in k if before is None), default=0))
            grown, last, which, new = most(set(self.kept) - set(self.others))
            if max(grown or 0, new) >= self.ENOUGH:     # the game draws in its own window, so another one of the same program says nothing about it
                self.others = []
            else:
                grown, last, which, new = most(self.kept)
            for k in self.kept.values():
                k[2] = k[1]
            self.few = (grown or 0) < self.ENOUGH
            if grown is None or new > grown:            # watched for less than the whole time, so there may have been more
                return None
            if which not in x.tree(which if which in self.others else self.window):         # it has closed in between, so these aren't the frames of the whole time either
                self.few, self.sought = True, None      # or it's beside the game's own now
                return None
            # From frame to frame, a steady 60 stays 60, and isn't 59 or 61. But if no frame has come for longer than usual since the last one, the clock is right
            if grown and 0 <= now - last <= 2 * (last - since) / grown:
                self.at = last
            self.total += grown
            self.sure = self.sure or grown >= self.ENOUGH
            return self.total if self.sure else None
        return self._with(look, None) if self.kept else None

    def forget(self, device=None):
        pass

    def about(self):
        """For the hardware report. The window's own thread asks this, so it's what was noted, and nothing goes over the connection."""
        return self.said

    def close(self):
        x, self.x = self.x, None
        self._forget()
        if x:
            x.s.close()


# ---------------------------------------------------------------- the screens

def modes():
    """{screen: (width, height, Hz)}: how each screen runs now, by the Wayland desktop. Without one, or without an answer, {}."""
    name = os.environ.get("WAYLAND_DISPLAY")
    if not name:
        return {}
    try:
        s = _connect(os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), name))
        try:
            return outputs(s)
        finally:
            s.close()
    except (OSError, AttributeError, struct.error, IndexError, ValueError):
        return {}


def outputs(s):
    text = lambda t: struct.pack("<I", len(t) + 1) + t + b"\0" * (4 - len(t) % 4)
    send = lambda to, op, body: s.sendall(struct.pack("<IHH", to, op, 8 + len(body)) + body)
    send(1, 1, struct.pack("<I", 2))                    # everything that the desktop offers, as object 2
    send(1, 0, struct.pack("<I", 3))                    # and a sign when that's all
    buf, names, found, last, ends = b"", {}, {}, 3, {3}
    while ends:
        while len(buf) < 8 or len(buf) < struct.unpack_from("<H", buf, 6)[0]:
            more = s.recv(65536)
            if not more:
                raise OSError("the desktop closed the connection")
            buf += more
        who, op, size = struct.unpack_from("<IHH", buf)
        if size < 8:
            raise ValueError("not Wayland")
        body, buf = buf[8:size], buf[size:]
        if who == 2 and op == 0:
            number, long = struct.unpack_from("<II", body)
            if body[8:8 + long - 1] == b"wl_output":
                version, = struct.unpack_from("<I", body, 8 + (long + 3) // 4 * 4)
                last += 1
                names[last] = "screen %d" % last        # from its fourth version on, it tells its real name
                send(2, 0, struct.pack("<I", number) + text(b"wl_output") + struct.pack("<II", min(version, 4), last))
        elif who in names and op == 1:
            flags, w, h, rate = struct.unpack_from("<Iiii", body)
            if flags & 1 and rate > 0:                  # the mode in use
                found[who] = w, h, rate / 1000
        elif who in names and op == 4:
            names[who] = body[4:4 + struct.unpack_from("<I", body)[0] - 1].decode(errors="replace")
        elif who == 1 and op == 0:
            raise OSError("the desktop refused")
        elif who in ends:
            ends.discard(who)
            if who == 3 and names:                      # the screens answer after the first sign: ask for a second one
                last += 1
                ends.add(last)
                send(1, 0, struct.pack("<I", last))
    return {names[k]: v for k, v in found.items()}


# The modes for films and television that a screen names only by a number (CTA-861), at the sizes of PC screens: the number, that of the same mode
# in the shape of a cinema's screen, Hz, MHz
FILMS = {
    (1920, 1080): ((16, 76, 60, 148.5), (31, 75, 50, 148.5), (32, 72, 24, 74.25), (33, 73, 25, 74.25), (34, 74, 30, 74.25), (63, 78, 120, 297), (64, 77, 100, 297), (111, 112, 48, 148.5)),
    (3840, 2160): ((97, 107, 60, 594), (96, 106, 50, 594), (93, 103, 24, 297), (94, 104, 25, 297), (95, 105, 30, 297), (118, 120, 120, 1188), (117, 119, 100, 1188), (114, 116, 48, 594)),
    (2560, 1080): ((0, 90, 60, 198), (0, 89, 50, 185.625), (0, 86, 24, 99), (0, 87, 25, 90), (0, 88, 30, 118.8), (0, 92, 120, 495), (0, 91, 100, 371.25), (0, 113, 48, 198)),
}


def most(edid, width, height, listed):
    """The highest rate that the screen names for this size and Linux surely offers, or 0. Linux tells only how many modes it has of a size (`listed`),
    without those that the cable or the chip can't carry. So a rate counts if there are more modes than there can be below it."""
    own, clocks = described(edid, width, height), {f[3] for f in FILMS.get((width, height), ())}
    every = own | _films(edid, width, height)
    # Linux adds a twin to those that films use, for 23.98, 29.97, and 59.94 Hz
    below = lambda top: sum(2 if clock in clocks and hz % 6 == 0 else 1 for hz, clock, *_ in every if hz < top)
    return max((hz for hz, _ in own if listed > below(hz)), default=0)


def _films(edid, width, height):
    """Those of the modes above that this screen may have, as `described` gives them, with a mark for the shape of a cinema's screen."""
    named, edid = set(), edid or b""
    for block in range(128, len(edid) - 127, 128):
        at, end = block + 4, block + min(edid[block + 2], 127)
        while edid[block] == 0x02 and at < end:         # blocks of many kinds, each with its length
            kind, body = edid[at] >> 5, edid[at + 1:min(at + 1 + (edid[at] & 31), end)]
            body = body if kind == 2 else body[1:] if kind == 7 and body[:1] == b"\x0e" else b""        # the second one: with fewer colours
            named |= {n & 127 if 129 <= n <= 192 else n for n in body}
            at += 1 + (edid[at] & 31)
    out = set()
    for plain, wide, hz, clock in FILMS.get((width, height), ()):
        # an older list, which isn't looked for, can have the slow ones in 4K
        out |= {(hz, clock)} if plain in named or height == 2160 and hz <= 30 else set()
        out |= {(hz, clock, "wide")} if wide in named else set()
    if (width, height) == (1920, 1080) and len(edid) > 24 and edid[24] & 1:     # one that takes any rate: Linux makes up a mode of its own
        out.add((60, None))
    return out


def described(edid, width, height):
    """{(Hz, MHz)} of the modes at this size in the screen's own description (EDID). Its serial number is in there too, and isn't looked at."""
    out, edid = set(), edid or b""

    def add(clock, across, blank_x, down, blank_y, interlaced):
        if (across, down) == (width, height) and not interlaced:
            out.add((round(clock / ((across + blank_x) * (down + blank_y))), clock / 1e6))

    def short(at):
        """One of 18 bytes, or False if there's none at this place."""
        d = edid[at:at + 18]
        clock = int.from_bytes(d[:2], "little") * 10_000
        if len(d) == 18 and clock:
            add(clock, d[2] | d[4] >> 4 << 8, d[3] | (d[4] & 15) << 8, d[5] | d[7] >> 4 << 8, d[6] | (d[7] & 15) << 8, d[17] & 0x80)
        return len(d) == 18 and clock

    if edid[:8] != b"\0\xff\xff\xff\xff\xff\xff\0":
        return out
    for at in range(54, 126, 18):
        short(at)
    for block in range(128, len(edid) - 127, 128):
        if edid[block] == 0x02 and edid[block + 2] >= 4:                    # CTA-861: the same kind, from where its third byte says
            at = block + edid[block + 2]
            while at + 18 < block + 128 and short(at):
                at += 18
        elif edid[block] == 0x70:                                           # DisplayID: blocks of many kinds, each with its length
            at, end = block + 5, min(block + 5 + edid[block + 2], block + 127)
            while at + 3 <= end:
                kind, long = edid[at], edid[at + 2]
                if kind in (0x03, 0x22):                                    # 20 bytes for each mode; the newer kind counts the clock in 1 kHz
                    for d in (edid[i:i + 20] for i in range(at + 3, min(at + 3 + long, end) - 19, 20)):
                        x, more_x, _, _, y, more_y = (1 + v for v in struct.unpack_from("<6H", d, 4))
                        add((1 + int.from_bytes(d[:3], "little")) * (1_000 if kind == 0x22 else 10_000), x, more_x, y, more_y, d[3] & 0x10)
                at += 3 + long
    return out
