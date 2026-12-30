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
import re
import struct
import time
from functools import partial
from typing import Any

from .uia import FramePasswordCheck, TypingBlocked, check_typing_control, check_typing_focus, runtime_key
from .winapi import IS_WINDOWS

if IS_WINDOWS:
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)

    class GUITHREADINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
            ("hwndActive", wintypes.HWND), ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND),
            ("hwndMenuOwner", wintypes.HWND), ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND),
            ("rcCaret", wintypes.RECT),
        ]
else:  # pragma: no cover
    wintypes = None
    user32 = None

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK = 0x0201, 0x0202, 0x0203
WM_RBUTTONDOWN, WM_RBUTTONUP, WM_RBUTTONDBLCLK = 0x0204, 0x0205, 0x0206
WM_MBUTTONDOWN, WM_MBUTTONUP, WM_MBUTTONDBLCLK = 0x0207, 0x0208, 0x0209
WM_MOUSEWHEEL, WM_MOUSEHWHEEL = 0x020A, 0x020E
WM_KEYDOWN, WM_KEYUP, WM_CHAR = 0x0100, 0x0101, 0x0102
MK_LBUTTON, MK_RBUTTON, MK_MBUTTON = 0x0001, 0x0002, 0x0010
WHEEL_DELTA = 120

_BUTTONS = {
    "left": (WM_LBUTTONDOWN, WM_LBUTTONUP, MK_LBUTTON, WM_LBUTTONDBLCLK),
    "right": (WM_RBUTTONDOWN, WM_RBUTTONUP, MK_RBUTTON, WM_RBUTTONDBLCLK),
    "middle": (WM_MBUTTONDOWN, WM_MBUTTONUP, MK_MBUTTON, WM_MBUTTONDBLCLK),
}

if IS_WINDOWS:
    try:
        user32.SendMessageTimeoutW.argtypes = [
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
            wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t),
        ]
        user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
    except Exception:
        pass

SMTO_ABORTIFHUNG = 0x0002
SMTO_BLOCK = 0x0001


def _post(hwnd: int, msg: int, wparam: int = 0, lparam: int = 0) -> bool:
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        return bool(user32.PostMessageW(int(hwnd), int(msg), int(wparam) & 0xFFFFFFFF, int(lparam)))
    except Exception:
        return False


def _lparam_xy(x: int, y: int) -> int:
    return ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)


def _sendmsg(hwnd: int, msg: int, wparam: int = 0, lparam: int = 0, timeout_ms: int = 260) -> bool:
    """Synchronous window message with a timeout; a return acknowledges the handler.

    Chromium handles WM_LBUTTON* but can activate its window, so shared-desktop
    pointer actions must be refused before reaching this transport.
    """
    return _message_result(hwnd, msg, wparam, lparam, timeout_ms) is not None


def _message_result(hwnd: int, msg: int, wparam: int = 0, lparam: int = 0, timeout_ms: int = 260) -> int | None:
    if not IS_WINDOWS or not hwnd:
        return None
    try:
        out = ctypes.c_size_t(0)
        res = user32.SendMessageTimeoutW(
            wintypes.HWND(int(hwnd)), int(msg), int(wparam) & 0xFFFFFFFF, int(lparam),
            SMTO_ABORTIFHUNG | SMTO_BLOCK, int(timeout_ms), ctypes.byref(out),
        )
        return int(out.value) if res else None
    except Exception:
        return None


def _is_chromium_window(hwnd: int) -> bool:
    try:
        import win32gui

        cls = str(win32gui.GetClassName(int(hwnd)) or "")
        return cls.startswith("Chrome_WidgetWin") or cls.startswith("Chrome_RenderWidgetHost")
    except Exception:
        return False


def shared_chromium_window(hwnd: int) -> bool:
    """Chromium pointer messages can activate the receiving top-level window."""
    if not _is_chromium_window(hwnd):
        return False
    from .workspace import separate_desktop

    return not separate_desktop(hwnd)


_CHROMIUM_POINTER_UNAVAILABLE = (
    "O Chromium pode tomar o foco ao receber eventos de mouse nesta área de trabalho. "
    "Use uma janela de navegador gerenciada pelo Bemtevi para ações por coordenadas e arrastos."
)


