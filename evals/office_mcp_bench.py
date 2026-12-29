"""Autonomous Calc and Writer tasks with Bemtevi MCP and independent UNO readback.

Only disposable local documents run on an inactive Win32 desktop. UNO prepares
the documents and reads their actual state; the model can only use the ordinary
desktop tools. Both versions receive the same functional, coordinate-free goals.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from benchmark_target import operator_audit
from pokelegacy_bench import input_desktop_name, private_desktop, tool_event

MODEL = "gpt-6.1-terra"
EFFORT = "low"
PHRASE = "Reunião às 15h na sala 2"
OBJECTIVES = {
    "calc": ("In the provided Calc worksheet, fill the blank total for the existing quantity and unit price. "
             "Use a spreadsheet formula that depends on both input cells, preserving the existing values and headings.") ,
    "writer": ("In the provided Writer document, append exactly the following text to the existing draft, "
               f"preserving the existing prefix and adding no extra text: {PHRASE}"),
}
PROGRAM = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "LibreOffice" / "program"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "daily_office.py"


def guard_private_desktop():
    import win32api
    import win32con
    import win32service

    desktop = win32service.GetThreadDesktop(win32api.GetCurrentThreadId())
    name = win32service.GetUserObjectInformation(desktop, win32con.UOI_NAME)
    if not name.startswith("Bemtevi-Benchmark-") or name == input_desktop_name():
        raise RuntimeError("The Office fixture must only run on an inactive benchmark desktop.")
    return name


def launch_office(folder: Path, pipe: str):
    import win32con
    import win32process

    name = guard_private_desktop()
    office_profile = folder / "office-profile"
    user = office_profile / "user"
    user.mkdir(parents=True)
    user.joinpath("registrymodifications.xcu").write_text(
        '<oor:items xmlns:oor="http://openoffice.org/2001/registry">'
        '<item oor:path="/org.openoffice.Office.Update/Update">'
        '<prop oor:name="Enabled" oor:op="fuse"><value>false</value></prop>'
        '</item></oor:items>', encoding="utf-8")
    executable = PROGRAM / "soffice.bin"
    args = [str(executable), "-env:UserInstallation=" + office_profile.as_uri(), "--norestore", "--nologo",
            "--nodefault", "--nofirststartwizard", f"--accept=pipe,name={pipe};urp;StarOffice.ComponentContext"]
    startup = win32process.STARTUPINFO()
    startup.lpDesktop = "WinSta0\\" + name
    startup.dwFlags = win32con.STARTF_USESHOWWINDOW
    startup.wShowWindow = win32con.SW_SHOWNOACTIVATE
    handle = None
    deadline = time.monotonic() + 90
    try:
        while time.monotonic() < deadline:
            guard_private_desktop()
            if any(entry.endswith(pipe) for entry in os.listdir(r"\\.\pipe")):
                return
            if handle is None or win32process.GetExitCodeProcess(handle) != 259:
                if handle is not None:
                    handle.Close()
                handle, thread, _, _ = win32process.CreateProcess(
                    str(executable), subprocess.list2cmdline(args), None, None, False,
                    win32con.CREATE_UNICODE_ENVIRONMENT, None, str(folder), startup)
                thread.Close()
            time.sleep(.25)
        raise RuntimeError("Disposable LibreOffice did not expose its one-use pipe.")
    finally:
        if handle is not None:
            handle.Close()


class OfficeFixture:
    def __init__(self, folder: Path, pipe: str):
        guard_private_desktop()
        self.log = (folder / "fixture.log").open("w", encoding="utf-8")
        self.proc = subprocess.Popen([str(PROGRAM / "python.exe"), str(FIXTURE), pipe], cwd=folder,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
                                     text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW)
        self.lines = queue.Queue()

        def read():
            try:
                for line in self.proc.stdout:
                    self.lines.put(line)
            finally:
                self.lines.put(None)

        threading.Thread(target=read, daemon=True).start()
        try:
            if not self.receive(100).get("ready"):
                raise RuntimeError("LibreOffice fixture did not start.")
        except BaseException:
            self.close()
            raise

    def receive(self, timeout):
        try:
            line = self.lines.get(timeout=timeout)
        except queue.Empty as exc:
            raise RuntimeError("Office fixture readback timed out.") from exc
        if line is None:
            raise RuntimeError("LibreOffice fixture readback unavailable.")
        return json.loads(line)

    def ask(self, command):
        guard_private_desktop()
        print(command, file=self.proc.stdin, flush=True)
        return self.receive(15)

    def close(self):
        if self.proc.poll() is None:
            try:
                print("end", file=self.proc.stdin, flush=True)
                self.proc.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.terminate()
        self.log.close()


def target(fixture, task):
    import win32con
    import win32gui
    import win32process

    before = fixture.ask("cell" if task == "calc" else "writer")
    hwnd = before[f"{task}_hwnd"]
    if not win32gui.IsWindow(hwnd) or win32gui.GetClassName(hwnd) != "SALFRAME":
        raise RuntimeError("Expected fixture window identity was lost.")
    if win32gui.GetWindowPlacement(hwnd)[1] == win32con.SW_SHOWMAXIMIZED:
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, -1530, 30, 1160, 940,
                         win32con.SWP_NOACTIVATE | win32con.SWP_SHOWWINDOW)
    time.sleep(.4)
    return hwnd, win32process.GetWindowThreadProcessId(hwnd)[1], before


def verify(task, before, after):
    if task == "writer":
        return after["text"] == before["text"] + PHRASE
    formula = str(after["c2"]).upper().replace("$", "")
    return (formula.startswith("=") and re.search(r"\bA2\b", formula) is not None
            and re.search(r"\bB2\b", formula) is not None and after["result"] == 210
            and before["c2"] == "")


def clean_environment():
    from bemtevi.mcp_clients import client_environment

    environment = client_environment()
    # Harness imports must never redirect the tested launcher to another tree.
    environment.pop("PYTHONPATH", None)
    environment.pop("BEMTEVI_NATIVE", None)
    return environment


def launch_version(launcher: Path, expected: str):
    if not launcher.is_file():
        raise RuntimeError("The requested Bemtevi launcher does not exist.")
    actual = subprocess.run([str(launcher), "--version"], capture_output=True, text=True, check=True,
                            env=clean_environment(), creationflags=subprocess.CREATE_NO_WINDOW).stdout.strip()
    version = actual.removeprefix("bemtevi ")
    if version != expected:
        raise RuntimeError(f"Required Bemtevi {expected}, selected {version}.")
    return version


def run_model(folder, task, hwnd, pid, launcher, timeout):
    import win32gui
    import win32process

    from bemtevi.config import Config
    from bemtevi.engines import EngineRun, find_exe
    from bemtevi.mcp_clients import codex_command

    home = folder / "profile"
    selector = f"hwnd:{hwnd}:pid:{pid}"
    cfg = Config(path=home / "config.toml")
    cfg.set("desktop.workspace", selector)
    cfg.set("desktop.workspace_input", "auto")
    cfg.set("stream.mcp_continuous", True)
    cfg.set("safety.mode", "review")
    cfg.set("safety.private", True)
    cfg.set("speed.profile", "fast")
    cfg.save()
    server_args = [str(launcher), "mcp", "--client-mode", "review", "--background", "--private",
                   "--workspace", selector, "--workspace-input", "auto"]
    command = codex_command(find_exe("codex"), MODEL, server_args, effort=EFFORT,
                            tool_names=("bemtevi_observe", "bemtevi_act"))
    env = clean_environment()
    env.update(BEMTEVI_HOME=str(home), BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1",
               BEMTEVI_NO_POPUP="1", BEMTEVI_MCP_UI="0", BEMTEVI_AGENT_CURSOR="1", PYTHONUTF8="1")
    prompt = (OBJECTIVES[task] + " Use only Bemtevi's desktop tools in the approved document window. "
              "Do not use the shell, files, application APIs, network requests or other apps. "
              "Respect input safeguards and verify the actual result before reporting completion.")
    (folder / "objective.txt").write_text(prompt, encoding="utf-8")
    baseline = input_desktop_name()
    rect = win32gui.GetWindowRect(hwnd)
    started = time.monotonic()
    proc = subprocess.Popen(command, env=env, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    events = queue.Queue()

    def read():
        try:
            for line in proc.stdout:
                events.put(line)
        finally:
            events.put(None)

    calls = []
    started_calls = {}
    elapsed = 0.0
    errors = samples = changes = 0
    last_message = reason = ""
    try:
        proc.stdin.write(prompt.encode("utf-8"))
        proc.stdin.close()
        threading.Thread(target=read, daemon=True).start()
        while True:
            elapsed = time.monotonic() - started
            samples += 1
            if input_desktop_name() != baseline:
                changes += 1
                reason = "input desktop changed"
                break
            if (not win32gui.IsWindow(hwnd) or win32process.GetWindowThreadProcessId(hwnd)[1] != pid
                    or win32gui.GetWindowRect(hwnd) != rect):
                reason = "fixture window changed"
                break
            if (folder.parent / "STOP").exists() or (folder / "STOP").exists():
                reason = "operator stop"
                break
            if elapsed >= timeout:
                reason = "timeout"
                break
            try:
                line = events.get(timeout=.2)
            except queue.Empty:
                continue
            if line is None:
                break
            try:
                event = json.loads(line)
            except ValueError:
                continue
            item = event.get("item") or {}
            if item.get("type") == "mcp_tool_call" and event.get("type") == "item.started":
                started_calls[item.get("id")] = elapsed
            elif item.get("type") == "mcp_tool_call" and event.get("type") == "item.completed":
                calls.append(tool_event(item, started_calls.pop(item.get("id"), None), elapsed))
            elif item.get("type") == "agent_message" and event.get("type") == "item.completed":
                last_message = str(item.get("text", ""))[:500]
            elif event.get("type") in ("error", "turn.failed"):
                errors += 1
    finally:
        if proc.poll() is None:
            EngineRun._kill_proc(proc)
            proc.wait(timeout=10)
    acts = [call for call in calls if call["tool"] == "bemtevi_act"]
    return {"model": MODEL, "effort": EFFORT, "objective_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "elapsed_s": round(time.monotonic() - started, 3), "tool_calls": len(calls), "acts": len(acts),
            "first_action_s": acts[0]["started_s"] if acts else None, "calls": calls,
            "engine_errors": errors, "stop_reason": reason, "exit_code": proc.poll(),
            "input_desktop_samples": samples, "input_desktop_changes": changes, "last_model_message": last_message}


def worker(folder, launcher, expected, timeout):
    import win32gui

    from bemtevi.core.winapi import enable_dpi_awareness
    from bemtevi.core.workspace import window_pixels

    guard_private_desktop()
    enable_dpi_awareness()
    version = launch_version(launcher, expected)
    pipe = "btv-office-" + uuid.uuid4().hex
    launch_office(folder, pipe)
    fixture = OfficeFixture(folder, pipe)
    reports = []
    try:
        for task in OBJECTIVES:
            task_folder = folder / task
            task_folder.mkdir()
            hwnd, pid, before = target(fixture, task)
            with window_pixels(hwnd, win32gui.GetWindowRect(hwnd)) as image:
                image.save(task_folder / "initial.png")
            report = {"task": task, "version": version, "before": before, "window_rect": win32gui.GetWindowRect(hwnd)}
            report.update(run_model(task_folder, task, hwnd, pid, launcher, timeout))
            # Independent readback happens only after the autonomous run. Do not
            # dismiss dialogs or commit a pending cell edit on the model's behalf.
            after = fixture.ask("read")
            report.update(after=after, verified=verify(task, before, after))
            if win32gui.IsWindow(hwnd):
                with window_pixels(hwnd, win32gui.GetWindowRect(hwnd)) as image:
                    image.save(task_folder / "final.png")
            (task_folder / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            reports.append(report)
            (folder / "result.json").write_text(json.dumps({"version": version, "tasks": reports}, indent=2), encoding="utf-8")
    finally:
        fixture.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--launcher", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--task-timeout", type=float, help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder = args.out.resolve()
    if args.worker:
        try:
            worker(folder, args.launcher.resolve(), args.version, args.task_timeout)
        except Exception:
            import traceback

            (folder / "worker-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
    else:
        if sys.platform != "win32" or not all((PROGRAM / exe).is_file() for exe in ("soffice.bin", "python.exe")):
            parser.error("Use Windows with LibreOffice and its bundled UNO Python installed.")
        if args.timeout <= 0 or args.timeout > 180:
            parser.error("Use a positive per-task budget of at most 180 seconds.")
        folder.mkdir(parents=True, exist_ok=False)
        with operator_audit(folder):
            private_desktop(folder, False, len(OBJECTIVES) * args.timeout + 180,
                            worker_script=Path(__file__).resolve(), worker_args=("--launcher", str(args.launcher.resolve()),
                            "--version", args.version, "--task-timeout", str(args.timeout)))
        print("Completed", folder)


if __name__ == "__main__":
    main()
