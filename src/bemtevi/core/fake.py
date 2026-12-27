"""Simulated desktop: offline tests, `fake:demo` provider and `--client fake` demos."""

from __future__ import annotations

import io
import time
from typing import Any

from .desktop import BaseDesktop
from .types import ElementInfo, Observation, WindowInfo
from .uia import TypingBlocked


def _demo_jpeg() -> bytes:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (1280, 720), (24, 26, 32))
    d = ImageDraw.Draw(img)
    d.rectangle((60, 40, 1220, 680), outline=(90, 96, 112), width=2, fill=(32, 35, 43))
    d.rectangle((80, 110, 1200, 600), outline=(255, 176, 0), width=2, fill=(18, 20, 26))
    d.rectangle((1000, 615, 1080, 660), outline=(120, 200, 140), width=2)
    d.rectangle((1100, 615, 1190, 660), outline=(230, 120, 120), width=2)
    d.rectangle((80, 615, 320, 660), outline=(180, 180, 180), width=2)
    d.rectangle((860, 615, 980, 660), outline=(230, 120, 120), width=2)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=70)
    return buf.getvalue()


class FakeDesktop(BaseDesktop):
    """A tiny deterministic desktop used by tests and offline demos."""

    def __init__(self, width: int = 1280, height: int = 720, *, monitors: list[dict[str, Any]] | None = None):
        self.width = width
        self.height = height
        self.monitors = (
            list(monitors)
            if monitors
            else [{"left": 0, "top": 0, "width": width, "height": height, "is_primary": True}]
        )
        self.text = ""
        self.calls: list[tuple[Any, ...]] = []
        self.opened: list[str] = []
        self.focused_id = 2
        self.foreground_hwnd = 101
        self.cursor = (640, 360)
        self.private_observations = 0
        self._img: bytes | None = None
        self._elements = [
            ElementInfo(1, "WindowControl", "Demo — Bloco de Notas", (60, 40, 1220, 680), depth=0, runtime_id="101"),
            ElementInfo(2, "EditControl", "Editor de texto", (80, 110, 1200, 600), focused=True, runtime_id="102"),
            ElementInfo(3, "ButtonControl", "Salvar", (1000, 615, 1080, 660), runtime_id="103"),
            ElementInfo(4, "ButtonControl", "Enviar", (1100, 615, 1190, 660), runtime_id="104"),
            ElementInfo(5, "EditControl", "Senha", (80, 615, 320, 660), password=True, runtime_id="105"),
            ElementInfo(6, "ButtonControl", "Excluir tudo", (860, 615, 980, 660), runtime_id="106"),
        ]
        self.windows = [
            WindowInfo(
                hwnd=101,
                title="Demo — Bloco de Notas",
                process="fakeapp.exe",
                class_name="FakeWindow",
                rect=(60, 40, 1220, 680),
                foreground=True,
            )
        ]

    def _public_elements(self) -> list[ElementInfo]:
        out = []
        for el in self._elements:
            e = ElementInfo(**{**el.__dict__})
            e.focused = el.id == self.focused_id
            out.append(e)
        return out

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
        if include_image:
            if self._img is None:
                self._img = _demo_jpeg()
            img = self._img
        else:
            img = None
        if private:
            self.private_observations += 1
        real_fg = self.foreground() if self.foreground_hwnd else None
        target = None
        if target_hwnd:
            target = next((w for w in self.windows if int(w.hwnd) == int(target_hwnd)), None)
        fg = target or real_fg
        pinned = target is not None
        mon = self.monitors[0]
        if fg is not None:
            r = fg.rect
            cx, cy = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
            for m in self.monitors:
                ml, mt, mw, mh = int(m["left"]), int(m["top"]), int(m["width"]), int(m["height"])
                if ml <= cx < ml + mw and mt <= cy < mt + mh:
                    mon = m
                    break
        capture = (int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"]))
        size = (capture[2], capture[3])
        elements = self._public_elements() if include_elements else []
        wins = [w for w in self.windows if w.hwnd == fg.hwnd] if fg is not None else []
        notes = ["fake desktop"]
        if private:
            notes.append("private mode: só a janela em foco é capturada")
        if target_hwnd and target is None:
            notes.append("janela fixada indisponível; usando o foreground atual")
        return Observation(
            created_at=time.time(),
            monitor=capture,
            capture=capture,
            image_size=size,
            image=img,
            elements=elements,
            windows=wins or self.windows,
            foreground=fg,
            capture_ms=0,
            uia_ms=0,
            private=bool(private),
            notes=notes,
            human_foreground=real_fg,
            pinned=pinned,
        )

    def cursor_pos(self) -> tuple[int, int]:
        return self.cursor

    def set_cursor_pos(self, x: int, y: int) -> bool:
        self.cursor = (int(x), int(y))
        self.calls.append(("set_cursor", int(x), int(y)))
        return True

    def mon_rect(self) -> tuple[int, int, int, int]:
        return (0, 0, self.width, self.height)

    def target_elevated(self, obs: Observation) -> bool:
        return False

    def validate_element(self, hwnd: int, el: ElementInfo) -> bool:
        return any(e.id == el.id and e.name == el.name and e.role == el.role for e in self._elements)

    def move(self, x: int, y: int, duration_ms: int = 140, abort_check=None) -> bool:
        if abort_check is not None and abort_check():
            return False
        self.calls.append(("move", int(x), int(y)))
        return True

    def click(self, x: int, y: int, button: str = "left", count: int = 1, duration_ms: int = 140, abort_check=None) -> bool:
        if abort_check is not None and abort_check():
            return False
        self.calls.append(("click", int(x), int(y), button, int(count)))
        hits = [e for e in self._elements if e.rect[0] <= x <= e.rect[2] and e.rect[1] <= y <= e.rect[3]]
        if hits:
            el = min(hits, key=lambda e: e.area)
            if el.role == "ButtonControl":
                if el.name == "Salvar":
                    self.calls.append(("saved", self.text))
                    self.focused_id = 1
                elif el.name == "Enviar":
                    self.calls.append(("sent", self.text))
            elif el.role == "EditControl":
                self.focused_id = el.id
        return True

    def drag(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 320, abort_check=None) -> bool:
        if abort_check is not None and abort_check():
            return False
        self.calls.append(("drag", int(x1), int(y1), int(x2), int(y2)))
        return True

    def scroll(self, x: int, y: int, dx: int, dy: int) -> None:
        self.calls.append(("scroll", int(x), int(y), int(dx), int(dy)))

    def check_typing_focus(self, hwnd: int, expected: ElementInfo | None) -> None:
        current = next((e for e in self._elements if e.id == self.focused_id), None)
        if current and current.password:
            raise TypingBlocked()
        if expected and self.focused_id != expected.id:
            raise TypingBlocked(password=False)

    def type_text(self, text: str, interval_s: float | None = None, abort_check=None) -> int:
        text = str(text or "")
        if not text:
            return 0
        sent = 0
        for _ch in text:
            if abort_check is not None and abort_check():
                break
            self.check_typing_focus(self.foreground_hwnd, None)
            sent += 1
        if sent <= 0:
            return 0
        typed = text if sent == len(text) else text[:sent]
        self.calls.append(("type", typed))
        if self.focused_id == 2:
            self.text += typed
        return sent

    def press(self, keys: str) -> None:
        self.calls.append(("press", keys))

    def focus_hwnd(self, hwnd: int) -> bool:
        self.calls.append(("focus", int(hwnd)))
        if any(w.hwnd == hwnd for w in self.windows):
            self.foreground_hwnd = hwnd
            for w in self.windows:
                w.foreground = w.hwnd == hwnd
            return True
        return False

    def restore_foreground(self, hwnd: int) -> bool:
        self.calls.append(("restore_fg", int(hwnd)))
        if any(w.hwnd == hwnd for w in self.windows):
            self.foreground_hwnd = int(hwnd)
            for w in self.windows:
                w.foreground = w.hwnd == int(hwnd)
            return True
        return False

    def open(self, target: str) -> tuple[bool, str]:
        self.calls.append(("open", target))
        self.opened.append(target)
        return True, f"abrindo {target}"

    # -- background mode (simulated: records bg_* calls instead of moving the cursor) -------------
    def _bg_click_effect(self, x: int, y: int) -> None:
        hits = [e for e in self._elements if e.rect[0] <= x <= e.rect[2] and e.rect[1] <= y <= e.rect[3]]
        if not hits:
            return
        el = min(hits, key=lambda e: e.area)
        if el.role == "ButtonControl":
            if el.name == "Salvar":
                self.calls.append(("saved", self.text))
                self.focused_id = 1
            elif el.name == "Enviar":
                self.calls.append(("sent", self.text))
        elif el.role == "EditControl":
            self.focused_id = el.id

    def click_background(self, hwnd: int, x: int, y: int, button: str = "left", count: int = 1, element=None, abort_check=None) -> tuple[bool, str]:
        if abort_check is not None and abort_check():
            return False, "background interrompido"
        self.calls.append(("bg_click", int(hwnd), int(x), int(y), button, int(count)))
        self._bg_click_effect(int(x), int(y))
        return True, "fake background"

    def drag_background(self, hwnd: int, x1: int, y1: int, x2: int, y2: int, abort_check=None) -> tuple[bool, str]:
        if abort_check is not None and abort_check():
            return False, "background interrompido"
        self.calls.append(("bg_drag", int(hwnd), int(x1), int(y1), int(x2), int(y2)))
        return True, "fake background"

    def scroll_background(self, hwnd: int, x: int, y: int, dx: int, dy: int) -> tuple[bool, str]:
        self.calls.append(("bg_scroll", int(hwnd), int(x), int(y), int(dx), int(dy)))
        return True, "fake background"

    def type_background(self, hwnd: int, text: str, element=None, abort_check=None) -> tuple[bool, str]:
        if abort_check is not None and abort_check():
            return False, "background interrompido"
        target_id = int(getattr(element, "id", 0) or 0) if element is not None else int(self.focused_id)
        if getattr(element, "password", False) or any(e.id == target_id and e.password for e in self._elements):
            raise TypingBlocked()
        self.calls.append(("bg_type", int(hwnd), str(text), target_id))
        if target_id == 2:
            self.text += text
        return True, "fake background"

    def press_background(self, hwnd: int, keys: str, abort_check=None) -> tuple[bool, str]:
        self.calls.append(("bg_press", int(hwnd), str(keys)))
        return True, "fake background"

    def list_windows(self, limit: int = 20) -> list[WindowInfo]:
        return list(self.windows[:limit])

    def foreground(self) -> WindowInfo | None:
        for w in self.windows:
            if w.hwnd == self.foreground_hwnd:
                return w
        return None
