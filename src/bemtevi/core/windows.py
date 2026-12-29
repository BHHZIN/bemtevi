"""Top-level window enumeration, focus and launching apps/URLs."""

from __future__ import annotations

import json
import os
import subprocess
import time
import webbrowser

from .native import get_native
from .privacy import current_process
from .types import WindowInfo
from .winapi import IS_WINDOWS, window_pid, window_rect

if IS_WINDOWS:
    import win32con  # type: ignore[import-not-found]
    import win32gui  # type: ignore[import-not-found]


def _native_core():
    try:
        return get_native()
    except Exception:
        return None


def _win_from_native(d: dict) -> WindowInfo | None:
    try:
        r = d.get("rect") or (0, 0, 0, 0)
        return WindowInfo(
            hwnd=int(d.get("hwnd", 0)),
            title=str(d.get("title", "")),
            process=current_process(window_pid(int(d["hwnd"]))),
            class_name=str(d.get("class_name", "")),
            rect=(int(r[0]), int(r[1]), int(r[2]), int(r[3])),
            foreground=bool(d.get("foreground", False)),
        )
    except Exception:
        return None


def foreground_window() -> WindowInfo | None:
    if not IS_WINDOWS:
        return None
    core = _native_core()
    if core is not None:
        try:
            d = core.foreground()
            if d:
                w = _win_from_native(d)
                if w is not None:
                    return w
        except Exception:
            pass
    try:
        hwnd = int(win32gui.GetForegroundWindow() or 0)
    except Exception:
        return None
    if not hwnd:
        return None
    try:
        title = win32gui.GetWindowText(hwnd) or ""
        cls = win32gui.GetClassName(hwnd) or ""
    except Exception:
        title, cls = "", ""
    return WindowInfo(
        hwnd=hwnd,
        title=title,
        process=current_process(window_pid(hwnd)),
        class_name=cls,
        rect=window_rect(hwnd),
        foreground=True,
    )


def list_windows(limit: int = 30, *, exclude_pids: set[int] | None = None) -> list[WindowInfo]:
    if not IS_WINDOWS:
        return []
    core = _native_core()
    if core is not None:
        try:
            raw = core.windows(limit=int(limit) + (len(exclude_pids) * 4 if exclude_pids else 0))
            out = []
            for d in raw:
                w = _win_from_native(d)
                if w is None:
                    continue
                if exclude_pids:
                    try:
                        if window_pid(w.hwnd) in exclude_pids:
                            continue
                    except Exception:
                        pass
                out.append(w)
            if out or not raw:
                return out[:limit]
        except Exception:
            pass
    fg = 0
    try:
        fg = int(win32gui.GetForegroundWindow() or 0)
    except Exception:
        pass
    out: list[WindowInfo] = []

    def _cb(hwnd, _extra):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd) or ""
            if not title.strip():
                return True
            l, t, r, b = win32gui.GetWindowRect(hwnd)
            if r - l < 40 or b - t < 30:
                return True
            cls = win32gui.GetClassName(hwnd) or ""
            if cls in ("Progman", "Shell_TrayWnd", "WorkerW"):
                return True
            if exclude_pids and window_pid(hwnd) in exclude_pids:
                return True
            out.append(
                WindowInfo(
                    hwnd=int(hwnd),
                    title=title.strip(),
                    process=current_process(window_pid(hwnd)),
                    class_name=cls,
                    rect=(int(l), int(t), int(r), int(b)),
                    foreground=int(hwnd) == fg,
                )
            )
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(_cb, None)
    except Exception:
        pass
    return out[:limit]


_OWN_UI_CACHE: dict[str, object] = {"state_key": None, "popup_pid": 0, "own_key": None, "own_pids": frozenset()}
_POPUP_HWND_CACHE: dict[str, object] = {"pid": 0, "hwnd": 0}
_SKIP_CLASSES = {"Progman", "Shell_TrayWnd", "WorkerW", "Windows.UI.Core.CoreWindow"}


