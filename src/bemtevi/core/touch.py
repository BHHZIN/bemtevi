"""Legacy global Windows touch input for one explicitly selected secondary window.

The primary touch starts on a small, non-activating Bemtevi window that consumes
WM_POINTER itself. The target receives only a secondary contact. Never substitute
SendInput, SetCursorPos or foreground activation. Windows nevertheless shares
touch, pen and mouse state on the input desktop; this transport cannot promise
physical cursor independence and is disabled in protected co-work sessions.
"""

from __future__ import annotations

import ctypes
import os
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from ctypes import wintypes
from typing import NamedTuple

Point = tuple[int, int]
Rect = tuple[int, int, int, int]
DOWN = 0x10000 | 0x2 | 0x4
UPDATE = 0x20000 | 0x2 | 0x4
UP = 0x40000
CANCELED = 0x8000
PRIMARY = 0x2000
WM_POINTERUPDATE, WM_POINTERDOWN, WM_POINTERUP = 0x245, 0x246, 0x247
WM_POINTERACTIVATE, WM_POINTERCAPTURECHANGED = 0x24B, 0x24C
PA_NOACTIVATE = 3
CURSOR_SHOWING = 1
CURSOR_SUPPRESSED = 2
_WITNESS_GRACE_S = 0.20


class Contact(NamedTuple):
    id: int
    point: Point
    flags: int


class TouchInterrupted(RuntimeError):
    """The gesture was refused or only partially executed. Do not replay it."""


def send_gesture(
    points: Sequence[Point],
    anchor: Point,
    *,
    emit: Callable[..., None],
    acquired: threading.Event,
    check: Callable[[Point], None],
    preflight: Callable[[Point], None] | None = None,
    pause: Callable[[float], None] = time.sleep,
    delay: float = 0.009,
) -> None:
    """Acknowledge contact zero before allowing any other touch, including taps."""
    if not points or len(points) > 4096:
        raise ValueError("Traço vazio ou longo demais")
    preview_check = preflight if preflight is not None else check
    for point in points:
        preview_check(point)

    def first(flags):
        return Contact(0, anchor, flags)

    def validate(point):
        if not acquired.is_set():
            raise TouchInterrupted("O contato de apoio foi perdido")
        check(point)

    acquired.clear()
    last = None
    emit(first(DOWN))
    try:
        # Windows may not deliver DOWN until the first keep-alive frame.
        for _ in range(10):
            if acquired.wait(0.012):
                break
            check(points[0])
            emit(first(UPDATE))
        if not acquired.is_set():
            raise TouchInterrupted("O Windows não confirmou o toque de apoio do bemtevi")
        pause(0.006)
        for point in points:
            validate(point)
            emit(first(UPDATE), Contact(1, point, DOWN if last is None else UPDATE))
            last = point
            pause(delay)
        # UP must use the exact coordinates of the preceding UPDATE.
        validate(last)
        emit(first(UPDATE), Contact(1, last, UPDATE))
        pause(0.012)
        validate(last)
        emit(first(UPDATE), Contact(1, last, UP))
        last = None
        pause(0.009)
    finally:
        try:
            if last is not None:
                emit(first(UPDATE), Contact(1, last, UP | CANCELED))
        finally:
            emit(first(UP))


class _PointerInfo(ctypes.Structure):
    _fields_ = [
        ("pointerType", wintypes.UINT),
        ("pointerId", wintypes.UINT),
        ("frameId", wintypes.UINT),
        ("pointerFlags", wintypes.UINT),
        ("sourceDevice", wintypes.HANDLE),
        ("hwndTarget", wintypes.HWND),
        ("ptPixelLocation", wintypes.POINT),
        ("ptHimetricLocation", wintypes.POINT),
        ("ptPixelLocationRaw", wintypes.POINT),
        ("ptHimetricLocationRaw", wintypes.POINT),
        ("dwTime", wintypes.DWORD),
        ("historyCount", wintypes.UINT),
        ("InputData", ctypes.c_int32),
        ("dwKeyStates", wintypes.DWORD),
        ("PerformanceCount", ctypes.c_ulonglong),
        ("ButtonChangeType", wintypes.UINT),
    ]


class _TouchInfo(ctypes.Structure):
    _fields_ = [
        ("pointerInfo", _PointerInfo),
        ("touchFlags", wintypes.UINT),
        ("touchMask", wintypes.UINT),
        ("rcContact", wintypes.RECT),
        ("rcContactRaw", wintypes.RECT),
        ("orientation", wintypes.UINT),
        ("pressure", wintypes.UINT),
    ]


