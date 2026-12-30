"""Local-only consent to let one secondary window receive keyboard focus."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile

from ..config import data_dir
from .affinity import TargetUnavailable
from .privacy import require_public


def _file():
    return data_dir() / "secondary-focus.txt"


def authorized_identity():
    """A failed read can never opt a workspace into exclusive mode."""
    try:
        with _file().open("rb") as f:
            value = f.read(65)
        if re.fullmatch(b"[a-f0-9]{64}", value):
            return value.decode("ascii")
    except OSError:
        pass
    return ""


def secondary_surface(window):
    """Use physical window bounds. A maximized frame has an invisible resize border."""
    import win32api
    import win32gui

    h = window.hwnd
    display = win32api.MonitorFromWindow(h, 0)
    if not display or not win32gui.IsWindowVisible(h) or win32gui.IsIconic(h):
        return False
    info = win32api.GetMonitorInfo(display)
    if info["Flags"] & 1:
        return False
    l, t, r, b = window.rect
    x, y, u, v = info["Monitor"]
    maximized = win32gui.GetWindowPlacement(h)[1] == 3
    return (x <= l < r <= u and y <= t < b <= v) or (
        maximized and x-32 <= l < r <= u+32 and y-32 <= t < b <= v+32
    )


def identity(window, pid, created, display):
    # Never persist a title, path, URL or process name. The same numeric HWND
    # in a new process, another tab title or another monitor does not qualify.
    if not (pid and created and display and window.title.strip()):
        return ""
    payload = (window.hwnd, pid, str(created), window.process, window.class_name, window.title, display)
    return hashlib.sha256(json.dumps(payload, ensure_ascii=True).encode("ascii")).hexdigest()


def authorize_window(window, pid):
    """Only the local CLI and the operator menu write this file. MCP has no setter."""
    from .winapi import process_elevated, self_elevated, window_pid
    from .windows import window_info
    from .workspace import _display_stamp, _process_created

    if os.name != "nt" or not pid or window_pid(window.hwnd) != pid or not secondary_surface(window):
        raise TargetUnavailable("Escolha uma janela visível apenas no monitor secundário.")
    require_public(window.process)
    if process_elevated(pid) and not self_elevated():
        raise TargetUnavailable("Janela elevada. O controle permanece somente leitura.")
    value = identity(window, pid, _process_created(pid), _display_stamp(window.hwnd))
    if not value or window_info(window.hwnd) != window or window_pid(window.hwnd) != pid:
        raise TargetUnavailable("A janela mudou. Selecione-a novamente.")
    target = _file()
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
        f.write(value.encode("ascii"))
    try:
        os.replace(f.name, target)
    finally:
        if os.path.exists(f.name):
            os.unlink(f.name)


def revoke():
    _file().unlink(missing_ok=True)


def matches(window, pid, created, display):
    value = authorized_identity()
    if not value or os.name != "nt" or value != identity(window, pid, created, display):
        return False
    try:
        return secondary_surface(window)
    except Exception:
        return False


def active_selector(choices):
    """Label a locally approved window in the picker without granting control."""
    if os.name != "nt" or not authorized_identity():
        return ""
    from .winapi import window_pid
    from .workspace import _display_stamp, _process_created

    for selector, window in choices:
        try:
            pid = window_pid(window.hwnd)
            if matches(window, pid, _process_created(pid), _display_stamp(window.hwnd)):
                return selector
        except Exception:
            continue
    return ""
