"""Gets pixels onto the ALU screen.

Two ways, tried in this order by backend=auto:
  sdl    SDL2 "kmsdrm" full screen (needs /dev/dri)
  fbdev  draw off-screen with pygame and copy into /dev/fb0
'window' opens a normal window, for trying the jukebox on a PC.
"""
import fcntl
import mmap
import os
import struct

import pygame

FBIOGET_VSCREENINFO = 0x4600
FBIOGET_FSCREENINFO = 0x4602
KDSETMODE, KD_TEXT, KD_GRAPHICS = 0x4B3A, 0, 1


class FbInfo:
    def __init__(self, path):
        self.path = path
        fd = os.open(path, os.O_RDWR)
        self.fd = fd
        v = fcntl.ioctl(fd, FBIOGET_VSCREENINFO, b"\0" * 160)
        (self.xres, self.yres, self.xres_virtual, self.yres_virtual,
         self.xoffset, self.yoffset, self.bpp, _gray) = struct.unpack_from("8I", v, 0)
        # red, green, blue, transp bitfields: offset, length, msb_right
        bf = struct.unpack_from("12I", v, 32)
        self.red = (bf[0], bf[1])
        self.green = (bf[3], bf[4])
        self.blue = (bf[6], bf[7])
        f = fcntl.ioctl(fd, FBIOGET_FSCREENINFO, b"\0" * 128)
        ulong = struct.calcsize("L")
        # char id[16]; ulong smem_start; u32 smem_len,type,type_aux,visual;
        # u16 xpanstep,ypanstep,ywrapstep; (pad) u32 line_length
        base = 16 + ulong
        self.smem_len = struct.unpack_from("I", f, base)[0]
        ll_off = base + 4 * 4 + 2 * 3
        ll_off += (-ll_off) % 4
        self.line_length = struct.unpack_from("I", f, ll_off)[0]
        if not self.line_length:
            self.line_length = self.xres_virtual * self.bpp // 8

    def masks(self):
        def m(field):
            off, ln = field
            return ((1 << ln) - 1) << off if ln else 0
        return (m(self.red), m(self.green), m(self.blue), 0)

    def ffmpeg_pix_fmt(self):
        if self.bpp == 16:
            return "rgb565le"
        if self.bpp == 32:
            return "bgra" if self.red[0] == 16 else "rgba"
        if self.bpp == 24:
            return "bgr24" if self.red[0] == 16 else "rgb24"
        return "bgra"


