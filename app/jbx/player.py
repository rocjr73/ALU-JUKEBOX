"""Plays things with mpv (and ffmpeg as a video fallback), keeps the queue,
and reads now-playing info back over mpv's control socket."""
import json
import os
import random
import signal
import socket
import subprocess
import threading
import time

from . import sources

SOCK = os.path.join(os.environ.get("JUKEBOX_TMP", "/tmp/jukebox"), "mpv.sock")
MPV = os.environ.get("JUKEBOX_MPV", "mpv")
FFMPEG = os.environ.get("JUKEBOX_FFMPEG", "ffmpeg")


class Ipc:
    def __init__(self, path):
        self.path = path
        self.sock = None
        self.rid = 0
        self.buf = b""

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(1.0)
        s.connect(self.path)
        self.sock = s

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None
        self.buf = b""

    def command(self, *args):
        if not self.sock:
            self.connect()
        self.rid += 1
        rid = self.rid
        self.sock.sendall((json.dumps({"command": list(args), "request_id": rid}) + "\n").encode())
        deadline = time.time() + 1.5
        while time.time() < deadline:
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                try:
                    msg = json.loads(line.decode("utf-8", "replace"))
                except ValueError:
                    continue
                if msg.get("request_id") == rid:
                    if msg.get("error") not in (None, "success"):
                        return None
                    return msg.get("data")
            chunk = self.sock.recv(65536)
            if not chunk:
                raise OSError("mpv closed")
            self.buf += chunk
        return None


