"""Reads the ALU's joysticks/buttons (and any USB keyboard) straight from
/dev/input, so it works no matter how the screen is driven.

Every physical input becomes a short "token":
    K<code>      a button / key       (e.g. K28 = Enter)
    A<code>+/-   a stick or d-pad axis pushed one way (e.g. A1- = up)
The [controls] section of config.ini maps tokens to jukebox actions.
"""
import fcntl
import glob
import os
import select
import struct
import time

UP, DOWN, LEFT, RIGHT = "UP", "DOWN", "LEFT", "RIGHT"
OK, BACK, MENU = "OK", "BACK", "MENU"
PLAYPAUSE, NEXT, VOLUP, VOLDOWN = "PLAYPAUSE", "NEXT", "VOLUP", "VOLDOWN"
PAGEUP, PAGEDOWN = "PAGEUP", "PAGEDOWN"
BACK_HOLD = "BACK_HOLD"

# Learn-screen order: (action, prompt, required)
LEARN_STEPS = [
    (UP, "Push the joystick UP", True),
    (DOWN, "Push the joystick DOWN", True),
    (LEFT, "Push the joystick LEFT", True),
    (RIGHT, "Push the joystick RIGHT", True),
    (OK, "Press the button for SELECT / OK", True),
    (BACK, "Press the button for BACK", True),
    (MENU, "Press the button for MENU (options)", False),
    (PLAYPAUSE, "Press a button for PLAY / PAUSE", False),
    (NEXT, "Press a button for NEXT TRACK", False),
    (VOLUP, "Press a button for VOLUME UP", False),
    (VOLDOWN, "Press a button for VOLUME DOWN", False),
]

# Keyboard keys that always work (Linux key codes)
KEYBOARD_DEFAULTS = {
    "K103": UP, "K108": DOWN, "K105": LEFT, "K106": RIGHT,
    "K28": OK, "K96": OK, "K1": BACK, "K15": MENU, "K139": MENU,
    "K119": PLAYPAUSE, "K164": PLAYPAUSE, "K163": NEXT,
    "K115": VOLUP, "K114": VOLDOWN, "K13": VOLUP, "K12": VOLDOWN,
    "K104": PAGEUP, "K109": PAGEDOWN,
}

REPEATING = {UP, DOWN, LEFT, RIGHT, VOLUP, VOLDOWN, PAGEUP, PAGEDOWN}

# US keyboard layout for typing searches: code -> (normal, shifted)
_ROWS = [
    (2, "1234567890-=", "!@#$%^&*()_+"),
    (16, "qwertyuiop[]", "QWERTYUIOP{}"),
    (30, "asdfghjkl;'`", 'ASDFGHJKL:"~'),
    (44, "zxcvbnm,./", "ZXCVBNM<>?"),
]
CHARMAP = {57: (" ", " "), 43: ("\\", "|")}
for start, lo, hi in _ROWS:
    for i, (a, b) in enumerate(zip(lo, hi)):
        CHARMAP[start + i] = (a, b)
KEY_BACKSPACE, KEY_ENTER, KEY_LSHIFT, KEY_RSHIFT = 14, 28, 42, 54

EV_KEY, EV_ABS = 1, 3
_EVFMT = "llHHi"  # struct input_event as the kernel hands it to this process
_EVSIZE = struct.calcsize(_EVFMT)


def _eviocgname(n=256):
    return 0x80000000 | (n << 16) | (ord("E") << 8) | 0x06


def _eviocgabs(axis):
    return 0x80000000 | (24 << 16) | (ord("E") << 8) | (0x40 + axis)


def _eviocgbit(ev, n):
    return 0x80000000 | (n << 16) | (ord("E") << 8) | (0x20 + ev)


class InputEvent:
    __slots__ = ("action", "kind", "char", "token", "keycode")

    def __init__(self, action, kind="press", char=None, token=None, keycode=None):
        self.action, self.kind, self.char = action, kind, char
        self.token, self.keycode = token, keycode

    def __repr__(self):
        return "InputEvent(%s,%s,%r,%s)" % (self.action, self.kind, self.char, self.token)


class _Device:
    def __init__(self, path):
        self.path = path
        self.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        self.name = ""
        try:
            buf = fcntl.ioctl(self.fd, _eviocgname(), b"\0" * 256)
            self.name = buf.split(b"\0", 1)[0].decode("utf-8", "replace")
        except OSError:
            pass
        self.abs = {}       # axis -> (low_threshold, high_threshold)
        self.axis_dir = {}  # axis -> current '+', '-' or None
        try:
            bits = fcntl.ioctl(self.fd, _eviocgbit(EV_ABS, 8), b"\0" * 8)
            mask = int.from_bytes(bits, "little")
            for axis in range(64):
                if mask & (1 << axis):
                    info = fcntl.ioctl(self.fd, _eviocgabs(axis), b"\0" * 24)
                    _val, mn, mx, _f, _fl, _r = struct.unpack("6i", info)
                    if mx > mn:
                        mid = (mn + mx) / 2.0
                        span = (mx - mn) / 2.0
                        self.abs[axis] = (mid - span * 0.45, mid + span * 0.45)
        except OSError:
            pass
        self.buf = b""

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


