"""An isolated Bemtevi benchmark operating JS Paint via its own browser pointer.

All marks go through the application's Pencil, Polygon, Ellipse or Fill tools.
The agent has no access to OS input, a URL, JavaScript or the user's browser.
Supply the unpacked JS Paint v1.1.0 directory. No app files are modified.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import math
import mimetypes
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from mcp.server.mcpserver import MCPServer
from PIL import Image

from bemtevi.config import Config
from bemtevi.core.desktop import BaseDesktop
from bemtevi.core.executor import Executor
from bemtevi.core.hooks import NullMonitor
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.types import Command, Mode, Observation, WindowInfo
from bemtevi.mcp_server import _image, _text


@dataclass(frozen=True)
class Surface:
    width: int
    height: int
    scale: int
    transparent: bool = False

    @property
    def bounds(self):
        return f"x=0..{self.width - 1} y=0..{self.height - 1}"

    @property
    def pixels(self):
        return (self.width * self.scale, self.height * self.scale)


LANDSCAPE = Surface(1200, 760, 2)
PORTRAIT = Surface(343, 400, 6, True)

ORIGIN = "https://jspaint.test"
LIMIT = 20


def curve(points, out, scale, depth=0):
    """Subdivide a pointer curve to subpixel flatness, retaining sharp corners."""
    a, b = points[0], points[-1]
    chord = math.dist(a, b)
    length = sum(math.dist(x, y) for x, y in zip(points, points[1:], strict=False))

    def distance(p):
        det = (b[0] - a[0]) * (a[1] - p[1]) - (a[0] - p[0]) * (b[1] - a[1])
        return abs(det) / chord if chord else math.dist(a, p)

    if depth >= 11 or (length - chord < 1 / scale and max(map(distance, points[1:-1])) < 0.9 / scale):
        out.append(b)
        if len(out) > 1200:
            raise ValueError("Gesture too long")
        return
    left, right = [a], [b]
    while len(points) > 1:
        points = [((x + u) / 2, (y + v) / 2) for (x, y), (u, v) in zip(points, points[1:], strict=False)]
        left.append(points[0])
        right.append(points[-1])
    curve(left, out, scale, depth + 1)
    curve(right[::-1], out, scale, depth + 1)


def checked(points, surface=LANDSCAPE):
    result = []
    for x, y in points:
        p = round(x * surface.scale), round(y * surface.scale)
        if not (0 <= p[0] < surface.pixels[0] and 0 <= p[1] < surface.pixels[1]):
            raise ValueError(f"Outside canvas at ({x:g},{y:g}). Use {surface.bounds}")
        if not result or p != result[-1]:
            result.append(p)
    if not result or len(result) > 1200:
        raise ValueError("Invalid gesture length")
    return result


def path_points(source: str, surface=LANDSCAPE):
    if not re.fullmatch(r"[MLQCZ0-9,. \t+-]+", source):
        raise ValueError("Only absolute M L Q C Z commands are supported")
    token = r"[MLQCZ]|[-+]?(?:\d+(?:\.\d*)?|\.\d+)"
    if re.sub(token, "", source).strip(" \t,"):
        raise ValueError("Invalid path")
    parts = re.findall(token, source)
    if len(parts) > 600 or not parts or parts[0] != "M":
        raise ValueError("Use one path beginning with M")
    points = []
    i = 0
    op = "M"
    while i < len(parts):
        if parts[i] in ("M", "L", "C", "Q", "Z"):
            op = parts[i]
            i += 1
        if op == "Z":
            if i != len(parts) or not points:
                raise ValueError("Z ends a gesture")
            points.append(points[0])
            break
        if op == "M" and points:
            raise ValueError("Use a separate line for each stroke")
        count = {"M": 2, "L": 2, "Q": 4, "C": 6}[op]
        values = list(map(float, parts[i : i + count]))
        if len(values) != count or any(abs(n) > 5000 for n in values):
            raise ValueError("Malformed path")
        i += count
        nodes = list(zip(values[::2], values[1::2], strict=True))
        if len(nodes) == 1:
            points.append(nodes[0])
            op = "L"
        else:
            curve([points[-1], *nodes], points, surface.scale)
    return checked(points, surface)


def polygon(points):
    # JS Paint closes on near-double clicks or a return near the first point.
    # Start on the longest edge, and avoid sending sub-threshold vertices.
    pts = points[:-1] if points[0] == points[-1] else points[:]
    if len(pts) < 3:
        raise ValueError("Use at least three polygon vertices")
    i = max(range(len(pts)), key=lambda j: math.dist(pts[j], pts[(j + 1) % len(pts)]))
    pts = pts[i:] + pts[:i]
    path = pts[:1]
    for p in pts[1:]:
        if math.dist(path[-1], p) > 4.11 and math.dist(path[0], p) > 5.11:
            path.append(p)
    if len(path) < 3:
        raise ValueError("Tiny shape. Use dot or pen instead")
    return path + [path[0]]


def parse(line, surface=LANDSCAPE):
    words = line.split()
    if words in (["undo"], ["save"]):
        return words[0], "", 0, []
    if len(words) >= 3 and words[0] == "erase":
        width = round(float(words[1]) * surface.scale)
        if not surface.transparent or not 1 <= width <= 96:
            raise ValueError("Eraser requires a transparent surface and a valid size")
        return "erase", "#FFFFFF", width, path_points(" ".join(words[2:]), surface)
    if len(words) < 3 or not re.fullmatch(r"#?[a-fA-F0-9]{6}", words[1]):
        raise ValueError("Expected command, hex color and coordinates")
    op, rgb = words[0], "#" + words[1].lstrip("#").upper()
    if op in ("pen", "dot"):
        width = round(float(words[2]) * surface.scale)
        if not 1 <= width <= 96:
            raise ValueError(f"Pencil width is {1 / surface.scale:.2f}..{96 / surface.scale:g}")
        pts = (
            path_points(" ".join(words[3:]), surface)
            if op == "pen"
            else checked([tuple(map(float, words[3:]))], surface)
        )
        return op, rgb, width, pts
    if op == "fill":
        return op, rgb, 0, checked([tuple(map(float, words[2:]))], surface)
    if op == "shape":
        return op, rgb, 1, polygon(path_points(" ".join(words[2:]), surface))
    if op == "oval":
        x, y, rx, ry = map(float, words[2:])
        if min(rx, ry) * surface.scale < 2:
            raise ValueError("Use larger positive radii or dot")
        return op, rgb, 1, checked([(x - rx, y - ry), (x + rx, y + ry)], surface)
    raise ValueError("Unknown gesture")


def batch(commands, surface=LANDSCAPE):
    lines = [line.strip() for line in commands.splitlines() if line.strip()]
    if not 1 <= len(lines) <= LIMIT or len(commands) > 30000:
        raise ValueError(f"Use 1..{LIMIT} lines, under 30000 characters")
    gestures = []
    for index, line in enumerate(lines, 1):
        try:
            gestures.append((line, parse(line, surface)))
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"Line {index}: {exc}") from exc
    return gestures


def checkpoint(folder: Path, surface: Surface) -> Path:
    """Only reopen the last verified export of a previous Paint session."""
    records = (folder / "gestures.jsonl").read_text("utf8").splitlines()
    digest = next((r["sha256"] for r in map(json.loads, reversed(records)) if r["event"] == "snapshot"), None)
    file = folder / "drawing.png"
    if not digest or hashlib.sha256(file.read_bytes()).hexdigest() != digest:
        raise ValueError("Export and session do not match")
    with Image.open(file) as image:
        if image.format != "PNG" or image.size != surface.pixels:
            raise ValueError("Wrong checkpoint size or format")
        image.verify()
    return file


class PaintDesktop(BaseDesktop):
    """Per-page input only, with no operating system input implementation."""

    def __init__(self, app: Path, out: Path, channel: str, surface=LANDSCAPE, resume=None):
        self.surface = surface
        self.width, self.height = surface.pixels
        from playwright.sync_api import sync_playwright

        self.out = out.resolve()
        self.app = app.resolve(strict=True)
        if json.loads((self.app / "package.json").read_text("utf8"))["version"] != "1.1.0":
            raise ValueError("Use the upstream JS Paint v1.1.0 release")
        self.out.mkdir(exist_ok=True, parents=True)
        self.check()
        self.driver = sync_playwright().start()
        try:
            self.browser = self.driver.chromium.launch(channel=channel or None, headless=True)
            ctx = self.browser.new_context(
                viewport={"width": self.width + 140, "height": self.height + 147},
                accept_downloads=False,
                service_workers="block",
                locale="en-US",
            )
            ctx.route("**/*", self._serve)
            self.page = ctx.new_page()
            self.page.add_init_script(
                f"localStorage['jspaint disable seasonal theme']='true';localStorage.width='{self.width}';localStorage.height='{self.height}';"
            )
            self.page.goto(ORIGIN + "/index.html", wait_until="load", timeout=75000)
            self.page.set_default_timeout(12000)
            self.canvas = self.page.locator("canvas.main-canvas")
            self.page.wait_for_function(
                "() => typeof selected_tool !== 'undefined' && selected_tool.id === 'TOOL_PENCIL'"
            )
            self.box = self.canvas.bounding_box()
            if not self.box or (self.box["width"], self.box["height"]) != (self.width, self.height):
                raise RuntimeError("Wrong drawing surface size")
            self.cdp = ctx.new_cdp_session(self.page)
            self.mouse = self.page.mouse
            if resume:
                source = checkpoint(resume.resolve(), surface)
                if source.parent == self.out:
                    raise ValueError("Use a fresh directory to preserve the previous version")
                with self.page.expect_file_chooser() as event:
                    self.page.keyboard.press("Control+o")
                event.value.set_files(str(source))
                self.page.wait_for_function("() => current_history_node.name === 'Open'")
                self.log(event="resume", sha256=hashlib.sha256(source.read_bytes()).hexdigest())
            elif surface.transparent:
                self.page.evaluate("() => {transparency=true}")
                self.page.locator(".menu-button").filter(has_text="Image").first.click()
                self.page.locator(".menu-row").filter(has_text="Clear Image").first.click()
                self.page.wait_for_function("() => current_history_node.name === 'Clear Image'")
            self.minimum_history = self._state()[0]
            self.current = None
            self.cfg = Config({"desktop": {"own_cursor": True, "own_cursor_fallback": "never"}})
            self.executor = Executor(self, PolicyEngine(self.cfg), self.cfg, NullHUD(), NullMonitor())
            self.n = 0
            self.points_sent = 0
            self.cursor = (0, 0)
        except BaseException:
            self.close()
            raise

    def _serve(self, route):
        u = urlsplit(route.request.url)
        file = (self.app / unquote(u.path).lstrip("/")).resolve()
        if (
            u.scheme != "https"
            or u.netloc != "jspaint.test"
            or not file.is_relative_to(self.app)
            or not file.is_file()
        ):
            return route.abort()
        kind = (
            {".js": "application/javascript", ".css": "text/css"}.get(file.suffix)
            or mimetypes.guess_type(str(file))[0]
            or "application/octet-stream"
        )
        return route.fulfill(status=200, body=file.read_bytes(), content_type=kind)

    def close(self):
        try:
            if hasattr(self, "browser"):
                self.browser.close()
        finally:
            self.driver.stop()

    def check(self):
        if (self.out / "STOP").exists():
            raise InterruptedError("Operator stopped the session")
        if hasattr(self, "page") and not self.page.url.startswith(ORIGIN + "/index.html"):
            raise InterruptedError("Page changed")

    def log(self, **kwargs):
        with (self.out / "gestures.jsonl").open("a", encoding="utf8") as f:
            print(json.dumps({"time": round(time.time(), 3), **kwargs}, ensure_ascii=False), file=f)

    def _state(self):
        self.check()
        return self.page.evaluate(
            "() => [undos.length, current_history_node.name, selected_tool.id, selected_tool.points?.length || 0]"
        )

    def cursor_pos(self):
        return self.cursor

    def observe(self, **kw):
        self.check()
        area = (0, 0, self.width, self.height)
        fg = WindowInfo(1, "JS Paint", "jspaint", "Page", area, True)
        return Observation(
            created_at=time.time(),
            monitor=area,
            capture=area,
            image_size=area[2:],
            foreground=fg,
            pinned=True,
        )

    def _prepare(self, op, color, width):
        name = {
            "pen": "Pencil",
            "erase": "Eraser/Color Eraser",
            "dot": "Pencil",
            "shape": "Polygon",
            "oval": "Ellipse",
            "fill": "Fill With Color",
        }[op]
        if name != self.current:
            self.page.locator('.tool[title="' + name + '"]').click()
            self.current = name
        # Set palette and tool options, never pixels or drawing commands. JS Paint
        # handles the pointer events itself and adds a real history entry per gesture.
        self.page.evaluate(
            """([name,color,width]) => {
            if (selected_tool.name !== name) throw Error('Tool changed');
            aliasing=false;
            selected_colors.foreground = color;
            selected_colors.background = color;
            stroke_size=1;
            if (name === 'Pencil') pencil_size=width;
            if (name === 'Eraser/Color Eraser') {
                if (!transparency) throw Error('Canvas is opaque');
                eraser_size=width;
            }
            if (name === 'Polygon' || name === 'Ellipse') {
               selected_tool.$options.fill=true;
               selected_tool.$options.stroke=false;
            }
        }""",
            [name, color, width],
        )

    def _gesture(self, abort_check):
        def pos(p):
            if abort_check():
                raise InterruptedError("Cancelled")
            self.check()
            self.points_sent += 1
            self.cursor = p
            return (self.box["x"] + p[0], self.box["y"] + p[1])

        op, color, width, points = self.plan
        self._prepare(op, color, width)
        if len(points) == 1:
            self.mouse.click(*pos(points[0]))
        else:
            self.mouse.move(*pos(points[0]))
            self.mouse.down()
            try:
                for p in points[1:2] if op == "shape" else points[1:]:
                    self.mouse.move(*pos(p))
            finally:
                self.mouse.up()
            if op == "shape":
                for p in points[2:]:
                    self.mouse.click(*pos(p))
        self.check()
        return True, "JS Paint"

    def click_background(self, hwnd, x, y, button="left", count=1, element=None, abort_check=None):
        if hwnd != 1 or self.plan[3] != [(x, y)] or button != "left" or count != 1:
            return False, "Click mapping changed"
        return self._gesture(abort_check)

    def drag_background(self, hwnd, x1, y1, x2, y2, abort_check=None):
        pts = self.plan[3]
        if hwnd != 1 or (x1, y1) != pts[0] or (x2, y2) != pts[-1]:
            return False, "Drag mapping changed"
        return self._gesture(abort_check)

    def apply(self, line, gesture):
        self.check()
        op, _, _, points = gesture
        t0 = time.monotonic()
        if op == "save":
            return
        before = self._state()[0]
        npoints = self.points_sent
        if op == "undo":
            if before <= self.minimum_history:
                raise ValueError("Nothing to undo")
            self.page.keyboard.press("Control+z")
            self.current = None
        else:
            self.plan = gesture
            x, y = points[0]
            x2, y2 = points[-1]
            cmd = (
                Command("click", {"x": x, "y": y})
                if len(points) == 1
                else Command("drag", {"x1": x, "y1": y, "x2": x2, "y2": y2})
            )
            _, result = self.executor.execute(cmd, self.observe(), Mode.REVIEW)
            if not result.ok:
                raise RuntimeError(result.detail)
        state = self._state()
        if state[3] or state[0] - before != (-1 if op == "undo" else 1):
            raise RuntimeError(f"Unexpected JS Paint history {before} -> {state}")
        self.n += 1
        self.log(
            event="action",
            index=self.n,
            line=line,
            points=self.points_sent - npoints,
            history=state,
            seconds=round(time.monotonic() - t0, 3),
        )

    def snapshot(self):
        self.check()
        self.mouse.move(self.width + 110, self.height + 40)
        # Export the actual application canvas without the cursor or toolbar.
        png = base64.b64decode(self.canvas.evaluate("canvas=>canvas.toDataURL('image/png').split(',')[1]"))
        with Image.open(io.BytesIO(png)) as pic:
            if pic.size != (self.width, self.height):
                raise RuntimeError("Invalid export size")
            pic.verify()
        (self.out / "drawing.tmp").write_bytes(png)
        (self.out / "drawing.tmp").replace(self.out / "drawing.png")
        shot = self.cdp.send(
            "Page.captureScreenshot",
            {"format": "png", "clip": {**self.box, "scale": min(1, 1200 / max(self.width, self.height))}},
        )
        preview = base64.b64decode(shot["data"])
        (self.out / "view.png").write_bytes(preview)
        self.page.screenshot(path=str(self.out / "window.png"))
        # JS Paint stores an entire RGBA canvas per undo. Bound memory in long
        # sessions. The external audit trail keeps every successful gesture.
        if self.page.evaluate("""() => {
            if (undos.length <= 32) return false;
            undos.splice(0, undos.length - 32);
            root_history_node=undos[0];
            root_history_node.parent=null;
            return true;
        }"""):
            self.minimum_history = 0
        self.log(
            event="snapshot", actions=self.n, points=self.points_sent, sha256=hashlib.sha256(png).hexdigest()
        )
        return preview

    def respond(self, commands=None):
        self.check()
        completed = 0
        result = "JS Paint ready."
        if commands is not None:
            self.log(event="request", commands=commands)
            try:
                gestures = batch(commands, self.surface)
                for line, gesture in gestures:
                    self.apply(line, gesture)
                    completed += 1
                result = f"Completed all {completed} commands. Inspect the updated canvas."
            except (ValueError, RuntimeError) as exc:
                result = f"Stopped after {completed} complete commands. {exc}"
                self.log(event="error", detail=result)
        result += f" Logical drawing coordinates {self.surface.bounds}. Native scale {self.surface.scale}x."
        return [_text(result), _image(self.snapshot(), "image/png")]

    def detail(self, box):
        self.check()
        x, y, w, h = box
        if (
            min(x, y) < 0
            or min(w, h) < 1
            or max(w, h) * self.surface.scale > 1500
            or x + w > self.surface.width
            or y + h > self.surface.height
        ):
            raise ValueError("Choose a smaller crop inside the canvas")
        scale = self.surface.scale
        clip = dict(
            x=self.box["x"] + x * scale,
            y=self.box["y"] + y * scale,
            width=w * scale,
            height=h * scale,
            scale=1,
        )
        raw = self.cdp.send("Page.captureScreenshot", {"format": "png", "clip": clip})
        self.log(event="inspect", box=box)
        return [
            _text(f"Detail from x={x},y={y}, {w} x {h} at {scale}x. Keep your original coordinate system."),
            _image(base64.b64decode(raw["data"]), "image/png"),
        ]


def server(app, out, channel, surface=LANDSCAPE, resume=None):
    srv = MCPServer(
        "bemtevi",
        instructions="Draw in the isolated JS Paint window only. Every path is a sequence of real JS Paint pointer movements.",
    )
    pool = ThreadPoolExecutor(max_workers=1)
    desktop = None

    def dispatch(commands=None, box=None):
        nonlocal desktop
        if desktop is None:
            desktop = PaintDesktop(app, out, channel, surface, resume)
        if box:
            return desktop.detail(box)
        return desktop.respond(commands)

    @srv.tool(structured_output=False)
    async def bemtevi_observe(x: int = 0, y: int = 0, width: int = 0, height: int = 0) -> list[Any]:
        """Inspect the canvas or zoom into a detail by specifying x,y,width,height in logical coordinates."""
        box = (x, y, width, height) if width or height else None
        return pool.submit(dispatch, None, box).result()

    @srv.tool(structured_output=False)
    async def bemtevi_act(commands: str) -> list[Any]:
        """Draw up to 20 newline-separated gestures in order. Each auto-saved batch returns the canvas.
        shape RRGGBB Mx y Lx y Qcx cy x y Cc1x c1y c2x c2y x y Z draws a solid filled silhouette on top of existing work.
        pen RRGGBB WIDTH Mx y ... draws a single stroke. Paths accept absolute M L Q C Z only, one M per line.
        oval RRGGBB centerX centerY radiusX radiusY is a solid ellipse. dot RRGGBB DIAMETER x y.
        erase WIDTH Mx y ... clears a stroke to transparency in portrait mode. fill RRGGBB x y is a flood-fill.
        undo undoes one gesture (32 recent steps). save. No other syntax. Fractional coordinates and widths accepted.
        Use logical coordinates from observe. Keep all lines within frame. Choose shapes over flood fills."""
        return pool.submit(dispatch, commands).result()

    try:
        srv.run("stdio")
    finally:
        if desktop is not None:
            pool.submit(desktop.close).result()
        pool.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--channel", default="")
    parser.add_argument("--portrait", action="store_true")
    parser.add_argument(
        "--resume", type=Path, help="Begin with the last saved PNG from another studio session"
    )
    args = parser.parse_args()
    server(args.app, args.out, args.channel, PORTRAIT if args.portrait else LANDSCAPE, args.resume)
