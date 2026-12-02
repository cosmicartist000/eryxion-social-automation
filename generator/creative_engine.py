"""Eryxion creative engine.

Pure-Pillow, deterministic, no AI image API. Every creative gets:
  * bundled Poppins fonts (same look on every machine / GitHub runner)
  * the real logo with its black box removed
  * a big headline with a gold highlight on the key words
  * a crisp vector illustration chosen by service category
  * a CTA footer
Three layouts rotate so the feed does not look repetitive.
"""
import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageChops

ROOT = Path(__file__).resolve().parents[1]
FONT_DIR = ROOT / "brand/fonts"
LOGO_PATH = ROOT / "brand/logo.png"

W, H = 1080, 1350
M = 72  # side margin
ART_W, ART_H = 936, 520

GOLD = (212, 175, 55)
GOLD_LT = (244, 214, 120)
GOLD_DK = (140, 108, 28)
IVORY = (247, 244, 236)
MUTED = (178, 172, 156)
BG = (8, 8, 8)
PANEL = (22, 21, 17)


# ----------------------------------------------------------------- fonts
def F(kind, size):
    name = {"bold": "Poppins-Bold.ttf", "medium": "Poppins-Medium.ttf", "reg": "Poppins-Regular.ttf"}[kind]
    return ImageFont.truetype(str(FONT_DIR / name), size)


def tw(draw, text, font):
    return draw.textlength(text, font=font)


def draw_tracked(draw, xy, text, font, fill, tracking=3, anchor="l"):
    total = sum(tw(draw, c, font) + tracking for c in text) - tracking
    x, y = xy
    if anchor == "r":
        x -= total
    elif anchor == "m":
        x -= total / 2
    for c in text:
        draw.text((x, y), c, font=font, fill=fill)
        x += tw(draw, c, font) + tracking
    return total


# ------------------------------------------------------------------ logo
def logo_rgba(height):
    """Logo with the black square removed (luminance -> alpha), cropped tight."""
    im = Image.open(LOGO_PATH).convert("RGB")
    lum = im.convert("L").point(lambda v: 0 if v < 18 else min(255, int((v - 18) * 1.6)))
    rgba = im.convert("RGBA")
    rgba.putalpha(lum)
    bbox = lum.getbbox()
    if bbox:
        rgba = rgba.crop(bbox)
    ratio = height / rgba.height
    return rgba.resize((max(1, int(rgba.width * ratio)), height), Image.Resampling.LANCZOS)


# ------------------------------------------------------------ background
def background(variant=0):
    top, bot = (22, 19, 12), (6, 6, 6)
    grad = Image.linear_gradient("L").resize((W, H))
    a = Image.new("RGB", (W, H), top)
    b = Image.new("RGB", (W, H), bot)
    im = Image.composite(b, a, grad).convert("RGBA")

    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    if variant == 0:
        g.ellipse((560, -160, 1300, 560), fill=(212, 175, 55, 52))
        g.ellipse((-380, 820, 460, 1560), fill=(150, 110, 25, 30))
    elif variant == 1:
        g.ellipse((-300, -200, 520, 520), fill=(212, 175, 55, 46))
        g.ellipse((600, 900, 1400, 1600), fill=(150, 110, 25, 34))
    else:
        g.ellipse((190, -260, 890, 380), fill=(212, 175, 55, 50))
        g.ellipse((-250, 1000, 450, 1600), fill=(150, 110, 25, 26))
        g.ellipse((660, 1000, 1330, 1600), fill=(150, 110, 25, 26))
    glow = glow.filter(ImageFilter.GaussianBlur(120))
    im = Image.alpha_composite(im, glow)

    # subtle dot grid that fades towards the centre
    dots = Image.new("L", (W, H), 0)
    dd = ImageDraw.Draw(dots)
    for y in range(36, H, 44):
        for x in range(36, W, 44):
            dd.ellipse((x - 1.5, y - 1.5, x + 1.5, y + 1.5), fill=60)
    fade = Image.radial_gradient("L").resize((W, H))  # black centre -> white edge
    dots = ImageChops.multiply(dots, fade)
    layer = Image.new("RGBA", (W, H), GOLD + (0,))
    layer.putalpha(dots)
    return Image.alpha_composite(im, layer)