def _popup_state_file():
    try:
        from ..config import data_dir

        return data_dir() / "popup.json"
    except Exception:
        return None


def popup_process_id() -> int:
    """PID of the running floating popup (from popup.json, cached by file mtime/size)."""
    path = _popup_state_file()
    if path is None:
        return 0
    try:
        st = path.stat()
        key = (int(st.st_mtime_ns), int(st.st_size), str(path))
        if _OWN_UI_CACHE["state_key"] != key:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                pid = int(data.get("pid", 0) or 0)
            except Exception:
                pid = 0
            _OWN_UI_CACHE["state_key"] = key
            _OWN_UI_CACHE["popup_pid"] = pid
        return int(_OWN_UI_CACHE["popup_pid"] or 0)
    except Exception:
        return 0


def own_ui_pids() -> set[int]:
    """PIDs whose top-level windows belong to bemtevi itself (popup process + this process)."""
    pid = popup_process_id()
    key = (os.getpid(), pid)
    if _OWN_UI_CACHE["own_key"] != key:
        _OWN_UI_CACHE["own_key"] = key
        _OWN_UI_CACHE["own_pids"] = frozenset(p for p in (os.getpid(), pid) if p)
    return set(_OWN_UI_CACHE["own_pids"] or ())


def _is_cloaked(hwnd: int) -> bool:
    try:
        import ctypes

        val = ctypes.c_int(0)
        res = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            ctypes.c_void_p(int(hwnd)), ctypes.c_uint(14), ctypes.byref(val), ctypes.sizeof(val)
        )
        return res == 0 and bool(val.value)
    except Exception:
        return False


def _app_candidate(hwnd: int, skip_pids: set[int]) -> bool:
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            return False
        if window_pid(hwnd) in skip_pids:
            return False
        ex = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        if ex & win32con.WS_EX_TOOLWINDOW:
            return False
        cls = win32gui.GetClassName(hwnd) or ""
        if cls in _SKIP_CLASSES:
            return False
        title = win32gui.GetWindowText(hwnd) or ""
        if not title.strip():
            return False
        l, t, r, b = win32gui.GetWindowRect(hwnd)
        if r - l < 80 or b - t < 60:
            return False
        if _is_cloaked(hwnd):
            return False
        return True
    except Exception:
        return False


def _winfo(hwnd: int) -> WindowInfo:
    try:
        title = win32gui.GetWindowText(hwnd) or ""
        cls = win32gui.GetClassName(hwnd) or ""
    except Exception:
        title, cls = "", ""
    return WindowInfo(
        hwnd=int(hwnd),
        title=title,
        process=current_process(window_pid(hwnd)),
        class_name=cls,
        rect=window_rect(hwnd),
        foreground=True,
    )


def window_alive(hwnd: int) -> bool:
    """True when ``hwnd`` is a usable top-level app window (visible, not minimized, not ours)."""
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        h = int(hwnd)
        if not win32gui.IsWindow(h) or not win32gui.IsWindowVisible(h) or win32gui.IsIconic(h):
            return False
        if window_pid(h) in own_ui_pids():
            return False
        l, t, r, b = win32gui.GetWindowRect(h)
        tray = win32gui.GetClassName(h) in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd")
        if tray and current_process(window_pid(h)).casefold() != "explorer.exe":
            return False
        if r - l < (24 if tray else 80) or b - t < (24 if tray else 60):
            return False
        return not _is_cloaked(h)
    except Exception:
        return False


def window_info(hwnd: int) -> WindowInfo | None:
    """WindowInfo for a still-alive top-level window (None when closed/hidden/minimized)."""
    if not window_alive(hwnd):
        return None
    w = _winfo(int(hwnd))
    try:
        w.foreground = int(win32gui.GetForegroundWindow() or 0) == int(hwnd)
    except Exception:
        w.foreground = False
    return w


