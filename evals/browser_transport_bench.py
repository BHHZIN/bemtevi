"""Verify automatic browser transport through the ordinary Bemtevi MCP server.

No model or real account. All inputs go through the actual MCP observe/act
tools in a private inactive desktop. The independent HTTP fixture verifies
clicks, pointer paths, text and scroll; the last frame verifies drawn pixels.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from browser_cdp_bench import FixtureServer, edge_target
from browser_game_bench import browser_window
from PIL import Image
from pokelegacy_bench import private_desktop

from bemtevi.config import Config
from bemtevi.core.browser_cdp import launch_managed_browser, try_connect
from bemtevi.core.workspace import window_pixels


def config_for(home: Path, hwnd: int, pid: int):
    selector = f"hwnd:{hwnd}:pid:{pid}"
    config = Config(path=home / "config.toml")
    config.set("desktop.workspace", selector)
    config.set("desktop.workspace_input", "auto")
    config.set("stream.mcp_continuous", True)
    config.set("safety.mode", "review")
    config.set("safety.private", True)
    config.save()
    return selector


def snapshot(response, name: str, folder: Path):
    images = [part for part in response.content if part.type == "image"]
    if not images:
        raise RuntimeError("MCP did not return the requested screenshot")
    picture = base64.b64decode(images[0].data, validate=True)
    with Image.open(io.BytesIO(picture)) as image:
        image.save(folder / name)
        return image.size


async def run_tools(folder: Path, home: Path, hwnd: int, pid: int, commands: list[tuple[str, str]]):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    selector = config_for(home, hwnd, pid)
    launcher = Path(sys.executable).with_name("bemtevi.exe")
    env = dict(os.environ)
    env.update(BEMTEVI_HOME=str(home), BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1",
               BEMTEVI_NO_POPUP="1", BEMTEVI_MCP_UI="0", BEMTEVI_AGENT_CURSOR="1", PYTHONUTF8="1")
    parameters = StdioServerParameters(command=str(launcher), args=["mcp", "--client-mode", "review",
                                      "--background", "--private", "--workspace", selector, "--workspace-input", "auto"], env=env)
    calls = []
    with open(os.devnull, "w") as errlog:
        async with stdio_client(parameters, errlog=errlog) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                await session.initialize()

                async def call(tool, label, arguments):
                    started = time.perf_counter()
                    response = await session.call_tool(tool, arguments)
                    text = "\n".join(part.text for part in response.content if part.type == "text")
                    lines = text.splitlines()
                    route = [line for line in lines if "Chromium page" in line or
                             (line.startswith("note:") and "CDP:" in line)]
                    calls.append({"label": label, "tool": tool, "duration_ms": round((time.perf_counter()-started)*1000, 3),
                                  "is_error": bool(response.is_error), "cdp": bool(route),
                                  "details": [line for line in lines if any(token in line for token in
                                              ("DENIED", "FAILED", "INVALIDO", "-> ok", "-> failed", "Transporte de navegador", "Chromium"))],
                                  "route": route})
                    return response

                initial = await call("bemtevi_observe", "initial observation", {})
                initial_size = snapshot(initial, "initial-mcp.png", folder)
                for label, command in commands:
                    await call("bemtevi_act", label, {"commands": command})
                    if label != "password rejection" and not any("-> ok" in line for line in calls[-1]["details"]):
                        break  # A failed action invalidates the observation; never replay blindly.
                final = await call("bemtevi_observe", "final observation", {})
                final_size = snapshot(final, "final-mcp.png", folder)
    return {"calls": calls, "initial_size": initial_size, "final_size": final_size}


def commands_for(viewport, outer, edge):
    def point(x, y):
        return f"{viewport[0]-outer[0]+x} {viewport[1]-outer[1]+y}"

    start = point(80, 40)
    path = " ".join(point(x, y) for x, y in [(60, 240), (105, 265), (150, 290), (210, 315), (285, 350)])
    return [("click", f"click {start}"), ("narrow scrollbar-edge click", f"click {point(*edge)}"), ("stroke", f"stroke {path}"),
            ("focus text", f"click {point(90, 100)}"), ("unicode text", 'type "Bemtevi✓"'),
            ("Ctrl+A", "press ctrl+a"), ("replace text", 'type "Verified"'),
            ("wheel", f"scroll {point(560, 260)} 0 3"),
            ("focus protected test field", f"click {point(90, 155)}"),
            ("password rejection", 'type "BlockedSynthetic"')]


def collect_fixture(server):
    time.sleep(.4)
    with server.lock:
        return list(server.events)


def managed_trial(folder: Path, server, timeout, *, primary=False):
    import win32api
    import win32gui

    folder.mkdir()
    home = folder / "profile"
    placement = (-1530, 30, -370, 970)
    if primary:
        l, t, r, b = win32api.GetMonitorInfo(win32api.MonitorFromPoint((0, 0)))['Work']
        placement = (l+20, t+20, min(l+1180, r-20), min(t+960, b-20))
    binding = launch_managed_browser(home / "managed-browsers", f"http://127.0.0.1:{server.server_port}/",
                                     window_rect=placement, timeout=min(timeout, 35))
    # The regression controller measures only the fixture geometry here. All
    # mutations below go through ordinary MCP, not the direct CDP API.
    cdp = try_connect(home / "managed-browsers", binding.hwnd, binding.pid)
    if cdp is None:
        raise RuntimeError("Managed browser registration absent")
    viewport = cdp.viewport_rect()
    cdp.close()
    try:
        outer = win32gui.GetWindowRect(binding.hwnd)
        primary_actual = bool(win32api.GetMonitorInfo(win32api.MonitorFromWindow(binding.hwnd))["Flags"] & 1)
        if primary and not primary_actual:
            raise RuntimeError("Managed test window was not on the primary monitor")
        with window_pixels(binding.hwnd, outer) as initial:
            x, y = viewport[0]-outer[0], viewport[1]-outer[1]
            with initial.crop((x, y, x+viewport[2]-viewport[0], y+viewport[3]-viewport[1])) as content:
                edge = edge_target(content)
        calls = asyncio.run(asyncio.wait_for(run_tools(folder, home, binding.hwnd, binding.pid,
                                                        commands_for(viewport, outer, edge)), timeout=timeout))
        with window_pixels(binding.hwnd, outer) as real:
            real.save(folder / "final-window.png")
            x, y = viewport[0]-outer[0], viewport[1]-outer[1]
            with real.crop((x+30, y+200, x+430, y+440)) as canvas:
                ink = sum(1 for red, green, blue in canvas.convert("RGB").getdata() if green > 80 and red < 40 and blue < 160)
        events = collect_fixture(server)
        kinds = [event["event"] for event in events]
        receipts = calls["calls"]
        deny = next((row for row in receipts if row["label"] == "password rejection"), None)
        protected_denied = bool(deny and (deny["is_error"] or any(any(token in line.lower() for token in
                                ("denied", "failed", "refused", "bloquead", "negad")) for line in deny["details"])))
        expected = [row for row in receipts if row["tool"] == "bemtevi_act" and row["label"] != "password rejection"]
        success = (receipts[0]["cdp"] and len(expected) == 9 and all(any("-> ok" in line and "Chromium" in line for line in row["details"])
                   for row in expected) and kinds.count("click") == 1 and kinds.count("edge_click") == 1 and kinds.count("down") == kinds.count("up") == 1
                   and kinds.count("move") >= 4 and ink > 1000 and "protected_focus" in kinds and protected_denied
                   and "unexpected_password_input" not in kinds and "scroll" in kinds
                   and {"event": "text", "value": "Verified"} in events)
        result = {**calls, "verified": success, "viewport": viewport, "ink_pixels": ink, "events": events,
                  "protected_field_denied": protected_denied, "expected_transport": "cdp", "primary_monitor": primary_actual}
        (folder / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        return result
    finally:
        if win32gui.IsWindow(binding.hwnd):
            win32gui.PostMessage(binding.hwnd, 0x0010, 0, 0)


def fallback_trial(folder: Path, server, timeout):
    import win32gui

    folder.mkdir()
    proc, hwnd, pid = browser_window(server, "Bemtevi CDP transport fixture", folder)
    try:
        time.sleep(.5)
        if try_connect(folder / "profile" / "managed-browsers", hwnd, pid) is not None:
            raise RuntimeError("Unmanaged browser incorrectly registered")
        # Same app-mode browser geometry validated by the original fixture.
        calls = asyncio.run(asyncio.wait_for(run_tools(folder, folder / "profile", hwnd, pid,
                                                        [("click", "click 88 71")]), timeout=timeout))
        events = collect_fixture(server)
        click = calls["calls"][1]
        ok = not calls["calls"][0]["cdp"] and not click["cdp"] and any("-> ok" in line for line in click["details"]) and \
            sum(event["event"] == "click" for event in events) == 1
        result = {**calls, "verified": ok, "expected_transport": "messages", "events": events}
        (folder / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        return result
    finally:
        if win32gui.IsWindow(hwnd):
            win32gui.PostMessage(hwnd, 0x0010, 0, 0)
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            proc.terminate()


def worker(folder, timeout, primary=False):
    results = {}
    trials = (("managed", managed_trial),) if primary else (("managed", managed_trial), ("fallback", fallback_trial))
    for name, trial in trials:
        server = FixtureServer()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            results[name] = trial(folder / name, server, timeout, primary=primary) if name == "managed" else trial(folder / name, server, timeout)
        finally:
            server.shutdown()
            server.server_close()
    (folder / "result.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=65)
    parser.add_argument("--primary", action="store_true", help="Run only the managed fixture on primary-monitor coordinates in the private desktop.")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder = args.out.resolve()
    if args.worker:
        try:
            worker(folder, args.timeout, args.primary)
        except Exception:
            import traceback

            (folder / "worker-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
    else:
        folder.mkdir(parents=True, exist_ok=False)
        private_desktop(folder, False, args.timeout*2, worker_script=Path(__file__).resolve(),
                        worker_args=("--primary",) if args.primary else ())
        print((folder / "result.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
