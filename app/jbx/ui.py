"""Look and feel: colours, fonts, the jukebox background, icons, images."""
import io
import math
import os
import queue
import threading

import pygame

from . import sources

# Classic jukebox palette: deep night purple, warm amber, neon red/magenta, chrome
BG_TOP = (28, 10, 46)
BG_BOT = (6, 3, 14)
AMBER = (255, 176, 46)
GOLD = (255, 214, 120)
RED = (235, 52, 72)
MAGENTA = (214, 60, 190)
TEAL = (56, 214, 214)
WHITE = (244, 240, 250)
GREY = (160, 150, 180)
DIM = (98, 88, 120)
PANEL = (34, 20, 54)
PANEL_HI = (58, 34, 86)

# Title-strip and cabinet colours
CREAM = (228, 216, 188)
CREAM_LIT = (255, 248, 226)
INK = (34, 20, 14)
INK_SOFT = (96, 70, 56)
STRIP_RED = (186, 30, 42)
STRIP_BLUE = (36, 70, 150)
WOOD_TOP = (92, 30, 22)
WOOD_BOT = (40, 10, 8)
CHROME = [(250, 250, 252), (196, 200, 210), (130, 134, 146), (220, 224, 232), (90, 92, 104)]
GLASS_TOP = (24, 12, 30)
GLASS_BOT = (8, 4, 12)

FONT_DIR = "/usr/share/fonts/truetype/dejavu"


class Fonts:
    def __init__(self, scale):
        pygame.font.init()
        self.scale = scale
        self.cache = {}

    def get(self, size, bold=False, serif=False):
        px = max(10, int(size * self.scale))
        key = (px, bold, serif)
        f = self.cache.get(key)
        if f is None:
            fam = "DejaVuSerif" if serif else "DejaVuSans"
            name = fam + ("-Bold.ttf" if bold else ".ttf")
            path = os.path.join(FONT_DIR, name)
            try:
                f = pygame.font.Font(path if os.path.exists(path) else None, px)
            except Exception:
                f = pygame.font.Font(None, px)
            self.cache[key] = f
        return f


def fit_text(font, text, width):
    text = text or ""
    if font.size(text)[0] <= width:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.size(text[:mid] + ell)[0] <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + ell


def draw_text(surf, font, text, color, pos, width=None, anchor="topleft", shadow=False):
    if width:
        text = fit_text(font, text, width)
    if not text:
        return pygame.Rect(pos, (0, 0))
    img = font.render(text, True, color)
    r = img.get_rect(**{anchor: pos})
    if shadow:
        sh = font.render(text, True, (0, 0, 0))
        surf.blit(sh, r.move(2, 3))
    surf.blit(img, r)
    return r


def vgradient(size, top, bottom):
    w, h = size
    s = pygame.Surface((w, h))
    for y in range(h):
        t = y / max(1, h - 1)
        c = [int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)]
        pygame.draw.line(s, c, (0, y), (w, y))
    return s


def glow_rect(surf, rect, color, radius, width=3, glow=10):
    """Rounded outline with a soft neon halo."""
    g = pygame.Surface((rect.w + glow * 2, rect.h + glow * 2), pygame.SRCALPHA)
    for i in range(glow, 0, -2):
        a = int(70 * (1 - i / glow) ** 2) + 6
        pygame.draw.rect(g, color + (a,), pygame.Rect(glow - i, glow - i, rect.w + i * 2, rect.h + i * 2),
                         width=2, border_radius=radius + i)
    surf.blit(g, (rect.x - glow, rect.y - glow))
    pygame.draw.rect(surf, color, rect, width=width, border_radius=radius)


def make_background(size, title_h):
    """Night-purple cabinet with glowing jukebox arches at the top."""
    w, h = size
    bg = vgradient(size, BG_TOP, BG_BOT)
    arc = pygame.Surface(size, pygame.SRCALPHA)
    cx, cy = w // 2, int(h * 1.05)
    base = int(max(w, h) * 0.95)
    bands = [(RED, 0), (AMBER, 1), (MAGENTA, 2), (TEAL, 3)]
    for color, i in bands:
        r = base - i * int(h * 0.05)
        for k in range(10, 0, -1):
            a = int(5 + 30 * (1 - k / 10) ** 2)
            pygame.draw.circle(arc, color + (a,), (cx, cy), r + k * 3, width=4)
        pygame.draw.circle(arc, color + (90,), (cx, cy), r, width=3)
    bg.blit(arc, (0, 0))
    # darken the middle so text stays readable
    veil = pygame.Surface(size, pygame.SRCALPHA)
    veil.fill((6, 2, 14, 150))
    bg.blit(veil, (0, title_h))
    # chrome strip under the title
    pygame.draw.line(bg, GOLD, (0, title_h - 2), (w, title_h - 2), 2)
    pygame.draw.line(bg, (120, 80, 30), (0, title_h), (w, title_h), 1)
    return bg


