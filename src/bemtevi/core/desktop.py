"""Real Windows desktop backend: observe (capture + UIA) and low-level actions."""

from __future__ import annotations

import time

from . import act, windows
from .screen import DEFAULT_MAX_WIDTH, capture_screen, list_monitors, monitor_for_rect
from .types import ElementInfo, Observation, WindowInfo
from .uia import enumerate_window_elements, validate_element
from .winapi import (
    IS_WINDOWS,
    enable_dpi_awareness,
    get_cursor_pos,
    process_elevated,
    self_elevated,
    window_pid,
)


class BaseDesktop:
    def observe(
        self,
        *,
        private: bool = False,
        include_image: bool = True,
        include_elements: bool = True,
        max_width: int = DEFAULT_MAX_WIDTH,
        max_elements: int = 120,
    ) -> Observation:  # pragma: no cover - interface
        raise NotImplementedError

    def cursor_pos(self) -> tuple[int, int]:  # pragma: no cover
        return (0, 0)

    def set_cursor_pos(self, x: int, y: int) -> bool:  # pragma: no cover
        """Restore the physical pointer after an own-cursor fallback."""
        return False

    def mon_rect(self) -> tuple[int, int, int, int]:  # pragma: no cover
        return (0, 0, 1920, 1080)

    def target_elevated(self, obs: Observation) -> bool:  # pragma: no cover
        return False

    def validate_element(self, hwnd: int, el: ElementInfo) -> bool:  # pragma: no cover
        return True

    def move(self, x: int, y: int, duration_ms: int = 140, abort_check=None) -> bool:  # pragma: no cover
        raise NotImplementedError

    def click(self, x: int, y: int, button: str = "left", count: int = 1, duration_ms: int = 140, abort_check=None) -> bool:  # pragma: no cover
        raise NotImplementedError

    def drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 320, abort_check=None) -> bool:  # pragma: no cover
        raise NotImplementedError

    def scroll(self, x: int, y: int, dx: int, dy: int) -> None:  # pragma: no cover
        raise NotImplementedError

    def type_text(self, text: str, interval_s: float | None = None, abort_check=None) -> None:  # pragma: no cover
        raise NotImplementedError

    def press(self, keys: str) -> None:  # pragma: no cover
        raise NotImplementedError

    def focus_hwnd(self, hwnd: int) -> bool:  # pragma: no cover
        raise NotImplementedError

    # -- background mode (act without moving the physical cursor; best-effort) ----------------
    def click_background(
        self, hwnd: int, x: int, y: int, button: str = "left", count: int = 1, element=None, abort_check=None
    ) -> tuple[bool, str]:  # pragma: no cover
        return False, "background não suportado neste desktop"

    def drag_background(self, hwnd: int, x1: int, y1: int, x2: int, y2: int, abort_check=None) -> tuple[bool, str]:  # pragma: no cover
        return False, "background não suportado neste desktop"

    def scroll_background(self, hwnd: int, x: int, y: int, dx: int, dy: int) -> tuple[bool, str]:  # pragma: no cover
        return False, "background não suportado neste desktop"

    def type_background(self, hwnd: int, text: str, element=None, abort_check=None) -> tuple[bool, str]:  # pragma: no cover
        return False, "background não suportado neste desktop"

    def press_background(self, hwnd: int, keys: str, abort_check=None) -> tuple[bool, str]:  # pragma: no cover
        return False, "background não suportado neste desktop"

    def open(self, target: str) -> tuple[bool, str]:  # pragma: no cover
        raise NotImplementedError

    def list_windows(self, limit: int = 20) -> list[WindowInfo]:  # pragma: no cover
        return []

    def foreground(self) -> WindowInfo | None:  # pragma: no cover
        return None


