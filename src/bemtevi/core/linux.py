"""Real Linux desktop backend (X11): mss capture, XTEST input, Xlib windows.

The X11 shared libraries (``libX11``/``libXtst``) are loaded lazily through ctypes inside
the functions that need them, so this module stays importable and unit-testable with
fakes on Windows/macOS.

Known limits on Linux for now:
* element enumeration needs AT-SPI, which is not wired yet: ``observe()`` reports the
  foreground window and returns an empty element list with a note instead of failing;
* background (UIA-style) actions are not supported: BaseDesktop's defaults answer
  "background não suportado neste desktop";
* coordinates are X11 screen coordinates (same space as mss monitor geometry).
"""

from __future__ import annotations

import ctypes
import subprocess
import time

from .desktop import BaseDesktop
from .screen import DEFAULT_MAX_WIDTH, capture_geometry, capture_screen, list_monitors, observation_region
from .types import ElementInfo, Observation, WindowInfo

DISPLAY_ERROR = (
    "sem servidor X11: defina DISPLAY (ex.: DISPLAY=:0) e garanta que o servidor X "
    "(Xorg, Xvfb ou WSLg) está rodando"
)
CAPTURE_HINT = "captura X11 indisponível: confira DISPLAY e se o servidor X está rodando (mss/Pillow)"
AT_SPI_HINT = (
    "elementos indisponíveis no Linux sem AT-SPI: use as coordenadas da captura "
    "ou o texto da janela em foco"
)

# X11 protocol constants
REVERT_TO_PARENT = 2
CURRENT_TIME = 0
ANY_PROPERTY_TYPE = 0
XA_ATOM = 4
XA_CARDINAL = 6
XA_STRING = 31
XA_WINDOW = 33
IS_VIEWABLE = 2

# ---------------------------------------------------------------------------
# Lazy X11 loading (never at module import time; tests monkeypatch _x11/_xtst)
# ---------------------------------------------------------------------------

_X11_SIGNATURES: dict[str, tuple[list, object]] = {
    "XOpenDisplay": ([ctypes.c_char_p], ctypes.c_void_p),
    "XCloseDisplay": ([ctypes.c_void_p], ctypes.c_int),
    "XFlush": ([ctypes.c_void_p], ctypes.c_int),
    "XSync": ([ctypes.c_void_p, ctypes.c_int], ctypes.c_int),
    "XFree": ([ctypes.c_void_p], ctypes.c_int),
    "XDefaultRootWindow": ([ctypes.c_void_p], ctypes.c_ulong),
    "XInternAtom": ([ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int], ctypes.c_ulong),
    "XStringToKeysym": ([ctypes.c_char_p], ctypes.c_ulong),
    "XKeysymToKeycode": ([ctypes.c_void_p, ctypes.c_ulong], ctypes.c_ubyte),
    "XGetWindowProperty": (
        [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_long,
            ctypes.c_long,
            ctypes.c_int,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_void_p),
        ],
        ctypes.c_int,
    ),
    "XGetInputFocus": (
        [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int)],
        ctypes.c_int,
    ),
    "XSetInputFocus": ([ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong], ctypes.c_int),
    "XRaiseWindow": ([ctypes.c_void_p, ctypes.c_ulong], ctypes.c_int),
    "XGetGeometry": (
        [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint),
            ctypes.POINTER(ctypes.c_uint),
            ctypes.POINTER(ctypes.c_uint),
            ctypes.POINTER(ctypes.c_uint),
        ],
        ctypes.c_int,
    ),
    "XTranslateCoordinates": (
        [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ulong),
        ],
        ctypes.c_int,
    ),
    "XQueryTree": (
        [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
            ctypes.POINTER(ctypes.c_uint),
        ],
        ctypes.c_int,
    ),
    "XQueryPointer": (
        [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint),
        ],
        ctypes.c_int,
    ),
    "XGetKeyboardMapping": (
        [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_int, ctypes.POINTER(ctypes.c_int)],
        ctypes.POINTER(ctypes.c_ulong),
    ),
    "XChangeKeyboardMapping": (
        [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_ulong), ctypes.c_int],
        ctypes.c_int,
    ),
    "XDisplayKeycodes": (
        [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)],
        ctypes.c_int,
    ),
}

