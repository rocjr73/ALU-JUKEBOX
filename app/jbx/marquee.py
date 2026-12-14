"""Now-playing picture for the BitLCD marquee.

method=command      saves the picture and asks the ALU side (launch.sh) to
                    run marquee.sh, which you point at OneSauce's BitLCD tool.
method=framebuffer  draws straight onto a framebuffer such as /dev/fb1,
                    for marquees that show up as a second screen.
"""
import os
import threading
import time

import pygame

from . import ui
from .config import DATA_DIR

MQ_DIR = os.path.join(DATA_DIR, ".marquee")


class Marquee:
    def __init__(self, cfg, fonts_factory, log=print):
        self.cfg = cfg
        self.log = log
        self.fonts_factory = fonts_factory
        self.last_key = None
        self.counter = 0
        self.lock = threading.Lock()
        self.pending = None
        self._fonts = None
        threading.Thread(target=self._worker, daemon=True).start()

    def enabled(self):
        return self.cfg.getbool("marquee", "enabled", True)

    def update(self, title, artist, kind, art_surface=None, force=False):
        if not self.enabled():
            return
        key = (title, artist, kind, art_surface is not None)
        if key == self.last_key and not force:
            return
        self.last_key = key
        # draw here (main thread: pygame text drawing isn't thread-safe),
        # save/send in the background
        try:
            surf = self.render(title, artist, kind, art_surface)
        except Exception as exc:
            self.log("marquee render: %s" % exc)
            return
        with self.lock:
            self.pending = (surf, "%s — %s" % (title, artist) if artist else (title or ""))

    def clear(self):
        """Hand the marquee back (called when the jukebox exits)."""
        if self.cfg.get("marquee", "method") == "command":
            self._request("restore", "")

    def _worker(self):
        while True:
            time.sleep(0.4)
            with self.lock:
                job, self.pending = self.pending, None
            if not job:
                continue
            try:
                self._render_and_send(*job)
            except Exception as exc:
                self.log("marquee: %s" % exc)

    def render(self, title, artist, kind, art):
        w = self.cfg.getint("marquee", "width", 1920)
        h = self.cfg.getint("marquee", "height", 360)
        if self._fonts is None or self._fonts.scale != h / 360.0:
            self._fonts = self.fonts_factory(h / 360.0)
        fonts = self._fonts
        surf = ui.vgradient((w, h), (40, 12, 60), (8, 3, 16))
        # neon frame
        pad = max(6, h // 30)
        ui.glow_rect(surf, pygame.Rect(pad, pad, w - pad * 2, h - pad * 2), ui.AMBER, h // 10, 3, glow=max(6, h // 30))
        x = pad * 4
        art_size = h - pad * 8
        if art is not None:
            img = ui.rounded_image(ui.fit_image(art, (art_size, art_size)), art_size // 12)
            if img:
                surf.blit(img, (x, pad * 4))
                x += art_size + pad * 4
        else:
            icon = {"radio": "radio", "youtube": "youtube"}.get(kind, "usb")
            ui.draw_icon(surf, icon, pygame.Rect(x, pad * 4, art_size, art_size), ui.AMBER)
            x += art_size + pad * 4
        tw = w - x - pad * 4
        label = {"radio": "ON THE RADIO", "youtube": "NOW PLAYING · YOUTUBE"}.get(kind, "NOW PLAYING")
        ui.draw_text(surf, fonts.get(46, True), label, ui.RED, (x, int(h * .16)), tw)
        ui.draw_text(surf, fonts.get(96, True), title or "", ui.WHITE, (x, int(h * .34)), tw, shadow=True)
        ui.draw_text(surf, fonts.get(60), artist or "", ui.GOLD, (x, int(h * .66)), tw)
        return surf

    def _render_and_send(self, surf, text):
        method = self.cfg.get("marquee", "method", "command")
        if method == "framebuffer":
            from .display import write_to_fb
            write_to_fb(self.cfg.get("marquee", "framebuffer", "/dev/fb1"), surf)
            return
        os.makedirs(MQ_DIR, exist_ok=True)
        tmp = os.path.join(MQ_DIR, "now.tmp.png")
        pygame.image.save(surf, tmp)
        os.replace(tmp, os.path.join(MQ_DIR, "now.png"))
        self._request("show", text)

    def _request(self, action, text):
        """launch.sh (outside the jukebox sandbox) watches this file."""
        try:
            os.makedirs(MQ_DIR, exist_ok=True)
            self.counter += 1
            tmp = os.path.join(MQ_DIR, "request.tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write("%s %d\n%s\n" % (action, self.counter, text.replace("\n", " ")))
            os.replace(tmp, os.path.join(MQ_DIR, "request.txt"))
        except OSError as exc:
            self.log("marquee request failed: %s" % exc)
