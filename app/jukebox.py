#!/usr/bin/env python3
"""ALU Jukebox — internet radio, local radio, YouTube and USB music for the
AtGames Legends Ultimate running OneSauce.

Started by launch.sh inside its own small Linux sandbox (runtime.sqfs).
On a PC you can try it with:  JUKEBOX_WINDOW=1 python3 app/jukebox.py
"""
import math
import os
import queue
import subprocess
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame  # noqa: E402

from jbx import inputdev as I  # noqa: E402
from jbx import sources, ui  # noqa: E402
from jbx.config import Config, JsonList, DATA_DIR, TMP_DIR, item_key, read_my_stations  # noqa: E402
from jbx.display import Display  # noqa: E402
from jbx.marquee import Marquee  # noqa: E402
from jbx.player import Player  # noqa: E402
from jbx.screens import (HomeScreen, KeyboardScreen, LearnScreen, ListScreen, MenuOverlay,  # noqa: E402
                         MessageOverlay, NowPlayingScreen, local_ip, mpv_audio_devices)

VERSION = "1.0.0"

# pygame key -> Linux key code, for trying it on a PC
PG_KEYS = {
    pygame.K_UP: 103, pygame.K_DOWN: 108, pygame.K_LEFT: 105, pygame.K_RIGHT: 106,
    pygame.K_RETURN: 28, pygame.K_KP_ENTER: 96, pygame.K_ESCAPE: 1, pygame.K_BACKSPACE: 14,
    pygame.K_TAB: 15, pygame.K_SPACE: 57, pygame.K_PAGEUP: 104, pygame.K_PAGEDOWN: 109,
    pygame.K_LSHIFT: 42, pygame.K_RSHIFT: 54, pygame.K_F5: 63,
}
_REV = {}
for _code, (_lo, _hi) in I.CHARMAP.items():
    _REV.setdefault(_lo, _code)


def log(msg):
    sys.stdout.write("%s %s\n" % (time.strftime("%H:%M:%S"), msg))
    sys.stdout.flush()


