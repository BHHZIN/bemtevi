"""A window-scoped workspace for independent co-working on Windows.

The operator selects the target window. Neither affinity expiry, current focus,
nor a planner request can redirect the session to a different app.
"""

from __future__ import annotations

import io
import math
import os
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import wraps

from . import windows
from .affinity import TargetUnavailable
from .desktop import BaseDesktop, WindowsDesktop
from .documents import calc_location, check_location, is_calc
from .focus import FocusFence
from .grid_input import current_step, grid_reader
from .privacy import check_hwnd, protected, require_public
from .touch import Point, Rect, TouchInterrupted, WindowsTouch
from .types import Observation, WindowInfo
from .winapi import enable_dpi_awareness, window_pid
from .workspace_pointer import WorkspacePointer


def separate_desktop(hwnd):
    """Positive proof only. A failed query or a locked screen never qualifies."""
    try:
        import win32api
        import win32con
        import win32process
        import win32service as service

        def name(d):
            return service.GetUserObjectInformation(d, win32con.UOI_NAME).casefold()

        own = name(service.GetThreadDesktop(win32api.GetCurrentThreadId()))
        if own in ("default", "winlogon", "disconnect", ""):
            return False
        target = name(service.GetThreadDesktop(win32process.GetWindowThreadProcessId(hwnd)[0]))
        active = service.OpenInputDesktop(0, False, win32con.DESKTOP_READOBJECTS)
        try:
            return own == target and name(active) == "default"
        finally:
            active.CloseDesktop()
    except Exception:
        return False


def _guarded(action):
    @wraps(action)
    def wrapped(self, *args, **kwargs):
        if self.fence is not None:
            self.fence.arm()
        try:
            step = current_step(self)
            if step:
                self._grid_location(step, after=False, abort_check=kwargs.get("abort_check"))
            elif getattr(self, "_calc", False):
                self._check_sheet()
            result = action(self, *args, **kwargs)
            if step and result[0] and step.before != step.after:
                self._grid_location(step, after=True, abort_check=kwargs.get("abort_check"))
            elif not step and getattr(self, "_calc", False) and result[0]:
                self._check_sheet(after=True)
            return result
        finally:
            if self.fence is not None:
                self.fence.finish()

    return wrapped


def contains(rect: Rect, point: Point) -> bool:
    l, t, r, b = rect
    x, y = point
    return l <= x < r and t <= y < b


def stroke_points(points: list[Point], spacing: int = 5) -> list[Point]:
    """Keep vertices and endpoints, including on monitors with negative origins."""
    if not points or spacing < 1 or len(points) > 4096:
        raise ValueError("Traço inválido")
    out = [points[0]]
    for end in points[1:]:
        x, y = out[-1]
        dx, dy = end[0] - x, end[1] - y
        n = math.ceil(math.hypot(dx, dy) / spacing)
        if n + len(out) > 4096:
            raise ValueError("Divida o traço em segmentos menores")
        for i in range(1, n + 1):
            p = x + round(dx * i / n), y + round(dy * i / n)
            if p != out[-1]:
                out.append(p)
    return out


def select_window(selector: str, candidates: list[WindowInfo]) -> WindowInfo:
    """No fuzzy matches. Two tabs/windows with the same name require a handle."""
    candidates = [w for w in candidates if not protected(w.process)]
    key = selector.strip().casefold()
    if not key:
        raise TargetUnavailable("Escolha a janela do agente")
    if key.startswith("hwnd:"):
        # A binding passed to another process must still have the same owner.
        handle, _, expected = key[5:].partition(":pid:")
        for w in candidates:
            if handle == str(w.hwnd) and (not expected or expected == str(window_pid(w.hwnd))):
                return w
        raise TargetUnavailable("A janela selecionada foi fechada ou substituída.")
    matches = [
        w
        for w in candidates
        if key
        in (
            w.title.strip().casefold(),
            w.process.casefold(),
            w.process.casefold().removesuffix(".exe"),
        )
    ]
    if len(matches) > 1:
        raise TargetUnavailable("Há mais de uma janela com esse nome. Escolha uma pelo número HWND.")
    if not matches:
        raise TargetUnavailable("Abra o app e confira o nome ou HWND da janela.")
    return matches[0]


@dataclass(frozen=True)
class Binding:
    hwnd: int
    pid: int
    process: str
    class_name: str
    monitor: Rect
    work: Rect

    @property
    def selector(self) -> str:
        return f"hwnd:{self.hwnd}:pid:{self.pid}"

    def owns(self, info: WindowInfo | None, pid: int) -> bool:
        return bool(
            info
            and info.hwnd == self.hwnd
            and self.pid == pid
            and info.class_name == self.class_name
            and info.process.casefold() == self.process.casefold()
        )


def _monitor(hwnd):
    import win32api

    handle = win32api.MonitorFromWindow(hwnd, 0)
    if not handle:
        raise TargetUnavailable("Janela sem monitor")
    info = win32api.GetMonitorInfo(handle)
    return tuple(info["Monitor"]), tuple(info["Work"])


def _display_stamp(hwnd):
    """Include the monitor identity and DPI, even when the rectangle is unchanged."""
    import ctypes
    from ctypes import wintypes

    import win32api

    monitor = win32api.MonitorFromWindow(hwnd, 0)
    if not monitor:
        raise TargetUnavailable("The window monitor could not be confirmed.")
    get_dpi = getattr(ctypes.windll.user32, "GetDpiForWindow", None)
    dpi = 0
    if get_dpi:
        get_dpi.argtypes = [wintypes.HWND]
        get_dpi.restype = wintypes.UINT
        dpi = get_dpi(hwnd)
        if not dpi:
            raise TargetUnavailable("The window DPI could not be confirmed.")
    return int(monitor), dpi


def _window_thread(hwnd):
    import win32process

    return win32process.GetWindowThreadProcessId(hwnd)[0]


def _process_created(pid):
    import win32api
    import win32process

    handle = win32api.OpenProcess(0x1000, False, pid)
    try:
        return win32process.GetProcessTimes(handle)["CreationTime"]
    finally:
        handle.Close()


def _owned_by(hwnd, root, pid):
    """Require an actual, live owner chain entirely within the authorized process."""
    import win32gui

    seen = set()
    while hwnd and hwnd not in seen and len(seen) < 32:
        if not win32gui.IsWindow(hwnd) or window_pid(hwnd) != pid:
            return False
        if hwnd == root:
            return bool(seen)
        seen.add(hwnd)
        hwnd = win32gui.GetWindow(hwnd, 4)  # GW_OWNER
    return False


def _surface(root, monitor, *, allow_owned, managed_page=False):
    """Resolve the enabled popup without following foreground or unrelated same-PID windows."""
    import win32gui

    pid = window_pid(root.hwnd)
    current = root
    seen = set()
    while current.hwnd not in seen and len(seen) < 16:
        hwnd = current.hwnd
        seen.add(hwnd)
        popup = win32gui.GetWindow(hwnd, 6)  # GW_ENABLEDPOPUP
        if not popup or popup == hwnd or not win32gui.IsWindowVisible(popup):
            if not win32gui.IsWindowEnabled(hwnd):
                raise TargetUnavailable("Blocked window has no verified enabled popup.")
            return current
        if not allow_owned or not _owned_by(popup, root.hwnd, pid) or not _owned_by(popup, hwnd, pid):
            raise TargetUnavailable("Popup is outside the authorized window ownership chain.")
        # Menus, tooltips and popups off the selected monitor cannot become
        # independent input surfaces. A nested owned dialog can be the leaf.
        candidate = windows.window_info(popup)
        if (candidate is None or not candidate.title.strip() or candidate.class_name in ("#32768", "tooltips_class32")
                or _monitor(popup)[0] != monitor or not contains(monitor, candidate.rect[:2])
                or not contains(monitor, (candidate.rect[2] - 1, candidate.rect[3] - 1))):
            raise TargetUnavailable("Could not verify the owned window on the authorized monitor.")
        require_public(candidate.process)
        # Non-modal Chromium bubbles (e.g. translation) do not block the
        # registered page. Never retarget a page action into browser chrome.
        if (managed_page and hwnd == root.hwnd and win32gui.IsWindowEnabled(hwnd)
                and candidate.class_name == "Chrome_WidgetWin_2"):
            return root
        current = candidate
    raise TargetUnavailable("The owned window chain is ambiguous.")


