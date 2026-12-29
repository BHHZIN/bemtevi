"""Monitor-mapped synthetic pen capability and isolated qualification driver.

The Windows 11 API CreateSyntheticPointerDevice2 maps physical pen input to an
HMONITOR. That is not a window input transport. Neither successful device
creation nor POINTER_FEEDBACK_NONE proves independent cursor ownership. The
qualification driver is deliberately restricted to a non-interactive Windows
window station; protected desktop sessions never select this route.
"""

from __future__ import annotations

import ctypes
import os
import time
from collections.abc import Callable, Sequence
from contextlib import suppress
from ctypes import wintypes
from dataclasses import dataclass

from .touch import Point, Rect, _PointerInfo, _TouchInfo

PT_PEN = 3
FEEDBACK_NONE = 3
PEN_MASK_PRESSURE = 1
PEN_LAB_PREFIX = "Bemtevi-Pen-Lab-"
POINTER_INRANGE = 0x2
POINTER_INCONTACT = 0x4
POINTER_DOWN = 0x10000
POINTER_UPDATE = 0x20000
POINTER_UP = 0x40000
POINTER_CANCELED = 0x8000


@dataclass(frozen=True)
class MonitorPenCapability:
    available: bool
    independent: bool = False
    reason: str = "No independent pen transport was qualified for protected input."


def monitor_pen_capability() -> MonitorPenCapability:
    """Check API availability without creating a device or changing input state."""
    if os.name != "nt":
        return MonitorPenCapability(False, reason="Monitor-mapped synthetic pen requires Windows 11.")
    try:
        api = ctypes.WinDLL("user32", use_last_error=True)
        exports = ("CreateSyntheticPointerDevice2", "InjectSyntheticPointerInput", "DestroySyntheticPointerDevice")
        if not all(hasattr(api, name) for name in exports):
            return MonitorPenCapability(False, reason="Monitor-mapped synthetic pen API unavailable.")
    except OSError:
        return MonitorPenCapability(False, reason="Cannot load the Windows synthetic pointer API.")
    return MonitorPenCapability(True)


class PenProbeDenied(RuntimeError):
    """The lab scope or a gesture frame failed. Never replay the gesture."""


class _DeviceCreationParams(ctypes.Structure):
    _fields_ = [
        ("pointerType", wintypes.UINT),
        ("maxCount", wintypes.ULONG),
        ("feedbackMode", wintypes.UINT),
        ("hMonitor", wintypes.HANDLE),
        ("deviceWidth", wintypes.ULONG),
        ("deviceHeight", wintypes.ULONG),
        ("options", wintypes.UINT),
    ]


class _PenInfo(ctypes.Structure):
    _fields_ = [
        ("pointerInfo", _PointerInfo),
        ("penFlags", wintypes.UINT),
        ("penMask", wintypes.UINT),
        ("pressure", wintypes.UINT),
        ("rotation", wintypes.UINT),
        ("tiltX", ctypes.c_int32),
        ("tiltY", ctypes.c_int32),
    ]


class _PointerData(ctypes.Union):
    _fields_ = [("touchInfo", _TouchInfo), ("penInfo", _PenInfo)]


class _PointerTypeInfo(ctypes.Structure):
    _anonymous_ = ("data",)
    _fields_ = [("type", wintypes.UINT), ("data", _PointerData)]


def pen_packet(point: Point, flags: int) -> _PointerTypeInfo:
    """Construct a pen packet using coordinates relative to the virtual screen."""
    packet = _PointerTypeInfo()
    packet.type = PT_PEN
    pen = packet.penInfo
    pen.pointerInfo.pointerType = PT_PEN
    pen.pointerInfo.pointerId = 0
    pen.pointerInfo.pointerFlags = flags
    pen.pointerInfo.ptPixelLocation = wintypes.POINT(*point)
    pen.penMask = PEN_MASK_PRESSURE
    pen.pressure = 512 if flags & POINTER_INCONTACT else 0
    return packet


def _inside(rect: Rect, point: Point) -> bool:
    l, t, r, b = rect
    return l <= point[0] < r and t <= point[1] < b


def lab_scope(hwnd: int) -> None:
    """Require the target to belong to this process on an invisible window station."""
    if os.name != "nt":
        raise PenProbeDenied("Monitor pen qualification requires Windows.")
    import win32api
    import win32con
    import win32gui
    import win32process
    import win32service

    station = win32service.GetProcessWindowStation()
    name = win32service.GetUserObjectInformation(station, win32con.UOI_NAME)
    flags = win32service.GetUserObjectInformation(station, win32con.UOI_FLAGS)
    if not name.startswith(PEN_LAB_PREFIX) or flags["Flags"] & 1:  # WSF_VISIBLE
        raise PenProbeDenied("Pen injection is restricted to an invisible, private lab window station.")
    if not win32gui.IsWindow(hwnd):
        raise PenProbeDenied("The pen qualification target disappeared.")
    thread, pid = win32process.GetWindowThreadProcessId(hwnd)
    if pid != os.getpid() or thread != win32api.GetCurrentThreadId():
        raise PenProbeDenied("The qualification target must belong to the current lab thread.")