class Layer:
    """Draw with real alpha blending (PIL overwrites pixels when drawing alpha straight onto RGBA)."""

    def __init__(self, im):
        self.im = im
        self.layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.layer)

    def done(self):
        self.im.alpha_composite(self.layer)


# ------------------------------------------------------------ headline
def parse_words(headline, highlight=None):
    words = headline.strip().upper().split()
    hl_set = set()
    if highlight:
        hl = highlight.upper().split()
        n = len(hl)
        for i in range(len(words) - n + 1):
            if [w.strip(".,!?") for w in words[i:i + n]] == [h.strip(".,!?") for h in hl]:
                hl_set.update(range(i, i + n))
                break
    if not hl_set:
        n = 2 if len(words) >= 5 else 1
        hl_set = set(range(len(words) - n, len(words)))
    return [(w, i in hl_set) for i, w in enumerate(words)]


def wrap(draw, words, font, max_w):
    space = tw(draw, " ", font)
    lines, cur, cur_w = [], [], 0
    for w, hl in words:
        ww = tw(draw, w, font)
        add = ww if not cur else ww + space
        if cur and cur_w + add > max_w:
            lines.append(cur)
            cur, cur_w = [(w, hl)], ww
        else:
            cur.append((w, hl))
            cur_w += add
    if cur:
        lines.append(cur)
    return lines


def draw_headline(im, words, x, y, max_w, max_h, max_size=104, min_size=58, align="l", lh=1.12):
    d = ImageDraw.Draw(im)
    chosen = None
    for size in range(max_size, min_size - 1, -2):
        f = F("bold", size)
        lines = wrap(d, words, f, max_w)
        widest = max(sum(tw(d, w, f) for w, _ in ln) + tw(d, " ", f) * (len(ln) - 1) for ln in lines)
        if widest <= max_w and len(lines) * size * lh <= max_h:
            chosen = (f, size, lines)
            break
    if not chosen:
        f = F("bold", min_size)
        chosen = (f, min_size, wrap(d, words, f, max_w))
    f, size, lines = chosen
    space = tw(d, " ", f)
    cy = y
    for ln in lines:
        line_w = sum(tw(d, w, f) for w, _ in ln) + space * (len(ln) - 1)
        cx = x if align == "l" else x + (max_w - line_w) / 2
        for w, hl in ln:
            d.text((cx, cy), w, font=f, fill=GOLD if hl else IVORY)
            cx += tw(d, w, f) + space
        cy += size * lh
    return cy


def draw_sub(im, text, x, y, max_w, align="l", size=34):
    d = ImageDraw.Draw(im)
    f = F("reg", size)
    words = [(w, False) for w in text.split()]
    cy = y
    for ln in wrap(d, words, f, max_w)[:2]:
        s = " ".join(w for w, _ in ln)
        cx = x if align == "l" else x + (max_w - tw(d, s, f)) / 2
        d.text((cx, cy), s, font=f, fill=MUTED)
        cy += size * 1.45
    return cy


