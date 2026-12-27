"""Click-through Windows pointer for workspace and MCP sessions.

Tracks real gesture samples, including MCP sessions with no Tk popup. Only
renders a separate layered window. Never modifies the Windows system cursor.
"""

from __future__ import annotations

import threading
import time
import uuid


def pointer_sprite():
    """A labelled cursor that remains identifiable without the floating bar."""
    from PIL import Image, ImageDraw, ImageFont

    from .annotations import CURSOR_H, CURSOR_W, cursor_frame_for

    arrow, _ = cursor_frame_for(0, 0.0, 1.0, 1.0)
    image = Image.new("RGBA", (CURSOR_W + 55, CURSOR_H))
    image.alpha_composite(arrow)
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("seguisb.ttf", 12)
    except OSError:
        font = ImageFont.load_default()
    draw.rounded_rectangle((46, 39, 113, 60), radius=10, fill="#10243c", outline="#ffd45e")
    draw.text((80, 49), "Bemtevi", fill="#fff3c4", font=font, anchor="mm")
    return image


class WorkspacePointer:
    def __init__(self, *, ttl: float = 3.0):
        self.ttl = ttl
        self.hwnd = 0
        self.frames = 0
        self.rendered = None
        self.error = None
        self._target = None
        self._ready = threading.Event()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None

    def show(self, point: tuple[int, int]):
        if self._stop.is_set():
            return
        self._target = point, time.monotonic() + self.ttl
        if self._thread is None:
            self._thread = threading.Thread(target=self._pump, name="bemtevi-agent-cursor", daemon=True)
            self._thread.start()
            self._ready.wait(2)
        self._wake.set()
        if self.error or not self._ready.is_set():
            raise RuntimeError("A seta da segunda tela não pôde ser mostrada") from self.error

    def hide(self):
        self._target = None
        self._wake.set()

    def close(self):
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(2)

    def _pump(self):
        import win32api
        import win32con as con
        import win32gui as gui

        from .annotations import (
            CURSOR_HX,
            CURSOR_HY,
            _LayeredSurface,
            _win32_layered_api,
            cursor_premultiplied_bgra,
        )
        from .winapi import enable_dpi_awareness

        def window_proc(hwnd, msg, wp, lp):
            if msg == con.WM_NCHITTEST:
                return con.HTTRANSPARENT
            if msg == con.WM_MOUSEACTIVATE:
                return con.MA_NOACTIVATEANDEAT
            return gui.DefWindowProc(hwnd, msg, wp, lp)

        cl = gui.WNDCLASS()
        cl.hInstance = win32api.GetModuleHandle(None)
        cl.lpszClassName = "BemteviPointer" + uuid.uuid4().hex
        cl.lpfnWndProc = window_proc
        surface = None
        registered = False
        try:
            enable_dpi_awareness()
            api = _win32_layered_api()
            if not api:
                raise RuntimeError("Janela em camadas indisponível")
            gui.RegisterClass(cl)
            registered = True
            image = pointer_sprite()
            sprite = cursor_premultiplied_bgra(image)
            self.hwnd = gui.CreateWindowEx(
                con.WS_EX_NOACTIVATE
                | con.WS_EX_TOPMOST
                | con.WS_EX_TOOLWINDOW
                | con.WS_EX_LAYERED
                | con.WS_EX_TRANSPARENT,
                cl.lpszClassName,
                "",
                con.WS_POPUP,
                0,
                0,
                image.width,
                image.height,
                0,
                0,
                cl.hInstance,
                None,
            )
            surface = _LayeredSurface(api, self.hwnd, image.width, image.height)
            while not self._stop.is_set():
                self._wake.clear()
                gui.PumpWaitingMessages()
                target = self._target
                if target is None or time.monotonic() >= target[1]:
                    if self.rendered is not None:
                        gui.ShowWindow(self.hwnd, con.SW_HIDE)
                        self.rendered = None
                elif target[0] != self.rendered:
                    point = target[0]
                    if not surface.update(sprite, point[0] - CURSOR_HX, point[1] - CURSOR_HY):
                        raise RuntimeError("Falha na atualização da seta")
                    if self.rendered is None:
                        gui.ShowWindow(self.hwnd, con.SW_SHOWNOACTIVATE)
                    self.rendered = point
                    self.frames += 1
                self._ready.set()
                self._wake.wait(0.035)
        except Exception as exc:
            self.error = exc
        finally:
            self._ready.set()
            if surface is not None:
                surface.destroy()
            if self.hwnd and gui.IsWindow(self.hwnd):
                gui.DestroyWindow(self.hwnd)
            if registered:
                gui.UnregisterClass(cl.lpszClassName, cl.hInstance)
            self.hwnd = 0
            self.rendered = None
