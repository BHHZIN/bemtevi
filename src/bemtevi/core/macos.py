"""Real macOS desktop backend: observe (mss capture + Accessibility) and low-level actions.

macOS-only frameworks (pyobjc: Quartz/CoreGraphics, ApplicationServices/AX, AppKit) are
imported lazily inside the functions that need them, so this module stays importable and
unit-testable on Windows/Linux with fakes.

Known limits on macOS for now:
* the global input monitor (hooks.py) is a documented no-op fallback: ``InputMonitor.start()``
  returns False off Windows and the runtime only warns (push-to-talk/Esc×2 fall back to the
  popup shortcuts);
* background (UIA-style) actions are not supported: BaseDesktop's defaults answer
  "background não suportado neste desktop";
* coordinates are macOS global display points (same space as mss monitor geometry).
"""

from __future__ import annotations

import subprocess
import sys
import time

from .desktop import BaseDesktop
from .screen import DEFAULT_MAX_WIDTH, capture_geometry, capture_screen, list_monitors, observation_region
from .types import ElementInfo, Observation, WindowInfo

ACCESSIBILITY_HINT = (
    "Conceda Acessibilidade em Ajustes do Sistema → Privacidade e Segurança → Acessibilidade "
    "para o bemtevi ler elementos e controlar mouse/teclado"
)
SCREEN_RECORDING_HINT = (
    "Conceda Gravação de Tela em Ajustes do Sistema → Privacidade e Segurança → Gravação de Tela "
    "para o bemtevi capturar a tela"
)
_FRAMEWORK_HINT = (
    "instale as dependências de macOS: "
    "pip install pyobjc-framework-Quartz pyobjc-framework-ApplicationServices"
)


# ---------------------------------------------------------------------------
# Lazy macOS framework imports (never at module import time)
# ---------------------------------------------------------------------------

def _quartz():
    """Quartz (CoreGraphics) module; tests monkeypatch this with a fake."""
    try:
        import Quartz  # type: ignore[import-not-found]
    except Exception as exc:
        raise RuntimeError(f"Quartz indisponível no macOS: {_FRAMEWORK_HINT}") from exc
    return Quartz


def _ax():
    """ApplicationServices (Accessibility API) or None when pyobjc-applicationservices is missing."""
    try:
        import ApplicationServices  # type: ignore[import-not-found]
    except Exception:
        return None
    return ApplicationServices


def _appkit():
    try:
        import AppKit  # type: ignore[import-not-found]
    except Exception:
        return None
    return AppKit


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


def _cg_bounds(bounds) -> tuple[int, int, int, int]:
    try:
        x = int(round(float(bounds["X"])))
        y = int(round(float(bounds["Y"])))
        w = int(round(float(bounds["Width"])))
        h = int(round(float(bounds["Height"])))
    except Exception:
        return (0, 0, 0, 0)
    return (x, y, x + max(0, w), y + max(0, h))


def _process_name(pid: int, owner: str) -> str:
    appkit = _appkit()
    if appkit is not None and pid:
        try:
            app = appkit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            name = app.localizedName() if app is not None else None
            if name:
                return str(name)
        except Exception:
            pass
    return owner or (f"pid {pid}" if pid else "?")


def _window_from_info(info, *, foreground: bool = False) -> WindowInfo | None:
    try:
        if int(info.get("kCGWindowLayer", 0) or 0) != 0:
            return None
        wid = int(info.get("kCGWindowNumber", 0) or 0)
        if not wid:
            return None
        rect = _cg_bounds(info.get("kCGWindowBounds") or {})
        if rect[2] - rect[0] <= 0 or rect[3] - rect[1] <= 0:
            return None
        pid = int(info.get("kCGWindowOwnerPID", 0) or 0)
        owner = str(info.get("kCGWindowOwnerName", "") or "")
        return WindowInfo(
            hwnd=wid,
            title=str(info.get("kCGWindowName", "") or ""),
            process=_process_name(pid, owner),
            class_name=owner,
            rect=rect,
            foreground=foreground,
        )
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Accessibility (AX) helpers
# ---------------------------------------------------------------------------

def _ax_attr(ax, element, attribute: str):
    """Read one AX attribute (pyobjc returns (error, value); fakes may return the value)."""
    try:
        res = ax.AXUIElementCopyAttributeValue(element, attribute, None)
    except Exception:
        return None
    if isinstance(res, tuple):
        if len(res) >= 2:
            err, value = res[0], res[1]
            return value if not err else None
        return res[-1] if res else None
    return res


