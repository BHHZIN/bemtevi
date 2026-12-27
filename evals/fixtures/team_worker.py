"""Use the actual Codex app-server and Hermes plugin in a disposable Win32 desktop.

Codex receives direct tool requests. Hermes is driven by a local deterministic
planner. No paid inference, user documents, message delivery or foreground input.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path

if sys.platform != "win32" or not __debug__ or not os.getenv("BENCH_DESK", "").startswith("Bemtevi-QA-"):
    raise RuntimeError("Use evals/daily_windows.py agents on Windows")

import win32api as wa
import win32con as wc
import win32gui as wg
import win32process as wp
import win32service as ws

from bemtevi import codex_warm
from bemtevi.agent_hub import AgentHub
from bemtevi.core.types import Mode
from bemtevi.core.winapi import enable_dpi_awareness
from bemtevi.core.workspace import window_pixels
from bemtevi.engines import build_hermes_command, find_exe
from bemtevi.mcp_clients import client_environment, codex_command, desktop_command

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evals.verify_hosts import Planner, environment  # noqa: E402

out, scratch = (Path(value).resolve() for value in sys.argv[3:5])
assets = Path(__file__).parent
log = (out / "agents.log").open("w", encoding="utf8", buffering=1)
sys.stdout = sys.stderr = log


def guard():
    current = ws.GetThreadDesktop(wa.GetCurrentThreadId())
    assert ws.GetUserObjectInformation(current, wc.UOI_NAME) == os.environ["BENCH_DESK"]
    active = ws.OpenInputDesktop(0, False, wc.DESKTOP_READOBJECTS)
    try:
        assert ws.GetUserObjectInformation(active, wc.UOI_NAME) == "Default"
    finally:
        active.CloseDesktop()


def wait_for(fn, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        guard()
        result = fn()
        if result:
            return result
        time.sleep(.03)
    raise RuntimeError("Timeout waiting for test state")


def create(idx):
    guard()
    label = ("RC12 - Pauta", "RC12 - Revisao")[idx]
    path = scratch / f"receipt-{idx}"
    si = wp.STARTUPINFO()
    si.lpDesktop = "WinSta0\\" + os.environ["BENCH_DESK"]
    si.dwFlags = wc.STARTF_USESHOWWINDOW
    si.wShowWindow = wc.SW_SHOWNOACTIVATE
    ph, th, pid, _ = wp.CreateProcess(
        str(exe), subprocess.list2cmdline([str(exe), label, str(path)]),
        None, None, False, wc.CREATE_UNICODE_ENVIRONMENT | wc.CREATE_NO_WINDOW, None, str(scratch), si,
    )
    th.Close()
    ph.Close()

    def own():
        h = wg.FindWindow(None, label)
        return h if h and wp.GetWindowThreadProcessId(h)[1] == pid and wg.IsWindowVisible(h) else None

    h = wait_for(own)
    wg.SetWindowPos(h, 0, -1790 + idx * 735, 150, 640, 380, wc.SWP_NOACTIVATE | wc.SWP_SHOWWINDOW)
    return h, pid, path


def args(i):
    h, pid, _ = targets[i]
    assert wp.GetWindowThreadProcessId(h)[1] == pid and wg.GetWindowRect(h)[2] < 0
    return ["--headless", "--background", "--private", "--workspace",
            f"hwnd:{h}:pid:{pid}", "--workspace-input", "messages"]


def receipt(i):
    p = targets[i][2]
    return p.read_text(encoding="utf8").splitlines().count("ok") if p.is_file() else 0


def capture(i, name):
    guard()
    h, pid, _ = targets[i]
    assert wp.GetWindowThreadProcessId(h)[1] == pid
    with window_pixels(h, wg.GetWindowRect(h)) as pic:
        pic.save(out / (name + ".png"))


def invoke(name, **params):
    guard()
    answer = server.call(stop, "mcpServer/tool/call", {
        "threadId": server.prepared, "server": "bemtevi", "tool": "bemtevi_" + name,
        "arguments": {"include_image": False, **params},
    }, timeout=35)
    assert not answer.get("isError")
    return answer["content"][0]["text"]


def hermes_profile(scenario):
    work = scratch / ("host-" + scenario)
    home = work / "hermes"
    env = environment(work)
    env.update(HERMES_HOME=str(home), HERMES_DISABLE_LAZY_INSTALLS="1", HERMES_NO_AUTO_UPDATE="1",
               BEMTEVI_HOME=os.environ["BEMTEVI_HOME"], BEMTEVI_NO_AUTOSTART="1",
               BEMTEVI_NO_VOICE="1", BEMTEVI_NO_POPUP="1", BEMTEVI_NATIVE="0")
    env.pop("BEMTEVI_FAKE", None)
    subprocess.run(
        [sys.executable, "-m", "bemtevi", "setup", "hermes", "--write"], cwd=work, env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=80,
    )
    launcher = work / "fixture.cmd"
    env["BEMTEVI_BIN"] = str(launcher)
    (home / "plugins/bemtevi/launcher.json").write_text(json.dumps({"bin": str(launcher)}), encoding="utf8")
    return work, env, launcher


def run_hermes(scenario, ready, go):
    work, env, launcher = hermes_profile(scenario)
    params = args(0 if scenario == "collision" else 1)
    launcher.write_text('@echo off\n' + subprocess.list2cmdline(
        [sys.executable, "-I", "-m", "bemtevi", "mcp", *params]
    ) + '\n', encoding="utf8")
    api = ThreadingHTTPServer(("127.0.0.1", 0), Planner)
    api.expected = ("bemtevi_observe", "bemtevi_act")
    api.steps, api.offered = [], set()
    api.status = ""

    def plan(seen):
        if not api.steps:
            return "bemtevi_observe", {"include_image": False}
        if len(api.steps) == 1 and "DENIED" not in seen:
            ready.set()
            if not go.wait(25):
                raise RuntimeError("Timed out at barrier")
            return "bemtevi_act", {"commands": "wait 2100\nclick 300 180", "include_image": False}
        api.status = "denied" if "DENIED" in seen else "received"
        return None, {}

    api.plan = plan
    thread = threading.Thread(target=api.serve_forever, daemon=True)
    thread.start()
    engine = find_exe("hermes")
    cmd = build_hermes_command(engine, "Complete this local team exercise.", cwd=str(work), toolsets="bemtevi")
    cmd += ["--oneshot", "--provider", "custom", "--base-url", f"http://127.0.0.1:{api.server_port}/v1",
            "--api-key", "local-demo", "--model", "synthetic", "--max-turns", "4"]
    try:
        result = subprocess.run(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                                timeout=115, creationflags=subprocess.CREATE_NO_WINDOW)
        print("Hermes CLI", result.returncode, api.steps, api.status)
        assert result.returncode == 0 and api.steps == list(api.expected)
        return api.status
    finally:
        api.shutdown()
        api.server_close()


def trial(scenario):
    before = [receipt(i) for i in range(2)]
    ready, go = threading.Event(), threading.Event()
    assert "DENIED" not in invoke("observe")
    other = pool.submit(run_hermes, scenario, ready, go)
    try:
        wait_for(lambda: ready.is_set() or other.done(), 100)
        if other.done():
            raise RuntimeError(f"Hermes ended before synchronization: {other.result()}")
        registered = hub.list_agents()
        print("Observed clients", [(r["host"], r["state"],r["hwnd"]) for r in registered])
        assert any(r["host"] == "Hermes" and r["hwnd"] == targets[int(scenario != "collision")][0]
                   and r["state"] == "idle" for r in registered)
        action = pool.submit(invoke, "act", commands="wait 2400\nclick 300 180")
        wait_for(lambda: any(r["host"] == "Codex" and r["state"] == "running" for r in hub.list_agents()), 5)
        go.set()

        def overlapping():
            both = {r["host"]: r for r in hub.list_agents() if r["state"] in ("running", "waiting")}
            if (set(both) == {"Codex", "Hermes"} and both["Codex"]["state"] == "running"
                    and both["Hermes"]["hwnd"] == targets[int(scenario != "collision")][0]
                    and both["Hermes"]["queue_position"] == (2 if scenario == "collision" else 1)
                    and both["Hermes"]["state"] == ("waiting" if scenario == "collision" else "running")):
                return both

        active = wait_for(overlapping, 4)
        print("Overlap verified", scenario)
        if scenario == "cancel":
            assert hub.cancel(active["Codex"]["id"])
        first = action.result(timeout=35)
        print("Codex", first.splitlines()[:3])
        second = other.result(timeout=100)
        delta = [receipt(i) - before[i] for i in range(2)]
        print("Received clicks", delta, "cancelled", "cancelado" in first)
        assert delta == {"both": [1, 1], "collision": [1, 0], "cancel": [0, 1]}[scenario]
        if scenario == "collision":
            assert second == "denied" and active["Hermes"]["queue_position"] == 2
        if scenario == "cancel":
            assert "interrompido" in first or "cancelado" in first or "FAILED" in first
        assert wg.GetForegroundWindow() == original
        guard()
        return {"test": scenario, "overlap": True, "focus_changed": False, "clicks": delta,
                "hermes": second, "agents": {key: {k: row[k] for k in ("state", "queue_position", "queue_size")}
                                               for key, row in active.items()}}
    finally:
        go.set()


guard()
enable_dpi_awareness()
assert Path(os.environ["BEMTEVI_HOME"]).resolve().is_relative_to(scratch)
exe = scratch / "TeamTarget.exe"
compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
subprocess.run([str(compiler), "/nologo", "/target:winexe", "/out:" + str(exe),
                "/r:System.Drawing.dll", "/r:System.Windows.Forms.dll", str(assets / "TeamTarget.cs")],
               check=True, creationflags=subprocess.CREATE_NO_WINDOW)
targets = [create(0), create(1)]
time.sleep(.3)
original = wg.GetForegroundWindow()
hub = AgentHub()
stop = threading.Event()
command = codex_command(find_exe("codex"), "gpt-6.1-terra", desktop_command(Mode.REVIEW) + args(0), effort="low")
env = client_environment()
env.update(BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1", BEMTEVI_NO_POPUP="1", BEMTEVI_NATIVE="0")
server = codex_warm._Server(command, env, str(scratch))
try:
    server.initialize(stop)
    server.prepare(stop, command)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = []
        for test in ("both", "collision", "cancel"):
            results.append(trial(test))
            if test == "both":
                capture(0, "codex")
                capture(1, "hermes")
            (out / "result.json").write_text(json.dumps(results, indent=2), encoding="utf8")
finally:
    server.close()
guard()
print("Verified", len(results), "scenarios")
