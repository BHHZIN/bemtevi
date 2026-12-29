"""Input injection on Windows via SendInput (mouse, keyboard, unicode text).

Programmatic (injected) events are flagged as injected by Windows, which lets the
input monitor tell them apart from real user input.
"""

from __future__ import annotations

import ctypes
import time

from . import speed as speed_mod
from .winapi import IS_WINDOWS, get_cursor_pos

if IS_WINDOWS:
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
else:  # pragma: no cover - the Win32 INPUT structs are only sent on Windows
    from types import SimpleNamespace

    wintypes = SimpleNamespace(LONG=ctypes.c_long, DWORD=ctypes.c_uint32, WORD=ctypes.c_uint16)
    user32 = None

ULONG_PTR = ctypes.c_size_t

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_EXTENDEDKEY = 0x0001

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

WHEEL_DELTA = 120


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def _send(*inputs: INPUT) -> int:
    if not IS_WINDOWS:
        raise RuntimeError("SendInput requer Windows")
    arr = (INPUT * len(inputs))(*inputs)
    sent = int(user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)))
    if sent != len(inputs):
        raise OSError("SendInput não entregou todos os eventos")
    return sent


def _mouse_input(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.u.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
    return inp


def _key_input(vk: int, flags: int = 0, scan: int = 0) -> INPUT:
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
    return inp


# ---------------------------------------------------------------------------
# Mouse
# ---------------------------------------------------------------------------

def _virtual_screen() -> tuple[int, int, int, int]:
    sm = user32.GetSystemMetrics
    return (sm(76), sm(77), max(1, sm(78)), max(1, sm(79)))  # X, Y, CX, CY of virtual screen


def mouse_move_abs(x: int, y: int) -> None:
    vx, vy, vw, vh = _virtual_screen()
    nx = int(round((x - vx) * 65535 / max(1, vw - 1)))
    ny = int(round((y - vy) * 65535 / max(1, vh - 1)))
    _send(_mouse_input(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny))


def _begin_1ms() -> None:
    if IS_WINDOWS:
        try:
            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:
            pass


def _end_1ms() -> None:
    if IS_WINDOWS:
        try:
            ctypes.windll.winmm.timeEndPeriod(1)
        except Exception:
            pass


def _ease_in_out(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 4.0 * t * t * t if t < 0.5 else 1.0 - ((-2.0 * t + 2.0) ** 3) / 2.0


def _wait_until(t_target: float) -> None:
    """Sleep coarse then spin the last ~1.2 ms so 120 Hz frames land on time without timer jitter."""
    while True:
        rem = t_target - time.perf_counter()
        if rem <= 0:
            return
        if rem > 0.002:
            time.sleep(rem - 0.0012)


def glide_duration_ms(distance_px: float, max_ms: int = 190) -> int:
    """Distance-adaptive glide duration: short hops are snappy, long jumps still readable."""
    try:
        d = max(0.0, float(distance_px))
    except Exception:
        d = 0.0
    cap = max(60, int(max_ms))
    return int(max(70, min(cap, round(68.0 + 0.18 * d))))


def smooth_move(
    x: int,
    y: int,
    duration_ms: int = 120,
    abort_check=None,
) -> bool:
    """Glide the real pointer like Skydive: eased-in-out, gently curved, 120 Hz timed.

    Returns False if aborted by `abort_check` (physical takeover).
    """
    x, y = int(x), int(y)
    sx, sy = get_cursor_pos()
    dx, dy = x - sx, y - sy
    if duration_ms <= 0 or (dx == 0 and dy == 0):
        if abort_check is not None and abort_check():
            return False
        mouse_move_abs(x, y)
        return True
    _begin_1ms()
    import math

    dist = math.hypot(dx, dy)
    bend = min(8.0, dist * 0.04)
    px, py = (-dy / dist, dx / dist) if dist >= 1.0 else (0.0, 0.0)
    frames = max(4, min(90, int(round(duration_ms / 1000.0 * 120))))
    dur_s = duration_ms / 1000.0
    t0 = time.perf_counter()
    try:
        for i in range(1, frames + 1):
            if abort_check is not None and abort_check():
                return False
            t = i / frames
            if i < frames:
                _wait_until(t0 + dur_s * t)
                if abort_check is not None and abort_check():
                    return False
            e = _ease_in_out(t)
            k = bend * math.sin(math.pi * e)
            mouse_move_abs(int(round(sx + dx * e + px * k)), int(round(sy + dy * e + py * k)))
        return True
    finally:
        _end_1ms()


_BUTTON_FLAGS = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}


def click_at(
    x: int,
    y: int,
    button: str = "left",
    count: int = 1,
    *,
    duration_ms: int = 90,
    abort_check=None,
) -> bool:
    down, up = _BUTTON_FLAGS.get(button, _BUTTON_FLAGS["left"])
    if not smooth_move(x, y, duration_ms, abort_check):
        return False
    prof = speed_mod.active()
    for i in range(max(1, int(count))):
        if abort_check is not None and abort_check():
            return False
        # A real press interval (12 ms in fast) reads as a human click to apps that ignore zero-hold
        # batches; normal/slow profiles stretch it for a more deliberate feel.
        _send(_mouse_input(down))
        try:
            time.sleep(max(0.001, prof.click_hold_ms / 1000.0))
        finally:
            _send(_mouse_input(up))
        if abort_check is not None and abort_check():
            return False
        if i + 1 < count:
            time.sleep(max(0.0, prof.click_gap_ms / 1000.0))
    return True


def drag_at(
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    *,
    button: str = "left",
    duration_ms: int = 260,
    abort_check=None,
) -> bool:
    down, up = _BUTTON_FLAGS.get(button, _BUTTON_FLAGS["left"])
    prof = speed_mod.active()
    duration_ms = max(40, int(round(int(duration_ms) * prof.drag_pace)))
    if not smooth_move(x1, y1, max(20, int(round(90 * prof.move_pace))), abort_check):
        return False
    pause_s = max(0.0, prof.drag_pause_ms / 1000.0)
    time.sleep(pause_s)
    if abort_check is not None and abort_check():
        return False
    _send(_mouse_input(down))
    try:
        _begin_1ms()
        frames = max(4, min(140, int(round(max(1, duration_ms) / 1000.0 * 120))))
        dur_s = max(1, duration_ms) / 1000.0
        t0 = time.perf_counter()
        try:
            for i in range(1, frames + 1):
                if abort_check is not None and abort_check():
                    return False
                t = i / frames
                _wait_until(t0 + dur_s * t)
                if abort_check is not None and abort_check():
                    return False
                e = _ease_in_out(t)
                mouse_move_abs(int(round(x1 + (x2 - x1) * e)), int(round(y1 + (y2 - y1) * e)))
        finally:
            _end_1ms()
        time.sleep(pause_s)
    finally:
        _send(_mouse_input(up))
    return not (abort_check is not None and abort_check())


def stroke_path(points, *, check, delay=0.006) -> bool:
    """Inject one contiguous path inside a caller-verified isolated session."""
    if not points or len(points) > 4096:
        raise ValueError("Traço vazio ou longo demais")
    for point in points:
        check(point)
    mouse_move_abs(*points[0])
    check(points[0])
    _send(_mouse_input(MOUSEEVENTF_LEFTDOWN))
    _begin_1ms()
    try:
        time.sleep(max(0.001, delay))
        for point in points[1:]:
            check(point)
            mouse_move_abs(*point)
            time.sleep(max(0.001, delay))
        check(points[-1])
    finally:
        try:
            _send(_mouse_input(MOUSEEVENTF_LEFTUP))
        finally:
            _end_1ms()
    return True


def _check_input(abort_check) -> None:
    if abort_check is not None and abort_check():
        raise InterruptedError("entrada interrompida")


def scroll_at(x: int, y: int, dx: int = 0, dy: int = 0, *, abort_check=None) -> None:
    """Scroll at a point. Positive dy = down, positive dx = right; units are wheel notches."""
    prof = speed_mod.active()
    _check_input(abort_check)
    mouse_move_abs(int(x), int(y))
    time.sleep(max(0.0, prof.scroll_start_ms / 1000.0))
    step_s = max(0.001, prof.scroll_step_ms / 1000.0)
    for _ in range(abs(int(dy))):
        _check_input(abort_check)
        delta = -WHEEL_DELTA if dy > 0 else WHEEL_DELTA
        _send(_mouse_input(MOUSEEVENTF_WHEEL, 0, 0, delta))
        time.sleep(step_s)
    for _ in range(abs(int(dx))):
        _check_input(abort_check)
        delta = WHEEL_DELTA if dx > 0 else -WHEEL_DELTA
        _send(_mouse_input(MOUSEEVENTF_HWHEEL, 0, 0, delta))
        time.sleep(step_s)


def scroll_at_pixels(x: int, y: int, dx_px: int | None = None, dy_px: int | None = None) -> None:
    """Scroll using pixel-ish units (480 px ~ 3 notches) at a point."""
    dy = int(round((dy_px or 0) / 160.0))
    dx = int(round((dx_px or 0) / 160.0))
    scroll_at(x, y, dx, dy)


# ---------------------------------------------------------------------------
# Keyboard
# ---------------------------------------------------------------------------

VK = {
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "windows": 0x5B,
    "cmd": 0x5B,
    "super": 0x5B,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "tab": 0x09,
    "space": 0x20,
    "backspace": 0x08,
    "back": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "insert": 0x2D,
    "ins": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pgup": 0x21,
    "pagedown": 0x22,
    "pgdn": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "capslock": 0x14,
    "printscreen": 0x2C,
    "prtsc": 0x2C,
    "pause": 0x13,
    "apps": 0x5D,
    "plus": 0xBB,
    "minus": 0xBD,
}
for _i in range(1, 13):
    VK[f"f{_i}"] = 0x6F + _i

EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0xA3, 0xA5,
}