class WindowsDesktop(BaseDesktop):
    def __init__(self, *, max_width: int = DEFAULT_MAX_WIDTH, max_elements: int = 120, quality: int = 72, cursor: bool = True):
        if not IS_WINDOWS:
            raise RuntimeError("WindowsDesktop requer Windows")
        enable_dpi_awareness()
        self.max_width = max_width
        self.max_elements = max_elements
        self.quality = quality
        self.cursor = cursor

    # -- observation ---------------------------------------------------------
    def observe(
        self,
        *,
        private: bool = False,
        include_image: bool = True,
        include_elements: bool = True,
        max_width: int | None = None,
        max_elements: int | None = None,
    ) -> Observation:
        enable_dpi_awareness()
        mw = int(max_width or self.max_width)
        me = int(max_elements or self.max_elements)
        try:
            fg = windows.app_foreground_window()
        except Exception:
            fg = windows.foreground_window()
        monitors = list_monitors()
        mon = monitor_for_rect(fg.rect if fg and fg.rect[2] - fg.rect[0] >= 80 else None, monitors)
        notes: list[str] = []

        crop = None
        if private and fg is not None:
            l, t, r, b = fg.rect
            if r - l >= 80 and b - t >= 60:
                crop = (l, t, r - l, b - t)
                notes.append("private mode: só a janela em foco é capturada")
            else:
                notes.append("private mode: janela em foco sem retângulo válido; capturando o monitor")

        t0 = time.perf_counter()
        if include_image:
            jpeg, size, cap = capture_screen(
                mon, crop, max_width=mw, cursor=self.cursor, quality=self.quality
            )
        else:
            ml, mt, mwid, mhei = mon["left"], mon["top"], mon["width"], mon["height"]
            exists = crop is not None and abs(crop[2] - mwid) < 4 and abs(crop[3] - mhei) < 4
            cw, ch = (crop[2], crop[3]) if exists and crop else (mwid, mhei)
            cl, ct = (crop[0], crop[1]) if exists and crop else (ml, mt)
            scale = min(1.0, mw / cw) if cw else 1.0
            jpeg, size, cap = None, (max(1, round(cw * scale)), max(1, round(ch * scale))), (cl, ct, cw, ch)
        capture_ms = int((time.perf_counter() - t0) * 1000)

        t0 = time.perf_counter()
        elements: list[ElementInfo] = []
        if include_elements and fg is not None:
            elements = enumerate_window_elements(fg.hwnd, max_elements=me)
            if private:
                cl, ct, cw, ch = cap
                cr, cb = cl + cw, ct + ch
                pruned = []
                for el in elements:
                    l, t, r, b = el.rect
                    # keep root window and anything intersecting the capture rect
                    if (el.depth == 0) or (l < cr and r > cl and t < cb and b > ct):
                        pruned.append(el)
                elements = pruned
        uia_ms = int((time.perf_counter() - t0) * 1000)

        wins: list[WindowInfo] = []
        try:
            own = windows.own_ui_pids()
            wins = windows.list_windows(limit=12, exclude_pids=own)
        except Exception:
            try:
                wins = windows.list_windows(limit=12)
            except Exception:
                wins = []

        if fg is not None and fg.process and fg.process != "?":
            elev = process_elevated(window_pid(fg.hwnd))
            if elev and not self_elevated():
                notes.append("janela em foco é elevada; ações serão bloqueadas pela política (UIPI)")

        return Observation(
            created_at=time.time(),
            monitor=(mon["left"], mon["top"], mon["width"], mon["height"]),
            capture=cap,
            image_size=size,
            image=jpeg,
            elements=elements,
            windows=wins,
            foreground=fg,
            capture_ms=capture_ms,
            uia_ms=uia_ms,
            private=private and crop is not None,
            notes=notes,
        )

    def cursor_pos(self) -> tuple[int, int]:
        return get_cursor_pos()

    def set_cursor_pos(self, x: int, y: int) -> bool:
        if not IS_WINDOWS:
            return False
        try:
            import ctypes

            return bool(ctypes.windll.user32.SetCursorPos(int(x), int(y)))
        except Exception:
            return False

    def mon_rect(self) -> tuple[int, int, int, int]:
        mons = list_monitors()
        if not mons:
            return (0, 0, 1920, 1080)
        m = mons[0]
        return (m["left"], m["top"], m["width"], m["height"])

    def target_elevated(self, obs: Observation) -> bool:
        fg = obs.foreground
        if fg is None:
            return False
        elev = process_elevated(window_pid(fg.hwnd))
        return bool(elev) and not self_elevated()

    def validate_element(self, hwnd: int, el: ElementInfo) -> bool:
        return validate_element(hwnd, el)

    # -- actions -------------------------------------------------------------
    @staticmethod
    def _with_passthrough(fn):
        """Run a pointer/keyboard action with the floating popup click-through, then restore it."""
        try:
            windows.set_popup_clickthrough(True)
        except Exception:
            pass
        try:
            return fn()
        finally:
            try:
                windows.set_popup_clickthrough(False)
            except Exception:
                pass

    def move(self, x: int, y: int, duration_ms: int = 140, abort_check=None) -> bool:
        return self._with_passthrough(lambda: act.smooth_move(int(x), int(y), int(duration_ms), abort_check))

    def click(self, x: int, y: int, button: str = "left", count: int = 1, duration_ms: int = 140, abort_check=None) -> bool:
        return self._with_passthrough(
            lambda: act.click_at(int(x), int(y), button, count, duration_ms=int(duration_ms), abort_check=abort_check)
        )

    def drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 320, abort_check=None) -> bool:
        return self._with_passthrough(
            lambda: act.drag_at(int(x1), int(y1), int(x2), int(y2), duration_ms=int(duration_ms), abort_check=abort_check)
        )

    def scroll(self, x: int, y: int, dx: int = 0, dy: int = 0) -> None:
        return self._with_passthrough(lambda: act.scroll_at(int(x), int(y), int(dx), int(dy)))

    def type_text(self, text: str, interval_s: float | None = None, abort_check=None) -> None:
        return self._with_passthrough(lambda: act.type_text(text, interval_s=interval_s, abort_check=abort_check))

    def press(self, keys: str) -> None:
        return self._with_passthrough(lambda: act.press_combo(keys))

    def focus_hwnd(self, hwnd: int) -> bool:
        return windows.bring_to_front(int(hwnd))

    # -- background mode: UIA patterns + window messages, cursor stays where the human left it -----
    def click_background(self, hwnd: int, x: int, y: int, button: str = "left", count: int = 1, element=None, abort_check=None) -> tuple[bool, str]:
        from . import background

        return background.click_background(hwnd, x, y, button, count, element, abort_check)

    def drag_background(self, hwnd: int, x1: int, y1: int, x2: int, y2: int, abort_check=None) -> tuple[bool, str]:
        from . import background

        return background.drag_background(hwnd, x1, y1, x2, y2, abort_check)

    def scroll_background(self, hwnd: int, x: int, y: int, dx: int, dy: int) -> tuple[bool, str]:
        from . import background

        return background.scroll_background(hwnd, x, y, dx, dy)

    def type_background(self, hwnd: int, text: str, element=None, abort_check=None) -> tuple[bool, str]:
        from . import background

        return background.type_background(hwnd, text, element, abort_check)

    def press_background(self, hwnd: int, keys: str, abort_check=None) -> tuple[bool, str]:
        from . import background

        return background.press_background(hwnd, keys, abort_check)

    def open(self, target: str) -> tuple[bool, str]:
        return windows.open_target(target)

    def list_windows(self, limit: int = 20) -> list[WindowInfo]:
        return windows.list_windows(limit)

    def foreground(self) -> WindowInfo | None:
        return windows.foreground_window()
