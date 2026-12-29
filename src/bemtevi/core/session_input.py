"""Physical input is allowed in an explicitly authorized, non-console RDP session.

The local launcher verifies the child-session identity in the parent session.
The server independently checks its own Windows session and persisted profile;
neither MCP arguments nor an inherited environment variable grant this authority.
"""

from __future__ import annotations

import ctypes
import os
import re
from ctypes import wintypes

from ..config import Config


def _ids() -> tuple[int, int] | None:
    if os.name != "nt":
        return None
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        kernel.ProcessIdToSessionId.restype = wintypes.BOOL
        kernel.GetCurrentProcessId.restype = wintypes.DWORD
        kernel.WTSGetActiveConsoleSessionId.restype = wintypes.DWORD
        current = wintypes.DWORD()
        if not kernel.ProcessIdToSessionId(kernel.GetCurrentProcessId(), ctypes.byref(current)):
            return None
        return current.value, kernel.WTSGetActiveConsoleSessionId()
    except (OSError, AttributeError):
        return None


def console_is_separate(expected: int) -> bool:
    ids = _ids()
    return bool(ids and ids[0] == expected and 0 < expected < 0xFFFFFFFF
                and ids[1] != 0xFFFFFFFF and ids[1] != expected)


def _rdp_protocol(session: int) -> bool:
    if os.name != "nt":
        return False
    try:
        wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
        query = wts.WTSQuerySessionInformationW
        query.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_int,
                          ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD)]
        query.restype = wintypes.BOOL
        wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
        buffer, size = ctypes.c_void_p(), wintypes.DWORD()
        if not query(None, session, 16, ctypes.byref(buffer), ctypes.byref(size)):  # WTSClientProtocolType
            return False
        try:
            return bool(buffer and size.value >= ctypes.sizeof(wintypes.USHORT)
                        and ctypes.cast(buffer, ctypes.POINTER(wintypes.USHORT)).contents.value == 2)
        finally:
            if buffer:
                wts.WTSFreeMemory(buffer)
    except (OSError, AttributeError):
        return False


def verified_session(expected: int) -> bool:
    return type(expected) is int and console_is_separate(expected) and _rdp_protocol(expected)


def authorized_session(config: Config) -> tuple[int, tuple[int, int] | None] | None:
    expected = config.get("desktop.isolated_input_session")
    if type(expected) is not int or expected <= 0:
        return None
    stored = Config.load()
    target = config.get("desktop.isolated_session_target", "")
    if (stored.get("desktop.isolated_input_session") != expected or type(stored.get("desktop.isolated_input_session")) is not int
            or target != stored.get("desktop.isolated_session_target", "") or not isinstance(target, str)):
        return None
    match = re.fullmatch(r"hwnd:([1-9][0-9]*):pid:([1-9][0-9]*)", target)
    if target and not match:
        return None
    if not verified_session(expected):
        return None
    return expected, (tuple(map(int, match.groups())) if match else None)
