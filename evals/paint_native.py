"""Opt-in Microsoft Paint test for the second-screen workspace.

The operator binds a single window and an existing scratch PNG. The only
mutations are verified Paint toolbar touches and strokes on its canvas.
No paste, screen-wide capture, foreground activation or external drawing.
"""

from __future__ import annotations

import argparse
import colorsys
import hashlib
import io
import json
import math
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from PIL import Image, ImageChops, ImageColor

from bemtevi.config import Config
from bemtevi.core.types import Command, Mode
from bemtevi.core.workspace import window_pixels
from bemtevi.mcp_server import _image, _text
from bemtevi.runtime import Runtime

if __package__:
    from .paint_cat_task import read_paint_ui, window_matches_document
    from .paint_studio import Surface, parse, path_points
else:
    from paint_cat_task import read_paint_ui, window_matches_document
    from paint_studio import Surface, parse, path_points

CANVAS = Surface(343, 400, 2)
MAX_LINES = 12
TITLE = "Miku-Terra-Paint.png"


def parse_batch(commands):
    lines = [s.strip() for s in commands.splitlines() if s.strip()]
    if not 1 <= len(lines) <= MAX_LINES or len(commands) > 16000:
        raise ValueError(f"Expected 1..{MAX_LINES} commands")
    work = []
    for i, line in enumerate(lines, 1):
        try:
            words = line.split()
            if words[0] == "shape":
                color = ImageColor.getrgb("#" + words[1].lstrip("#"))
                if len(color) != 3 or len(words[1].lstrip("#")) != 6:
                    raise ValueError("Expected 6-digit RGB")
                points = path_points(" ".join(words[2:]), CANVAS)
                if len(points) < 3:
                    raise ValueError("Tiny shape. Use pen")
                if points[-1] != points[0]:
                    points.append(points[0])
                op = "shape"
                width = 2
            else:
                op, hex_color, width, points = parse(line, CANVAS)
                if op not in ("dot", "oval", "pen", "save"):
                    raise ValueError("Use shape, pen, dot, oval or save")
                color = ImageColor.getrgb(hex_color) if hex_color else None
                if op == "oval":
                    (a, b), (c, d) = points
                    n = min(120, max(14, round(math.pi * math.sqrt(max(c - a, d - b)))))
                    points = [
                        (
                            round((a + c + (c - a) * math.cos(i * math.tau / n)) / 2),
                            round((b + d + (d - b) * math.sin(i * math.tau / n)) / 2),
                        )
                        for i in range(n + 1)
                    ]
                    op = "shape"
                    width = 2
            if width > 21 or len(points) > 900:
                raise ValueError("Width up to 10.5 units, path up to 900 samples")
            if any(not (2 <= x < 684 and 2 <= y < 798) for x, y in points):
                raise ValueError("Keep points inside x=1..341 y=1..398")
            work.append((line, op, color, width, points))
        except (ValueError, IndexError, OverflowError) as exc:
            raise ValueError(f"Line {i}: {exc}") from exc
    return work


def wheel(color):
    """HSV spectrum and value slider positions for the 100% DPI test ribbon."""
    h, s, v = colorsys.rgb_to_hsv(*(channel / 255 for channel in color))
    return (
        502 + min(254, max(1, round(h * 255))),
        272 + min(254, max(1, round((1 - s) * 255))),
        round(400 + (0.5 - v) * 238),
    )


def delta(a, b):
    return max(abs(x - y) for x, y in zip(a, b, strict=True))


def bounds(points):
    xs, ys = zip(*points, strict=True)
    return min(xs), min(ys), max(xs), max(ys)


def inside_spans(points):
    """Interior scanlines used to check which bounded regions can be bucket-filled."""
    x0, y0, x1, y1 = bounds(points)
    spans = {}
    for y in range(y0 + 1, y1):
        cuts = []
        for (a, b), (c, d) in zip(points, points[1:], strict=False):
            if min(b, d) <= y < max(b, d):
                cuts.append(a + (y - b) * (c - a) / (d - b))
        cuts.sort()
        for left, right in zip(cuts[::2], cuts[1::2], strict=True):
            lo, hi = math.floor(left) + 1, math.ceil(right) - 1
            if lo <= hi:
                spans.setdefault(y, []).append((lo, hi))
    return spans


