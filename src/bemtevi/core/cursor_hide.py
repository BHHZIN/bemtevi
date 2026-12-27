"""Hide the Windows system pointer while the agent borrows the real mouse.

With ``desktop.own_cursor=true`` the agent normally never moves the human pointer. Some apps
(Paint, games, custom canvases) ignore background window messages, so the executor borrows the
real pointer for that action. During the borrow we hide the OS cursor (replacing the standard
system cursors with a transparent one and restoring the originals afterwards) so the human sees
only bemtevi's own cursor overlay following the action. Restores are balanced, re-entrant,
thread-safe and also registered with ``atexit`` so a crashed process does not leave the cursor
invisible.
"""

from __future__ import annotations

import atexit
import ctypes
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager

# Standard system cursor IDs (OCR_*).
_CURSOR_IDS: tuple[int, ...] = (
    32512,  # OCR_NORMAL
    32513,  # OCR_IBEAM
    32514,  # OCR_WAIT
    32515,  # OCR_CROSS
    32516,  # OCR_UP
    32642,  # OCR_SIZENWSE
    32643,  # OCR_SIZENESW
    32644,  # OCR_SIZEWE
    32645,  # OCR_SIZENS
    32646,  # OCR_SIZEALL
    32648,  # OCR_NO
    32649,  # OCR_HAND
    32650,  # OCR_APPSTARTING
    32651,  # OCR_HELP
)

_LOCK = threading.RLock()
_DEPTH = 0
_ACTIVE = False
_SAVED: dict[int, int] = {}
_ORIG_HIDE = None
_ORIG_RESTORE = None


def _hide_impl() -> bool:
    global _ACTIVE
    if _ACTIVE:
        return True
    u = ctypes.windll.user32
    u.LoadCursorW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    u.LoadCursorW.restype = ctypes.c_void_p
    u.CopyIcon.argtypes = [ctypes.c_void_p]
    u.CopyIcon.restype = ctypes.c_void_p
    u.DestroyCursor.argtypes = [ctypes.c_void_p]
    u.DestroyCursor.restype = ctypes.c_int
    u.SetSystemCursor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    u.SetSystemCursor.restype = ctypes.c_int
    u.CreateCursor.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_void_p, ctypes.c_void_p,
    ]
    u.CreateCursor.restype = ctypes.c_void_p

    saved: dict[int, int] = {}
    for cid in _CURSOR_IDS:
        try:
            orig = u.LoadCursorW(None, ctypes.c_void_p(cid))
            if orig:
                cp = u.CopyIcon(orig)
                if cp:
                    saved[cid] = cp
        except Exception:
            continue
    if not saved:
        return False

    def _blank() -> int:
        and_plane = (ctypes.c_ubyte * 128)(*([0xFF] * 128))
        xor_plane = (ctypes.c_ubyte * 128)(*([0] * 128))
        return int(u.CreateCursor(None, 0, 0, 32, 32, and_plane, xor_plane) or 0)

    replaced = 0
    for cid in saved:
        handle = _blank()
        if not handle:
            continue
        ok = bool(u.SetSystemCursor(handle, cid))
        if not ok:
            try:
                u.DestroyCursor(handle)
            except Exception:
                pass
        else:
            replaced += 1
    if replaced <= 0:
        for h in saved.values():
            try:
                u.DestroyCursor(h)
            except Exception:
                pass
        return False
    _SAVED.clear()
    _SAVED.update(saved)
    _ACTIVE = True
    return True


def _restore_impl() -> None:
    global _ACTIVE
    if not _ACTIVE:
        return
    try:
        u = ctypes.windll.user32
        u.CopyIcon.argtypes = [ctypes.c_void_p]
        u.CopyIcon.restype = ctypes.c_void_p
        u.DestroyCursor.argtypes = [ctypes.c_void_p]
        u.DestroyCursor.restype = ctypes.c_int
        u.SetSystemCursor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        u.SetSystemCursor.restype = ctypes.c_int
        for cid, saved in list(_SAVED.items()):
            try:
                cp = u.CopyIcon(saved)
                if cp:
                    u.SetSystemCursor(cp, cid)
            except Exception:
                continue
            try:
                u.DestroyCursor(saved)
            except Exception:
                pass
    finally:
        _SAVED.clear()
        _ACTIVE = False


def _hide() -> bool:
    if _ORIG_HIDE is not None:
        return bool(_ORIG_HIDE())
    return _hide_impl()


def _restore() -> None:
    if _ORIG_RESTORE is not None:
        _ORIG_RESTORE()
        return
    _restore_impl()


def _atexit_restore() -> None:
    with _LOCK:
        if _DEPTH > 0 or _ACTIVE:
            _restore()


atexit.register(_atexit_restore)


def system_cursor_hidden() -> bool:
    """True while our transparent cursor replacement is active (diagnostics/tests)."""
    with _LOCK:
        return bool(_ACTIVE)


@contextmanager
def hide_system_cursor() -> Iterator[None]:
    """Context manager: hide the OS pointer until the outermost block exits.

    No-op on non-Windows or if the Win32 calls fail; never raises into an action path.
    """
    if sys.platform != "win32":
        yield
        return
    global _DEPTH
    with _LOCK:
        if _DEPTH == 0:
            try:
                _hide()
            except Exception:
                pass
        _DEPTH += 1
    try:
        yield
    finally:
        with _LOCK:
            _DEPTH = max(0, _DEPTH - 1)
            if _DEPTH == 0:
                try:
                    _restore()
                except Exception:
                    pass
