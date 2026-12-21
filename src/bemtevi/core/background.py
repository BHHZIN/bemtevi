"""Background actions: operate the observed window WITHOUT moving the physical cursor.

Strategy:
  1. UI Automation patterns on the target element / element under the point (Invoke, Toggle, SelectionItem,
     ExpandCollapse, LegacyIAccessible DoDefaultAction, ValuePattern);
  2. window messages posted to the target's deepest child / focus control (WM_LBUTTON*, WM_CHAR,
     WM_MOUSEWHEEL / WM_MOUSEHWHEEL, WM_KEY*).

Everything is best-effort: apps that ignore synthetic messages get a clear error instead of a silent
foreground fallback (unless the caller opts into `desktop.background_fallback`).
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from typing import Any

from .winapi import IS_WINDOWS

if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
else:  # pragma: no cover
    user32 = None

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0201, 0x0202
WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0204, 0x0205
WM_MBUTTONDOWN, WM_MBUTTONUP = 0x0207, 0x0208
WM_MOUSEWHEEL, WM_MOUSEHWHEEL = 0x020A, 0x020E
WM_KEYDOWN, WM_KEYUP, WM_CHAR = 0x0100, 0x0101, 0x0102
MK_LBUTTON, MK_RBUTTON, MK_MBUTTON = 0x0001, 0x0002, 0x0010
WHEEL_DELTA = 120

_BUTTONS = {
    "left": (WM_LBUTTONDOWN, WM_LBUTTONUP, MK_LBUTTON),
    "right": (WM_RBUTTONDOWN, WM_RBUTTONUP, MK_RBUTTON),
    "middle": (WM_MBUTTONDOWN, WM_MBUTTONUP, MK_MBUTTON),
}


def _post(hwnd: int, msg: int, wparam: int = 0, lparam: int = 0) -> bool:
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        return bool(user32.PostMessageW(int(hwnd), int(msg), int(wparam) & 0xFFFFFFFF, int(lparam)))
    except Exception:
        return False


def _lparam_xy(x: int, y: int) -> int:
    return ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)


def _client_lparam(hwnd: int, sx: int, sy: int) -> int | None:
    try:
        import win32gui

        cx, cy = win32gui.ScreenToClient(int(hwnd), (int(sx), int(sy)))
        return _lparam_xy(cx, cy)
    except Exception:
        return None


def _deepest_child_at(hwnd: int, sx: int, sy: int) -> int:
    """Deepest visible+enabled child window containing screen point (sx, sy), else hwnd itself."""
    if not IS_WINDOWS or not hwnd:
        return int(hwnd or 0)
    best_area = float("inf")
    best = int(hwnd)
    try:
        import win32gui

        children: list[int] = []
        win32gui.EnumChildWindows(int(hwnd), lambda h, acc: acc.append(h), children)
        for ch in children:
            try:
                if not win32gui.IsWindowVisible(ch) or not win32gui.IsWindowEnabled(ch):
                    continue
                l, t, r, b = win32gui.GetWindowRect(ch)
                if l <= sx < r and t <= sy < b:
                    area = max(1, r - l) * max(1, b - t)
                    if area < best_area:
                        best_area = area
                        best = int(ch)
            except Exception:
                continue
    except Exception:
        pass
    return best


def _focused_hwnd(hwnd: int) -> int:
    """HWND that has keyboard focus inside the target window's GUI thread (works while it is in background)."""
    if not IS_WINDOWS or not hwnd:
        return 0
    try:
        tid = user32.GetWindowThreadProcessId(int(hwnd), None)
        if not tid:
            return 0

        class GUITHREADINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("hwndActive", wintypes.HWND), ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND),
                ("hwndMenuOwner", wintypes.HWND), ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND),
                ("rcCaret", wintypes.RECT),
            ]

        gti = GUITHREADINFO()
        gti.cbSize = ctypes.sizeof(GUITHREADINFO)
        if user32.GetGUIThreadInfo(int(tid), ctypes.byref(gti)):
            return int(gti.hwndFocus or 0)
    except Exception:
        pass
    return 0


# ---------------------------------------------------------------------------
# UI Automation helpers
# ---------------------------------------------------------------------------

def _uia_find(hwnd: int, runtime_id: str):
    if not runtime_id:
        return None
    try:
        import uiautomation as auto

        auto.SetGlobalSearchTimeout(0.5)
        root = auto.ControlFromHandle(int(hwnd))
        if root is None:
            return None
        stack: list[tuple[Any, int]] = [(root, 0)]
        seen = 0
        while stack and seen < 600:
            ctrl, depth = stack.pop()
            seen += 1
            try:
                if str(ctrl.GetRuntimeId()) == str(runtime_id):
                    return ctrl
                if depth < 14:
                    try:
                        kids = ctrl.GetChildren()
                    except Exception:
                        kids = []
                    for kid in reversed(kids):
                        stack.append((kid, depth + 1))
            except Exception:
                continue
    except Exception:
        return None
    return None