def restore_foreground(hwnd: int, wait_s: float = 0.35) -> bool:
    """Plain foreground restore after a short unavoidable focus steal (no ALT-tap side effects)."""
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        if not win32gui.IsWindow(int(hwnd)):
            return False
        if int(win32gui.GetForegroundWindow() or 0) == int(hwnd):
            return True
        win32gui.SetForegroundWindow(int(hwnd))
    except Exception:
        return False
    deadline = time.perf_counter() + max(0.0, float(wait_s))
    while time.perf_counter() < deadline:
        try:
            if int(win32gui.GetForegroundWindow() or 0) == int(hwnd):
                return True
        except Exception:
            return False
        time.sleep(0.015)
    try:
        return int(win32gui.GetForegroundWindow() or 0) == int(hwnd)
    except Exception:
        return False


def _next_app_hwnd(skip_pids: set[int]) -> int:
    if not IS_WINDOWS:
        return 0
    found: list[int] = []

    def _cb(hwnd, _extra):
        if _app_candidate(int(hwnd), skip_pids):
            found.append(int(hwnd))
            return False  # first in Z-order (top-most) app window wins
        return True

    try:
        win32gui.EnumWindows(_cb, None)
    except Exception:
        pass
    return found[0] if found else 0


def app_foreground_window() -> WindowInfo | None:
    """Foreground window as the *user's app*, skipping bemtevi's own popup/overlays.

    When the user just typed in the bemtevi chat, Windows reports the popup as foreground; for
    observing/acting we want the app underneath it (the last app the user was using).
    """
    if not IS_WINDOWS:
        return None
    skip = own_ui_pids()
    try:
        fg = foreground_window()
    except Exception:
        fg = None
    if fg is not None and fg.hwnd:
        try:
            if window_pid(fg.hwnd) not in skip and _app_candidate(fg.hwnd, skip):
                return fg
            if window_pid(fg.hwnd) not in skip:
                return fg
        except Exception:
            return fg
    hwnd = _next_app_hwnd(skip)
    if hwnd:
        return _winfo(hwnd)
    return None


def app_window_below_popup() -> int:
    """HWND of the real app window to hand focus back to after the user sends from the popup."""
    if not IS_WINDOWS:
        return 0
    skip = own_ui_pids()
    try:
        fg = foreground_window()
        if fg is not None and fg.hwnd and window_pid(fg.hwnd) not in skip:
            return int(fg.hwnd)
    except Exception:
        pass
    return _next_app_hwnd(skip)


def popup_main_hwnd() -> int:
    """HWND of the main floating popup window (not captions/orb overlays)."""
    pid = popup_process_id()
    if not IS_WINDOWS or not pid:
        return 0
    if _POPUP_HWND_CACHE["pid"] == pid and _POPUP_HWND_CACHE["hwnd"]:
        hwnd = int(_POPUP_HWND_CACHE["hwnd"])
        try:
            if win32gui.IsWindow(hwnd):
                return hwnd
        except Exception:
            pass
    found: list[int] = []

    def _cb(hwnd, _extra):
        try:
            if window_pid(hwnd) != pid or not win32gui.IsWindowVisible(hwnd):
                return True
            if (win32gui.GetClassName(hwnd) or "") != "TkTopLevel":
                return True
            if (win32gui.GetWindowText(hwnd) or "") != "bemtevi":
                return True
            ex = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
            if ex & win32con.WS_EX_TOOLWINDOW:
                return True  # caption/orb overlays
            found.append(int(hwnd))
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(_cb, None)
    except Exception:
        pass
    # main window has WS_EX_APPWINDOW (taskbar button); fallback to last/no largest candidate
    if len(found) > 1:
        for h in found:
            try:
                if win32gui.GetWindowLong(h, win32con.GWL_EXSTYLE) & win32con.WS_EX_APPWINDOW:
                    found = [h]
                    break
            except Exception:
                pass
    hwnd = found[0] if found else 0
    _POPUP_HWND_CACHE.update(pid=pid, hwnd=hwnd)
    return hwnd