# ------------------------------------------------------- shared furniture
def draw_header(im, category, center=False):
    lg = logo_rgba(92)
    if center:
        im.alpha_composite(lg, ((W - lg.width) // 2, 52))
        return
    im.alpha_composite(lg, (M, 58))
    L = Layer(im)
    d = L.d
    f = F("medium", 19)
    label = category.upper()
    w = sum(tw(d, c, f) + 3 for c in label) - 3 + 44
    x2, y1 = W - M, 74
    d.rounded_rectangle((x2 - w, y1, x2, y1 + 46), radius=23, fill=(212, 175, 55, 22), outline=(212, 175, 55, 150), width=2)
    draw_tracked(d, (x2 - w + 22, y1 + 9), label, f, GOLD, tracking=3)
    L.done()


def draw_footer(im, website):
    L = Layer(im)
    d = L.d
    y = 1226
    d.line((M, y, W - M, y), fill=(212, 175, 55, 95), width=2)
    site = website.replace("https://", "").replace("http://", "").rstrip("/")
    d.text((M, y + 34), site, font=F("bold", 32), fill=GOLD)
    d.text((M, y + 78), "ERYXION  ·  A DIGITAL EMPIRE", font=F("medium", 14), fill=(150, 144, 128))
    # CTA pill
    cx2, cy1 = W - M, y + 30
    label = "LET'S TALK"
    f = F("bold", 24)
    pw = tw(d, label, f) + 110
    d.rounded_rectangle((cx2 - pw, cy1, cx2, cy1 + 62), radius=31, fill=GOLD)
    d.text((cx2 - pw + 32, cy1 + 15), label, font=f, fill=(10, 10, 10))
    ax = cx2 - 46
    ay = cy1 + 31
    d.line((ax, ay, ax + 24, ay), fill=(10, 10, 10), width=4)
    d.line((ax + 15, ay - 9, ax + 25, ay), fill=(10, 10, 10), width=4)
    d.line((ax + 15, ay + 9, ax + 25, ay), fill=(10, 10, 10), width=4)
    L.done()


def frame_art(im, art, x, y, glow=True, frame=True):
    """Place illustration on a glass panel with soft gold glow behind."""
    if glow:
        g = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(g).ellipse((x + 120, y + 60, x + art.width - 120, y + art.height - 40), fill=(212, 175, 55, 60))
        im.alpha_composite(g.filter(ImageFilter.GaussianBlur(70)))
    if frame:
        L = Layer(im)
        L.d.rounded_rectangle((x - 18, y - 18, x + art.width + 18, y + art.height + 18), radius=34,
                              fill=(255, 255, 255, 7), outline=(212, 175, 55, 80), width=2)
        L.done()
    im.alpha_composite(art, (x, y))


# ---------------------------------------------------------- art toolkit
class Art:
    """1x coordinates, drawn at 2x and downsampled for smooth edges."""

    def __init__(self, w=ART_W, h=ART_H, k=2):
        self.w, self.h, self.k = w, h, k
        self.im = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.im, "RGBA")

    def s(self, v):
        if isinstance(v, (list, tuple)):
            return [self.s(c) if isinstance(c, (list, tuple)) else c * self.k for c in v] if v and isinstance(v[0], (list, tuple)) else [c * self.k for c in v]
        return v * self.k

    def rr(self, box, r, fill=None, outline=None, width=1):
        self.d.rounded_rectangle(self.s(box), radius=r * self.k, fill=fill, outline=outline, width=max(1, int(width * self.k)))

    def ell(self, box, fill=None, outline=None, width=1):
        self.d.ellipse(self.s(box), fill=fill, outline=outline, width=max(1, int(width * self.k)))

    def line(self, pts, fill, width=2):
        self.d.line([tuple(p) for p in self.s(pts)], fill=fill, width=int(width * self.k), joint="curve")

    def poly(self, pts, fill=None, outline=None):
        self.d.polygon([(x * self.k, y * self.k) for x, y in pts], fill=fill, outline=outline)

    def text(self, xy, text, kind="medium", size=20, fill=IVORY, anchor="l", tracking=0):
        f = F(kind, size * self.k)
        x, y = xy[0] * self.k, xy[1] * self.k
        if tracking:
            draw_tracked(self.d, (x, y), text, f, fill, tracking * self.k, anchor)
            return
        wd = tw(self.d, text, f)
        if anchor == "m":
            x -= wd / 2
        elif anchor == "r":
            x -= wd
        self.d.text((x, y), text, font=f, fill=fill)

    def grad_rr(self, box, r, c1, c2, vertical=True):
        x1, y1, x2, y2 = [int(v * self.k) for v in box]
        w, h = x2 - x1, y2 - y1
        g = Image.linear_gradient("L")
        g = g.resize((w, h)) if vertical else g.rotate(90).resize((w, h))
        top = Image.new("RGBA", (w, h), c1)
        bot = Image.new("RGBA", (w, h), c2)
        blk = Image.composite(bot, top, g)
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=int(r * self.k), fill=255)
        self.im.paste(blk, (x1, y1), mask)

    def glass(self, box, r=18, strong=False):
        self.rr(box, r, fill=(30, 28, 22, 235), outline=(212, 175, 55, 120 if strong else 70), width=1.6)

    def check(self, cx, cy, size, color=GOLD, width=3.5):
        self.line([(cx - size * .5, cy), (cx - size * .12, cy + size * .4), (cx + size * .55, cy - size * .4)], color, width)

    def arrow(self, x1, y1, x2, y2, color=GOLD, width=3, head=9):
        self.line([(x1, y1), (x2, y2)], color, width)
        ang = math.atan2(y2 - y1, x2 - x1)
        for da in (2.6, -2.6):
            self.line([(x2, y2), (x2 + head * math.cos(ang + da), y2 + head * math.sin(ang + da))], color, width)

    def out(self):
        return self.im.resize((self.w, self.h), Image.Resampling.LANCZOS)


