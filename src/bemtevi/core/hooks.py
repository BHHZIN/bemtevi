"""Low-level global input monitor (push-to-talk hotkey, Esc×2 kill switch, physical takeover).

Uses WH_KEYBOARD_LL and WH_MOUSE_LL hooks. Injected events (ours, via SendInput) carry
the injected flag and are ignored for takeover/PTT purposes; physical input updates
`last_activity_ts`, which the executor uses to yield control back to the human.
"""

from __future__ import annotations

import ctypes
import math
import threading
import time
from collections import deque

from .winapi import IS_WINDOWS, foreground_hwnd

if IS_WINDOWS:
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
else:  # pragma: no cover
    wintypes = None
    user32 = None
    kernel32 = None

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_QUIT = 0x0012
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_MOUSEHWHEEL = 0x020E

LLKHF_INJECTED = 0x10
LLKHF_LOWER_IL_INJECTED = 0x02
LLMHF_INJECTED = 0x01
# Windows tags promoted pen/touch mouse messages with this extra-info signature.
_TABLET_SIGNATURE = 0xFF515700
_TABLET_SIGNATURE_MASK = 0xFFFFFF00
LLMHF_LOWER_IL_INJECTED = 0x02

VK_ESCAPE = 0x1B

_MOD_NORMALIZE = {
    0x11: "ctrl", 0xA2: "ctrl", 0xA3: "ctrl",
    0x12: "alt", 0xA4: "alt", 0xA5: "alt",
    0x10: "shift", 0xA0: "shift", 0xA1: "shift",
    0x5B: "win", 0x5C: "win",
}

_VK_NAME = {
    0x20: "space", 0x0D: "enter", 0x09: "tab", 0x1B: "esc", 0x08: "backspace",
    0x2E: "delete", 0x2D: "insert", 0x24: "home", 0x23: "end", 0x21: "pageup", 0x22: "pagedown",
    0x25: "left", 0x26: "up", 0x27: "right", 0x28: "down", 0x14: "capslock",
    0x70: "f1", 0x71: "f2", 0x72: "f3", 0x73: "f4", 0x74: "f5", 0x75: "f6",
    0x76: "f7", 0x77: "f8", 0x78: "f9", 0x79: "f10", 0x7A: "f11", 0x7B: "f12",
}


def _key_name(vk: int) -> str:
    if vk in _VK_NAME:
        return _VK_NAME[vk]
    if 0x30 <= vk <= 0x39:
        return chr(vk)
    if 0x41 <= vk <= 0x5A:
        return chr(vk + 32)
    return f"vk{vk:02x}"


