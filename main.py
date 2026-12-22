#!/usr/bin/env python3
"""The Cat Clearly Did Not Knock Over That Mug.

A purely procedural, standard-library-only illustration.
The scene is painted at twice the final resolution and box-downsampled,
which gives every shape clean anti-aliased edges without any image library.
Output: /output/entry.png  (1024 x 1024)
"""

import math
import os
import struct
import zlib

SIZE = 1024          # final image is SIZE x SIZE
SS = 2               # supersampling factor
W = SIZE * SS        # painting canvas width
H = SIZE * SS        # painting canvas height


def rgb(hex_text):
    """'#rrggbb' -> (r, g, b) tuple of ints."""
    h = hex_text.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def mix(a, b, t):
    """Blend colour a towards colour b by t in [0, 1]."""
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Canvas:
    """A tiny RGB raster canvas with the few primitives this scene needs."""

    def __init__(self, width, height, colour):
        self.w = width
        self.h = height
        self.px = bytearray(bytes(colour) * (width * height))

    def _row_span(self, y, x0, x1, colour):
        """Fill pixels x0..x1 inclusive on row y (clipped)."""
        if y < 0 or y >= self.h:
            return
        x0 = max(0, x0)
        x1 = min(self.w - 1, x1)
        if x1 < x0:
            return
        start = (y * self.w + x0) * 3
        count = x1 - x0 + 1
        self.px[start:start + count * 3] = bytes(colour) * count

    def rect(self, x, y, w, h, colour):
        """Axis-aligned filled rectangle, in final-image coordinates."""
        x0, y0 = round(x * SS), round(y * SS)
        x1, y1 = round((x + w) * SS) - 1, round((y + h) * SS) - 1
        for yy in range(y0, y1 + 1):
            self._row_span(yy, x0, x1, colour)

    def v_gradient(self, x, y, w, h, top, bottom):
        """Vertical gradient rectangle."""
        y0, y1 = round(y * SS), round((y + h) * SS) - 1
        x0, x1 = round(x * SS), round((x + w) * SS) - 1
        span = max(1, y1 - y0)
        for yy in range(y0, y1 + 1):
            self._row_span(yy, x0, x1, mix(top, bottom, (yy - y0) / span))

    def ellipse(self, cx, cy, rx, ry, colour, angle=0.0):
        """Filled ellipse, optionally rotated by angle (radians)."""
        cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
        reach = math.hypot(rx, ry)
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        y_lo = max(0, int(cy - reach))
        y_hi = min(self.h - 1, int(cy + reach) + 1)
        for yy in range(y_lo, y_hi + 1):
            dy = yy + 0.5 - cy
            # Solve the rotated-ellipse equation for this scanline.
            # Point (dx, dy): u = dx*cos+dy*sin, v = -dx*sin+dy*cos
            # (u/rx)^2 + (v/ry)^2 <= 1  ->  A*dx^2 + B*dx + C <= 0
            a = (cos_a / rx) ** 2 + (sin_a / ry) ** 2
            b = 2.0 * dy * sin_a * cos_a * (1.0 / rx ** 2 - 1.0 / ry ** 2)
            c = (dy * sin_a / rx) ** 2 + (dy * cos_a / ry) ** 2 - 1.0
            disc = b * b - 4.0 * a * c
            if disc < 0:
                continue
            root = math.sqrt(disc)
            x0 = int(math.ceil(cx + (-b - root) / (2.0 * a) - 0.5))
            x1 = int(math.floor(cx + (-b + root) / (2.0 * a) - 0.5))
            self._row_span(yy, x0, x1, colour)

    def circle(self, cx, cy, r, colour):
        self.ellipse(cx, cy, r, r, colour)

    def polygon(self, points, colour):
        """Filled polygon via scanline even-odd intersections."""
        pts = [(x * SS, y * SS) for x, y in points]
        ys = [p[1] for p in pts]
        y_lo = max(0, int(math.floor(min(ys))))
        y_hi = min(self.h - 1, int(math.ceil(max(ys))))
        n = len(pts)
        for yy in range(y_lo, y_hi + 1):
            scan = yy + 0.5
            nodes = []
            for i in range(n):
                x_a, y_a = pts[i]
                x_b, y_b = pts[(i + 1) % n]
                if (y_a <= scan < y_b) or (y_b <= scan < y_a):
                    t = (scan - y_a) / (y_b - y_a)
                    nodes.append(x_a + t * (x_b - x_a))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                x0 = int(math.ceil(nodes[i] - 0.5))
                x1 = int(math.floor(nodes[i + 1] - 0.5))
                self._row_span(yy, x0, x1, colour)

    def thick_line(self, x0, y0, x1, y1, width, colour):
        """A capsule: stamp circles along the segment."""
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(1, int(dist / max(1.0, width * 0.16)))
        for i in range(steps + 1):
            t = i / steps
            self.circle(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t,
                        width / 2.0, colour)

    def polyline(self, points, width, colour):
        for i in range(len(points) - 1):
            self.thick_line(points[i][0], points[i][1],
                            points[i + 1][0], points[i + 1][1],
                            width, colour)

    def arc(self, cx, cy, rx, ry, start_deg, end_deg, width, colour):
        """Elliptical arc stroke, angles in degrees, 0 = east, CCW positive
        in mathematical orientation; screen y grows downwards so the sign
        is flipped when plotting."""
        sweep = end_deg - start_deg
        steps = max(8, int(abs(sweep) / 3))
        prev = None
        for i in range(steps + 1):
            ang = math.radians(start_deg + sweep * i / steps)
            pt = (cx + rx * math.cos(ang), cy - ry * math.sin(ang))
            if prev is not None:
                self.thick_line(prev[0], prev[1], pt[0], pt[1], width, colour)
            prev = pt

    def bezier(self, p0, p1, p2, p3, width, colour):
        """Cubic Bezier stroke."""
        steps = 48
        prev = p0
        for i in range(1, steps + 1):
            t = i / steps
            u = 1.0 - t
            x = (u ** 3 * p0[0] + 3 * u * u * t * p1[0]
                 + 3 * u * t * t * p2[0] + t ** 3 * p3[0])
            y = (u ** 3 * p0[1] + 3 * u * u * t * p1[1]
                 + 3 * u * t * t * p2[1] + t ** 3 * p3[1])
            self.thick_line(prev[0], prev[1], x, y, width, colour)
            prev = (x, y)

    def blob(self, cx, cy, rx, ry, wobbles, colour):
        """An organic puddle shape: radius modulated by a few sine waves.
        wobbles is a list of (frequency, phase, amplitude) triples."""
        pts = []
        steps = 140
        for i in range(steps):
            ang = 2.0 * math.pi * i / steps
            scale = 1.0
            for freq, phase, amp in wobbles:
                scale += amp * math.sin(freq * ang + phase)
            pts.append((cx + rx * scale * math.cos(ang),
                        cy + ry * scale * math.sin(ang)))
        self.polygon(pts, colour)

    def downsampled(self):
        """Box-downsample by SS and return raw RGB bytes at final size."""
        out = bytearray(SIZE * SIZE * 3)
        src = self.px
        stride = self.w * 3
        for y in range(SIZE):
            row_a = (y * SS) * stride
            row_b = (y * SS + 1) * stride
            dst = y * SIZE * 3
            for x in range(SIZE):
                i = x * SS * 3
                j = dst + x * 3
                out[j] = (src[row_a + i] + src[row_a + i + 3]
                          + src[row_b + i] + src[row_b + i + 3] + 2) >> 2
                out[j + 1] = (src[row_a + i + 1] + src[row_a + i + 4]
                              + src[row_b + i + 1] + src[row_b + i + 4] + 2) >> 2
                out[j + 2] = (src[row_a + i + 2] + src[row_a + i + 5]
                              + src[row_b + i + 2] + src[row_b + i + 5] + 2) >> 2
        return bytes(out)