def _creation_scope(hwnd: int) -> None:
    """Device construction only, in a private Win32 desktop, never an input desktop."""
    if os.name != "nt":
        raise PenProbeDenied("Monitor pen qualification requires Windows.")
    import win32api
    import win32con
    import win32gui
    import win32process
    import win32service as service

    thread = win32api.GetCurrentThreadId()
    name = service.GetUserObjectInformation(service.GetThreadDesktop(thread), win32con.UOI_NAME)
    active = service.OpenInputDesktop(0, False, win32con.DESKTOP_READOBJECTS)
    try:
        active_name = service.GetUserObjectInformation(active, win32con.UOI_NAME)
        if not name.startswith("Bemtevi-Benchmark-") or name == active_name:
            raise PenProbeDenied("Device creation probe requires an inactive private test desktop.")
    finally:
        active.CloseDesktop()
    if not win32gui.IsWindow(hwnd) or tuple(win32process.GetWindowThreadProcessId(hwnd)) != (thread, os.getpid()):
        raise PenProbeDenied("The creation probe requires its own fixture.")


def _pen_api():
    if not monitor_pen_capability().available:
        raise PenProbeDenied("CreateSyntheticPointerDevice2 is unavailable.")
    api = ctypes.WinDLL("user32", use_last_error=True)
    api.CreateSyntheticPointerDevice2.argtypes = [ctypes.POINTER(_DeviceCreationParams)]
    api.CreateSyntheticPointerDevice2.restype = wintypes.HANDLE
    api.InjectSyntheticPointerInput.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PointerTypeInfo), wintypes.UINT]
    api.InjectSyntheticPointerInput.restype = wintypes.BOOL
    api.DestroySyntheticPointerDevice.argtypes = [wintypes.HANDLE]
    api.DestroySyntheticPointerDevice.restype = None
    return api


def _create_device(api, monitor: int):
    if not monitor:
        raise PenProbeDenied("The monitor-mapped device needs a real HMONITOR.")
    params = _DeviceCreationParams(PT_PEN, 1, FEEDBACK_NONE, monitor, 0, 0, 0)
    handle = api.CreateSyntheticPointerDevice2(ctypes.byref(params))
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle


def probe_device_creation(hwnd: int, monitor: int) -> None:
    """Construct and dispose of a device without sending any pointer packet."""
    _creation_scope(hwnd)
    api = _pen_api()
    handle = _create_device(api, monitor)
    api.DestroySyntheticPointerDevice(handle)


def pen_gesture(
    points: Sequence[Point], monitor: Rect, target: Rect, origin: Point, *,
    emit: Callable[[Point, int], None], guard: Callable[[], None],
    pause: Callable[[float], None] = time.sleep, delay: float = 0.008,
) -> None:
    """Validate a complete path before sending any frame; cancel an interrupted contact."""
    if not points or len(points) > 4096 or not 0.001 <= delay <= 0.1:
        raise ValueError("Invalid pen qualification path or timing.")

    def check(point: Point):
        guard()
        if not _inside(monitor, point) or not _inside(target, point):
            raise PenProbeDenied("The pen path leaves the monitored fixture.")

    def send(point: Point, flags: int):
        check(point)
        emit((point[0] - origin[0], point[1] - origin[1]), flags)

    for point in points:
        check(point)
    last = None
    try:
        send(points[0], POINTER_DOWN | POINTER_INRANGE | POINTER_INCONTACT)
        last = points[0]
        pause(delay)
        for point in points[1:]:
            send(point, POINTER_UPDATE | POINTER_INRANGE | POINTER_INCONTACT)
            last = point
            pause(delay)
        send(last, POINTER_UP)
        last = None
    finally:
        if last is not None:
            # On an invalidated lab, device destruction is the remaining
            # cleanup boundary. Never send a cancellation outside the scope.
            with suppress(OSError, RuntimeError):
                send(last, POINTER_UP | POINTER_CANCELED)


class MonitorPenLab:
    """A scoped, single-threaded qualification device, inaccessible from an active station."""

    def __init__(self, hwnd: int, monitor: int):
        lab_scope(hwnd)
        self.hwnd = hwnd
        self.api = _pen_api()
        self.handle = _create_device(self.api, monitor)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def emit(self, point: Point, flags: int):
        lab_scope(self.hwnd)
        if not self.handle:
            raise PenProbeDenied("The qualification pen was closed.")
        packet = pen_packet(point, flags)
        if not self.api.InjectSyntheticPointerInput(self.handle, ctypes.byref(packet), 1):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        if self.handle:
            self.api.DestroySyntheticPointerDevice(self.handle)
            self.handle = None
