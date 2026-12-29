"""A blank, isolated drawing surface for end-to-end Bemtevi MCP experiments.

The model issues real click/drag commands via the Bemtevi server. The desktop
itself is synthetic: only the canvas is visible, no user input or OS windows.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from PIL import Image, ImageColor, ImageDraw

from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.types import ElementInfo
from bemtevi.engines import EngineRun, find_exe
from bemtevi.mcp_clients import DESKTOP_TOOLS, CodexStreamParser, codex_command
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime

COLORS = {
    "ink": "#17243c", "orange": "#f08b32", "gold": "#ffc04c", "cream": "#fff0cf",
    "pink": "#f5788b", "red": "#d63e4b", "teal": "#1d9c92", "blue": "#417ed2",
    "green": "#87b755", "violet": "#8554ad", "brown": "#864931", "white": "#ffffff",
}
SIZES = (3, 6, 12, 24, 48)
TOP = 60
WIDTH, HEIGHT = 1000, 700


class DrawingDesktop(FakeDesktop):
    def __init__(self, out: Path):
        super().__init__(WIDTH, HEIGHT + TOP)
        self.out = out
        out.mkdir(exist_ok=True, parents=True)
        self.canvas = Image.new("RGB", (WIDTH, HEIGHT), "white")
        self.windows[0].title = "Bemtevi | Isolated canvas"
        self.windows[0].rect = (0, 0, WIDTH, HEIGHT + TOP)
        self._elements = []
        for i, name in enumerate([*COLORS, *(str(n) + "px" for n in SIZES), "Fill", "Pen", "Undo"]):
            x = i * 50
            self._elements.append(ElementInfo(i + 1, "ButtonControl", name, (x, 0, x + 49, 59)))
        self.color, self.size, self.fill = "ink", 6, False
        self.undo: list[Image.Image] = []
        self.actions = []
        self.focused_id = 0

    def observe(self, **kwargs):
        obs = super().observe(**{**kwargs, "include_image": False})
        obs.notes = [
            f"Canvas x=0..999 y=60..759. {self.color}, {self.size}px, {'Fill' if self.fill else 'Pen'}. "
            "click #N selects toolbar. Drag draws one straight segment. Click draws a dot or fills a region."
        ]
        if kwargs.get("include_image", True):
            view = Image.new("RGB", (WIDTH, HEIGHT + TOP), "#101721")
            view.paste(self.canvas, (0, TOP))
            d = ImageDraw.Draw(view)
            for e in self._elements:
                x = e.center[0]
                if e.name in COLORS:
                    d.rounded_rectangle((x-14, 5, x+14, 31), 6, COLORS[e.name], outline="#b7c2d3")
                else:
                    d.text((x, 18), e.name, fill="white", anchor="mm")
                d.text((x, 43), f"#{e.id}", fill="#cdd9ee", anchor="mm")
                if e.name in (self.color, f"{self.size}px", "Fill" if self.fill else "Pen"):
                    d.line((x-17, 56, x+17, 56), "#ffbf36", 3)
            buf = io.BytesIO()
            view.save(buf, "PNG")
            obs.image, obs.image_mime = buf.getvalue(), "image/png"
        return obs

    def _mark(self, x, y, x2, y2, *, dot=False):
        if not (0 <= x < WIDTH and 0 <= x2 < WIDTH and TOP <= y < HEIGHT+TOP and TOP <= y2 < HEIGHT+TOP):
            return False, "outside canvas"
        self.undo = [*self.undo[-19:], self.canvas.copy()]
        color = COLORS[self.color]
        a, b = (x, y-TOP), (x2, y2-TOP)
        if self.fill and dot:
            ImageDraw.floodfill(self.canvas, a, ImageColor.getrgb(color))
        else:
            pen = ImageDraw.Draw(self.canvas)
            pen.line([a, b], color, width=self.size)
            r = self.size / 2
            for px, py in (a, b):
                pen.ellipse((px-r, py-r, px+r, py+r), fill=color)
        self.actions.append(["fill" if self.fill and dot else "dot" if dot else "drag", self.color, self.size, x, y, x2, y2])
        return True, "painted"

    def click_background(self, hwnd, x, y, button="left", count=1, element=None, abort_check=None):
        if y >= TOP:
            return self._mark(x, y, x, y, dot=True)
        if not 0 <= x < WIDTH or y < 0:
            return False, "outside toolbar"
        name = self._elements[x//50].name
        if name in COLORS:
            self.color = name
        elif name.endswith("px"):
            self.size = int(name[:-2])
        elif name == "Undo":
            if not self.undo:
                return False, "nothing to undo"
            self.canvas = self.undo.pop()
        else:
            self.fill = name == "Fill"
        self.actions.append(["tool", name])
        return True, name

    def drag_background(self, hwnd, x1, y1, x2, y2, abort_check=None):
        return self._mark(x1, y1, x2, y2)

    def save(self):
        self.canvas.save(self.out / "drawing.png")
        (self.out / "strokes.json").write_text(json.dumps(self.actions), "utf-8")


def server(out: Path):
    cfg = Config()
    cfg.set("desktop.own_cursor", False)
    cfg.set("desktop.background", True)
    cfg.set("desktop.monitor_isolation", False)
    board = DrawingDesktop(out)
    rt = Runtime(cfg, desktop=board, fake=True, headless=True, no_hooks=True)
    inner = build_server(rt)
    srv = MCPServer("bemtevi", instructions="Only a blank local canvas. Draw via click and drag using Bemtevi.")

    @srv.tool(structured_output=False)
    async def bemtevi_observe() -> list[Any]:
        """View the current canvas, toolbar, colors and brush settings."""
        return (await inner.call_tool("bemtevi_observe", {})).content

    @srv.tool(structured_output=False)
    async def bemtevi_act(commands: str, include_image: bool = True) -> list[Any]:
        """Send up to 24 newline-separated commands: click #N, click X Y or drag X1 Y1 X2 Y2. Auto-saves."""
        for line in commands.splitlines():
            if line.strip() and parse_line(line).kind not in ("click", "drag"):
                raise ValueError("click and drag only")
        result = await inner.call_tool("bemtevi_act", {
            "commands": commands, "mode": "review", "include_image": include_image, "background": True,
        })
        board.save()
        return result.content

    return srv