# ----------------------------------------------------------- illustrations
def art_funnel():
    a = Art()
    cx = ART_W / 2
    layers = [("VISIBILITY", 740, 520, 40), ("ENQUIRIES", 500, 330, 168), ("CUSTOMERS", 310, 190, 296)]
    import random
    rnd = random.Random(7)
    for _ in range(22):
        x = cx + rnd.uniform(-330, 330)
        y = rnd.uniform(0, 26)
        r = rnd.uniform(3, 8)
        a.ell((x - r, y - r, x + r, y + r), fill=GOLD + (int(rnd.uniform(90, 220)),))
    shades = [((60, 50, 22, 255), (40, 34, 16, 255)), ((130, 104, 30, 255), (90, 72, 22, 255)), ((236, 196, 70, 255), (196, 158, 44, 255))]
    for i, (label, wt, wb, top) in enumerate(layers):
        y1, y2 = top, top + 116
        a.poly([(cx - wt / 2, y1), (cx + wt / 2, y1), (cx + wb / 2, y2), (cx - wb / 2, y2)], fill=shades[i][0])
        a.poly([(cx - wt / 2, y1), (cx + wt / 2, y1), (cx + wt / 2 - 6, y1 + 5), (cx - wt / 2 + 6, y1 + 5)], fill=(255, 235, 160, 90))
        col = IVORY if i < 2 else (12, 12, 12)
        a.text((cx, y1 + 38), label, "bold", 30, col, "m", tracking=5)
    # result badge
    a.ell((cx - 44, 424, cx + 44, 512), fill=GOLD, outline=GOLD_LT, width=3)
    a.check(cx, 468, 34, (10, 10, 10), 6)
    a.line([(cx, 412), (cx, 424)], GOLD, 3)
    return a.out()