def _vk_and_shift(token: str) -> tuple[int, bool]:
    t = token.strip().lower()
    if t in VK:
        return VK[t], False
    if len(t) == 1 and user32 is not None:
        res = int(user32.VkKeyScanW(ord(t)))
        if res != -1:
            vk = res & 0xFF
            shift = bool((res >> 8) & 1)
            return vk, shift
    raise ValueError(f"tecla desconhecida: {token!r}")


def parse_key_combo(combo: str) -> list[str]:
    tokens = [t.strip() for t in str(combo).replace(" ", "+").split("+") if t.strip()]
    if not tokens:
        raise ValueError("combo de teclas vazio")
    # Validate eagerly.
    for tok in tokens:
        _vk_and_shift(tok)
    return tokens


def press_combo(combo: str, hold_ms: float | None = None, *, abort_check=None) -> None:
    tokens = parse_key_combo(combo)
    prof = speed_mod.active()
    hold = float(prof.key_hold_ms if hold_ms is None else hold_ms)
    gap = max(0.0, prof.key_gap_ms / 1000.0)
    modifiers = [_vk_and_shift(tok)[0] for tok in tokens[:-1]]
    key_vk, need_shift = _vk_and_shift(tokens[-1])
    if need_shift and 0x10 not in modifiers:
        modifiers.insert(0, 0x10)
    pressed: list[tuple[int, int]] = []
    try:
        for vk in [*modifiers, key_vk]:
            _check_input(abort_check)
            flags = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
            _send(_key_input(vk, flags))
            pressed.append((vk, flags))
            time.sleep(max(0.001, hold / 1000.0) if vk == key_vk else gap)
    finally:
        release_error = None
        for vk, flags in reversed(pressed):
            try:
                _send(_key_input(vk, flags | KEYEVENTF_KEYUP))
            except Exception as exc:
                release_error = exc
        if release_error:
            raise release_error


