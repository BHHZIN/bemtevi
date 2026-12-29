"""Real Windows desktop backend: observe (capture + UIA) and low-level actions."""

from __future__ import annotations

import sys
import time

from . import act, windows
from .affinity import TargetUnavailable
from .documents import check_location, is_calc
from .privacy import protected, require_public
from .screen import (
    DEFAULT_JPEG_QUALITY,
    DEFAULT_MAX_WIDTH,
    capture_geometry,
    capture_screen,
    list_monitors,
    observation_region,
)
from .types import ElementInfo, Observation, WindowInfo
from .uia import enumerate_bound_elements, enumerate_window_elements, validate_element
from .winapi import (
    IS_WINDOWS,
    enable_dpi_awareness,
    foreground_hwnd,
    get_cursor_pos,
    process_elevated,
    self_elevated,
    window_pid,
)


class BaseDesktop:
    # True only for the real Windows backend: the executor uses this to hide the OS cursor
    # while borrowing the physical pointer for bemtevi's own cursor overlay (no-op in fakes).
    real_pointer = False

    def observe(
        self,
        *,
        private: bool = False,
        include_image: bool = True,
        include_elements: bool = True,
        max_width: int = DEFAULT_MAX_WIDTH,
        max_elements: int = 120,
        target_hwnd: int | None = None,
    ) -> Observation:  # pragma: no cover - interface
        raise NotImplementedError

    def restore_foreground(self, hwnd: int) -> bool:  # pragma: no cover - interface
        """Best-effort restore of the human's foreground window after a short focus steal."""
        return False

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
    real_pointer = True
    mcp_pointer = None
    # Only a local foreground session can unlock the system input primitives.
    # This is deliberately independent of the executor's fallback settings.
    shared_input_locked = True
    window_capture_only = False
    session_target = None
    session_input_guard = None
    session_input_still_safe = None

    def __init__(self, *, max_width: int = DEFAULT_MAX_WIDTH, max_elements: int = 120, quality: int = 72, cursor: bool = True):
        if not IS_WINDOWS:
            raise RuntimeError("WindowsDesktop requer Windows")
        enable_dpi_awareness()
        self.max_width = max_width
        self.max_elements = max_elements
        self.quality = quality
        self.cursor = cursor

    @staticmethod
    def has_foreground(hwnd: int) -> bool:
        return bool(hwnd) and foreground_hwnd() == hwnd

    @staticmethod
    def check_typing_focus(hwnd: int, expected: ElementInfo | None) -> None:
        from .background import _focused_hwnd
        from .uia import check_typing_focus

        check_typing_focus(hwnd, _focused_hwnd(hwnd), expected)

    @staticmethod
    def matches_target(target: WindowInfo) -> bool:
        live = windows.window_info(target.hwnd)
        return bool(
            live and live.rect == target.rect and live.class_name == target.class_name
            and live.process.casefold() == target.process.casefold()
            and (live.class_name != "SALFRAME" or live.title == target.title)
        )

    def check_document(self, target: WindowInfo) -> None:
        if not self.matches_target(target):
            raise RuntimeError("O documento mudou. Observe novamente.")
        if is_calc(target):
            from .uia import read_calc_location

            check_location(None, read_calc_location(target.hwnd))
            if not self.matches_target(target):
                raise RuntimeError("O documento mudou. Observe novamente.")

    @staticmethod
    def point_on_target(hwnd: int, x: int, y: int) -> bool:
        from .background import _point_on_window

        return _point_on_window(hwnd, x, y)

    # -- observation ---------------------------------------------------------
    def observe(
        self,
        *,
        private: bool = False,
        include_image: bool = True,
        include_elements: bool = True,
        max_width: int | None = None,
        max_elements: int | None = None,
        target_hwnd: int | None = None,
    ) -> Observation:
        if self.session_input_guard:
            self.session_input_guard()
            if self.session_target:
                hwnd, _pid = self.session_target
                if target_hwnd and target_hwnd != hwnd:
                    raise TargetUnavailable("The isolated input session is bound to another window.")
                target_hwnd, private = hwnd, True
        enable_dpi_awareness()
        mw = int(max_width or self.max_width)
        me = int(max_elements or self.max_elements)
        try:
            real_fg = windows.app_foreground_window()
        except Exception:
            real_fg = None
        if real_fg is None and not private:
            try:
                real_fg = windows.foreground_window()
            except Exception:
                real_fg = None
        fg = real_fg
        pinned = False
        pin_missing = False
        if target_hwnd:
            try:
                target = windows.window_info(int(target_hwnd))
            except Exception:
                target = None
            if target is not None:
                fg = target
                pinned = True
            else:
                pin_missing = True
        if fg:
            require_public(fg.process)
        if real_fg and protected(real_fg.process):
            real_fg = None
        owner = window_pid(fg.hwnd) if fg and (include_elements or self.window_capture_only) else None
        monitors = list_monitors()
        mon, crop = observation_region(
            None if private and pin_missing else fg, monitors, private=private, target_hwnd=target_hwnd
        )
        notes: list[str] = []
        if pin_missing:
            notes.append("janela fixada indisponível; usando o foreground atual")
        if private:
            notes.append("private mode: captura limitada ao retângulo visível da janela alvo")

        t0 = time.perf_counter()
        if self.window_capture_only:
            # Only the selected HWND, never overlapping windows or screen crops.
            import io

            from .workspace import window_pixels

            if not fg or pin_missing:
                raise TargetUnavailable("Nenhuma janela disponível. Escolha o alvo e observe novamente.")
            if not owner:
                raise TargetUnavailable("Não foi possível validar o processo da janela.")
            l, t, r, b = fg.rect
            cap, size = (l, t, r - l, b - t), (r - l, b - t)
            jpeg = None
            if include_image:
                buf = io.BytesIO()
                with window_pixels(fg.hwnd, fg.rect) as img:
                    img.save(buf, format="PNG", compress_level=2)
                jpeg = buf.getvalue()
        elif include_image:
            jpeg, size, cap = capture_screen(
                mon, crop, max_width=mw, cursor=self.cursor, quality=self.quality
            )
        else:
            jpeg = None
            size, cap = capture_geometry(mon, crop, mw)
        capture_ms = int((time.perf_counter() - t0) * 1000)

        t0 = time.perf_counter()
        elements: list[ElementInfo] = []
        if include_elements and fg is not None:
            if not owner or window_pid(fg.hwnd) != owner:
                raise TargetUnavailable("A janela mudou antes da leitura.")
            reader = enumerate_bound_elements if is_calc(fg) else enumerate_window_elements
            elements = reader(fg.hwnd, max_elements=me)
            if window_pid(fg.hwnd) != owner:
                raise TargetUnavailable("A janela mudou durante a leitura.")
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
        if self.window_capture_only:
            live = windows.window_info(fg.hwnd)
            if not live or live.process != fg.process or live.title != fg.title or live.rect != fg.rect or window_pid(fg.hwnd) != owner:
                raise TargetUnavailable("A janela mudou. Observe novamente.")
            wins = [fg]
        else:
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
            image_mime="image/png" if self.window_capture_only else "image/jpeg",
            elements=elements,
            windows=[w for w in wins if not protected(w.process)],
            foreground=fg,
            capture_ms=capture_ms,
            uia_ms=uia_ms,
            private=self.window_capture_only or (private and crop is not None),
            notes=notes,
            human_foreground=None if self.window_capture_only else real_fg,
            pinned=pinned,
        )

    def cursor_pos(self) -> tuple[int, int]:
        return get_cursor_pos()

    def set_cursor_pos(self, x: int, y: int) -> bool:
        if not IS_WINDOWS or self.shared_input_locked:
            return False
        try:
            if self.session_input_guard:
                self.session_input_guard()
                if self.session_target and not self.point_on_target(self.session_target[0], x, y):
                    return False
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
    def _with_passthrough(self, fn):
        """Run a pointer/keyboard action with the floating popup click-through, then restore it."""
        if self.shared_input_locked:
            raise PermissionError("Mouse e teclado físicos bloqueados nesta sessão.")
        if self.session_input_guard:
            self.session_input_guard()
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
        if self.session_target:
            return self.stroke(self.session_target[0], [(x1, y1), (x2, y2)], abort_check)[0]
        return self._with_passthrough(
            lambda: act.drag_at(int(x1), int(y1), int(x2), int(y2), duration_ms=int(duration_ms), abort_check=abort_check)
        )

    def stroke(self, hwnd, points, abort_check=None):
        if not self.session_input_guard or not self.session_target or self.session_target[0] != hwnd:
            return False, "Continuous physical paths require an exact authorized isolated input session."
        from .workspace import stroke_points

        path = stroke_points(points)

        def check(point):
            if (abort_check and abort_check()) or not self.session_input_still_safe():
                raise InterruptedError("Isolated input interrupted")
            if not self.point_on_target(hwnd, *point):
                raise TargetUnavailable("Stroke point left the bound window.")

        ok = self._with_passthrough(lambda: act.stroke_path(path, check=check))
        return ok, "Isolated-session path delivered"

    def scroll(self, x: int, y: int, dx: int = 0, dy: int = 0) -> None:
        return self._with_passthrough(lambda: act.scroll_at(int(x), int(y), int(dx), int(dy)))

    def type_text(self, text: str, interval_s: float | None = None, abort_check=None) -> int:
        return self._with_passthrough(lambda: act.type_text(text, interval_s=interval_s, abort_check=abort_check))

    def press(self, keys: str) -> None:
        return self._with_passthrough(lambda: act.press_combo(keys))

    def press_guarded(self, keys: str, abort_check) -> None:
        self._with_passthrough(lambda: act.press_combo(keys, abort_check=abort_check))

    def scroll_guarded(self, x: int, y: int, dx: int, dy: int, abort_check) -> None:
        self._with_passthrough(lambda: act.scroll_at(x, y, dx, dy, abort_check=abort_check))

    def scroll_background_guarded(self, hwnd: int, x: int, y: int, dx: int, dy: int, abort_check):
        from . import background

        return background.scroll_background(hwnd, x, y, dx, dy, abort_check=abort_check)

    def focus_hwnd(self, hwnd: int) -> bool:
        if self.shared_input_locked:
            return False
        if self.session_input_guard:
            self.session_input_guard()
            if self.session_target and self.session_target[0] != hwnd:
                return False
        return windows.bring_to_front(int(hwnd))

    def restore_foreground(self, hwnd: int) -> bool:
        if self.shared_input_locked:
            return False
        if self.session_input_guard:
            self.session_input_guard()
            if self.session_target and self.session_target[0] != hwnd:
                return False
        return windows.restore_foreground(int(hwnd))

    # -- background mode: UIA patterns + window messages, cursor stays where the human left it -----
    def click_background(self, hwnd: int, x: int, y: int, button: str = "left", count: int = 1, element=None, abort_check=None) -> tuple[bool, str]:
        from . import background

        return background.click_background(
            hwnd, x, y, button, count, element, abort_check, patterns=not self.shared_input_locked
        )

    def drag_background(self, hwnd: int, x1: int, y1: int, x2: int, y2: int, abort_check=None) -> tuple[bool, str]:
        from . import background

        return background.drag_background(
            hwnd, x1, y1, x2, y2, abort_check,
            on_sample=self.mcp_pointer.show if self.mcp_pointer else None,
        )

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
        if self.shared_input_locked:
            return False, "Abrir outro aplicativo pode tomar o foco. Selecione uma janela existente."
        if self.session_input_guard:
            self.session_input_guard()
            if self.session_target:
                return False, "The isolated input session is bound to one exact window."
        return windows.open_target(target)

    def list_windows(self, limit: int = 20) -> list[WindowInfo]:
        return [w for w in windows.list_windows(limit) if not protected(w.process)]

    def foreground(self) -> WindowInfo | None:
        fg = windows.foreground_window()
        return fg if fg and not protected(fg.process) else None