class InputManager:
    def __init__(self, mapping=None, log=print):
        self.log = log
        self.mapping = dict(KEYBOARD_DEFAULTS)
        self.learned = set()
        if mapping:
            self.mapping.update(mapping)
            self.learned = set(mapping)
        self.devices = {}
        self.last_scan = 0
        self.held = {}       # action -> (press_time, next_repeat)
        self.held_tokens = {}
        self.shift = False
        self.capture = False  # learn mode: report raw tokens instead of actions
        self.back_hold_fired = False
        self.pygame_fallback = False
        self.rescan(force=True)

    # ---- devices ---------------------------------------------------------
    def rescan(self, force=False):
        now = time.time()
        if not force and now - self.last_scan < 3:
            return
        self.last_scan = now
        paths = set(glob.glob("/dev/input/event*"))
        for p in list(self.devices):
            if p not in paths:
                self.devices.pop(p).close()
        for p in sorted(paths):
            if p in self.devices:
                continue
            try:
                dev = _Device(p)
                self.devices[p] = dev
                self.log("input: %s (%s)" % (p, dev.name))
            except OSError:
                pass
        self.pygame_fallback = not self.devices

    def set_mapping(self, mapping):
        self.mapping = dict(KEYBOARD_DEFAULTS)
        self.mapping.update(mapping)
        self.learned = set(mapping)

    # ---- reading ---------------------------------------------------------
    def poll(self, timeout=0.0):
        """Return a list of InputEvents (raw tokens in capture mode)."""
        self.rescan()
        out = []
        fds = {d.fd: d for d in self.devices.values()}
        if fds:
            try:
                ready, _, _ = select.select(list(fds), [], [], timeout)
            except (OSError, ValueError):
                ready = []
            for fd in ready:
                dev = fds[fd]
                try:
                    data = os.read(fd, _EVSIZE * 64)
                except BlockingIOError:
                    continue
                except OSError:
                    self.devices.pop(dev.path, None)
                    dev.close()
                    continue
                dev.buf += data
                while len(dev.buf) >= _EVSIZE:
                    chunk, dev.buf = dev.buf[:_EVSIZE], dev.buf[_EVSIZE:]
                    _s, _u, etype, code, value = struct.unpack(_EVFMT, chunk)
                    self._raw(dev, etype, code, value, out)
        elif timeout:
            time.sleep(timeout)
        self._repeats(out)
        return out

    def _raw(self, dev, etype, code, value, out):
        if etype == EV_KEY:
            if code in (KEY_LSHIFT, KEY_RSHIFT):
                self.shift = value != 0
                return
            token = "K%d" % code
            if value == 1:
                self._press(token, out, keycode=code)
            elif value == 0:
                self._release(token, out)
        elif etype == EV_ABS and code in dev.abs:
            lo, hi = dev.abs[code]
            new = "-" if value <= lo else "+" if value >= hi else None
            old = dev.axis_dir.get(code)
            if new == old:
                return
            dev.axis_dir[code] = new
            if old:
                self._release("A%d%s" % (code, old), out)
            if new:
                self._press("A%d%s" % (code, new), out)

    def feed_key(self, keycode, down, out):
        """Used for keyboard events coming from pygame (PC testing)."""
        if keycode in (KEY_LSHIFT, KEY_RSHIFT):
            self.shift = down
            return
        token = "K%d" % keycode
        if down:
            self._press(token, out, keycode=keycode)
        else:
            self._release(token, out)

    def _press(self, token, out, keycode=None):
        if self.capture:
            out.append(InputEvent(None, "raw", token=token, keycode=keycode))
            return
        char = None
        if keycode is not None and keycode in CHARMAP:
            char = CHARMAP[keycode][1 if self.shift else 0]
        action = self.mapping.get(token)
        now = time.time()
        if action:
            self.held_tokens[token] = action
            self.held[action] = [now, now + 0.38]
            if action == BACK:
                self.back_hold_fired = False
        out.append(InputEvent(action, "press", char=char, token=token, keycode=keycode))

    def _release(self, token, out):
        action = self.held_tokens.pop(token, None)
        if action and action not in self.held_tokens.values():
            self.held.pop(action, None)
            out.append(InputEvent(action, "release", token=token))

    def _repeats(self, out):
        now = time.time()
        for action, st in list(self.held.items()):
            if action in REPEATING and now >= st[1]:
                st[1] = now + 0.07
                out.append(InputEvent(action, "repeat"))
            if action == BACK and not self.back_hold_fired and now - st[0] > 1.6:
                self.back_hold_fired = True
                out.append(InputEvent(BACK_HOLD, "press"))


def mapping_from_config(section):
    """config [controls] stores  UP = A1-, K103  (several tokens allowed)."""
    mapping = {}
    for action, tokens in section.items():
        for tok in tokens.replace(";", ",").split(","):
            tok = tok.strip()
            if tok:
                mapping[tok] = action.upper()
    return mapping