_XTST_SIGNATURES: dict[str, tuple[list, object]] = {
    "XTestFakeMotionEvent": (
        [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong],
        ctypes.c_int,
    ),
    "XTestFakeButtonEvent": (
        [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong],
        ctypes.c_int,
    ),
    "XTestFakeKeyEvent": (
        [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong],
        ctypes.c_int,
    ),
}

_X11 = None
_XTST = None


def _load_library(name: str, signatures: dict[str, tuple[list, object]]):
    lib = ctypes.CDLL(name)
    for fn_name, (argtypes, restype) in signatures.items():
        fn = getattr(lib, fn_name)
        fn.argtypes = argtypes
        fn.restype = restype
    return lib


def _x11():
    """libX11.so.6; tests monkeypatch this with a fake."""
    global _X11
    if _X11 is None:
        _X11 = _load_library("libX11.so.6", _X11_SIGNATURES)
    return _X11


def _xtst():
    """libXtst.so.6 (XTEST input); tests monkeypatch this with a fake."""
    global _XTST
    if _XTST is None:
        _XTST = _load_library("libXtst.so.6", _XTST_SIGNATURES)
    return _XTST


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _ease_in_out(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 4.0 * t * t * t if t < 0.5 else 1.0 - ((-2.0 * t + 2.0) ** 3) / 2.0


def _safe_monitors() -> list[dict]:
    try:
        mons = list_monitors()
        if mons:
            return mons
    except Exception:
        pass
    return [{"left": 0, "top": 0, "width": 1920, "height": 1080, "is_primary": True}]


def _process_name(pid: int) -> str:
    if not pid:
        return "?"
    try:
        with open(f"/proc/{int(pid)}/comm", encoding="utf-8", errors="replace") as fh:
            return fh.read().strip() or "?"
    except Exception:
        return "?"


# Keyboard names: tokens used by commands -> X keysym names.
_MODIFIERS = {
    "ctrl": "Control_L",
    "control": "Control_L",
    "alt": "Alt_L",
    "option": "Alt_L",
    "opt": "Alt_L",
    "shift": "Shift_L",
    "super": "Super_L",
    "win": "Super_L",
    "windows": "Super_L",
    "cmd": "Super_L",
    "command": "Super_L",
    "meta": "Super_L",
}

_KEY_ALIASES = {
    "enter": "Return",
    "return": "Return",
    "tab": "Tab",
    "space": "space",
    "esc": "Escape",
    "escape": "Escape",
    "backspace": "BackSpace",
    "back": "BackSpace",
    "delete": "Delete",
    "del": "Delete",
    "insert": "Insert",
    "ins": "Insert",
    "home": "Home",
    "end": "End",
    "pageup": "Page_Up",
    "pgup": "Page_Up",
    "pagedown": "Page_Down",
    "pgdn": "Page_Down",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "capslock": "Caps_Lock",
    "printscreen": "Print",
    "prtsc": "Print",
    "pause": "Pause",
    "plus": "plus",
    "equal": "equal",
    "minus": "minus",
    "comma": "comma",
    "period": "period",
    "slash": "slash",
    "backslash": "backslash",
    "semicolon": "semicolon",
    "apostrophe": "apostrophe",
    "grave": "grave",
    "bracketleft": "bracketleft",
    "bracketright": "bracketright",
}
for _i in range(1, 13):
    _KEY_ALIASES[f"f{_i}"] = f"F{_i}"

_CHAR_KEYSYM_NAMES = {
    " ": "space",
    "!": "exclam",
    '"': "quotedbl",
    "#": "numbersign",
    "$": "dollar",
    "%": "percent",
    "&": "ampersand",
    "'": "apostrophe",
    "(": "parenleft",
    ")": "parenright",
    "*": "asterisk",
    "+": "plus",
    ",": "comma",
    "-": "minus",
    ".": "period",
    "/": "slash",
    ":": "colon",
    ";": "semicolon",
    "<": "less",
    "=": "equal",
    ">": "greater",
    "?": "question",
    "@": "at",
    "[": "bracketleft",
    "\\": "backslash",
    "]": "bracketright",
    "^": "asciicircum",
    "_": "underscore",
    "`": "grave",
    "{": "braceleft",
    "|": "bar",
    "}": "braceright",
    "~": "asciitilde",
}

_BUTTONS = {"left": 1, "middle": 2, "right": 3}
_SCROLL_UP, _SCROLL_DOWN, _SCROLL_LEFT, _SCROLL_RIGHT = 4, 5, 6, 7


# ---------------------------------------------------------------------------
# LinuxDesktop
# ---------------------------------------------------------------------------

class LinuxDesktop(BaseDesktop):
    """Linux X11 backend: mss capture, XTEST input, Xlib window info/focus."""

    real_pointer = True

    def __init__(
        self,
        *,
        max_width: int = DEFAULT_MAX_WIDTH,
        max_elements: int = 120,
        quality: int = 72,
        cursor: bool = True,
    ):
        self.max_width = max_width
        self.max_elements = max_elements
        self.quality = quality
        self.cursor = cursor
        self._dpy = None

    # -- display -------------------------------------------------------------
    def _display(self):
        if self._dpy is None:
            dpy = _x11().XOpenDisplay(None)
            if not dpy:
                raise RuntimeError(DISPLAY_ERROR)
            self._dpy = dpy
        return self._dpy

    def _flush(self) -> None:
        _x11().XFlush(self._display())

    def _root(self) -> int:
        return int(_x11().XDefaultRootWindow(self._display()))

    # -- properties / window helpers ----------------------------------------
    def _get_prop(self, win: int, name: str, req_type: int = ANY_PROPERTY_TYPE, length: int = 4096):
        """Read a window property: (actual_type, format, str|list[int] values)."""
        x11 = _x11()
        dpy = self._display()
        atom = int(x11.XInternAtom(dpy, name.encode("utf-8"), 0))
        if not atom:
            return 0, 0, []
        actual_type = ctypes.c_ulong()
        actual_format = ctypes.c_int()
        nitems = ctypes.c_ulong()
        bytes_after = ctypes.c_ulong()
        data = ctypes.c_void_p()
        status = x11.XGetWindowProperty(
            dpy,
            int(win),
            atom,
            0,
            int(length),
            0,
            int(req_type),
            ctypes.byref(actual_type),
            ctypes.byref(actual_format),
            ctypes.byref(nitems),
            ctypes.byref(bytes_after),
            ctypes.byref(data),
        )
        if status != 0 or not data.value:
            return 0, 0, []
        try:
            fmt = int(actual_format.value)
            n = int(nitems.value)
            if fmt == 32:
                arr = ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))
                values: str | list[int] = [int(arr[i]) for i in range(n)]
            elif fmt == 16:
                arr = ctypes.cast(data, ctypes.POINTER(ctypes.c_short))
                values = [int(arr[i]) for i in range(n)]
            else:
                values = ctypes.string_at(data, n)
            return int(actual_type.value), fmt, values
        finally:
            x11.XFree(data)

    def _window_title(self, win: int) -> str:
        try:
            utf8 = int(_x11().XInternAtom(self._display(), b"UTF8_STRING", 0))
            _t, fmt, values = self._get_prop(win, "_NET_WM_NAME", utf8)
            if fmt == 8 and isinstance(values, bytes) and values:
                return values.decode("utf-8", "replace").strip("\x00")
            _t, fmt, values = self._get_prop(win, "WM_NAME")
            if fmt == 8 and isinstance(values, bytes) and values:
                return values.decode("utf-8", "replace").strip("\x00")
        except Exception:
            pass
        return ""

    def _window_class(self, win: int) -> str:
        try:
            _t, fmt, values = self._get_prop(win, "WM_CLASS")
            if fmt == 8 and isinstance(values, bytes) and values:
                parts = [p for p in values.split(b"\x00") if p]
                if parts:
                    return parts[-1].decode("utf-8", "replace")
        except Exception:
            pass
        return ""

    def _window_pid(self, win: int) -> int:
        try:
            _t, _f, values = self._get_prop(win, "_NET_WM_PID", XA_CARDINAL)
            if isinstance(values, list) and values:
                return int(values[0])
        except Exception:
            pass
        return 0

    def _window_rect(self, win: int) -> tuple[int, int, int, int]:
        try:
            x11 = _x11()
            dpy = self._display()
            root_ret = ctypes.c_ulong()
            x = ctypes.c_int()
            y = ctypes.c_int()
            w = ctypes.c_uint()
            h = ctypes.c_uint()
            border = ctypes.c_uint()
            depth = ctypes.c_uint()
            if not x11.XGetGeometry(
                dpy,
                int(win),
                ctypes.byref(root_ret),
                ctypes.byref(x),
                ctypes.byref(y),
                ctypes.byref(w),
                ctypes.byref(h),
                ctypes.byref(border),
                ctypes.byref(depth),
            ):
                return (0, 0, 0, 0)
            root = self._root()
            dest_x = ctypes.c_int()
            dest_y = ctypes.c_int()
            child = ctypes.c_ulong()
            x11.XTranslateCoordinates(
                dpy, int(win), root, 0, 0, ctypes.byref(dest_x), ctypes.byref(dest_y), ctypes.byref(child)
            )
            return (int(dest_x.value), int(dest_y.value), int(dest_x.value + w.value), int(dest_y.value + h.value))
        except Exception:
            return (0, 0, 0, 0)

    def _window_info(self, win: int, *, foreground: bool = False) -> WindowInfo:
        class_name = self._window_class(win)
        pid = self._window_pid(win)
        return WindowInfo(
            hwnd=int(win),
            title=self._window_title(win),
            process=_process_name(pid) if pid else (class_name or "?"),
            class_name=class_name,
            rect=self._window_rect(win),
            foreground=foreground,
        )

    def _active_window(self, root: int) -> int:
        try:
            _t, _f, values = self._get_prop(root, "_NET_ACTIVE_WINDOW", XA_WINDOW)
            if isinstance(values, list) and values:
                return int(values[0])
        except Exception:
            pass
        return 0

    def _input_focus(self) -> int:
        try:
            x11 = _x11()
            focus = ctypes.c_ulong()
            revert = ctypes.c_int()
            x11.XGetInputFocus(self._display(), ctypes.byref(focus), ctypes.byref(revert))
            win = int(focus.value)
            # 0 = None, 1 = PointerRoot: there is no real focused window then.
            return win if win > 1 else 0
        except Exception:
            return 0

    def _client_list(self, root: int) -> list[int]:
        try:
            _t, _f, values = self._get_prop(root, "_NET_CLIENT_LIST", XA_WINDOW)
            if isinstance(values, list):
                return [int(v) for v in values if v]
        except Exception:
            pass
        return []

    def _query_tree(self, root: int) -> list[int]:
        x11 = _x11()
        dpy = self._display()
        root_ret = ctypes.c_ulong()
        parent_ret = ctypes.c_ulong()
        children = ctypes.POINTER(ctypes.c_ulong)()
        count = ctypes.c_uint()
        if not x11.XQueryTree(
            dpy,
            root,
            ctypes.byref(root_ret),
            ctypes.byref(parent_ret),
            ctypes.byref(children),
            ctypes.byref(count),
        ):
            return []
        try:
            return [int(children[i]) for i in range(int(count.value))]
        finally:
            if children:
                x11.XFree(ctypes.cast(children, ctypes.c_void_p))

    # -- observation ---------------------------------------------------------
    def observe(
        self,
        *,
        private: bool = False,
        include_image: bool = True,
        include_elements: bool = True,
        max_width: int | None = None,
        max_elements: int | None = None,
        target_hwnd: int | None = None,
    ) -> Observation:
        mw = int(max_width or self.max_width)
        me = int(max_elements or self.max_elements)
        try:
            real_fg = self.foreground()
        except Exception:
            real_fg = None
        fg = real_fg
        pinned = False
        pin_missing = False
        if target_hwnd:
            target = next((w for w in self.list_windows(limit=50) if int(w.hwnd) == int(target_hwnd)), None)
            if target is not None:
                fg = target
                pinned = True
            else:
                pin_missing = True
        monitors = list_monitors() if private else _safe_monitors()
        mon, crop = observation_region(
            None if private and pin_missing else fg, monitors, private=private, target_hwnd=target_hwnd
        )
        notes: list[str] = []
        if pin_missing:
            notes.append("janela fixada indisponível; usando o foreground atual")
        if private:
            notes.append("private mode: captura limitada ao retângulo visível da janela alvo")

        t0 = time.perf_counter()
        image: bytes | None = None
        if include_image:
            try:
                image, size, cap = capture_screen(
                    mon, crop, max_width=mw, cursor=self.cursor, quality=self.quality
                )
            except Exception:
                notes.append(CAPTURE_HINT)
                size, cap = capture_geometry(mon, crop, mw)
        else:
            size, cap = capture_geometry(mon, crop, mw)
        capture_ms = int((time.perf_counter() - t0) * 1000)

        t0 = time.perf_counter()
        elements: list[ElementInfo] = []
        if include_elements and fg is not None:
            elements = self._elements(fg, max_elements=me, notes=notes)
            if private:
                cl, ct, cw, ch = cap
                cr, cb = cl + cw, ct + ch
                elements = [
                    el
                    for el in elements
                    if el.depth == 0 or (el.rect[0] < cr and el.rect[2] > cl and el.rect[1] < cb and el.rect[3] > ct)
                ]
        uia_ms = int((time.perf_counter() - t0) * 1000)

        return Observation(
            created_at=time.time(),
            monitor=(mon["left"], mon["top"], mon["width"], mon["height"]),
            capture=cap,
            image_size=size,
            image=image,
            elements=elements,
            windows=self.list_windows(limit=12),
            foreground=fg,
            capture_ms=capture_ms,
            uia_ms=uia_ms,
            private=private and crop is not None,
            notes=notes,
            human_foreground=real_fg,
            pinned=pinned,
        )

    def _elements(self, fg: WindowInfo, *, max_elements: int, notes: list[str]) -> list[ElementInfo]:
        # AT-SPI is not wired yet: report the window and an empty list instead of failing.
        _ = fg, max_elements
        notes.append(AT_SPI_HINT)
        return []

    # -- pointer -------------------------------------------------------------
    def _motion(self, x: int, y: int) -> None:
        _xtst().XTestFakeMotionEvent(self._display(), -1, int(x), int(y), 0)
        self._flush()

    def cursor_pos(self) -> tuple[int, int]:
        try:
            x11 = _x11()
            dpy = self._display()
            root_ret = ctypes.c_ulong()
            child_ret = ctypes.c_ulong()
            root_x = ctypes.c_int()
            root_y = ctypes.c_int()
            win_x = ctypes.c_int()
            win_y = ctypes.c_int()
            mask = ctypes.c_uint()
            if not x11.XQueryPointer(
                dpy,
                self._root(),
                ctypes.byref(root_ret),
                ctypes.byref(child_ret),
                ctypes.byref(root_x),
                ctypes.byref(root_y),
                ctypes.byref(win_x),
                ctypes.byref(win_y),
                ctypes.byref(mask),
            ):
                return (0, 0)
            return (int(root_x.value), int(root_y.value))
        except Exception:
            return (0, 0)

    def set_cursor_pos(self, x: int, y: int) -> bool:
        try:
            self._motion(int(x), int(y))
            return True
        except Exception:
            return False

    def move(self, x: int, y: int, duration_ms: int = 140, abort_check=None) -> bool:
        x, y = int(x), int(y)
        if duration_ms <= 0:
            self._motion(x, y)
            return True
        sx, sy = self.cursor_pos()
        if (sx, sy) == (x, y):
            self._motion(x, y)
            return True
        frames = max(4, min(90, int(round(int(duration_ms) / 1000.0 * 120))))
        dur_s = int(duration_ms) / 1000.0
        t0 = time.perf_counter()
        for i in range(1, frames + 1):
            if abort_check is not None and abort_check():
                return False
            e = _ease_in_out(i / frames)
            self._motion(int(round(sx + (x - sx) * e)), int(round(sy + (y - sy) * e)))
            if i < frames:
                rem = t0 + dur_s * (i / frames) - time.perf_counter()
                if rem > 0:
                    time.sleep(rem)
        self._motion(x, y)
        return True

    def _button(self, number: int, pressed: bool) -> None:
        _xtst().XTestFakeButtonEvent(self._display(), int(number), 1 if pressed else 0, 0)

    def click(
        self, x: int, y: int, button: str = "left", count: int = 1, duration_ms: int = 140, abort_check=None
    ) -> bool:
        if not self.move(x, y, duration_ms, abort_check):
            return False
        number = _BUTTONS.get(str(button).lower(), 1)
        clicks = max(1, int(count))
        for i in range(clicks):
            if abort_check is not None and abort_check():
                return False
            self._button(number, True)
            time.sleep(0.012)
            self._button(number, False)
            if i + 1 < clicks:
                time.sleep(0.05)
        self._flush()
        return True

    def drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 320, abort_check=None) -> bool:
        x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
        if not self.move(x1, y1, 90, abort_check):
            return False
        self._button(1, True)
        last = (x1, y1)
        try:
            frames = max(4, min(140, int(round(max(1, int(duration_ms)) / 1000.0 * 120))))
            dur_s = max(1, int(duration_ms)) / 1000.0
            t0 = time.perf_counter()
            for i in range(1, frames + 1):
                if abort_check is not None and abort_check():
                    break
                e = _ease_in_out(i / frames)
                last = (int(round(x1 + (x2 - x1) * e)), int(round(y1 + (y2 - y1) * e)))
                self._motion(last[0], last[1])
                rem = t0 + dur_s * (i / frames) - time.perf_counter()
                if rem > 0:
                    time.sleep(rem)
        finally:
            self._button(1, False)
            self._flush()
        return True

    def scroll(self, x: int, y: int, dx: int = 0, dy: int = 0) -> None:
        self.move(int(x), int(y), 0)
        presses: list[int] = []
        presses.extend([_SCROLL_DOWN if int(dy) > 0 else _SCROLL_UP] * abs(int(dy)))
        presses.extend([_SCROLL_RIGHT if int(dx) > 0 else _SCROLL_LEFT] * abs(int(dx)))
        for number in presses:
            self._button(number, True)
            self._button(number, False)
        self._flush()

    # -- keyboard ------------------------------------------------------------
    def _token_keysym(self, token: str) -> int:
        name = _MODIFIERS.get(token) or _KEY_ALIASES.get(token) or token
        if len(name) == 1:
            return self._char_keysym(name)
        return int(_x11().XStringToKeysym(name.encode("utf-8")))

    def _char_keysym(self, ch: str) -> int:
        name = _CHAR_KEYSYM_NAMES.get(ch, ch)
        keysym = int(_x11().XStringToKeysym(name.encode("utf-8")))
        if keysym == 0:
            keysym = 0x01000000 + ord(ch)  # Unicode keysym
        return keysym

    def _shift_needed(self, keycode: int, keysym: int) -> bool:
        x11 = _x11()
        count = ctypes.c_int(0)
        mapping = x11.XGetKeyboardMapping(self._display(), int(keycode), 1, ctypes.byref(count))
        if not mapping:
            return False
        try:
            syms = [int(mapping[i]) for i in range(max(1, int(count.value)))]
        finally:
            x11.XFree(ctypes.cast(mapping, ctypes.c_void_p))
        if keysym in syms[1:]:
            return syms[0] != keysym
        return False

    def _keycode_and_shift(self, keysym: int) -> tuple[int, bool]:
        keycode = int(_x11().XKeysymToKeycode(self._display(), int(keysym)) or 0)
        if keycode == 0:
            return 0, False
        return keycode, self._shift_needed(keycode, keysym)

    def _keycode_for_name(self, name: str) -> int:
        keysym = int(_x11().XStringToKeysym(name.encode("utf-8")))
        keycode = int(_x11().XKeysymToKeycode(self._display(), keysym) or 0)
        if keycode == 0:
            raise ValueError(f"tecla sem keycode: {name!r}")
        return keycode

    def _key_event(self, keycode: int, pressed: bool) -> None:
        _xtst().XTestFakeKeyEvent(self._display(), int(keycode), 1 if pressed else 0, 0)

    def _tap_keycode(self, keycode: int) -> None:
        self._key_event(keycode, True)
        self._key_event(keycode, False)

    def _remap_keysym(self, keysym: int) -> int:
        """Temporarily map an unused keycode to keysym (xdotool-style); 0 when impossible."""
        x11 = _x11()
        dpy = self._display()
        lo = ctypes.c_int(0)
        hi = ctypes.c_int(0)
        x11.XDisplayKeycodes(dpy, ctypes.byref(lo), ctypes.byref(hi))
        for code in range(int(hi.value), int(lo.value), -1):
            count = ctypes.c_int(0)
            mapping = x11.XGetKeyboardMapping(dpy, code, 1, ctypes.byref(count))
            if not mapping:
                continue
            try:
                syms = [int(mapping[i]) for i in range(max(1, int(count.value)))]
            finally:
                x11.XFree(ctypes.cast(mapping, ctypes.c_void_p))
            if any(syms):
                continue
            arr = (ctypes.c_ulong * 1)(int(keysym))
            x11.XChangeKeyboardMapping(dpy, code, 1, arr, 1)
            x11.XSync(dpy, 0)
            return code
        return 0

    def _restore_keycode(self, keycode: int) -> None:
        x11 = _x11()
        arr = (ctypes.c_ulong * 1)(0)
        x11.XChangeKeyboardMapping(self._display(), int(keycode), 1, arr, 1)
        x11.XSync(self._display(), 0)

    def _type_char(self, ch: str) -> bool:
        keysym = self._char_keysym(ch)
        if not keysym:
            return False
        keycode, shift = self._keycode_and_shift(keysym)
        spare = 0
        if keycode == 0:
            spare = self._remap_keysym(keysym)
            if spare == 0:
                return False
            keycode, shift = spare, False
        shift_code = self._keycode_for_name("Shift_L") if shift else 0
        try:
            if shift_code:
                self._key_event(shift_code, True)
            self._tap_keycode(keycode)
        finally:
            if shift_code:
                self._key_event(shift_code, False)
            self._flush()
            if spare:
                self._restore_keycode(spare)
        return True

    def type_text(self, text: str, interval_s: float | None = None, abort_check=None) -> int:
        text = str(text or "")
        if not text:
            return 0
        gap = 0.012 if interval_s is None else max(0.001, float(interval_s))
        sent = 0
        for ch in text:
            if abort_check is not None and abort_check():
                break
            if ch == "\r":
                continue
            if ch == "\n":
                self.press("enter")
            elif ch == "\t":
                self.press("tab")
            elif not self._type_char(ch):
                continue
            else:
                time.sleep(gap)
            sent += 1
        return sent

    def press(self, keys: str) -> None:
        raw = [t.strip() for t in str(keys).replace(" ", "+").split("+") if t.strip()]
        if not raw:
            raise ValueError("combo de teclas vazio")
        tokens = [t.lower() for t in raw]
        mods = tokens[:-1]
        for tok in mods:
            if tok not in _MODIFIERS:
                raise ValueError(f"modificador desconhecido: {tok!r}")
        target = tokens[-1]
        keysym = self._token_keysym(target)
        if not keysym:
            raise ValueError(f"tecla desconhecida: {raw[-1]!r}")
        keycode, shift = self._keycode_and_shift(keysym)
        if keycode == 0:
            raise ValueError(f"tecla sem keycode: {raw[-1]!r}")
        if len(raw[-1]) == 1 and raw[-1].isupper():
            shift = True
        mod_codes = [self._keycode_for_name(_MODIFIERS[m]) for m in mods]
        shift_code = self._keycode_for_name("Shift_L") if shift and "shift" not in mods else 0
        try:
            for code in mod_codes:
                self._key_event(code, True)
            if shift_code:
                self._key_event(shift_code, True)
            self._tap_keycode(keycode)
        finally:
            if shift_code:
                self._key_event(shift_code, False)
            for code in reversed(mod_codes):
                self._key_event(code, False)
            self._flush()

    # -- windows / shell -----------------------------------------------------
    def focus_hwnd(self, hwnd: int) -> bool:
        try:
            x11 = _x11()
            dpy = self._display()
            win = int(hwnd)
            x11.XRaiseWindow(dpy, win)
            x11.XSetInputFocus(dpy, win, REVERT_TO_PARENT, CURRENT_TIME)
            x11.XFlush(dpy)
            return True
        except Exception:
            return False

    def restore_foreground(self, hwnd: int) -> bool:
        return self.focus_hwnd(int(hwnd))

    def mon_rect(self) -> tuple[int, int, int, int]:
        m = _safe_monitors()[0]
        return (int(m["left"]), int(m["top"]), int(m["width"]), int(m["height"]))

    def target_elevated(self, obs: Observation) -> bool:
        return False

    def validate_element(self, hwnd: int, el: ElementInfo) -> bool:
        return True

    def open(self, target: str) -> tuple[bool, str]:
        target = str(target or "").strip()
        if not target:
            return False, "alvo vazio"
        try:
            proc = subprocess.run(["xdg-open", target], capture_output=True, text=True, timeout=20)
        except Exception as exc:
            return False, str(exc)
        if proc.returncode == 0:
            return True, f"abrindo {target}"
        err = (proc.stderr or proc.stdout or "").strip()
        return False, err or f"xdg-open falhou ({proc.returncode})"

    def list_windows(self, limit: int = 20) -> list[WindowInfo]:
        try:
            root = self._root()
        except Exception:
            return []
        try:
            wins = self._client_list(root) or self._query_tree(root)
        except Exception:
            return []
        try:
            active = self._active_window(root) or self._input_focus()
        except Exception:
            active = 0
        if active and active not in wins:
            wins = [active, *wins]
        out: list[WindowInfo] = []
        seen: set[int] = set()
        for win in wins:
            win = int(win)
            if win in seen or win in (0, root):
                continue
            seen.add(win)
            info = self._window_info(win, foreground=(win == active))
            if not info.title and not info.class_name:
                continue
            out.append(info)
            if len(out) >= max(1, int(limit)):
                break
        return out

    def foreground(self) -> WindowInfo | None:
        try:
            root = self._root()
            win = self._active_window(root) or self._input_focus()
            if not win:
                return None
            return self._window_info(win, foreground=True)
        except Exception:
            return None