def bucket_targets(image, points, paint):
    """Choose taps by reading actual pencil edges. A connected component
    touching the outside of the contour is unsafe, even if its seed was inside.
    """
    spans = inside_spans(points)
    x0, y0, x1, y1 = bounds(points)
    w, h = image.size
    pix = image.load()
    seen = bytearray(w * h)
    components = []
    for y, row in spans.items():
        for l, r in row:
            for x in range(l, r + 1):
                index = y * w + x
                if seen[index] or pix[x, y] == paint:
                    continue
                old = pix[x, y]
                todo = [(x, y)]
                seen[index] = 1
                size = 0
                boundary = deque()
                escaped = False
                while todo:
                    a, b = todo.pop()
                    size += 1
                    runs = spans.get(b, ())
                    if not any(lo - 2 <= a <= hi + 2 for lo, hi in runs):
                        if (
                            b <= 0
                            or b >= h - 1
                            or not any(
                                lo - 2 <= a <= hi + 2
                                for dy in (-2, -1, 1, 2)
                                for lo, hi in spans.get(b + dy, ())
                            )
                        ):
                            escaped = True
                    score = 0
                    for u, v in ((a - 1, b), (a + 1, b), (a, b - 1), (a, b + 1)):
                        if not max(0, x0 - 3) <= u <= min(w - 1, x1 + 3) or not max(0, y0 - 3) <= v <= min(
                            h - 1, y1 + 3
                        ):
                            escaped = True
                            continue
                        if pix[u, v] != old:
                            continue
                        score += 1
                        i = v * w + u
                        if not seen[i]:
                            seen[i] = 1
                            todo.append((u, v))
                    if score < 4:
                        boundary.append((a, b))
                if not escaped and size >= 3:
                    # The first surrounded pixel is often only one pixel from a
                    # contour. Peel the region inwards and tap the innermost point.
                    core = set(boundary)
                    while boundary:
                        a, b = boundary.popleft()
                        for u, v in ((a - 1, b), (a + 1, b), (a, b - 1), (a, b + 1)):
                            if (u, v) not in core and 0 <= u < w and 0 <= v < h and pix[u, v] == old:
                                core.add((u, v))
                                boundary.append((u, v))
                    components.append((size, (a, b)))
    return sorted(components, reverse=True)


def outline(vertices):
    """Interpolate long segments and dwell at corners on the actual touch path."""
    path = []
    for i, (x, y) in enumerate(vertices):
        if i:
            a, b = vertices[i - 1]
            n = min(160, math.ceil(math.dist((a, b), (x, y)) / 7))
            for j in range(1, n):
                path.append((round(a + (x - a) * j / n), round(b + (y - b) * j / n)))
        path.append((x, y))
        if 0 < i < len(vertices) - 1:
            a, b = vertices[i - 1]
            c, d = vertices[i + 1]
            if (x - a) * (c - x) + (y - b) * (d - y) < 0.72 * math.hypot(x - a, y - b) * math.hypot(
                c - x, d - y
            ):
                path.extend([(x, y)] * 2)
    if len(path) > 1024:
        raise ValueError("Split the stroke into shorter curves")
    return path


