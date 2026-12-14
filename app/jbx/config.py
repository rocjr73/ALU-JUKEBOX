"""Settings, favorites and other small saved files.

Everything the jukebox saves lives next to launch.sh on the USB stick
(inside the chroot that folder is mounted at /jukebox), so it survives
reboots and you can edit it on a PC.
"""
import configparser
import json
import os
import threading

DATA_DIR = os.environ.get(
    "JUKEBOX_DATA",
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")),
)
TMP_DIR = os.environ.get("JUKEBOX_TMP", "/tmp/jukebox")

DEFAULTS = {
    "ui": {
        "title": "ALU JUKEBOX",
        "idle_seconds": "90",          # switch to full-screen Now Playing after this
        "clock": "yes",
        "timezone": "EST5EDT,M3.2.0,M11.1.0",
        "fps": "30",
        "bubbles": "yes",              # bubbles rising in the side tubes
    },
    "display": {
        # auto | sdl | fbdev | window (window = testing on a PC)
        "backend": "auto",
        "fbdev": "/dev/fb0",
        "sdl_driver": "kmsdrm",
    },
    "audio": {
        "device": "auto",              # mpv audio device, e.g. alsa/default or alsa/hw:0,0
        "ffmpeg_device": "default",    # ALSA name used by the ffmpeg video fallback
        "volume": "70",
    },
    "youtube": {
        "mode": "video",               # video | audio
        "quality": "480",              # max video height
        "video_backend": "auto",       # auto | mpv-drm | mpv-gpu | ffmpeg-fbdev
        "detected_backend": "",
        "autoplay": "yes",             # keep playing the next search result
        "results": "25",
        # auto = use the JavaScript engines found in the runtime (Node, QuickJS)
        "ytdlp_args": "auto",
    },
    "radio": {
        "country": "US",
        "state": "",
        "api_servers": "de1,de2,nl1,at1,fi1",
    },
    "library": {
        # comma separated folders as seen inside the jukebox; empty = auto
        "music_dirs": "",
    },
    "marquee": {
        "enabled": "yes",
        # command = hand the picture to marquee.sh on the ALU side
        # framebuffer = draw straight onto a framebuffer (e.g. /dev/fb1)
        "method": "command",
        "framebuffer": "/dev/fb1",
        "width": "1920",
        "height": "360",
    },
    "controls": {
        # filled in by the "Set up controls" screen
    },
}


class Config:
    def __init__(self, path=None):
        self.path = path or os.path.join(DATA_DIR, "config.ini")
        self._lock = threading.Lock()
        self.cp = configparser.ConfigParser(interpolation=None)
        self.cp.optionxform = str  # keep key case
        for sec, vals in DEFAULTS.items():
            self.cp[sec] = dict(vals)
        if os.path.exists(self.path):
            try:
                self.cp.read(self.path, encoding="utf-8")
            except Exception as exc:  # broken file: keep defaults, don't crash
                print("config: could not read %s: %s" % (self.path, exc))

    def get(self, sec, key, fallback=""):
        return self.cp.get(sec, key, fallback=fallback).strip()

    def getint(self, sec, key, fallback=0):
        try:
            return int(self.get(sec, key, str(fallback)))
        except ValueError:
            return fallback

    def getbool(self, sec, key, fallback=False):
        v = self.get(sec, key, "yes" if fallback else "no").lower()
        return v in ("1", "yes", "true", "on")

    def set(self, sec, key, value):
        with self._lock:
            if not self.cp.has_section(sec):
                self.cp.add_section(sec)
            if isinstance(value, bool):
                value = "yes" if value else "no"
            self.cp.set(sec, key, str(value))

    def section(self, sec):
        return dict(self.cp[sec]) if self.cp.has_section(sec) else {}

    def clear_section(self, sec):
        with self._lock:
            if self.cp.has_section(sec):
                self.cp.remove_section(sec)
            self.cp.add_section(sec)

    def save(self):
        with self._lock:
            tmp = self.path + ".tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as fh:
                    self.cp.write(fh)
                os.replace(tmp, self.path)
            except OSError as exc:
                print("config: save failed: %s" % exc)


class JsonList:
    """A small list saved as JSON (favorites, recent searches)."""

    def __init__(self, name, limit=500):
        self.path = os.path.join(DATA_DIR, name)
        self.limit = limit
        self.items = []
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
                if isinstance(data, list):
                    self.items = data
        except (OSError, ValueError):
            pass

    def save(self):
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.items[: self.limit], fh, indent=1)
            os.replace(tmp, self.path)
        except OSError as exc:
            print("save %s failed: %s" % (self.path, exc))

    def push_front(self, item, key=None):
        if key:
            self.items = [i for i in self.items if key(i) != key(item)]
        else:
            self.items = [i for i in self.items if i != item]
        self.items.insert(0, item)
        del self.items[self.limit:]
        self.save()

    def remove(self, item):
        if item in self.items:
            self.items.remove(item)
            self.save()


def item_key(item):
    """Identity of a playable item, used to spot duplicates in favorites."""
    return (item.get("kind"), item.get("url") or item.get("path") or item.get("id"))


def read_my_stations():
    """stations.txt: one 'Name | URL' per line, # for comments."""
    out = []
    path = os.path.join(DATA_DIR, "stations.txt")
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "|" not in line:
                    continue
                name, url = [p.strip() for p in line.split("|", 1)]
                if url.startswith(("http://", "https://")):
                    out.append({"kind": "radio", "title": name, "url": url,
                                "subtitle": "My station"})
    except OSError:
        pass
    return out