_POPUP_HWND_CACHE: dict[str, int] = {"pid": 0, "hwnd": 0}
_PASSTHROUGH_OVERLAYS: set[int] = set()
_PASSTHROUGH_SWP = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020  # NOMOVE|NOSIZE|NOZORDER|NOACTIVATE|FRAMECHANGED


def _popup_overlay_hwnds(pid: int) -> list[int]:
    """Visible Tk overlay windows (caption bubbles, orbs, annotations) owned by the popup process."""
    if not IS_WINDOWS or not pid:
        return []
    found: list[int] = []

    def _cb(hwnd, _extra):
        try:
            if window_pid(hwnd) != pid or not win32gui.IsWindowVisible(hwnd):
                return True
            if (win32gui.GetClassName(hwnd) or "") != "TkTopLevel":
                return True
            ex = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
            if ex & win32con.WS_EX_TOOLWINDOW:
                found.append(int(hwnd))
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(_cb, None)
    except Exception:
        pass
    return found


def set_popup_clickthrough(enabled: bool) -> bool:
    """Let mouse clicks pass through the floating popup (used while the agent acts on the PC).

    Also makes the popup's own overlay windows (caption bubble, orb, annotations) click-through for
    the duration of the action — a large caption spread across the screen must never swallow the
    agent's click — and restores each window's previous state afterwards.

    Returns True when the popup window exists and its style now matches the request.
    """
    if not IS_WINDOWS:
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        GWL_EXSTYLE = -20
        WS_EX_TRANSPARENT = 0x20
        SWP_FLAGS = _PASSTHROUGH_SWP

        def _toggle(hwnd: int, on: bool) -> bool:
            ex = int(user32.GetWindowLongW(int(hwnd), GWL_EXSTYLE))
            new = (ex | WS_EX_TRANSPARENT) if on else (ex & ~WS_EX_TRANSPARENT)
            if new != ex:
                user32.SetWindowLongW(int(hwnd), GWL_EXSTYLE, new)
                user32.SetWindowPos(int(hwnd), 0, 0, 0, 0, 0, SWP_FLAGS)
            return bool(new & WS_EX_TRANSPARENT)

        hwnd = popup_main_hwnd()
        ok = False
        if hwnd:
            try:
                _toggle(hwnd, enabled)
                ok = True
            except Exception:
                ok = False
        pid = popup_process_id()
        if enabled:
            for overlay in _popup_overlay_hwnds(pid) if pid else []:
                try:
                    ex = int(user32.GetWindowLongW(overlay, GWL_EXSTYLE))
                    if ex & WS_EX_TRANSPARENT:
                        continue  # already click-through on its own; leave it alone
                    if _toggle(overlay, True):
                        _PASSTHROUGH_OVERLAYS.add(overlay)
                except Exception:
                    pass
        else:
            for overlay in list(_PASSTHROUGH_OVERLAYS):
                _PASSTHROUGH_OVERLAYS.discard(overlay)
                try:
                    if ctypes.windll.user32.IsWindow(overlay):
                        _toggle(overlay, False)
                except Exception:
                    pass
        return ok
    except Exception:
        return False


