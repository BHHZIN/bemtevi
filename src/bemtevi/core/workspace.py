"""A window-scoped workspace for co-working on a secondary Windows monitor.

The operator selects the target window. Neither affinity expiry, current focus,
nor a planner request can redirect the session to a different app.
"""

from __future__ import annotations

import io
import math
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass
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
        raise TargetUnavailable("Escolha a janela na tela secundária")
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
        raise TargetUnavailable("Abra o app na tela secundária e confira o nome ou HWND da janela.")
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
    if info["Flags"] & 1:
        raise TargetUnavailable("Mova a janela do agente para uma tela secundária")
    return tuple(info["Monitor"]), tuple(info["Work"])


def workspace_windows() -> list[WindowInfo]:
    if os.name != "nt":
        return []
    enable_dpi_awareness()
    available = []
    for win in windows.list_windows(limit=150, exclude_pids=windows.own_ui_pids()):
        try:
            if protected(win.process) or not windows.window_alive(win.hwnd):
                continue
            _monitor(win.hwnd)
        except (TargetUnavailable, OSError):
            continue
        available.append(win)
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
        if check_hwnd(hwnd) != owner:
            raise TargetUnavailable("A janela foi substituída.")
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
    """Only window-bound controls and secondary touch. No physical desktop methods."""

    isolated = True

    def __init__(self, selector: str, *, transport: str = "auto", max_elements=120):
        if os.name != "nt":
            raise TargetUnavailable("A segunda tela requer Windows")
        if transport not in ("auto", "touch", "messages"):
            raise ValueError("Use auto, touch ou messages para o cursor da segunda tela")
        enable_dpi_awareness()
        w = select_window(selector, workspace_windows())
        self.bind = Binding(w.hwnd, window_pid(w.hwnd), w.process, w.class_name, *_monitor(w.hwnd))
        if not self.bind.pid:
            raise TargetUnavailable("O processo da janela não pôde ser identificado")
        self._cursor = w.rect[0] + 20, w.rect[1] + 20
        self._closed = False
        self._rect = w.rect
        self.max_elements = max_elements
        # Windows may promote injected touch to a system mouse event. Auto
        # therefore uses messages. A caller must explicitly request touch.
        self.transport = "messages" if transport == "auto" else transport
        self._office = w.class_name == "SALFRAME"
        self._calc = is_calc(w)
        self._location = None
        self.touch = WindowsTouch()
        self.pointer = WorkspacePointer()
        self.pointer_enabled = True
        self.detached = self.transport == "messages" and separate_desktop(w.hwnd)
        self.fence = None if self.detached else FocusFence(self.bind, None)

    def connect_monitor(self, monitor, restore):
        if self.fence is not None:
            self.fence.monitor = monitor
            self.fence.restore = restore

    def show_cursor(self, point: Point):
        if not contains(self.bind.monitor, point) or not contains(self._rect, point):
            raise TouchInterrupted("Posição da seta fora da janela vinculada")
        self._cursor = point
        if self.pointer_enabled:
            self.pointer.show(point)

    def _window(self) -> WindowInfo:
        b = self.bind
        w = windows.window_info(b.hwnd)
        if self._closed or not b.owns(w, window_pid(b.hwnd)) or _monitor(b.hwnd) != (b.monitor, b.work):
            raise TargetUnavailable(
                "Janela vinculada indisponível. A sessão continua restrita ao alvo original."
            )
        require_public(w.process)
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
        l, t, r, b = self.bind.monitor
        return l, t, r - l, b - t

    def cursor_pos(self):
        return self._cursor

    def matches_target(self, target):
        current = self._window()
        return (
            current.hwnd == target.hwnd
            and self._rect == current.rect == target.rect
            and target.title == current.title
        )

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

        if target_hwnd and target_hwnd != self.bind.hwnd:
            raise TargetUnavailable("Destino fora da janela vinculada")
        w = self._window()
        require_public(w.process)
        l, t, r, b = w.rect
        width, height = r - l, b - t
        self._rect = w.rect
        t0 = time.perf_counter()
        blob = None
        if include_image:
            pic = window_pixels(w.hwnd, w.rect)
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
        notes = [
            "Segunda tela. Coordenadas da janela em pixels nativos. Não mude o foco nem abra outro aplicativo."
        ]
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
            notes.append("Toque secundário vinculado. Use stroke para traços contínuos e confira os pixels após cada lote.")
        if getattr(self, "fence", None):
            notice = self.fence.consume()
            if notice:
                notes.append(notice)
        if self._dialog_visible():
            notes.append("Diálogo aberto. Aguarde o operador fechar o diálogo antes de agir.")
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
            capture_ms=round((t1 - t0) * 1000),
            uia_ms=round((time.perf_counter() - t1) * 1000),
            notes=notes,
        )

    def target_elevated(self, obs):
        return WindowsDesktop.target_elevated(self, obs)

    def validate_element(self, hwnd, el):
        from .uia import validate_bound_element

        return hwnd == self.bind.hwnd and validate_bound_element(hwnd, el)

    check_typing_focus = staticmethod(WindowsDesktop.check_typing_focus)

    def input_in_scope(self, point, foreground):
        return contains(self.bind.monitor, point) if point else foreground == self.bind.hwnd

    def _dialog_visible(self):
        if os.name != "nt":
            return False
        import win32gui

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

        b = self.bind
        if self._closed or (abort_check and abort_check()):
            raise InterruptedError("Segunda tela interrompida")
        if getattr(self, "fence", None):
            self.fence.check()
        if (
            hwnd != b.hwnd
            or not win32gui.IsWindow(hwnd)
            or window_pid(hwnd) != b.pid
            or win32gui.GetWindowRect(hwnd) != self._rect
            or win32gui.IsIconic(hwnd)
            or not win32gui.IsWindowVisible(hwnd)
        ):
            raise TouchInterrupted("A janela foi fechada, movida ou minimizada")
        if not win32gui.IsWindowEnabled(hwnd):
            raise TouchInterrupted("A janela foi desabilitada. Verifique se há um diálogo aberto.")
        if _monitor(hwnd) != (b.monitor, b.work):
            raise TouchInterrupted("O monitor da janela mudou")
        fg = win32gui.GetForegroundWindow()
        if getattr(self, "detached", False):
            if self.transport != "messages" or not separate_desktop(hwnd):
                raise TouchInterrupted("A área de trabalho de teste mudou")
        elif not fg or fg == hwnd or contains(b.monitor, win32gui.GetCursorPos()):
            raise TouchInterrupted("Aguardando você voltar ao monitor principal")
        if fg and window_pid(fg) == b.pid and win32gui.GetAncestor(fg, 3) == hwnd:
            raise TouchInterrupted("Um diálogo da janela vinculada está em primeiro plano")
        if hasattr(self, "fence") and self._dialog_visible():
            raise TouchInterrupted("Ação suspensa por um diálogo da janela vinculada.")
        if point is not None:
            if not contains(b.monitor, point) or not contains(self._rect, point):
                raise TouchInterrupted("Ponto fora da janela na segunda tela")
            if not WindowsDesktop.point_on_target(hwnd, *point):
                raise TouchInterrupted("Janela encoberta. Ação interrompida.")
            if any(win32api.GetAsyncKeyState(k) & 0x8000 for k in (16, 17, 18, 91, 92)):
                raise TouchInterrupted("Aguardando a liberação das teclas modificadoras")

    def point_on_target(self, hwnd, x, y):
        self._guard(hwnd, (x, y), None)
        return True

    def _uses_touch(self):
        return self.transport == "touch"

    @_guarded
    def stroke(self, hwnd, points, abort_check=None, *, delay=0.007):
        if not self._uses_touch():
            raise TouchInterrupted("O traço contínuo precisa do transporte por toque")
        return self._stroke(hwnd, points, abort_check, delay=delay)

    def _stroke(self, hwnd, points, abort_check, *, delay=0.007):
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

        def check(point):
            if monitor.injected_mouse_since(started):
                raise TouchInterrupted("Evento de mouse sintético detectado durante o toque. Toque interrompido.")
            self._guard(hwnd, point, abort_check)

        with self._nonactivating_paint():
            self.touch.perform(
                points,
                work=self.bind.work,
                target=self._rect,
                check=check,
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
        changed = not style & flag
        try:
            if changed:
                win32gui.SetWindowLong(b.hwnd, win32con.GWL_EXSTYLE, style | flag)
                if not win32gui.GetWindowLong(b.hwnd, win32con.GWL_EXSTYLE) & flag:
                    raise TouchInterrupted("Não foi possível proteger o foco do Paint")
            yield
        finally:
            if (changed and win32gui.IsWindow(b.hwnd) and window_pid(b.hwnd) == b.pid
                    and win32gui.GetClassName(b.hwnd) == b.class_name):
                current = win32gui.GetWindowLong(b.hwnd, win32con.GWL_EXSTYLE)
                if current & flag:
                    win32gui.SetWindowLong(b.hwnd, win32con.GWL_EXSTYLE, current & ~flag)

    @_guarded
    def click_background(self, hwnd, x, y, button="left", count=1, element=None, abort_check=None):
        from . import background

        self._guard(hwnd, (x, y), abort_check)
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
        if self._uses_touch():
            return self._stroke(hwnd, path, abort_check)
        for p in path:
            self._guard(hwnd, p, abort_check)

        def sample(point):
            self._guard(hwnd, point, abort_check)
            self.show_cursor(point)

        result = background.drag_background(
            hwnd, x1, y1, x2, y2, lambda: self._guard(hwnd, None, abort_check), on_sample=sample
        )
        self._cursor = x2, y2
        self._guard(hwnd, None, abort_check)
        return result

    @_guarded
    def scroll_background_guarded(self, hwnd, x, y, dx, dy, abort_check):
        from . import background

        self._guard(hwnd, (x, y), abort_check)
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
            patterns=False,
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
            self.pointer.close()