def refuse_chromium_pointer(hwnd: int) -> None:
    from .affinity import TargetUnavailable

    if shared_chromium_window(hwnd):
        raise TargetUnavailable(_CHROMIUM_POINTER_UNAVAILABLE)


def _winui_content_window(hwnd: int) -> bool:
    """True for WinUI 3 / Microsoft Paint windows that ignore synthetic WM_* drag messages."""
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        import win32con
        import win32gui

        h = int(hwnd)
        root = int(win32gui.GetAncestor(h, win32con.GA_ROOT) or h)
        cls = str(win32gui.GetClassName(root) or "")
        from .transport_capabilities import winui_drag_limited

        if winui_drag_limited(cls):
            return True
        found = {"winui": False}

        def _cb(child, _extra):
            try:
                c = str(win32gui.GetClassName(child) or "")
                if winui_drag_limited(cls, (c,)):
                    found["winui"] = True
                    return False
            except Exception:
                pass
            return True

        try:
            win32gui.EnumChildWindows(root, _cb, None)
        except Exception:
            pass
        return bool(found["winui"])
    except Exception:
        return False


def _point_on_window(hwnd: int, x: int, y: int) -> bool:
    """True when the top-most window at (x, y) belongs to hwnd's root window."""
    try:
        import win32con
        import win32gui

        h = int(win32gui.WindowFromPoint((int(x), int(y))) or 0)
        return bool(h) and int(win32gui.GetAncestor(h, win32con.GA_ROOT)) == int(hwnd)
    except Exception:
        return False


def _mouse_target(hwnd: int, x: int, y: int) -> tuple[int, int | None]:
    """(target hwnd, client lparam) for a background pointer message.

    Chromium's top-level HWND receives mouse messages on a positively verified
    detached desktop. Classic Win32 controls use the deepest child HWND.
    """
    hwnd = int(hwnd or 0)
    if not hwnd:
        return 0, None
    if _is_chromium_window(hwnd):
        return hwnd, _client_lparam(hwnd, x, y)
    target = _deepest_child_at(hwnd, x, y)
    return target, _client_lparam(target, x, y)


def _client_lparam(hwnd: int, sx: int, sy: int) -> int | None:
    try:
        import win32gui

        cx, cy = win32gui.ScreenToClient(int(hwnd), (int(sx), int(sy)))
        if not (-32768 <= cx <= 32767 and -32768 <= cy <= 32767):
            return None
        return _lparam_xy(cx, cy)
    except Exception:
        return None


def _deepest_child_at(hwnd: int, sx: int, sy: int) -> int:
    """Deepest visible+enabled child window containing screen point (sx, sy), else hwnd itself."""
    if not IS_WINDOWS or not hwnd:
        return int(hwnd or 0)
    best_area = float("inf")
    best_rect = None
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
                    # Toolbars and other controls may fill their host panel
                    # exactly. Break ties only within that same parent chain,
                    # preserving the original order of overlapping siblings.
                    rect = (l, t, r, b)
                    if area < best_area or (rect == best_rect and win32gui.IsChild(best, ch)):
                        best_area = area
                        best_rect = rect
                        best = int(ch)
            except Exception:
                continue
    except Exception:
        pass
    return best


def _belongs_to(hwnd: int, child: int) -> bool:
    """A GUI thread may own unrelated top-level windows."""
    if not hwnd or not child:
        return False
    try:
        import win32con
        import win32gui

        return int(win32gui.GetAncestor(child, win32con.GA_ROOT)) == int(hwnd)
    except Exception:
        return False


def _thread_focus(hwnd: int) -> int:
    """Raw GUI thread focus. Never use this HWND as a message destination."""
    if not IS_WINDOWS or not hwnd:
        return 0
    try:
        tid = user32.GetWindowThreadProcessId(int(hwnd), None)
        if not tid:
            return 0

        gti = GUITHREADINFO()
        gti.cbSize = ctypes.sizeof(GUITHREADINFO)
        if user32.GetGUIThreadInfo(int(tid), ctypes.byref(gti)):
            return int(gti.hwndFocus or 0)
    except Exception:
        pass
    return 0