def write_png(path, raw_rgb, width, height):
    """Minimal deterministic PNG encoder (filter 0 rows, zlib level 9)."""
    def chunk(tag, data):
        body = tag + data
        return (struct.pack(">I", len(data)) + body
                + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF))

    scanlines = bytearray()
    row_bytes = width * 3
    for y in range(height):
        scanlines.append(0)
        scanlines += raw_rgb[y * row_bytes:(y + 1) * row_bytes]
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height,
                                        8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(scanlines), 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)
    os.chmod(path, 0o644)
    return len(png)


# ---------------------------------------------------------------- palette
WALL_TOP = rgb("#f7e3c3")
WALL_LOW = rgb("#f3cf9f")
WALL_DOT = rgb("#eec894")
TABLE_TOP = rgb("#b5763f")
TABLE_LOW = rgb("#8f5527")
TABLE_LINE = rgb("#7c471f")
TABLE_EDGE = rgb("#6e3d19")
SHADOW = rgb("#000000")
COFFEE = rgb("#4a2410")
COFFEE_DARK = rgb("#331606")
COFFEE_LITE = rgb("#7a451f")
CREAM_SWIRL = rgb("#c98d54")
CAT_FUR = rgb("#f59b3c")
CAT_DARK = rgb("#d97706")
CAT_STRIPE = rgb("#c2610a")
CAT_CREAM = rgb("#fff1dc")
CAT_PINK = rgb("#f6a5b8")
INK = rgb("#2b1a10")
WHITE = rgb("#ffffff")
MUG_RED = rgb("#d63a2f")
MUG_DARK = rgb("#a8231a")
MUG_LITE = rgb("#f0685a")
GOLD = rgb("#f7c948")
GOLD_DARK = rgb("#d99a16")
LEAF = rgb("#4d9b57")
LEAF_DARK = rgb("#35703e")
POT = rgb("#c96f4a")


