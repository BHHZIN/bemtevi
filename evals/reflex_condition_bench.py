"""Controlled real-window MCP timing of the local visual reflex, without a model.

The original Pulse Targets fixture is independently scored by its local server.
The controller only supplies the visible Start button, grid and active color to
the regular Bemtevi MCP tool; it never supplies target locations or their order.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from browser_game_bench import GameServer, ReflexState, browser_window
from pokelegacy_bench import private_desktop

from bemtevi import __version__

GRID = (158, 321, 1002, 697)
START = (207, 735)


async def run_tools(folder, selector, state):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    from bemtevi.config import Config

    home = folder / "profile"
    cfg = Config(path=home / "config.toml")
    cfg.set("desktop.workspace", selector)
    cfg.set("desktop.workspace_input", "messages")
    cfg.set("stream.mcp_continuous", True)
    cfg.set("safety.mode", "review")
    cfg.set("safety.private", True)
    cfg.save()
    launcher = Path(sys.executable).with_name("bemtevi.exe")
    env = dict(os.environ)
    env.update(BEMTEVI_HOME=str(home), BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1",
               BEMTEVI_NO_POPUP="1", BEMTEVI_MCP_UI="0", BEMTEVI_AGENT_CURSOR="1", PYTHONUTF8="1")
    params = StdioServerParameters(command=str(launcher),
                                  args=["mcp", "--client-mode", "review", "--background", "--private",
                                        "--workspace", selector, "--workspace-input", "messages"], env=env)
    calls = []
    started = time.monotonic()
    with open(os.devnull, "w") as errlog:
        async with stdio_client(params, errlog=errlog) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                await session.initialize()

                async def call(tool, arguments):
                    t0 = time.monotonic()
                    response = await session.call_tool(tool, arguments)
                    texts = [part.text for part in response.content if part.type == "text"]
                    receipt = {"tool": tool, "elapsed_s": round(time.monotonic() - started, 3),
                               "duration_s": round(time.monotonic() - t0, 3), "error": bool(response.is_error),
                               "feedback": [line for text in texts for line in text.splitlines()
                                            if any(token in line for token in ("DENIED", "FAILED", "Reactions:", "INVALIDO"))]}
                    calls.append(receipt)
                    return response

                observed = await call("bemtevi_observe", {})
                if observed.is_error or not any(part.type == "image" for part in observed.content):
                    raise RuntimeError("Initial bound observation failed")
                await call("bemtevi_act", {"commands": f"click {START[0]} {START[1]}"})
                with state.lock:
                    if state.started is None:
                        raise RuntimeError("Fixture did not start through the real browser UI")
                request = {"region": list(GRID), "condition": "color", "color": "#6ec6bf", "action": "click_match",
                           "tolerance": 24, "min_pixels": 40, "max_pixels": 100000, "poll_ms": 80}
                await call("bemtevi_act", {"commands": "", "reflex": {**request, "timeout_ms": 30000, "repeat": 5}})
                with state.lock:
                    remaining = len(state.remaining)
                if remaining and not state.done:
                    await call("bemtevi_act", {"commands": "", "reflex": {**request, "timeout_ms": 12000, "repeat": remaining}})
                while time.monotonic() - state.started < 37:
                    with state.lock:
                        if state.snapshot()["done"]:
                            break
                    await asyncio.sleep(.1)
    with state.lock:
        snapshot = state.snapshot()
        correct_reactions = [event["reaction_s"] for event in state.events if event["correct"]]
        return {"version": __version__, "model_calls": 0, "verified_win": snapshot["win"],
                "elapsed_s": round(state.completed_at - started, 3) if state.completed_at else None,
                "first_action_s": round(state.first_action - started, 3) if state.first_action else None,
                "score": state.hits, "possible_score": len(state.targets), "invalid": state.invalid,
                "median_correct_reaction_s": statistics.median(correct_reactions) if correct_reactions else None,
                "target_window_s": state.window_s, "calls": calls, "events": state.events}


def worker(folder, timeout):
    import win32gui

    from bemtevi.core.workspace import window_pixels

    state = ReflexState()
    title = "Grid Quest reflex " + uuid.uuid4().hex[:7]
    server = GameServer(state, title)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    proc = None
    hwnd = 0
    try:
        proc, hwnd, pid = browser_window(server, title, folder)
        rect = win32gui.GetWindowRect(hwnd)
        time.sleep(.5)
        with window_pixels(hwnd, rect) as image:
            if image.size != (1160, 940) or image.getpixel((206, 745))[:3] != (137, 211, 162):
                raise RuntimeError("Fixture UI geometry changed; remeasure the visible Start button and grid")
            image.save(folder / "initial.png")
        report = asyncio.run(asyncio.wait_for(run_tools(folder, f"hwnd:{hwnd}:pid:{pid}", state), timeout=timeout))
        with window_pixels(hwnd, rect) as image:
            image.save(folder / "final.png")
        (folder / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    finally:
        if hwnd and win32gui.IsWindow(hwnd):
            win32gui.PostMessage(hwnd, 0x0010, 0, 0)
        if proc is not None:
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.terminate()
        server.shutdown()
        server.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=75)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    out = args.out.resolve()
    if args.worker:
        try:
            worker(out, args.timeout)
        except Exception:
            import traceback

            (out / "worker-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
    else:
        out.mkdir(parents=True, exist_ok=False)
        private_desktop(out, False, args.timeout, worker_script=Path(__file__).resolve())
        print((out / "result.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