def _focused_hwnd(hwnd: int) -> int:
    focus = _thread_focus(hwnd)
    return focus if _belongs_to(hwnd, focus) else 0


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
                if runtime_key(ctrl.GetRuntimeId()) == runtime_key(runtime_id):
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


def _uia_click(ctrl: Any, abort_check=None, *, include_legacy=True) -> str | None:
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
        if label == "Legacy" and not include_legacy:
            continue
        try:
            fn = getattr(ctrl, getter, None)
            if fn is None:
                continue
            pat = fn()
            if pat is None:
                continue
        except Exception:
            continue
        if abort_check is not None and abort_check():
            return None
        action(pat)
        return label
    return None


def state_pattern(element: Any) -> str | None:
    """Identify a discrete control. A list-item click selects, never opens, its target."""
    if not (getattr(element, "runtime_id", "") and getattr(element, "enabled", False)
            and not getattr(element, "password", True)):
        return None
    if element.role == "CheckBoxControl" and getattr(element, "toggle_state", None) is not None:
        return "Toggle"
    if (element.role in {"ListItemControl", "RadioButtonControl", "TabItemControl"}
            and getattr(element, "selected", None) is not None):
        return "SelectionItem"
    return None


def click_bound_element(hwnd: int, element: Any, x: int, y: int, abort_check=None) -> str | None:
    """Invoke an exact accessible control without relying on screen stacking.

    None means no input was dispatched. An exception from a pattern action is
    deliberately propagated: a message fallback could repeat an already delivered click.
    """
    if not IS_WINDOWS or element is None or not getattr(element, "runtime_id", ""):
        return None
    from .affinity import TargetUnavailable
    from .uia import scoped_control

    control = scoped_control(hwnd, element)
    if control is None:
        raise TargetUnavailable("O controle acessível mudou. Observe novamente.")
    if not (element.rect[0] <= x < element.rect[2] and element.rect[1] <= y < element.rect[3]):
        raise TargetUnavailable("O ponto não pertence ao controle acessível.")
    pattern = state_pattern(element)
    if pattern:
        # Invoke on a list item may open a document. Only use its selection
        # pattern. An unsupported getter is safe to fall back from before input.
        try:
            access = getattr(control, f"Get{pattern}Pattern", None)
            provider = access() if access else None
        except InterruptedError:
            raise
        except Exception:
            return None
        if provider is None:
            return None
        if abort_check is not None and abort_check():
            raise InterruptedError("Accessible action interrupted")
        sent = provider.Toggle(waitTime=0) if pattern == "Toggle" else provider.Select(waitTime=0)
        if sent is False:
            raise RuntimeError("Accessible action delivery uncertain")
        return pattern
    return _uia_click(control, abort_check, include_legacy=False)


def click_chromium_control(hwnd: int, element: Any, x: int, y: int, abort_check=None) -> str | None:
    """Use a single non-pointer pattern on a live, exact Chromium web control."""
    from .affinity import TargetUnavailable
    from .uia import chromium_web_control

    if not (IS_WINDOWS and element is not None and getattr(element, "runtime_id", "")
            and getattr(element, "enabled", False) and not getattr(element, "password", True)):
        return None
    if not (element.rect[0] <= x < element.rect[2] and element.rect[1] <= y < element.rect[3]):
        raise TargetUnavailable("O ponto não pertence ao controle acessível.")
    pattern = {
        "ButtonControl": "Invoke",
        "HyperlinkControl": "Invoke",
        "CheckBoxControl": "Toggle",
        "RadioButtonControl": "SelectionItem",
        "ListItemControl": "SelectionItem",
    }.get(element.role)
    if pattern is None:
        return None
    control = chromium_web_control(hwnd, element)
    if control is None:
        return None
    method = "Select" if pattern == "SelectionItem" else pattern
    state = None
    try:
        provider = getattr(control, f"Get{pattern}Pattern")()
        if provider is None and element.role == "ButtonControl":
            # Chromium exposes disclosure buttons via ExpandCollapse instead
            # of Invoke. Resolve the intended transition before any dispatch.
            provider = control.GetExpandCollapsePattern()
            if provider is not None:
                state = provider.ExpandCollapseState
                if type(state) is not int or state not in (0, 1):
                    return None
                if element.expanded is not None and element.expanded != bool(state):
                    raise TargetUnavailable("O estado do menu mudou. Observe novamente.")
                pattern = method = "Expand" if state == 0 else "Collapse"
    except (InterruptedError, TargetUnavailable):
        raise
    except Exception:
        return None
    if provider is None:
        return None
    if abort_check is not None and abort_check():
        raise InterruptedError("Accessible action interrupted")
    if state is not None and provider.ExpandCollapseState != state:
        raise TargetUnavailable("O menu mudou antes da ação. Observe novamente.")
    # Never try another pattern or a mouse message after an ambiguous call.
    if getattr(provider, method)(waitTime=0) is False:
        raise RuntimeError("Accessible action delivery uncertain")
    return pattern


