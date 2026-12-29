"""Autonomous GUI-only Blender benchmark using the production managed transport.

A disposable project is prepared locally. The model receives only the ordinary
Bemtevi MCP tools. Geometry verification takes place after the model exits.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path

from jspaint_bench import cursor_audit
from pokelegacy_bench import input_desktop_name, tool_event

from bemtevi.config import Config
from bemtevi.core.blender_events import launch_managed_blender
from bemtevi.core.workspace import window_pixels
from bemtevi.engines import EngineRun, find_exe
from bemtevi.mcp_clients import client_environment, codex_command
from bemtevi.workspace_setup_ui import preferred_managed_rect

MODEL = "gpt-6.1-terra"
GOAL = ("Create a polished, original, recognizable low-poly 3D chair in Blender. "
        "It must have a seat, a backrest and four legs. Choose the style, proportions, and materials yourself. "
        "Use only the visible Blender interface and the approved desktop tools. "
        "Do not use Blender Python, scripts, extensions, imported assets, shell, files outside the project, "
        "network requests, or any other application. Save the existing project and inspect the actual 3D object from more than one angle. "
        "Prioritize quality and completeness over speed; you have up to ten minutes in total.")


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def capture(path, hwnd, rect):
    with window_pixels(hwnd, rect) as image:
        image.save(path)


def run_model(folder, home, binding, rect, launcher, version, timeout, audit, *, continuing=False):
    import win32gui
    import win32process

    selector = f"hwnd:{binding.hwnd}:pid:{binding.pid}"
    cfg = Config(path=home / "config.toml")
    cfg.set("desktop.workspace", selector)
    cfg.set("desktop.workspace_input", "auto")
    cfg.set("safety.mode", "review")
    cfg.set("safety.private", True)
    cfg.set("safety.require_visual_verification", False)
    cfg.set("stream.mcp_continuous", True)
    cfg.set("speed.profile", "fast")
    cfg.save()
    actual = subprocess.check_output([str(launcher), "--version"], text=True,
                                     creationflags=subprocess.CREATE_NO_WINDOW).strip().removeprefix("bemtevi ")
    if actual != version:
        raise RuntimeError(f"Expected Bemtevi {version}, got {actual}")
    server = [str(launcher), "mcp", "--client-mode", "review", "--background", "--private",
              "--workspace", selector, "--workspace-input", "auto"]
    cli = codex_command(find_exe("codex"), MODEL, server, effort="medium",
                        tool_names=("bemtevi_observe", "bemtevi_act"))
    prompt = (("Continue the current project and improve it where appropriate. " if continuing else "")
              + GOAL + f" Remaining time for this turn is up to {round(timeout)} seconds. You do not need to rush.")
    (folder / "objective.txt").write_text(prompt, encoding="utf8")
    env = client_environment()
    env.update(BEMTEVI_HOME=str(home), BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1",
               BEMTEVI_NO_POPUP="1", BEMTEVI_MCP_UI="0", BEMTEVI_AGENT_CURSOR="1", PYTHONUTF8="1")
    started = time.monotonic()
    proc = subprocess.Popen(cli, env=env, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    stream = queue.Queue()

    def read():
        try:
            for line in proc.stdout:
                stream.put(line)
        finally:
            stream.put(None)

    calls, pending, messages = [], {}, []
    errors, last = 0, 0.0
    reason = ""
    active = input_desktop_name()
    try:
        proc.stdin.write(prompt.encode("utf8"))
        proc.stdin.close()
        threading.Thread(target=read, daemon=True).start()
        while True:
            elapsed = time.monotonic()-started
            if input_desktop_name() != active:
                reason = "input desktop changed"
                break
            if audit["suppressed_samples"]:
                reason = "cursor suppression detected"
                break
            if (not win32gui.IsWindow(binding.hwnd)
                    or win32process.GetWindowThreadProcessId(binding.hwnd)[1] != binding.pid
                    or win32gui.GetWindowRect(binding.hwnd) != rect):
                reason = "window changed"
                break
            if (home.parent / "STOP").exists():
                reason = "operator stop"
                break
            if elapsed >= timeout:
                reason = "timeout"
                break
            if elapsed-last >= 25:
                last = elapsed
                capture(folder/f"progress-{int(elapsed):03}.png", binding.hwnd, rect)
            try:
                line = stream.get(timeout=.2)
            except queue.Empty:
                continue
            if line is None:
                break
            try:
                event = json.loads(line)
            except ValueError:
                continue
            item = event.get("item") or {}
            if event.get("type") == "item.started" and item.get("type") == "mcp_tool_call":
                pending[item.get("id")] = elapsed
            elif event.get("type") == "item.completed":
                if item.get("type") == "mcp_tool_call":
                    call = tool_event(item, pending.pop(item.get("id"), None), elapsed)
                    value = item.get("result") or {}
                    if isinstance(value, dict):
                        failures = [line[:160] for part in value.get("content", []) if part.get("type") == "text"
                                    for line in part.get("text", "").splitlines()
                                    if any(x in line for x in ("DENIED", "FAILED", "VISUAL REFRESH REQUIRED"))]
                        if failures:
                            call["failure_receipts"] = failures[:5]
                    calls.append(call)
                elif item.get("type") == "agent_message":
                    messages.append(str(item.get("text", ""))[:1000])
            elif event.get("type") in ("error", "turn.failed"):
                errors += 1
        if proc.poll() is None:
            EngineRun._kill_proc(proc)
            proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            EngineRun._kill_proc(proc)
    return {"version": actual, "model": MODEL, "effort": "medium", "elapsed_s": round(time.monotonic()-started,3),
            "tool_calls": len(calls), "calls": calls, "engine_errors": errors, "stop_reason": reason,
            "exit_code": proc.poll(), "last_model_message": messages[-1] if messages else ""}


def verify(folder, project, blender, original_hash):
    result = {"changed_file": digest(project) != original_hash, "saved_sha256": digest(project)}
    if not result["changed_file"]:
        return result
    env = dict(os.environ)
    env.update(BLENDER_USER_CONFIG=str(folder/"verify-config"), BLENDER_USER_SCRIPTS=str(folder/"verify-scripts"),
               TMP=str(folder/"verify-temp"), TEMP=str(folder/"verify-temp"))
    (folder/"verify-temp").mkdir(exist_ok=True)
    script = Path(__file__).with_name("fixtures")/"blender_geometry_verify.py"
    with (folder/"verification.log").open("wb") as log:
        try:
            proc = subprocess.run([str(blender), "--background", "--factory-startup", "--disable-autoexec", str(project),
                                   "--python", str(script), "--", str(folder)], env=env, cwd=folder,
                                  stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW, timeout=60)
            result["verifier_exit"] = proc.returncode
        except subprocess.TimeoutExpired:
            result["verifier_exit"] = "render timeout"
    if (folder/"geometry.json").is_file():
        result["geometry"] = json.loads((folder/"geometry.json").read_text(encoding="utf8"))
    return result


def main():
    import win32gui

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--launcher", required=True, type=Path)
    parser.add_argument("--expected-version", required=True)
    parser.add_argument("--blender", required=True, type=Path)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--timeout", type=float, default=600)
    parser.add_argument("--keep-window", action="store_true")
    args = parser.parse_args()
    folder = args.out.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    home = folder/"profile"
    home.mkdir()
    project = folder/"Chair.blend"
    shutil.copy2(args.fixture, project)
    initial_hash = digest(project)
    binding = launch_managed_blender(home/"managed-blenders", blender=args.blender, project=project,
                                     window_rect=preferred_managed_rect())
    rect = win32gui.GetWindowRect(binding.hwnd)
    (folder/"target-audit.json").write_text(json.dumps({"hwnd": binding.hwnd, "pid": binding.pid, "rect": rect,
         "cooperative": True, "project": str(project)}), encoding="utf8")
    audit = dict.fromkeys(("samples","cursor_movement_samples","suppressed_samples","target_foreground_samples","read_errors"),0)
    stop = threading.Event()
    observer = threading.Thread(target=cursor_audit, args=(folder, stop, audit), daemon=True)
    observer.start()
    try:
        time.sleep(1.0)
        capture(folder/"initial.png",binding.hwnd,rect)
        attempts = []
        elapsed = 0.0
        for i in range(4):
            remaining = args.timeout - elapsed
            if remaining < 30:
                break
            dest = folder if i == 0 else folder/f"continuation-{i}"
            dest.mkdir(exist_ok=True)
            attempt = run_model(dest, home, binding, rect, args.launcher, args.expected_version,
                                remaining, audit, continuing=i > 0)
            capture(dest/"final.png",binding.hwnd,rect)
            attempt["file_changed"] = digest(project) != initial_hash
            attempts.append(attempt)
            elapsed += attempt["elapsed_s"]
            (dest/"model-result.json").write_text(json.dumps(attempt,indent=2),encoding="utf8")
            message = attempt["last_model_message"].casefold()
            incomplete = any(word in message for word in ("não consegui","não foi possível","incomplet","unfinished","could not","couldn't"))
            if attempt["engine_errors"] or attempt["stop_reason"] or attempt["exit_code"] != 0:
                break
            if attempt["file_changed"] and message and not incomplete:
                break
        capture(folder/"final.png",binding.hwnd,rect)
        verification = verify(folder,project,args.blender,initial_hash)
        report = {"version":args.expected_version,"model":MODEL,"effort":"medium","transport":"auto managed Blender",
                  "elapsed_s":elapsed,"attempts":attempts,"verification":verification}
        (folder/"result.json").write_text(json.dumps(report,indent=2),encoding="utf8")
        print(json.dumps({"version":report["version"],"elapsed_s":elapsed,"verification":verification},indent=2))
    finally:
        stop.set()
        observer.join(timeout=1)
        (folder/"cursor-audit.json").write_text(json.dumps(audit,indent=2),encoding="utf8")
        if not args.keep_window and win32gui.IsWindow(binding.hwnd):
            win32gui.PostMessage(binding.hwnd,0x0010,0,0)


if __name__ == "__main__":
    main()
