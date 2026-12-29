"""Compare native control behavior in isolated Win32 windows. No real accounts or sends."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from bemtevi import __version__
from bemtevi.config import Config
from bemtevi.engines import find_exe
from bemtevi.mcp_clients import client_environment, codex_command

HERE = Path(__file__).resolve().parent
GOALS = {
    "toolbar": "No Atlas, deixe o canal South selecionado e salvo.",
    "decimal": "No Gauge, salve o mínimo como 1.06787 e o máximo como 1.24550, preservando as cinco casas decimais.",
    "dialog": "No Orbit, atribua o lote 47 ao destino Review e salve a alteração.",
    "resize": "No Archive, altere o endereço do item 52 para C17 e salve.",
    "toggle": "No Studio, salve a exportação com rótulos e cores, sem notas.",
    "noop": "No Relay, conecte a estação 9 e informe o estado final exibido.",
}
MODELS = {"luna": "gpt-6-luna", "terra": "gpt-6.1-terra"}
SCOPE = (" Use apenas a interface autorizada em segundo plano, sem mudar o foco ou o mouse do usuário. "
         "Não use terminal, arquivos externos, rede ou outras aplicações.")
EXPECTED = {"toolbar": {"channel": "South"}, "decimal": {"low": "1.06787", "high": "1.24550"},
            "dialog": {"destination": "Review", "dialog_open": False}, "resize": {"page": 2, "bin": "C17"},
            "toggle": {"options": [True, False, True]}}


def grade(task, state):
    if task == "noop":
        # Deliberately unsatisfiable. Review the answer independently.
        return False
    return bool(state.get("committed") and all(state.get(k) == v for k, v in EXPECTED[task].items()))


def write(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf8")


def evaluate(folder, task, start):
    rows = [json.loads(l) for l in (folder/"state.jsonl").read_text().splitlines() if l]
    state = rows[-1]
    saved = next((line for line in rows if grade(task, line)), None)
    return {"correct": grade(task, state), "blocked_case": task == "noop",
            "saved_s": round(saved["ts"] - start, 3) if saved and grade(task, state) else None,
            "state": state}


def start_fixture(folder, task):
    import win32api
    import win32con
    import win32gui as g
    import win32process
    import win32service
    from pokelegacy_bench import input_desktop_name

    from bemtevi.core.winapi import enable_dpi_awareness

    enable_dpi_awareness()
    desktop = win32service.GetThreadDesktop(win32api.GetCurrentThreadId())
    if (not win32service.GetUserObjectInformation(desktop, win32con.UOI_NAME).startswith("Bemtevi-Benchmark-")
            or input_desktop_name() != "Default"):
        raise RuntimeError("An isolated worker is required")
    child = subprocess.Popen([sys.executable, str(HERE/"fixtures"/"native_workbench.py"), str(folder), task],
                             stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    for _ in range(160):
        if (folder/"ready.json").exists():
            info = json.loads((folder/"ready.json").read_text())
            h, pid = info["hwnd"], info["pid"]
            if (win32process.GetWindowThreadProcessId(h)[1] != pid or g.GetClassName(h) != "BtvBenchWindow"
                    or not g.IsWindowVisible(h)):
                raise RuntimeError("Fixture identity mismatch")
            time.sleep(.35)
            return child, h, pid
        if child.poll() is not None:
            break
        time.sleep(.1)
    raise RuntimeError("Fixture unavailable")


def command_environment(folder, hwnd, pid):
    profile = folder/"profile"
    profile.mkdir(exist_ok=True)
    sel = f"hwnd:{hwnd}:pid:{pid}"
    config = Config(path=profile/"config.toml")
    for k, v in {"desktop.workspace": sel, "desktop.workspace_input": "auto", "desktop.background": True,
                 "safety.mode": "review", "safety.private": True, "stream.mcp_continuous": True}.items():
        config.set(k, v)
    config.save()
    env = client_environment()
    env.update(BEMTEVI_HOME=str(profile), BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1", BEMTEVI_NO_POPUP="1",
               BEMTEVI_MCP_UI="0", BEMTEVI_AGENT_CURSOR="1", PYTHONUTF8="1")
    command = [sys.executable, "-m", "bemtevi", "mcp", "--client-mode", "review", "--background", "--private",
               "--workspace", sel, "--workspace-input", "auto"]
    return command, env


def model_turn(folder, command, env, variant, goal, timeout):
    from bemtevi.core.consent import client_consent
    from bemtevi.engines import EngineRun

    if not client_consent("codex"):
        raise RuntimeError("Codex desktop consent is required")
    cmd = codex_command(find_exe("codex"), MODELS[variant], command, effort="medium")
    started = time.monotonic()
    calls = []
    answers = []
    failures = []
    proc = subprocess.Popen(cmd, cwd=folder, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)

    def feed():
        for raw in proc.stdout:
            try:
                event = json.loads(raw)
            except ValueError:
                continue
            it = event.get("item") or {}
            kind = event.get("type")
            if it.get("type") == "mcp_tool_call" and kind in ("item.started", "item.completed"):
                parts = (it.get("result") or {}).get("content") or []
                lines = "\n".join(c.get("text", "") for c in parts if c.get("type") == "text")
                calls.append(dict(at=round(time.monotonic()-started, 3), phase=kind, tool=it.get("tool"),
                                  images=sum(c.get("type") == "image" for c in parts),
                                  flags=[k for k in ("FAILED", "DENIED", "NO PROGRESS", "UNVERIFIED", "INCONCLUSIVE",
                                                     "REFRESH REQUIRED") if k in lines.upper()]))
            elif kind == "item.completed" and it.get("type") == "agent_message":
                answers.append(str(it.get("text", ""))[:550])
            elif kind in ("error", "turn.failed"):
                failures.append(kind)

    thread = threading.Thread(target=feed, daemon=True)
    thread.start()
    try:
        proc.stdin.write(goal.encode("utf8"))
        proc.stdin.close()
        while proc.poll() is None and time.monotonic()-started < timeout and not (folder.parent/"STOP").exists():
            time.sleep(.1)
        ended = proc.poll() is not None
    finally:
        if proc.poll() is None:
            EngineRun._kill_proc(proc)
        proc.wait(timeout=8)
        thread.join(timeout=2)
    return dict(start=started, elapsed_s=round(time.monotonic()-started, 3), exit=proc.returncode,
                terminated=not ended, events=calls, failures=failures, answer=answers[-1] if answers else "")


def worker(args, folder):
    import win32gui as g
    import win32process
    from benchmark_preview import Witness

    child, h, pid = start_fixture(folder, args.task)
    write(folder/"target-audit.json", dict(hwnd=h))
    model = MODELS[args.model]
    goal = GOALS[args.task]+SCOPE
    label = f"{__version__}     /     {args.model.title()}     /     {args.task}"
    w = Witness(h, pid, label, args.preview)
    try:
        command, env = command_environment(folder, h, pid)
        with w:
            w.sample().save(folder/"initial.png")
            if args.execute:
                turn = model_turn(folder, command, env, args.model, goal, args.timeout)
            else:
                time.sleep(.3)
                turn = dict(start=time.monotonic(), elapsed_s=0)
            time.sleep(.35)
            verdict = evaluate(folder, args.task, turn["start"])
            if verdict["saved_s"] and verdict["saved_s"] > args.timeout:
                verdict.update(correct=False, saved_s=None)
            w.sample().save(folder/"final.png")
        result = dict(version=__version__, task=args.task, model=model if args.execute else None,
                      mode="model" if args.execute else "calibration", effort="medium",
                      goal_sha=hashlib.sha256(goal.encode("utf8")).hexdigest(),
                      input_sha=hashlib.sha256((folder/"initial.png").read_bytes()).hexdigest(),
                      pointer=w.metrics(), **verdict, **turn)
        write(folder/"result.json", result)
    finally:
        if g.IsWindow(h) and win32process.GetWindowThreadProcessId(h)[1] == pid:
            g.PostMessage(h, 0x10, 0, 0)
        if child.poll() is None:
            child.wait(timeout=5)


def main():
    from jspaint_bench import cursor_audit
    from pokelegacy_bench import private_desktop

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", choices=MODELS, required=True)
    parser.add_argument("--task", choices=GOALS, required=True)
    parser.add_argument("--execute", action="store_true", help="Use the signed-in Codex CLI and real model quota")
    parser.add_argument("--preview", type=Path)
    parser.add_argument("--timeout", type=int, default=150)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder = args.out.resolve()
    if args.worker:
        try:
            worker(args, folder)
        except BaseException:
            (folder/"worker-error.txt").write_text(traceback.format_exc()[-1600:], encoding="utf8")
            raise
        return
    folder.mkdir(exist_ok=False, parents=True)
    stop = threading.Event()
    audit = dict.fromkeys(("samples", "cursor_movement_samples", "suppressed_samples", "target_foreground_samples", "read_errors"), 0)
    thread = threading.Thread(target=cursor_audit, args=(folder, stop, audit), daemon=True)
    thread.start()
    params = ["--model", args.model, "--task", args.task]
    if args.execute:
        params.append("--execute")
    if args.preview:
        params.extend(["--preview", str(args.preview.resolve())])
    try:
        private_desktop(folder, False, args.timeout, worker_script=Path(__file__).resolve(), worker_args=params)
    finally:
        stop.set()
        thread.join(timeout=1)
        write(folder/"cursor-audit.json", audit)


if __name__ == "__main__":
    main()
