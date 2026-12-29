"""Play the public PokeLegacy roguelike through a single autonomous Bemtevi client.

Only the browser window is exposed to the model. The external game has no local
authoritative verifier, so a separate operator reviews screenshots of its UI.
No authenticated account, browser automation API or game data is used.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from bemtevi import __version__

ROOT = Path(__file__).resolve().parents[1]
URL = "https://pokelegacy.net/"
MODEL = "gpt-6.1-terra"
OBJECTIVE = "Play PokeLegacy and win one battle. Stop once the win is visible in the game."


def input_desktop_name():
    from win32con import DESKTOP_READOBJECTS, UOI_NAME
    from win32service import GetUserObjectInformation, OpenInputDesktop

    with_handle = OpenInputDesktop(0, False, DESKTOP_READOBJECTS)
    try:
        return GetUserObjectInformation(with_handle, UOI_NAME)
    finally:
        with_handle.CloseDesktop()


def browser_window(folder: Path):
    from benchmark_target import managed_browser, transport

    if transport() == "cdp":
        return managed_browser(folder, URL)
    import win32con
    import win32gui
    import win32process

    browser = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft/Edge/Application/msedge.exe"
    if not browser.is_file():
        raise RuntimeError("Microsoft Edge is unavailable")
    proc = subprocess.Popen(
        [str(browser), f"--app={URL}", f"--user-data-dir={folder / 'browser'}",
         "--no-first-run", "--no-default-browser-check", "--mute-audio", "--disable-sync",
         "--disable-extensions", "--disable-background-networking", "--disable-component-update",
         "--disable-notifications", "--disable-background-timer-throttling",
         "--disable-renderer-backgrounding", "--window-position=-1530,30", "--window-size=1160,940"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    deadline = time.monotonic() + 50
    last_candidate = None
    while time.monotonic() < deadline:
        candidates = []

        def collect(hwnd, _, found=candidates):
            title = win32gui.GetWindowText(hwnd).casefold()
            if win32gui.IsWindowVisible(hwnd) and ("pokelegacy" in title or "pokélegacy" in title):
                found.append((hwnd, title))

        win32gui.EnumWindows(collect, None)
        if len(candidates) == 1:
            hwnd, title = candidates[0]
            last_candidate = hwnd
            if ".net" not in title:
                win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, -1530, 30, 1160, 940, win32con.SWP_NOACTIVATE)
                time.sleep(3)
                return proc, hwnd, win32process.GetWindowThreadProcessId(hwnd)[1]
        time.sleep(.25)
    if last_candidate and win32gui.IsWindow(last_candidate):
        return proc, last_candidate, win32process.GetWindowThreadProcessId(last_candidate)[1]
    proc.terminate()
    raise RuntimeError("PokeLegacy browser window was not found on the private desktop")


def tool_event(item, started, elapsed):
    """Project transport metadata without persisting model arguments or image payloads."""
    args = item.get("arguments") or {}
    commands = args.get("commands", "") if isinstance(args, dict) else ""
    result = item.get("result") or {}
    receipts = [part.get("text", "") for part in result.get("content", [])
                if part.get("type") == "text"] if isinstance(result, dict) else []
    failures = sum("FAILED" in line or "DENIED" in line for text in receipts for line in text.splitlines())
    return {"tool": item.get("tool"), "started_s": started, "completed_s": elapsed,
            "duration_s": round(elapsed - started, 3) if started is not None else None,
            "commands": len(commands.splitlines()) if isinstance(commands, str) else 0,
            "failures": failures}


def run_model(folder: Path, hwnd: int, pid: int, timeout: float):
    import win32gui
    import win32process
    from benchmark_target import launcher_version, transport

    from bemtevi.config import Config
    from bemtevi.core.workspace import window_pixels
    from bemtevi.engines import EngineRun, find_exe
    from bemtevi.mcp_clients import client_environment, codex_command

    home = folder / "profile"
    cfg = Config(path=home / "config.toml")
    selector = f"hwnd:{hwnd}:pid:{pid}"
    cfg.set("desktop.workspace", selector)
    route = transport()
    cfg.set("desktop.workspace_input", route)
    cfg.set("stream.mcp_continuous", True)
    cfg.set("safety.mode", "review")
    cfg.set("safety.private", True)
    cfg.save()
    launcher, version = launcher_version()
    server_argv = [str(launcher), "mcp", "--client-mode", "review", "--background", "--private",
                   "--workspace", selector, "--workspace-input", route]
    command = codex_command(find_exe("codex"), MODEL, server_argv, effort="low")
    env = client_environment()
    env.update(BEMTEVI_HOME=str(home), BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1",
               BEMTEVI_NO_POPUP="1", BEMTEVI_MCP_UI="0", BEMTEVI_AGENT_CURSOR="1", PYTHONUTF8="1")
    prompt = (OBJECTIVE + " Use only bemtevi_observe and bemtevi_act in the approved browser window. "
              "Do not create an account, sign in, make purchases, access other sites, or use other tools. "
              "If the game requires an account, stop there. Respect input safeguards.")
    started = time.monotonic()
    model = subprocess.Popen(command, env=env, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    stream = queue.Queue()

    def read():
        try:
            for line in model.stdout:
                stream.put(line)
        finally:
            stream.put(None)

    calls = []
    started_calls = {}
    errors = 0
    messages = []
    snapshots = []
    reason = ""
    baseline = input_desktop_name()
    desktop_samples = 0
    desktop_changes = 0
    try:
        model.stdin.write(prompt.encode())
        model.stdin.close()
        threading.Thread(target=read, daemon=True).start()
        while True:
            desktop_samples += 1
            if input_desktop_name() != baseline:
                desktop_changes += 1
                reason = "input desktop changed"
                break
            if not win32gui.IsWindow(hwnd) or win32process.GetWindowThreadProcessId(hwnd)[1] != pid:
                reason = "window changed"
                break
            if (folder / "STOP").exists():
                reason = "operator stop"
                break
            if time.monotonic() - started >= timeout:
                reason = "timeout"
                break
            try:
                line = stream.get(timeout=.20)
            except queue.Empty:
                continue
            if line is None:
                break
            try:
                event = json.loads(line)
            except ValueError:
                continue
            item = event.get("item") or {}
            event_type = event.get("type")
            item_type = item.get("type")
            elapsed = round(time.monotonic() - started, 3)
            if item_type == "mcp_tool_call" and event_type == "item.started":
                started_calls[item.get("id")] = elapsed
            elif item_type == "mcp_tool_call" and event_type == "item.completed":
                call = tool_event(item, started_calls.pop(item.get("id"), None), elapsed)
                calls.append(call)
                if call["tool"] == "bemtevi_act":
                    filename = f"act-{len(calls):03}.png"
                    with window_pixels(hwnd, win32gui.GetWindowRect(hwnd)) as image:
                        image.save(folder / filename)
                    snapshots.append({"file": filename, "elapsed_s": round(time.monotonic() - started, 3)})
            elif item_type == "agent_message" and event_type == "item.completed":
                messages.append(str(item.get("text", ""))[:500])
            elif event_type in ("error", "turn.failed"):
                errors += 1
        if model.poll() is None:
            EngineRun._kill_proc(model)
            model.wait(timeout=10)
    finally:
        if model.poll() is None:
            EngineRun._kill_proc(model)
    # The game itself runs its animations and battle turns on a separate clock.
    elapsed = time.monotonic() - started
    act_calls = [call for call in calls if call["tool"] == "bemtevi_act"]
    return {"version": version, "transport": route, "model": MODEL, "effort": "low", "objective": OBJECTIVE, "elapsed_s": round(elapsed, 3),
            "first_action_s": act_calls[0]["started_s"] if act_calls else None, "tool_calls": len(calls),
            "acts": len(act_calls), "calls": calls, "screenshots": snapshots,
            "engine_errors": errors, "stop_reason": reason, "exit_code": model.poll(),
            "input_desktop_samples": desktop_samples, "input_desktop_changes": desktop_changes,
            "last_model_message": messages[-1] if messages else ""}


def worker(folder: Path, probe: bool, timeout: float):
    import win32gui

    from bemtevi.core.workspace import window_pixels

    proc = None
    hwnd = 0
    try:
        proc, hwnd, pid = browser_window(folder)
        with window_pixels(hwnd, win32gui.GetWindowRect(hwnd)) as image:
            image.save(folder / "initial.png")
        report = {"version": __version__, "url": URL, "mode": "probe" if probe else "play",
                  "verified_win": None, "verification": "awaiting independent screenshot review"}
        if not probe:
            report.update(run_model(folder, hwnd, pid, timeout))
        if win32gui.IsWindow(hwnd):
            with window_pixels(hwnd, win32gui.GetWindowRect(hwnd)) as image:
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


def private_desktop(folder: Path, probe: bool, timeout: float, *, worker_script: Path | None = None, worker_args=()):
    import win32con as wc
    import win32event as we
    import win32job as wj
    import win32process as wp
    import win32service as ws

    name = "Bemtevi-Benchmark-" + uuid.uuid4().hex
    access = (wc.DESKTOP_READOBJECTS | wc.DESKTOP_CREATEWINDOW | wc.DESKTOP_CREATEMENU
              | wc.DESKTOP_ENUMERATE | wc.DESKTOP_WRITEOBJECTS)
    initial_input = input_desktop_name()
    desktop = ws.CreateDesktop(name, 0, access, None)
    job = wj.CreateJobObject(None, name)
    info = wj.QueryInformationJobObject(job, wj.JobObjectExtendedLimitInformation)
    info["BasicLimitInformation"]["LimitFlags"] |= wj.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    wj.SetInformationJobObject(job, wj.JobObjectExtendedLimitInformation, info)
    si = wp.STARTUPINFO()
    si.lpDesktop = "WinSta0\\" + name
    si.dwFlags = wc.STARTF_USESHOWWINDOW
    si.wShowWindow = wc.SW_HIDE
    env = dict(os.environ)
    env.update(PYTHONUTF8="1", PYTHONUNBUFFERED="1", BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1")
    script = worker_script or Path(__file__).resolve()
    cmd = [sys.executable, str(script), "--worker", "--out", str(folder), "--timeout", str(timeout), *worker_args]
    if probe:
        cmd.append("--probe")
    ph, th, _, _ = wp.CreateProcess(sys.executable, subprocess.list2cmdline(cmd), None, None, False,
                                   wc.CREATE_UNICODE_ENVIRONMENT | wc.CREATE_SUSPENDED | wc.CREATE_NO_WINDOW,
                                   env, str(ROOT), si)
    samples = 0
    changes = 0
    try:
        wj.AssignProcessToJobObject(job, ph)
        wp.ResumeThread(th)
        deadline = time.monotonic() + (75 if probe else timeout + 75)
        while we.WaitForSingleObject(ph, 200) != 0:
            samples += 1
            if input_desktop_name() != initial_input:
                changes += 1
                raise RuntimeError("Input desktop changed during benchmark")
            if time.monotonic() >= deadline:
                raise TimeoutError("Private desktop benchmark exceeded its limit")
        if wp.GetExitCodeProcess(ph):
            raise RuntimeError(f"Private worker failed; see {folder / 'worker-error.txt'}")
    finally:
        job.Close()
        th.Close()
        ph.Close()
        desktop.CloseDesktop()
        (folder / "desktop-audit.json").write_text(json.dumps({"samples": samples, "changes": changes}), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=240)
    parser.add_argument("--probe", action="store_true", help="Launch the public title screen without model or input.")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    out = args.out.resolve()
    if args.timeout <= 0:
        parser.error("Timeout must be positive")
    if args.worker:
        try:
            worker(out, args.probe, args.timeout)
        except Exception:
            import traceback

            (out / "worker-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
    else:
        from benchmark_target import operator_audit

        out.mkdir(parents=True, exist_ok=False)
        with operator_audit(out):
            private_desktop(out, args.probe, args.timeout)
        print((out / "result.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
