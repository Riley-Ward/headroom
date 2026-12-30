"""Draws headroom.ico: three bars on their way to a limit, the full one in orange. `python tools/icon.py <file.ico>`"""
import struct, sys, zlib

GROUND, LIMIT, BAR, FULL = (28, 28, 28), (237, 237, 237), (125, 125, 125), (224, 118, 58)
SHAPES = ((GROUND, 0, 0, 16, 16), (BAR, 2, 3, 8.5, 5), (FULL, 2, 7, 13, 9), (BAR, 2, 11, 6, 13), (LIMIT, 13, 2, 14, 14))     # on a grid of 16
ROUND = 2.5                                             # corner radius on that grid


def picture(n, fine=8):
    """One size as PNG; `fine` x `fine` points decide each pixel, so edges come out smooth."""
    rows, snap = [], lambda v: max(1, round(v * n / 16)) * 16 / n if v else 0                 # edges on whole pixels stay sharp
    shapes = [(c,) + tuple(map(snap, at)) for c, *at in SHAPES]
    for y in range(n):
        row = bytearray(b"\0")
        for x in range(n):
            seen, total = 0, [0, 0, 0]
            for j in range(fine):
                for i in range(fine):
                    u, v = (x + (i + .5) / fine) * 16 / n, (y + (j + .5) / fine) * 16 / n
                    dx, dy = max(ROUND - u, u - 16 + ROUND, 0), max(ROUND - v, v - 16 + ROUND, 0)
                    if dx * dx + dy * dy > ROUND * ROUND:
                        continue
                    c = [s[0] for s in shapes if s[1] <= u < s[3] and s[2] <= v < s[4]][-1]
                    seen += 1
                    for k in range(3):
                        total[k] += c[k]
            row += bytes([round(t / seen) if seen else 0 for t in total] + [round(255 * seen / fine ** 2)])
        rows.append(bytes(row))
    part = lambda name, d: struct.pack(">I", len(d)) + name + d + struct.pack(">I", zlib.crc32(name + d))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0)) + part(b"IDAT", zlib.compress(b"".join(rows), 9)) + part(b"IEND", b"")


sizes = (16, 20, 24, 32, 48, 64, 256)
pictures = [picture(n, 8 if n < 100 else 3) for n in sizes]
at, head, body = 6 + 16 * len(sizes), struct.pack("<HHH", 0, 1, len(sizes)), b""
for n, p in zip(sizes, pictures):
    head += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(p), at + len(body))
    body += p
with open(sys.argv[1], "wb") as f:
    f.write(head + body)
