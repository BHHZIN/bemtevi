"""Thin Windows helpers (DPI, processes, elevation, foreground window)."""

from __future__ import annotations

import ctypes
import sys

IS_WINDOWS = sys.platform == "win32"

_dpi_done = False


def enable_dpi_awareness() -> None:
    """Make the process per-monitor DPI aware so coordinates are physical pixels."""
    global _dpi_done
    if _dpi_done or not IS_WINDOWS:
        return
    _dpi_done = True
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


if IS_WINDOWS:
    from ctypes import wintypes

    import win32gui  # type: ignore[import-not-found]
    import win32process  # type: ignore[import-not-found]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    TOKEN_QUERY = 0x0008
    TOKEN_ELEVATION = 20  # TOKEN_INFORMATION_CLASS.TokenElevation

    class _TOKEN_ELEVATION_STRUCT(ctypes.Structure):
        _fields_ = [("TokenIsElevated", wintypes.DWORD)]

    def process_name(pid: int, _cache: dict[int, str] = {}) -> str:  # noqa: B006
        if pid in _cache:
            return _cache[pid]
        name = "?"
        if pid:
            h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if h:
                try:
                    buf = ctypes.create_unicode_buffer(1024)
                    size = wintypes.DWORD(len(buf))
                    if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                        path = buf.value
                        name = path.replace("\\", "/").rsplit("/", 1)[-1]
                finally:
                    kernel32.CloseHandle(h)
        _cache[pid] = name
        return name

    def process_elevated(pid: int) -> bool | None:
        """True if pid runs elevated, False if not, None if unknown."""
        if not pid:
            return None
        h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h:
            return None
        try:
            tok = wintypes.HANDLE()
            if not advapi32.OpenProcessToken(h, TOKEN_QUERY, ctypes.byref(tok)):
                return None
            try:
                elev = _TOKEN_ELEVATION_STRUCT()
                ret = wintypes.DWORD(0)
                ok = advapi32.GetTokenInformation(
                    tok, TOKEN_ELEVATION, ctypes.byref(elev), ctypes.sizeof(elev), ctypes.byref(ret)
                )
                if not ok:
                    return None
                return bool(elev.TokenIsElevated)
            finally:
                kernel32.CloseHandle(tok)
        finally:
            kernel32.CloseHandle(h)

    def self_elevated() -> bool:
        return bool(process_elevated(kernel32.GetCurrentProcessId()))

    def window_rect(hwnd: int) -> tuple[int, int, int, int]:
        try:
            l, t, r, b = win32gui.GetWindowRect(hwnd)
            return (int(l), int(t), int(r), int(b))
        except Exception:
            return (0, 0, 0, 0)

    def window_pid(hwnd: int) -> int:
        try:
            _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
            return int(pid)
        except Exception:
            return 0

    def get_cursor_pos() -> tuple[int, int]:
        try:
            x, y = win32gui.GetCursorPos()
            return (int(x), int(y))
        except Exception:
            return (0, 0)

    def foreground_hwnd() -> int:
        try:
            return int(win32gui.GetForegroundWindow() or 0)
        except Exception:
            return 0

else:  # pragma: no cover - non Windows

    def process_name(pid: int) -> str:  # type: ignore[misc]
        return "?"

    def process_elevated(pid: int) -> bool | None:  # type: ignore[misc]
        return None

    def self_elevated() -> bool:  # type: ignore[misc]
        return False

    def window_rect(hwnd: int) -> tuple[int, int, int, int]:  # type: ignore[misc]
        return (0, 0, 0, 0)

    def window_pid(hwnd: int) -> int:  # type: ignore[misc]
        return 0

    def get_cursor_pos() -> tuple[int, int]:  # type: ignore[misc]
        return (0, 0)

    def foreground_hwnd() -> int:  # type: ignore[misc]
        return 0
