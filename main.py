#!/usr/bin/env python3
"""Cutest Kitten Picture Showdown -- make.fun entry.

Generates a cute kitten picture programmatically (pure Python stdlib:
zlib + struct encode a real PNG) and writes it to
$MAKEFUN_OUTPUT_DIR/entry.png.

The picture: a tiny ginger kitten sitting in a woven basket with a ball
of red yarn, a butterfly hovering nearby, warm morning light. No text,
no randomness, no network -- the same bytes every run.

Usage:
    python3 main.py            write entry.png into $MAKEFUN_OUTPUT_DIR
    python3 main.py --check    write it, then validate the gate
                               (valid PNG, <= 1024x1024, <= 1 MiB)
"""

import os
import struct
import sys
import zlib

W, H = 800, 800
OUT_NAME = "entry.png"
MAX_BYTES = 1048576
MAX_DIM = 1024

# ---- palette (warm, soft, storybook) -------------------------------------
SKY_TOP = (255, 232, 196)
SKY_BOT = (255, 205, 150)
GLOW = (255, 246, 224)
SHADOW = (232, 178, 128)
BASKET_DARK = (138, 90, 43)
BASKET_MID = (176, 123, 69)
BASKET_LITE = (198, 148, 88)
BASKET_WEAVE = (120, 76, 34)
FUR = (246, 168, 92)
FUR_DARK = (217, 126, 43)
FUR_LITE = (253, 235, 208)
EAR_PINK = (242, 160, 168)
EYE_IRIS = (62, 155, 122)
EYE_DARK = (40, 44, 48)
NOSE = (232, 110, 124)
BLUSH = (247, 184, 160)
WHISKER = (138, 109, 75)
YARN = (217, 79, 61)
YARN_DARK = (176, 52, 40)
WING = (179, 136, 235)
WING_DARK = (139, 92, 205)
HEART = (244, 143, 160)
LEAF = (120, 170, 110)


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _hash(x, y):
    """Deterministic speckle hash (no random module, no time)."""
    h = (x * 374761393 + y * 668265263) & 0xFFFFFFFF
    h ^= h >> 13
    h = (h * 1274126177) & 0xFFFFFFFF
    return (h ^ (h >> 16)) & 0xFFFFFFFF