def _require_secondary_monitor(hwnd):
    import win32api

    handle = win32api.MonitorFromWindow(hwnd, 0)
    if not handle or win32api.GetMonitorInfo(handle)["Flags"] & 1:
        raise TargetUnavailable("O toque global legado exige uma janela no monitor secundário.")


def workspace_windows() -> list[WindowInfo]:
    if os.name != "nt":
        return []
    enable_dpi_awareness()
    import win32gui

    available = []
    for win in windows.list_windows(limit=150, exclude_pids=windows.own_ui_pids()):
        try:
            if protected(win.process) or not windows.window_alive(win.hwnd):
                continue
            _monitor(win.hwnd)
            # Owned surfaces share the root window queue and operator authorization.
            if win32gui.GetWindow(win.hwnd, 4):  # GW_OWNER
                continue
        except (TargetUnavailable, OSError):
            continue
        available.append(win)
    # Taskbars are excluded from the ordinary top-level application listing.
    # Include only actual Explorer-owned shell windows as independent targets.

    def add_taskbar(hwnd, _):
        try:
            if win32gui.GetClassName(hwnd) in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
                window = windows.window_info(hwnd)
                if window and window.process.casefold() == "explorer.exe" and not any(w.hwnd == hwnd for w in available):
                    _monitor(hwnd)
                    available.append(window)
        except (TargetUnavailable, OSError):
            pass
        return True

    win32gui.EnumWindows(add_taskbar, None)
    return available


def window_pixels(hwnd: int, rect: Rect):
    """Ask the bound window for its image. Never fall back to a screen crop."""
    import ctypes

    owner = check_hwnd(hwnd)

    import win32gui
    import win32ui
    from PIL import Image

    l, t, r, b = rect
    w, h = r - l, b - t
    if not (0 < w <= 16384 and 0 < h <= 16384 and w * h <= 25_000_000):
        raise TargetUnavailable("Tamanho de janela inválido")
    if tuple(win32gui.GetWindowRect(hwnd)) != rect:
        raise TargetUnavailable("A janela foi movida")
    from .native import NativeCaptureError, NativeUnavailable, capture_window

    if not separate_desktop(hwnd):
        try:
            # WGC targets this HWND only. The inactive Win32 desktop uses the
            # window-scoped PrintWindow path (WGC cannot create its frame pool there).
            image = capture_window(hwnd, owner, rect)
            if check_hwnd(hwnd) != owner or tuple(win32gui.GetWindowRect(hwnd)) != rect:
                image.close()
                raise TargetUnavailable("A janela foi movida ou substituída durante a captura.")
            if image.size == (w, h) and image.getbbox():
                return image
            image.close()
        except (NativeUnavailable, NativeCaptureError, OSError, ValueError):
            pass
    if check_hwnd(hwnd) != owner or tuple(win32gui.GetWindowRect(hwnd)) != rect:
        raise TargetUnavailable("A janela foi movida ou substituída.")
    dc = win32gui.GetWindowDC(hwnd)
    src = dst = bitmap = None
    try:
        src = win32ui.CreateDCFromHandle(dc)
        dst = src.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(src, w, h)
        dst.SelectObject(bitmap)
        if not ctypes.windll.user32.PrintWindow(ctypes.c_void_p(hwnd), ctypes.c_void_p(dst.GetSafeHdc()), 2):
            raise TargetUnavailable("Este app não forneceu uma captura da janela")
        if check_hwnd(hwnd) != owner or tuple(win32gui.GetWindowRect(hwnd)) != rect:
            raise TargetUnavailable("A janela foi movida ou substituída.")
        pic = Image.frombytes("RGB", (w, h), bitmap.GetBitmapBits(True), "raw", "BGRX")
        if not pic.getbbox():
            raise TargetUnavailable("A janela devolveu uma imagem preta")
        return pic
    finally:
        if dst:
            dst.DeleteDC()
        if src:
            src.DeleteDC()
        win32gui.ReleaseDC(hwnd, dc)
        if bitmap and bitmap.GetHandle():
            win32gui.DeleteObject(bitmap.GetHandle())


