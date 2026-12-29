"""Verify exact native UIA and visible message routing through ordinary MCP.

Both disposable WinForms windows are on primary-monitor coordinates in a
private, non-input desktop. A covered target must accept its accessible button
reference, deny a covered coordinate, then route a fresh visible reference through messages. Only
the fixture receipts and window captures are inspected. No model or real input.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image
from pokelegacy_bench import input_desktop_name, private_desktop

from bemtevi import __version__
from bemtevi.config import Config

ROOT = Path(__file__).resolve().parents[1]
INITIAL_COLOR = (239, 246, 250)
ACTIVE_COLOR = (191, 246, 217)
BUTTON = re.compile(r"^\s*#(\d+) Button 'Alternar cor' img=\((-?\d+),(-?\d+)\)-\((-?\d+),(-?\d+)\)", re.MULTILINE)


def guard():
    import win32api
    import win32con
    import win32service

    desk = win32service.GetThreadDesktop(win32api.GetCurrentThreadId())
    name = win32service.GetUserObjectInformation(desk, win32con.UOI_NAME)
    if not name.startswith("Bemtevi-Benchmark-") or name == input_desktop_name():
        raise RuntimeError("Native control probe requires its own inactive desktop")
    return name


def make_fixture(folder, executable, label, position):
    import win32api
    import win32con
    import win32gui
    import win32process

    receipt = folder / f"{label}.receipt"
    args = [str(executable), label, str(receipt)]
    startup = win32process.STARTUPINFO()
    startup.lpDesktop = "WinSta0\\" + guard()
    startup.dwFlags = win32con.STARTF_USESHOWWINDOW
    startup.wShowWindow = win32con.SW_SHOWNOACTIVATE
    proc, thread, pid, _ = win32process.CreateProcess(str(executable), subprocess.list2cmdline(args), None,
        None, False, win32con.CREATE_UNICODE_ENVIRONMENT | win32con.CREATE_NO_WINDOW, None, str(folder), startup)
    thread.Close()
    proc.Close()
    until = time.monotonic() + 12
    while time.monotonic() < until:
        guard()
        hwnd = win32gui.FindWindow(None, label)
        if hwnd and win32gui.IsWindowVisible(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1] == pid:
            x, y = position
            win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, x, y, 640, 380,
                                  win32con.SWP_NOACTIVATE | win32con.SWP_SHOWWINDOW)
            monitor = win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd))
            if not monitor["Flags"] & 1:
                raise RuntimeError("Fixture is not on primary-monitor coordinates")
            return hwnd, pid, receipt
        time.sleep(0.03)
    raise RuntimeError("WinForms fixture did not appear")


def count_receipts(path):
    return path.read_text(encoding="utf8").splitlines().count("ok") if path.exists() else 0


def window_color(hwnd, pid):
    import win32gui
    import win32process

    from bemtevi.core.workspace import window_pixels

    guard()
    if win32process.GetWindowThreadProcessId(hwnd)[1] != pid:
        raise RuntimeError("Fixture window owner changed")
    with window_pixels(hwnd, tuple(win32gui.GetWindowRect(hwnd))) as image:
        return image.getpixel((15, 15))


def parse_button(text):
    matches = BUTTON.findall(text)
    if len(matches) != 1:
        raise RuntimeError("MCP did not expose the exact accessible Alternar cor button")
    ref, l, t, r, b = map(int, matches[0])
    return ref, ((l + r) // 2, (t + b) // 2)


def point_owner(hwnd, point):
    import win32con
    import win32gui

    l, t, _, _ = win32gui.GetWindowRect(hwnd)
    hit = win32gui.WindowFromPoint((l + point[0], t + point[1]))
    return win32gui.GetAncestor(hit, win32con.GA_ROOT) if hit else 0


def save_snapshot(response, folder, name):
    images = [part for part in response.content if part.type == "image"]
    if not images:
        raise RuntimeError("MCP did not return the requested fixture screenshot")
    with Image.open(io.BytesIO(base64.b64decode(images[0].data, validate=True))) as image:
        image.save(folder / f"{name}.png")
        return list(image.getpixel((15, 15)))


async def run_tools(folder, target, cover):
    import win32con
    import win32gui
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    hwnd, pid, path = target
    cover_hwnd, cover_pid, cover_path = cover
    home = folder / "profile"
    selector = f"hwnd:{hwnd}:pid:{pid}"
    config = Config(path=home / "config.toml")
    config.set("desktop.workspace", selector)
    config.set("desktop.workspace_input", "auto")
    config.set("stream.mcp_continuous", True)
    config.set("safety.mode", "review")
    config.set("safety.private", True)
    config.save()
    env = dict(os.environ)
    env.update(BEMTEVI_HOME=str(home), BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1", BEMTEVI_NO_POPUP="1",
               BEMTEVI_MCP_UI="0", BEMTEVI_AGENT_CURSOR="1", PYTHONUTF8="1")
    launcher = Path(sys.executable).with_name("bemtevi.exe")
    parameters = StdioServerParameters(command=str(launcher), args=["mcp", "--client-mode", "review", "--background",
        "--private", "--workspace", selector, "--workspace-input", "auto"], env=env)
    report = {"version": __version__, "workspace_input": "auto", "same_monitor_primary": True,
              "verified": False, "calls": [], "checks": {}}

    def checkpoint():
        (folder / "result.json").write_text(json.dumps(report, indent=2), encoding="utf8")

    async def call(session, tool, label, arguments, image=False):
        guard()
        started = time.perf_counter()
        response = await session.call_tool(tool, arguments)
        text = "\n".join(part.text for part in response.content if part.type == "text")
        row = {"label": label, "tool": tool, "duration_ms": round((time.perf_counter()-started)*1000, 3),
               "error": bool(response.is_error), "reply": text}
        if image:
            row["background_rgb"] = save_snapshot(response, folder, label)
        report["calls"].append(row)
        checkpoint()
        guard()
        return text

    def verify_state(target_count, target_color):
        state = {"target_receipts": count_receipts(path), "cover_receipts": count_receipts(cover_path),
                 "target_rgb": list(window_color(hwnd, pid)), "cover_rgb": list(window_color(cover_hwnd, cover_pid))}
        state["verified"] = (state["target_receipts"] == target_count and state["cover_receipts"] == 0
                             and state["target_rgb"] == list(target_color) and state["cover_rgb"] == list(INITIAL_COLOR))
        return state

    try:
        with open(os.devnull, "w") as errlog:
            async with stdio_client(parameters, errlog=errlog) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    initial = await call(session, "bemtevi_observe", "covered_initial", {}, image=True)
                    ref, point = parse_button(initial)
                    report["checks"]["covered_hit_is_cover"] = point_owner(hwnd, point) == cover_hwnd
                    report["checks"]["initial"] = verify_state(0, INITIAL_COLOR)
                    checkpoint()
                    if not report["checks"]["covered_hit_is_cover"] or not report["checks"]["initial"]["verified"]:
                        raise RuntimeError("Fixture stacking/state does not prove a covered target")

                    invoked = await call(session, "bemtevi_act", "covered_ref", {"commands": f"click #{ref}"}, image=True)
                    report["checks"]["uia"] = verify_state(1, ACTIVE_COLOR)
                    report["checks"]["uia"]["route"] = next((line for line in invoked.splitlines() if "-> ok" in line and "UIA" in line), "")
                    checkpoint()
                    if not report["checks"]["uia"]["verified"] or not report["checks"]["uia"]["route"]:
                        raise RuntimeError("Covered accessible control did not route to the target via UIA")

                    denied = await call(session, "bemtevi_act", "covered_coordinate", {"commands": f"click {point[0]} {point[1]}"})
                    report["checks"]["covered_coordinate"] = verify_state(1, ACTIVE_COLOR)
                    report["checks"]["covered_coordinate"]["denied"] = ("DENIED" in denied or "FAILED" in denied) and "-> ok" not in denied
                    checkpoint()
                    if not report["checks"]["covered_coordinate"]["verified"] or not report["checks"]["covered_coordinate"]["denied"]:
                        raise RuntimeError("A covered coordinate was not safely rejected")

                    win32gui.SetWindowPos(cover_hwnd, win32con.HWND_BOTTOM, 0, 0, 0, 0,
                                          win32con.SWP_NOACTIVATE | win32con.SWP_NOMOVE | win32con.SWP_NOSIZE)
                    visible = await call(session, "bemtevi_observe", "visible", {}, image=True)
                    ref, point = parse_button(visible)
                    report["checks"]["visible_hit_is_target"] = point_owner(hwnd, point) == hwnd
                    if not report["checks"]["visible_hit_is_target"]:
                        raise RuntimeError("Target remains covered after moving the disposable cover behind it")
                    clicked = await call(session, "bemtevi_act", "visible_ref", {"commands": f"click #{ref}"}, image=True)
                    report["checks"]["visible_ref"] = verify_state(2, INITIAL_COLOR)
                    report["checks"]["visible_ref"]["route"] = next((line for line in clicked.splitlines()
                                                                     if "-> ok" in line and "SendMessage mouse" in line), "")
                    report["verified"] = bool(report["checks"]["visible_ref"]["verified"] and report["checks"]["visible_ref"]["route"])
                    checkpoint()
    except Exception as exc:
        report["failure"] = f"{type(exc).__name__}: {exc}"
        checkpoint()
        raise
    return report


def worker(folder, timeout):
    import win32api
    import win32gui
    import win32process

    from bemtevi.core.winapi import enable_dpi_awareness

    guard()
    enable_dpi_awareness()
    os.environ["BEMTEVI_HOME"] = str(folder / "worker-profile")
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    exe = folder / "TeamTarget.exe"
    subprocess.run([str(compiler), "/nologo", "/target:winexe", "/out:" + str(exe), "/r:System.Drawing.dll",
                    "/r:System.Windows.Forms.dll", str(ROOT / "evals/fixtures/TeamTarget.cs")], check=True,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    primary = next(win32api.GetMonitorInfo(row[0]) for row in win32api.EnumDisplayMonitors() if win32api.GetMonitorInfo(row[0])["Flags"] & 1)
    l, t, r, b = primary["Work"]
    if r-l < 680 or b-t < 420:
        raise RuntimeError("Primary work area is too small for the fixtures")
    targets = []
    try:
        for label in ("Bemtevi native target", "Bemtevi covering fixture"):
            targets.append(make_fixture(folder, exe, label, (l + 25, t + 25)))
        result = asyncio.run(asyncio.wait_for(run_tools(folder, *targets), timeout=timeout))
        if not result["verified"]:
            raise RuntimeError("Native control probe did not verify the final state")
    finally:
        for hwnd, pid, _ in targets:
            if win32gui.IsWindow(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1] == pid:
                win32gui.PostMessage(hwnd, 0x0010, 0, 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=45)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder = args.out.resolve()
    if args.timeout <= 0:
        parser.error("Timeout must be positive")
    if args.worker:
        try:
            worker(folder, args.timeout)
        except Exception:
            import traceback

            (folder / "worker-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
    else:
        folder.mkdir(parents=True, exist_ok=False)
        private_desktop(folder, False, args.timeout, worker_script=Path(__file__).resolve())
        print((folder / "result.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
