"""Top-level window enumeration, focus and launching apps/URLs."""

from __future__ import annotations

import os
import subprocess
import time
import webbrowser

from .native import get_native
from .types import WindowInfo
from .winapi import IS_WINDOWS, process_name, window_pid, window_rect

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
            process=str(d.get("process", "?")),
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
        process=process_name(window_pid(hwnd)),
        class_name=cls,
        rect=window_rect(hwnd),
        foreground=True,
    )


def list_windows(limit: int = 30) -> list[WindowInfo]:
    if not IS_WINDOWS:
        return []
    core = _native_core()
    if core is not None:
        try:
            raw = core.windows(limit=int(limit))
            out = [w for w in (_win_from_native(d) for d in raw) if w is not None]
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
            out.append(
                WindowInfo(
                    hwnd=int(hwnd),
                    title=title.strip(),
                    process=process_name(window_pid(hwnd)),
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