def create_desktop(
    *,
    fake: bool = False,
    max_width: int = DEFAULT_MAX_WIDTH,
    max_elements: int = 120,
    quality: int = DEFAULT_JPEG_QUALITY,
    cursor: bool = True,
    platform: str | None = None,
) -> BaseDesktop:
    """Pick the desktop backend for the running platform.

    win32 -> WindowsDesktop, darwin -> DarwinDesktop, linux/linux2 -> LinuxDesktop (both
    lazy imports: pyobjc/X11 are only needed there), anything else -> FakeDesktop.
    ``platform`` is a test seam; it defaults to ``sys.platform`` at call time.
    """
    if fake:
        from .fake import FakeDesktop

        return FakeDesktop()
    plat = sys.platform if platform is None else str(platform)
    if plat == "win32":
        return WindowsDesktop(max_width=max_width, max_elements=max_elements, quality=quality, cursor=cursor)
    if plat == "darwin":
        from .macos import DarwinDesktop

        return DarwinDesktop(max_width=max_width, max_elements=max_elements, quality=quality, cursor=cursor)
    if plat in ("linux", "linux2"):
        from .linux import LinuxDesktop

        return LinuxDesktop(max_width=max_width, max_elements=max_elements, quality=quality, cursor=cursor)
    from .fake import FakeDesktop

    return FakeDesktop()