def _uia_click(ctrl: Any) -> str | None:
    """Try UIA click-like patterns on ctrl; return the pattern name used or None."""
    if ctrl is None:
        return None
    attempts = (
        ("Invoke", "GetInvokePattern", lambda p: p.Invoke()),
        ("Toggle", "GetTogglePattern", lambda p: p.Toggle()),
        ("SelectionItem", "GetSelectionItemPattern", lambda p: p.Select()),
        ("ExpandCollapse", "GetExpandCollapsePattern", lambda p: p.Expand()),
        ("Legacy", "GetLegacyIAccessiblePattern", lambda p: p.DoDefaultAction()),
    )
    for label, getter, action in attempts:
        try:
            fn = getattr(ctrl, getter, None)
            if fn is None:
                continue
            pat = fn()
            if pat is None:
                continue
            action(pat)
            return label
        except Exception:
            continue
    return None


def _uia_click_or_ancestor(ctrl: Any) -> str | None:
    cur = ctrl
    for _ in range(4):
        if cur is None:
            break
        used = _uia_click(cur)
        if used:
            return used
        try:
            cur = cur.GetParentControl()
        except Exception:
            cur = None
    return None


# ---------------------------------------------------------------------------
# Public background actions (all return (ok, detail))
# ---------------------------------------------------------------------------

def click_background(
    hwnd: int, x: int, y: int, button: str = "left", count: int = 1, element: Any = None, abort_check=None,
) -> tuple[bool, str]:
    if not IS_WINDOWS:
        return False, "background requer Windows"
    x, y = int(x), int(y)
    if abort_check is not None and abort_check():
        return False, "background interrompido"
    ctrl = None
    if element is not None and getattr(element, "runtime_id", ""):
        ctrl = _uia_find(hwnd, element.runtime_id)
    if ctrl is None:
        try:
            import uiautomation as auto

            auto.SetGlobalSearchTimeout(0.4)
            ctrl = auto.ControlFromPoint(x, y)
        except Exception:
            ctrl = None
    if ctrl is not None:
        used = _uia_click_or_ancestor(ctrl)
        if used:
            if count > 1:
                # Double click on a pattern-driven control: toggle twice when possible.
                used2 = _uia_click_or_ancestor(ctrl)
                if used2:
                    used += " x2"
            return True, f"UIA {used}"
    # Fallback: post mouse messages to the deepest child window at the point (does not move the cursor).
    target = _deepest_child_at(hwnd, x, y)
    lp = _client_lparam(target, x, y)
    if lp is None:
        return False, "background: ponto fora da janela alvo"
    down, up, mk = _BUTTONS.get(button, _BUTTONS["left"])
    ok = True
    for i in range(max(1, int(count))):
        if abort_check is not None and abort_check():
            return False, "background interrompido"
        ok = _post(target, WM_MOUSEMOVE, 0, lp) and ok
        ok = _post(target, down, mk, lp) and ok
        time.sleep(0.02)
        ok = _post(target, up, 0, lp) and ok
        if i + 1 < int(count):
            time.sleep(0.05)
    if not ok:
        return False, "background: PostMessage de clique falhou"
    return True, "PostMessage mouse"


def _post_chars(hwnd: int, text: str, abort_check=None) -> bool:
    if not hwnd:
        return False
    units = str(text).encode("utf-16-le")
    ok = True
    for i in range(0, len(units), 2):
        if abort_check is not None and abort_check():
            return False
        code = int.from_bytes(units[i : i + 2], "little")
        if code == 0x0A:  # newline → CR for edit controls
            code = 0x0D
        ok = _post(hwnd, WM_CHAR, code, 1) and ok
        time.sleep(0.003)
    return ok


def type_background(hwnd: int, text: str, element: Any = None, abort_check=None) -> tuple[bool, str]:
    if not IS_WINDOWS:
        return False, "background requer Windows"
    text = str(text or "")
    if not text:
        return True, ""
    ctrl = None
    if element is not None and getattr(element, "runtime_id", ""):
        ctrl = _uia_find(hwnd, element.runtime_id)
    if ctrl is not None:
        # 1) native edit control of the element: WM_CHAR appends at the caret just like typing.
        target_hwnd = 0
        try:
            target_hwnd = int(ctrl.NativeWindowHandle or 0)
        except Exception:
            target_hwnd = 0
        if target_hwnd and _post_chars(target_hwnd, text, abort_check):
            return True, "WM_CHAR (elemento)"
        # 2) value pattern (replaces/appends the field value without keyboard focus).
        try:
            vp = ctrl.GetValuePattern()
            if vp is not None:
                try:
                    if vp.IsReadOnly:
                        return False, "background: campo somente leitura"
                except Exception:
                    pass
                cur = str(vp.Value or "")
                vp.SetValue(cur + text)
                return True, "UIA ValuePattern"
        except Exception:
            pass
        # 3) click/focus the element through UIA, then post chars to the thread's focused control.
        _uia_click_or_ancestor(ctrl)
        time.sleep(0.05)
        focus = _focused_hwnd(hwnd)
        if focus and _post_chars(focus, text, abort_check):
            return True, "WM_CHAR (foco após UIA)"
    focus = _focused_hwnd(hwnd)
    if focus and _post_chars(focus, text, abort_check):
        return True, "WM_CHAR (foco da janela)"
    return False, "background: não achei campo editável (use o modo foreground ou aponte um EditControl)"