def _uia_click_or_ancestor(ctrl: Any, abort_check=None) -> str | None:
    cur = ctrl
    for _ in range(4):
        if cur is None:
            break
        used = _uia_click(cur, abort_check)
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
    *, patterns: bool = True, calc_selection: bool = False, exclusive: bool = False,
) -> tuple[bool, str]:
    if not IS_WINDOWS:
        return False, "background requer Windows"
    x, y = int(x), int(y)
    if abort_check is not None and abort_check():
        return False, "background interrompido"
    if not (exclusive and not patterns and callable(abort_check)) and shared_chromium_window(hwnd):
        from .affinity import TargetUnavailable

        if patterns and element is not None and button == "left" and count == 1:
            used = click_chromium_control(hwnd, element, x, y, abort_check)
            if used:
                return True, f"UIA {used}"
        raise TargetUnavailable(_CHROMIUM_POINTER_UNAVAILABLE)
    ctrl = None
    if patterns and element is not None and getattr(element, "runtime_id", ""):
        ctrl = _uia_find(hwnd, element.runtime_id)
    if patterns and ctrl is None and _point_on_window(hwnd, x, y):
        # Only use the global point lookup when the target window is really on top at (x, y); otherwise it
        # could resolve a control of a covering window and report a fake success.
        try:
            import uiautomation as auto

            auto.SetGlobalSearchTimeout(0.4)
            ctrl = auto.ControlFromPoint(x, y)
            if not _point_on_window(hwnd, x, y):
                ctrl = None
        except Exception:
            ctrl = None
    if ctrl is not None and element is not None:
        # A runtime-id lookup that lands on a control whose real rect does not contain the target point is
        # stale/wrong (e.g. toolbar chrome): prefer the point lookup / synthetic messages.
        try:
            r = ctrl.BoundingRectangle
            if not (r.left <= x <= r.right and r.top <= y <= r.bottom):
                ctrl = None
        except Exception:
            pass
    if ctrl is not None and button == "left" and count == 1:
        used = _uia_click_or_ancestor(ctrl, abort_check)
        if used:
            return True, f"UIA {used}"
    down, up, mk, dbl = _BUTTONS.get(button, _BUTTONS["left"])
    if abort_check is not None and abort_check():
        return False, "background interrompido"
    # Only switch transports before BUTTONDOWN. A timeout after it is ambiguous:
    # the application may have already handled the click.
    target, lp = _mouse_target(hwnd, x, y)
    if lp is None or not target:
        return False, "background: ponto fora da janela alvo"
    timeout = 260 if _is_chromium_window(hwnd) else 160
    use_send = _sendmsg(target, WM_MOUSEMOVE, 0, lp, timeout)
    if not use_send:
        target = _deepest_child_at(hwnd, x, y)
        lp = _client_lparam(target, x, y)
        if lp is None or not _post(target, WM_MOUSEMOVE, 0, lp):
            return False, "background: ponto indisponível"
    def dispatch(control, message, flags, pos):
        if not use_send:
            return _post(control, message, flags, pos)
        # Calc can update its formula bar and accessibility tree on mouse-up.
        # Give that one dispatch time to return, without sleeping or replaying.
        if calc_selection:
            return _sendmsg(control, message, flags, pos, 900)
        return _sendmsg(control, message, flags, pos)

    clicks = max(1, int(count))
    for i in range(clicks):
        if abort_check is not None and abort_check():
            return False, "background interrompido"
        try:
            if not dispatch(target, dbl if i == 1 else down, mk, lp):
                raise RuntimeError("background: clique não confirmado")
            # A synchronous dispatch has already run the handler. Give posted
            # events a turn, without imposing a fixed delay on every control.
            if not use_send:
                time.sleep(0.005)
        finally:
            if not dispatch(target, up, 0, lp):
                raise RuntimeError("background: falha ao soltar botão")
        if i + 1 < clicks:
            time.sleep(0.045)
    return True, "SendMessage mouse" if use_send else "PostMessage mouse"