class PaintSession:
    """A 100% DPI, English ribbon calibration for a disposable open document."""

    def __init__(self, folder):
        import uiautomation as auto
        import win32api
        import win32gui
        import win32process

        self.folder = folder.resolve(strict=True)
        info = json.loads((folder / "session.json").read_text("utf8"))
        if info["document"] != TITLE:
            raise ValueError("Wrong Paint document")
        self.hwnd, self.pid = info["hwnd"], info["pid"]
        self.saved = folder / TITLE
        self.gui, self.api, self.process, self.ua = win32gui, win32api, win32process, auto
        self.cfg = Config(
            {
                "desktop": {"workspace": f"hwnd:{self.hwnd}", "workspace_input": "touch"},
                "safety": {"private": True},
            }
        )
        self.rt = Runtime(self.cfg, headless=True)
        self.desktop = self.rt.desktop
        self.obs = self.rt.observe(include_image=False, include_elements=False)
        self.rect = self.obs.foreground.rect
        if self.desktop.bind.pid != self.pid or self.desktop.bind.class_name != "MSPaintApp":
            raise RuntimeError("Not the bound Microsoft Paint instance")
        self.x, self.y, r, b = self.rect
        if r - self.x != 1620 or b - self.y != 1078:
            raise ValueError("Expected the calibrated 1620x1078 window")
        self.offset = (b - self.y - 1032) // 2
        self.crop = (467, 200, 1153, 1000)
        self.cancel = threading.Event()
        self.initial_style = self.gui.GetWindowLong(self.hwnd, -20)
        self.changed_style = False
        self.check()
        self.count = self.completed = self.touch_count = 0
        self.topmost = False
        self.rt.start()
        self.rt.executor.batch_stop = self.cancel
        if not self.rt.monitor.hooked or not self.rt.monitor._mouse_hook:
            self.close()
            raise RuntimeError("The test requires input monitoring and double Escape")
        self.monitor_stop = threading.Event()
        self.audit = dict(samples=0, app_active=0, primary_moves=0, other_monitor_moves=0, contacts=0)
        self.watcher = threading.Thread(target=self.watch, daemon=True)
        self.watcher.start()
        self.initialized = False

    def active(self):
        win = self.gui.GetForegroundWindow()
        return bool(win and self.process.GetWindowThreadProcessId(win)[1] == self.pid)

    def watch(self):
        previous = self.gui.GetCursorPos()
        while not self.monitor_stop.wait(0.015):
            try:
                pt = self.gui.GetCursorPos()
                self.audit["samples"] += 1
                if self.active():
                    self.audit["app_active"] += 1
                if previous != pt:
                    self.audit["primary_moves" if pt[0] >= 0 else "other_monitor_moves"] += 1
                previous = pt
            except OSError:
                pass

    def log(self, event, **fields):
        with (self.folder / "native.jsonl").open("a", encoding="utf8") as log:
            print(json.dumps(dict(time=time.time(), event=event, **fields), ensure_ascii=False), file=log)

    def check(self):
        if self.cancel.is_set() or (self.folder / "STOP").exists():
            raise InterruptedError("Operator stopped the benchmark")
        h = self.hwnd
        if not (
            self.gui.IsWindow(h)
            and self.process.GetWindowThreadProcessId(h)[1] == self.pid
            and window_matches_document(self.gui.GetWindowText(h), TITLE)
            and self.gui.GetWindowRect(h) == self.rect
            and not self.gui.IsIconic(h)
        ):
            raise InterruptedError("Paint window or document changed")

    def clear_for_work(self):
        return (
            bool(self.gui.GetForegroundWindow())
            and not self.active()
            and self.gui.GetCursorPos()[0] >= 0
            and not any(self.api.GetAsyncKeyState(k) & 0x8000 for k in (1, 2, 4, 16, 17, 18, 91, 92))
        )

    def wait(self, timeout=300):
        started = time.monotonic()
        end = started + timeout
        report = started + 1
        while True:
            self.check()
            if self.clear_for_work():
                if time.monotonic() - started > 1:
                    self.log("available", elapsed=round(time.monotonic() - started, 2))
                return
            if time.monotonic() >= report:
                self.log(
                    "waiting",
                    paint_focus=self.active(),
                    mouse_on_left=self.gui.GetCursorPos()[0] < 0,
                    modifier=any(self.api.GetAsyncKeyState(k) & 0x8000 for k in (16, 17, 18, 91, 92)),
                )
                report = time.monotonic() + 15
            if time.monotonic() > end:
                raise InterruptedError("Waiting for the operator to leave the Paint monitor")
            time.sleep(0.16)

    def start_batch(self):
        self.wait()
        if not self.initial_style & 0x08000000 and not self.changed_style:
            self.gui.SetWindowLong(self.hwnd, -20, self.gui.GetWindowLong(self.hwnd, -20) | 0x08000000)
            self.changed_style = True
        self.dismiss_color_dialog()
        if not self.initialized:
            ui = read_paint_ui(self.hwnd, 1.0)
            if (
                ui.get("zoom") != "100%"
                or ui.get("canvas_size") != list(CANVAS.pixels)
                or ui.get("canvas_rect") != [self.x + 467, self.y + 200, self.x + 1153, self.y + 1000]
            ):
                raise ValueError("Unexpected canvas size or zoom")
            self.initialized = True
        if not self.gui.GetWindowLong(self.hwnd, -20) & 8:
            # Only this transient, owned test document can be raised. NOACTIVATE.
            self.wait()
            self.gui.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, 0x10 | 1 | 2 | 0x200)
            self.topmost = True
            time.sleep(0.09)
        self.wait()
        self.obs = self.rt.observe(include_image=False, include_elements=False)
        self.verify_canvas()

    def end_batch(self):
        if (
            self.topmost
            and self.gui.IsWindow(self.hwnd)
            and self.process.GetWindowThreadProcessId(self.hwnd)[1] == self.pid
        ):
            self.gui.SetWindowPos(self.hwnd, -2, 0, 0, 0, 0, 0x10 | 1 | 2 | 0x200)
            self.topmost = False
        if (
            self.changed_style
            and self.gui.IsWindow(self.hwnd)
            and self.process.GetWindowThreadProcessId(self.hwnd)[1] == self.pid
        ):
            self.gui.SetWindowLong(self.hwnd, -20, self.gui.GetWindowLong(self.hwnd, -20) & ~0x08000000)
            self.changed_style = False

    def close(self):
        if hasattr(self, "monitor_stop"):
            self.monitor_stop.set()
            self.watcher.join(1)
            self.audit.update(
                contacts=self.desktop.touch.contacts,
                points=self.desktop.touch.points,
                pointer_frames=self.desktop.pointer.frames,
                changes=self.completed,
                attempts=self.count,
            )
            self.log("closed", audit=dict(self.audit))
        self.end_batch()
        self.rt.stop()

    def frame(self):
        self.check()
        im = window_pixels(self.hwnd, self.rect)
        self.check()
        return im

    def canvas(self):
        return self.frame().crop(self.crop)

    def control(self, x, y, kind, expected=""):
        self.check()
        c = self.ua.ControlFromPoint(self.x + x, self.y + y)
        for _ in range(5):
            if not c or c.ProcessId != self.pid:
                break
            if c.ControlTypeName == kind and (
                not expected or c.Name == expected or c.AutomationId == expected
            ):
                return c
            c = c.GetParentControl()
        raise RuntimeError(f"Control unavailable: {expected or kind} at {x},{y}")

    def verify_canvas(self):
        ctrl = self.control(815, 595, "GroupControl")
        r = ctrl.BoundingRectangle
        if (
            not ctrl.Name.endswith("on Canvas")
            or (r.left - self.x, r.top - self.y, r.right - self.x, r.bottom - self.y) != self.crop
        ):
            raise InterruptedError("Canvas changed, zoomed or covered")

    def execute(self, cmd):
        self.wait()
        decision, res = self.rt.executor.execute(cmd, self.obs, Mode.REVIEW)
        if not res.ok and not res.denied and "não confirmou o toque de apoio" in res.detail:
            # The anchor was never granted. No input was sent to the document.
            self.log("no_contact")
            time.sleep(0.4)
            self.wait()
            decision, res = self.rt.executor.execute(cmd, self.obs, Mode.REVIEW)
        if not res.ok:
            self.log(
                "input_refused",
                action=cmd.kind,
                x=cmd.args.get("x"),
                y=cmd.args.get("y"),
                reason=res.detail[:200],
            )
            raise RuntimeError(f"Paint input paused: {res.detail}")
        self.touch_count += 1
        if self.active():
            raise InterruptedError("Focus changed during the gesture")

    def tap(self, x, y, pause=0.052):
        # A transient Paint tooltip can cover a swatch. Wait before contact,
        # never resend a click whose effects are unknown.
        for _ in range(25):
            self.wait()
            if self.gui.GetAncestor(self.gui.WindowFromPoint((self.x + x, self.y + y)), 2) == self.hwnd:
                break
            time.sleep(0.065)
        else:
            raise RuntimeError("Control still covered")
        self.execute(Command("click", dict(x=x, y=y)))
        time.sleep(pause)

    def button(self, x, y, name, pause=0.06):
        c = self.control(x, y, "ButtonControl", name)
        if not c.IsEnabled:
            raise RuntimeError(name + " disabled")
        self.tap(x, y, pause)

    def on_canvas(self, points):
        self.verify_canvas()
        path = [(467 + x, 200 + y) for x, y in points]
        if len(path) == 1:
            self.tap(*path[0])
        else:
            self.execute(
                Command(
                    "drag", dict(x1=path[0][0], y1=path[0][1], x2=path[-1][0], y2=path[-1][1], via=path[1:-1])
                )
            )
            time.sleep(0.06)

    def select(self, width):
        x = 270 if width else 310
        name = "Pencil" if width else "Fill"
        btn = self.control(x, 96, "ButtonControl", name)
        if not btn.GetTogglePattern().ToggleState:
            self.tap(x, 96, 0.09)
            if not btn.GetTogglePattern().ToggleState:
                raise RuntimeError(f"{name} did not activate")
        if not width:
            return
        control = self.control(40, 385, "SliderControl", "Size")
        slider = control.GetRangeValuePattern()
        box = control.BoundingRectangle
        # WinUI expands the thumb (and its accessible bounding box) during
        # interaction. Calibrate from the fixed end of the 288px track.
        bottom = box.top - self.y + 297
        x = (box.left + box.right) // 2 - self.x
        step = 288 / slider.Maximum
        want = width - 1
        for _ in range(3):
            if int(slider.Value) == want:
                return
            if abs(slider.Value - want) <= 4 or self._paint_popup(x, round(bottom - step * want)):
                self.tap(x, round(bottom - (20 if want < 10 else 1) * step), 0.115)
            self.tap(x, round(bottom - step * want), 0.12)
        if int(slider.Value) != want:
            raise RuntimeError(f"Pencil width did not settle ({int(slider.Value) + 1}, requested {width})")

    def dismiss_color_dialog(self):
        """Recover only the exact modal opened by this evaluation."""
        try:
            self.control(919, 290 + self.offset, "EditControl", "HexTextBox")
            self.control(952, 812 + self.offset, "ButtonControl", "Cancel")
        except RuntimeError:
            return False
        self.button(952, 812 + self.offset, "Cancel", 0.32)
        self.verify_canvas()
        self.log("color_dialog_closed")
        return True

    def _paint_popup(self, x, y):
        child = self.gui.WindowFromPoint((self.x + x, self.y + y))
        if not child:
            return False
        h = self.gui.GetAncestor(child, 2)
        return bool(
            h
            and self.process.GetWindowThreadProcessId(h)[1] == self.pid
            and self.gui.GetClassName(h) == "Microsoft.UI.Content.PopupWindowSiteBridge"
        )

    def choose(self, color):
        for n in range(2):
            try:
                return self._choose(color)
            except RuntimeError as exc:
                self.log("color_issue", reason=str(exc))
                if not self.dismiss_color_dialog() or n or "encoberta" not in str(exc):
                    raise
                time.sleep(0.32)

    def _choose(self, color):
        screen = self.frame()

        def selected(frame):
            return frame.getpixel((764, 97))

        if delta(selected(screen), color) <= 3:
            return selected(screen)
        swatches = [
            (delta(color, screen.getpixel((x, y))), x, y)
            for y in (92, 116, 140)
            for x in range(800, 1020, 24)
        ]
        for distance, x, y in sorted(swatches):
            if distance > 3:
                break
            item = self.control(x, y, "ListItemControl")
            if item.Name and "empty" not in item.Name.lower():
                self.tap(x, y)
                if delta(selected(self.frame()), color) <= 4:
                    return selected(self.frame())
        self.button(1056, 116, "Edit colors", 0.35)
        offset = self.offset
        edit = self.control(919, 290 + offset, "EditControl", "HexTextBox")
        hue, sat, value = wheel(color)
        if self._paint_popup(hue, sat + offset):
            # The label above Paint's current marker can cover a nearby color.
            # Move the marker within the picker only, never click through the popup.
            alternate = 543 if hue > 630 else 719
            self.control(alternate, 438 + offset, "SliderControl", "ColorSpectrum")
            self.tap(alternate, 438 + offset, 0.12)
            self.log("picker_label_moved")
        self.control(hue, sat + offset, "SliderControl", "ColorSpectrum")
        self.tap(hue, sat + offset)
        slider = self.control(
            846, 330 + offset, "SliderControl", "ThirdDimensionSlider"
        ).GetRangeValuePattern()
        want = max(color) * 100 / 255
        if abs(slider.Value - want) > 0.55:
            if abs(slider.Value - want) < 6 or self._paint_popup(846, value + offset):
                self.tap(846, (322 if want < 50 else 476) + offset)
            self.tap(846, value + offset)
        actual = ImageColor.getrgb(edit.GetValuePattern().Value)
        if delta(actual, color) > 8:
            self.button(956, 812 + offset, "Cancel", 0.15)
            raise RuntimeError(f"Color did not settle: expected {color} got {actual}")
        self.button(700, 812 + offset, "OK", 0.24)
        for _ in range(15):
            got = selected(self.frame())
            if delta(got, actual) <= 2:
                return got
            time.sleep(0.05)
        raise RuntimeError("The selected paint color did not change")

    def paint(self, gesture):
        line, op, wanted, width, vertices = gesture
        if op == "save":
            return
        before = self.canvas()
        start = time.monotonic()
        self.select(width)
        rgb = self.choose(wanted)
        self.on_canvas(outline(vertices))
        after = self.canvas()
        taps = 0
        if op == "shape":
            components = bucket_targets(after, vertices, rgb)
            if components:
                self.select(0)
                for _size, seed in components[:18]:
                    if self.canvas().getpixel(seed) == rgb:
                        continue
                    self.on_canvas([seed])
                    taps += 1
                    if _size >= 12:
                        readback = self.canvas()
                        if readback.getpixel(seed) != rgb:
                            self.log("fill_missed", seed=seed, area=_size)
                result = self.canvas()
                change = ImageChops.difference(after, result).getbbox()
                x0, y0, x1, y1 = bounds(vertices)
                if change and (
                    change[0] < x0 - 3 or change[1] < y0 - 3 or change[2] > x1 + 4 or change[3] > y1 + 4
                ):
                    for _ in range(taps):
                        if not ImageChops.difference(after, self.canvas()).getbbox():
                            break
                        self.button(282, 51, "Undo", 0.1)
                    raise RuntimeError("Fill crossed the contour. Check the canvas before continuing")
                after = result
        box = ImageChops.difference(before, after).getbbox()
        self.count += 1
        if box:
            self.completed += 1
        self.log(
            "gesture",
            line=line,
            box=box,
            actual=rgb,
            bucket_taps=taps,
            elapsed=round(time.monotonic() - start, 3),
            contacts=self.desktop.touch.contacts,
        )
        return box

    def save(self):
        expected = self.canvas()
        if self.control(192, 51, "ButtonControl", "Save").IsEnabled:
            self.button(192, 51, "Save", 0.22)
        for attempt in range(22):
            self.check()
            if attempt in (2, 5, 12, 20):
                self.verify_canvas()
                expected = self.canvas()
            try:
                data = self.saved.read_bytes()
                with Image.open(io.BytesIO(data)) as written:
                    if (
                        written.size == CANVAS.pixels
                        and not ImageChops.difference(written.convert("RGB"), expected).getbbox()
                    ):
                        return hashlib.sha256(data).hexdigest()
            except (OSError, ValueError):
                pass
            time.sleep(0.085)
        raise RuntimeError("Saved Paint document doesn't match the screen")

    def respond(self, commands=None):
        self.check()
        todo = []
        msg = "Microsoft Paint ready. Coordinates match the 343 x 400 reference. All pixels were painted by the app at 2x."
        if commands is not None:
            try:
                todo = parse_batch(commands)
                for _, op, _, _, pts in todo:
                    if op != "save":
                        outline(pts)
            except ValueError as exc:
                return [_text(f"Nothing executed. {exc}")]
        completed = 0
        no_diff = []
        try:
            self.start_batch()
            if todo:
                self.log("request", commands=commands)
                try:
                    for g in todo:
                        if not self.paint(g) and g[1] != "save":
                            no_diff.append(completed + 1)
                        completed += 1
                    msg = f"{completed} commands complete."
                    if no_diff:
                        msg += f" No visible change for lines {no_diff}."
                except RuntimeError as exc:
                    self.log("pause", completed=completed, reason=str(exc))
                    msg = f"Stopped after {completed} commands. {exc}. Review this canvas before continuing."
                self.verify_canvas()
                if completed or self.completed:
                    sha = self.save()
                    msg += " Verified saved PNG."
                    self.log("save", sha256=sha)
            self.check()
            im = self.frame()
            buf = io.BytesIO()
            im.crop(self.crop).save(buf, format="PNG")
            im.save(self.folder / "window.png")
            self.audit.update(
                contacts=self.desktop.touch.contacts,
                points=self.desktop.touch.points,
                pointer_frames=self.desktop.pointer.frames,
                changes=self.completed,
                attempts=self.count,
            )
            self.log("checkpoint", audit=dict(self.audit))
            (self.folder / "audit.json").write_text(json.dumps(self.audit, indent=2), encoding="utf8")
            return [
                _text(msg + " Canvas preview at 2x. Use original 343x400 coordinates."),
                _image(buf.getvalue(), "image/png"),
            ]
        finally:
            self.end_batch()


