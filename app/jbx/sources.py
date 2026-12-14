"""Where music comes from: internet radio (radio-browser.info), YouTube
(through yt-dlp) and music files on USB drives."""
import json
import os
import random
import re
import socket
import subprocess
import urllib.parse
import urllib.request

UA = "ALUJukebox/1.0 (AtGames Legends Ultimate)"
AUDIO_EXT = {".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wav", ".wma", ".mka"}
YTDLP = os.environ.get("JUKEBOX_YTDLP", "/usr/local/bin/yt-dlp")


def http_json(url, timeout=12):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def http_bytes(url, timeout=12, limit=4 * 1024 * 1024):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(limit)


def online(timeout=3):
    for host in (("1.1.1.1", 53), ("8.8.8.8", 53)):
        try:
            socket.create_connection(host, timeout=timeout).close()
            return True
        except OSError:
            continue
    return False


# ---------------------------------------------------------------- radio
US_STATES = [
    "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado",
    "Connecticut", "Delaware", "District of Columbia", "Florida", "Georgia",
    "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky",
    "Louisiana", "Maine", "Maryland", "Massachusetts", "Michigan", "Minnesota",
    "Mississippi", "Missouri", "Montana", "Nebraska", "Nevada", "New Hampshire",
    "New Jersey", "New Mexico", "New York", "North Carolina", "North Dakota",
    "Ohio", "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island",
    "South Carolina", "South Dakota", "Tennessee", "Texas", "Utah", "Vermont",
    "Virginia", "Washington", "West Virginia", "Wisconsin", "Wyoming",
    "Puerto Rico",
]

GENRES = [
    "Classic Rock", "Rock", "Pop", "Top 40", "Country", "Oldies", "50s", "60s",
    "70s", "80s", "90s", "Hip Hop", "R&B", "Soul", "Motown", "Jazz", "Blues",
    "Classical", "Dance", "Electronic", "Disco", "Metal", "Alternative",
    "Indie", "Reggae", "Latin", "Gospel", "Christmas", "Lofi", "Ambient",
    "Chillout", "Soundtracks", "Video Game", "Talk", "News", "Sports",
]


class RadioBrowser:
    def __init__(self, servers="de1,de2,nl1,at1,fi1"):
        self.servers = [s.strip() for s in servers.split(",") if s.strip()]
        random.shuffle(self.servers)

    def _get(self, path, params=None):
        q = ("?" + urllib.parse.urlencode(params)) if params else ""
        last = None
        for s in list(self.servers):
            url = "https://%s.api.radio-browser.info%s%s" % (s, path, q)
            try:
                return http_json(url)
            except Exception as exc:
                last = exc
                # move the failing server to the back of the line
                self.servers.remove(s)
                self.servers.append(s)
        raise RuntimeError("Radio directory unreachable (%s)" % last)

    @staticmethod
    def to_item(st):
        bits = []
        if st.get("state"):
            bits.append(st["state"])
        elif st.get("country"):
            bits.append(st["country"])
        tags = (st.get("tags") or "").split(",")[:3]
        if tags and tags[0]:
            bits.append(", ".join(t.strip() for t in tags if t.strip()))
        right = ""
        if st.get("bitrate"):
            right = "%sk %s" % (st["bitrate"], (st.get("codec") or "").upper())
        return {
            "kind": "radio",
            "title": (st.get("name") or "Station").strip(),
            "subtitle": " · ".join(bits),
            "right": right,
            "url": st.get("url_resolved") or st.get("url"),
            "art": st.get("favicon") or "",
            "id": st.get("stationuuid", ""),
        }

    def _stations(self, params):
        base = {"hidebroken": "true", "order": "clickcount", "reverse": "true", "limit": "150"}
        base.update(params)
        seen, out = set(), []
        for st in self._get("/json/stations/search", base):
            url = st.get("url_resolved") or st.get("url")
            if not url or url in seen:
                continue
            seen.add(url)
            out.append(self.to_item(st))
        return out

    def top(self):
        return self._stations({"limit": "120"})

    def by_genre(self, tag):
        return self._stations({"tag": tag.lower()})

    def search(self, name):
        return self._stations({"name": name, "limit": "100"})

    def by_country(self, code):
        return self._stations({"countrycode": code, "limit": "200"})

    def local(self, code, state):
        return self._stations({"countrycode": code, "state": state, "limit": "250"})

    def countries(self):
        data = self._get("/json/countries", {"order": "stationcount", "reverse": "true", "hidebroken": "true"})
        return [{"title": c["name"], "code": c.get("iso_3166_1", ""), "right": "%d" % c.get("stationcount", 0)}
                for c in data if c.get("name") and c.get("stationcount", 0) > 5]

    def states(self, country_name):
        data = self._get("/json/states/%s/" % urllib.parse.quote(country_name),
                         {"order": "stationcount", "reverse": "true", "hidebroken": "true"})
        return [s["name"] for s in data if s.get("name") and s.get("stationcount", 0) > 0]

    def count_click(self, uuid):
        if uuid:
            try:
                self._get("/json/url/%s" % uuid)
            except Exception:
                pass


# ---------------------------------------------------------------- youtube
def ytdlp_env(cfg):
    env = dict(os.environ)
    args = cfg.get("youtube", "ytdlp_args", "auto")
    if args == "auto":
        parts = []
        for name, path in (("node", "/opt/node/bin/node"), ("quickjs", "/usr/bin/qjs")):
            if os.path.exists(path):
                parts.append("--js-runtimes %s:%s" % (name, path))
        args = " ".join(parts)
    env["YTDLP_EXTRA"] = args
    return env