def press_background(hwnd: int, keys: str, abort_check=None) -> tuple[bool, str]:
    if not IS_WINDOWS:
        return False, "background requer Windows"
    from . import act

    try:
        tokens = act.parse_key_combo(str(keys))
    except Exception as exc:
        return False, str(exc)
    if abort_check is not None and abort_check():
        return False, "background interrompido"
    target = _focused_hwnd(hwnd) or int(hwnd)

    def _send_key(vk: int, up: bool = False) -> bool:
        scan = int(user32.MapVirtualKeyW(int(vk), 0))
        lp = 1 | ((scan & 0xFF) << 16)
        if up:
            lp |= (1 << 30) | (1 << 31)
        return _post(target, WM_KEYUP if up else WM_KEYDOWN, int(vk), lp)

    pressed: list[int] = []
    try:
        for tok in tokens[:-1]:
            vk, _ = act._vk_and_shift(tok)
            _send_key(vk)
            pressed.append(vk)
            time.sleep(0.004)
        key_vk, need_shift = act._vk_and_shift(tokens[-1])
        if need_shift:
            _send_key(0x10)
            pressed.append(0x10)
        _send_key(key_vk)
        time.sleep(0.02)
        _send_key(key_vk, up=True)
        for mod in reversed(pressed):
            _send_key(mod, up=True)
            time.sleep(0.004)
        return True, "PostMessage teclas"
    except Exception as exc:
        for mod in reversed(pressed):
            try:
                _send_key(mod, up=True)
            except Exception:
                pass
        return False, f"background teclas: {exc}"


def scroll_background(hwnd: int, x: int, y: int, dx: int, dy: int) -> tuple[bool, str]:
    if not IS_WINDOWS:
        return False, "background requer Windows"
    x, y, dx, dy = int(x), int(y), int(dx), int(dy)
    if not dx and not dy:
        return True, "nada a rolar"
    target = _deepest_child_at(hwnd, x, y)
    lp = _lparam_xy(x, y)  # wheel messages take screen coordinates
    ok = True
    if dy:
        delta = -WHEEL_DELTA if dy > 0 else WHEEL_DELTA  # dy>0 = scroll down (negative wheel delta)
        wp = (delta & 0xFFFF) << 16
        for _ in range(abs(dy)):
            ok = _post(target, WM_MOUSEWHEEL, wp, lp) and ok
            if not ok:
                break
            time.sleep(0.025)
    if ok and dx:
        delta = WHEEL_DELTA if dx > 0 else -WHEEL_DELTA  # positive horizontal wheel = scroll right
        wp = (delta & 0xFFFF) << 16
        for _ in range(abs(dx)):
            ok = _post(target, WM_MOUSEHWHEEL, wp, lp) and ok
            if not ok:
                break
            time.sleep(0.025)
    return (True, "PostMessage wheel") if ok else (False, "background: PostMessage de scroll falhou")


def drag_background(
    hwnd: int, x1: int, y1: int, x2: int, y2: int, abort_check=None,
) -> tuple[bool, str]:
    if not IS_WINDOWS:
        return False, "background requer Windows"
    x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
    if abort_check is not None and abort_check():
        return False, "background interrompido"
    target = _deepest_child_at(hwnd, x1, y1)
    lp1 = _client_lparam(target, x1, y1)
    lp2 = _client_lparam(target, x2, y2)
    if lp1 is None or lp2 is None:
        return False, "background: pontos do arrasto fora da janela alvo"
    _post(target, WM_MOUSEMOVE, 0, lp1)
    _post(target, WM_LBUTTONDOWN, MK_LBUTTON, lp1)
    time.sleep(0.03)
    steps = 14
    for i in range(1, steps + 1):
        if abort_check is not None and abort_check():
            _post(target, WM_LBUTTONUP, 0, lp2)
            return False, "background interrompido"
        ix = int(round(x1 + (x2 - x1) * i / steps))
        iy = int(round(y1 + (y2 - y1) * i / steps))
        lp = _client_lparam(target, ix, iy)
        if lp is not None:
            _post(target, WM_MOUSEMOVE, MK_LBUTTON, lp)
        time.sleep(0.012)
    ok = _post(target, WM_LBUTTONUP, 0, lp2)
    return (True, "PostMessage drag") if ok else (False, "background: PostMessage de drag falhou")


__all__ = [
    "click_background", "type_background", "press_background", "scroll_background", "drag_background",
]