def _post_chars(hwnd: int, text: str, abort_check=None, *, after_first=None) -> bool:
    if not hwnd:
        return False
    units = str(text).replace("\r\n", "\n").encode("utf-16-le")
    total = len(units) // 2
    started = time.monotonic() if total > 8 else 0.0
    for i, (code,) in enumerate(struct.iter_unpack("<H", units)):
        if abort_check is not None and abort_check():
            raise InterruptedError("background interrompido")
        if code == 0x0A:  # newline → CR for edit controls
            code = 0x0D
        if not _post(hwnd, WM_CHAR, code, 1):
            if i:
                raise RuntimeError("WM_CHAR: digitação parcial, envio cancelado")
            return False
        if i == 0 and after_first is not None and total > 1 and code == ord("="):
            after_first()
        # Yield every eight units. Count time spent in live focus/password
        # checks toward pacing instead of always adding another millisecond.
        if (i + 1) % 8 == 0 and i + 1 < total:
            time.sleep(max(0.0, 0.001 - (time.monotonic() - started)))
            started = time.monotonic()
    return True


def _check_numeric_target(owner: int, target: int, check) -> None:
    import win32gui

    if check():
        raise InterruptedError("background interrupted")
    if (not _belongs_to(owner, target) or not win32gui.IsWindowEnabled(target)
            or win32gui.GetClassName(target).casefold() != "edit"):
        raise TypingBlocked(password=False)
    if win32gui.GetWindowLong(target, -16) & 0x20:
        raise TypingBlocked()


def _numeric_replacement(owner: int, target: int, text: str, check) -> bool | None:
    """Identify native decimal typing and whether its selection permits exact readback.

    None denotes another typing route. False keeps partial or unverified native
    selections editable without reading their contents.
    """
    if (not target or target == owner or len(text) > 48
            or not re.fullmatch(r"[+-]?[0-9]+(?:[.,][0-9]+)?", text)):
        return None
    import win32gui

    if win32gui.GetClassName(target).casefold() != "edit":
        return None
    _check_numeric_target(owner, target, check)
    length = _message_result(target, 0x000E)  # WM_GETTEXTLENGTH
    _check_numeric_target(owner, target, check)
    if length is None or not 0 <= length <= 65535:
        return False
    selection = _message_result(target, 0x00B0)  # EM_GETSEL
    _check_numeric_target(owner, target, check)
    if selection != length << 16:
        return False
    confirmed = _message_result(target, 0x000E)
    _check_numeric_target(owner, target, check)
    return confirmed == length


def _verify_decimal(owner: int, target: int, expected: str, check) -> None:
    """Check the typed value in process memory. Do not return or log the field contents."""
    deadline = time.monotonic() + .22
    while True:
        _check_numeric_target(owner, target, check)
        length = _message_result(target, 0x000E, timeout_ms=90)  # WM_GETTEXTLENGTH
        _check_numeric_target(owner, target, check)
        if length == len(expected):
            # Only read the expected short replacement, plus a truncation sentinel.
            size = len(expected) + 2
            buf = ctypes.create_unicode_buffer(size)
            try:
                length = _message_result(target, 0x000D, size, ctypes.addressof(buf), 90)  # WM_GETTEXT
                matches = length == len(expected) and buf.value == expected
            finally:
                ctypes.memset(ctypes.addressof(buf), 0, ctypes.sizeof(buf))
            _check_numeric_target(owner, target, check)
            if matches:
                return
        if length is None or time.monotonic() >= deadline:
            # The application received WM_CHAR. Neither a resend nor a
            # foreground fallback is safe even when the field rejected it.
            raise RuntimeError("Numeric input did not match the displayed field. Inspect before continuing.")
        time.sleep(.012)