def replay(out: Path, *, video: bool = False) -> dict:
    """Independently reproduce all strokes and compare the final raster byte-for-byte."""
    board = DrawingDesktop(out)
    strokes = json.loads((out / "strokes.json").read_text("utf-8"))
    palette = {el.name: el.center for el in board._elements}
    process = None
    if video:
        process = subprocess.Popen([
            "ffmpeg", "-loglevel", "error", "-n", "-f", "rawvideo", "-pixel_format", "rgb24",
            "-video_size", f"{WIDTH}x{HEIGHT}", "-framerate", "24", "-i", "pipe:0",
            "-an", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(out / "replay.mp4"),
        ], stdin=subprocess.PIPE)

    def frames(count):
        if process:
            data = board.canvas.tobytes()
            for _ in range(count):
                process.stdin.write(data)

    try:
        frames(7)
        for step in strokes:
            if step[0] == "tool":
                board.click_background(101, *palette[step[1]])
            else:
                _, color, size, x1, y1, x2, y2 = step
                if (board.color, board.size) != (color, size):
                    raise ValueError("Inconsistent brush state")
                if step[0] == "drag":
                    board.drag_background(101, x1, y1, x2, y2)
                else:
                    board.click_background(101, x1, y1)
                frames(4 if step[0] == "fill" else 2)
        frames(48)
    finally:
        if process:
            process.stdin.close()
            if process.wait(timeout=30):
                raise RuntimeError("Falha ao gerar a reprodução.")
    path = out / "drawing.png"
    with Image.open(path) as original:
        if board.actions != strokes or original.size != board.canvas.size or original.tobytes() != board.canvas.tobytes():
            raise ValueError("Replay mismatch")
    return {"verified": True, "actions": dict(Counter(a[0] for a in strokes)),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def draw_with_codex(out: Path, model: str, subject: str):
    """Start an explicitly requested catalog model. The Codex account's usage limits apply."""
    cli = find_exe("codex")
    if not cli:
        raise SystemExit("Instale o Codex CLI e faça login.")
    out.mkdir(exist_ok=True, parents=True)
    if any(out.iterdir()):
        raise SystemExit("Escolha uma nova pasta de saída para preservar a tentativa anterior.")
    command = codex_command(cli, model, [sys.executable, str(Path(__file__).resolve()), "--out", str(out)],
                            tool_names=DESKTOP_TOOLS)
    prompt = (
        f"Desenhe {subject} com bastante capricho na tela do bemtevi. Escolha a composição, cores e todos "
        "os traços. Use apenas as ferramentas MCP bemtevi_observe e bemtevi_act, sem código, terminal, "
        "arquivos, outros agentes ou imagens externas. Observe antes de agir. O quadro branco ocupa "
        "x=0..999 e y=60..759. Use click #N para escolher cor, espessura, Fill, Pen ou Undo. "
        "drag X1 Y1 X2 Y2 desenha um segmento. click X Y desenha um ponto ou preenche uma região em "
        "Fill. Envie até 24 linhas por lote. Confira visualmente e retoque antes de terminar. "
        "O quadro é salvo automaticamente. Responda numa frase em português."
    )
    events = []
    started = time.monotonic()
    run = EngineRun(command, CodexStreamParser(), prompt_stdin=prompt, on_event=events.append)
    run.start()
    if not run.wait(timeout=900):
        run.stop()
        raise SystemExit("Tempo esgotado.")
    done = [e["name"] for e in events if e["type"] == "tool" and e["status"] == "completed"]
    errors = [e for e in events if e["type"] == "error" or (e["type"] == "exit" and e["code"])]
    steps = out / "strokes.json"
    actions = json.loads(steps.read_text("utf-8")) if steps.exists() else []
    report = {
        "model": model, "synthetic_desktop": True, "prompt": prompt, "seconds": round(time.monotonic()-started, 2),
        "calls": dict(Counter(done)), "actions": dict(Counter(a[0] for a in actions)), "errors": errors,
        "completed": bool("bemtevi_observe" in done and "bemtevi_act" in done and not errors
                          and any(a[0] == "drag" for a in actions) and (out / "drawing.png").is_file()),
    }
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print({k: v for k, v in report.items() if k != "prompt"})
    return 0 if report["completed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--draw", metavar="SUBJECT", help="solicita uma execução real pelo Codex CLI")
    action.add_argument("--replay", action="store_true", help="confere os traços e gera replay.mp4 com ffmpeg")
    parser.add_argument("--model", default="gpt-6.1-terra")
    args = parser.parse_args()
    output = args.out.resolve()
    os.environ.update(BEMTEVI_HOME=str(output / "state"), BEMTEVI_NATIVE="0", BEMTEVI_NO_VOICE="1")
    if args.draw:
        raise SystemExit(draw_with_codex(output, args.model, args.draw))
    if args.replay:
        print(json.dumps(replay(output, video=True)))
        raise SystemExit(0)
    server(output).run("stdio")
