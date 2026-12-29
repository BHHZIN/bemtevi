"""Read-only, click-through preview for synthetic benchmark windows on a second display."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


class Witness:
    """Sample only the test HWND, its owned dialog, and the agent's pointer position."""

    def __init__(self, hwnd, pid, title, root: Path | None):
        self.hwnd, self.pid, self.title, self.root = hwnd, pid, title, root
        self.done = threading.Event()
        self.samples = self.pointer = self.frames = self.skipped = 0
        self.points = set()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def sample(self):
        import win32gui as g
        import win32process as process

        from bemtevi.core.annotations import CURSOR_HX, CURSOR_HY
        from bemtevi.core.workspace import window_pixels
        from bemtevi.core.workspace_pointer import pointer_sprite

        def owned(h):
            return g.IsWindow(h) and process.GetWindowThreadProcessId(h)[1] == self.pid

        if not owned(self.hwnd):
            raise RuntimeError("The benchmark application has closed")
        outer = g.GetWindowRect(self.hwnd)
        with window_pixels(self.hwnd, outer) as pic:
            screen = pic.convert("RGB")
        popup = g.GetWindow(self.hwnd, 6)
        if popup and popup != self.hwnd and owned(popup) and g.IsWindowVisible(popup):
            if g.GetWindow(popup, 4) == self.hwnd:
                bounds = g.GetWindowRect(popup)
                with window_pixels(popup, bounds) as dialog:
                    screen.paste(dialog, (bounds[0]-outer[0], bounds[1]-outer[1]))
        pointers = []

        def inspect(h, _):
            if g.IsWindowVisible(h) and g.GetClassName(h).startswith("BemteviPointer"):
                pointers.append(g.GetWindowRect(h))
            return True

        g.EnumWindows(inspect, None)
        self.samples += 1
        if pointers:
            self.pointer += 1
            l, t, _, _ = pointers[0]
            self.points.add((l+CURSOR_HX, t+CURSOR_HY))
            sprite = pointer_sprite(client="codex")
            screen.paste(sprite, (l-outer[0], t-outer[1]), sprite)
        if not owned(self.hwnd):
            raise RuntimeError("Test window ownership changed")
        return screen

    def run(self):
        from pokelegacy_bench import input_desktop_name

        while not self.done.wait(.11):
            try:
                if input_desktop_name() != "Default":
                    break
                frame = self.sample()
                if self.root is not None:
                    # Atomic, bounded mailbox: only the most recent frame survives.
                    file = self.root / "view.tmp"
                    frame.save(file, "BMP")
                    os.replace(file, self.root/"view.bmp")
                    self.frames += 1
            except Exception:
                self.skipped += 1

    def __enter__(self):
        if self.root is not None:
            (self.root/"current.json").write_text(json.dumps({"title": self.title, "started": time.time()}))
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.done.set()
        self.thread.join(timeout=2)

    def metrics(self):
        return {"samples": self.samples, "visible_pointer": self.pointer, "distinct_positions": len(self.points),
                "missed": self.skipped, "delivered": self.frames}