def type_background(hwnd: int, text: str, element: Any = None, abort_check=None, *,
                    patterns: bool = True, after_first=None) -> tuple[bool, str]:
    if not IS_WINDOWS:
        return False, "background requer Windows"
    text = str(text or "")
    if not text:
        return True, ""
    if abort_check is not None and abort_check():
        return False, "background interrompido"
    if element is not None:
        ctrl = _uia_find(hwnd, getattr(element, "runtime_id", ""))
        if ctrl is None:
            return False, "background: campo não localizado"
        check_typing_control(ctrl)
        try:
            target_hwnd = int(ctrl.NativeWindowHandle or 0)
        except Exception:
            target_hwnd = 0
        if target_hwnd and target_hwnd != hwnd and _belongs_to(hwnd, target_hwnd):
            def check_field():
                if abort_check is not None and abort_check():
                    return True
                if not _belongs_to(hwnd, target_hwnd):
                    raise TypingBlocked(password=False)
                check_typing_control(ctrl, element)
                return False

            numeric = _numeric_replacement(hwnd, target_hwnd, text, check_field)
            send_check = partial(_check_numeric_target, hwnd, target_hwnd, check_field) if numeric is not None else check_field
            if _post_chars(target_hwnd, text, send_check, after_first=after_first):
                if numeric:
                    _verify_decimal(hwnd, target_hwnd, text, check_field)
                    return True, "Verified numeric replacement"
                return True, "WM_CHAR (elemento)"
            if numeric is not None:
                raise RuntimeError("Numeric replacement dispatch failed. Inspect before continuing.")
        if not patterns:
            return False, "O controle exige foco para receber texto. Ação adiada."
        try:
            vp = ctrl.GetValuePattern()
            if vp is None or vp.IsReadOnly:
                return False, "background: campo sem suporte à escrita"
            cur = str(vp.Value or "")
        except Exception:
            return False, "background: campo sem ValuePattern"
        if abort_check is not None and abort_check():
            return False, "background interrompido"
        # A failed SetValue may already have modified the field. Never replay the text.
        vp.SetValue(cur + text)
        return True, "UIA ValuePattern"
    # Only unqualified typing can intentionally address the focused control.
    focus = _focused_hwnd(hwnd)
    frame_check = FramePasswordCheck() if focus == hwnd else None

    def stop_typing() -> bool:
        if abort_check is not None and abort_check():
            return True
        if _focused_hwnd(hwnd) != focus:
            raise TypingBlocked(password=False)
        if frame_check is None:
            check_typing_focus(hwnd, focus)
        else:
            check_typing_focus(hwnd, focus, frame_check=frame_check)
        return bool(abort_check is not None and abort_check())

    numeric = _numeric_replacement(hwnd, focus, text, stop_typing)
    send_check = partial(_check_numeric_target, hwnd, focus, stop_typing) if numeric is not None else stop_typing
    if focus and _post_chars(focus, text, send_check, after_first=after_first):
        if numeric:
            _verify_decimal(hwnd, focus, text, stop_typing)
            return True, "Verified numeric replacement"
        return True, "WM_CHAR (foco da janela)"
    if numeric is not None:
        raise RuntimeError("Numeric replacement dispatch failed. Inspect before continuing.")
    return False, "background: não achei campo editável (use o modo foreground ou aponte um EditControl)"


def _select_all_edit(hwnd: int, target: int, abort_check=None) -> tuple[bool, str] | None:
    """Select an Edit control's contents without global modifier state or reading the text."""
    import win32gui

    try:
        if not target or target == hwnd or win32gui.GetClassName(target).casefold() != "edit":
            return None

        def allowed():
            return (not (abort_check and abort_check()) and _focused_hwnd(hwnd) == target
                    and _belongs_to(hwnd, target) and win32gui.IsWindowVisible(target)
                    and win32gui.IsWindowEnabled(target) and win32gui.GetClassName(target).casefold() == "edit"
                    and not (win32gui.GetWindowLong(target, -16) & 0x20))

        if not allowed():
            return False, "Edit control is unavailable or protected."
        check_typing_focus(hwnd, target)
        length = _message_result(target, 0x000E)  # WM_GETTEXTLENGTH
        # The packed EM_GETSEL result cannot prove larger selections.
        if length is None or length > 0xFFFF or not allowed():
            return False, "Unable to verify edit control length or focus."
        if _message_result(target, 0x00B1, 0, -1) is None or not allowed():  # EM_SETSEL
            return False, "Unconfirmed selection. Inspect before continuing."
        selection = _message_result(target, 0x00B0)  # EM_GETSEL
        if (selection != length << 16 or not allowed()
                or _message_result(target, 0x000E) != length or not allowed()):
            return False, "Edit selection changed. Inspect before continuing."
        return True, "Verified native edit selection"
    except (OSError, TypingBlocked):
        return False, "Cannot confirm native edit selection."


