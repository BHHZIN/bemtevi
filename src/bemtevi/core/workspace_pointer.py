"""Click-through Windows pointer for workspace and MCP sessions.

Tracks real gesture samples, including MCP sessions with no Tk popup. Only
renders a separate layered window. Never modifies the Windows system cursor.
"""

from __future__ import annotations

import threading
import time
import uuid

_CLIENT_LABELS = {
    "codex": "Codex", "codex-mcp-client": "Codex", "codex_cli_rs": "Codex",
    "codex-desktop": "Codex", "codex_app_server": "Codex",
    "hermes": "Hermes", "hermes-agent": "Hermes", "hermes-bemtevi-plugin": "Hermes",
    "opencode": "OpenCode", "opencode-bemtevi": "OpenCode",
    "claude-code": "Claude", "claude": "Claude", "claude-desktop": "Claude",
}

_FRAME_INTERVAL = 1.0 / 60


def client_label(name: str) -> str:
    """Untrusted handshake data is mapped to fixed display names only."""
    return _CLIENT_LABELS.get(name.casefold(), "Bemtevi") if isinstance(name, str) else "Bemtevi"


def pointer_sprite(slot: int = 0, client: str = ""):
    """A labelled cursor that remains identifiable without the floating bar."""
    from PIL import Image, ImageDraw, ImageFont

    from .annotations import CURSOR_H, CURSOR_W, cursor_frame_for

    arrow, _ = cursor_frame_for(0, 0.0, 1.0, 1.0)
    host = _CLIENT_LABELS.get(client.casefold()) if not slot else None
    image = Image.new("RGBA", (CURSOR_W + (81 if host else 55), CURSOR_H))
    image.alpha_composite(arrow)
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("seguisb.ttf", 12)
    except OSError:
        font = ImageFont.load_default()
    color = ("#ffd45e", "#60efff", "#ff9ac8", "#9cef92", "#c6adff")[slot]
    right = image.width - 2
    draw.rounded_rectangle((46, 39, right, 60), radius=10, fill="#10243c", outline=color)
    draw.text(
        ((46 + right) // 2, 49),
        f"BT {slot}" if slot else f"BT · {host}" if host else "Bemtevi",
        fill=color if slot else "#fff3c4",
        font=font,
        anchor="mm",
    )
    return image


class WorkspacePointer:
    def __init__(self, *, ttl: float = 30.0):
        self.ttl = ttl
        self.slot = 0
        self.client = ""
        self.hwnd = 0
        self.frames = 0
        self.rendered = None
        self.error = None
        self._target = None
        self._ready = threading.Event()
        self._visible = threading.Event()
        self._shown_at = 0.0
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None

    def identify(self, name: str):
        # One stdio connection owns this pointer. Do not expose arbitrary
        # client-supplied strings, tool arguments or window titles on screen.
        if self._thread is None and not self.slot and isinstance(name, str) and name.casefold() in _CLIENT_LABELS:
            self.client = name.casefold()

    def show(self, point: tuple[int, int]):
        if self._stop.is_set():
            raise RuntimeError("A seta do Bemtevi foi encerrada")
        previous = self._target
        self._target = point, time.monotonic() + self.ttl
        if self._thread is None:
            self._thread = threading.Thread(target=self._pump, name="bemtevi-agent-cursor", daemon=True)
            self._thread.start()
            self._ready.wait(2)
        if previous is None or previous[0] != point or not self._visible.is_set():
            self._wake.set()
        if self.error or not self._ready.is_set() or not (self._visible.is_set() or self._visible.wait(1)):
            raise RuntimeError("A seta do Bemtevi não pôde ser mostrada") from self.error

    def hide(self):
        self._target = None
        self._visible.clear()
        self._wake.set()

    def close(self):
        # A one-shot CLI command can end before the compositor showed even
        # one frame. Leave the non-activating marker visible briefly on exit.
        if self._visible.is_set():
            self._stop.wait(max(0.0, .45 - (time.monotonic() - self._shown_at)))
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
            image = pointer_sprite(self.slot, self.client)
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
            next_frame = 0.0
            while not self._stop.is_set():
                self._wake.clear()
                gui.PumpWaitingMessages()
                target = self._target
                now = time.monotonic()
                wait = 0.035
                if target is None or now >= target[1]:
                    self._visible.clear()
                    next_frame = 0.0
                    if self.rendered is not None:
                        gui.ShowWindow(self.hwnd, con.SW_HIDE)
                        self.rendered = None
                elif target[0] != self.rendered or not self._visible.is_set():
                    # Touch can produce more than 100 samples per second. Keep
                    # the newest visual position without uploading the same
                    # layered bitmap to the compositor on every input frame.
                    if self._visible.is_set() and now < next_frame:
                        wait = min(wait, next_frame - now)
                    else:
                        point = target[0]
                        if not surface.update(sprite, point[0] - CURSOR_HX, point[1] - CURSOR_HY):
                            raise RuntimeError("Falha na atualização da seta")
                        if not self._visible.is_set():
                            gui.ShowWindow(self.hwnd, con.SW_SHOWNOACTIVATE)
                            gui.SetWindowPos(self.hwnd, con.HWND_TOPMOST, 0, 0, 0, 0,
                                             con.SWP_NOACTIVATE | con.SWP_NOSIZE | con.SWP_NOMOVE)
                            if not gui.IsWindowVisible(self.hwnd):
                                raise RuntimeError("O Windows ocultou a seta do Bemtevi")
                            self._shown_at = time.monotonic()
                            self._visible.set()
                        self.rendered = point
                        self.frames += 1
                        next_frame = time.monotonic() + _FRAME_INTERVAL
                self._ready.set()
                self._wake.wait(wait)
        except Exception as exc:
            self.error = exc
        finally:
            self._visible.clear()
            self._ready.set()
            if surface is not None:
                surface.destroy()
            if self.hwnd and gui.IsWindow(self.hwnd):
                gui.DestroyWindow(self.hwnd)
            if registered:
                gui.UnregisterClass(cl.lpszClassName, cl.hInstance)
            self.hwnd = 0
            self.rendered = None
