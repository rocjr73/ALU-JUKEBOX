"""All the jukebox screens."""
import os
import subprocess
import time
import math
import random

import pygame

from . import inputdev as I
from . import sources, ui
from .config import DATA_DIR, item_key, read_my_stations


class Screen:
    overlay = False      # drawn on top of the previous screen
    show_bar = True      # show the now-playing bar at the bottom
    animated = False     # wants regular redraws
    anim_interval = 1.0
    partial_anim = False  # redraws only draw_viz() between full redraws
    title = ""

    def __init__(self, app):
        self.app = app

    def enter(self):
        pass

    def resume(self):
        pass

    def handle(self, ev):
        return False

    def draw(self, surf, rect):
        pass

    def hints(self):
        return [("OK", "Select"), ("BACK", "Back"), ("MENU", "Options")]


# ====================================================================== lists
class ListScreen(Screen):
    def __init__(self, app, title, items=None, loader=None, on_ok=None, on_menu=None,
                 empty="Nothing here yet", thumbs=False, icon="note"):
        super().__init__(app)
        self.title = title
        self.items = items
        self.loader = loader
        self.on_ok = on_ok
        self.on_menu = on_menu
        self.empty = empty
        self.thumbs = thumbs
        self.icon = icon
        self.sel = 0
        self.top = 0
        self.loading = False
        self.error = ""
        self.rows_visible = 6
        self.cols = 1

    def enter(self):
        if self.items is None and self.loader:
            self.reload()

    def reload(self):
        self.loading = True
        self.error = ""

        def ok(items):
            self.items = items
            self.loading = False
            self.sel = min(self.sel, max(0, len(items) - 1))
            self.app.redraw()

        def fail(exc):
            self.items = self.items or []
            self.loading = False
            self.error = str(exc)
            self.app.redraw()

        self.app.run_bg(self.loader, ok, fail)

    def current(self):
        if self.items and 0 <= self.sel < len(self.items):
            return self.items[self.sel]
        return None

    def move(self, d):
        n = len(self.items or [])
        if not n:
            return
        new = self.sel + d
        if new < 0:
            new = n - 1 if self.sel == 0 or abs(d) <= self.cols else 0
        elif new >= n:
            new = 0 if self.sel == n - 1 or abs(d) <= self.cols else n - 1
        self.sel = new

    def handle(self, ev):
        a = ev.action
        if ev.kind == "release":
            return False
        if a == I.UP:
            self.move(-self.cols)
        elif a == I.DOWN:
            self.move(self.cols)
        elif a == I.LEFT:
            self.move(-1 if self.cols > 1 else -self.rows_visible)
        elif a == I.RIGHT:
            self.move(1 if self.cols > 1 else self.rows_visible)
        elif a == I.PAGEUP:
            self.move(-self.rows_visible * self.cols)
        elif a == I.PAGEDOWN:
            self.move(self.rows_visible * self.cols)
        elif a == I.OK and ev.kind == "press":
            it = self.current()
            if it is not None:
                if it.get("action"):
                    it["action"]()
                elif self.on_ok:
                    self.on_ok(self, it, self.sel)
        elif a == I.MENU and ev.kind == "press":
            it = self.current()
            if it is not None and self.on_menu and not it.get("action"):
                self.on_menu(self, it, self.sel)
        elif a == I.BACK and ev.kind == "press":
            self.app.pop()
        else:
            return False
        return True

    def draw(self, surf, rect):
        app, s = self.app, self.app.s
        f_title = app.fonts.get(46, True, serif=True)
        ui.draw_text(surf, f_title, self.title, ui.GOLD, (rect.x, rect.y), rect.w - int(300 * s), shadow=True)
        if self.items:
            ui.draw_text(surf, app.fonts.get(28, True), "%s  ·  %d of %d" % (ui.strip_code(self.sel), self.sel + 1,
                                                                            len(self.items)), ui.CREAM,
                         (rect.right, rect.y + int(12 * s)), anchor="topright")
        body = pygame.Rect(rect.x, rect.y + int(72 * s), rect.w, rect.h - int(72 * s))
        if self.loading:
            app.draw_spinner(surf, body.center, "Loading…")
            return
        if not self.items:
            msg = self.error or self.empty
            ui.draw_text(surf, app.fonts.get(34, serif=True), msg, ui.CREAM if not self.error else ui.RED,
                         body.center, body.w - 40, anchor="center")
            return
        self.cols = 2 if body.w >= int(1300 * s) else 1
        gap = int(22 * s)
        sb = int(22 * s)
        col_w = (body.w - sb - gap * (self.cols - 1)) // self.cols
        row_h = int(118 * s)
        self.rows_visible = max(1, body.h // row_h)
        per_page = self.rows_visible * self.cols
        row_sel = self.sel // self.cols
        top_row = self.top // self.cols
        if row_sel < top_row:
            top_row = row_sel
        elif row_sel >= top_row + self.rows_visible:
            top_row = row_sel - self.rows_visible + 1
        self.top = top_row * self.cols
        for i in range(self.top, min(len(self.items), self.top + per_page)):
            it = self.items[i]
            k = i - self.top
            r = pygame.Rect(body.x + (k % self.cols) * (col_w + gap), body.y + (k // self.cols) * row_h,
                            col_w, row_h - int(12 * s))
            art = None
            if self.thumbs and it.get("art"):
                art = app.images.get(it["art"], (int((r.h - 28 * s) * 16 / 9), int(r.h - 28 * s)))
            right = it.get("right", "")
            if it.get("playing"):
                right = ("♪ " + right).strip()
            ui.title_strip(surf, r, app.fonts, s, it.get("title", ""), it.get("subtitle", ""), right,
                           ui.strip_code(i), i == self.sel, art, it.get("icon") or self.icon)
        # scrollbar
        n_rows = (len(self.items) + self.cols - 1) // self.cols
        if n_rows > self.rows_visible:
            track = pygame.Rect(body.right - int(10 * s), body.y, int(8 * s), self.rows_visible * row_h - int(12 * s))
            pygame.draw.rect(surf, (60, 30, 30), track, border_radius=4)
            th = max(int(30 * s), track.h * self.rows_visible // n_rows)
            ty = track.y + (track.h - th) * top_row // max(1, n_rows - self.rows_visible)
            pygame.draw.rect(surf, ui.AMBER, (track.x, ty, track.w, th), border_radius=4)

    def hints(self):
        h = [("OK", "Play" if self.on_ok else "Select"), ("BACK", "Back")]
        if self.on_menu:
            h.append(("MENU", "Options"))
        if self.cols == 1 and self.items and len(self.items) > self.rows_visible:
            h.append(("LEFT/RIGHT", "Page"))
        return h


def _alpha(surf):
    s = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    s.blit(surf, (0, 0))
    return s


# ====================================================================== popup menu
class MenuOverlay(Screen):
    overlay = True

    def __init__(self, app, title, options):
        super().__init__(app)
        self.title = title
        self.options = [o for o in options if o]
        self.sel = 0

    def handle(self, ev):
        if ev.kind == "release":
            return False
        if ev.action == I.UP:
            self.sel = (self.sel - 1) % len(self.options)
        elif ev.action == I.DOWN:
            self.sel = (self.sel + 1) % len(self.options)
        elif ev.action == I.OK and ev.kind == "press":
            label, fn = self.options[self.sel]
            self.app.pop()
            if fn:
                fn()
        elif ev.action in (I.BACK, I.MENU) and ev.kind == "press":
            self.app.pop()
        else:
            return False
        return True

    def draw(self, surf, rect):
        s = self.app.s
        shade = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 160))
        surf.blit(shade, (0, 0))
        ft = self.app.fonts.get(34, True, serif=True)
        row = int(80 * s)
        w = int(860 * s)
        h = int(116 * s) + row * len(self.options)
        box = pygame.Rect(0, 0, w, h)
        box.center = surf.get_rect().center
        pygame.draw.rect(surf, ui.WOOD_TOP, box, border_radius=int(24 * s))
        ui.chrome_rect(surf, box, int(24 * s), max(4, int(8 * s)))
        ui.draw_text(surf, ft, self.title, ui.GOLD, (box.x + int(40 * s), box.y + int(34 * s)), w - int(80 * s),
                     shadow=True)
        for i, (label, _fn) in enumerate(self.options):
            r = pygame.Rect(box.x + int(32 * s), box.y + int(96 * s) + i * row, w - int(64 * s), row - int(12 * s))
            ui.title_strip(surf, r, self.app.fonts, s, label, selected=(i == self.sel))

    def hints(self):
        return [("OK", "Choose"), ("BACK", "Close")]


class MessageOverlay(MenuOverlay):
    def __init__(self, app, title, lines):
        super().__init__(app, title, [(l, None) for l in lines] or [("OK", None)])


# ====================================================================== on-screen keyboard
class KeyboardScreen(Screen):
    overlay = True
    animated = True
    anim_interval = 0.5
    ROWS = ["1234567890", "QWERTYUIOP", "ASDFGHJKL'", "ZXCVBNM-&."]
    ACTIONS = ["SPACE", "DELETE", "CLEAR", "DONE"]

    def __init__(self, app, title, on_done, initial=""):
        super().__init__(app)
        self.title = title
        self.on_done = on_done
        self.text = initial
        self.r, self.c = 1, 0
        self.blink = 0

    def _row(self, r):
        return list(self.ROWS[r]) if r < len(self.ROWS) else self.ACTIONS

    def handle(self, ev):
        if ev.kind == "release":
            return False
        # typing on a real keyboard (but cabinet buttons you set up stay buttons)
        if ev.kind == "press" and ev.keycode is not None and ev.token not in self.app.input.learned:
            if ev.keycode == I.KEY_BACKSPACE:
                self.text = self.text[:-1]
                return True
            if ev.keycode == I.KEY_ENTER:
                self._done()
                return True
            if ev.char and ev.action not in (I.UP, I.DOWN, I.LEFT, I.RIGHT, I.OK, I.BACK, I.MENU):
                self.text += ev.char
                return True
        a = ev.action
        if a == I.UP:
            self.r = (self.r - 1) % (len(self.ROWS) + 1)
        elif a == I.DOWN:
            self.r = (self.r + 1) % (len(self.ROWS) + 1)
        elif a == I.LEFT:
            self.c = (self.c - 1) % len(self._row(self.r))
        elif a == I.RIGHT:
            self.c = (self.c + 1) % len(self._row(self.r))
        elif a == I.OK and ev.kind == "press":
            key = self._row(self.r)[min(self.c, len(self._row(self.r)) - 1)]
            if key == "SPACE":
                self.text += " "
            elif key == "DELETE":
                self.text = self.text[:-1]
            elif key == "CLEAR":
                self.text = ""
            elif key == "DONE":
                self._done()
            else:
                self.text += key.lower() if (self.text and self.text[-1] != " ") else key
        elif a == I.MENU and ev.kind == "press":
            self.text = self.text[:-1]
        elif a == I.BACK and ev.kind == "press":
            self.app.pop()
        else:
            return False
        self.c = min(self.c, len(self._row(self.r)) - 1)
        return True

    def _done(self):
        text = self.text.strip()
        self.app.pop()
        if text:
            self.on_done(text)

    def draw(self, surf, rect):
        s = self.app.s
        shade = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 175))
        surf.blit(shade, (0, 0))
        W, H = surf.get_size()
        box = pygame.Rect(0, 0, min(W - int(80 * s), int(1500 * s)), int(800 * s))
        box.center = (W // 2, H // 2)
        pygame.draw.rect(surf, ui.WOOD_TOP, box, border_radius=int(26 * s))
        ui.chrome_rect(surf, box, int(26 * s), max(4, int(8 * s)))
        ui.draw_text(surf, self.app.fonts.get(40, True, serif=True), self.title, ui.GOLD,
                     (box.x + int(40 * s), box.y + int(30 * s)), shadow=True)
        field = pygame.Rect(box.x + int(40 * s), box.y + int(100 * s), box.w - int(80 * s), int(90 * s))
        pygame.draw.rect(surf, ui.CREAM_LIT, field, border_radius=int(10 * s))
        pygame.draw.rect(surf, ui.STRIP_RED, field, max(2, int(4 * s)), border_radius=int(10 * s))
        f = self.app.fonts.get(46, True)
        cursor = "|" if int(time.time() * 2) % 2 == 0 else " "
        txt = self.text + cursor
        # keep the end of long text visible
        while f.size(txt)[0] > field.w - int(40 * s) and len(txt) > 1:
            txt = txt[1:]
        ui.draw_text(surf, f, txt, ui.INK, (field.x + int(20 * s), field.centery), anchor="midleft")
        top = field.bottom + int(30 * s)
        kh = int(88 * s)
        fk = self.app.fonts.get(40, True)
        for r in range(len(self.ROWS) + 1):
            keys = self._row(r)
            gap = int(10 * s)
            kw = (box.w - int(80 * s) - gap * (len(keys) - 1)) // len(keys)
            for c, key in enumerate(keys):
                kr = pygame.Rect(box.x + int(40 * s) + c * (kw + gap), top + r * (kh + gap), kw, kh)
                on = (r == self.r and c == self.c)
                if on:
                    ui.glow_rect(surf, kr, ui.AMBER, int(12 * s), 1, glow=int(12 * s))
                pygame.draw.rect(surf, ui.CHROME[2], kr, border_radius=int(12 * s))
                face = kr.inflate(-int(8 * s), -int(8 * s))
                pygame.draw.rect(surf, ui.AMBER if on else ui.CREAM, face, border_radius=int(10 * s))
                pygame.draw.line(surf, ui.CREAM_LIT, (face.x + int(8 * s), face.y + int(4 * s)),
                                 (face.right - int(8 * s), face.y + int(4 * s)), max(1, int(3 * s)))
                ui.draw_text(surf, fk if len(key) == 1 else self.app.fonts.get(28, True), key,
                             ui.INK if on else ui.STRIP_RED, face.center, anchor="center")

    def hints(self):
        return [("OK", "Type"), ("MENU", "Delete"), ("BACK", "Cancel")]


# ====================================================================== home
class HomeScreen(Screen):
    TILES = [
        ("Local Radio", "local", "local_radio"),
        ("Internet Radio", "globe", "internet_radio"),
        ("YouTube", "youtube", "youtube"),
        ("USB Music", "usb", "usb"),
        ("Favorites", "star", "favorites"),
        ("Now Playing", "queue", "now_playing"),
        ("Settings", "gear", "settings"),
        ("Exit", "power", "exit"),
    ]

    def __init__(self, app):
        super().__init__(app)
        self.sel = 0
        self.cols = 4

    def handle(self, ev):
        if ev.kind == "release":
            return False
        n = len(self.TILES)
        a = ev.action
        if a == I.LEFT:
            self.sel = (self.sel - 1) % n
        elif a == I.RIGHT:
            self.sel = (self.sel + 1) % n
        elif a == I.UP:
            self.sel = (self.sel - self.cols) % n
        elif a == I.DOWN:
            self.sel = (self.sel + self.cols) % n
        elif a == I.OK and ev.kind == "press":
            self.app.open_section(self.TILES[self.sel][2])
        elif a == I.BACK and ev.kind == "press":
            self.app.confirm_exit()
        else:
            return False
        return True

    def draw(self, surf, rect):
        s = self.app.s
        rows = math.ceil(len(self.TILES) / self.cols)
        gap = int(30 * s)
        tw = (rect.w - gap * (self.cols - 1)) // self.cols
        th = min(int(tw * 0.86), (rect.h - gap * (rows - 1)) // rows)
        total_h = th * rows + gap * (rows - 1)
        y0 = rect.y + (rect.h - total_h) // 2
        f = self.app.fonts.get(36, True)
        for i, (label, icon, _key) in enumerate(self.TILES):
            r, c = divmod(i, self.cols)
            tr = pygame.Rect(rect.x + c * (tw + gap), y0 + r * (th + gap), tw, th)
            on = i == self.sel
            if on:
                ui.glow_rect(surf, tr, ui.AMBER, int(18 * s), 1, glow=int(22 * s))
            pygame.draw.rect(surf, ui.CHROME[2], tr, border_radius=int(18 * s))
            ui.chrome_rect(surf, tr, int(18 * s), max(3, int(7 * s)))
            face = tr.inflate(-int(22 * s), -int(22 * s))
            pygame.draw.rect(surf, ui.CREAM_LIT if on else ui.CREAM, face, border_radius=int(10 * s))
            band = pygame.Rect(face.x, face.y, face.w, int(46 * s))
            pygame.draw.rect(surf, ui.AMBER if on else ui.STRIP_RED, band,
                             border_top_left_radius=int(10 * s), border_top_right_radius=int(10 * s))
            ui.draw_text(surf, self.app.fonts.get(28, True), "SELECT  %s" % "ABCDEFGH"[i],
                         ui.INK if on else ui.CREAM_LIT, band.center, anchor="center")
            pygame.draw.line(surf, ui.STRIP_RED, (face.x + int(14 * s), face.bottom - int(14 * s)),
                             (face.right - int(14 * s), face.bottom - int(14 * s)), max(2, int(4 * s)))
            isz = int(face.h * 0.42)
            ir = pygame.Rect(0, 0, isz, isz)
            ir.center = (face.centerx, band.bottom + int((face.h - band.h) * 0.40))
            color = {"youtube": ui.STRIP_RED, "power": ui.STRIP_RED}.get(icon, ui.STRIP_RED if on else ui.INK_SOFT)
            ui.draw_icon(surf, icon, ir, color)
            ui.draw_text(surf, f, label, ui.INK, (face.centerx, face.bottom - int(face.h * 0.17)), face.w - 20,
                         anchor="center")

    def hints(self):
        return [("OK", "Open"), ("BACK", "Exit"), ("Hold BACK", "Home")]


# ====================================================================== now playing
class NowPlayingScreen(Screen):
    show_bar = True
    animated = True
    anim_interval = 1 / 12.0
    partial_anim = True

    def __init__(self, app, auto=False):
        super().__init__(app)
        self.auto = auto
        self.title = "Now Playing"

    def handle(self, ev):
        p = self.app.player
        if ev.kind == "release":
            return False
        if self.auto and ev.kind == "press" and ev.action not in (I.VOLUP, I.VOLDOWN, I.PLAYPAUSE, I.NEXT):
            self.app.pop()
            return True
        a = ev.action
        if a == I.OK and ev.kind == "press":
            p.toggle_pause()
        elif a == I.LEFT and ev.kind == "press":
            p.prev()
        elif a == I.RIGHT and ev.kind == "press":
            p.next()
        elif a == I.UP:
            self.app.change_volume(+5)
        elif a == I.DOWN:
            self.app.change_volume(-5)
        elif a == I.MENU and ev.kind == "press":
            self.app.player_menu()
        elif a == I.BACK and ev.kind == "press":
            self.app.pop()
        else:
            return False
        return True

    def draw(self, surf, rect):
        app, s, p = self.app, self.app.s, self.app.player
        item = p.item or {}
        # ---- the turntable (left)
        R = int(min(rect.h * 0.47, rect.w * 0.22))
        if not hasattr(self, "record") or self.record.R != R:
            self.record = ui.Record(R)
        center = (rect.x + R + int(20 * s), rect.centery + int(4 * s))
        self.center = center
        plinth = pygame.Rect(0, 0, R * 2 + int(60 * s), R * 2 + int(60 * s))
        plinth.center = center
        pygame.draw.rect(surf, (26, 16, 16), plinth, border_radius=int(22 * s))
        ui.chrome_rect(surf, plinth, int(22 * s), max(3, int(6 * s)))
        art = app.current_art((self.record.label_r * 2, self.record.label_r * 2))
        key = (id(item), art is not None)
        self.record.set_label(key, art, app.fonts, p.title or item.get("title", ""))
        self.record.draw(surf, center)
        self._tonearm(surf, center, R, s)
        # ---- the big title strip (right)
        x = plinth.right + int(50 * s)
        card = pygame.Rect(x, rect.y + int(6 * s), rect.right - x, int(rect.h * 0.60))
        ui.title_strip(surf, card, app.fonts, s, "", selected=True)
        band = pygame.Rect(card.x + int(30 * s), card.y + int(26 * s), card.w - int(60 * s), int(54 * s))
        pygame.draw.rect(surf, ui.STRIP_RED, band, border_radius=int(8 * s))
        label = {"radio": "ON THE RADIO", "youtube": "NOW PLAYING  ·  YOUTUBE",
                 "file": "NOW PLAYING  ·  FROM USB"}.get(item.get("kind"), "NOW PLAYING")
        modes = "VOL %d%%" % p.volume + ("  ·  SHUFFLE" if p.shuffle else "") + \
            ("  ·  REPEAT %s" % p.repeat.upper() if p.repeat != "off" else "")
        mr = ui.draw_text(surf, app.fonts.get(24, True), modes, ui.CREAM, (band.right - int(20 * s), band.centery),
                          anchor="midright")
        ui.draw_text(surf, app.fonts.get(30, True), label, ui.CREAM_LIT, (band.x + int(20 * s), band.centery),
                     mr.x - band.x - int(40 * s), anchor="midleft")
        tx, tw = card.x + int(36 * s), card.w - int(72 * s)
        if p.status == "stopped" and not p.queue:
            ui.draw_text(surf, app.fonts.get(58, True), "Pick a record to play", ui.INK,
                         (tx, band.bottom + int(40 * s)), tw)
        else:
            self._wrap(surf, app.fonts.get(60, True), p.title or item.get("title", ""), ui.INK,
                       (tx, band.bottom + int(26 * s)), tw, 2)
            ui.draw_text(surf, app.fonts.get(38, serif=True), p.artist or "", ui.STRIP_RED,
                         (tx, band.bottom + int(186 * s)), tw)
        status = {"loading": "Loading…", "paused": "Paused", "error": "Problem", "stopped": "Stopped"}.get(p.status)
        if p.message and p.status in ("error", "loading"):
            status = p.message
        py = card.bottom - int(66 * s)
        if p.duration > 0:
            bar = pygame.Rect(tx, py, tw, int(12 * s))
            pygame.draw.rect(surf, (200, 186, 156), bar, border_radius=6)
            frac = max(0, min(1, p.pos / p.duration))
            pygame.draw.rect(surf, ui.STRIP_RED, (bar.x, bar.y, int(bar.w * frac), bar.h), border_radius=6)
            f = app.fonts.get(26, True)
            ui.draw_text(surf, f, sources.fmt_time(p.pos), ui.INK_SOFT, (bar.x, bar.bottom + int(8 * s)))
            ui.draw_text(surf, f, sources.fmt_time(p.duration), ui.INK_SOFT, (bar.right, bar.bottom + int(8 * s)),
                         anchor="topright")
        elif item.get("kind") == "radio" and p.status == "playing":
            ui.draw_text(surf, app.fonts.get(28, True), "●  LIVE", ui.STRIP_RED, (tx, py))
        if status:
            ui.draw_text(surf, app.fonts.get(28, True), status, ui.STRIP_RED if p.status == "error" else ui.INK_SOFT,
                         (card.right - int(36 * s), py - int(44 * s)), anchor="topright")
        # ---- up next, as small title strips
        upcoming = p.queue[p.index + 1: p.index + 4] if p.index >= 0 else []
        ny = card.bottom + int(26 * s)
        if upcoming:
            ui.draw_text(surf, app.fonts.get(26, True), "UP NEXT", ui.GOLD, (card.x, ny), shadow=True)
            sh = int(70 * s)
            for k, it in enumerate(upcoming):
                r = pygame.Rect(card.x, ny + int(40 * s) + k * (sh + int(8 * s)), card.w, sh)
                if r.bottom > rect.bottom + int(20 * s):
                    break
                ui.title_strip(surf, r, app.fonts, s, it.get("title", ""), "", it.get("right", ""),
                               ui.strip_code(p.index + 1 + k), False)

    def _tonearm(self, surf, center, R, s):
        pivot = (center[0] + int(R * 0.95), center[1] - int(R * 0.92))
        playing = self.app.player.status in ("playing", "paused", "loading")
        tip = (center[0] + int(R * 0.52), center[1] + int(R * 0.40)) if playing else \
            (center[0] + int(R * 1.12), center[1] + int(R * 0.30))
        th = max(4, int(14 * s))
        pygame.draw.line(surf, (40, 40, 46), (pivot[0] + 3, pivot[1] + 4), (tip[0] + 3, tip[1] + 4), th)
        pygame.draw.line(surf, ui.CHROME[1], pivot, tip, th)
        pygame.draw.line(surf, ui.CHROME[0], pivot, tip, max(1, th // 3))
        pygame.draw.circle(surf, ui.CHROME[2], pivot, int(34 * s))
        pygame.draw.circle(surf, ui.CHROME[0], pivot, int(24 * s))
        pygame.draw.circle(surf, (60, 60, 66), pivot, int(10 * s))
        head = pygame.Rect(0, 0, int(46 * s), int(30 * s))
        head.center = tip
        pygame.draw.rect(surf, ui.CHROME[3], head, border_radius=int(6 * s))
        pygame.draw.rect(surf, (50, 50, 56), head, max(1, int(2 * s)), border_radius=int(6 * s))

    def _wrap(self, surf, font, text, color, pos, width, max_lines):
        words = (text or "").split()
        lines, cur = [], ""
        for w in words:
            t = (cur + " " + w).strip()
            if font.size(t)[0] <= width:
                cur = t
            else:
                if cur:
                    lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        if len(lines) > max_lines:
            lines = lines[:max_lines]
            lines[-1] = ui.fit_text(font, lines[-1] + " …", width)
        y = pos[1]
        for ln in lines:
            ui.draw_text(surf, font, ln, color, (pos[0], y), width)
            y += font.get_linesize()

    def draw_viz(self, surf, dt=0.0):
        """Spin the record: 45 rpm when playing."""
        rec = getattr(self, "record", None)
        if rec is None:
            return None
        if self.app.player.status == "playing":
            rec.angle = (rec.angle + 270.0 * min(dt, 0.25)) % 360
        return rec.draw_label(surf, self.center)

    def hints(self):
        if self.auto:
            return [("Any button", "Back to menus")]
        return [("OK", "Pause"), ("LEFT/RIGHT", "Prev / Next"), ("UP/DOWN", "Volume"), ("MENU", "Options"),
                ("BACK", "Back")]


# ====================================================================== learn controls
class LearnScreen(Screen):
    show_bar = False
    animated = True
    anim_interval = 0.5

    def __init__(self, app, first_run=False):
        super().__init__(app)
        self.first_run = first_run
        self.step = 0
        self.found = {}
        self.step_started = time.time()
        self.cooldown = 0
        self.title = "Set up controls"

    def enter(self):
        self.app.input.capture = True
        self.step_started = time.time()

    def finish(self, save=True):
        self.app.input.capture = False
        if save and self.found:
            self.app.cfg.clear_section("controls")
            by_action = {}
            for tok, act in self.found.items():
                by_action.setdefault(act, []).append(tok)
            for act, toks in by_action.items():
                self.app.cfg.set("controls", act, ", ".join(toks))
            self.app.cfg.save()
            self.app.input.set_mapping(self.found)
            self.app.toast("Controls saved")
        self.app.pop()

    def handle(self, ev):
        if ev.kind != "raw":
            return True
        now = time.time()
        if now < self.cooldown:
            return True
        tok = ev.token
        action, _prompt, required = I.LEARN_STEPS[self.step]
        if tok == "K1" and not self.found.get("K1"):  # Esc on a keyboard = cancel
            self.finish(save=False)
            return True
        back_tok = [t for t, a in self.found.items() if a == I.BACK]
        if not required and tok in back_tok:
            self._advance()
            return True
        if tok in self.found:
            self.app.toast("That one is already used for %s" % self.found[tok])
            return True
        self.found[tok] = action
        self._advance()
        return True

    def _advance(self):
        self.cooldown = time.time() + 0.35
        self.step += 1
        self.step_started = time.time()
        if self.step >= len(I.LEARN_STEPS):
            self.finish(True)

    def tick(self):
        if self.step < len(I.LEARN_STEPS):
            _a, _p, required = I.LEARN_STEPS[self.step]
            if not required and time.time() - self.step_started > 8:
                self._advance()

    def draw(self, surf, rect):
        self.tick()
        if self.step >= len(I.LEARN_STEPS):
            return
        s = self.app.s
        W, H = surf.get_size()
        action, prompt, required = I.LEARN_STEPS[self.step]
        ui.draw_text(surf, self.app.fonts.get(56, True), "Set up your controls", ui.GOLD,
                     (W // 2, int(H * 0.25)), anchor="center", shadow=True)
        ui.draw_text(surf, self.app.fonts.get(36), "Step %d of %d" % (self.step + 1, len(I.LEARN_STEPS)),
                     ui.GREY, (W // 2, int(H * 0.33)), anchor="center")
        ui.draw_text(surf, self.app.fonts.get(70, True), prompt, ui.WHITE, (W // 2, int(H * 0.47)),
                     W - int(100 * s), anchor="center", shadow=True)
        if not required:
            left = max(0, 8 - int(time.time() - self.step_started))
            ui.draw_text(surf, self.app.fonts.get(34), "Optional — press BACK or wait %ds to skip" % left,
                         ui.TEAL, (W // 2, int(H * 0.58)), anchor="center")
        ui.draw_text(surf, self.app.fonts.get(30), "Keyboard arrows / Enter / Esc always work too.",
                     ui.DIM, (W // 2, int(H * 0.68)), anchor="center")

    def hints(self):
        return [("Esc on keyboard", "Cancel")]


# ====================================================================== helper for settings
def mpv_audio_devices():
    try:
        out = subprocess.run(["mpv", "--no-config", "--audio-device=help"], capture_output=True,
                             timeout=15).stdout.decode("utf-8", "replace")
    except Exception:
        return []
    devs = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("'") and "'" in line[1:]:
            name = line[1:line.index("'", 1)]
            desc = line[line.index("'", 1) + 1:].strip(" ()")
            devs.append((name, desc))
    return devs


def local_ip():
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "not connected"