def art_target():
    a = Art()
    cx, cy = 468, 262
    for r, al in ((236, 28), (178, 50), (120, 80), (62, 140)):
        a.ell((cx - r, cy - r, cx + r, cy + r), fill=GOLD + (al,), outline=GOLD + (190,), width=2)
    a.ell((cx - 24, cy - 24, cx + 24, cy + 24), fill=GOLD, outline=GOLD_LT, width=2)
    # arrow in the bullseye
    a.line([(cx, cy), (cx + 170, cy - 170)], IVORY, 5)
    a.poly([(cx + 170, cy - 170), (cx + 200, cy - 194), (cx + 190, cy - 160)], fill=GOLD_LT)
    a.poly([(cx + 170, cy - 170), (cx + 194, cy - 200), (cx + 160, cy - 190)], fill=GOLD_LT)
    # audience dots
    import random
    rnd = random.Random(3)
    for i in range(10):
        ang = rnd.uniform(0, math.tau)
        rad = rnd.uniform(100, 215)
        x, y = cx + rad * math.cos(ang), cy + rad * math.sin(ang)
        a.ell((x - 7, y - 7, x + 7, y + 7), fill=IVORY + (220,))
    chips = [("AUDIENCE", 8, 34), ("OBJECTIVE", 740, 34), ("CREATIVE", 8, 428), ("BUDGET", 760, 428)]
    for label, x, y in chips:
        a.glass((x, y, x + 168, y + 56), 28, strong=True)
        a.ell((x + 16, y + 21, x + 30, y + 35), fill=GOLD)
        a.text((x + 40, y + 15), label, "bold", 17, IVORY, tracking=2)
    return a.out()


def art_workflow():
    a = Art()
    cy = ART_H / 2
    left = [("NEW LEAD", 70), ("FORM FILL", 222), ("MESSAGE", 374)]
    right = [("CRM UPDATED", 70), ("AUTO REPLY", 222), ("REPORT SENT", 374)]
    # centre node
    cx = ART_W / 2
    for r, al in ((120, 22), (92, 40)):
        a.ell((cx - r, cy - r, cx + r, cy + r), fill=GOLD + (al,))
    a.ell((cx - 66, cy - 66, cx + 66, cy + 66), fill=GOLD, outline=GOLD_LT, width=3)
    a.poly([(cx + 8, cy - 42), (cx - 26, cy + 6), (cx - 2, cy + 6), (cx - 10, cy + 42), (cx + 26, cy - 8), (cx + 2, cy - 8)], fill=(12, 12, 12))
    a.text((cx, cy + 82), "AUTOMATION", "bold", 18, GOLD, "m", tracking=4)
    for label, y in left:
        a.glass((20, y, 250, y + 78), 20)
        a.ell((40, y + 25, 68, y + 53), fill=GOLD + (60,), outline=GOLD, width=2)
        a.text((84, y + 24), label, "bold", 19, IVORY, tracking=1)
        a.line([(250, y + 39), (cx - 70, cy)], GOLD + (150,), 2.5)
        a.ell((246, y + 35, 254, y + 43), fill=GOLD)
    for label, y in right:
        x1 = ART_W - 250
        a.glass((x1, y, ART_W - 20, y + 78), 20)
        a.ell((x1 + 20, y + 25, x1 + 48, y + 53), fill=GOLD)
        a.check(x1 + 34, y + 38, 14, (10, 10, 10), 3)
        a.text((x1 + 64, y + 24), label, "bold", 19, IVORY, tracking=1)
        a.line([(cx + 70, cy), (x1, y + 39)], GOLD + (150,), 2.5)
        a.ell((x1 - 4, y + 35, x1 + 4, y + 43), fill=GOLD)
    return a.out()