def server(folder):
    srv = MCPServer(
        "bemtevi",
        instructions="Draw by operating only this dedicated Microsoft Paint window in the Bemtevi workspace.",
    )
    pool = ThreadPoolExecutor(max_workers=1)
    session = None

    def use(commands=None):
        nonlocal session
        if session is None:
            session = PaintSession(folder)
        try:
            return session.respond(commands)
        except (RuntimeError, InterruptedError, OSError) as exc:
            session.log("stop", reason=str(exc)[:155])
            return [_text(f"Stopped safely. {exc}. Observe again. Do not retry denied input.")]

    @srv.tool(structured_output=False)
    async def bemtevi_observe() -> list[Any]:
        """Inspect the actual Microsoft Paint canvas on the secondary monitor, shown at 2x."""
        return pool.submit(use).result()

    @srv.tool(structured_output=False)
    async def bemtevi_act(commands: str) -> list[Any]:
        """1 to 12 newline-separated gestures. Paint autosaves the new image after each batch.
        shape RRGGBB Mx y Lx y Qcx cy x y Cc1x c1y c2x c2y x y Z draws a closed filled shape.
        pen RRGGBB WIDTH M... draws one open curve. dot RRGGBB DIAMETER x y. oval RRGGBB cx cy rx ry.
        WIDTH 0.5..10.5. One M per command. Absolute paths. 'save' verifies Paint's PNG.
        Logical x=1..341, y=1..398. Keep all brush edges inside the canvas. Do not attempt UI operations.
        Shapes are traced with Pencil then filled with the native bucket. Inspect after each layer."""
        return pool.submit(use, commands).result()

    try:
        srv.run("stdio")
    finally:
        if session is not None:
            pool.submit(session.close).result()
        pool.shutdown()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--session", required=True, type=Path)
    server(ap.parse_args().session)