def press_background(hwnd: int, keys: str, abort_check=None, *, grid_commit=False) -> tuple[bool, str]:
    if not IS_WINDOWS:
        return False, "background requer Windows"
    from . import act

    try:
        tokens = act.parse_key_combo(str(keys))
    except Exception as exc:
        return False, str(exc)
    if abort_check is not None and abort_check():
        return False, "background interrompido"
    focused = _focused_hwnd(hwnd)
    if not focused:
        try:
            import win32gui

            if win32gui.GetClassName(hwnd) == "SALFRAME":
                return False, "O editor ativo pertence a outro documento. Observe novamente."
        except Exception:
            pass
    target = focused or int(hwnd)
    if focused and [key.casefold() for key in tokens] == ["ctrl", "a"]:
        selection = _select_all_edit(hwnd, focused, abort_check)
        if selection is not None:
            return selection

    def _send_key(vk: int, up: bool = False) -> bool:
        scan = int(user32.MapVirtualKeyW(int(vk), 0))
        lp = 1 | ((scan & 0xFF) << 16)
        if up:
            lp |= (1 << 30) | (1 << 31)
        return _post(target, WM_KEYUP if up else WM_KEYDOWN, int(vk), lp)

    pressed: list[int] = []
    try:
        modifiers = [act._vk_and_shift(tok)[0] for tok in tokens[:-1]]
        key_vk, need_shift = act._vk_and_shift(tokens[-1])
        if need_shift and 0x10 not in modifiers:
            modifiers.append(0x10)
        for vk in [*modifiers, key_vk]:
            if abort_check is not None and abort_check():
                raise InterruptedError("background interrompido")
            if focused and _focused_hwnd(hwnd) != focused:
                raise InterruptedError("O campo mudou durante a sequência de teclas")
            if not _send_key(vk):
                if pressed:
                    raise RuntimeError("background: envio parcial de teclas")
                return False, "background: falha ao enviar tecla"
            pressed.append(vk)
            # Directional messages are enqueued in order. They need no
            # physical key hold. Retain the delay for modifiers and editors.
            # The grid waits for the live cell transition after key-up.
            commit = grid_commit and key_vk in (0x09, 0x0D)
            if modifiers or (not commit and key_vk not in (0x25, 0x26, 0x27, 0x28)):
                time.sleep(0.02 if vk == key_vk else 0.004)
    finally:
        released = True
        for vk in reversed(pressed):
            released = _send_key(vk, up=True) and released
        if not released:
            raise RuntimeError("background: falha ao soltar tecla")
    return True, "PostMessage teclas"


def scroll_background(hwnd: int, x: int, y: int, dx: int, dy: int, *, abort_check=None) -> tuple[bool, str]:
    if not IS_WINDOWS:
        return False, "background requer Windows"
    x, y, dx, dy = int(x), int(y), int(dx), int(dy)
    if not dx and not dy:
        return True, "nada a rolar"
    target, _lp = _mouse_target(hwnd, x, y)
    lp = _lparam_xy(x, y)  # wheel messages take screen coordinates
    if not target:
        return False, "background: janela de rolagem indisponível"
    # Once dispatched, a timeout does not tell us whether the wheel step was
    # consumed. Never post it again or let the executor replay the whole scroll.
    for message, steps in ((WM_MOUSEWHEEL, -dy), (WM_MOUSEHWHEEL, dx)):
        delta = WHEEL_DELTA if steps > 0 else -WHEEL_DELTA
        wp = (delta & 0xFFFF) << 16
        for _ in range(abs(steps)):
            if abort_check is not None and abort_check():
                raise InterruptedError("background interrompido")
            if not _sendmsg(target, message, wp, lp):
                raise RuntimeError("background: entrega da rolagem não confirmada")
            time.sleep(0.025)
    if abort_check is not None and abort_check():
        raise InterruptedError("background interrompido")
    return True, "SendMessage wheel"