class Player:
    def __init__(self, cfg, log=print, post=None):
        self.cfg = cfg
        self.log = log
        self.post = post or (lambda fn: fn())
        self.lock = threading.RLock()
        self.proc = None
        self.proc_kind = None      # 'mpv' | 'ffmpeg'
        self.ipc = None
        self.item = None
        self.status = "stopped"    # stopped | loading | playing | paused | error
        self.message = ""
        self.title = ""
        self.artist = ""
        self.pos = 0.0
        self.duration = 0.0
        self.volume = cfg.getint("audio", "volume", 70)
        self.queue = []
        self.index = -1
        self.shuffle = False
        self.repeat = "off"        # off | all | one
        self.video_active = False
        self.started_at = 0
        self.gen = 0               # bumps each time something new starts
        self.on_video_start = None  # set by the app: give up the screen
        self.on_video_end = None    # take the screen back
        self.on_change = None       # now-playing info changed
        self.on_fb_info = None      # -> (ffmpeg pix_fmt, width, height)
        self.retry_radio = 0
        self._stop_evt = threading.Event()
        self.thread = threading.Thread(target=self._monitor, daemon=True)
        self.thread.start()

    # ------------------------------------------------------------ queue
    def play_list(self, items, start=0, shuffle=None):
        items = [dict(i) for i in items if i]
        if not items:
            return
        with self.lock:
            if shuffle is not None:
                self.shuffle = shuffle
            if self.shuffle and len(items) > 1:
                first = items.pop(start)
                random.shuffle(items)
                items.insert(0, first)
                start = 0
            self.queue = items
            self.index = start
        self._start(self.queue[self.index])

    def play_now(self, item):
        self.play_list([item])

    def enqueue(self, item, next_up=False):
        with self.lock:
            if not self.queue or self.status == "stopped":
                self.queue, self.index = [], -1
            if next_up and self.index >= 0:
                self.queue.insert(self.index + 1, dict(item))
            else:
                self.queue.append(dict(item))
            idle = self.status in ("stopped", "error")
            if idle:
                self.index = len(self.queue) - 1 if not next_up else max(self.index + 1, 0)
        if idle:
            self._start(self.queue[self.index])

    def jump(self, idx):
        with self.lock:
            if 0 <= idx < len(self.queue):
                self.index = idx
            else:
                return
        self._start(self.queue[idx])

    def next(self, auto=False):
        with self.lock:
            if not self.queue:
                self.stop()
                return
            if auto and self.repeat == "one":
                nxt = self.index
            else:
                nxt = self.index + 1
            if nxt >= len(self.queue):
                if self.repeat == "all" or (not auto):
                    nxt = 0 if self.repeat == "all" else None
                else:
                    nxt = None
            if nxt is None:
                self.stop()
                return
            self.index = nxt
            item = self.queue[nxt]
        self._start(item)

    def prev(self):
        with self.lock:
            if self.pos > 5 and self.item and self.item.get("kind") != "radio":
                self.seek_abs(0)
                return
            if not self.queue:
                return
            self.index = max(0, self.index - 1)
            item = self.queue[self.index]
        self._start(item)

    def clear_queue(self):
        with self.lock:
            if self.index >= 0 and self.index < len(self.queue):
                self.queue = [self.queue[self.index]]
                self.index = 0
            else:
                self.queue, self.index = [], -1

    def remove_at(self, idx):
        with self.lock:
            if 0 <= idx < len(self.queue):
                del self.queue[idx]
                if idx < self.index:
                    self.index -= 1
                elif idx == self.index:
                    self.index -= 1
                    return True  # removed the one playing
        return False

    # ------------------------------------------------------------ controls
    def _cmd(self, *args):
        try:
            if self.ipc:
                return self.ipc.command(*args)
        except (OSError, ValueError):
            pass
        return None

    def toggle_pause(self):
        if self.proc_kind == "mpv" and self.status in ("playing", "paused"):
            self._cmd("cycle", "pause")
            self.status = "paused" if self.status == "playing" else "playing"
            self._changed()
        elif self.status == "stopped" and self.queue:
            self.jump(max(self.index, 0))

    def seek(self, sec):
        if self.item and self.item.get("kind") != "radio":
            self._cmd("seek", sec, "relative")

    def seek_abs(self, sec):
        self._cmd("seek", sec, "absolute")

    def set_volume(self, vol):
        self.volume = max(0, min(130, int(vol)))
        self._cmd("set_property", "volume", self.volume)
        self.cfg.set("audio", "volume", self.volume)
        self._changed()

    def stop(self):
        with self.lock:
            self.gen += 1
            self._kill()
            self.status = "stopped"
            self.pos = self.duration = 0
        self._changed()

    def shutdown(self):
        self._stop_evt.set()
        self.stop()

    # ------------------------------------------------------------ starting
    def _changed(self):
        if self.on_change:
            self.post(self.on_change)

    def _kill(self):
        p, self.proc = self.proc, None
        if self.ipc:
            self.ipc.close()
            self.ipc = None
        if p and p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:
                p.terminate()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    p.kill()
        if self.video_active:
            self.video_active = False
            if self.on_video_end:
                self.post(self.on_video_end)

    def _audio_device(self):
        dev = self.cfg.get("audio", "device", "auto")
        return [] if dev in ("", "auto") else ["--audio-device=%s" % dev]

    def _mpv_base(self):
        return [MPV, "--no-config", "--really-quiet", "--no-terminal", "--idle=no",
                "--input-ipc-server=%s" % SOCK, "--volume=%d" % self.volume,
                "--network-timeout=20", "--msg-level=all=error"] + self._audio_device()

    def _ytdl_opts(self):
        return ["--ytdl=yes", "--script-opts=ytdl_hook-ytdl_path=%s" % sources.YTDLP]

    def _start(self, item):
        with self.lock:
            self.gen += 1
            gen = self.gen
            self._kill()
            self.item = item
            self.status = "loading"
            self.message = ""
            self.title = item.get("title", "")
            self.artist = item.get("subtitle", "")
            self.pos = self.duration = 0
            self.retry_radio = 0
        self._changed()
        threading.Thread(target=self._launch, args=(item, gen), daemon=True).start()

    def _video_wanted(self, item):
        return item.get("kind") == "youtube" and self.cfg.get("youtube", "mode", "video") == "video" \
            and not item.get("audio_only")

    def _video_backends(self):
        want = self.cfg.get("youtube", "video_backend", "auto")
        if want != "auto":
            return [want]
        found = self.cfg.get("youtube", "detected_backend", "")
        order = ["mpv-drm", "mpv-gpu", "ffmpeg-fbdev"] if os.path.exists("/dev/dri/card0") else ["ffmpeg-fbdev"]
        if found in order:
            order.remove(found)
            order.insert(0, found)
        return order

    def _launch(self, item, gen):
        kind = item.get("kind")
        try:
            os.makedirs(os.path.dirname(SOCK), exist_ok=True)
            if os.path.exists(SOCK):
                os.unlink(SOCK)
        except OSError:
            pass
        if kind == "radio":
            threading.Thread(target=lambda: sources.RadioBrowser(
                self.cfg.get("radio", "api_servers")).count_click(item.get("id")), daemon=True).start()
        if self._video_wanted(item):
            self._launch_video(item, gen)
            return
        args = self._mpv_base() + ["--no-video", "--vid=no"]
        if kind == "radio":
            args += ["--cache=yes", "--cache-secs=8", "--demuxer-readahead-secs=4"]
            target = item["url"]
        elif kind == "youtube":
            args += self._ytdl_opts() + ["--ytdl-format=bestaudio[ext=m4a]/bestaudio/best"]
            target = item["url"]
        else:
            target = item["path"]
        self._spawn(args + ["--", target], "mpv", gen, item)

    def _launch_video(self, item, gen):
        height = self.cfg.getint("youtube", "quality", 480)
        backends = item.get("_backends") or self._video_backends()
        backend = backends[0]
        item["_backend"] = backend
        item["_backends"] = backends
        if self.on_video_start:
            done = threading.Event()
            self.post(lambda: (self.on_video_start(), done.set()))
            done.wait(5)
        self.video_active = True
        env_extra = {}
        if backend in ("mpv-drm", "mpv-gpu"):
            fmt = ("bestvideo[height<=%d][vcodec^=avc1]+bestaudio[ext=m4a]/"
                   "best[height<=%d][vcodec^=avc1]/best[height<=%d]/best") % (height, height, height)
            args = self._mpv_base() + self._ytdl_opts() + [
                "--ytdl-format=%s" % fmt, "--fs", "--hwdec=auto-safe",
                "--vd-lavc-fast", "--vd-lavc-skiploopfilter=nonkey", "--framedrop=vo",
                "--osd-level=1", "--keep-open=no"]
            args += ["--vo=drm"] if backend == "mpv-drm" else ["--vo=gpu", "--gpu-context=drm"]
            self._spawn(args + ["--", item["url"]], "mpv", gen, item, env_extra)
            return
        # ffmpeg straight to the framebuffer
        try:
            direct = sources.youtube_direct_url(self.cfg, item["url"], height)
        except Exception as exc:
            self._fail(gen, "YouTube: %s" % exc)
            return
        if gen != self.gen:
            return
        pix, w, h = self.on_fb_info() if self.on_fb_info else ("bgra", 1280, 720)
        vf = ("scale=%d:%d:force_original_aspect_ratio=decrease,"
              "pad=%d:%d:(ow-iw)/2:(oh-ih)/2,format=%s") % (w, h, w, h, pix)
        vol = self.volume / 100.0
        args = [FFMPEG, "-hide_banner", "-loglevel", "error", "-re", "-i", direct,
                "-map", "0:v:0", "-vf", vf, "-f", "fbdev", self.cfg.get("display", "fbdev", "/dev/fb0"),
                "-map", "0:a:0?", "-af", "volume=%.2f" % vol, "-ac", "2",
                "-f", "alsa", self.cfg.get("audio", "ffmpeg_device", "default")]
        self._spawn(args, "ffmpeg", gen, item)

    def _spawn(self, args, kind, gen, item, env_extra=None):
        env = sources.ytdlp_env(self.cfg)
        if env_extra:
            env.update(env_extra)
        self.log("play: " + " ".join(a if len(a) < 120 else a[:117] + "..." for a in args))
        try:
            proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, env=env, start_new_session=True)
        except OSError as exc:
            self._fail(gen, "Can't start %s: %s" % (kind, exc))
            return
        with self.lock:
            if gen != self.gen:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except OSError:
                    pass
                return
            self.proc = proc
            self.proc_kind = kind
            self.started_at = time.time()
            if kind == "ffmpeg":
                self.status = "playing"
        # keep the last error lines from the player for the log
        threading.Thread(target=self._drain, args=(proc, item), daemon=True).start()
        self._changed()

    def _drain(self, proc, item):
        lines = []
        try:
            for raw in proc.stderr:
                line = raw.decode("utf-8", "replace").rstrip()
                if line:
                    lines.append(line)
                    del lines[:-8]
        except Exception:
            pass
        item["_stderr"] = lines

    def _fail(self, gen, msg):
        with self.lock:
            if gen != self.gen:
                return
            self.status = "error"
            self.message = msg
            if self.video_active:
                self.video_active = False
                if self.on_video_end:
                    self.post(self.on_video_end)
        self.log("player error: " + msg)
        self._changed()

    # ------------------------------------------------------------ monitor
    def _monitor(self):
        last_poll = 0
        while not self._stop_evt.is_set():
            time.sleep(0.15)
            with self.lock:
                proc, gen, item, kind = self.proc, self.gen, self.item, self.proc_kind
            if not proc:
                continue
            rc = proc.poll()
            if rc is not None:
                self._ended(proc, rc, gen, item)
                continue
            if kind != "mpv" or time.time() - last_poll < 0.5:
                continue
            last_poll = time.time()
            self._poll_mpv(gen, item)

    def _poll_mpv(self, gen, item):
        if not self.ipc:
            if not os.path.exists(SOCK):
                return
            ipc = Ipc(SOCK)
            try:
                ipc.connect()
            except OSError:
                return
            self.ipc = ipc
        try:
            pos = self.ipc.command("get_property", "time-pos")
            dur = self.ipc.command("get_property", "duration")
            paused = self.ipc.command("get_property", "pause")
            meta = self.ipc.command("get_property", "metadata") or {}
            mtitle = self.ipc.command("get_property", "media-title")
        except (OSError, ValueError):
            if self.ipc:
                self.ipc.close()
            self.ipc = None
            return
        if gen != self.gen:
            return
        changed = False
        low = {str(k).lower(): v for k, v in meta.items()} if isinstance(meta, dict) else {}
        if item.get("kind") == "radio":
            icy = low.get("icy-title") or low.get("title") or ""
            new_title, new_artist = item.get("title", ""), icy
            if " - " in icy:
                a, t = icy.split(" - ", 1)
                new_artist = "%s — %s" % (t.strip(), a.strip())
        elif item.get("kind") == "file":
            t, a = low.get("title"), low.get("artist")
            new_title = t or item.get("title")
            new_artist = a or item.get("subtitle", "")
            if low.get("album") and a:
                new_artist = "%s · %s" % (a, low["album"])
        else:
            new_title = mtitle or item.get("title")
            new_artist = item.get("subtitle", "")
        if (new_title, new_artist) != (self.title, self.artist):
            self.title, self.artist = new_title, new_artist
            changed = True
        if pos is not None:
            status = "paused" if paused else "playing"
            if status != self.status:
                self.status = status
                changed = True
            self.pos = float(pos)
            self.duration = float(dur or 0)
            if item.get("_backend") and self.cfg.get("youtube", "detected_backend") != item["_backend"]:
                self.cfg.set("youtube", "detected_backend", item["_backend"])
                self.cfg.save()
        if changed:
            self._changed()

    def _ended(self, proc, rc, gen, item):
        ran = time.time() - self.started_at
        with self.lock:
            if proc is not self.proc:
                return
            self.proc = None
            if self.ipc:
                self.ipc.close()
                self.ipc = None
        err = " / ".join((item.get("_stderr") or [])[-2:])
        self.log("player exited rc=%s after %.1fs %s" % (rc, ran, err))
        was_video = self.video_active
        if was_video:
            self.video_active = False
        if gen != self.gen:
            if was_video and self.on_video_end:
                self.post(self.on_video_end)
            return
        # video backend didn't work: try the next one
        if was_video and rc != 0 and ran < 15 and len(item.get("_backends", [])) > 1:
            item["_backends"] = item["_backends"][1:]
            self.log("video: %s failed, trying %s" % (item["_backend"], item["_backends"][0]))
            if self.on_video_end:
                self.post(self.on_video_end)
            time.sleep(0.5)
            self._start(item)
            return
        if was_video and self.on_video_end:
            self.post(self.on_video_end)
        if item.get("kind") == "radio" and self.retry_radio < 3 and ran > 5:
            self.retry_radio += 1
            self.message = "Reconnecting…"
            self._changed()
            time.sleep(2)
            if gen == self.gen:
                tries = self.retry_radio
                self._start(item)
                self.retry_radio = tries
            return
        if rc != 0 and ran < 6:
            self._fail(gen, err or "Could not play this (code %s)" % rc)
            # keep going through a playlist even if one file is bad
            if item.get("kind") == "file" and self.index + 1 < len(self.queue):
                time.sleep(1)
                if gen == self.gen:
                    self.next(auto=True)
            return
        autoplay = item.get("kind") != "youtube" or self.cfg.getbool("youtube", "autoplay", True)
        if autoplay:
            self.next(auto=True)
        else:
            self.stop()