def bring_to_front(hwnd: int, wait_s: float = 0.6) -> bool:
    """Best-effort foreground activation of a window (Windows foreground lock aware)."""
    if not IS_WINDOWS or not hwnd:
        return False
    core = _native_core()
    if core is not None:
        try:
            if core.focus(int(hwnd)):
                return True
        except Exception:
            pass
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        deadline = time.perf_counter() + wait_s
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            # Foreground lock: tap ALT, then retry; then attach input threads as last resort.
            import ctypes

            user32 = ctypes.windll.user32
            user32.keybd_event(0x12, 0, 0, 0)
            user32.keybd_event(0x12, 0, 2, 0)
            try:
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                try:
                    fg = win32gui.GetForegroundWindow()
                    cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
                    fg_tid = win32gui.GetWindowThreadProcessId(fg)[0] if fg else 0
                    tgt_tid = win32gui.GetWindowThreadProcessId(hwnd)[0]
                    user32.AttachThreadInput(cur_tid, fg_tid, True)
                    user32.AttachThreadInput(cur_tid, tgt_tid, True)
                    try:
                        win32gui.BringWindowToTop(hwnd)
                        win32gui.SetForegroundWindow(hwnd)
                    finally:
                        user32.AttachThreadInput(cur_tid, fg_tid, False)
                        user32.AttachThreadInput(cur_tid, tgt_tid, False)
                except Exception:
                    pass
        while time.perf_counter() < deadline:
            if int(win32gui.GetForegroundWindow() or 0) == hwnd:
                return True
            time.sleep(0.03)
        return int(win32gui.GetForegroundWindow() or 0) == hwnd
    except Exception:
        return False


APP_ALIASES = {
    "bloco de notas": "notepad",
    "notas": "notepad",
    "notepad": "notepad",
    "calculadora": "calc",
    "calculator": "calc",
    "calc": "calc",
    "paint": "mspaint",
    "explorador de arquivos": "explorer",
    "explorador": "explorer",
    "explorer": "explorer",
    "prompt de comando": "cmd",
    "prompt": "cmd",
    "terminal": "wt",
    "powershell": "powershell",
    "configuracoes": "ms-settings:",
    "configurações": "ms-settings:",
    "settings": "ms-settings:",
    "gerenciador de tarefas": "taskmgr",
    "task manager": "taskmgr",
    "word": "winword",
    "excel": "excel",
    "navegador": "https://www.bing.com",
    "browser": "https://www.bing.com",
}

_ARTICLES = ("o ", "a ", "os ", "as ", "um ", "uma ", "the ")


def open_target(target: str) -> tuple[bool, str]:
    """Open an app name, file path or URL with the default shell."""
    import unicodedata

    t = (target or "").strip().strip('"')
    if not t:
        return False, "alvo vazio"
    low = t.lower()
    norm = "".join(c for c in unicodedata.normalize("NFKD", low) if not unicodedata.combining(c)).strip()
    alias = APP_ALIASES.get(low) or APP_ALIASES.get(norm)
    if alias is None:
        for art in _ARTICLES:
            if norm.startswith(art):
                stripped = norm[len(art):]
                alias = APP_ALIASES.get(stripped)
                if alias is not None:
                    break
    if alias:
        t = alias
        low = t.lower()
    if low.startswith(("http://", "https://", "mailto:", "www.")):
        url = t if "://" in t or low.startswith("mailto:") else f"https://{t}"
        try:
            webbrowser.open(url)
            return True, f"abrindo {url}"
        except Exception as e:  # pragma: no cover
            return False, f"falha ao abrir URL: {e}"
    # Existing path?
    if os.path.exists(os.path.expandvars(os.path.expanduser(t))):
        try:
            os.startfile(os.path.expandvars(os.path.expanduser(t)))  # type: ignore[attr-defined]
            return True, f"abrindo {t}"
        except Exception as e:
            return False, f"falha ao abrir caminho: {e}"
    # Executable on PATH?
    import shutil

    exe = shutil.which(t)
    if exe:
        try:
            subprocess.Popen([exe], cwd=os.path.expanduser("~"))
            return True, f"abrindo {t}"
        except Exception as e:
            return False, f"falha ao abrir app: {e}"
    # Let the shell resolve registered app names (pt-BR names included).
    try:
        os.startfile(t)  # type: ignore[attr-defined]
        return True, f"abrindo {t}"
    except Exception:
        pass
    try:
        subprocess.Popen(["cmd", "/c", "start", "", t], shell=False)
        return True, f"abrindo {t}"
    except Exception as e:  # pragma: no cover
        return False, f"não encontrei como abrir {t!r}: {e}"
