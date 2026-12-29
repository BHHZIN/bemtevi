"""Autonomous File Explorer benchmark with an independently verified disposable folder.

The real Windows Explorer is admissible only if its newly launched process and
folder window remain on the private inactive Win32 desktop. Explorer may route
a command to the existing desktop shell. In that case the test is skipped and
no MCP session or action is started. The outer observer detects only the unique
fixture title on the operator's desktop, without collecting other window data.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import subprocess
import threading
import time
import uuid
from pathlib import Path

from pokelegacy_bench import input_desktop_name, private_desktop, tool_event

MODEL = "gpt-6.1-terra"
OBJECTIVE = 'In the opened folder, create a folder named Reports and rename the file Draft to Final. Leave the file content and all other items unchanged.'
PROMPT = (OBJECTIVE + " Use only bemtevi_observe and bemtevi_act in the approved File Explorer window. "
          "Do not navigate away from the opened folder, delete anything, use shell, access files directly, "
          "or use other tools or apps. Verify the final result in Explorer and respect input safeguards.")
CONTENT = b"Bemtevi disposable benchmark document.\r\n"


def guard_desktop():
    import win32api
    import win32con
    import win32service

    thread = win32service.GetThreadDesktop(win32api.GetCurrentThreadId())
    name = win32service.GetUserObjectInformation(thread, win32con.UOI_NAME)
    if not name.startswith("Bemtevi-Benchmark-") or name == input_desktop_name():
        raise RuntimeError("Explorer benchmark requires a separate inactive fixture desktop")
    return name


def folder_state(fixture: Path):
    """Verify independently without relying on agent text or UI receipts."""
    entries = sorted(p.name for p in fixture.iterdir())
    final = fixture / "Final"
    reports = fixture / "Reports"
    draft = fixture / "Draft"
    def matches(path):
        return (not path.is_symlink() and path.is_file() and path.stat().st_size == len(CONTENT)
                and path.read_bytes() == CONTENT)

    content_matches = matches(final)
    folder_created = not reports.is_symlink() and reports.is_dir() and not any(reports.iterdir())
    original_preserved = matches(draft) or content_matches
    return {"entries": entries, "folder_created": folder_created, "renamed": content_matches and not draft.exists(),
            "content_preserved": original_preserved,
            "verified_success": entries == ["Final", "Reports"] and folder_created and content_matches}


def stop_path(folder):
    return folder / "STOP-ACTIVE-EXPLORER"


def target_ok(hwnd, pid, fixture, *, check_title=True):
    import win32con
    import win32gui
    import win32process
    import win32service

    own = guard_desktop()
    if (not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd)
            or win32gui.GetClassName(hwnd) != "CabinetWClass"):
        return False
    thread, actual = win32process.GetWindowThreadProcessId(hwnd)
    if actual != pid:
        return False
    desktop = win32service.GetThreadDesktop(thread)
    return (win32service.GetUserObjectInformation(desktop, win32con.UOI_NAME) == own
            and (not check_title or fixture.name.casefold() in win32gui.GetWindowText(hwnd).casefold()))


def open_explorer(folder, fixture):
    import pywintypes
    import win32con
    import win32gui

    from bemtevi.core.uia import enumerate_bound_elements

    guard_desktop()
    executable = Path(os.environ["WINDIR"]) / "explorer.exe"
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = win32con.SW_SHOWNOACTIVATE
    # /separate asks Explorer for a separate process. It is not a guarantee
    # that the shell will honor the caller's desktop; validation below is mandatory.
    proc = subprocess.Popen([str(executable), f"/separate,{fixture}"], startupinfo=startup,
                            creationflags=subprocess.CREATE_NO_WINDOW,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 16
    report = {"launcher_pid": proc.pid, "validated": False, "reason": "no attributable Explorer window on the private desktop"}
    while time.monotonic() < deadline:
        guard_desktop()
        if stop_path(folder).exists():
            report["reason"] = "fixture Explorer window appeared on the operator desktop; refused"
            break
        windows = []

        def visit(hwnd, _, windows=windows):
            if target_ok(hwnd, proc.pid, fixture):
                windows.append(hwnd)

        try:
            win32gui.EnumWindows(visit, None)
        except pywintypes.error:
            # EnumWindows can return false on a genuinely empty private desktop.
            # Do not act on any incomplete enumeration.
            windows.clear()
        if len(windows) == 1 and proc.poll() is None:
            hwnd = windows[0]
            # Read only the attributable new fixture window. Require its actual
            # contents as a second proof of the synthetic folder, beyond title.
            elements = enumerate_bound_elements(hwnd, max_elements=220)
            item = any(e.name.strip() == "Draft" for e in elements)
            if item and target_ok(hwnd, proc.pid, fixture) and not stop_path(folder).exists():
                win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, -1530, 30, 1160, 940, win32con.SWP_NOACTIVATE)
                if target_ok(hwnd, proc.pid, fixture):
                    report.update(validated=True, reason="", hwnd=hwnd, pid=proc.pid, fixture_marker_visible=True,
                                  rect=win32gui.GetWindowRect(hwnd), application="Windows File Explorer")
                    return proc, hwnd, report
        time.sleep(.2)
    report["launcher_exit"] = proc.poll()
    return proc, None, report


def run_model(folder, fixture, hwnd, pid, timeout, launcher, version):
    from bemtevi.config import Config
    from bemtevi.engines import EngineRun, find_exe
    from bemtevi.mcp_clients import client_environment, codex_command

    home = folder / "profile"
    selector = f"hwnd:{hwnd}:pid:{pid}"
    cfg = Config(path=home / "config.toml")
    cfg.set("desktop.workspace", selector)
    cfg.set("desktop.workspace_input", "messages")
    cfg.set("stream.mcp_continuous", True)
    cfg.set("safety.mode", "review")
    cfg.set("safety.private", True)
    cfg.save()
    argv = [str(launcher), "mcp", "--client-mode", "review", "--background", "--private",
            "--workspace", selector, "--workspace-input", "messages"]
    command = codex_command(find_exe("codex"), MODEL, argv, effort="medium",
                            tool_names=("bemtevi_observe", "bemtevi_act"))
    env = client_environment()
    env.update(BEMTEVI_HOME=str(home), BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1", BEMTEVI_NO_POPUP="1",
               BEMTEVI_MCP_UI="0", BEMTEVI_AGENT_CURSOR="1", PYTHONUTF8="1")
    if not target_ok(hwnd, pid, fixture) or stop_path(folder).exists():
        raise RuntimeError("Explorer binding lost before model launch")
    started = time.monotonic()
    model = subprocess.Popen(command, env=env, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    (folder / "model-started.json").write_text(json.dumps({"model": MODEL, "pid": model.pid}), encoding="utf-8")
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
    reason = ""
    success_at = None
    desktop_samples = 0
    baseline = input_desktop_name()
    try:
        model.stdin.write(PROMPT.encode())
        model.stdin.close()
        threading.Thread(target=read, daemon=True).start()
        while True:
            desktop_samples += 1
            if input_desktop_name() != baseline or not target_ok(hwnd, pid, fixture):
                reason = "window, folder title or input desktop changed"
                break
            if stop_path(folder).exists() or (folder / "STOP").exists():
                reason = "operator desktop guard or stop"
                break
            if time.monotonic() - started >= timeout:
                reason = "timeout"
                break
            if success_at is None and folder_state(fixture)["verified_success"]:
                success_at = time.monotonic()
            if success_at is not None and time.monotonic() - success_at > 8:
                reason = "verified completion"
                break
            try:
                line = stream.get(timeout=.1)
            except queue.Empty:
                continue
            if line is None:
                break
            try:
                event = json.loads(line)
            except ValueError:
                continue
            item = event.get("item") or {}
            elapsed = round(time.monotonic() - started, 3)
            if item.get("type") == "mcp_tool_call" and event.get("type") == "item.started":
                started_calls[item.get("id")] = elapsed
            elif item.get("type") == "mcp_tool_call" and event.get("type") == "item.completed":
                calls.append(tool_event(item, started_calls.pop(item.get("id"), None), elapsed))
            elif event.get("type") in ("error", "turn.failed"):
                errors += 1
        if model.poll() is None:
            EngineRun._kill_proc(model)
            model.wait(timeout=10)
    finally:
        if model.poll() is None:
            EngineRun._kill_proc(model)
    elapsed = time.monotonic() - started
    state = folder_state(fixture)
    return {"version": version, "launcher": str(launcher), "model": MODEL, "effort": "medium",
            "objective": OBJECTIVE, "transport": "messages", "verified_success": state["verified_success"],
            "elapsed_s": round(success_at - started, 3) if success_at else round(elapsed, 3),
            "process_wall_s": round(elapsed, 3), "tool_calls": len(calls), "errors": errors,
            "input_desktop_samples": desktop_samples, "stop_reason": reason, "calls": calls,
            "external_verifier": state, "model_started": True}


def worker(folder, timeout):
    import win32gui
    from benchmark_target import launcher_version

    from bemtevi.core.workspace import window_pixels

    fixture = folder / (folder / "fixture-name.txt").read_text(encoding="utf-8")
    launcher, version = launcher_version()
    report = {"version": version, "launcher": str(launcher), "model": MODEL, "effort": "medium", "objective": OBJECTIVE,
              "transport": "messages", "verified_success": False, "model_started": False,
              "objective_sha256": hashlib.sha256(PROMPT.encode()).hexdigest(), "skipped": True}
    proc = None
    hwnd = None
    try:
        proc, hwnd, target = open_explorer(folder, fixture)
        (folder / "target-audit.json").write_text(json.dumps(target, indent=2), encoding="utf-8")
        if hwnd is None:
            report["stop_reason"] = target["reason"]
            return
        if not target_ok(hwnd, proc.pid, fixture) or stop_path(folder).exists():
            report["stop_reason"] = "binding was lost before initial observation"
            return
        with window_pixels(hwnd, win32gui.GetWindowRect(hwnd)) as image:
            image.save(folder / "initial.png")
        report.update(run_model(folder, fixture, hwnd, proc.pid, timeout, launcher, version))
        report["skipped"] = False
        if target_ok(hwnd, proc.pid, fixture) and not stop_path(folder).exists():
            with window_pixels(hwnd, win32gui.GetWindowRect(hwnd)) as image:
                image.save(folder / "final.png")
    except Exception as exc:
        report["stop_reason"] = f"Explorer setup or isolation refused: {exc}"
        report["model_started"] = (folder / "model-started.json").exists()
        report["skipped"] = not report["model_started"]
        import traceback

        (folder / "worker-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
    finally:
        # The private job owns its launched processes. Never close an Explorer
        # window from another desktop or touch the user's existing shell.
        try:
            if hwnd and proc and target_ok(hwnd, proc.pid, fixture) and not stop_path(folder).exists():
                win32gui.PostMessage(hwnd, 0x0010, 0, 0)
        except Exception:
            # The private job, rather than a stale HWND, owns final cleanup.
            pass
        report["external_verifier"] = folder_state(fixture)
        (folder / "result.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def monitor_operator(folder, fixture_name, stop, record):
    import win32gui

    while not stop.is_set():
        found = []

        def visit(hwnd, _, found=found):
            # Deliberately do not log or retain window identities or other titles.
            if win32gui.GetClassName(hwnd) == "CabinetWClass" and fixture_name.casefold() in win32gui.GetWindowText(hwnd).casefold():
                found.append(True)

        try:
            win32gui.EnumWindows(visit, None)
        except Exception:
            record["read_errors"] += 1
            stop_path(folder).touch()
            return
        record["samples"] += 1
        if found:
            record["active_fixture_seen"] = True
            stop_path(folder).touch()
            return
        stop.wait(.03)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 0 < args.timeout <= 600:
        parser.error("Timeout must be in (0, 600] seconds")
    folder = args.out.resolve()
    if args.worker:
        worker(folder, args.timeout)
        return

    from benchmark_target import operator_audit

    folder.mkdir(parents=True, exist_ok=False)
    fixture = folder / ("BemteviExplorer-" + uuid.uuid4().hex[:10])
    fixture.mkdir()
    (fixture / "Draft").write_bytes(CONTENT)
    (folder / "fixture-name.txt").write_text(fixture.name, encoding="utf-8")
    record = {"samples": 0, "active_fixture_seen": False, "read_errors": 0}
    stop = threading.Event()
    observer = threading.Thread(target=monitor_operator, args=(folder, fixture.name, stop, record), daemon=True)
    observer.start()
    try:
        with operator_audit(folder):
            private_desktop(folder, False, args.timeout, worker_script=Path(__file__).resolve())
    finally:
        # Shell delegation can complete asynchronously after a launcher exits.
        time.sleep(.5)
        stop.set()
        observer.join(timeout=1)
        (folder / "operator-window-audit.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    print((folder / "result.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