def show(root: Path):
    """Show a passive image on one non-primary display. Never acquire keyboard focus."""
    import win32api as api
    import win32con as c
    import win32gui as g

    from bemtevi.core.annotations import _LayeredSurface, _win32_layered_api
    from bemtevi.core.winapi import enable_dpi_awareness

    enable_dpi_awareness()

    def displays():
        return [api.GetMonitorInfo(m[0])["Work"] for m in api.EnumDisplayMonitors()
                if not api.GetMonitorInfo(m[0])["Flags"] & 1]

    def proc(h, msg, w, l):
        if msg == c.WM_NCHITTEST:
            return c.HTTRANSPARENT
        if msg == c.WM_MOUSEACTIVATE:
            return c.MA_NOACTIVATE
        return g.DefWindowProc(h, msg, w, l)

    screens = displays()
    if len(screens) != 1:
        raise RuntimeError("Choose a single secondary monitor to use the optional preview")
    area = screens[0]
    x, y, r, b = area
    width, height = min(1540, r-x-60), min(940, b-y-50)
    if width < 650 or height < 450:
        raise RuntimeError("Secondary monitor too small")
    left, top = x+(r-x-width)//2, y+(b-y-height)//2
    cls = g.WNDCLASS()
    cls.hInstance = api.GetModuleHandle(None)
    cls.lpszClassName = "BemteviBenchViewer"
    cls.lpfnWndProc = proc
    g.RegisterClass(cls)
    handle = g.CreateWindowEx(c.WS_EX_LAYERED | c.WS_EX_NOACTIVATE | c.WS_EX_TRANSPARENT | c.WS_EX_TOOLWINDOW,
                              cls.lpszClassName, "", c.WS_POPUP, left, top, width, height, 0, 0, cls.hInstance, None)
    surface = _LayeredSurface(_win32_layered_api(), handle, width, height)
    bold = ImageFont.truetype("segoeuib.ttf", 24)
    small = ImageFont.truetype("segoeui.ttf", 17)
    last = None
    counts = {"frames": 0, "focus": 0, "pauses": 0}
    visible = False
    since = time.monotonic()
    try:
        while not (root/"close").exists() and time.monotonic()-since < 7200:
            g.PumpWaitingMessages()
            # Hide as soon as the user approaches this display, including the taskbar.
            handle_at_pointer = api.MonitorFromPoint(g.GetCursorPos(), 0)
            if area not in displays():
                break
            occupied = handle_at_pointer and api.GetMonitorInfo(handle_at_pointer)["Work"] == area
            if g.GetForegroundWindow() == handle:
                counts["focus"] += 1
                break
            try:
                info = json.loads((root/"current.json").read_text())
                stat = (root/"view.bmp").stat()
                if occupied or time.time()-stat.st_mtime > 2 or stat.st_mtime < info["started"]:
                    if visible:
                        counts["pauses"] += 1
                        g.ShowWindow(handle, c.SW_HIDE)
                        visible = False
                    last = None
                elif stat.st_mtime_ns != last:
                    with Image.open(root/"view.bmp") as im:
                        pic = im.convert("RGB")
                    scale = min((width-60)/pic.width, (height-145)/pic.height, 1.65)
                    frame = Image.new("RGBA", (width, height), "#101921")
                    draw = ImageDraw.Draw(frame)
                    draw.ellipse((32, 34, 44, 46), fill="#ffce50")
                    draw.text((58, 21), info["title"], fill="#f2f7fc", font=bold)
                    draw.text((width-30, 27), "BEMTEVI    /    TESTES LOCAIS", fill="#a6bacf", font=small, anchor="ra")
                    display = pic.resize((round(pic.width*scale), round(pic.height*scale)), Image.Resampling.BILINEAR)
                    frame.paste(display, ((width-display.width)//2, 76+(height-140-display.height)//2))
                    draw.text((32, height-46), "Dados fictícios    •    O ponteiro amarelo acompanha o agente.    •    Mova o mouse para esta tela para ocultar.",
                              fill="#b9ccde", font=small)
                    if not surface.update(frame.tobytes("raw", "BGRA"), left, top):
                        raise RuntimeError("Preview surface unavailable")
                    if not visible:
                        g.SetWindowPos(handle, c.HWND_TOPMOST, left, top, width, height, c.SWP_NOACTIVATE | c.SWP_SHOWWINDOW)
                        visible = True
                    counts["frames"] += 1
                    last = stat.st_mtime_ns
                    if counts["frames"] % 20 == 1:
                        (root/"viewer.json").write_text(json.dumps(counts))
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(.045)
    finally:
        g.ShowWindow(handle, c.SW_HIDE)
        surface.destroy()
        g.DestroyWindow(handle)
        g.UnregisterClass(cls.lpszClassName, cls.hInstance)
        (root/"viewer.json").write_text(json.dumps(counts))


if __name__ == "__main__":
    import sys

    show(Path(sys.argv[1]))