# ---------------------------------------------------------------- icons
def draw_icon(surf, name, rect, color, width=None):
    r = pygame.Rect(rect)
    cx, cy = r.center
    s = min(r.w, r.h)
    lw = width or max(2, s // 14)
    if name == "radio":
        body = pygame.Rect(0, 0, int(s * .86), int(s * .56))
        body.center = (cx, cy + s * .08)
        pygame.draw.rect(surf, color, body, lw, border_radius=s // 10)
        pygame.draw.circle(surf, color, (body.x + body.w * .3, body.centery), s * .15, lw)
        for i in range(3):
            y = body.y + body.h * (.3 + i * .2)
            pygame.draw.line(surf, color, (body.x + body.w * .58, y), (body.right - body.w * .1, y), lw)
        pygame.draw.line(surf, color, (body.x + body.w * .2, body.y), (cx + s * .25, r.y + s * .08), lw)
    elif name == "local":
        # radio tower with waves
        pygame.draw.line(surf, color, (cx, cy - s * .15), (cx - s * .22, r.bottom - s * .05), lw)
        pygame.draw.line(surf, color, (cx, cy - s * .15), (cx + s * .22, r.bottom - s * .05), lw)
        pygame.draw.line(surf, color, (cx - s * .12, cy + s * .15), (cx + s * .12, cy + s * .15), lw)
        pygame.draw.circle(surf, color, (cx, cy - s * .2), s * .06)
        for k in (1, 2):
            rr = pygame.Rect(0, 0, s * (.3 + .25 * k), s * (.3 + .25 * k))
            rr.center = (cx, cy - s * .2)
            pygame.draw.arc(surf, color, rr, math.radians(30), math.radians(150), lw)
    elif name == "globe":
        pygame.draw.circle(surf, color, (cx, cy), s * .42, lw)
        e = pygame.Rect(0, 0, s * .4, s * .84)
        e.center = (cx, cy)
        pygame.draw.ellipse(surf, color, e, lw)
        pygame.draw.line(surf, color, (cx - s * .42, cy), (cx + s * .42, cy), lw)
        pygame.draw.line(surf, color, (cx, cy - s * .42), (cx, cy + s * .42), lw)
    elif name == "youtube":
        body = pygame.Rect(0, 0, int(s * .9), int(s * .62))
        body.center = (cx, cy)
        pygame.draw.rect(surf, color, body, border_radius=s // 6)
        tri = [(cx - s * .12, cy - s * .16), (cx - s * .12, cy + s * .16), (cx + s * .18, cy)]
        pygame.draw.polygon(surf, BG_BOT, tri)
    elif name == "usb":
        # music note
        pygame.draw.circle(surf, color, (cx - s * .2, cy + s * .25), s * .14)
        pygame.draw.circle(surf, color, (cx + s * .22, cy + s * .17), s * .14)
        pygame.draw.line(surf, color, (cx - s * .07, cy + s * .25), (cx - s * .07, cy - s * .35), lw + 1)
        pygame.draw.line(surf, color, (cx + s * .35, cy + s * .17), (cx + s * .35, cy - s * .43), lw + 1)
        pygame.draw.polygon(surf, color, [(cx - s * .07, cy - s * .35), (cx + s * .35, cy - s * .43),
                                          (cx + s * .35, cy - s * .28), (cx - s * .07, cy - s * .2)])
    elif name == "star":
        pts = []
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            rad = s * (.44 if i % 2 == 0 else .19)
            pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
        pygame.draw.polygon(surf, color, pts, 0)
    elif name == "queue":
        for i in range(4):
            y = cy - s * .3 + i * s * .2
            pygame.draw.line(surf, color, (cx - s * .12, y), (cx + s * .4, y), lw + 1)
        pygame.draw.polygon(surf, color, [(cx - s * .42, cy - s * .38), (cx - s * .42, cy - s * .02),
                                          (cx - s * .2, cy - s * .2)])
    elif name == "gear":
        pygame.draw.circle(surf, color, (cx, cy), s * .28, lw + 1)
        pygame.draw.circle(surf, color, (cx, cy), s * .1, lw)
        for i in range(8):
            a = math.radians(i * 45)
            p1 = (cx + math.cos(a) * s * .28, cy + math.sin(a) * s * .28)
            p2 = (cx + math.cos(a) * s * .42, cy + math.sin(a) * s * .42)
            pygame.draw.line(surf, color, p1, p2, lw + 3)
    elif name == "power":
        rr = pygame.Rect(0, 0, s * .76, s * .76)
        rr.center = (cx, cy + s * .04)
        pygame.draw.arc(surf, color, rr, math.radians(120), math.radians(420), lw + 1)
        pygame.draw.line(surf, color, (cx, cy - s * .42), (cx, cy - s * .02), lw + 1)
    elif name == "folder":
        b = pygame.Rect(0, 0, s * .8, s * .55)
        b.center = (cx, cy + s * .06)
        pygame.draw.rect(surf, color, b, lw, border_radius=s // 14)
        pygame.draw.rect(surf, color, (b.x, b.y - s * .1, b.w * .4, s * .12), 0, border_radius=s // 14)
    elif name == "note":
        draw_icon(surf, "usb", rect, color, width)
    elif name == "play":
        pygame.draw.polygon(surf, color, [(cx - s * .25, cy - s * .32), (cx - s * .25, cy + s * .32), (cx + s * .32, cy)])
    elif name == "pause":
        pygame.draw.rect(surf, color, (cx - s * .28, cy - s * .32, s * .18, s * .64))
        pygame.draw.rect(surf, color, (cx + s * .1, cy - s * .32, s * .18, s * .64))
    elif name == "shuffle":
        pygame.draw.line(surf, color, (cx - s * .4, cy - s * .2), (cx + s * .3, cy + s * .2), lw + 1)
        pygame.draw.line(surf, color, (cx - s * .4, cy + s * .2), (cx + s * .3, cy - s * .2), lw + 1)
        for y in (-.2, .2):
            pygame.draw.polygon(surf, color, [(cx + s * .42, cy + s * y), (cx + s * .25, cy + s * (y - .1)),
                                              (cx + s * .25, cy + s * (y + .1))])
    elif name == "search":
        pygame.draw.circle(surf, color, (cx - s * .08, cy - s * .08), s * .26, lw + 1)
        pygame.draw.line(surf, color, (cx + s * .12, cy + s * .12), (cx + s * .38, cy + s * .38), lw + 3)
    elif name == "back":
        pygame.draw.polygon(surf, color, [(cx - s * .35, cy), (cx, cy - s * .3), (cx, cy + s * .3)])
        pygame.draw.rect(surf, color, (cx, cy - s * .1, s * .35, s * .2))
    else:
        pygame.draw.circle(surf, color, (cx, cy), s * .3, lw)


# ---------------------------------------------------------------- images
class ImageCache:
    """Loads artwork (web thumbnails, station logos, album covers) in the
    background so the screen never freezes waiting for the internet."""

    def __init__(self, post, workers=3):
        self.post = post
        self.cache = {}
        self.pending = set()
        self.q = queue.Queue()
        for _ in range(workers):
            threading.Thread(target=self._work, daemon=True).start()

    def get(self, key, size, loader=None):
        """key = url, file path, or ('cover', path). Returns a Surface or None."""
        if not key:
            return None
        ck = (key, size)
        if ck in self.cache:
            return self.cache[ck]
        if ck not in self.pending:
            self.pending.add(ck)
            self.q.put((ck, loader))
        return None

    def _work(self):
        while True:
            ck, loader = self.q.get()
            key, size = ck
            img = None
            try:
                data = loader() if loader else self._fetch(key)
                if data:
                    if isinstance(data, (bytes, bytearray)):
                        img = pygame.image.load(io.BytesIO(data))
                    else:
                        img = pygame.image.load(data)
                    img = fit_image(img, size)
            except Exception:
                img = None
            self.post(lambda ck=ck, img=img: self._done(ck, img))

    def _done(self, ck, img):
        self.pending.discard(ck)
        self.cache[ck] = img
        if len(self.cache) > 300:
            for k in list(self.cache)[:100]:
                self.cache.pop(k, None)

    @staticmethod
    def _fetch(key):
        if isinstance(key, tuple) and key[0] == "cover":
            return sources.find_cover(key[1])
        if isinstance(key, str) and key.startswith(("http://", "https://")):
            return sources.http_bytes(key, timeout=8, limit=2 * 1024 * 1024)
        if isinstance(key, str) and os.path.exists(key):
            return key
        return None


def fit_image(img, size):
    """Scale to cover `size`, centre-cropped."""
    w, h = size
    iw, ih = img.get_size()
    if iw == 0 or ih == 0:
        return None
    sc = max(w / iw, h / ih)
    nw, nh = max(1, int(iw * sc)), max(1, int(ih * sc))
    if img.get_bitsize() not in (24, 32):
        img = _to32(img)
    img = pygame.transform.smoothscale(img, (nw, nh))
    out = pygame.Surface((w, h), pygame.SRCALPHA)
    out.blit(img, ((w - nw) // 2, (h - nh) // 2))
    return out


def _to32(img):
    s = pygame.Surface(img.get_size(), pygame.SRCALPHA)
    s.blit(img, (0, 0))
    return s


def rounded_image(img, radius):
    if img is None:
        return None
    w, h = img.get_size()
    mask = pygame.Surface((w, h), pygame.SRCALPHA)
    pygame.draw.rect(mask, (255, 255, 255, 255), (0, 0, w, h), border_radius=radius)
    out = img.copy()
    out.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    return out


# ====================================================================== jukebox cabinet
def chrome_rect(surf, rect, radius, width=None):
    """Polished-chrome frame: bands of light and dark grey."""
    r = pygame.Rect(rect)
    width = width or max(4, r.h // 60 + 4)
    n = len(CHROME)
    for i in range(width):
        c = CHROME[min(n - 1, i * n // width)]
        pygame.draw.rect(surf, c, r.inflate(-i * 2, -i * 2), 1, border_radius=max(0, radius - i))


def chrome_line(surf, a, b, thick):
    for i in range(thick):
        c = CHROME[min(len(CHROME) - 1, i * len(CHROME) // thick)]
        off = i - thick // 2
        if a[1] == b[1]:
            pygame.draw.line(surf, c, (a[0], a[1] + off), (b[0], b[1] + off))
        else:
            pygame.draw.line(surf, c, (a[0] + off, a[1]), (b[0] + off, b[1]))


def _tube_color(t):
    """Colour along the bubble tube, 0..1 (bottom-left → top → bottom-right)."""
    stops = [(0.0, (255, 120, 30)), (0.22, (255, 60, 50)), (0.4, (230, 60, 200)),
             (0.5, (60, 200, 255)), (0.6, (230, 60, 200)), (0.78, (255, 60, 50)), (1.0, (255, 120, 30))]
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        if t <= t1:
            k = (t - t0) / max(1e-6, t1 - t0)
            return tuple(int(c0[i] + (c1[i] - c0[i]) * k) for i in range(3))
    return stops[-1][1]


class Cabinet:
    """Builds the static jukebox picture once and remembers where things are."""

    def __init__(self, size, s, title_h, bar_h):
        self.W, self.H = size
        self.s = s
        W, H = size
        self.side = int(150 * s)
        self.tube_w = max(10, int(38 * s))
        self.title_h = title_h
        self.bar_h = bar_h
        self.arch_cy = title_h + int(40 * s)
        self.arch_ry = self.arch_cy - int(18 * s)
        self.arch_rx = W / 2 - self.side / 2
        self.window = pygame.Rect(self.side + int(18 * s), title_h, W - 2 * (self.side + int(18 * s)),
                                  H - title_h - bar_h)
        lx, rx = self.side // 2, W - self.side // 2
        bottom = H - int(18 * s)
        self.tube_rects = [
            pygame.Rect(lx - self.tube_w // 2, self.arch_cy, self.tube_w, bottom - self.arch_cy),
            pygame.Rect(rx - self.tube_w // 2, self.arch_cy, self.tube_w, bottom - self.arch_cy),
        ]
        self.path = self._path(lx, rx, bottom)
        self.surface = self._build()

    def _path(self, lx, rx, bottom):
        pts = []
        steps = 24
        for i in range(steps + 1):
            pts.append((lx, bottom - (bottom - self.arch_cy) * i / steps))
        for i in range(1, 120):
            a = math.pi - math.pi * i / 120
            pts.append((self.W / 2 + self.arch_rx * math.cos(a), self.arch_cy - self.arch_ry * math.sin(a)))
        for i in range(steps + 1):
            pts.append((rx, self.arch_cy + (bottom - self.arch_cy) * i / steps))
        return pts

    def _build(self):
        W, H, s = self.W, self.H, self.s
        bg = pygame.Surface((W, H))
        bg.fill((4, 2, 6))
        # cabinet body: wood, shaped like the arch
        body = vgradient((W, H), WOOD_TOP, WOOD_BOT)
        mask = pygame.Surface((W, H), pygame.SRCALPHA)
        pad = self.tube_w * 1.2
        cx, cy = W / 2, self.arch_cy
        shape = [(self.path[0][0] - pad, H)]
        for x, y in self.path:
            if y >= cy - 0.5:   # straight sides
                shape.append((x - pad if x < cx else x + pad, y))
            else:               # the arch: push outwards
                shape.append((cx + (x - cx) * (1 + pad / self.arch_rx), cy + (y - cy) * (1 + pad / self.arch_ry)))
        shape.append((self.path[-1][0] + pad, H))
        pygame.draw.polygon(mask, (255, 255, 255, 255), shape)
        body = _with_alpha(body)
        body.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        # wood grain
        grain = pygame.Surface((W, H), pygame.SRCALPHA)
        rnd = __import__("random").Random(7)
        for _ in range(int(W / 6)):
            x = rnd.randrange(W)
            pygame.draw.line(grain, (255, 220, 180, rnd.randrange(4, 14)), (x, 0), (x + rnd.randrange(-30, 30), H),
                             rnd.choice((1, 1, 2)))
        grain.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        bg.blit(body, (0, 0))
        bg.blit(grain, (0, 0))
        # speaker grille between the pillars
        g = pygame.Rect(self.side, H - self.bar_h, W - 2 * self.side, self.bar_h)
        pygame.draw.rect(bg, (16, 8, 8), g)
        step = max(6, int(14 * s))
        for y in range(g.y + step // 2, g.bottom, step):
            chrome_line(bg, (g.x, y), (g.right, y), max(2, int(5 * s)))
        # the glass window
        glass = vgradient(self.window.size, GLASS_TOP, GLASS_BOT)
        refl = pygame.Surface(self.window.size, pygame.SRCALPHA)
        ww, wh = self.window.size
        pygame.draw.polygon(refl, (255, 255, 255, 10), [(ww * .55, 0), (ww * .75, 0), (ww * .35, wh), (ww * .15, wh)])
        glass.blit(refl, (0, 0))
        r = int(30 * s)
        gm = pygame.Surface(self.window.size, pygame.SRCALPHA)
        pygame.draw.rect(gm, (255, 255, 255, 255), gm.get_rect(), border_radius=r)
        glass = _with_alpha(glass)
        glass.blit(gm, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        bg.blit(glass, self.window.topleft)
        chrome_rect(bg, self.window.inflate(int(14 * s), int(14 * s)), r + int(7 * s), max(4, int(9 * s)))
        # chrome pillar edges
        for x in (self.side, W - self.side):
            chrome_line(bg, (x, self.arch_cy + int(30 * s)), (x, H), max(3, int(7 * s)))
        # the glowing bubble tube (arch + sides)
        self._draw_tube(bg)
        # chrome name plate under the arch crown
        return bg

    def _draw_tube(self, bg):
        W, H = self.W, self.H
        glow = pygame.Surface((W, H), pygame.SRCALPHA)
        pts = self.path
        n = len(pts)
        tw = self.tube_w
        for k in range(4, 0, -1):
            for i in range(n - 1):
                c = _tube_color(i / (n - 1))
                pygame.draw.line(glow, c + (int(22 / k),), pts[i], pts[i + 1], tw + k * int(14 * self.s))
        bg.blit(glow, (0, 0))
        # chrome tube holder rims
        for i in range(n - 1):
            pygame.draw.line(bg, CHROME[2], pts[i], pts[i + 1], tw + max(4, int(8 * self.s)))
        for i in range(n - 1):
            c = _tube_color(i / (n - 1))
            pygame.draw.line(bg, c, pts[i], pts[i + 1], tw)
        # glass highlight running along the tube
        hl = pygame.Surface((W, H), pygame.SRCALPHA)
        for i in range(n - 1):
            a, b = pts[i], pts[i + 1]
            off = -tw * 0.22
            pygame.draw.line(hl, (255, 255, 255, 90), (a[0] + off, a[1] + off * .3), (b[0] + off, b[1] + off * .3),
                             max(2, tw // 6))
        bg.blit(hl, (0, 0))
        # round the joints
        for i in range(0, n, 2):
            pygame.draw.circle(bg, _tube_color(i / (n - 1)), pts[i], tw // 2)


def _with_alpha(surf):
    out = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    out.blit(surf, (0, 0))
    return out


class Bubbles:
    """Bubbles rising up the side tubes."""

    def __init__(self, cabinet):
        import random
        self.cab = cabinet
        self.rnd = random.Random()
        self.items = []
        for r in cabinet.tube_rects:
            for _ in range(max(6, r.h // int(70 * cabinet.s + 1))):
                self.items.append(self._new(r, self.rnd.uniform(r.y, r.bottom)))

    def _new(self, rect, y=None):
        s = self.cab.s
        return [rect, rect.centerx + self.rnd.uniform(-rect.w * .18, rect.w * .18),
                rect.bottom - 4 if y is None else y, self.rnd.uniform(40, 120) * s,
                self.rnd.uniform(rect.w * .12, rect.w * .26)]

    def step(self, surf, background, dt):
        for r in self.cab.tube_rects:
            surf.blit(background, r, area=r)
        for b in self.items:
            rect = b[0]
            b[2] -= b[3] * dt
            if b[2] < rect.y + b[4]:
                b[:] = self._new(rect)
            x, y, rad = int(b[1]), int(b[2]), max(2, int(b[4]))
            pygame.draw.circle(surf, (255, 240, 220), (x, y), rad, max(1, rad // 3))
            pygame.draw.circle(surf, (255, 255, 255), (x - rad // 3, y - rad // 3), max(1, rad // 4))
        return list(self.cab.tube_rects)


# ====================================================================== title strips
def strip_code(idx):
    letters = "ABCDEFGHJKLMNPQRSTUV"
    return "%s%d" % (letters[(idx // 9) % len(letters)], idx % 9 + 1)


def title_strip(surf, rect, fonts, s, title, subtitle="", right="", code="", selected=False, art=None,
                icon=None):
    """A paper jukebox title strip: cream card, red bands, selection code."""
    r = pygame.Rect(rect)
    rad = max(3, int(8 * s))
    if selected:
        glow_rect(surf, r, AMBER, rad, 1, glow=int(14 * s))
    pygame.draw.rect(surf, CREAM_LIT if selected else CREAM, r, border_radius=rad)
    band = max(3, int(6 * s))
    pygame.draw.rect(surf, STRIP_RED, (r.x + rad, r.y + band, r.w - rad * 2, max(2, band // 2)))
    pygame.draw.rect(surf, STRIP_RED, (r.x + rad, r.bottom - band - max(2, band // 2), r.w - rad * 2, max(2, band // 2)))
    x = r.x + int(12 * s)
    if code:
        cb = pygame.Rect(x, r.y + int(14 * s), int(74 * s), r.h - int(28 * s))
        pygame.draw.rect(surf, AMBER if selected else STRIP_RED, cb, border_radius=max(2, int(6 * s)))
        draw_text(surf, fonts.get(28, True), code, INK if selected else CREAM_LIT, cb.center, anchor="center")
        x = cb.right + int(14 * s)
    inner_h = r.h - int(28 * s)
    if art is not None:
        ar = pygame.Rect(x, r.y + int(14 * s), int(inner_h * 16 / 9), inner_h)
        surf.blit(rounded_image(fit_image(art, ar.size), max(2, int(6 * s))), ar)
        x = ar.right + int(14 * s)
    elif icon:
        ir = pygame.Rect(x, r.y + int(14 * s), inner_h, inner_h)
        draw_icon(surf, icon, ir.inflate(-inner_h // 4, -inner_h // 4), STRIP_RED if selected else INK_SOFT)
        x = ir.right + int(10 * s)
    rw = 0
    if right:
        rr = draw_text(surf, fonts.get(24, True), right, INK_SOFT, (r.right - int(16 * s), r.centery),
                       anchor="midright")
        rw = rr.w + int(22 * s)
    tw = r.right - x - rw - int(12 * s)
    if subtitle:
        draw_text(surf, fonts.get(31, True), title, INK, (x, r.y + int(15 * s)), tw)
        draw_text(surf, fonts.get(24, serif=True), subtitle, STRIP_RED, (x, r.bottom - int(15 * s)), tw,
                  anchor="bottomleft")
    else:
        draw_text(surf, fonts.get(31, True), title, INK, (x, r.centery), tw, anchor="midleft")


# ====================================================================== record
class Record:
    """A 45 on a turntable. The grooves never change, only the label turns."""

    def __init__(self, radius):
        self.R = radius
        self.vinyl = self._vinyl(radius)
        self.label_r = int(radius * 0.40)
        self.label = None
        self.label_key = None
        self.angle = 0.0

    @staticmethod
    def _vinyl(R):
        size = R * 2 + 2
        v = pygame.Surface((size, size), pygame.SRCALPHA)
        c = (R + 1, R + 1)
        pygame.draw.circle(v, (14, 13, 16), c, R)
        k = 0
        for rr in range(int(R * .42), int(R * .97), max(2, R // 60)):
            k += 1
            g = 30 + (k * 7) % 22
            pygame.draw.circle(v, (g, g, g + 4), c, rr, 1)
        pygame.draw.circle(v, (40, 40, 46), c, R, max(2, R // 70))
        # light reflections (they stay put while the record spins)
        sheen = pygame.Surface((size, size), pygame.SRCALPHA)
        for a0 in (-50, 130):
            pts = [c]
            for d in range(0, 31, 3):
                a = math.radians(a0 + d)
                pts.append((c[0] + R * .96 * math.cos(a), c[1] + R * .96 * math.sin(a)))
            pygame.draw.polygon(sheen, (255, 255, 255, 26), pts)
        pygame.draw.circle(sheen, (0, 0, 0, 0), c, int(R * .41))
        v.blit(sheen, (0, 0))
        return v

    def set_label(self, key, art, fonts, title):
        if key == self.label_key and self.label is not None:
            return
        self.label_key = key
        d = self.label_r * 2
        lab = pygame.Surface((d, d), pygame.SRCALPHA)
        if art is not None:
            lab.blit(fit_image(art, (d, d)), (0, 0))
        else:
            pygame.draw.circle(lab, STRIP_RED, (d // 2, d // 2), d // 2)
            pygame.draw.circle(lab, CREAM, (d // 2, d // 2), int(d * .46), max(1, d // 60))
            draw_text(lab, fonts.get(int(30 * d / 300) or 10, True), "ALU JUKEBOX", CREAM, (d // 2, int(d * .3)),
                      anchor="center")
            draw_text(lab, fonts.get(int(22 * d / 300) or 10), fit_text(fonts.get(int(22 * d / 300) or 10), title, d * .7),
                      CREAM, (d // 2, int(d * .72)), anchor="center")
        m = pygame.Surface((d, d), pygame.SRCALPHA)
        pygame.draw.circle(m, (255, 255, 255, 255), (d // 2, d // 2), d // 2)
        lab.blit(m, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        self.label = lab

    def label_rect(self, center):
        d = self.label_r * 2 + 4
        r = pygame.Rect(0, 0, d, d)
        r.center = center
        return r

    def draw(self, surf, center):
        surf.blit(self.vinyl, (center[0] - self.R - 1, center[1] - self.R - 1))
        self.draw_label(surf, center)

    def draw_label(self, surf, center):
        lr = self.label_rect(center)
        # restore the grooves under the label area, then the turned label
        src = pygame.Rect(lr.x - (center[0] - self.R - 1), lr.y - (center[1] - self.R - 1), lr.w, lr.h)
        surf.blit(self.vinyl, lr, area=src)
        if self.label is not None:
            rot = pygame.transform.rotate(self.label, -self.angle)
            surf.blit(rot, rot.get_rect(center=center))
        pygame.draw.circle(surf, (200, 200, 206), center, max(3, self.R // 28))
        pygame.draw.circle(surf, (20, 20, 24), center, max(2, self.R // 50))
        return lr