def youtube_search(cfg, query, count=25):
    cmd = [YTDLP, "--flat-playlist", "-J", "--no-warnings", "--ignore-errors",
           "ytsearch%d:%s" % (count, query)]
    res = subprocess.run(cmd, capture_output=True, timeout=90, env=ytdlp_env(cfg))
    if res.returncode != 0 and not res.stdout:
        err = res.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(err[-1] if err else "YouTube search failed")
    data = json.loads(res.stdout.decode("utf-8", "replace"))
    out = []
    for e in data.get("entries") or []:
        vid = e.get("id")
        if not vid or len(vid) != 11:
            continue  # skip channels/playlists
        dur = e.get("duration")
        out.append({
            "kind": "youtube",
            "id": vid,
            "title": e.get("title") or vid,
            "subtitle": e.get("channel") or e.get("uploader") or "",
            "right": fmt_time(dur) if dur else ("LIVE" if e.get("live_status") == "is_live" else ""),
            "url": "https://www.youtube.com/watch?v=%s" % vid,
            "art": "https://i.ytimg.com/vi/%s/mqdefault.jpg" % vid,
        })
    return out


def youtube_direct_url(cfg, url, height):
    """One combined audio+video URL, for the ffmpeg video fallback."""
    fmt = "18/best[height<=%d][vcodec!=none][acodec!=none]/best" % height
    res = subprocess.run([YTDLP, "-f", fmt, "-g", "--no-warnings", url],
                         capture_output=True, timeout=90, env=ytdlp_env(cfg))
    lines = res.stdout.decode().strip().splitlines()
    if not lines:
        err = res.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(err[-1] if err else "Could not get video link")
    return lines[0]


def fmt_time(sec):
    try:
        sec = int(sec)
    except (TypeError, ValueError):
        return ""
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


# ---------------------------------------------------------------- local files
def _natkey(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def default_music_roots():
    """Look for music folders on the jukebox USB and any other USB drive."""
    roots = []
    candidates = ["/media/usb"]
    for parent in ("/host/mnt", "/host/media", "/host/run/media"):
        try:
            for name in sorted(os.listdir(parent)):
                candidates.append(os.path.join(parent, name))
        except OSError:
            pass
    for base in candidates:
        for sub in ("Music", "music", "MP3", "mp3", "Jukebox", "jukebox-music"):
            p = os.path.join(base, sub)
            if os.path.isdir(p) and p not in roots:
                roots.append(p)
    # whole drives too, so loose files are reachable
    for base in candidates:
        if os.path.isdir(base) and base not in roots and not base.endswith("/media/usb"):
            roots.append(base)
    if os.path.isdir("/media/usb") and "/media/usb" not in roots:
        roots.append("/media/usb")
    return roots


def pretty_name(fname):
    stem = os.path.splitext(fname)[0].replace("_", " ").strip()
    nice = re.sub(r"^\d{1,3}\s*[-.)]\s*|^\d{1,3}\s+", "", stem)  # drop "01 - "
    return nice or stem


def list_folder(path):
    """Folders first, then music files, in natural order."""
    dirs, files = [], []
    try:
        entries = list(os.scandir(path))
    except OSError as exc:
        raise RuntimeError("Can't open folder: %s" % exc)
    for e in entries:
        if e.name.startswith((".", "$")) or e.name in ("System Volume Information",):
            continue
        try:
            if e.is_dir():
                dirs.append(e.name)
            elif os.path.splitext(e.name)[1].lower() in AUDIO_EXT:
                files.append(e.name)
        except OSError:
            continue
    dirs.sort(key=_natkey)
    files.sort(key=_natkey)
    return dirs, files


def file_item(path):
    return {"kind": "file", "path": path, "title": pretty_name(os.path.basename(path)),
            "subtitle": os.path.basename(os.path.dirname(path))}


def collect_tracks(path, limit=5000):
    out = []
    for root, dirs, files in os.walk(path):
        dirs[:] = sorted((d for d in dirs if not d.startswith((".", "$"))), key=_natkey)
        for f in sorted(files, key=_natkey):
            if os.path.splitext(f)[1].lower() in AUDIO_EXT:
                out.append(file_item(os.path.join(root, f)))
                if len(out) >= limit:
                    return out
    return out


def find_cover(path):
    """Embedded art first, then cover.jpg/folder.jpg next to the file.
    Returns image bytes or a file path, or None."""
    try:
        import mutagen
        mf = mutagen.File(path)
        if mf is not None:
            tags = getattr(mf, "tags", None)
            if tags is not None:
                for k in list(tags.keys()):
                    if str(k).startswith("APIC"):
                        return tags[k].data
                if "covr" in tags and tags["covr"]:
                    return bytes(tags["covr"][0])
            pics = getattr(mf, "pictures", None)
            if pics:
                return pics[0].data
    except Exception:
        pass
    folder = os.path.dirname(path)
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    lower = {n.lower(): n for n in names}
    for want in ("cover.jpg", "folder.jpg", "front.jpg", "cover.png", "folder.png", "albumart.jpg"):
        if want in lower:
            return os.path.join(folder, lower[want])
    return None


def read_tags(path):
    try:
        import mutagen
        mf = mutagen.File(path, easy=True)
        if mf and mf.tags:
            t = mf.tags
            return {"title": (t.get("title") or [""])[0], "artist": (t.get("artist") or [""])[0],
                    "album": (t.get("album") or [""])[0]}
    except Exception:
        pass
    return {}