class Canvas:
    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.buf = bytearray(w * h * 3)

    def set(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.buf[i], self.buf[i + 1], self.buf[i + 2] = c

    def vgrad(self, top, bottom):
        for y in range(self.h):
            t = y / max(1, self.h - 1)
            c = tuple(int(top[k] + (bottom[k] - top[k]) * t) for k in range(3))
            row = y * self.w * 3
            for x in range(self.w):
                i = row + x * 3
                self.buf[i], self.buf[i + 1], self.buf[i + 2] = c

    def glow(self, cx, cy, radius, color, strength=0.55):
        for y in range(max(0, cy - radius), min(self.h, cy + radius)):
            for x in range(max(0, cx - radius), min(self.w, cx + radius)):
                dx, dy = x - cx, y - cy
                d = (dx * dx + dy * dy) ** 0.5
                if d < radius:
                    f = (1 - d / radius) * strength
                    i = (y * self.w + x) * 3
                    for k in range(3):
                        self.buf[i + k] = int(self.buf[i + k] + (color[k] - self.buf[i + k]) * f)

    def rect(self, x0, y0, x1, y1, c):
        for y in range(max(0, y0), min(self.h, y1)):
            for x in range(max(0, x0), min(self.w, x1)):
                self.set(x, y, c)

    def circle(self, cx, cy, r, c):
        r2 = r * r
        for y in range(max(0, cy - r), min(self.h, cy + r + 1)):
            dy = y - cy
            dx = int((r2 - dy * dy) ** 0.5) if r2 - dy * dy >= 0 else 0
            for x in range(max(0, cx - dx), min(self.w, cx + dx + 1)):
                self.set(x, y, c)

    def ellipse(self, cx, cy, rx, ry, c):
        for y in range(max(0, cy - ry), min(self.h, cy + ry + 1)):
            dy = (y - cy) / ry
            if abs(dy) > 1:
                continue
            dx = int(rx * (1 - dy * dy) ** 0.5)
            for x in range(max(0, cx - dx), min(self.w, cx + dx + 1)):
                self.set(x, y, c)

    def poly(self, pts, c):
        """Scanline-filled polygon."""
        ys = [p[1] for p in pts]
        for y in range(max(0, min(ys)), min(self.h, max(ys) + 1)):
            xs = []
            n = len(pts)
            for i in range(n):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % n]
                if (y0 <= y < y1) or (y1 <= y < y0):
                    t = (y - y0) / (y1 - y0)
                    xs.append(x0 + t * (x1 - x0))
            xs.sort()
            for j in range(0, len(xs) - 1, 2):
                for x in range(max(0, int(xs[j])), min(self.w, int(xs[j + 1]) + 1)):
                    self.set(x, y, c)

    def line(self, x0, y0, x1, y1, c, w=2):
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        r = max(1, w // 2)
        for s in range(steps + 1):
            t = s / steps
            self.circle(int(x0 + (x1 - x0) * t), int(y0 + (y1 - y0) * t), r, c)

    def arc(self, cx, cy, r, a0, a1, c, w=3):
        import math
        steps = max(8, int(abs(a1 - a0) * r / 6))
        for s in range(steps + 1):
            a = a0 + (a1 - a0) * s / steps
            self.circle(int(cx + r * math.cos(a)), int(cy + r * math.sin(a)), max(1, w // 2), c)

    def heart(self, cx, cy, s, c):
        self.circle(cx - s // 2, cy - s // 4, s // 2, c)
        self.circle(cx + s // 2, cy - s // 4, s // 2, c)
        self.poly([(cx - s, cy - s // 6), (cx + s, cy - s // 6), (cx, cy + s)], c)


def draw_kitten(cv):
    # ---- background: warm morning sky + soft sun glow -------------------
    cv.vgrad(SKY_TOP, SKY_BOT)
    cv.glow(400, 360, 330, GLOW, 0.55)

    # floating hearts and sparkles (tiny, never crowding the kitten)
    cv.heart(150, 300, 13, HEART)
    cv.heart(648, 205, 10, HEART)
    cv.heart(668, 470, 8, HEART)
    for (x, y, r) in [(120, 180, 4), (690, 330, 4), (205, 130, 3), (600, 120, 3), (95, 470, 3)]:
        cv.circle(x, y, r, (255, 250, 235))

    # ---- butterfly (fresh little moment, top left) ----------------------
    bx, by = 168, 178
    cv.ellipse(bx - 16, by - 10, 18, 13, WING)
    cv.ellipse(bx + 16, by - 10, 18, 13, WING)
    cv.ellipse(bx - 13, by + 12, 13, 9, WING_DARK)
    cv.ellipse(bx + 13, by + 12, 13, 9, WING_DARK)
    cv.ellipse(bx, by, 5, 15, EYE_DARK)
    cv.line(bx - 3, by - 13, bx - 10, by - 26, EYE_DARK, 2)
    cv.line(bx + 3, by - 13, bx + 10, by - 26, EYE_DARK, 2)

    # ---- ground shadow ---------------------------------------------------
    cv.ellipse(400, 735, 250, 26, SHADOW)

    # ---- tail curling out of the basket, right side ----------------------
    import math
    tail_pts = []
    for s in range(41):
        t = s / 40
        x = 585 + 95 * math.sin(t * 1.9) - 32 * t * t
        y = 640 - 165 * t + 30 * math.sin(t * 2.6)
        tail_pts.append((int(x), int(y)))
    for i in range(len(tail_pts) - 1):
        w = max(10, 26 - int(14 * i / max(1, len(tail_pts) - 2)))
        cv.line(tail_pts[i][0], tail_pts[i][1], tail_pts[i + 1][0], tail_pts[i + 1][1], FUR, w)
    for i, (x, y) in enumerate(tail_pts):
        if i % 9 == 4:
            cv.circle(x, y, max(6, 12 - i // 8), FUR_DARK)
    cv.circle(tail_pts[-1][0], tail_pts[-1][1], 9, FUR_LITE)

    # ---- basket ----------------------------------------------------------
    cv.ellipse(400, 640, 215, 95, BASKET_MID)
    for yy, cc in [(600, BASKET_DARK), (625, BASKET_LITE), (650, BASKET_DARK),
                   (675, BASKET_LITE), (700, BASKET_DARK)]:
        cv.ellipse(400, yy, 213, 14, cc)
    for xx in range(210, 600, 34):
        cv.line(xx, 575, xx - 8, 725, BASKET_WEAVE, 5)
    cv.ellipse(400, 572, 222, 30, BASKET_DARK)
    cv.ellipse(400, 566, 222, 24, BASKET_LITE)
    cv.ellipse(400, 566, 196, 18, (94, 58, 26))

    # ---- kitten: ears -----------------------------------------------------
    cv.poly([(272, 300), (300, 178), (372, 268)], FUR)
    cv.poly([(528, 300), (500, 178), (428, 268)], FUR)
    cv.poly([(292, 282), (306, 205), (352, 262)], EAR_PINK)
    cv.poly([(508, 282), (494, 205), (448, 262)], EAR_PINK)

    # ---- kitten: head ------------------------------------------------------
    cv.ellipse(400, 390, 152, 138, FUR)
    # forehead stripes
    cv.line(370, 268, 362, 300, FUR_DARK, 7)
    cv.line(400, 262, 400, 296, FUR_DARK, 7)
    cv.line(430, 268, 438, 300, FUR_DARK, 7)
    # cheek fur tufts
    cv.poly([(252, 400), (272, 420), (254, 436)], FUR)
    cv.poly([(548, 400), (528, 420), (546, 436)], FUR)
    # deterministic fur speckle, darker ginger, kept inside the head
    for y in range(270, 520, 3):
        for x in range(260, 545, 3):
            dx, dy = (x - 400) / 152, (y - 390) / 138
            if dx * dx + dy * dy < 0.92 and _hash(x, y) % 61 == 0:
                cv.circle(x, y, 2, FUR_DARK)

    # ---- muzzle + blush ----------------------------------------------------
    cv.ellipse(400, 462, 82, 52, FUR_LITE)
    cv.circle(330, 448, 20, BLUSH)
    cv.circle(470, 448, 20, BLUSH)

    # ---- eyes: big, round, sparkling ---------------------------------------
    for ex in (338, 462):
        cv.circle(ex, 372, 36, (255, 255, 255))
        cv.circle(ex, 374, 25, EYE_IRIS)
        cv.circle(ex, 376, 13, EYE_DARK)
        cv.circle(ex - 9, 362, 8, (255, 255, 255))
        cv.circle(ex + 8, 384, 4, (255, 255, 255))
    # tiny happy eyebrows
    cv.arc(338, 330, 30, 3.5, 5.9, FUR_DARK, 4)
    cv.arc(462, 330, 30, 3.5, 5.9, FUR_DARK, 4)

    # ---- nose + mouth --------------------------------------------------------
    cv.poly([(388, 428), (412, 428), (400, 444)], NOSE)
    cv.line(400, 444, 400, 458, NOSE, 3)
    cv.arc(386, 452, 14, 0.3, 2.6, NOSE, 3)
    cv.arc(414, 452, 14, 0.5, 2.8, NOSE, 3)

    # ---- whiskers --------------------------------------------------------------
    for dy, tilt in ((-8, -14), (2, -4), (12, 6)):
        cv.line(322, 452 + dy, 238, 438 + dy + tilt, WHISKER, 2)
        cv.line(478, 452 + dy, 562, 438 + dy + tilt, WHISKER, 2)

    # ---- front paws over the basket rim -----------------------------------------
    cv.ellipse(322, 556, 42, 26, FUR)
    cv.ellipse(478, 556, 42, 26, FUR)
    cv.ellipse(322, 546, 30, 15, FUR_LITE)
    cv.ellipse(478, 546, 30, 15, FUR_LITE)
    for px in (322, 478):
        cv.line(px - 12, 566, px - 12, 578, FUR_DARK, 3)
        cv.line(px + 12, 566, px + 12, 578, FUR_DARK, 3)

    # ---- ball of red yarn beside the basket --------------------------------------
    cv.circle(648, 648, 56, YARN)
    cv.arc(648, 648, 44, 0.4, 2.4, YARN_DARK, 4)
    cv.arc(648, 648, 30, 2.2, 4.4, YARN_DARK, 4)
    cv.arc(648, 648, 52, 3.4, 5.6, YARN_DARK, 4)
    cv.arc(648, 648, 16, 0.9, 3.1, YARN_DARK, 4)
    # loose thread curling up toward the kitten's paw
    cv.arc(600, 600, 46, 4.2, 6.0, YARN_DARK, 3)
    cv.arc(566, 566, 26, 4.4, 6.2, YARN_DARK, 3)

    # a sprig of green by the basket, for a fresh touch
    cv.line(196, 720, 176, 668, LEAF, 4)
    cv.ellipse(178, 660, 16, 8, LEAF)
    cv.ellipse(190, 682, 14, 7, LEAF)


def write_png(path, cv):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", cv.w, cv.h, 8, 2, 0, 0, 0)
    raw = bytearray()
    for y in range(cv.h):
        raw.append(0)
        raw += cv.buf[y * cv.w * 3:(y + 1) * cv.w * 3]
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
           chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def validate(path):
    """Gate check: whole PNG, <= 1024x1024, <= 1 MiB. Returns (ok, detail)."""
    try:
        size = os.path.getsize(path)
    except OSError as e:
        return False, "missing: %s" % e
    if size > MAX_BYTES:
        return False, "too big: %d bytes > %d" % (size, MAX_BYTES)
    with open(path, "rb") as f:
        data = f.read(33)
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return False, "not a PNG"
    if len(data) < 29 or data[12:16] != b"IHDR":
        return False, "no IHDR"
    w, h = struct.unpack(">II", data[16:24])
    if w > MAX_DIM or h > MAX_DIM:
        return False, "too large: %dx%d" % (w, h)
    return True, "%dx%d, %d bytes" % (w, h, size)


def main(argv):
    check = "--check" in argv
    outdir = os.environ.get("MAKEFUN_OUTPUT_DIR", "output")
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, OUT_NAME)
    cv = Canvas(W, H)
    draw_kitten(cv)
    n = write_png(path, cv)
    print("wrote %s (%d bytes)" % (path, n))
    if check:
        ok, detail = validate(path)
        print(("OK: " if ok else "FAIL: ") + detail)
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