def art_browser():
    a = Art()
    bx1, by1, bx2, by2 = 20, 20, 700, 500
    a.rr((bx1, by1, bx2, by2), 24, fill=(244, 241, 232, 255), outline=(212, 175, 55, 255), width=3)
    a.grad_rr((bx1 + 3, by1 + 3, bx2 - 3, by1 + 52), 20, (30, 30, 30, 255), (30, 30, 30, 255))
    a.rr((bx1 + 3, by1 + 28, bx2 - 3, by1 + 52), 0, fill=(30, 30, 30, 255))
    for i, c in enumerate(((220, 100, 90), (230, 185, 70), (110, 170, 125))):
        a.ell((bx1 + 22 + i * 24, by1 + 18, bx1 + 34 + i * 24, by1 + 30), fill=c + (255,))
    a.rr((bx1 + 120, by1 + 14, bx2 - 30, by1 + 38), 12, fill=(70, 70, 70, 255))
    a.text((bx1 + 138, by1 + 15), "eryxion.in", "medium", 15, (200, 200, 200))
    # nav
    a.rr((bx1 + 30, by1 + 76, bx1 + 110, by1 + 90), 7, fill=(30, 30, 30, 255))
    for i in range(4):
        a.rr((bx2 - 290 + i * 66, by1 + 78, bx2 - 244 + i * 66, by1 + 88), 5, fill=(150, 150, 150, 255))
    # hero
    a.grad_rr((bx1 + 20, by1 + 112, bx2 - 20, by1 + 280), 16, (22, 21, 17, 255), (46, 40, 22, 255))
    a.rr((bx1 + 52, by1 + 142, bx1 + 360, by1 + 166), 10, fill=IVORY + (255,))
    a.rr((bx1 + 52, by1 + 178, bx1 + 300, by1 + 198), 10, fill=GOLD + (255,))
    a.rr((bx1 + 52, by1 + 214, bx1 + 260, by1 + 226), 6, fill=(150, 144, 128, 255))
    a.rr((bx1 + 52, by1 + 238, bx1 + 170, by1 + 266), 14, fill=GOLD + (255,))
    a.ell((bx2 - 210, by1 + 138, bx2 - 70, by1 + 258), fill=GOLD + (90,), outline=GOLD, width=3)
    a.ell((bx2 - 170, by1 + 178, bx2 - 110, by1 + 238), fill=GOLD + (255,))
    # cards
    cw = (bx2 - bx1 - 40 - 32) / 3
    for i in range(3):
        x = bx1 + 20 + i * (cw + 16)
        a.rr((x, by1 + 300, x + cw, by1 + 430), 14, fill=(255, 255, 255, 255), outline=(224, 218, 200, 255), width=2)
        a.ell((x + 16, by1 + 316, x + 44, by1 + 344), fill=GOLD + (255,))
        a.rr((x + 16, by1 + 360, x + cw - 16, by1 + 372), 6, fill=(60, 60, 60, 255))
        a.rr((x + 16, by1 + 384, x + cw - 40, by1 + 394), 5, fill=(170, 166, 154, 255))
    # phone
    px1, py1, px2, py2 = 690, 70, 900, 500
    a.rr((px1, py1, px2, py2), 36, fill=(14, 14, 14, 255), outline=GOLD + (255,), width=3.5)
    a.rr((px1 + 12, py1 + 14, px2 - 12, py2 - 14), 26, fill=(244, 241, 232, 255))
    a.rr((px1 + 76, py1 + 22, px2 - 76, py1 + 32), 5, fill=(14, 14, 14, 255))
    a.grad_rr((px1 + 26, py1 + 52, px2 - 26, py1 + 180), 14, (22, 21, 17, 255), (46, 40, 22, 255))
    a.rr((px1 + 42, py1 + 76, px2 - 70, py1 + 94), 8, fill=IVORY + (255,))
    a.rr((px1 + 42, py1 + 104, px2 - 100, py1 + 118), 7, fill=GOLD + (255,))
    a.rr((px1 + 42, py1 + 140, px1 + 120, py1 + 164), 12, fill=GOLD + (255,))
    for i in range(3):
        y = py1 + 200 + i * 62
        a.rr((px1 + 26, y, px2 - 26, y + 50), 12, fill=(255, 255, 255, 255), outline=(224, 218, 200, 255), width=2)
        a.ell((px1 + 38, y + 12, px1 + 64, y + 38), fill=GOLD + (255,))
        a.rr((px1 + 78, y + 17, px2 - 44, y + 29), 6, fill=(120, 120, 120, 255))
    # chip
    a.glass((608, 16, 916, 74), 29, strong=True)
    a.ell((626, 31, 656, 61), fill=GOLD)
    a.check(641, 46, 14, (10, 10, 10), 3)
    a.text((668, 30), "MOBILE-FRIENDLY", "bold", 17, IVORY, tracking=2)
    return a.out()