class WorkspaceDesktop(BaseDesktop):
    """Only window-bound input. Automatic transport never borrows the physical pointer."""

    isolated = True

    def __init__(self, selector: str, *, transport: str = "auto", max_elements=120, allow_global_touch=False):
        if os.name != "nt":
            raise TargetUnavailable("A segunda tela requer Windows")
        if transport not in ("auto", "touch", "messages", "cdp", "blender"):
            raise ValueError("Use auto, messages, cdp, blender ou touch para a janela do agente")
        if transport == "touch" and allow_global_touch is not True:
            raise ValueError("Global touch requires an explicit legacy local session; protected input uses messages.")
        enable_dpi_awareness()
        w = select_window(selector, workspace_windows())
        if transport == "touch":
            _require_secondary_monitor(w.hwnd)
        self.bind = Binding(w.hwnd, window_pid(w.hwnd), w.process, w.class_name, *_monitor(w.hwnd))
        if not self.bind.pid:
            raise TargetUnavailable("O processo da janela não pôde ser identificado")
        self._cursor = w.rect[0] + 20, w.rect[1] + 20
        self._closed = False
        self._rect = w.rect
        self._root_rect = w.rect
        try:
            self._root_thread = _window_thread(w.hwnd)
            self._root_created = _process_created(self.bind.pid)
        except Exception as exc:
            raise TargetUnavailable("The window process identity could not be confirmed.") from exc
        if not self._root_thread:
            raise TargetUnavailable("The window thread identity could not be confirmed.")
        self._root_lost = False
        self._scope_invalid = False
        self.scope_generation = 0
        self._active_binding = self.bind
        self._active_thread = self._root_thread
        self._display_stamp = _display_stamp(w.hwnd)
        self._active_display_stamp = self._display_stamp
        self._scope_lock = threading.RLock()
        self.max_elements = max_elements
        self.requested_transport = transport
        self.browser = None
        self.blender = None
        self.browser_keyboard = None
        self.capture_route = None
        self._capture_route_lock = threading.Lock()
        from ..config import data_dir
        from .transport_capabilities import select_transport

        try:
            if transport in ("auto", "cdp"):
                from .browser_cdp import try_connect

                self.browser = try_connect(data_dir() / "managed-browsers", self.bind.hwnd, self.bind.pid)
            if transport in ("auto", "blender"):
                from .blender_events import try_connect as connect_blender

                self.blender = connect_blender(data_dir() / "managed-blenders", self.bind.hwnd, self.bind.pid)
            self.transport = select_transport(transport, cdp_verified=self.browser is not None,
                                              blender_verified=self.blender is not None,
                                              allow_global_touch=allow_global_touch)
        except BaseException:
            for backend in (self.browser, self.blender):
                if backend is not None:
                    backend.close()
            raise
        self.touch_unavailable = False
        self._office = w.class_name == "SALFRAME"
        self._calc = is_calc(w)
        from .background import _winui_content_window

        self._native_drag_limited = self.transport == "messages" and _winui_content_window(w.hwnd)
        self._location = None
        self.touch = WindowsTouch(allow_global_touch=allow_global_touch)
        self.pointer = WorkspacePointer()
        self.pointer_enabled = True
        self.detached = self.transport in ("messages", "cdp", "blender") and separate_desktop(w.hwnd)
        self.fence = None if self.detached else FocusFence(self.bind, None)
        self._root_transport = self.transport
        self._root_drag_limited = self._native_drag_limited

    def connect_monitor(self, monitor, restore):
        if self.fence is not None:
            self.fence.monitor = monitor
            self.fence.restore = restore
        self.touch.physical_position = getattr(monitor, "physical_mouse_position", None)

    @property
    def active_binding(self):
        return getattr(self, "_active_binding", self.bind)

    def _root_window(self):
        import win32gui

        binding = self.bind
        if self._closed or self._root_lost:
            raise TargetUnavailable("The original window is unavailable.")
        try:
            # The original process and window thread must remain known even
            # while the window is temporarily hidden or minimized.
            if (not win32gui.IsWindow(binding.hwnd) or window_pid(binding.hwnd) != binding.pid
                    or _window_thread(binding.hwnd) != self._root_thread
                    or _process_created(binding.pid) != self._root_created):
                raise TargetUnavailable("The original window identity changed.")
        except Exception as exc:
            self._root_lost = True
            raise TargetUnavailable("The original window identity could not be verified.") from exc
        window = windows.window_info(binding.hwnd)
        if window is not None and not binding.owns(window, window_pid(binding.hwnd)):
            self._root_lost = True
            raise TargetUnavailable("The original window identity changed.")
        if window is None:
            raise TargetUnavailable("The original window is temporarily unavailable.")
        require_public(window.process)
        return window

    def _read_scope(self):
        root = self._root_window()
        monitor, work = _monitor(root.hwnd)
        if self._root_transport == "touch":
            _require_secondary_monitor(root.hwnd)
        active = _surface(root, monitor, allow_owned=self._root_transport in ("messages", "cdp"),
                          managed_page=self._root_transport == "cdp" and self.browser is not None)
        binding = Binding(active.hwnd, window_pid(active.hwnd), active.process, active.class_name, monitor, work)
        if binding.pid != self.bind.pid:
            raise TargetUnavailable("O processo da janela vinculada mudou.")
        thread = _window_thread(active.hwnd)
        root_display = _display_stamp(root.hwnd)
        active_display = root_display if active.hwnd == root.hwnd else _display_stamp(active.hwnd)
        if not thread or active_display[0] != root_display[0]:
            raise TargetUnavailable("The owned window is no longer on the authorized monitor.")
        return root, monitor, work, active, binding, thread, root_display, active_display

    def _scope_changed(self, state):
        root, monitor, work, active, binding, thread, root_display, active_display = state
        return (self._root_rect != root.rect or (self.bind.monitor, self.bind.work) != (monitor, work)
                or self.active_binding != binding or self._rect != active.rect or self._active_thread != thread
                or self._display_stamp != root_display or self._active_display_stamp != active_display)

    def _invalidate_scope(self):
        if not self._scope_invalid:
            self._scope_invalid = True
            self.scope_generation += 1
            self.pointer.hide()

    def _exclusive(self):
        return bool(getattr(getattr(self, "fence", None), "exclusive", False) is True)

    def _focus_allowed(self, state):
        from .focus_mode import matches

        root, _, _, active, binding, _, display, _ = state
        return (self._root_transport == "messages" and self.fence is not None
                and root.hwnd == active.hwnd and binding.pid == self.bind.pid
                and getattr(getattr(self.fence, "monitor", None), "hooked", False) is True
                and matches(root, binding.pid, self._root_created, display))

    def _exclusive_chromium(self, hwnd):
        from .background import _is_chromium_window

        return self._exclusive() and hwnd == self.bind.hwnd and _is_chromium_window(hwnd)

    def refresh_scope(self):
        """Only a new caller-requested observation may adopt changed coordinates or an owned popup."""
        with self._scope_lock:
            try:
                state = self._read_scope()
                exclusive = self._focus_allowed(state)
                changed = self._scope_invalid or self._scope_changed(state) or self._exclusive() != exclusive
                if not changed:
                    return False
                root, monitor, work, active, binding, thread, root_display, active_display = state
                if self.fence and self.fence.busy:
                    raise TargetUnavailable("Aguarde o lote atual terminar antes de observar novamente.")
                # Never transfer an input connection to a different surface.
                # On a verified owned popup, use only the ordinary scoped
                # Windows route; the managed browser backend stays root-only.
                from .native import release_window_capture

                self.pointer.hide()
                previous = self.active_binding
                release_window_capture(previous.hwnd, previous.pid)
                self.bind = replace(self.bind, monitor=monitor, work=work)
                self._root_rect = root.rect
                self._active_binding = binding
                self._active_thread = thread
                self._display_stamp, self._active_display_stamp = root_display, active_display
                self._rect = active.rect
                l, t, r, b = active.rect
                self._cursor = (min(l + 20, r - 1), min(t + 20, b - 1))
                self.browser_keyboard = None
                self._location = None
                self._office = active.class_name == "SALFRAME"
                self._calc = is_calc(active)
                self.transport = self._root_transport if root.hwnd == active.hwnd else "messages"
                self._native_drag_limited = self._root_drag_limited if root.hwnd == active.hwnd else False
                if self.fence:
                    self.fence.bind = self.bind
                    self.fence.exclusive = exclusive
                self._scope_invalid = False
                self.scope_generation += 1
                return True
            except Exception as exc:
                self._invalidate_scope()
                if isinstance(exc, TargetUnavailable):
                    raise
                raise TargetUnavailable("Não foi possível verificar a janela vinculada.") from exc

    def _checked_scope_window(self):
        with self._scope_lock:
            try:
                if self._scope_invalid:
                    raise TargetUnavailable("O vínculo mudou. Observe novamente antes de agir.")
                state = self._read_scope()
                if self._exclusive() and not self._focus_allowed(state):
                    raise TargetUnavailable("A autorização de foco mudou. Observe novamente antes de agir.")
                if self._scope_changed(state):
                    raise TargetUnavailable("A geometria ou superfície mudou. Observe novamente antes de agir.")
                return state[3]
            except Exception as exc:
                self._invalidate_scope()
                if isinstance(exc, TargetUnavailable):
                    raise
                raise TargetUnavailable("Não foi possível verificar a janela vinculada.") from exc

    def show_cursor(self, point: Point):
        if getattr(self, "_scope_invalid", False):
            raise TouchInterrupted("Observe the current workspace again before moving its pointer.")
        if not contains(self.active_binding.monitor, point) or not contains(self._rect, point):
            raise TouchInterrupted("Posição da seta fora da janela vinculada")
        self._cursor = point
        if (self.pointer_enabled and getattr(self, "transport", None) in ("messages", "cdp", "blender")
                and not WindowsDesktop.point_on_target(self.active_binding.hwnd, *point)):
            self.pointer.hide()
        elif self.pointer_enabled:
            self.pointer.show(point)

    def _window(self) -> WindowInfo:
        if hasattr(self, "_scope_lock"):
            return self._checked_scope_window()
        b = self.bind
        w = windows.window_info(b.hwnd)
        if self._closed or not b.owns(w, window_pid(b.hwnd)) or _monitor(b.hwnd) != (b.monitor, b.work):
            raise TargetUnavailable(
                "Janela vinculada indisponível. A sessão continua restrita ao alvo original."
            )
        require_public(w.process)
        if self._uses_touch():
            _require_secondary_monitor(b.hwnd)
        return w

    def _grid_location(self, step, *, after, abort_check):
        read = grid_reader(step.window)
        deadline = time.monotonic() + 1.2
        delay = 0.008
        expected = step.after if after else step.before
        while True:
            self._guard(step.window.hwnd, None, abort_check)
            if not self.matches_target(step.window):
                raise TargetUnavailable("O documento vinculado mudou.")
            live = read()
            self._guard(step.window.hwnd, None, abort_check)
            if not self.matches_target(step.window):
                raise TargetUnavailable("O documento vinculado mudou.")
            if live == expected:
                self._location = live
                return
            if not after or live != step.before:
                raise TargetUnavailable("Seleção inesperada no Calc. Confira a grade antes de continuar.")
            if time.monotonic() >= deadline:
                raise TargetUnavailable("A célula do Calc não avançou. Confira a última edição.")
            time.sleep(delay)
            delay = min(0.04, delay * 2)

    def _check_sheet(self, *, after=False):
        from .uia import read_calc_location

        window = self._window()
        if not is_calc(window):
            raise TargetUnavailable("O documento vinculado mudou.")
        location = read_calc_location(window.hwnd)
        current = self._window()
        if current.title != window.title or current.rect != window.rect or not is_calc(current):
            raise TargetUnavailable("O documento vinculado mudou.")
        if after and self._location is not None and location is None:
            raise TargetUnavailable("Não foi possível confirmar a seleção do Calc. Observe novamente.")
        check_location(None if after else self._location, location)
        self._location = location

    def foreground(self):
        return self._window()

    def list_windows(self, limit=20):
        return [self._window()][:limit]

    def mon_rect(self):
        l, t, r, b = self.active_binding.monitor
        return l, t, r - l, b - t

    def cursor_pos(self):
        return self._cursor

    def matches_target(self, target):
        from .documents import document_title

        current = self._window()
        managed_blender = getattr(self, "blender", None) is not None
        return (
            current.hwnd == target.hwnd
            and self._rect == current.rect == target.rect
            and document_title(target, managed_blender=managed_blender) == document_title(current, managed_blender=managed_blender)
        )

    def capture_pixels(self, hwnd: int, rect: Rect):
        """Capture the same exact coordinate frame for observation and live guards."""
        if hasattr(self, "_scope_lock"):
            active = self._checked_scope_window()
            if active.hwnd != hwnd or active.rect != rect:
                raise TargetUnavailable("Capture target is outside the current workspace surface.")
        browser = getattr(self, "browser", None) if self.active_binding.hwnd == self.bind.hwnd else None
        if browser is None:
            backend = getattr(self, "blender", None)
            if backend is None:
                return window_pixels(hwnd, rect)
            with self._capture_route_lock:
                return self._blender_pixels(backend, hwnd, rect)
        with self._capture_route_lock:
            return self._capture_browser_pixels(hwnd, rect)

    @staticmethod
    def _has_content(image):
        from PIL import Image

        with image.crop((image.width // 8, image.height // 8,
                         image.width * 7 // 8, image.height * 7 // 8)) as interior:
            with interior.resize((32, 32), Image.Resampling.BOX) as sample:
                return len(sample.getcolors(1024) or []) > 2

    def _blender_pixels(self, backend, hwnd, rect):
        """Pin the first valid source; never substitute an unverified GPU frame."""
        from PIL import Image

        route = getattr(self, "capture_route", None)
        if route != "blender-client":
            try:
                image = window_pixels(hwnd, rect)
                if self._has_content(image):
                    self.capture_route = "window"
                    return image
                image.close()
                raise TargetUnavailable("Managed application did not return a rendered window frame.")
            except TargetUnavailable:
                if (route == "window" or getattr(backend, "scene_enabled", False) is not True
                        or not getattr(self, "detached", False)):
                    raise

        def changed():
            active = self._checked_scope_window()
            return (self._closed or self.blender is not backend or active.hwnd != hwnd or self.bind.hwnd != hwnd
                    or active.rect != rect or not separate_desktop(hwnd) or not backend.scene_enabled)

        if changed():
            raise TargetUnavailable("The managed Blender window changed.")
        viewport = backend.native_viewport_rect()
        x, y, r, b = viewport
        left, top, right, bottom = rect
        if not (left <= x < r <= right and top <= y < b <= bottom):
            raise TargetUnavailable("Invalid Blender capture viewport.")
        with backend.capture_scene(abort_check=changed) as page:
            if (changed() or backend.native_viewport_rect() != viewport or page.size != (r-x, b-y)
                    or not self._has_content(page)):
                raise TargetUnavailable("The rendered Blender viewport is unverified.")
            result = Image.new("RGB", (right-left, bottom-top))
            result.paste(page, (x-left, y-top))
        self.capture_route = "blender-client"
        return result

    def _capture_browser_pixels(self, hwnd: int, rect: Rect):
        from PIL import Image

        if hwnd != self.bind.hwnd or self._window().rect != rect:
            raise TargetUnavailable("A janela do navegador mudou.")
        route = getattr(self, "capture_route", None)
        if route != "cdp-page":
            try:
                # Window capture is independent of the CDP action connection;
                # it is faster on WGC-capable desktops and includes browser chrome.
                image = window_pixels(hwnd, rect)
                self.capture_route = "window"
                return image
            except TargetUnavailable:
                if route == "window" or self._window().rect != rect:
                    raise
                # Select content-only capture only before the first frame was
                # exposed. Do not swap visual coordinate sources mid-session.
        page, viewport = self.browser.capture_with_rect()
        with page:
            l, t, r, b = rect
            x, y, right, bottom = viewport
            if (not contains(rect, (x, y)) or not contains(rect, (right - 1, bottom - 1))
                    or page.size != (right - x, bottom - y) or self._window().rect != rect):
                raise TargetUnavailable("A imagem do navegador não corresponde à janela vinculada.")
            frame = Image.new("RGB", (r - l, b - t), (24, 27, 31))
            frame.paste(page, (x - l, y - t))
        self.capture_route = "cdp-page"
        return frame

    def observe(
        self,
        *,
        private=True,
        include_image=True,
        include_elements=True,
        max_width=None,
        max_elements=None,
        target_hwnd=None,
        _retry_read=True,
        _navigation_from=None,
    ):
        from .uia import enumerate_bound_elements

        if target_hwnd and target_hwnd != self.active_binding.hwnd:
            raise TargetUnavailable("Destino fora da janela vinculada")
        w = self._window()
        require_public(w.process)
        l, t, r, b = w.rect
        width, height = r - l, b - t
        self._rect = w.rect
        t0 = time.perf_counter()
        blob = None
        if include_image:
            with self.capture_pixels(w.hwnd, w.rect) as pic:
                buf = io.BytesIO()
                pic.save(buf, format="PNG", compress_level=2)
                blob = buf.getvalue()
        t1 = time.perf_counter()
        if include_elements and window_pid(w.hwnd) != self.bind.pid:
            raise TargetUnavailable("A janela mudou antes da leitura.")
        elements = (
            enumerate_bound_elements(
                w.hwnd, max_elements=max_elements or self.max_elements,
                calc_retry=not _retry_read and is_calc(w) and self._location is None,
            )
            if include_elements
            else []
        )
        t2 = time.perf_counter()
        if _navigation_from is not None:
            from .batches import counter_change, focused_document

            # Only a continuation with no pixels can bind UIA to a newer counter.
            anchor = focused_document(_navigation_from.elements)
            live = self._window()
            if (include_image or not include_elements or not anchor or not _navigation_from.pinned
                    or not counter_change(_navigation_from.foreground, w)
                    or not counter_change(w, live) or self._rect != live.rect
                    or self._dialog_visible()):
                raise TargetUnavailable("A janela mudou durante a navegação.")
            missing_focus = not any(e.focused for e in elements)
            if (not missing_focus or not _retry_read) and focused_document(elements) != anchor:
                raise TargetUnavailable("O documento mudou durante a navegação.")
            if _retry_read and (live.title != w.title or missing_focus):
                return self.observe(
                    private=True, include_image=False, include_elements=True, max_elements=max_elements,
                    target_hwnd=w.hwnd, _retry_read=False, _navigation_from=_navigation_from,
                )
            w = live
        elif not self.matches_target(w):
            # A counter can change between PrintWindow and the UIA read. Throw
            # away the whole frame. Never replay a command or follow a new tab.
            from .batches import counter_change, focused_document

            if _retry_read and include_elements and counter_change(w, self._window()):
                anchor = focused_document(elements)
                if anchor:
                    fresh = self.observe(
                        private=True, include_image=include_image, include_elements=True, max_width=max_width,
                        max_elements=max_elements, target_hwnd=w.hwnd, _retry_read=False,
                    )
                    if counter_change(w, fresh.foreground) and focused_document(fresh.elements) == anchor:
                        return fresh
            raise TargetUnavailable("A janela mudou durante a observação")
        # Calc can publish the window before registering the formula toolbar.
        # Retry a whole initial observation once, never a click, an empty name
        # (pending edit), or the loss of an already established selection.
        if (_retry_read and include_elements and is_calc(w) and self._location is None
                and calc_location(elements) is None
                and not any(e.password or e.focused and e.role in {"EditControl", "ComboBoxControl"}
                            for e in elements)):
            time.sleep(0.04)
            if not self.matches_target(w):
                raise TargetUnavailable("A janela mudou durante a observação")
            fresh = self.observe(
                private=True, include_image=include_image, include_elements=True, max_width=max_width,
                max_elements=max_elements, target_hwnd=w.hwnd, _retry_read=False,
            )
            if fresh.foreground != w:
                self._location = None
                raise TargetUnavailable("A janela mudou durante a observação")
            return fresh
        notes = ["Janela vinculada. Coordenadas em pixels nativos. Mantenha o foco do usuário."]
        if getattr(self, "read_only_elevated", False):
            notes.append("Elevated window: read-only for this session. The Windows integrity boundary blocks input.")
        caps = self.input_capabilities()
        notes.append("INPUT CAPABILITIES: " + ", ".join(f"{key}={str(value).lower()}" for key, value in caps.items()))
        if caps.get("focus_mode") == "exclusive":
            notes.append("Exclusive focus authorized for this secondary window. The independent cursor still applies. "
                         "Physical typing interrupts input. Never request an OS focus switch or retry uncertain actions.")
        if getattr(self, "transport", "messages") == "cdp":
            notes.append("CDP: entrada da página autorizada. Controles externos visíveis usam entrada vinculada à janela.")
            if getattr(self, "capture_route", None) == "cdp-page":
                notes.append("Captura apenas da página. A moldura escura está fora do conteúdo; use referências acessíveis para controles externos.")
        elif getattr(self, "transport", "messages") == "blender":
            notes.append("Managed application: independent window-local keyboard, click, hover and pointer paths. Use the current frame; application events are scoped to this project.")
        else:
            if caps.get("coordinate_input") == "accessible_control_only":
                notes.append("Use exact accessible page controls (#N). Raw Chromium pointer messages can steal "
                             "focus. For a canvas or drag, use a managed browser with the user's permission.")
            else:
                notes.append("Transporte independente: controles acessíveis e mensagens da janela.")
        if getattr(self, "_native_drag_limited", False):
            notes.append("Esta superfície nativa WinUI não aceita arrastos por mensagens. Use controles acessíveis compatíveis; nenhum toque global será acionado automaticamente.")
        if getattr(self, "touch_unavailable", False):
            notes.append("Toque global desativado para proteger o mouse físico. Este vínculo usa mensagens; alguns arrastos WinUI podem ser indisponíveis.")
        self._calc = is_calc(w)
        if self._calc and include_elements:
            self._location = calc_location(elements)
            if self._location == "":
                notes.append("Calc sem endereço ativo. Verifique se outra planilha está em edição.")
            elif self._location is None:
                notes.append("Barra de fórmulas indisponível. Não envie a grade até confirmar o endereço.")
        elif w.class_name == "SALFRAME" and w.title.casefold().endswith(" writer"):
            notes.append("Writer: se não houver cursor de texto visível, clique no ponto de inserção antes de digitar.")
        elif getattr(self, "transport", None) == "touch":
            notes.append("Toque global legado autorizado para uso local exclusivo. O Windows pode afetar o mouse físico. Confira os pixels após cada lote.")
        if getattr(self, "fence", None):
            notice = self.fence.consume()
            if notice:
                notes.append(notice)
        if self._dialog_visible():
            if hasattr(self, "_scope_lock"):
                raise TargetUnavailable("The window or owned popup changed during observation. Observe again.")
            notes.append("Diálogo aberto. Aguarde o operador fechar o diálogo antes de agir.")
        elif self.active_binding.hwnd != self.bind.hwnd:
            notes.append("Verified owned window. Coordinates and controls refer to this surface. Observe again after it closes.")
        elif (include_image and getattr(self, "blender", None) is not None
              and self.blender.closed is True):
            # A failed action never falls back or is replayed. Only a fresh
            # authorized frame can reopen the same verified endpoint.
            self.blender = self.blender.reconnect()
        return Observation(
            created_at=time.time(),
            monitor=self.mon_rect(),
            capture=(l, t, width, height),
            image_size=(width, height),
            image=blob,
            image_mime="image/png",
            foreground=w,
            pinned=True,
            private=True,
            windows=[w],
            elements=[el for el in elements if el.depth == 0 or contains(w.rect, el.center)],
            elements_complete=bool(getattr(elements, "complete", False)),
            capture_ms=round((t1 - t0) * 1000),
            uia_ms=round((t2 - t1) * 1000),
            notes=notes,
        )

    def target_elevated(self, obs):
        return WindowsDesktop.target_elevated(self, obs)

    def validate_element(self, hwnd, el):
        from .uia import validate_bound_element, validate_scoped_element

        if hwnd != self.active_binding.hwnd:
            return False
        if validate_bound_element(hwnd, el):
            return True
        if (getattr(self, "requested_transport", "messages") in ("auto", "cdp", "blender")
                and not getattr(self, "_office", False) and not self._uses_touch()
                and validate_scoped_element(hwnd, el, allow_provider_child=bool(getattr(self, "browser", None) is not None
                                                                               and self._managed_contains(el.center)))):
            return True
        return False

    def check_typing_focus(self, hwnd, expected):
        if getattr(self, "blender", None) is None:
            return WindowsDesktop.check_typing_focus(hwnd, expected)
        # A managed application's modal transform or search field owns its
        # internal event focus, not a Win32 edit control. Scope is verified by
        # the transport, and explicit UIA references remain validated.
        self._guard(hwnd, None, None)
        if expected is not None and (expected.password or not self.validate_element(hwnd, expected)):
            raise TargetUnavailable("Managed application typing target changed.")

    def input_in_scope(self, point, foreground):
        if point is None:
            # In exclusive mode typing on either display interrupts the batch.
            if self._exclusive() or foreground == self.bind.hwnd or foreground == self.active_binding.hwnd:
                return True
            if hasattr(self, "_scope_lock"):
                try:
                    return _owned_by(foreground, self.bind.hwnd, self.bind.pid)
                except Exception:
                    return True
            return False
        if self._uses_touch():
            return contains(self.bind.monitor, point)
        if not contains(self.active_binding.monitor, point):
            return False
        if not hasattr(self, "_scope_lock") and not contains(self._rect, point):
            return False
        # A human working in a different window on the same monitor remains
        # independent. An unknown hit-test is treated as operator input.
        try:
            import win32con
            import win32gui

            hit = win32gui.WindowFromPoint(point)
            if not hit:
                return contains(self._rect, point)
            surface = win32gui.GetAncestor(hit, win32con.GA_ROOT)
            return surface in (self.bind.hwnd, self.active_binding.hwnd) or (
                hasattr(self, "_scope_lock") and _owned_by(surface, self.bind.hwnd, self.bind.pid))
        except Exception:
            return contains(self._rect, point)

    def can_open_owned_dialog(self):
        """Do not launch a focus-taking popup on the user's input desktop."""
        return (getattr(self, "detached", False) and self.transport == "messages"
                and hasattr(self, "_scope_lock") and separate_desktop(self.active_binding.hwnd))

    def _dialog_visible(self):
        if os.name != "nt":
            return False
        import win32gui

        if hasattr(self, "_scope_lock"):
            try:
                self._checked_scope_window()
                return False
            except TargetUnavailable:
                return True
        h = self.bind.hwnd
        if not win32gui.IsWindow(h):
            return False
        if not win32gui.IsWindowEnabled(h):
            return True
        popup = win32gui.GetWindow(h, 6)  # GW_ENABLEDPOPUP
        return bool(
            popup
            and popup != h
            and win32gui.IsWindowVisible(popup)
            and win32gui.GetAncestor(popup, 3) == h
            and win32gui.GetClassName(popup) == "#32770"
        )

    def _guard(self, hwnd, point, abort_check):
        import win32api
        import win32gui

        b = self.active_binding
        if self._closed or (abort_check and abort_check()):
            raise InterruptedError("Segunda tela interrompida")
        if getattr(self, "fence", None):
            self.fence.check()
        if hasattr(self, "_scope_lock"):
            try:
                self._checked_scope_window()
            except TargetUnavailable as exc:
                raise TouchInterrupted(str(exc)) from exc
        if (
            hwnd != b.hwnd
            or not win32gui.IsWindow(hwnd)
            or window_pid(hwnd) != b.pid
            or win32gui.GetWindowRect(hwnd) != self._rect
            or win32gui.IsIconic(hwnd)
            or not win32gui.IsWindowVisible(hwnd)
        ):
            if hasattr(self, "_scope_lock"):
                self._invalidate_scope()
            raise TouchInterrupted("A janela foi fechada, movida ou minimizada")
        if not win32gui.IsWindowEnabled(hwnd):
            if hasattr(self, "_scope_lock"):
                self._invalidate_scope()
            raise TouchInterrupted("A janela foi desabilitada. Verifique se há um diálogo aberto.")
        if _monitor(hwnd) != (b.monitor, b.work):
            if hasattr(self, "_scope_lock"):
                self._invalidate_scope()
            raise TouchInterrupted("O monitor da janela mudou")
        # The legacy route requires a secondary monitor at selection and at
        # the start of each observation/stroke; this geometry check also
        # detects any monitor reassignment during delivery.
        fg = win32gui.GetForegroundWindow()
        if getattr(self, "detached", False):
            if self.transport not in ("messages", "cdp", "blender") or not separate_desktop(hwnd):
                raise TouchInterrupted("A área de trabalho de teste mudou")
        elif (not fg or (not self._exclusive() and (fg == hwnd or self.input_in_scope(None, fg)))
              or self.input_in_scope(win32gui.GetCursorPos(), fg)):
            raise TouchInterrupted("Aguardando você sair da janela do agente")
        if fg and fg != hwnd and window_pid(fg) == b.pid and win32gui.GetAncestor(fg, 3) == hwnd:
            raise TouchInterrupted("Um diálogo da janela vinculada está em primeiro plano")
        if hasattr(self, "fence") and not hasattr(self, "_scope_lock") and self._dialog_visible():
            raise TouchInterrupted("Ação suspensa por um diálogo da janela vinculada.")
        if point is not None:
            self._guard_point(hwnd, point)
            if any(win32api.GetAsyncKeyState(k) & 0x8000 for k in (16, 17, 18, 91, 92)):
                raise TouchInterrupted("Aguardando a liberação das teclas modificadoras")

    def _guard_point(self, hwnd, point):
        if not contains(self.active_binding.monitor, point) or not contains(self._rect, point):
            raise TouchInterrupted("Ponto fora da janela vinculada")
        if self._managed_contains(point):
            return  # A cooperative route targets its verified surface directly.
        if getattr(self, "blender", None) is not None:
            raise TargetUnavailable("The point lies outside the managed application's event surface.")
        if self._managed_input() is not None and getattr(self, "capture_route", None) == "cdp-page":
            raise TargetUnavailable("A coordenada está fora da página visível. Use um controle acessível da janela.")
        if self._exclusive_chromium(hwnd):
            from .browser_cdp import _renderer_rect

            if not contains(_renderer_rect(hwnd), point):
                raise TargetUnavailable("Foco exclusivo limitado ao conteúdo da página.")
        if not WindowsDesktop.point_on_target(hwnd, *point):
            raise TouchInterrupted("Janela encoberta. Ação interrompida.")

    def point_on_target(self, hwnd, x, y):
        self._guard(hwnd, (x, y), None)
        return True

    def _uses_touch(self):
        return getattr(self, "transport", "messages") == "touch"

    def input_capabilities(self):
        """The chosen safe route, without asserting an application's visual effect."""
        from .background import shared_chromium_window
        from .transport_capabilities import input_capabilities

        transport = getattr(self, "transport", "messages")
        result = input_capabilities(transport, native_drag_limited=getattr(self, "_native_drag_limited", False))
        if (transport == "blender" and getattr(self.blender, "scene_enabled", False) is True
                and self.active_binding.hwnd == self.bind.hwnd):
            result["scene_creation"] = True
        if self._exclusive():
            result["focus_mode"] = "exclusive"
        elif transport in ("messages", "touch") and shared_chromium_window(self.active_binding.hwnd):
            result.update(coordinate_input="accessible_control_only", continuous_path="unavailable")
        return result

    def _managed_input(self):
        if self.active_binding.hwnd != self.bind.hwnd:
            return None
        return getattr(self, "blender", None) or getattr(self, "browser", None)

    def _managed_rect(self):
        backend = self._managed_input()
        if backend is None:
            return None
        viewport = backend.native_viewport_rect()
        if not (contains(self._rect, viewport[:2]) and contains(self._rect, (viewport[2] - 1, viewport[3] - 1))):
            raise TargetUnavailable("Managed event surface does not match the bound window.")
        return viewport

    def _managed_contains(self, point):
        viewport = self._managed_rect()
        return viewport is not None and contains(viewport, point)

    def _managed_path(self, points):
        viewport = self._managed_rect()
        if viewport is None:
            return False
        routes = [contains(viewport, point) for point in points]
        if (any(routes) or getattr(self, "blender", None) is not None) and not all(routes):
            raise TargetUnavailable("O traço atravessa ou sai do limite da área de eventos gerenciada.")
        return all(routes)

    def _managed_abort(self, hwnd, abort_check):
        def check():
            self._guard(hwnd, None, abort_check)
            return False

        return check

    @_guarded
    def add_scene(self, hwnd, primitives, abort_check):
        self._guard(hwnd, None, abort_check)
        if (self.transport != "blender" or self._managed_input() is not self.blender
                or getattr(self.blender, "scene_enabled", False) is not True
                or self.active_binding.hwnd != self.bind.hwnd):
            raise TargetUnavailable("Scene creation is not authorized for this surface.")
        result = self.blender.add_scene(primitives, abort_check=self._managed_abort(hwnd, abort_check))
        self._guard(hwnd, None, abort_check)
        return result

    def move_background(self, hwnd, x, y, abort_check=None):
        # A logical cursor move retains the old semantics unless a managed
        # browser can deliver a genuine, pointer-independent hover event.
        if not self._managed_contains((x, y)):
            if getattr(self, "blender", None) is not None:
                raise TargetUnavailable("The point lies outside the managed application's event surface.")
            return None
        return self._move_managed(hwnd, x, y, abort_check)

    @_guarded
    def _move_managed(self, hwnd, x, y, abort_check):
        self._guard(hwnd, (x, y), abort_check)
        result = self._managed_input().move(x, y, abort_check=self._managed_abort(hwnd, abort_check))
        self._guard(hwnd, None, abort_check)
        self.show_cursor((x, y))
        return result

    @_guarded
    def stroke(self, hwnd, points, abort_check=None, *, delay=0.007):
        from . import background

        if self._uses_touch():
            background.refuse_chromium_pointer(hwnd)
            return self._stroke(hwnd, points, abort_check, delay=delay)

        # Same scoped path and guard semantics as touch, without activating
        # the target or synthesising a physical mouse event.
        path = stroke_points(points)
        self._guard(hwnd, path[0], abort_check)
        if self._managed_path(path):
            self.browser_keyboard = True
            # Each CDP event is acknowledged. Avoid the OS transport's extra
            # dwell; the actual path and release are preserved.
            result = self._managed_input().stroke(path, abort_check=self._managed_abort(hwnd, abort_check), delay=0.0,
                                         on_sample=self.show_cursor)
            self._guard(hwnd, None, abort_check)
            self.show_cursor(path[-1])
            return result
        if not self._exclusive_chromium(hwnd):
            background.refuse_chromium_pointer(hwnd)
        self.browser_keyboard = False
        for point in path:
            if abort_check and abort_check():
                raise InterruptedError("Segunda tela interrompida")
            self._guard_point(hwnd, point)

        def sample(point):
            self._guard(hwnd, point, abort_check)
            self.show_cursor(point)

        result = background.drag_background(
            hwnd, *path[0], *path[-1], lambda: self._guard(hwnd, None, abort_check),
            on_sample=sample, path=path, delay=delay, **({"exclusive": True} if self._exclusive_chromium(hwnd) else {}),
        )
        if result[0]:
            self._cursor = path[-1]
        self._guard(hwnd, None, abort_check)
        return result

    def _stroke(self, hwnd, points, abort_check, *, delay=0.007):
        if not getattr(self.touch, "allow_global_touch", False):
            raise TouchInterrupted("Global touch is disabled in independent input sessions.")
        if not points or len(points) > 4096:
            raise TouchInterrupted("Traço inválido")
        monitor = self.fence.monitor if self.fence else None
        if not getattr(monitor, "hooked", False) or not getattr(monitor, "_mouse_hook", None):
            raise TouchInterrupted("O toque requer os hooks de interrupção física ativos")
        # Do not jump over an occluding window between two distant vertices.
        if any(math.dist(a, b) > 8 for a, b in zip(points, points[1:], strict=False)):
            points = stroke_points(points)
        points = tuple(points)
        self._window()
        self._guard(hwnd, points[0], abort_check)
        self.show_cursor(points[0])
        started = time.perf_counter()

        def check_synthetic():
            if monitor.injected_mouse_since(started):
                raise TouchInterrupted("Evento de mouse sintético detectado durante o toque. Toque interrompido.")

        def check(point):
            check_synthetic()
            self._guard(hwnd, point, abort_check)

        def preflight(point):
            # Validate the whole path before injecting anything, including live
            # hit testing at every point. The transport runs the full guard
            # again before DOWN and each emitted contact sample.
            check_synthetic()
            if self._closed or (abort_check and abort_check()):
                raise InterruptedError("Segunda tela interrompida")
            self._guard_point(hwnd, point)

        with self._nonactivating_paint():
            self.touch.perform(
                points,
                work=self.bind.work,
                target=self._rect,
                check=check,
                preflight=preflight,
                delay=delay,
                on_sample=self.show_cursor,
            )
            check(None)
        self._cursor = points[-1]
        return True, "toque secundário entregue"

    @contextmanager
    def _nonactivating_paint(self):
        """Temporarily discourage activation of the exact Paint window during a contact."""
        b = self.bind
        if b.process.casefold() != "mspaint.exe" or b.class_name != "MSPaintApp":
            yield
            return
        import win32con
        import win32gui

        self._window()
        flag = win32con.WS_EX_NOACTIVATE
        style = win32gui.GetWindowLong(b.hwnd, win32con.GWL_EXSTYLE)
        added = flag & ~style
        # NOACTIVATE alone removes an ordinary top-level window from taskbar
        # presentation. Preserve the existing taskbar presence for this app.
        if added and not style & win32con.WS_EX_TOOLWINDOW and not win32gui.GetWindow(b.hwnd, win32con.GW_OWNER):
            added |= win32con.WS_EX_APPWINDOW & ~style
        try:
            if added:
                win32gui.SetWindowLong(b.hwnd, win32con.GWL_EXSTYLE, style | added)
                if win32gui.GetWindowLong(b.hwnd, win32con.GWL_EXSTYLE) & added != added:
                    raise TouchInterrupted("Não foi possível proteger o foco do Paint")
            yield
        finally:
            if (added and win32gui.IsWindow(b.hwnd) and window_pid(b.hwnd) == b.pid
                    and win32gui.GetClassName(b.hwnd) == b.class_name):
                current = win32gui.GetWindowLong(b.hwnd, win32con.GWL_EXSTYLE)
                if current & added:
                    win32gui.SetWindowLong(b.hwnd, win32con.GWL_EXSTYLE, current & ~added)

    @_guarded
    def click_background(self, hwnd, x, y, button="left", count=1, element=None, abort_check=None):
        from . import background

        if self._exclusive_chromium(hwnd):
            self._guard(hwnd, (x, y), abort_check)
            result = background.click_background(
                hwnd, x, y, button, count, element, lambda: self._guard(hwnd, (x, y), abort_check),
                patterns=False, exclusive=True,
            )
            self._cursor = (x, y)
            self._guard(hwnd, None, abort_check)
            return result
        if not self._managed_contains((x, y)) and background.shared_chromium_window(hwnd):
            self._guard(hwnd, None, abort_check)
            if not (contains(self._rect, (x, y)) and contains(self.active_binding.monitor, (x, y))):
                raise TargetUnavailable("Controle fora da janela vinculada.")
            self.browser_keyboard = False
            if element is not None and button == "left" and count == 1:
                used = background.click_chromium_control(
                    hwnd, element, x, y, lambda: self._guard(hwnd, None, abort_check),
                )
                if used:
                    self._cursor = (x, y)
                    self._guard(hwnd, None, abort_check)
                    return True, f"UIA {used}"
            raise TargetUnavailable(background._CHROMIUM_POINTER_UNAVAILABLE)

        if (getattr(self, "requested_transport", "messages") == "auto" and not getattr(self, "_office", False)
                and getattr(self, "blender", None) is None
                and element is not None and button == "left" and count == 1
                and not self._managed_contains((x, y))
                and (getattr(self, "_native_drag_limited", False)
                     or (self.transport == "messages" and background.state_pattern(element) == "SelectionItem")
                     or not WindowsDesktop.point_on_target(hwnd, x, y))):
            self._guard(hwnd, None, abort_check)
            if not contains(self._rect, (x, y)):
                raise TargetUnavailable("Controle fora da janela vinculada.")
            used = background.click_bound_element(hwnd, element, x, y, lambda: self._guard(hwnd, None, abort_check))
            if used:
                self._cursor = (x, y)
                self.browser_keyboard = False
                self._guard(hwnd, None, abort_check)
                return True, f"UIA {used}"
        self._guard(hwnd, (x, y), abort_check)
        if self._managed_contains((x, y)):
            self.browser_keyboard = True
            result = self._managed_input().click(x, y, button=button, count=count, abort_check=self._managed_abort(hwnd, abort_check))
            self._cursor = (x, y)
            self._guard(hwnd, None, abort_check)
            return result
        self.browser_keyboard = False
        if self._uses_touch():
            from .focus import live_dialog_button

            if button != "left" or count not in (1, 2):
                return False, "Este toque não oferece o botão solicitado"
            if live_dialog_button((x, y), self.bind.pid):
                return False, "Controle de diálogo detectado. Toque não enviado."
            for _ in range(count):
                self._stroke(hwnd, [(x, y), (x, y)], abort_check)
            return True, "toque secundário entregue"
        result = background.click_background(
            hwnd, x, y, button, count, element, lambda: self._guard(hwnd, (x, y), abort_check),
            patterns=False, calc_selection=getattr(self, "_calc", False),
        )
        self._cursor = x, y
        self._guard(hwnd, None, abort_check)
        return result

    @_guarded
    def drag_background(self, hwnd, x1, y1, x2, y2, abort_check=None):
        from . import background

        path = stroke_points([(x1, y1), (x2, y2)])
        if self._managed_path(path):
            self._guard(hwnd, path[0], abort_check)
            self.browser_keyboard = True
            result = self._managed_input().stroke(path, abort_check=self._managed_abort(hwnd, abort_check), on_sample=self.show_cursor)
            self._guard(hwnd, None, abort_check)
            self.show_cursor(path[-1])
            return result
        if not self._exclusive_chromium(hwnd):
            background.refuse_chromium_pointer(hwnd)
        self.browser_keyboard = False
        if self._uses_touch():
            return self._stroke(hwnd, path, abort_check)
        for p in path:
            self._guard(hwnd, p, abort_check)

        def sample(point):
            self._guard(hwnd, point, abort_check)
            self.show_cursor(point)

        result = background.drag_background(
            hwnd, x1, y1, x2, y2, lambda: self._guard(hwnd, None, abort_check), on_sample=sample,
            **({"exclusive": True} if self._exclusive_chromium(hwnd) else {}),
        )
        self._cursor = x2, y2
        self._guard(hwnd, None, abort_check)
        return result

    @_guarded
    def scroll_background_guarded(self, hwnd, x, y, dx, dy, abort_check):
        from . import background

        self._guard(hwnd, (x, y), abort_check)
        if self._managed_contains((x, y)):
            result = self._managed_input().scroll(x, y, dx, dy, abort_check=self._managed_abort(hwnd, abort_check))
            self._cursor = (x, y)
            self._guard(hwnd, None, abort_check)
            return result
        result = background.scroll_background(
            hwnd, x, y, dx, dy, abort_check=lambda: self._guard(hwnd, (x, y), abort_check)
        )
        self._cursor = x, y
        self._guard(hwnd, None, abort_check)
        return result

    def _keyboard_guard(self, hwnd, abort_check):
        from . import background

        if not getattr(self, "_office", False):
            return lambda: self._guard(hwnd, None, abort_check)

        # Writer and Calc may share a GUI thread. Wait only for *absent*
        # focus, never for another document to yield focus to this one.
        window = self._window()
        deadline = time.monotonic() + 0.45
        waited = False
        while True:
            self._guard(hwnd, None, abort_check)
            editor = background._thread_focus(hwnd)
            if editor:
                if not background._belongs_to(hwnd, editor):
                    raise TargetUnavailable("O editor ativo pertence a outro documento.")
                break
            if time.monotonic() >= deadline:
                raise TargetUnavailable("Editor do LibreOffice indisponível. Observe novamente.")
            waited = True
            time.sleep(0.016)

        def check():
            self._guard(hwnd, None, abort_check)
            if background._focused_hwnd(hwnd) != editor:
                raise TouchInterrupted("O editor do LibreOffice mudou.")

        if waited and self._calc:
            step = current_step(self)
            if step:
                self._grid_location(step, after=False, abort_check=abort_check)
            else:
                self._check_sheet()
        if not self.matches_target(window):
            raise TargetUnavailable("O documento vinculado mudou.")
        check()
        return check

    @_guarded
    def type_background(self, hwnd, text, element=None, abort_check=None):
        from . import background

        self._guard(hwnd, None, abort_check)
        managed = self._managed_input()
        if managed is not None:
            in_content = self._managed_contains(element.center) if element else (
                getattr(self, "blender", None) is not None or self.browser_keyboard is not False)
            if in_content:
                check = self._managed_abort(hwnd, abort_check)
                if element:
                    self._guard(hwnd, element.center, abort_check)
                    clicked, detail = managed.click(*element.center, abort_check=check)
                    if not clicked:
                        return clicked, detail
                self.browser_keyboard = True
                result = managed.type_text(text, abort_check=check)
                self._guard(hwnd, None, abort_check)
                return result
            self.browser_keyboard = False
            if getattr(self, "blender", None) is not None:
                raise TargetUnavailable("The typing target is outside the managed application's event surface.")
        # LibreOffice posts input to a single SALFRAME. Its child editor can
        # appear asynchronously after the first character (especially in Calc).
        # Don't send a following Enter/click while the screen is still unchanged.
        step = current_step(self)
        if step and (step.command.args != {"text": text} or element is not None or not text.replace(" ", "").isalnum()):
            raise TargetUnavailable("Texto inesperado na grade do Calc.")
        check = self._keyboard_guard(hwnd, abort_check)
        before = window_pixels(hwnd, self._rect) if not step and text and self.bind.class_name == "SALFRAME" else None
        self._guard(hwnd, None, abort_check)

        def first_ready():
            nonlocal before
            # Keep the same WM_CHAR destination for the entire operation. The
            # sender still checks focus, cancellation and password on each unit.
            before = self._settled_frame(hwnd, before, abort_check)

        result = background.type_background(
            hwnd,
            text,
            element,
            check,
            patterns=(getattr(self, "requested_transport", "messages") == "auto" and not getattr(self, "_office", False)
                      and element is not None),
            after_first=first_ready if before is not None and text.startswith("=") else None,
        )
        check()
        if result[0] and before is not None:
            self._settled_frame(hwnd, before, abort_check)
            check()
        return result

    def _settled_frame(self, hwnd, before, abort_check):
        from PIL import ImageChops

        deadline = time.monotonic() + 1.2
        candidate = None
        while True:
            self._guard(hwnd, None, abort_check)
            image = window_pixels(hwnd, self._rect)
            self._guard(hwnd, None, abort_check)
            captured = time.monotonic()
            if candidate is not None:
                pending = ImageChops.difference(image, candidate).getbbox()
                # An identical frame inherits the candidate's proven change.
                if pending is None:
                    return image
            change = ImageChops.difference(image, before).getbbox()
            if change and change[2] - change[0] > 2 and change[3] - change[1] > 2:
                if candidate is not None and pending[2] - pending[0] <= 2:
                    return image
                candidate = image
            else:
                candidate = None
            if time.monotonic() >= deadline:
                raise TouchInterrupted(
                    "Edição não confirmada no LibreOffice. Confira o documento e o ponto de inserção. "
                    "Não repita a digitação se houver dúvida."
                )
            # Count comparison time toward the interval between captures.
            interval = 0.032 if candidate is not None else 0.015
            time.sleep(max(0.0, interval - (time.monotonic() - captured)))

    @_guarded
    def press_background(self, hwnd, keys, abort_check=None):
        from . import background

        self._guard(hwnd, None, abort_check)
        managed = self._managed_input()
        if managed is not None and (getattr(self, "blender", None) is not None or self.browser_keyboard is not False):
            result = managed.press(keys, abort_check=self._managed_abort(hwnd, abort_check))
            self._guard(hwnd, None, abort_check)
            return result
        step = current_step(self)
        if step and (step.command.args != {"keys": keys} or keys not in ("tab", "enter")):
            raise TargetUnavailable("Tecla inesperada na grade do Calc.")
        check = self._keyboard_guard(hwnd, abort_check)
        if step:
            result = background.press_background(hwnd, keys, check, grid_commit=True)
        else:
            result = background.press_background(hwnd, keys, check)
        check()
        return result

    def focus_hwnd(self, hwnd):
        return False

    def open(self, target):
        return False, "A segunda tela não pode abrir outro aplicativo"

    def close(self):
        self._closed = True
        if self.fence:
            self.fence.close()
        try:
            self.touch.close()
        finally:
            try:
                managed = getattr(self, "blender", None) or getattr(self, "browser", None)
                if managed is not None:
                    managed.close()
            finally:
                try:
                    self.pointer.close()
                finally:
                    from .native import release_window_capture

                    binding = getattr(self, "bind", None)
                    if binding is not None:
                        active = self.active_binding
                        if active.hwnd != binding.hwnd:
                            release_window_capture(active.hwnd, active.pid)
                        release_window_capture(binding.hwnd, binding.pid)