def _ax_str(value) -> str:
    if value is None:
        return ""
    try:
        return str(value)
    except Exception:
        return ""


def _ax_bool(value, default: bool = False) -> bool:
    if value is None:
        return default
    try:
        return bool(value)
    except Exception:
        return default


def _ax_pair(ax, value, *, point: bool):
    """Best-effort CGPoint/CGSize extraction from an AXValue across pyobjc variants."""
    if value is None:
        return None
    kind = getattr(ax, "kAXValueCGPointType" if point else "kAXValueCGSizeType", None)
    fn = getattr(ax, "AXValueGetValue", None)
    if kind is None or fn is None:
        return None
    try:
        res = fn(value, kind, None)
    except Exception:
        return None
    items = list(res) if isinstance(res, tuple) else [res]
    for item in items:
        if isinstance(item, (tuple, list)) and len(item) == 2:
            try:
                return (float(item[0]), float(item[1]))
            except Exception:
                pass
        for a, b in (("x", "y"), ("width", "height")):
            if hasattr(item, a) and hasattr(item, b):
                try:
                    return (float(getattr(item, a)), float(getattr(item, b)))
                except Exception:
                    pass
    return None


def _ax_walk(ax, root, *, max_elements: int, root_rect: tuple[int, int, int, int]) -> list[ElementInfo]:
    """Depth-first AX tree walk into ElementInfo (root keeps the window rect when AX has no geometry)."""
    out: list[ElementInfo] = []
    seen: set[int] = set()
    stack: list[tuple[object, int]] = [(root, 0)]
    while stack and len(out) < max_elements:
        el, depth = stack.pop()
        if id(el) in seen:
            continue
        seen.add(id(el))
        role = _ax_str(_ax_attr(ax, el, "AXRole")) or "Element"
        title = _ax_str(_ax_attr(ax, el, "AXTitle"))
        value = _ax_str(_ax_attr(ax, el, "AXValue"))
        desc = _ax_str(_ax_attr(ax, el, "AXDescription"))
        subrole = _ax_str(_ax_attr(ax, el, "AXSubrole"))
        pos = _ax_pair(ax, _ax_attr(ax, el, "AXPosition"), point=True)
        size = _ax_pair(ax, _ax_attr(ax, el, "AXSize"), point=False)
        rect = None
        if pos and size:
            rect = (int(pos[0]), int(pos[1]), int(pos[0] + size[0]), int(pos[1] + size[1]))
        if rect is None and depth == 0:
            rect = root_rect
        if rect is not None and rect[2] > rect[0] and rect[3] > rect[1]:
            out.append(
                ElementInfo(
                    id=len(out) + 1,
                    role=role,
                    name=title or desc or value,
                    rect=rect,
                    focused=_ax_bool(_ax_attr(ax, el, "AXFocused")),
                    password=subrole == "AXSecureTextField" or role == "AXSecureTextField",
                    enabled=_ax_bool(_ax_attr(ax, el, "AXEnabled"), True),
                    depth=depth,
                )
            )
        children = _ax_attr(ax, el, "AXChildren")
        if children:
            try:
                for child in reversed(list(children)):
                    stack.append((child, depth + 1))
            except Exception:
                pass
    return out


# ---------------------------------------------------------------------------
# Keyboard mapping (macOS virtual keycodes)
# ---------------------------------------------------------------------------

_MODIFIER_FLAGS = {
    "ctrl": ("kCGEventFlagMaskControl", 1 << 18),
    "control": ("kCGEventFlagMaskControl", 1 << 18),
    "alt": ("kCGEventFlagMaskAlternate", 1 << 19),
    "option": ("kCGEventFlagMaskAlternate", 1 << 19),
    "opt": ("kCGEventFlagMaskAlternate", 1 << 19),
    "shift": ("kCGEventFlagMaskShift", 1 << 17),
    "cmd": ("kCGEventFlagMaskCommand", 1 << 20),
    "command": ("kCGEventFlagMaskCommand", 1 << 20),
    "meta": ("kCGEventFlagMaskCommand", 1 << 20),
    "super": ("kCGEventFlagMaskCommand", 1 << 20),
    "win": ("kCGEventFlagMaskCommand", 1 << 20),
    "windows": ("kCGEventFlagMaskCommand", 1 << 20),
}