class App:
    def __init__(self):
        os.makedirs(TMP_DIR, exist_ok=True)
        self.cfg = Config()
        os.environ["TZ"] = self.cfg.get("ui", "timezone", "UTC")
        try:
            time.tzset()
        except AttributeError:
            pass
        self.posts = queue.Queue()
        pygame.font.init()
        self.display = Display(self.cfg, log)
        self.W, self.H = self.display.size
        self.s = min(self.W / 1600.0, self.H / 1080.0)  # 16:9 and 4:3/5:4 screens
        self.fonts = ui.Fonts(self.s)
        self.title_h = int(150 * self.s)
        self.bar_h = int(150 * self.s)
        self.cabinet = ui.Cabinet((self.W, self.H), self.s, self.title_h, self.bar_h)
        self.background = self.cabinet.surface
        self.margin = self.cabinet.window.x + int(30 * self.s)
        self.bubbles = ui.Bubbles(self.cabinet) if self.cfg.getbool("ui", "bubbles", True) else None
        self.last_bubbles = 0
        self.input = I.InputManager(I.mapping_from_config(self.cfg.section("controls")), log)
        self.images = ui.ImageCache(self.post)
        self.player = Player(self.cfg, log, self.post)
        self.player.on_video_start = self.video_start
        self.player.on_video_end = self.video_end
        self.player.on_change = self.player_changed
        self.player.on_fb_info = self.display.fb_pix_fmt
        self.marquee = Marquee(self.cfg, ui.Fonts, log)
        self.favorites = JsonList("favorites.json")
        self.recent = JsonList("recent_searches.json", limit=30)
        self.radio = sources.RadioBrowser(self.cfg.get("radio", "api_servers"))
        self.stack = [HomeScreen(self)]
        self.running = True
        self.dirty = True
        self.last_full = 0
        self.last_anim = 0
        self.last_input = time.time()
        self.toast_text, self.toast_until = "", 0
        self.is_online = None
        self.video_mode = False
        self.marquee_art_sent = False
        threading.Thread(target=self._net_watch, daemon=True).start()
        if not self.cfg.section("controls"):
            self.push(LearnScreen(self, first_run=True))

    # ------------------------------------------------------------------ plumbing
    def post(self, fn):
        self.posts.put(fn)

    def redraw(self):
        self.dirty = True

    def run_bg(self, fn, ok=None, fail=None):
        def work():
            try:
                res = fn()
            except Exception as exc:
                log("background job failed: %s" % exc)
                if fail:
                    self.post(lambda: fail(exc))
                return
            if ok:
                self.post(lambda: ok(res))
        threading.Thread(target=work, daemon=True).start()

    def push(self, screen):
        self.stack.append(screen)
        screen.enter()
        self.dirty = True

    def pop(self):
        if len(self.stack) > 1:
            self.stack.pop()
            if self.stack[-1].__class__.__name__ != "LearnScreen":
                self.input.capture = False
            self.stack[-1].resume()
        self.dirty = True

    def home(self):
        while len(self.stack) > 1:
            self.pop()

    @property
    def top(self):
        return self.stack[-1]

    def toast(self, text, secs=3.0):
        self.toast_text, self.toast_until = text, time.time() + secs
        self.dirty = True

    def _net_watch(self):
        while self.running:
            st = sources.online()
            if st != self.is_online:
                self.is_online = st
                self.post(self.redraw)
            time.sleep(20)

    # ------------------------------------------------------------------ player hooks
    def video_start(self):
        self.video_mode = True
        self.display.release()

    def video_end(self):
        self.video_mode = False
        self.display.reacquire()
        self.dirty = True

    def player_changed(self):
        self.dirty = True
        self.marquee_art_sent = False
        self.update_marquee()

    def art_key(self, item):
        if not item:
            return None
        if item.get("kind") == "file":
            return ("cover", item.get("path"))
        return item.get("art") or None

    def current_art(self, size):
        return self.images.get(self.art_key(self.player.item), size)

    def update_marquee(self):
        p = self.player
        if not p.item or p.status == "stopped":
            return
        art = self.images.get(self.art_key(p.item), (512, 512))
        self.marquee.update(p.title or p.item.get("title", ""), p.artist, p.item.get("kind"), art)
        self.marquee_art_sent = art is not None

    def change_volume(self, delta):
        self.player.set_volume(self.player.volume + delta)
        self.toast("Volume %d%%" % self.player.volume, 1.2)

    # ------------------------------------------------------------------ sections
    def open_section(self, key):
        getattr(self, "open_" + key)()

    def open_now_playing(self):
        self.push(NowPlayingScreen(self))

    def open_exit(self):
        self.confirm_exit()

    def confirm_exit(self):
        self.push(MenuOverlay(self, "Leave the jukebox?", [
            ("Exit to OneSauce", self.quit),
            ("Keep listening", None),
        ]))

    def quit(self):
        self.running = False

    # ---- item actions shared by every list
    def item_menu(self, screen, item, idx, extra=None):
        fav = any(item_key(f) == item_key(item) for f in self.favorites.items)
        opts = list(extra or [])
        opts += [
            ("Play now", lambda: self.player.play_now(item)),
            ("Play next", lambda: (self.player.enqueue(item, next_up=True), self.toast("Playing next"))),
            ("Add to queue", lambda: (self.player.enqueue(item), self.toast("Added to queue"))),
        ]
        if item.get("kind") == "youtube":
            opts.insert(0, ("Play as audio only", lambda: self.player.play_now(dict(item, audio_only=True))))
        if fav:
            opts.append(("Remove from favorites", lambda: self.remove_fav(item, screen)))
        else:
            opts.append(("Add to favorites", lambda: self.add_fav(item)))
        self.push(MenuOverlay(self, item.get("title", "Options"), opts))

    def add_fav(self, item):
        clean = {k: v for k, v in item.items() if not k.startswith("_") and k not in ("action", "playing")}
        self.favorites.push_front(clean, key=item_key)
        self.toast("Saved to favorites")

    def remove_fav(self, item, screen=None):
        self.favorites.items = [f for f in self.favorites.items if item_key(f) != item_key(item)]
        self.favorites.save()
        if isinstance(screen, ListScreen) and screen.title == "Favorites":
            screen.items = list(self.favorites.items)
            screen.sel = min(screen.sel, max(0, len(screen.items) - 1))
        self.toast("Removed from favorites")

    def play_from_list(self, screen, item, idx):
        playable = [i for i in screen.items if not i.get("action") and i.get("kind")]
        try:
            start = playable.index(item)
        except ValueError:
            playable, start = [item], 0
        self.player.play_list(playable, start)
        self.toast("Playing: %s" % item.get("title", ""), 2)

    def station_list(self, title, loader):
        return ListScreen(self, title, loader=loader, on_ok=self.play_from_list, on_menu=self.item_menu,
                          thumbs=True, icon="radio", empty="No stations found")

    # ---- local radio
    def open_local_radio(self):
        country = self.cfg.get("radio", "country", "US")
        state = self.cfg.get("radio", "state", "")
        if not state:
            self.pick_location(then_open=True)
            return

        def load():
            items = [{"title": "Change location  (%s, %s)" % (state, country), "icon": "local",
                      "action": lambda: self.pick_location(then_open=False)}]
            items += [dict(st, icon="star") for st in read_my_stations()]
            try:
                items += self.radio.local(country, state)
            except Exception as exc:
                items.append({"title": "Couldn't reach the radio directory", "subtitle": str(exc),
                              "action": lambda: None})
            return items
        self.push(self.station_list("Local Radio · %s" % state, load))

    def pick_location(self, then_open=False):
        country = self.cfg.get("radio", "country", "US")

        def choose_state(name):
            self.cfg.set("radio", "state", name)
            self.cfg.save()
            # close the pickers (and an old Local Radio list) then show the new one
            while isinstance(self.top, ListScreen) and (self.top.title.startswith("Where are you")
                                                        or self.top.title.startswith("Local Radio")):
                self.pop()
            if isinstance(self.top, ListScreen) and self.top.title == "Settings":
                self._refresh_settings()
                self.toast("Local radio: %s" % name)
            else:
                self.open_local_radio()

        def states_loader():
            if country.upper() == "US":
                return [{"title": n, "icon": "local", "action": (lambda n=n: choose_state(n))}
                        for n in sources.US_STATES]
            cname = next((c["title"] for c in self.radio.countries() if c["code"].upper() == country.upper()),
                         country)
            return [{"title": n, "icon": "local", "action": (lambda n=n: choose_state(n))}
                    for n in sorted(self.radio.states(cname))]

        def choose_country():
            def set_country(code, name):
                self.cfg.set("radio", "country", code)
                self.cfg.set("radio", "state", "")
                self.cfg.save()
                self.pop()
                self.pop()
                self.pick_location(then_open)
            self.push(ListScreen(self, "Pick your country", loader=lambda: [
                {"title": c["title"], "right": c["right"], "icon": "globe",
                 "action": (lambda c=c: set_country(c["code"], c["title"]))} for c in self.radio.countries()]))

        scr = ListScreen(self, "Where are you? (%s)" % country, loader=lambda: (
            [{"title": "Different country…", "icon": "globe", "action": choose_country}] + states_loader()),
            icon="local")
        self.push(scr)

    # ---- internet radio
    def open_internet_radio(self):
        def genre_list():
            return [{"title": g, "icon": "radio",
                     "action": (lambda g=g: self.push(self.station_list("Radio · %s" % g,
                                                                        lambda: self.radio.by_genre(g))))}
                    for g in sources.GENRES]

        def search():
            self.push(KeyboardScreen(self, "Search stations by name", lambda q: self.push(
                self.station_list("Stations: %s" % q, lambda: self.radio.search(q)))))

        def countries():
            self.push(ListScreen(self, "Radio by country", loader=lambda: [
                {"title": c["title"], "right": c["right"], "icon": "globe",
                 "action": (lambda c=c: self.push(self.station_list("Radio · %s" % c["title"],
                                                                    lambda: self.radio.by_country(c["code"]))))}
                for c in self.radio.countries()]))

        items = [
            {"title": "Top stations worldwide", "icon": "globe",
             "action": lambda: self.push(self.station_list("Top stations", self.radio.top))},
            {"title": "Browse by genre", "icon": "radio",
             "action": lambda: self.push(ListScreen(self, "Genres", items=genre_list()))},
            {"title": "Search by station name", "icon": "search", "action": search},
            {"title": "Browse by country", "icon": "globe", "action": countries},
            {"title": "My stations (stations.txt)", "icon": "star",
             "action": lambda: self.push(ListScreen(
                 self, "My stations", items=read_my_stations(), on_ok=self.play_from_list,
                 on_menu=self.item_menu, icon="radio",
                 empty="Add 'Name | URL' lines to jukebox/stations.txt on the USB"))},
        ]
        self.push(ListScreen(self, "Internet Radio", items=items, icon="radio"))

    # ---- youtube
    def open_youtube(self):
        def menu_items():
            items = [{"title": "New search", "icon": "search", "action": self.youtube_search_prompt}]
            for q in self.recent.items:
                items.append({"title": q, "subtitle": "Recent search", "icon": "youtube",
                              "action": (lambda q=q: self.youtube_results(q))})
            if self.recent.items:
                items.append({"title": "Clear search history", "icon": "power", "action": self.clear_recent})
            return items
        scr = ListScreen(self, "YouTube", items=menu_items(), icon="youtube")
        scr.resume = lambda: setattr(scr, "items", menu_items())
        self.push(scr)

    def clear_recent(self):
        self.recent.items = []
        self.recent.save()
        self.top.items = self.top.items[:1]
        self.top.sel = 0

    def youtube_search_prompt(self):
        self.push(KeyboardScreen(self, "Search YouTube", self.youtube_results))

    def youtube_results(self, q):
        self.recent.push_front(q)
        n = self.cfg.getint("youtube", "results", 25)
        self.push(ListScreen(self, "YouTube: %s" % q, loader=lambda: sources.youtube_search(self.cfg, q, n),
                             on_ok=self.play_from_list, on_menu=self.item_menu, thumbs=True, icon="youtube",
                             empty="No results"))

    # ---- usb music
    def open_usb(self):
        dirs = [d.strip() for d in self.cfg.get("library", "music_dirs", "").split(",") if d.strip()]
        roots = [d for d in dirs if os.path.isdir(d)] or sources.default_music_roots()
        if not roots:
            self.push(MessageOverlay(self, "No USB music found", [
                "Put a 'Music' folder on a USB drive", "and plug it into the ALU."]))
            return
        if len(roots) == 1:
            self.open_folder(roots[0])
            return
        items = [{"title": self.pretty_root(r), "subtitle": r, "icon": "folder",
                  "action": (lambda r=r: self.open_folder(r))} for r in roots]
        self.push(ListScreen(self, "USB Music", items=items, icon="folder"))

    @staticmethod
    def pretty_root(path):
        if path.startswith("/media/usb"):
            rest = path[len("/media/usb"):].strip("/")
            return "Jukebox USB" + (" › " + rest if rest else "")
        return path.replace("/host/", "").replace("/", " › ").strip(" ›")

    def open_folder(self, path):
        def load():
            dirs, files = sources.list_folder(path)
            items = []
            if files or dirs:
                items.append({"title": "Play everything here", "icon": "play",
                              "action": lambda: self.play_folder(path, False)})
                items.append({"title": "Shuffle everything here", "icon": "shuffle",
                              "action": lambda: self.play_folder(path, True)})
            for d in dirs:
                full = os.path.join(path, d)
                items.append({"title": d, "icon": "folder", "folder": full,
                              "action": (lambda full=full: self.open_folder(full))})
            for f in files:
                items.append(sources.file_item(os.path.join(path, f)))
            return items

        def menu(screen, item, idx):
            self.item_menu(screen, item, idx)

        name = "Jukebox USB" if path.rstrip("/") == "/media/usb" else (os.path.basename(path.rstrip("/")) or path)
        self.push(ListScreen(self, name,
                             loader=load, on_ok=self.play_from_list, on_menu=menu, icon="usb",
                             empty="No music in this folder"))

    def play_folder(self, path, shuffle):
        self.toast("Finding songs…", 2)

        def ok(tracks):
            if not tracks:
                self.toast("No music found in this folder")
                return
            self.player.play_list(tracks, 0, shuffle=shuffle)
            self.toast("Playing %d songs%s" % (len(tracks), " shuffled" if shuffle else ""))
        self.run_bg(lambda: sources.collect_tracks(path), ok, lambda e: self.toast(str(e)))

    # ---- favorites / queue
    def open_favorites(self):
        self.push(ListScreen(self, "Favorites", items=list(self.favorites.items), on_ok=self.play_from_list,
                             on_menu=self.item_menu, thumbs=True, icon="star",
                             empty="Press MENU on any song or station to save it here"))

    def open_queue(self):
        p = self.player

        def items():
            out = []
            for i, it in enumerate(p.queue):
                d = dict(it)
                d["playing"] = i == p.index
                out.append(d)
            return out

        def ok(screen, item, idx):
            p.jump(idx)

        def menu(screen, item, idx):
            def remove():
                if p.remove_at(idx):
                    p.next()
                screen.items = items()
                screen.sel = min(screen.sel, max(0, len(screen.items) - 1))
            self.push(MenuOverlay(self, item.get("title", ""), [
                ("Play this now", lambda: p.jump(idx)),
                ("Remove from queue", remove),
                ("Add to favorites", lambda: self.add_fav(item)),
            ]))
        scr = ListScreen(self, "Queue", items=items(), on_ok=ok, on_menu=menu, thumbs=True,
                         empty="The queue is empty")
        scr.sel = max(0, p.index)
        scr.resume = lambda: setattr(scr, "items", items())
        self.push(scr)

    def player_menu(self):
        p = self.player
        rep_next = {"off": "all", "all": "one", "one": "off"}[p.repeat]
        opts = [
            ("Show the queue (%d)" % len(p.queue), self.open_queue),
            ("Shuffle: %s" % ("on" if p.shuffle else "off"), self.toggle_shuffle),
            ("Repeat: %s  → %s" % (p.repeat, rep_next), lambda: setattr(p, "repeat", rep_next)),
            ("Stop", p.stop),
            ("Clear the queue", lambda: (p.clear_queue(), self.toast("Queue cleared"))),
        ]
        if p.item:
            opts.append(("Add this to favorites", lambda: self.add_fav(p.item)))
        self.push(MenuOverlay(self, "Player", opts))

    def toggle_shuffle(self):
        p = self.player
        p.shuffle = not p.shuffle
        if p.shuffle and len(p.queue) > p.index + 2:
            import random
            rest = p.queue[p.index + 1:]
            random.shuffle(rest)
            p.queue = p.queue[:p.index + 1] + rest
        self.toast("Shuffle %s" % ("on" if p.shuffle else "off"))

    # ---- settings
    def open_settings(self):
        c = self.cfg

        def items():
            yt_mode = c.get("youtube", "mode", "video")
            vb = c.get("youtube", "video_backend", "auto")
            det = c.get("youtube", "detected_backend", "")
            return [
                {"title": "Audio output", "right": c.get("audio", "device", "auto"), "icon": "usb",
                 "action": self.pick_audio_device},
                {"title": "YouTube plays", "right": "Video" if yt_mode == "video" else "Audio only",
                 "icon": "youtube", "action": lambda: self.cycle("youtube", "mode", ["video", "audio"])},
                {"title": "YouTube video quality", "right": "%sp" % c.get("youtube", "quality", "480"),
                 "icon": "youtube", "action": lambda: self.cycle("youtube", "quality", ["360", "480", "720"])},
                {"title": "Video player", "right": vb + (" (%s)" % det if vb == "auto" and det else ""),
                 "icon": "gear", "action": lambda: self.cycle("youtube", "video_backend",
                                                              ["auto", "mpv-drm", "mpv-gpu", "ffmpeg-fbdev"])},
                {"title": "Keep playing YouTube results", "right": "On" if c.getbool("youtube", "autoplay", True)
                 else "Off", "icon": "queue",
                 "action": lambda: self.toggle("youtube", "autoplay")},
                {"title": "Local radio location",
                 "right": "%s, %s" % (c.get("radio", "state") or "not set", c.get("radio", "country", "US")),
                 "icon": "local", "action": lambda: self.pick_location(False)},
                {"title": "Marquee now-playing", "right": "On" if c.getbool("marquee", "enabled", True) else "Off",
                 "icon": "star", "action": lambda: self.toggle("marquee", "enabled")},
                {"title": "Test the marquee", "icon": "star", "action": self.test_marquee},
                {"title": "Set up controls", "icon": "gear", "action": lambda: self.push(LearnScreen(self))},
                {"title": "Update YouTube engine", "subtitle": "Fixes YouTube when it stops working",
                 "icon": "youtube", "action": self.update_ytdlp},
                {"title": "Screen mode (next start)", "right": c.get("display", "backend", "auto"), "icon": "gear",
                 "action": lambda: self.cycle("display", "backend", ["auto", "sdl", "fbdev"])},
                {"title": "Network", "right": ("Online · %s" % local_ip()) if self.is_online else "Offline",
                 "icon": "globe", "action": lambda: None},
                {"title": "About", "right": "ALU Jukebox %s" % VERSION, "icon": "note",
                 "action": lambda: self.push(MessageOverlay(self, "ALU Jukebox %s" % VERSION, [
                     "Screen: %s %dx%d" % (self.display.backend, self.W, self.H),
                     "Settings: jukebox/config.ini on the USB",
                     "Log: jukebox/jukebox.log"]))},
                {"title": "Exit jukebox", "icon": "power", "action": self.confirm_exit},
            ]
        scr = ListScreen(self, "Settings", items=items(), icon="gear")
        self._settings = (scr, items)
        scr.resume = lambda: setattr(scr, "items", items())
        self.push(scr)

    def _refresh_settings(self):
        scr, items = getattr(self, "_settings", (None, None))
        if scr is not None:
            scr.items = items()

    def cycle(self, sec, key, values):
        cur = self.cfg.get(sec, key, values[0])
        nxt = values[(values.index(cur) + 1) % len(values)] if cur in values else values[0]
        self.cfg.set(sec, key, nxt)
        self.cfg.save()
        self._refresh_settings()

    def toggle(self, sec, key):
        self.cfg.set(sec, key, not self.cfg.getbool(sec, key, True))
        self.cfg.save()
        self._refresh_settings()

    def pick_audio_device(self):
        def load():
            devs = mpv_audio_devices()
            out = [{"title": "Automatic", "subtitle": "auto", "icon": "usb",
                    "action": lambda: self._set_audio("auto")}]
            for name, desc in devs:
                out.append({"title": desc or name, "subtitle": name, "icon": "usb",
                            "action": (lambda n=name: self._set_audio(n))})
            return out
        self.push(ListScreen(self, "Audio output", loader=load, icon="usb"))

    def _set_audio(self, name):
        self.cfg.set("audio", "device", name)
        self.cfg.save()
        self.pop()
        self._refresh_settings()
        self.toast("Audio output: %s (applies to the next song)" % name)

    def test_marquee(self):
        if not self.cfg.getbool("marquee", "enabled", True):
            self.toast("Turn the marquee on first")
            return
        self.marquee.update("ALU Jukebox", "Marquee test · %s" % time.strftime("%H:%M:%S"), "file", None,
                            force=True)
        self.toast("Sent a test picture to the marquee")

    def update_ytdlp(self):
        self.toast("Updating the YouTube engine… (needs internet, about a minute)", 60)
        target = os.path.join(DATA_DIR, "ytdlp")

        def work():
            res = subprocess.run([sys.executable, "-m", "pip", "install", "--no-cache-dir", "--upgrade",
                                  "--disable-pip-version-check", "--target", target, "yt-dlp", "yt-dlp-ejs"],
                                 capture_output=True, timeout=600,
                                 env=dict(os.environ, HOME=TMP_DIR, PIP_BREAK_SYSTEM_PACKAGES="1"))
            if res.returncode != 0:
                raise RuntimeError(res.stderr.decode("utf-8", "replace").strip().splitlines()[-1])
            ver = subprocess.run([sources.YTDLP, "--version"], capture_output=True, timeout=60,
                                 env=sources.ytdlp_env(self.cfg)).stdout.decode().strip()
            return ver
        self.run_bg(work, lambda v: self.toast("YouTube engine updated (%s)" % v, 5),
                    lambda e: self.toast("Update failed: %s" % e, 6))

    # ------------------------------------------------------------------ input
    def handle_input(self, ev):
        if ev.kind == "raw":
            self.top.handle(ev)
            self.dirty = True
            return
        if ev.kind == "press" and ev.action is None and ev.char is None and ev.keycode != I.KEY_BACKSPACE:
            return
        self.last_input = time.time()
        a = ev.action
        if self.video_mode:
            self.video_input(ev)
            return
        typing = isinstance(self.top, KeyboardScreen)
        if a in (I.VOLUP, I.VOLDOWN) and ev.kind in ("press", "repeat") and not (typing and ev.char):
            self.change_volume(5 if a == I.VOLUP else -5)
            return
        if a == I.PLAYPAUSE and ev.kind == "press" and not (typing and ev.char):
            self.player.toggle_pause()
            return
        if a == I.NEXT and ev.kind == "press" and not typing:
            self.player.next()
            return
        if a == I.BACK_HOLD:
            if len(self.stack) > 1:
                self.home()
            return
        if self.top.handle(ev):
            self.dirty = True

    def video_input(self, ev):
        p, a = self.player, ev.action
        if ev.kind == "release":
            return
        if a == I.BACK and ev.kind == "press":
            p.stop()
        elif a in (I.OK, I.PLAYPAUSE) and ev.kind == "press":
            p.toggle_pause()
        elif a == I.LEFT:
            p.seek(-10)
        elif a == I.RIGHT:
            p.seek(10)
        elif a in (I.UP, I.VOLUP):
            p.set_volume(p.volume + 5)
        elif a in (I.DOWN, I.VOLDOWN):
            p.set_volume(p.volume - 5)
        elif a == I.NEXT and ev.kind == "press":
            p.next()

    def pump_pygame(self):
        out = []
        if self.display.backend not in ("sdl", "window") or self.display.released:
            return out
        try:
            events = pygame.event.get()
        except pygame.error:
            return out
        for e in events:
            if e.type == pygame.QUIT:
                self.running = False
            elif e.type in (pygame.KEYDOWN, pygame.KEYUP) and self.input.pygame_fallback:
                code = PG_KEYS.get(e.key)
                if code is None and 0 < e.key < 128:
                    code = _REV.get(chr(e.key))
                if code is not None:
                    self.input.feed_key(code, e.type == pygame.KEYDOWN, out)
        return out

    # ------------------------------------------------------------------ drawing
    def draw_spinner(self, surf, center, text):
        t = time.time()
        r = int(40 * self.s)
        for i in range(10):
            ang = t * 5 + i * 0.63
            a = int(255 * (i + 1) / 10)
            x = center[0] + int(r * math.cos(ang))
            y = center[1] - int(30 * self.s) + int(r * math.sin(ang))
            pygame.draw.circle(surf, (ui.AMBER[0], int(ui.AMBER[1] * a / 255), 40), (x, y), int(7 * self.s))
        ui.draw_text(surf, self.fonts.get(34), text, ui.GREY, (center[0], center[1] + int(50 * self.s)),
                     anchor="center")
        self._spinning = True

    def draw_header(self, surf):
        s = self.s
        title = self.cfg.get("ui", "title", "ALU JUKEBOX")
        f = self.fonts.get(54, True, serif=True)
        tw = f.size(title)[0]
        plate = pygame.Rect(0, 0, tw + int(110 * s), int(84 * s))
        plate.center = (self.W // 2, int(self.title_h * 0.62))
        pygame.draw.rect(surf, (120, 16, 24), plate, border_radius=plate.h // 2)
        ui.chrome_rect(surf, plate, plate.h // 2, max(3, int(6 * s)))
        ui.draw_text(surf, f, title, ui.CREAM_LIT, plate.center, anchor="center", shadow=True)
        y = plate.centery
        if self.cfg.getbool("ui", "clock", True):
            ui.draw_text(surf, self.fonts.get(36, True), time.strftime("%I:%M %p").lstrip("0"), ui.CREAM_LIT,
                         (plate.right + int(40 * s), y), anchor="midleft", shadow=True)
        col = ui.TEAL if self.is_online else (ui.RED if self.is_online is False else ui.DIM)
        r = ui.draw_text(surf, self.fonts.get(28, True), "Online" if self.is_online else "Offline", col,
                         (plate.x - int(40 * s), y), anchor="midright", shadow=True)
        pygame.draw.circle(surf, col, (r.x - int(16 * s), y), int(9 * s))

    def bar_panel(self):
        s, cab = self.s, self.cabinet
        return pygame.Rect(cab.side + int(26 * s), self.H - self.bar_h + int(18 * s),
                           self.W - 2 * (cab.side + int(26 * s)), self.bar_h - int(36 * s))

    def draw_bar(self, surf):
        s, p = self.s, self.player
        r = self.bar_panel()
        shade = pygame.Surface(r.size, pygame.SRCALPHA)
        pygame.draw.rect(shade, (18, 6, 6, 225), shade.get_rect(), border_radius=int(18 * s))
        surf.blit(shade, r)
        ui.chrome_rect(surf, r, int(18 * s), max(3, int(6 * s)))
        hints = self.top.hints()
        f = self.fonts.get(24, True)
        fl = self.fonts.get(24)

        def hints_w(hs):
            return sum(f.size(k)[0] + fl.size(l)[0] + int(64 * s) for k, l in hs)
        while len(hints) > 2 and hints_w(hints) > r.w * 0.55:
            hints = hints[:-1]  # small screens: keep the most important hints
        hx = r.right - int(26 * s)
        for key, label in reversed(hints):
            lr = ui.draw_text(surf, self.fonts.get(24), label, ui.CREAM, (hx, r.y + int(22 * s)), anchor="topright")
            kr = f.size(key)
            box = pygame.Rect(0, 0, kr[0] + int(18 * s), kr[1] + int(6 * s))
            box.topright = (lr.x - int(10 * s), r.y + int(19 * s))
            pygame.draw.rect(surf, ui.CREAM_LIT, box, border_radius=int(6 * s))
            ui.draw_text(surf, f, key, ui.STRIP_RED, box.center, anchor="center")
            hx = box.x - int(26 * s)
        x0 = r.x + int(18 * s)
        if not p.item or p.status == "stopped":
            ui.draw_text(surf, self.fonts.get(30, serif=True), "Select a record to play", ui.CREAM,
                         (x0, r.centery + int(14 * s)), anchor="midleft")
            return
        asz = r.h - int(24 * s)
        arect = pygame.Rect(x0, r.y + int(12 * s), asz, asz)
        art = self.current_art((asz, asz))
        if art is not None:
            surf.blit(ui.rounded_image(art, int(8 * s)), arect)
        else:
            pygame.draw.rect(surf, ui.STRIP_RED, arect, border_radius=int(8 * s))
            ui.draw_icon(surf, "pause" if p.status == "paused" else "play", arect.inflate(-asz // 3, -asz // 3),
                         ui.CREAM_LIT)
        x = arect.right + int(20 * s)
        tw = max(int(200 * s), min(int(r.w * 0.46), hx - x - int(10 * s)))
        state = {"loading": "Loading… ", "paused": "Paused · ", "error": "Problem · "}.get(p.status, "")
        ui.draw_text(surf, self.fonts.get(32, True), state + (p.title or ""), ui.CREAM_LIT,
                     (x, r.y + int(r.h * 0.40)), tw, anchor="midleft")
        sub = p.message if p.status == "error" else p.artist
        ui.draw_text(surf, self.fonts.get(26, serif=True), sub or "", ui.RED if p.status == "error" else ui.GOLD,
                     (x, r.y + int(r.h * 0.74)), tw, anchor="midleft")
        if p.duration > 0:
            pr = pygame.Rect(x, r.bottom - int(10 * s), tw, int(5 * s))
            pygame.draw.rect(surf, (70, 30, 30), pr)
            pygame.draw.rect(surf, ui.AMBER, (pr.x, pr.y, int(pr.w * min(1, p.pos / p.duration)), pr.h))

    def draw_toast(self, surf):
        if time.time() > self.toast_until:
            return
        f = self.fonts.get(32, True)
        w = min(self.cabinet.window.w - 40, f.size(self.toast_text)[0] + int(90 * self.s))
        box = pygame.Rect(0, 0, w, int(72 * self.s))
        box.midbottom = (self.W // 2, self.cabinet.window.bottom - int(22 * self.s))
        ui.title_strip(surf, box, self.fonts, self.s, "", selected=True)
        ui.draw_text(surf, f, self.toast_text, ui.INK, box.center, w - 40, anchor="center")

    def draw(self):
        surf = self.display.surface
        surf.blit(self.background, (0, 0))
        if self.bubbles:
            self.bubbles.step(surf, self.background, 0)
        self._spinning = False
        # find the lowest screen we must draw (overlays draw over the one below)
        i = len(self.stack) - 1
        while i > 0 and self.stack[i].overlay:
            i -= 1
        base = self.stack[i]
        self.draw_header(surf)
        win = self.cabinet.window
        body = pygame.Rect(self.margin, win.y + int(26 * self.s), self.W - self.margin * 2,
                           win.h - int(52 * self.s))
        base.draw(surf, body)
        if base.show_bar or self.top.overlay:
            self.draw_bar(surf)
        elif base.hints():
            self.draw_hint_line(surf, base)
        for scr in self.stack[i + 1:]:
            scr.draw(surf, body)
        self.draw_toast(surf)
        self.display.present()
        self.dirty = False
        self.last_full = time.time()

    def draw_hint_line(self, surf, scr):
        text = "    ".join("%s: %s" % kv for kv in scr.hints())
        r = self.bar_panel()
        shade = pygame.Surface(r.size, pygame.SRCALPHA)
        pygame.draw.rect(shade, (18, 6, 6, 225), shade.get_rect(), border_radius=int(18 * self.s))
        surf.blit(shade, r)
        ui.chrome_rect(surf, r, int(18 * self.s), max(3, int(6 * self.s)))
        ui.draw_text(surf, self.fonts.get(28, True), text, ui.CREAM, r.center, r.w - 60, anchor="center")

    # ------------------------------------------------------------------ main loop
    def run(self):
        fps = max(5, self.cfg.getint("ui", "fps", 30))
        idle_limit = self.cfg.getint("ui", "idle_seconds", 90)
        last_art_check = 0
        while self.running:
            events = self.input.poll(timeout=1.0 / fps)
            events += self.pump_pygame()
            while True:
                try:
                    fn = self.posts.get_nowait()
                except queue.Empty:
                    break
                try:
                    fn()
                except Exception:
                    log("post failed:\n" + traceback.format_exc())
                self.dirty = True
            for ev in events:
                try:
                    self.handle_input(ev)
                except Exception:
                    log("input handler failed:\n" + traceback.format_exc())
            now = time.time()
            if self.video_mode or self.display.released:
                continue
            # idle → big now-playing screen
            if (idle_limit and now - self.last_input > idle_limit and self.player.status == "playing"
                    and not isinstance(self.top, (NowPlayingScreen, KeyboardScreen, LearnScreen))):
                self.push(NowPlayingScreen(self, auto=True))
            if now - last_art_check > 1.0:
                last_art_check = now
                if not self.marquee_art_sent and self.player.status in ("playing", "paused"):
                    self.update_marquee()
                if self.player.status in ("playing", "loading") or getattr(self, "_spinning", False):
                    self.dirty = True
                if int(now) % 30 == 0:
                    self.dirty = True  # clock
            top = self.top
            rects = []
            if top.animated and now - self.last_anim >= top.anim_interval:
                if top.partial_anim and not self.dirty and now - self.last_full < 1.0:
                    r = top.draw_viz(self.display.surface, now - self.last_anim)
                    if r:
                        rects.append(r)
                else:
                    self.dirty = True
                self.last_anim = now
            # bubbles rising in the side tubes
            if self.bubbles and not top.overlay and not self.dirty and now - self.last_bubbles >= 0.1:
                rects += self.bubbles.step(self.display.surface, self.background,
                                           min(0.3, now - self.last_bubbles))
                self.last_bubbles = now
            if rects and not self.dirty:
                self.display.present(rects)
                continue
            if getattr(self, "_spinning", False) and now - self.last_full > 0.1:
                self.dirty = True
            if self.toast_until and now > self.toast_until and now - self.toast_until < 0.5:
                self.dirty = True
            if self.dirty:
                try:
                    self.draw()
                except Exception:
                    log("draw failed:\n" + traceback.format_exc())
                    self.dirty = False

    def shutdown(self):
        self.running = False
        try:
            self.player.shutdown()
        except Exception:
            pass
        try:
            self.marquee.clear()
        except Exception:
            pass
        self.cfg.save()
        self.display.close()


def main():
    log("ALU Jukebox %s starting (data: %s)" % (VERSION, DATA_DIR))
    app = None
    try:
        app = App()
        app.run()
    except Exception:
        log("FATAL:\n" + traceback.format_exc())
    finally:
        if app:
            app.shutdown()
        log("bye")


if __name__ == "__main__":
    main()