def art_brand():
    a = Art()
    # big logo tile
    a.rr((20, 20, 470, 500), 34, fill=(10, 10, 10, 255), outline=GOLD + (255,), width=3)
    a.ell((95, 50, 395, 350), fill=GOLD + (30,))
    lg = logo_rgba(360 * 2)
    a.im.alpha_composite(lg, (int((245 - lg.width / 4) * 2), 70 * 2))
    # type card
    a.glass((500, 20, 916, 200), 28, strong=True)
    a.text((530, 36), "Aa", "bold", 96, GOLD)
    a.text((700, 62), "Typography", "bold", 26, IVORY)
    a.text((700, 104), "Bold · Medium · Regular", "reg", 16, MUTED)
    a.rr((700, 144, 880, 152), 4, fill=GOLD + (200,))
    # swatches
    a.glass((500, 224, 916, 372), 28)
    sw = [(GOLD, "GOLD"), ((8, 8, 8), "BLACK"), (IVORY, "IVORY"), ((34, 32, 26), "CHARCOAL")]
    for i, (c, n) in enumerate(sw):
        x = 526 + i * 96
        a.ell((x, 252, x + 72, 324), fill=c + (255,), outline=GOLD + (160,), width=2)
        a.text((x + 36, 336), n, "medium", 11, MUTED, "m", tracking=1)
    # tags
    a.rr((500, 396, 700, 452), 28, fill=GOLD + (255,))
    a.text((600, 412), "CONSISTENT", "bold", 17, (10, 10, 10), "m", tracking=2)
    a.rr((714, 396, 916, 452), 28, fill=(255, 255, 255, 14), outline=GOLD + (180,), width=2)
    a.text((815, 412), "MEMORABLE", "bold", 17, GOLD, "m", tracking=2)
    a.rr((500, 464, 916, 500), 18, fill=(255, 255, 255, 10), outline=GOLD + (90,), width=1.5)
    a.text((708, 472), "ONE IDENTITY · EVERY TOUCHPOINT", "medium", 14, MUTED, "m", tracking=3)
    return a.out()


def art_steps():
    a = Art()
    labels = ["PLAN", "STRATEGY", "EXECUTE", "MEASURE", "SCALE"]
    n, gap, bw = 5, 16, 168
    total = n * bw + (n - 1) * gap
    x0 = (ART_W - total) / 2
    base = 500
    pts = []
    for i, lab in enumerate(labels):
        h = 110 + i * 70
        x = x0 + i * (bw + gap)
        t = i / (n - 1)
        c1 = (int(70 + 166 * t), int(58 + 138 * t), int(24 + 46 * t), 255)
        c2 = (int(40 + 156 * t), int(34 + 124 * t), int(16 + 28 * t), 255)
        a.grad_rr((x, base - h, x + bw, base), 14, c1, c2)
        a.rr((x, base - h, x + bw, base - h + 5), 3, fill=(255, 235, 160, 110))
        col = IVORY if i < 3 else (12, 12, 12)
        a.text((x + bw / 2, base - 44), lab, "bold", 17, col, "m", tracking=2)
        a.text((x + 18, base - h + 14), f"0{i + 1}", "bold", 24, col if i < 3 else (12, 12, 12))
        pts.append((x + bw / 2, base - h - 26))
    a.line(pts, IVORY + (200,), 3)
    for p in pts[:-1]:
        a.ell((p[0] - 7, p[1] - 7, p[0] + 7, p[1] + 7), fill=IVORY)
    fx, fy = pts[-1]
    a.line([(fx, fy), (fx, fy - 70)], IVORY, 4)
    a.poly([(fx, fy - 70), (fx + 52, fy - 54), (fx, fy - 38)], fill=GOLD)
    a.ell((fx - 8, fy - 8, fx + 8, fy + 8), fill=GOLD, outline=GOLD_LT, width=2)
    return a.out()