def type_text(text: str, interval_s: float | None = None, abort_check=None) -> int:
    """Type arbitrary unicode text via KEYEVENTF_UNICODE (accents, emoji, CJK OK).

    Default gap is 12 ms/char (~83 cps, Skydive-like fast but reliable). Some apps (e.g. Windows 11
    Notepad / RichEdit) drop characters below ~10 ms (4 ms → dropped digits was observed), so keep
    the configurable ``safety.type_interval_ms`` at 12 unless an app proves it needs more.
    Returns the number of characters actually sent (callers can report partial typing honestly).
    """
    if not text:
        return 0
    if interval_s is None:
        gap = max(0.001, speed_mod.active().type_scale * 0.012)
    else:
        gap = max(0.001, float(interval_s))
    sent = 0
    for ch in text:
        if abort_check is not None and abort_check():
            break
        if ch == "\r":
            continue
        if ch == "\n":
            press_combo("enter")
            sent += 1
            continue
        if ch == "\t":
            press_combo("tab")
            sent += 1
            continue
        units = ch.encode("utf-16-le")
        for i in range(0, len(units), 2):
            unit = int.from_bytes(units[i : i + 2], "little")
            _send(_key_input(0, KEYEVENTF_UNICODE, unit))
            _send(_key_input(0, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, unit))
            time.sleep(gap)
        sent += 1
    return sent
