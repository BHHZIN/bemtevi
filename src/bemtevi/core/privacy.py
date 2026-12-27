"""Windows capture policy. Never use the persistent PID cache for security decisions."""

from __future__ import annotations

import ntpath

from . import winapi
from .affinity import TargetUnavailable

_DENIED = "Captura privada recusada por segurança."
_MANAGERS = (
    "1password", "agilebits", "bitwarden", "dashlane", "enpass", "keeper",
    "keepass", "lastpass", "nordpass", "protonpass", "roboform", "passwordsafe",
    "pwsafe", "stickypassword", "remembear", "buttercup", "strongbox",
    "passbolt", "authy", "safeincloud", "kasperskypasswordmanager",
)


def protected(process: str) -> bool:
    name = ntpath.basename(process or "").casefold().removesuffix(".exe")
    key = "".join(c for c in name if c.isalnum())
    return not key or key in ("none", "unknown") or key.startswith(_MANAGERS)


def current_process(pid: int) -> str:
    # Windows reuses PIDs. Do not consult either the Python or Rust PID cache.
    if not pid or not winapi.IS_WINDOWS:
        return "?"
    return winapi.process_name(pid, {})


def require_public(process: str) -> None:
    if protected(process):
        raise TargetUnavailable(_DENIED)


def check_hwnd(hwnd: int) -> int:
    try:
        pid = winapi.window_pid(hwnd)
        if pid and not protected(current_process(pid)):
            return pid
    except Exception:
        pass
    raise TargetUnavailable(_DENIED)


def protected_rects() -> set[tuple[int, int, int, int]]:
    """Include untitled dialogs and tool windows, without reading their text."""
    if not winapi.IS_WINDOWS:
        return set()
    try:
        import win32gui

        masks = set()
        names = {}
        failed = False

        def visit(hwnd, _):
            nonlocal failed
            try:
                if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
                    return True
                pid = winapi.window_pid(hwnd)
                if pid not in names:
                    names[pid] = current_process(pid)
                if protected(names[pid]):
                    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
                    if right < left or bottom < top:
                        failed = True
                    elif left < right and top < bottom:
                        masks.add((left, top, right, bottom))
            except Exception:
                failed = True
            return True

        win32gui.EnumWindows(visit, None)
        if not failed:
            return masks
    except Exception:
        pass
    raise TargetUnavailable(_DENIED)