def _packet(contact: Contact) -> _TouchInfo:
    x, y = contact.point
    data = _TouchInfo()
    data.pointerInfo.pointerType = 2  # PT_TOUCH
    data.pointerInfo.pointerId = contact.id
    data.pointerInfo.pointerFlags = contact.flags
    data.pointerInfo.ptPixelLocation = wintypes.POINT(x, y)
    data.touchMask = 7
    data.rcContact = wintypes.RECT(x - 1, y - 1, x + 1, y + 1)
    data.orientation = 90
    data.pressure = 512
    return data


class _Device:
    def __init__(self):
        if os.name != "nt":
            raise RuntimeError("O toque independente requer Windows")
        api = ctypes.WinDLL("user32", use_last_error=True)
        api.InitializeTouchInjection.argtypes = [wintypes.UINT, wintypes.DWORD]
        api.InjectTouchInput.argtypes = [wintypes.UINT, ctypes.POINTER(_TouchInfo)]
        api.GetPointerInfo.argtypes = [wintypes.UINT, ctypes.POINTER(_PointerInfo)]
        if not api.InitializeTouchInjection(4, 3):  # no OS contact visualization
            raise ctypes.WinError(ctypes.get_last_error())
        self.api = api

    def emit(self, *contacts):
        data = (_TouchInfo * len(contacts))(*map(_packet, contacts))
        for _ in range(3):
            if self.api.InjectTouchInput(len(data), data):
                return
            error = ctypes.get_last_error()
            if error != 21:  # ERROR_NOT_READY, two frames in one clock tick
                raise ctypes.WinError(error)
            time.sleep(0.002)
        raise TouchInterrupted("Dispositivo de toque ocupado")