if IS_WINDOWS:
    ULONG_PTR = ctypes.c_size_t
    LRESULT = ctypes.c_ssize_t
    HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

    class KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ("vkCode", wintypes.DWORD),
            ("scanCode", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class MSLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ("pt", POINT),
            ("mouseData", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = LRESULT
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = ctypes.c_int
    user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]


_COMBO_KEY_NAMES = {"esc": "esc", "escape": "esc", "enter": "enter", "return": "enter", "tab": "tab", "space": "space"}


def mouse_takeover_for_config(config) -> bool:
    """Whether physical mouse activity pauses the agent (off by default while it uses its own cursor)."""
    own = True
    try:
        own = bool(config.get("desktop.own_cursor", True))
    except Exception:
        pass
    tm = None
    try:
        tm = config.get("safety.takeover_on_mouse", None)
    except Exception:
        pass
    return (not own) if tm is None else bool(tm)


def _parse_combo(combo: str) -> tuple[frozenset[str], str]:
    toks = [t.strip().lower() for t in str(combo or "").replace(" ", "+").split("+") if t.strip()]
    mods = frozenset(t for t in toks[:-1] if t in ("ctrl", "alt", "shift", "win"))
    main = toks[-1] if toks else "space"
    return mods, _COMBO_KEY_NAMES.get(main, main)


class InputMonitor:
    """Background input monitor. Callbacks run on the hook thread — keep them tiny."""

    def __init__(
        self,
        combo: str = "ctrl+alt+space",
        toggle_combo: str | None = None,
        listen_combo: str | None = None,
        move_threshold_px: float = 6.0,
        mouse_takeover: bool = True,
    ):
        self.move_threshold_px = max(0.0, float(move_threshold_px or 0.0))
        # With the agent's own cursor the human can keep moving/clicking their mouse without pausing it.
        # Movement takeover (default off with own cursor). Physical button/wheel presses are always
        # tracked in scope so they can pause/abort the agent and never conflict with human clicks.
        self.mouse_takeover = bool(mouse_takeover)
        self._last_mouse_xy: tuple[int, int] | None = None
        self._physical_mouse_xy: tuple[int, int] | None = None
        self._move_accum = 0.0
        self._combo_mods, self._combo_main = _parse_combo(combo)
        self._toggle_mods, self._toggle_main = _parse_combo(toggle_combo) if toggle_combo else (frozenset(), "")
        self._listen_mods, self._listen_main = _parse_combo(listen_combo) if listen_combo else (frozenset(), "")
        self._toggle_active = False
        self._listen_active = False
        self.on_toggle = None
        self.on_listen_toggle = None

        self.on_ptt_down = None
        self.on_ptt_up = None
        self.on_kill = None
        self.on_activity = None
        # While a confirmation pill is waiting, physical Enter/Esc answer it globally (set by Executor).
        self.key_decision_handler = None
        # Optional monitor-affinity filter: scope_fn(point|None, fg_hwnd) -> bool. Physical
        # activity only updates last_activity_ts / pauses when in scope; kill/PTT/confirmation
        # hotkeys stay global regardless.
        self.scope_fn = None

        self.last_activity_ts = 0.0
        self.last_mouse_move_ts = 0.0
        self.last_global_input_ts = 0.0
        self.last_keyboard_ts = 0.0
        self.last_injected_mouse_ts = 0.0
        self._combo_active = False
        self._mods_down: set[str] = set()
        self._esc_times: deque[float] = deque(maxlen=4)
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._tid: int | None = None
        self.hooked = False
        self._kbd_proc = None
        self._mouse_proc = None
        self._kbd_hook = None
        self._mouse_hook = None

    # -- public API ----------------------------------------------------------
    def start(self) -> bool:
        if not IS_WINDOWS:
            return False
        if self._thread and self._thread.is_alive():
            return self.hooked
        self._stop.clear()
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="bemtevi-input-monitor", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)
        return self.hooked

    def stop(self) -> None:
        self._stop.set()
        if IS_WINDOWS and self._tid:
            try:
                user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            except Exception:
                pass
        if self._thread:
            self._thread.join(timeout=1.5)
        self._thread = None

    def physical_activity_since(self, ts: float) -> bool:
        # Same clock as Executor (time.perf_counter): mixing time.time() with perf_counter made
        # every abortable action fail after any earlier physical input.
        return self.last_activity_ts > ts

    def physical_mouse_position(self) -> tuple[int, int] | None:
        """Last real mouse position, excluding injected and promoted tablet input."""
        return self._physical_mouse_xy

    def mouse_moved_since(self, ts: float) -> bool:
        """True if the human moved the physical mouse after ``ts`` (guards borrowed-pointer actions)."""
        return self.last_mouse_move_ts > ts

    def global_input_since(self, ts: float) -> bool:
        """Global input matters only while sharing the physical keyboard or pointer."""
        return max(self.last_global_input_ts, self.last_mouse_move_ts) > ts

    def injected_mouse_since(self, ts: float) -> bool:
        """Detect unexpected mouse promotion during a secondary-touch gesture."""
        return self.last_injected_mouse_ts > ts

    def _mark_activity(self, now: float | None = None) -> float:
        ts = time.perf_counter() if now is None else float(now)
        self.last_activity_ts = ts
        self._move_accum = 0.0
        cb = self.on_activity
        if cb is not None:
            try:
                cb()
            except Exception:
                pass
        return ts

    def _in_scope(self, point: tuple[int, int] | None = None) -> bool:
        fn = self.scope_fn
        if fn is None:
            return True
        try:
            return bool(fn(point, int(foreground_hwnd() or 0)))
        except Exception:
            return True

    def _note_mouse_move(self, x: int, y: int, now: float | None = None, *, in_scope: bool = True) -> bool:
        """Count physical mouse movement; only a real move (>= takeover_move_px) counts as activity."""
        if self._last_mouse_xy is None:
            self._last_mouse_xy = (int(x), int(y))
            return False
        lx, ly = self._last_mouse_xy
        self._last_mouse_xy = (int(x), int(y))
        if not in_scope:
            self._move_accum = 0.0
            return False
        self._move_accum += math.hypot(int(x) - lx, int(y) - ly)
        if self._move_accum >= self.move_threshold_px:
            self._mark_activity(now)
            return True
        return False

    def mark_agent_action(self) -> float:
        return time.perf_counter()

    # -- hook thread ---------------------------------------------------------
    def _run(self) -> None:
        self._tid = int(kernel32.GetCurrentThreadId())
        try:
            self._kbd_proc = HOOKPROC(self._kbd_proc_fn)
            self._mouse_proc = HOOKPROC(self._mouse_proc_fn)
            self._kbd_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kbd_proc, None, 0)
            self._mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc, None, 0)
            self.hooked = bool(self._kbd_hook)
        except Exception:
            self.hooked = False
        self._ready.set()
        msg = wintypes.MSG()
        while not self._stop.is_set():
            try:
                r = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            except Exception:
                break
            if r <= 0:
                break
            try:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            except Exception:
                pass
        for h in (self._kbd_hook, self._mouse_hook):
            if h:
                try:
                    user32.UnhookWindowsHookEx(h)
                except Exception:
                    pass
        self._kbd_hook = self._mouse_hook = None
        self.hooked = False

    def _kbd_proc_fn(self, n_code, w_param, l_param):
        try:
            if n_code >= 0:
                info = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                injected = bool(info.flags & (LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED))
                self._on_key(
                    int(info.vkCode),
                    w_param in (WM_KEYDOWN, WM_SYSKEYDOWN),
                    w_param in (WM_KEYUP, WM_SYSKEYUP),
                    injected,
                    time.perf_counter(),
                )
        except Exception:
            pass
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def _on_key(self, vk: int, down: bool, up: bool, injected: bool, now: float | None = None) -> None:
        """Handle one low-level keyboard event (pure entry point for tests)."""
        if injected:
            return
        now = time.perf_counter() if now is None else float(now)
        # Confirmation pill: physical Enter = yes, Esc = no, regardless of window focus.
        handler = self.key_decision_handler
        confirm_key = handler is not None and vk in (0x0D, VK_ESCAPE)
        if not confirm_key:
            self.last_keyboard_ts = now
            self.last_global_input_ts = now
        if self._in_scope(None) and not confirm_key:
            self._mark_activity(now)
        skip_kill = False
        if down and confirm_key:
            skip_kill = vk == VK_ESCAPE
            try:
                handler(vk == 0x0D)
            except Exception:
                pass
        # Esc twice within 1s = kill switch.
        if down and vk == VK_ESCAPE and not skip_kill:
            self._esc_times.append(now)
            if len(self._esc_times) >= 2 and (self._esc_times[-1] - self._esc_times[-2]) <= 1.0:
                self._esc_times.clear()
                if self.on_kill is not None:
                    try:
                        self.on_kill()
                    except Exception:
                        pass
        # Modifier state (both sides normalized).
        norm = _MOD_NORMALIZE.get(vk)
        if norm is not None:
            if down:
                self._mods_down.add(norm)
            elif up:
                self._mods_down.discard(norm)
        # PTT combo detection.
        if down or up:
            key = _key_name(vk)
            if down and key == self._combo_main:
                if self._combo_mods.issubset(self._mods_down) and not self._combo_active:
                    self._combo_active = True
                    if self.on_ptt_down is not None:
                        try:
                            self.on_ptt_down()
                        except Exception:
                            pass
            if up and self._combo_active and (key == self._combo_main or norm is not None):
                self._combo_active = False
                if self.on_ptt_up is not None:
                    try:
                        self.on_ptt_up()
                    except Exception:
                        pass
            # Second global shortcut (e.g. show/hide popup).
            if self._toggle_main and (down or up):
                key_ok = _key_name(vk) == self._toggle_main
                if down and key_ok and self._toggle_mods.issubset(self._mods_down) and not self._toggle_active:
                    self._toggle_active = True
                    if self.on_toggle is not None:
                        try:
                            self.on_toggle()
                        except Exception:
                            pass
                if up and self._toggle_active and (key_ok or norm is not None):
                    self._toggle_active = False
            # Third global shortcut: start/stop hands-free listening (e.g. Ctrl+Shift+Space).
            if self._listen_main and (down or up):
                key_ok = _key_name(vk) == self._listen_main
                if down and key_ok and self._listen_mods.issubset(self._mods_down) and not self._listen_active:
                    self._listen_active = True
                    if self.on_listen_toggle is not None:
                        try:
                            self.on_listen_toggle()
                        except Exception:
                            pass
                if up and self._listen_active and (key_ok or norm is not None):
                    self._listen_active = False

    def _mouse_proc_fn(self, n_code, w_param, l_param):
        try:
            if n_code >= 0:
                info = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                injected = bool(info.flags & (LLMHF_INJECTED | LLMHF_LOWER_IL_INJECTED))
                tablet = int(info.dwExtraInfo) & _TABLET_SIGNATURE_MASK == _TABLET_SIGNATURE
                self._on_mouse(w_param, int(info.pt.x), int(info.pt.y), injected, time.perf_counter(), tablet=tablet)
        except Exception:
            pass
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def _on_mouse(self, w_param: int, x: int, y: int, injected: bool, now: float | None = None, *, tablet: bool = False) -> None:
        """Handle one low-level mouse event (pure entry point for tests)."""
        if injected:
            self.last_injected_mouse_ts = time.perf_counter() if now is None else float(now)
            return
        if w_param not in (
            WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONDOWN, WM_RBUTTONUP,
            WM_MBUTTONDOWN, WM_MBUTTONUP, WM_MOUSEWHEEL, WM_MOUSEHWHEEL, WM_XBUTTONDOWN, WM_XBUTTONUP,
        ):
            return
        now = time.perf_counter() if now is None else float(now)
        # Tablet input still participates in the existing takeover policy, but
        # must never redirect the physical-mouse witness to a touch contact.
        if tablet:
            # Windows can promote a tablet contact without setting the
            # LLMHF_INJECTED flag. A legacy touch gesture must stop on either
            # indication, while real tablet activity remains in the takeover path.
            self.last_injected_mouse_ts = now
        else:
            self._physical_mouse_xy = (int(x), int(y))
        if w_param == WM_MOUSEMOVE:
            # Always timestamp physical movement: borrowed-pointer actions abort if the human moves.
            self.last_mouse_move_ts = now
            if not self.mouse_takeover:
                return
            in_scope = self._in_scope((int(x), int(y)))
            self._note_mouse_move(int(x), int(y), now, in_scope=in_scope)
            return
        # Button/wheel presses always count as human activity when in scope, even in own-cursor
        # mode (movement is free, but clicks/drags/wheel take priority over the agent).
        self.last_global_input_ts = now
        self._last_mouse_xy = (int(x), int(y))
        in_scope = self._in_scope((int(x), int(y)))
        if in_scope:
            self._mark_activity(now)
        else:
            self._move_accum = 0.0


class NullMonitor:
    """No-op monitor for headless/tests."""

    hooked = False
    last_activity_ts = 0.0
    last_mouse_move_ts = 0.0

    def __init__(self, combo: str = "ctrl+alt+space", toggle_combo: str | None = None):
        self.combo = combo
        self.toggle_combo = toggle_combo
        self.scope_fn = None
        self.on_ptt_down = None
        self.on_ptt_up = None
        self.on_kill = None
        self.on_activity = None
        self.on_toggle = None

    def start(self) -> bool:
        return False

    def stop(self) -> None:
        pass

    def physical_activity_since(self, ts: float) -> bool:
        return False

    def mouse_moved_since(self, ts: float) -> bool:
        return False

    def mark_agent_action(self) -> float:
        return time.perf_counter()