_KEYCODES = {
    "enter": 36, "return": 36, "tab": 48, "space": 49, "esc": 53, "escape": 53,
    "backspace": 51, "back": 51, "delete": 117, "del": 117,
    "home": 115, "end": 119, "pageup": 116, "pgup": 116, "pagedown": 121, "pgdn": 121,
    "left": 123, "right": 124, "down": 125, "up": 126,
    "capslock": 57, "plus": 24, "equal": 24, "minus": 27,
    "ctrl": 59, "control": 59, "alt": 58, "option": 58, "opt": 58,
    "shift": 56, "cmd": 55, "command": 55, "meta": 55, "super": 55, "win": 55, "windows": 55,
}
_KEYCODES.update(
    {f"f{i}": code for i, code in enumerate((122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111), 1)}
)
_KEYCODES.update(
    {
        "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
        "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19,
        "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28,
        "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38,
        "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47,
        "`": 50,
    }
)


def _keycode(token: str) -> int:
    t = str(token).strip().lower()
    if t in _KEYCODES:
        return _KEYCODES[t]
    raise ValueError(f"tecla desconhecida: {token!r}")


def _modifier_flag(quartz, token: str) -> int:
    spec = _MODIFIER_FLAGS.get(str(token).strip().lower())
    if spec is None:
        raise ValueError(f"modificador desconhecido: {token!r}")
    name, fallback = spec
    return int(getattr(quartz, name, fallback))


def _button_types(quartz, button: str):
    """(down_type, up_type, button_number, dragged_type) for a mouse button name."""
    if button == "right":
        return (
            getattr(quartz, "kCGEventRightMouseDown", 3),
            getattr(quartz, "kCGEventRightMouseUp", 4),
            getattr(quartz, "kCGMouseButtonRight", 1),
            getattr(quartz, "kCGEventRightMouseDragged", 7),
        )
    if button == "middle":
        return (
            getattr(quartz, "kCGEventOtherMouseDown", 25),
            getattr(quartz, "kCGEventOtherMouseUp", 26),
            getattr(quartz, "kCGMouseButtonCenter", 2),
            getattr(quartz, "kCGEventOtherMouseDragged", 27),
        )
    return (
        getattr(quartz, "kCGEventLeftMouseDown", 1),
        getattr(quartz, "kCGEventLeftMouseUp", 2),
        getattr(quartz, "kCGMouseButtonLeft", 0),
        getattr(quartz, "kCGEventLeftMouseDragged", 6),
    )


# ---------------------------------------------------------------------------
# DarwinDesktop
# ---------------------------------------------------------------------------