def anchor_rect(work: Rect, target: Rect, points: Sequence[Point]) -> Rect:
    """Prefer space outside the window. Never put the pad on the gesture."""
    l, t, r, b = work
    if r - l < 350 or b - t < 160:
        raise TouchInterrupted("Área de trabalho muito pequena")
    choices = []
    for y in (t + 14, (t + b) // 2 - 17, b - 48):
        for x in (r - 182, l + 14):
            rect = (x, y, x + 168, y + 34)
            if any(x - 12 <= a < rect[2] + 12 and y - 12 <= v < rect[3] + 12 for a, v in points):
                continue
            overlap = max(0, min(rect[2], target[2]) - max(x, target[0])) * max(
                0, min(rect[3], target[3]) - max(y, target[1])
            )
            choices.append((overlap, rect))
    if not choices:
        raise TouchInterrupted("Não há espaço livre para o indicador do bemtevi")
    return min(choices, key=lambda pair: pair[0])[1]


class _Indicator:
    """Message pump for the primary contact and a click-through cursor witness.

    Windows can temporarily hide the otherwise stationary system cursor on touch.
    Prime its click-through witness before touch input. Keep the same icon at
    its real position through a burst of contacts and the short recovery period,
    without changing any system cursors or moving the mouse.
    """

    def __init__(self, rect, api, *, visible: bool = True, physical_position=None, initial_position=None):
        self.rect = rect
        self.api = api
        self.visible = visible
        self.physical_position = physical_position
        self._last_physical = initial_position
        self.hwnd = 0
        self.acquired = threading.Event()
        self.released = threading.Event()
        self.released.set()
        self.ready = threading.Event()
        self.shutdown = threading.Event()
        self.error = None
        self._contact = None
        self._cursor = None
        self._icon_pos = None
        self._last_icon = None
        self._hotspot = None
        self._witness_ready = threading.Event()
        self._cursor_restored = threading.Event()
        self._cursor_restored.set()
        self._witness_until = 0.0
        self.primary_count = 0
        self.unexpected_mouse = False
        self.mirror_count = 0
        self.last_frame = time.monotonic()
        self.in_use = threading.Event()
        self.thread = threading.Thread(target=self._pump, name="bemtevi-touch", daemon=True)
        self.thread.start()
        if not self.ready.wait(3) or self.error:
            self.close()
            raise TouchInterrupted("Não foi possível abrir o indicador de toque") from self.error

    @property
    def center(self):
        l, t, r, b = self.rect
        return (l + r) // 2, (t + b) // 2

    def activate(self) -> None:
        self.in_use.set()
        import win32con as con
        import win32gui as gui

        if not gui.IsWindowVisible(self.hwnd):
            gui.ShowWindow(self.hwnd, con.SW_SHOWNOACTIVATE)
        # Paint the witness before Windows may suppress the real cursor.
        if not self._witness_ready.wait(0.15):
            raise TouchInterrupted("Não foi possível preservar a visibilidade do mouse")

    def deactivate(self) -> None:
        try:
            if not self.visible:
                import win32con as con
                import win32gui as gui

                if self.hwnd and gui.IsWindow(self.hwnd):
                    gui.ShowWindow(self.hwnd, con.SW_HIDE)
        finally:
            self.in_use.clear()

    def _wndproc(self, hwnd, msg, wp, lp):
        import win32api
        import win32con as con
        import win32gui as gui

        if msg == con.WM_MOUSEACTIVATE:
            return con.MA_NOACTIVATEANDEAT
        if msg == WM_POINTERACTIVATE:
            return PA_NOACTIVATE
        if msg == con.WM_NCHITTEST and hwnd == self._cursor:
            return con.HTTRANSPARENT
        if msg in (WM_POINTERDOWN, WM_POINTERUP, WM_POINTERUPDATE, WM_POINTERCAPTURECHANGED):
            pointer_id = wp & 0xFFFF
            if msg == WM_POINTERDOWN:
                info = _PointerInfo()
                if (
                    self.api.GetPointerInfo(pointer_id, ctypes.byref(info))
                    and info.pointerType == 2
                    and info.pointerFlags & PRIMARY
                    and info.pointerFlags & 4
                    and (info.ptPixelLocation.x, info.ptPixelLocation.y) == self.center
                ):
                    self._contact = pointer_id
                    self.primary_count += 1
                    self.released.clear()
                    self.acquired.set()
            elif pointer_id == self._contact and msg in (WM_POINTERUP, WM_POINTERCAPTURECHANGED):
                self._contact = None
                self.acquired.clear()
                self.released.set()
            return 0
        if msg in (0x249, 0x24A, 0x24D, 0x24E, 0x24F):
            return 0  # consume pointer messages before DefWindowProc can promote them
        if msg in (con.WM_LBUTTONDOWN, con.WM_LBUTTONUP):
            self.unexpected_mouse = True
            self.acquired.clear()
            return 0
        if msg == con.WM_PAINT:
            dc, ps = gui.BeginPaint(hwnd)
            try:
                rect = gui.GetClientRect(hwnd)
                if hwnd == self._cursor:
                    gui.FillRect(dc, rect, self.key_brush)
                    if self._icon_pos:
                        icon = self._icon_pos[0]
                        gui.DrawIconEx(dc, 0, 0, icon, 0, 0, 0, None, con.DI_NORMAL)
                else:
                    gui.FillRect(dc, rect, self.brush)
                    if self.visible:
                        gui.SetTextColor(dc, win32api.RGB(249, 216, 105))
                        gui.SetBkMode(dc, con.TRANSPARENT)
                        gui.DrawText(
                            dc,
                            "bemtevi   ·   toque",
                            -1,
                            rect,
                            con.DT_CENTER | con.DT_VCENTER | con.DT_SINGLELINE,
                        )
            finally:
                gui.EndPaint(hwnd, ps)
            return 0
        return gui.DefWindowProc(hwnd, msg, wp, lp)

    def _mirror(self):
        import win32con as con
        import win32gui as gui

        flags, reported_icon, _reported_point = gui.GetCursorInfo()
        now = time.monotonic()
        active = self.in_use.is_set()
        suppressed = bool(flags & CURSOR_SUPPRESSED)
        showing = bool(flags & CURSOR_SHOWING)
        if suppressed:
            self._cursor_restored.clear()
        else:
            self._cursor_restored.set()
        if active:
            self._witness_until = now + _WITNESS_GRACE_S
        if showing and not suppressed and reported_icon:
            self._last_icon = reported_icon
        physical = self.physical_position() if self.physical_position else None
        if physical is not None:
            self._last_physical = physical
        elif self._last_physical is None or (not suppressed and self.physical_position is None):
            self._last_physical = gui.GetCursorPos()
        # GetCursorInfo may describe the injected primary touch while the
        # system cursor is suppressed. Only use a real mouse position.
        point = self._last_physical
        # The witness overlaps the real cursor before suppression and across
        # short gaps between contacts. A cursor intentionally hidden by the OS
        # (rather than suppressed by touch) remains hidden.
        if not (suppressed or (showing and (active or now < self._witness_until))):
            if self._icon_pos:
                gui.ShowWindow(self._cursor, con.SW_HIDE)
                self._icon_pos = None
            if active:
                self._witness_ready.set()
            else:
                self._witness_ready.clear()
            return
        icon = self._last_icon or gui.LoadCursor(0, con.IDC_ARROW)
        if self._icon_pos == (icon, point):
            self._witness_ready.set()
            return
        if self._hotspot is None or self._hotspot[0] != icon:
            _, xhot, yhot, mask, color = gui.GetIconInfo(icon)
            try:
                self._hotspot = (icon, xhot, yhot)
            finally:
                for bitmap in (mask, color):
                    if bitmap:
                        gui.DeleteObject(bitmap)
        _, xhot, yhot = self._hotspot
        previous = self._icon_pos
        self._icon_pos = (icon, point)
        gui.SetWindowPos(
            self._cursor,
            con.HWND_TOPMOST,
            point[0] - xhot,
            point[1] - yhot,
            96,
            96,
            con.SWP_NOACTIVATE | (con.SWP_SHOWWINDOW if previous is None else 0),
        )
        # A move reuses the same painted icon. Repaint only when the icon
        # changes or the witness is first shown.
        if previous is None or previous[0] != icon:
            gui.InvalidateRect(self._cursor, None, False)
            gui.UpdateWindow(self._cursor)
        self.mirror_count += 1
        self._witness_ready.set()

    def _pump(self):
        import win32api
        import win32con as con
        import win32gui as gui

        from .winapi import enable_dpi_awareness

        enable_dpi_awareness()
        cl = gui.WNDCLASS()
        cl.hInstance = win32api.GetModuleHandle(None)
        cl.lpszClassName = "BemteviTouch" + uuid.uuid4().hex
        cl.lpfnWndProc = self._wndproc
        key = win32api.RGB(1, 2, 3)
        self.brush = gui.CreateSolidBrush(win32api.RGB(23, 48, 65))
        self.key_brush = gui.CreateSolidBrush(key)
        try:
            gui.RegisterClass(cl)
            x, y, r, b = self.rect
            flags = con.WS_EX_NOACTIVATE | con.WS_EX_TOOLWINDOW | con.WS_EX_TOPMOST
            anchor_flags = flags if self.visible else flags | con.WS_EX_LAYERED
            self.hwnd = gui.CreateWindowEx(
                anchor_flags, cl.lpszClassName, "bemtevi" if self.visible else "", con.WS_POPUP,
                x, y, r - x, b - y, 0, 0, cl.hInstance, None
            )
            if not self.visible:
                # A single alpha level keeps the guarded primary-contact pad
                # hit-testable while active and visually imperceptible.
                gui.SetLayeredWindowAttributes(self.hwnd, 0, 1, con.LWA_ALPHA)
            self._cursor = gui.CreateWindowEx(
                flags | con.WS_EX_LAYERED | con.WS_EX_TRANSPARENT,
                cl.lpszClassName,
                "",
                con.WS_POPUP,
                0,
                0,
                1,
                1,
                0,
                0,
                cl.hInstance,
                None,
            )
            gui.SetLayeredWindowAttributes(self._cursor, key, 255, con.LWA_COLORKEY)
            if self.visible:
                gui.ShowWindow(self.hwnd, con.SW_SHOWNOACTIVATE)
                gui.UpdateWindow(self.hwnd)
            self.ready.set()
            while not self.shutdown.is_set():
                gui.PumpWaitingMessages()
                self._mirror()
                if (
                    not self.in_use.is_set()
                    and self.released.is_set()
                    and time.monotonic() - self.last_frame > 2.5
                ):
                    # The pad must not intercept the idle user's input. Keep
                    # pumping the witness while Windows still suppresses the
                    # mouse, and allow a new gesture to reactivate this pad.
                    if gui.IsWindowVisible(self.hwnd):
                        gui.ShowWindow(self.hwnd, con.SW_HIDE)
                    if self._icon_pos is None:
                        break
                self.shutdown.wait(0.008)
        except Exception as exc:
            self.error = exc
        finally:
            self.acquired.clear()
            self.ready.set()
            self._witness_ready.clear()
            for window in (self._cursor, self.hwnd):
                if window and gui.IsWindow(window):
                    gui.DestroyWindow(window)
            self.hwnd = 0
            self._cursor = None
            gui.DeleteObject(self.brush)
            gui.DeleteObject(self.key_brush)
            gui.UnregisterClass(cl.lpszClassName, cl.hInstance)

    def close(self):
        # Give a suppressed physical cursor time to recover naturally at the
        # end of a session. No synthetic movement or system cursor changes.
        if self._icon_pos is not None and not self.in_use.is_set():
            self._cursor_restored.wait(0.35)
        self.shutdown.set()
        self.thread.join(2)


_lock = threading.Lock()
_device = None


class WindowsTouch:
    """Single producer. Call only after the executor has approved a gesture."""

    def __init__(self, *, allow_global_touch=False):
        self.pad = None
        self.allow_global_touch = allow_global_touch is True
        self.show_indicator = True
        self.physical_position = None
        self._closed = threading.Event()
        self.contacts = 0
        self.points = 0

    def perform(
        self,
        points: Sequence[Point],
        *,
        work: Rect,
        target: Rect,
        check: Callable[[Point], None],
        preflight: Callable[[Point], None] | None = None,
        delay=0.009,
        on_sample=None,
    ):
        if not self.allow_global_touch:
            raise TouchInterrupted("Global touch is disabled in independent input sessions.")
        import win32event
        import win32gui

        global _device
        if not points or len(points) > 4096:
            raise TouchInterrupted("Traço inválido")
        if not _lock.acquire(blocking=False):
            raise TouchInterrupted("Já há um gesto em andamento")
        mutex = None
        owned = False
        try:
            mutex = win32event.CreateMutex(None, False, r"Local\BemteviTouch")
            result = win32event.WaitForSingleObject(mutex, 0)
            if result not in (win32event.WAIT_OBJECT_0, win32event.WAIT_ABANDONED):
                raise TouchInterrupted("Outro processo está usando o toque do bemtevi")
            owned = True
            if self._closed.is_set():
                raise TouchInterrupted("Sessão encerrada")
            check(points[0])
            if _device is None:
                _device = _Device()
            place = anchor_rect(work, target, points)
            if self.pad and (self.pad.rect != place or self.pad.visible != self.show_indicator
                             or not (win32gui.IsWindowVisible(self.pad.hwnd) if self.pad.visible
                                     else win32gui.IsWindow(self.pad.hwnd))):
                self.pad.close()
                self.pad = None
            if self.pad is None:
                physical = self.physical_position() if self.physical_position else None
                self.pad = _Indicator(place, _device.api, visible=self.show_indicator,
                                      physical_position=self.physical_position,
                                      initial_position=physical or win32gui.GetCursorPos())
            pad = self.pad
            pad.last_frame = time.monotonic()

            def validate(point):
                if (
                    self._closed.is_set()
                    or pad.error
                    or pad.unexpected_mouse
                    or win32gui.WindowFromPoint(pad.center) != pad.hwnd
                ):
                    raise TouchInterrupted("Indicador do bemtevi indisponível")
                check(point)

            def emit(*contacts):
                pad.last_frame = time.monotonic()
                if contacts[0].flags == DOWN:
                    validate(points[0])
                if on_sample and len(contacts) == 2 and contacts[1].flags in (DOWN, UPDATE):
                    on_sample(contacts[1].point)
                _device.emit(*contacts)

            try:
                try:
                    pad.activate()
                    if not pad.released.wait(0.3):
                        raise TouchInterrupted("O gesto anterior ainda não terminou")
                    send_gesture(
                        points, pad.center, emit=emit, acquired=pad.acquired, check=validate,
                        preflight=preflight, delay=delay,
                    )
                    if not pad.released.wait(0.3):
                        raise TouchInterrupted("Fim do contato não confirmado")
                    self.contacts += 1
                    self.points += len(points)
                finally:
                    pad.deactivate()
            except BaseException:
                pad.close()
                self.pad = None
                raise
        finally:
            try:
                if owned:
                    win32event.ReleaseMutex(mutex)
                if mutex is not None:
                    mutex.Close()
            finally:
                _lock.release()

    def close(self):
        self._closed.set()
        with _lock:
            if self.pad:
                self.pad.close()
                self.pad = None