def art_journey():
    a = Art()
    labels = [("DISCOVER", "Found online"), ("TRUST", "Clear & credible"), ("ENQUIRE", "One easy step"), ("CUSTOMER", "Relationship starts")]
    xs = [110, 330, 606, 826]
    ys = [380, 150, 380, 150]
    # path
    pts = []
    for i in range(3):
        x1, y1, x2, y2 = xs[i], ys[i], xs[i + 1], ys[i + 1]
        for s in range(0, 41):
            t = s / 40
            e = t * t * (3 - 2 * t)
            pts.append((x1 + (x2 - x1) * t, y1 + (y2 - y1) * e))
    a.line(pts, GOLD + (60,), 16)
    a.line(pts, GOLD + (230,), 4)
    for i, ((lab, sub), x, y) in enumerate(zip(labels, xs, ys)):
        last = i == 3
        a.ell((x - 62, y - 62, x + 62, y + 62), fill=GOLD + (34,))
        a.ell((x - 44, y - 44, x + 44, y + 44), fill=GOLD if last else (14, 14, 14, 255), outline=GOLD_LT if last else GOLD, width=3)
        if last:
            a.check(x, y + 2, 38, (10, 10, 10), 7)
        else:
            a.text((x, y - 24), f"0{i + 1}", "bold", 40, GOLD, "m")
        ty = y - 118 if y < 300 else y + 70
        a.text((x, ty), lab, "bold", 22, IVORY, "m", tracking=3)
        a.text((x, ty + 34), sub, "reg", 16, MUTED, "m")
    return a.out()


ART = {
    "digital marketing": art_funnel,
    "meta ads": art_target,
    "ai & automation": art_workflow,
    "web design": art_browser,
    "branding": art_brand,
    "business consulting": art_steps,
    "business education": art_journey,
}


# ---------------------------------------------------------------- layouts
def render(topic, layout, website="eryxion.in"):
    """Return a finished 1080x1350 RGB image."""
    cat = topic["category"].strip().lower()
    art = ART.get(cat, art_steps)()
    words = parse_words(topic["headline"], topic.get("highlight"))
    sub = topic["subheadline"].strip()
    layout = layout % 3
    im = background(layout)

    if layout == 0:  # headline on top, illustration below
        draw_header(im, topic["category"])
        end = draw_headline(im, words, M, 200, W - 2 * M, 350, max_size=104)
        draw_sub(im, sub, M, end + 14, W - 2 * M)
        frame_art(im, art, M, 668)
    elif layout == 1:  # illustration first, headline under it
        draw_header(im, topic["category"])
        frame_art(im, art, M, 190)
        end = draw_headline(im, words, M, 778, W - 2 * M, 290, max_size=92, min_size=56)
        draw_sub(im, sub, M, end + 12, W - 2 * M, size=32)
    else:  # centred, with corner brackets
        draw_header(im, topic["category"], center=True)
        L = Layer(im)
        d = L.d
        draw_tracked(d, (W / 2, 172), topic["category"].upper(), F("medium", 19), GOLD, 5, "m")
        d.line((W / 2 - 40, 214, W / 2 + 40, 214), fill=GOLD + (200,), width=3)
        end = draw_headline(im, words, M, 250, W - 2 * M, 330, max_size=96, min_size=56, align="c")
        draw_sub(im, sub, M, end + 10, W - 2 * M, align="c", size=32)
        L.done()
        frame_art(im, art, M, 676, frame=True)
        L = Layer(im)
        d = L.d
        for (x, y, sx, sy) in ((40, 40, 1, 1), (W - 40, 40, -1, 1)):
            d.line((x, y, x + 60 * sx, y), fill=GOLD + (150,), width=3)
            d.line((x, y, x, y + 60 * sy), fill=GOLD + (150,), width=3)
        L.done()

    draw_footer(im, website)
    return im.convert("RGB")