class DarwinDesktop(BaseDesktop):
    """macOS backend: mss capture, CoreGraphics input, AX elements, AppKit window focus."""

    real_pointer = True

    def __init__(
        self,
        *,
        max_width: int = DEFAULT_MAX_WIDTH,
        max_elements: int = 120,
        quality: int = 72,
        cursor: bool = True,
    ):
        if sys.platform == "darwin":
            # Fail fast with an actionable message when pyobjc is missing on a real Mac.
            _quartz()
        self.max_width = max_width
        self.max_elements = max_elements
        self.quality = quality
        self.cursor = cursor
        self._window_pids: dict[int, int] = {}

    # -- observation ---------------------------------------------------------
    def _cg_windows(self) -> list:
        quartz = _quartz()
        opts = int(getattr(quartz, "kCGWindowListOptionOnScreenOnly", 1)) | int(
            getattr(quartz, "kCGWindowListExcludeDesktopElements", 16)
        )
        return list(quartz.CGWindowListCopyWindowInfo(opts, getattr(quartz, "kCGNullWindowID", 0)) or [])

    def _remember_pid(self, info, win: WindowInfo) -> None:
        try:
            self._window_pids[int(win.hwnd)] = int(info.get("kCGWindowOwnerPID", 0) or 0)
        except Exception:
            pass

    def list_windows(self, limit: int = 20) -> list[WindowInfo]:
        try:
            infos = self._cg_windows()
        except Exception:
            return []
        out: list[WindowInfo] = []
        seen: set[int] = set()
        for info in infos:
            win = _window_from_info(info)
            if win is None or win.hwnd in seen:
                continue
            seen.add(win.hwnd)
            self._remember_pid(info, win)
            out.append(win)
            if len(out) >= max(1, int(limit)):
                break
        return out

    def foreground(self) -> WindowInfo | None:
        try:
            infos = self._cg_windows()
        except Exception:
            return None
        for info in infos:
            win = _window_from_info(info, foreground=True)
            if win is not None:
                self._remember_pid(info, win)
                return win
        return None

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
                notes.append(SCREEN_RECORDING_HINT)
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
        ax_ms = int((time.perf_counter() - t0) * 1000)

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
            uia_ms=ax_ms,
            private=private and crop is not None,
            notes=notes,
            human_foreground=real_fg,
            pinned=pinned,
        )

    def _elements(self, fg: WindowInfo, *, max_elements: int, notes: list[str]) -> list[ElementInfo]:
        ax = _ax()
        if ax is None:
            notes.append("AX indisponível: " + ACCESSIBILITY_HINT)
            return []
        try:
            trusted = bool(ax.AXIsProcessTrusted())
        except Exception:
            trusted = False
        if not trusted:
            notes.append(ACCESSIBILITY_HINT)
            return []
        try:
            root = self._ax_root(ax)
            if root is None:
                notes.append("AX sem janela em foco")
                return []
            return _ax_walk(ax, root, max_elements=max_elements, root_rect=fg.rect)
        except Exception as exc:
            notes.append(f"falha ao ler elementos via AX ({type(exc).__name__})")
            return []

    @staticmethod
    def _ax_root(ax):
        system = ax.AXUIElementCreateSystemWide()
        app = _ax_attr(ax, system, "AXFocusedApplication")
        if app is None:
            return None
        return _ax_attr(ax, app, "AXFocusedWindow") or app

    # -- pointer -------------------------------------------------------------
    def _post(self, event) -> None:
        quartz = _quartz()
        quartz.CGEventPost(getattr(quartz, "kCGHIDEventTap", 0), event)

    def _mouse_event(self, event_type, x: int, y: int, button, click_state: int = 0):
        quartz = _quartz()
        event = quartz.CGEventCreateMouseEvent(None, event_type, (float(x), float(y)), button)
        if click_state:
            try:
                quartz.CGEventSetIntegerValueField(
                    event, getattr(quartz, "kCGMouseEventClickState", 1), int(click_state)
                )
            except Exception:
                pass
        return event

    def cursor_pos(self) -> tuple[int, int]:
        try:
            quartz = _quartz()
            loc = quartz.CGEventGetLocation(quartz.CGEventCreate(None))
            return (int(round(float(loc.x))), int(round(float(loc.y))))
        except Exception:
            return (0, 0)

    def set_cursor_pos(self, x: int, y: int) -> bool:
        try:
            quartz = _quartz()
            quartz.CGWarpMouseCursorPosition((float(x), float(y)))
            return True
        except Exception:
            return False

    def move(self, x: int, y: int, duration_ms: int = 140, abort_check=None) -> bool:
        quartz = _quartz()
        x, y = int(x), int(y)
        sx, sy = self.cursor_pos()
        moved_type = getattr(quartz, "kCGEventMouseMoved", 5)
        left_btn = getattr(quartz, "kCGMouseButtonLeft", 0)
        if duration_ms <= 0 or (sx, sy) == (x, y):
            self._post(self._mouse_event(moved_type, x, y, left_btn))
            return True
        frames = max(4, min(90, int(round(int(duration_ms) / 1000.0 * 120))))
        dur_s = int(duration_ms) / 1000.0
        t0 = time.perf_counter()
        for i in range(1, frames + 1):
            if abort_check is not None and abort_check():
                return False
            e = _ease_in_out(i / frames)
            self._post(
                self._mouse_event(
                    moved_type, int(round(sx + (x - sx) * e)), int(round(sy + (y - sy) * e)), left_btn
                )
            )
            if i < frames:
                rem = t0 + dur_s * (i / frames) - time.perf_counter()
                if rem > 0:
                    time.sleep(rem)
        return True

    def click(
        self, x: int, y: int, button: str = "left", count: int = 1, duration_ms: int = 140, abort_check=None
    ) -> bool:
        quartz = _quartz()
        if not self.move(x, y, duration_ms, abort_check):
            return False
        down_t, up_t, btn, _drag_t = _button_types(quartz, button)
        clicks = max(1, int(count))
        for i in range(clicks):
            if abort_check is not None and abort_check():
                return False
            state = i + 1
            self._post(self._mouse_event(down_t, int(x), int(y), btn, state))
            time.sleep(0.012)
            self._post(self._mouse_event(up_t, int(x), int(y), btn, state))
            if i + 1 < clicks:
                time.sleep(0.05)
        return True

    def drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 320, abort_check=None) -> bool:
        quartz = _quartz()
        down_t, up_t, btn, drag_t = _button_types(quartz, "left")
        x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
        if not self.move(x1, y1, 90, abort_check):
            return False
        self._post(self._mouse_event(down_t, x1, y1, btn))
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
                self._post(self._mouse_event(drag_t, last[0], last[1], btn))
                rem = t0 + dur_s * (i / frames) - time.perf_counter()
                if rem > 0:
                    time.sleep(rem)
        finally:
            self._post(self._mouse_event(up_t, last[0], last[1], btn))
        return True

    def scroll(self, x: int, y: int, dx: int = 0, dy: int = 0) -> None:
        quartz = _quartz()
        self.move(int(x), int(y), 0)
        units = getattr(quartz, "kCGScrollEventUnitLine", 1)
        try:
            event = quartz.CGEventCreateScrollWheelEvent(None, units, 2, -int(dy), int(dx))
        except TypeError:
            event = quartz.CGEventCreateScrollWheelEvent(None, units, 1, -int(dy))
        self._post(event)

    # -- keyboard ------------------------------------------------------------
    def press(self, keys: str) -> None:
        quartz = _quartz()
        raw = [t.strip() for t in str(keys).replace(" ", "+").split("+") if t.strip()]
        if not raw:
            raise ValueError("combo de teclas vazio")
        tokens = [t.lower() for t in raw]
        flags = 0
        for token in tokens[:-1]:
            flags |= _modifier_flag(quartz, token)
        code = _keycode(tokens[-1])
        if tokens[-1] == "plus" or (len(raw[-1]) == 1 and raw[-1].isupper()):
            flags |= int(getattr(quartz, "kCGEventFlagMaskShift", 1 << 17))
        down = quartz.CGEventCreateKeyboardEvent(None, code, True)
        up = quartz.CGEventCreateKeyboardEvent(None, code, False)
        if flags:
            for event in (down, up):
                try:
                    quartz.CGEventSetFlags(event, flags)
                except Exception:
                    pass
        self._post(down)
        self._post(up)

    def _type_char(self, ch: str) -> None:
        quartz = _quartz()
        units = ch.encode("utf-16-le")
        length = len(units) // 2
        for down in (True, False):
            event = quartz.CGEventCreateKeyboardEvent(None, 0, down)
            try:
                quartz.CGEventKeyboardSetUnicodeString(event, length, ch)
            except TypeError:
                quartz.CGEventKeyboardSetUnicodeString(event, length, units)
            self._post(event)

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
            else:
                self._type_char(ch)
                time.sleep(gap)
            sent += 1
        return sent

    # -- windows / shell -----------------------------------------------------
    def focus_hwnd(self, hwnd: int) -> bool:
        pid = int(self._window_pids.get(int(hwnd), 0) or 0)
        if not pid:
            self.list_windows(limit=50)
            pid = int(self._window_pids.get(int(hwnd), 0) or 0)
        if not pid:
            return False
        appkit = _appkit()
        if appkit is None:
            return False
        try:
            app = appkit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            if app is None:
                return False
            app.activateWithOptions_(1)  # NSApplicationActivateIgnoringOtherApps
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
            proc = subprocess.run(["open", target], capture_output=True, text=True, timeout=20)
        except Exception as exc:
            return False, str(exc)
        if proc.returncode == 0:
            return True, f"abrindo {target}"
        err = (proc.stderr or proc.stdout or "").strip()
        return False, err or f"open falhou ({proc.returncode})"

    # -- clipboard (pbcopy/pbpaste) ------------------------------------------
    def clipboard_get(self) -> str:
        try:
            proc = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=5)
            return proc.stdout if proc.returncode == 0 else ""
        except Exception:
            return ""

    def clipboard_set(self, text: str) -> bool:
        try:
            proc = subprocess.run(["pbcopy"], input=str(text), text=True, timeout=5)
            return proc.returncode == 0
        except Exception:
            return False
