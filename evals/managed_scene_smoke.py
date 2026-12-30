"""Fixed-command Blender scene API check in a private Win32 desktop, with independent .blend readback."""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

from benchmark_target import operator_audit
from native_windows_bench import command_environment, write
from pokelegacy_bench import private_desktop
from window_transport_bench import guard

from bemtevi import __version__
from bemtevi.core.blender_events import find_blender, launch_managed_blender

PIECES = [
    {"kind": "box", "name": "House", "dimensions": [4, 3, 2.4], "position": [0, 0, 1.2], "color": [1, .85, .45]},
    {"kind": "triangular_prism", "name": "Roof", "dimensions": [4.4, 3.4, 1.6],
     "position": [0, 0, 3.2], "color": [.8, .04, .02]},
    {"kind": "box", "name": "Door", "dimensions": [.75, .12, 1.45], "position": [0, -1.5, .725],
     "color": [.28, .08, .03]},
    *[{"kind": "box", "name": "Window" + str(i), "dimensions": [.75, .08, .72], "position": [x, -1.5, 1.5],
       "color": [.1, .54, .85]} for i, x in enumerate([-1.15, 1.15])],
    {"kind": "cylinder", "name": "Chimney", "dimensions": [.43, .43, 1.55], "position": [1.25, .45, 3.4]},
    {"kind": "sphere", "name": "Sun", "dimensions": [.85, .85, .85], "position": [-3, 0, 4.3],
     "color": [1, .7, .015]},
    {"kind": "box", "name": "Grass", "dimensions": [7, 6, .12], "position": [0, 0, -.06], "color": [.2, .5, .16]},
]


async def run(folder, binding, report):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    cmd, env = command_environment(folder, binding.hwnd, binding.pid)
    params = StdioServerParameters(command=cmd[0], args=cmd[1:], env=env)
    with open(os.devnull, "w") as log:
        async with stdio_client(params, errlog=log) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()

                async def step(label, tool, **kwargs):
                    guard()
                    started = time.perf_counter()
                    reply = await session.call_tool("bemtevi_" + tool, kwargs)
                    text = "\n".join(part.text for part in reply.content if part.type == "text")
                    report["calls"][label] = {"elapsed_ms": round(1000*(time.perf_counter()-started)),
                                              "status": text[:240]}
                    write(folder/"result.json", report)
                    for part in reply.content:
                        if part.type == "image":
                            (folder/(label+".png")).write_bytes(base64.b64decode(part.data))
                            break
                    return text

                view = await step("initial", "observe")
                if "scene_creation=true" not in view:
                    raise RuntimeError("Managed scene not available")
                result = await step("build", "act", workflow=[{"create": obj} for obj in PIECES])
                if not result.startswith(f"SCENE: Blender confirmed {len(PIECES)} new objects"):
                    raise RuntimeError("Scene addition unconfirmed")
                await asyncio.sleep(.8)
                await step("view", "observe")
                await step("save", "act", commands="press ctrl+s")
                await asyncio.sleep(1.2)
                await step("final", "observe")


def worker(folder, exe):
    import win32gui
    import win32process

    guard()
    report = {"version": __version__, "model_calls": 0, "calls": {}, "verified": False}
    binding = launch_managed_blender(folder/"profile"/"managed-blenders", blender=exe, allow_scene=True,
                                     window_rect=(-1680, 48, -250, 980), timeout=90)
    try:
        # The bridge can be ready before the first OpenGL presentation.
        time.sleep(2.5)
        from bemtevi.core.workspace import WorkspaceDesktop

        os.environ["BEMTEVI_HOME"] = str(folder / "profile")
        desktop = WorkspaceDesktop(f"hwnd:{binding.hwnd}:pid:{binding.pid}", transport="auto")
        try:
            desktop.refresh_scope()
            view = desktop.observe(private=True, include_image=False)
            report["capabilities"] = desktop.input_capabilities()
            write(folder/"result.json", report)
            if not view.pinned:
                raise RuntimeError("Wrong managed window")
            desktop.observe(private=True, include_image=True)
        finally:
            desktop.close()
        asyncio.run(run(folder, binding, report))
        guard()
        project = Path(binding.project)
        if not project.resolve().is_relative_to(folder) or project.name != "Untitled.blend":
            raise RuntimeError("Unexpected project")
        profile = folder / "verify"
        profile.mkdir()
        env = dict(os.environ, BLENDER_USER_CONFIG=str(profile), BLENDER_USER_SCRIPTS=str(profile),
                   BLENDER_USER_DATAFILES=str(profile), TEMP=str(profile), TMP=str(profile))
        inspect = Path(__file__).with_name("fixtures") / "blender_geometry_verify.py"
        output = folder / "geometry.json"
        subprocess.run([exe, "--background", "--factory-startup", "--disable-autoexec", project,
                        "--python-exit-code", "1", "--python", inspect, "--", folder],
                       env=env, cwd=folder, check=True, timeout=40, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        data = json.loads(output.read_text(encoding="utf8"))
        rows = {row["name"]: row for row in data["objects"]}
        report["verified"] = len(rows) == len(PIECES) and all(
            row["name"] in rows and rows[row["name"]]["dimensions"] == row["dimensions"]
            and rows[row["name"]]["location"] == row["position"] for row in PIECES)
        write(folder/"result.json", report)
    finally:
        if win32gui.IsWindow(binding.hwnd) and win32process.GetWindowThreadProcessId(binding.hwnd)[1] == binding.pid:
            win32gui.PostMessage(binding.hwnd, 16, 0, 0)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--blender", type=Path)
    p.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--timeout", type=float, default=190)
    args = p.parse_args()
    folder = args.out.resolve()
    exe = find_blender(args.blender)
    if args.worker:
        try:
            worker(folder, exe)
        except Exception:
            (folder/"worker-error.txt").write_text(traceback.format_exc(), encoding="utf8")
            raise
        return
    folder.mkdir(exist_ok=False, parents=True)
    with operator_audit(folder):
        private_desktop(folder, False, args.timeout, worker_script=Path(__file__).resolve(),
                        worker_args=("--blender", str(exe)))
    verified = json.loads((folder/"result.json").read_text(encoding="utf8"))["verified"]
    print("Verified:", verified)
    if not verified:
        sys.exit(1)


if __name__ == "__main__":
    main()