def soft_shadow(c, cx, cy, rx, ry, strength=0.22):
    """Fake soft shadow: concentric ellipses fading into the table.
    We cannot alpha-blend cheaply per pixel here, so pre-mix with the
    approximate table colour underneath."""
    base = mix(TABLE_TOP, TABLE_LOW, 0.45)
    for i in range(6, 0, -1):
        t = i / 6.0
        colour = mix(base, SHADOW, strength * (1.15 - t))
        c.ellipse(cx, cy, rx * (0.72 + 0.28 * t), ry * (0.72 + 0.28 * t),
                  colour)


def draw_room(c):
    """Warm kitchen wall, a sunny window, a hanging plant, wooden table."""
    c.v_gradient(0, 0, SIZE, 700, WALL_TOP, WALL_LOW)
    # faint polka dots on the wallpaper, kept very subtle
    for row in range(6):
        for col in range(9):
            x = 60 + col * 118 + (55 if row % 2 else 0)
            y = 52 + row * 108
            c.circle(x, y, 9, WALL_DOT)

    # --- window, upper right: daylight the cat is innocently admiring
    wx, wy, ww, wh = 742, 64, 222, 300
    c.rect(wx - 14, wy - 14, ww + 28, wh + 28, rgb("#fff8ec"))
    c.v_gradient(wx, wy, ww, wh, rgb("#bfe6f5"), rgb("#e8f7fd"))
    c.circle(wx + 158, wy + 66, 34, rgb("#ffd93b"))          # sun
    c.circle(wx + 158, wy + 66, 46, rgb("#ffe98a"))          # (halo under)
    c.circle(wx + 158, wy + 66, 34, rgb("#ffd93b"))
    for bx, by, s in ((46, 66, 1.0), (84, 116, 0.75)):      # distant birds
        c.arc(wx + bx - 16 * s, wy + by, 16 * s, 10 * s, 15, 160, 4, INK)
        c.arc(wx + bx + 16 * s, wy + by, 16 * s, 10 * s, 20, 165, 4, INK)
    c.ellipse(wx + 58, wy + 288, 58, 30, rgb("#9fd08a"))    # hills
    c.ellipse(wx + 166, wy + 292, 56, 32, rgb("#7fb96e"))
    c.rect(wx + ww // 2 - 6, wy, 12, wh, rgb("#fff8ec"))    # mullions
    c.rect(wx, wy + wh // 2 - 6, ww, 12, rgb("#fff8ec"))
    c.rect(wx - 22, wy + wh + 12, ww + 44, 16, rgb("#fff8ec"))  # sill

    # --- hanging plant, upper left corner
    c.thick_line(96, 0, 96, 74, 5, rgb("#8a6b48"))
    c.polygon([(58, 74), (134, 74), (120, 132), (72, 132)], POT)
    c.rect(52, 64, 88, 18, rgb("#b85c38"))
    leaves = [(96, 40, -70), (66, 52, -115), (126, 52, -25),
              (48, 84, -150), (144, 84, -8), (80, 30, -95), (114, 32, -45)]
    for lx, ly, ang in leaves:
        c.ellipse(lx, ly, 30, 13, LEAF, math.radians(ang))
        c.ellipse(lx, ly, 20, 8, LEAF_DARK, math.radians(ang))

    # --- table: the scene of the crime
    c.v_gradient(0, 688, SIZE, SIZE - 688, TABLE_TOP, TABLE_LOW)
    c.rect(0, 688, SIZE, 10, rgb("#cf8a4e"))
    for i, y in enumerate((762, 838, 918)):
        c.rect(0, y, SIZE, 5, TABLE_LINE)
    for x, y, ln in ((90, 726, 210), (560, 726, 260), (240, 802, 300),
                     (760, 802, 190), (60, 882, 240), (620, 882, 300),
                     (330, 962, 280), (840, 962, 140)):
        c.thick_line(x, y, x + ln, y, 4, mix(TABLE_TOP, TABLE_LINE, 0.55))
    c.rect(0, 1006, SIZE, 18, TABLE_EDGE)


def draw_coffee_spill(c):
    """The evidence: a glossy puddle, a drip trail and guilty paw prints
    leading straight from the mug to the cat."""
    soft_shadow(c, 700, 856, 300, 62, 0.16)
    # main puddle, spreading from the mug mouth towards the viewer
    c.blob(706, 848, 252, 66,
           [(3, 0.4, 0.10), (5, 2.1, 0.07), (8, 4.0, 0.045)], COFFEE_DARK)
    c.blob(706, 842, 240, 60,
           [(3, 0.4, 0.10), (5, 2.1, 0.07), (8, 4.0, 0.045)], COFFEE)
    c.blob(668, 830, 150, 34,
           [(4, 1.2, 0.12), (7, 3.3, 0.06)], COFFEE_LITE)
    # cream swirl still lazily turning in the spill
    c.arc(640, 838, 74, 17, 195, 430, 9, CREAM_SWIRL)
    c.arc(640, 838, 42, 10, 30, 300, 7, CREAM_SWIRL)
    c.arc(812, 862, 52, 12, 160, 390, 7, CREAM_SWIRL)
    # glossy highlights
    c.ellipse(560, 822, 46, 8, rgb("#a06a3a"), math.radians(-6))
    c.ellipse(852, 834, 34, 6, rgb("#a06a3a"), math.radians(-6))
    c.circle(486, 856, 7, rgb("#a06a3a"))

    # drip trail arcing from the mug mouth down into the puddle
    for x, y, r in ((618, 768, 10), (592, 792, 8), (566, 818, 7),
                    (700, 752, 8), (736, 776, 6), (902, 796, 7),
                    (936, 824, 9), (452, 884, 8), (420, 862, 6)):
        c.circle(x, y, r, COFFEE)
        c.circle(x - r * 0.3, y - r * 0.3, r * 0.32, COFFEE_LITE)
    # splash crowns where big drops landed
    for x, y in ((520, 806), (884, 776)):
        for ang in (-70, -35, 0, 35, 70):
            rad = math.radians(ang - 90)
            c.thick_line(x, y, x + 20 * math.cos(rad), y + 20 * math.sin(rad),
                         6, COFFEE)
        c.circle(x, y, 9, COFFEE)

    # paw prints in coffee, marching from the puddle to the cat's feet
    prints = [(664, 946, -16), (588, 978, 12), (512, 950, -12)]
    for x, y, tilt in prints:
        a = math.radians(tilt)
        c.ellipse(x, y, 17, 13, COFFEE, a)
        for dx, dy in ((-19, -15), (-7, -21), (6, -21), (18, -14)):
            tx = x + dx * math.cos(a) - dy * math.sin(a)
            ty = y + dx * math.sin(a) + dy * math.cos(a)
            c.ellipse(tx, ty, 6.5, 8.5, COFFEE, a)


def draw_mug(c):
    """A red mug lying on its side, mouth towards the puddle, handle in
    the air, last of the coffee still pouring out."""
    soft_shadow(c, 778, 812, 190, 34, 0.25)

    # handle: a loop sticking up from the upper side of the body,
    # both ends planted on the cylinder wall
    c.arc(812, 642, 60, 56, -16, 196, 34, MUG_DARK)
    c.arc(812, 642, 60, 56, -16, 196, 24, MUG_RED)
    c.arc(812, 642, 60, 56, 62, 148, 9, MUG_LITE)

    # body: a slightly tapered cylinder, axis tilted a touch downhill
    body = [(650, 636), (886, 658), (886, 776), (650, 798)]
    c.polygon(body, MUG_RED)
    # shading: darker belly, bright shoulder highlight
    c.polygon([(650, 742), (886, 724), (886, 776), (650, 798)], MUG_DARK)
    c.polygon([(650, 636), (886, 658), (886, 686), (650, 668)], MUG_LITE)
    # cream band around the middle
    c.polygon([(742, 645), (786, 649), (786, 786), (742, 791)],
              rgb("#fff3e0"))
    # base (the round bottom now facing right)
    c.ellipse(886, 717, 30, 59, MUG_DARK)
    c.ellipse(890, 717, 24, 52, rgb("#c22e24"))
    c.ellipse(894, 717, 13, 34, rgb("#e8dcc8"))

    # mouth rim and the dark coffee still inside
    c.ellipse(650, 717, 38, 82, rgb("#fff3e0"))
    c.ellipse(648, 717, 30, 72, rgb("#e5d3b3"))
    c.ellipse(650, 726, 25, 62, COFFEE_DARK)
    c.ellipse(646, 700, 17, 38, COFFEE)
    c.ellipse(642, 676, 9, 18, COFFEE_LITE)

    # a fish emblem on the cream band, now sadly sideways
    c.ellipse(764, 732, 17, 38, MUG_RED)
    c.polygon([(764, 696), (746, 668), (782, 668)], MUG_RED)
    c.circle(758, 754, 4.5, WHITE)
    c.arc(764, 730, 10, 19, -50, 50, 4, WHITE)

    # cartoon outline around the body silhouette
    c.polyline([(650, 636), (886, 658)], 7, INK)
    c.polyline([(650, 798), (886, 776)], 7, INK)
    c.arc(650, 717, 38, 82, 88, 272, 7, INK)
    c.arc(886, 717, 30, 59, -88, 88, 7, INK)

    # the last stream of coffee pouring from the lower lip
    c.polygon([(626, 776), (660, 786), (664, 838), (636, 846),
               (620, 812)], COFFEE)
    c.polygon([(634, 784), (646, 788), (648, 834), (638, 838)], COFFEE_LITE)
    c.circle(640, 856, 11, COFFEE)
    c.circle(618, 830, 6, COFFEE)

    # steam: it was fresh, which somehow makes it worse
    steam = mix(WALL_LOW, WHITE, 0.75)
    for x, sway in ((606, -16), (656, 14)):
        c.bezier((x, 642), (x + sway, 598), (x - sway, 558),
                 (x + sway * 0.6, 510), 10, steam)

    # a teaspoon flung aside and two sugar cubes, casualties of the event
    c.thick_line(796, 962, 866, 934, 11, rgb("#c9ced6"))
    c.ellipse(884, 928, 27, 15, rgb("#dde2ea"), math.radians(-24))
    c.ellipse(884, 928, 18, 9, rgb("#aeb6c2"), math.radians(-24))
    for x, y, ang in ((944, 842, 18), (972, 876, -12)):
        a = math.radians(ang)
        pts = []
        for dx, dy in ((-19, -15), (19, -15), (19, 15), (-19, 15)):
            pts.append((x + dx * math.cos(a) - dy * math.sin(a),
                        y + dx * math.sin(a) + dy * math.cos(a)))
        c.polygon(pts, WHITE)
        c.polyline(pts + [pts[0]], 4, rgb("#d8cfc0"))


def draw_cat(c):
    """One extremely innocent orange tabby, sitting up straight, one paw
    raised in surrender, eyes fixed firmly on anything but the mug."""
    soft_shadow(c, 332, 928, 216, 40, 0.25)

    # haunches and pear-shaped sitting body
    c.ellipse(196, 806, 96, 128, CAT_FUR, math.radians(14))
    c.ellipse(468, 806, 96, 128, CAT_FUR, math.radians(-14))
    c.ellipse(332, 726, 176, 198, CAT_FUR)
    c.ellipse(332, 760, 118, 150, CAT_CREAM)          # cream chest/belly
    # body side stripes
    for sx, sy, ang in ((176, 668, 24), (168, 724, 12),
                        (488, 668, -24), (496, 724, -12)):
        c.ellipse(sx, sy, 34, 11, CAT_STRIPE, math.radians(ang))

    # hind feet poking out at the base, toes up
    for fx in (196, 468):
        c.ellipse(fx, 916, 66, 34, CAT_FUR)
        for toe in (-34, 0, 34):
            c.thick_line(fx + toe, 894, fx + toe, 912, 5, CAT_STRIPE)

    # tail sweeping around the front of the haunches, in full view,
    # tip resting innocently nowhere near the coffee
    tail = ((516, 862), (624, 928), (516, 990), (378, 976))
    c.bezier(*tail, 56, CAT_DARK)
    c.bezier(*tail, 46, CAT_FUR)
    for t in (0.38, 0.56, 0.74, 0.9):
        # stripes across the tail, sampled along the same curve
        u = 1.0 - t
        x = (u ** 3 * tail[0][0] + 3 * u * u * t * tail[1][0]
             + 3 * u * t * t * tail[2][0] + t ** 3 * tail[3][0])
        y = (u ** 3 * tail[0][1] + 3 * u * u * t * tail[1][1]
             + 3 * u * t * t * tail[2][1] + t ** 3 * tail[3][1])
        c.thick_line(x - 4, y - 21, x + 6, y + 21, 13, CAT_STRIPE)
    # ...and a suspicious coffee droplet falling from the tail tip
    c.ellipse(364, 992, 6, 8, COFFEE)
    c.circle(362, 989, 2.2, COFFEE_LITE)

    # left front leg planted primly; right paw raised: "wasn't me"
    c.thick_line(272, 742, 262, 884, 62, CAT_FUR)
    c.ellipse(262, 902, 42, 26, CAT_CREAM)
    for toe in (-18, 0, 18):
        c.thick_line(262 + toe, 886, 262 + toe, 902, 5, CAT_STRIPE)
    c.bezier((448, 676), (528, 640), (548, 576), (540, 516), 58, CAT_FUR)
    # raised paw, pad to the audience, beans and all
    c.ellipse(540, 482, 47, 54, CAT_FUR, math.radians(-8))
    c.ellipse(540, 500, 24, 19, CAT_PINK, math.radians(-8))
    for bx, by in ((505, 462), (528, 448), (553, 448), (574, 464)):
        c.ellipse(bx, by, 10, 13, CAT_PINK)
    # a coffee smudge on the raised paw. Pure coincidence, obviously.
    c.blob(562, 516, 17, 11, [(3, 1.0, 0.25), (5, 2.0, 0.18)], COFFEE)
    c.ellipse(578, 546, 6, 9, COFFEE)

    # ears, alert and virtuous
    for ex, flip in ((206, 1), (458, -1)):
        c.polygon([(ex - 62 * flip, 368), (ex + 6 * flip, 196),
                   (ex + 84 * flip, 322)], CAT_FUR)
        c.polygon([(ex - 34 * flip, 344), (ex + 4 * flip, 238),
                   (ex + 52 * flip, 318)], CAT_PINK)
        c.polyline([(ex - 62 * flip, 368), (ex + 6 * flip, 196),
                    (ex + 84 * flip, 322)], 7, INK)

    # the big round head
    c.circle(332, 438, 172, CAT_FUR)
    c.arc(332, 438, 172, 172, 118, 422, 7, INK)
    # forehead tabby stripes
    for dx, ln in ((-58, 44), (-20, 56), (20, 56), (58, 44)):
        c.thick_line(332 + dx, 282, 332 + dx * 0.82, 282 + ln, 13,
                     CAT_STRIPE)
    # cheek stripes
    for sx, sy, ang in ((182, 486, 18), (190, 530, 8),
                        (482, 486, -18), (474, 530, -8)):
        c.ellipse(sx, sy, 30, 9, CAT_STRIPE, math.radians(ang))

    # cream muzzle
    c.ellipse(332, 540, 96, 62, CAT_CREAM)
    c.ellipse(288, 528, 52, 42, CAT_CREAM)
    c.ellipse(376, 528, 52, 42, CAT_CREAM)

    # enormous eyes, pupils slid up and away from the crime scene
    for ex in (262, 402):
        c.ellipse(ex, 442, 52, 62, WHITE)
        c.arc(ex, 442, 52, 62, 0, 360, 6, INK)
        c.ellipse(ex - 22, 414, 25, 31, rgb("#3d7a44"))   # green iris
        c.ellipse(ex - 24, 412, 12, 19, INK)              # pupil
        c.circle(ex - 31, 400, 8, WHITE)                   # sparkle
        c.circle(ex - 14, 428, 4, WHITE)
    # brows raised to maximum innocence
    c.arc(262, 384, 46, 30, 28, 152, 9, CAT_STRIPE)
    c.arc(402, 384, 46, 30, 28, 152, 9, CAT_STRIPE)
    # eyelashes, because she dressed up for this denial
    for ex, flip in ((262, 1), (402, -1)):
        for k in range(3):
            x0 = ex - flip * (40 + k * 6)
            c.thick_line(x0, 402 - k * 12, x0 - flip * 18, 388 - k * 13,
                         6, INK)

    # tiny pink nose and a small whistling 'o' of a mouth
    c.polygon([(314, 512), (350, 512), (332, 534)], rgb("#e56b8c"))
    c.polyline([(314, 512), (350, 512), (332, 534), (314, 512)], 4, INK)
    c.thick_line(332, 534, 332, 548, 5, INK)
    c.ellipse(356, 566, 15, 18, rgb("#7c2d3e"))       # whistling mouth
    c.ellipse(356, 572, 9, 9, rgb("#c25b74"))
    c.arc(356, 566, 15, 18, 0, 360, 5, INK)
    # musical notes: definitely just whistling, nothing to see here
    for nx, ny, s in ((118, 566, 1.0), (76, 512, 0.8)):
        c.ellipse(nx, ny, 13 * s, 10 * s, INK, math.radians(-18))
        c.thick_line(nx + 11 * s, ny - 2, nx + 11 * s, ny - 46 * s, 6, INK)
        c.polygon([(nx + 11 * s, ny - 46 * s), (nx + 34 * s, ny - 36 * s),
                   (nx + 11 * s, ny - 26 * s)], INK)

    # blush and whiskers
    c.ellipse(206, 548, 30, 16, rgb("#f9b8a0"), math.radians(-8))
    c.ellipse(458, 548, 30, 16, rgb("#f9b8a0"), math.radians(8))
    for flip in (1, -1):
        for dy, lift in ((-16, -26), (2, -4), (20, 20)):
            c.bezier((332 + flip * 74, 532 + dy),
                     (332 + flip * 150, 526 + dy + lift * 0.4),
                     (332 + flip * 205, 522 + dy + lift),
                     (332 + flip * 248, 518 + dy + lift * 1.25),
                     4, rgb("#fff8ec"))

    # a halo, worn at a slightly guilty tilt
    halo_pts = []
    for i in range(73):
        ang = 2.0 * math.pi * i / 72
        x = 332 + 104 * math.cos(ang)
        y = 222 + 27 * math.sin(ang) + 14 * math.cos(ang)
        halo_pts.append((x, y))
    c.polyline(halo_pts, 17, GOLD_DARK)
    c.polyline(halo_pts, 11, GOLD)
    c.arc(300, 208, 70, 18, 40, 130, 6, rgb("#ffe9a3"))
    # one small sweat drop, betraying the whole performance
    c.polygon([(138, 330), (156, 368), (120, 368)], rgb("#7cc7e8"))
    c.ellipse(138, 372, 18, 16, rgb("#7cc7e8"))
    c.ellipse(131, 366, 6, 8, rgb("#cdeefb"))

    # sparkles around the halo, laid on thick
    for sx, sy, s in ((196, 196, 1.0), (474, 176, 0.8), (430, 246, 0.65)):
        c.polygon([(sx, sy - 22 * s), (sx + 6 * s, sy - 6 * s),
                   (sx + 22 * s, sy), (sx + 6 * s, sy + 6 * s),
                   (sx, sy + 22 * s), (sx - 6 * s, sy + 6 * s),
                   (sx - 22 * s, sy), (sx - 6 * s, sy - 6 * s)], GOLD)


# ------------------------------------------------- hand-drawn stroke font
# Each glyph is a list of strokes; a stroke is a list of (x, y) points in a
# unit box, y growing downwards. Only the letters this picture needs.
GLYPHS = {
    "W": [[(0.0, 0.0), (0.22, 1.0), (0.5, 0.32), (0.78, 1.0), (1.0, 0.0)]],
    "H": [[(0.05, 0.0), (0.05, 1.0)], [(0.95, 0.0), (0.95, 1.0)],
          [(0.05, 0.5), (0.95, 0.5)]],
    "O": [[(0.5, 0.0), (0.88, 0.12), (1.0, 0.5), (0.88, 0.88),
           (0.5, 1.0), (0.12, 0.88), (0.0, 0.5), (0.12, 0.12), (0.5, 0.0)]],
    "M": [[(0.0, 1.0), (0.0, 0.0), (0.5, 0.62), (1.0, 0.0), (1.0, 1.0)]],
    "E": [[(0.92, 0.0), (0.08, 0.0), (0.08, 1.0), (0.92, 1.0)],
          [(0.08, 0.5), (0.78, 0.5)]],
    ",": [[(0.55, 0.82), (0.38, 1.12)]],
    "?": [[(0.18, 0.22), (0.42, 0.02), (0.76, 0.08), (0.88, 0.34),
           (0.62, 0.56), (0.5, 0.72)]],
    " ": [],
}


def draw_text(c, text, cx, cy, height, colour, width=11):
    """Centre stroke-font text at (cx, cy)."""
    advance = height * 0.78
    total = advance * len(text) - height * 0.24
    x = cx - total / 2.0
    for ch in text:
        for stroke in GLYPHS[ch]:
            pts = [(x + px * height * 0.62, cy - height / 2.0 + py * height)
                   for px, py in stroke]
            c.polyline(pts, width, colour)
            if ch == "?":
                c.circle(x + 0.5 * height * 0.62, cy + height * 0.46,
                         width * 0.62, colour)
        x += advance


def draw_speech_bubble(c):
    """The entire defence, in two words."""
    # tail first so the bubble body overlaps its base
    c.polygon([(428, 196), (486, 178), (398, 300)], WHITE)
    c.polyline([(428, 196), (398, 300)], 7, INK)
    c.polyline([(486, 178), (414, 272)], 7, INK)
    c.ellipse(520, 122, 208, 80, WHITE)
    c.arc(520, 122, 208, 80, 0, 360, 7, INK)
    draw_text(c, "WHO, ME?", 520, 124, 60, INK, width=11)


def paint():
    canvas = Canvas(W, H, WALL_TOP)
    draw_room(canvas)
    draw_coffee_spill(canvas)
    draw_mug(canvas)
    draw_cat(canvas)
    draw_speech_bubble(canvas)
    return canvas


def main():
    out_dir = "/output"
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "entry.png")
    size = write_png(out_path, paint().downsampled(), SIZE, SIZE)
    print(f"wrote {out_path}: {SIZE}x{SIZE}, {size} bytes")


if __name__ == "__main__":
    main()