def drag_background(
    hwnd: int, x1: int, y1: int, x2: int, y2: int, abort_check=None, *, on_sample=None,
    path=None, delay: float = 0.007, exclusive: bool = False,
) -> tuple[bool, str]:
    if not IS_WINDOWS:
        return False, "background requer Windows"
    x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
    if abort_check is not None and abort_check():
        return False, "background interrompido"
    if not (exclusive and callable(abort_check) and callable(on_sample)):
        refuse_chromium_pointer(hwnd)
    if _winui_content_window(hwnd):
        # Paint/WinUI content ignores synthetic mouse messages (SendMessage returns TRUE without
        # drawing). Do not claim success or silently switch to physical input.
        return False, "background: arrasto não suportado nesta janela (WinUI/Paint)"
    if path is not None and (not path or len(path) > 4096 or path[0] != (x1, y1) or path[-1] != (x2, y2)):
        return False, "background: trajetória inválida"
    target, lp1 = _mouse_target(hwnd, x1, y1)
    _, lp2 = _mouse_target(hwnd, x2, y2)
    if lp1 is None or lp2 is None:
        return False, "background: pontos do arrasto fora da janela alvo"
    timeout = 200 if _is_chromium_window(hwnd) else 120
    receiver_valid = None
    if path is not None:
        # A continuous stroke stays on the control that received DOWN. Verify
        # its identity before each sample (and release), even if the parent
        # window still exists. Never send UP to a reused unrelated HWND.
        import win32con
        import win32gui

        from .winapi import window_pid

        receiver_pid = window_pid(target)

        def receiver_valid():
            return bool(receiver_pid and win32gui.IsWindow(target) and window_pid(target) == receiver_pid
                        and win32gui.GetAncestor(target, win32con.GA_ROOT) == hwnd)

        if not receiver_valid():
            return False, "background: controle da trajetória indisponível"
    if on_sample is not None:
        on_sample((x1,y1))
    use_send = _sendmsg(target, WM_MOUSEMOVE, 0, lp1, timeout)
    if path is not None and not use_send:
        return False, "background: trajetória contínua não suportada"
    dispatch = _sendmsg if use_send else _post
    if not use_send and not _post(target, WM_MOUSEMOVE, 0, lp1):
        return False, "background: falha ao iniciar arrasto"
    if abort_check is not None and abort_check():
        return False, "background interrompido"
    if receiver_valid is not None and not receiver_valid():
        return False, "background: controle da trajetória mudou"
    last = lp1
    try:
        if not dispatch(target, WM_LBUTTONDOWN, MK_LBUTTON, lp1):
            raise RuntimeError("background: início do arrasto não confirmado")
        time.sleep(0.03)
        moves = path[1:] if path is not None else (
            (int(round(x1 + (x2 - x1) * i / 14)), int(round(y1 + (y2 - y1) * i / 14)))
            for i in range(1, 15)
        )
        for ix, iy in moves:
            if abort_check is not None and abort_check():
                return False, "background interrompido"
            if on_sample is not None:
                on_sample((ix,iy))
            if receiver_valid is not None and not receiver_valid():
                raise RuntimeError("background: controle da trajetória mudou")
            lp = _client_lparam(target, ix, iy)
            if lp is None or not dispatch(target, WM_MOUSEMOVE, MK_LBUTTON, lp):
                raise RuntimeError("background: arrasto parcial")
            last = lp
            time.sleep(delay if path is not None else 0.012)
    finally:
        if receiver_valid is not None and not receiver_valid():
            raise RuntimeError("background: controle do botão indisponível para liberação")
        if not dispatch(target, WM_LBUTTONUP, 0, last):
            raise RuntimeError("background: falha ao soltar botão")
    return True, "SendMessage drag" if use_send else "PostMessage drag"


__all__ = [
    "click_background", "type_background", "press_background", "scroll_background", "drag_background",
]