class Display:
    def __init__(self, cfg, log=print):
        self.cfg = cfg
        self.log = log
        self.backend = None
        self.surface = None
        self.screen = None
        self.fb = None
        self.mm = None
        self.released = False
        self.tty_fd = None
        self.size = (1280, 720)
        self._open()

    # ------------------------------------------------------------------
    def _open(self):
        want = self.cfg.get("display", "backend", "auto")
        order = {
            "auto": (["sdl", "fbdev"] if os.path.exists("/dev/dri/card0") else ["fbdev", "sdl"]),
            "sdl": ["sdl", "fbdev"],
            "fbdev": ["fbdev", "sdl"],
            "window": ["window"],
        }.get(want, ["sdl", "fbdev"])
        if os.environ.get("JUKEBOX_WINDOW"):
            order = ["window"]
        errors = []
        for name in order:
            try:
                getattr(self, "_open_" + name)()
                self.backend = name
                self.log("display: using %s %dx%d" % (name, self.size[0], self.size[1]))
                return
            except Exception as exc:  # try the next way
                errors.append("%s: %s" % (name, exc))
                self.log("display: %s failed: %s" % (name, exc))
                try:
                    pygame.display.quit()
                except Exception:
                    pass
        raise RuntimeError("No usable display. " + " | ".join(errors))

    def _open_window(self):
        pygame.display.init()
        self.screen = pygame.display.set_mode((1280, 720))
        pygame.display.set_caption("ALU Jukebox (test window)")
        self.surface = self.screen
        self.size = self.screen.get_size()

    def _open_sdl(self):
        os.environ["SDL_VIDEODRIVER"] = self.cfg.get("display", "sdl_driver", "kmsdrm")
        pygame.display.init()
        self.screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        pygame.mouse.set_visible(False)
        self.surface = self.screen
        self.size = self.screen.get_size()
        if self.size[0] < 100:
            raise RuntimeError("bad mode %r" % (self.size,))

    def _open_fbdev(self):
        os.environ["SDL_VIDEODRIVER"] = "dummy"
        pygame.display.init()
        path = self.cfg.get("display", "fbdev", "/dev/fb0")
        self.fb = FbInfo(path)
        if self.fb.bpp not in (16, 32):
            raise RuntimeError("framebuffer is %d bits per pixel (need 16 or 32)" % self.fb.bpp)
        self.mm = mmap.mmap(self.fb.fd, self.fb.smem_len, mmap.MAP_SHARED,
                            mmap.PROT_READ | mmap.PROT_WRITE)
        self.size = (self.fb.xres, self.fb.yres)
        self.surface = pygame.Surface(self.size, 0, self.fb.bpp, self.fb.masks())
        self._console_graphics(True)

    def _console_graphics(self, on):
        """Stop the text console from drawing a cursor over us."""
        try:
            if on:
                for tty in ("/dev/tty0", "/dev/tty1", "/dev/console"):
                    try:
                        self.tty_fd = os.open(tty, os.O_RDWR)
                        break
                    except OSError:
                        continue
            if self.tty_fd is not None:
                fcntl.ioctl(self.tty_fd, KDSETMODE, KD_GRAPHICS if on else KD_TEXT)
                if not on:
                    os.close(self.tty_fd)
                    self.tty_fd = None
        except OSError:
            pass

    # ------------------------------------------------------------------
    def present(self, rects=None):
        if self.released:
            return
        if self.backend in ("sdl", "window"):
            if rects:
                pygame.display.update(rects)
            else:
                pygame.display.flip()
            return
        fb, mm = self.fb, self.mm
        try:
            raw = memoryview(self.surface.get_view("1")).cast("B")  # no copy
        except Exception:
            buf = self.surface.get_buffer()
            try:
                raw = buf.raw
            finally:
                del buf
        pitch = self.surface.get_pitch()
        bpp = fb.bpp // 8
        base = fb.yoffset * fb.line_length + fb.xoffset * bpp
        w, h = self.size
        full = pygame.Rect(0, 0, w, h)
        areas = [pygame.Rect(r).clip(full) for r in rects] if rects else [full]
        for r in areas:
            if r.w <= 0 or r.h <= 0:
                continue
            if r.w == w and pitch == fb.line_length:
                a, b = r.top * pitch, r.bottom * pitch
                mm[base + a: base + b] = raw[a:b]
                continue
            x0, n = r.x * bpp, r.w * bpp
            for y in range(r.top, r.bottom):
                sp = y * pitch + x0
                dp = base + y * fb.line_length + x0
                mm[dp: dp + n] = raw[sp: sp + n]
        del raw

    def release(self):
        """Give the screen to a video player."""
        if self.released:
            return
        self.released = True
        if self.backend == "sdl":
            pygame.display.quit()
        elif self.backend == "fbdev":
            self._console_graphics(False)

    def reacquire(self):
        if not self.released:
            return
        self.released = False
        if self.backend == "sdl":
            try:
                self._open_sdl()
            except Exception as exc:
                self.log("display: SDL reopen failed (%s), switching to fbdev" % exc)
                self._open_fbdev()
                self.backend = "fbdev"
        elif self.backend == "fbdev":
            self._console_graphics(True)

    def fb_pix_fmt(self):
        try:
            info = self.fb or FbInfo(self.cfg.get("display", "fbdev", "/dev/fb0"))
            return info.ffmpeg_pix_fmt(), info.xres, info.yres
        except Exception:
            return "bgra", self.size[0], self.size[1]

    def close(self):
        if self.backend == "fbdev":
            try:
                self.surface.fill((0, 0, 0))
                self.present()
            except Exception:
                pass
            self._console_graphics(False)
        try:
            pygame.display.quit()
        except Exception:
            pass


def write_to_fb(path, surface):
    """Used for a BitLCD that shows up as its own framebuffer."""
    fb = FbInfo(path)
    try:
        img = pygame.transform.smoothscale(surface, (fb.xres, fb.yres))
        out = pygame.Surface((fb.xres, fb.yres), 0, fb.bpp, fb.masks())
        out.blit(img, (0, 0))
        raw = out.get_buffer().raw
        pitch = out.get_pitch()
        bpp = fb.bpp // 8
        with open(path, "r+b", buffering=0) as fh:
            for y in range(fb.yres):
                fh.seek((fb.yoffset + y) * fb.line_length + fb.xoffset * bpp)
                fh.write(raw[y * pitch: y * pitch + fb.xres * bpp])
    finally:
        os.close(fb.fd)
