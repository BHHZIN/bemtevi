"""Matched real Hermes Agent trials on the disposable Win32 desktop."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import win32gui
import win32process
import yaml
from daily_terra import GOALS

from bemtevi.integrations import native_plugin_source

MODEL = "deepseek-v4.1-flash"
PROVIDER = "opencode-go"
LIMIT = 12
TIMEOUT = 180
NATIVE_ACTIONS = ("click", "double_click", "type", "key", "scroll", "set_value", "wait")
TEST_RULES = """Use only the desktop tools exposed for this trial. The application and data are disposable.
Work only in the identified test window. Use background input, no foreground focus, and observe before acting.
Never open another window, navigate externally, use a terminal, code, or a second agent.
If an action is denied, choose a visible alternative or stop. Verify the result and finish.
"""

GUARD = """from hermes_sdk import Plugin, tool
from hermes_sdk.hooks import ToolBlock

plugin = Plugin()
PID = {pid}
HWND = {hwnd}
ENGINE = {engine!r}
ACTIONS = {actions!r}
KEYS = {{'enter', 'return', 'tab', 'escape', 'esc', 'backspace', 'up', 'down', 'left', 'right', 'ctrl+a'}}

@plugin.on(tool.before_call)
def confine(ctx, event):
    name, args = event.tool_name, event.args
    if ENGINE == 'hermes':
        if name != 'computer_use':
            return ToolBlock('Only computer_use is enabled in this fixture.')
        action = args.get('action')
        if args.get('delivery_mode') == 'foreground' or args.get('bring_to_front') or args.get('raise_window'):
            return ToolBlock('Use background delivery in the disposable window.')
        if action == 'capture':
            if args.get('pid') != PID or args.get('window_id') != HWND:
                return ToolBlock(f'Capture PID {{PID}} and window_id {{HWND}} explicitly.')
            return None
        if action == 'run_steps':
            steps = args.get('steps')
            if not isinstance(steps, (list, tuple)) or not steps or any(
                st.get('action') not in ACTIONS or st.get('action') == 'key' and str(st.get('keys', '')).lower() not in KEYS
                for st in steps
            ):
                return ToolBlock('Use explicit background steps in the test window.')
        elif action not in ACTIONS:
            return ToolBlock('Use capture or permitted background input; other actions are outside the fixture.')
        if args.get('pid') not in (None, PID) or args.get('window_id') not in (None, HWND):
            return ToolBlock('The target is outside the fixture.')
        if action == 'key' and str(args.get('keys', '')).lower() not in KEYS:
            return ToolBlock('Use a simple editing key in this fixture.')
    else:
        if name not in ('bemtevi_observe', 'bemtevi_act', 'bemtevi_stop'):
            return ToolBlock('Use Bemtevi observe and act in the fixture.')
        if args.get('rebind') or args.get('background') is False or args.get('mode') not in (None, '', 'review', 'guide', 'dry-run'):
            return ToolBlock('Keep the bound window and review safety mode.')
        for line in str(args.get('commands', '')).splitlines():
            parts = line.strip().split(maxsplit=1)
            if not parts:
                continue
            if parts[0] not in ('click', 'double', 'right', 'move', 'scroll', 'type', 'press', 'wait', 'say', 'done', 'fail', 'callout'):
                return ToolBlock('Use only desktop inputs within the fixture.')
            if parts[0] == 'press' and (len(parts) < 2 or parts[1].lower() not in KEYS):
                return ToolBlock('Use a simple editing key in this fixture.')
    return None
"""


def run_trial(hwnd, task, engine, index, scratch, key, check_target):
    check_target(hwnd)
    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
    app = "msedge" if win32gui.GetClassName(hwnd) != "SALFRAME" else "soffice"
    work = scratch / f"hermes-live-{engine}-{task}-{index}"
    home = work / "profile"
    plugins = home / "plugins"
    guard = plugins / "fixture_guard"
    guard.mkdir(parents=True)
    (guard / "plugin.yaml").write_text(
        "name: fixture_guard\nversion: 1.0.0\ndescription: Confine the benchmark to its window\nprovides_hooks: [pre_tool_call]\n",
        encoding="utf-8",
    )
    (guard / "__init__.py").write_text(GUARD.format(pid=pid, hwnd=hwnd, engine=engine, actions=NATIVE_ACTIONS), encoding="utf-8")

    enabled = ["fixture_guard"]
    toolset, hint = "computer_use", f"Use computer_use(action='capture', app='{app}', pid={pid}, window_id={hwnd}, mode='som') to start. Use subsequent background input only."
    launcher = work / "fixture.cmd"
    if engine == "bemtevi":
        dest = plugins / "bemtevi"
        shutil.copytree(native_plugin_source("hermes"), dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        enabled.append("bemtevi")
        args = [sys.executable, "-I", "-m", "bemtevi", "mcp", "--headless", "--no-hooks", "--background", "--private",
                "--workspace", f"hwnd:{hwnd}:pid:{pid}", "--workspace-input", "messages"]
        launcher.write_text("@echo off\n" + subprocess.list2cmdline(args) + "\n", encoding="utf-8")
        (dest / "launcher.json").write_text(json.dumps({"bin": str(launcher)}), encoding="utf-8")
        toolset, hint = "bemtevi", "Use bemtevi_observe, then bemtevi_act with current numbered controls or image coordinates."

    config = {
        "plugins": {"enabled": enabled, "isolation": "host"},
        "computer_use": {"no_overlay": True, "capture_after_mode": "som", "permission_mode": "standard"},
        "command_allowlist": [f"cua:{action}:background" for action in NATIVE_ACTIONS],
        "agent": {"image_input_mode": "native", "run_budget_seconds": TIMEOUT},
    }
    (home / "config.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
    env = os.environ.copy()
    env.update(
        HERMES_HOME=str(home), HERMES_DISABLE_LAZY_INSTALLS="1", HERMES_NO_AUTO_UPDATE="1",
        OPENCODE_GO_API_KEY=key, BEMTEVI_BIN=str(launcher) if engine == "bemtevi" else "",
        BEMTEVI_NO_AUTOSTART="1", BEMTEVI_NO_VOICE="1", BEMTEVI_NO_POPUP="1",
        PYTHONPYCACHEPREFIX=str(work / "pycache"),
    )
    prompt = GOALS[task] + "\n" + TEST_RULES + "\n" + hint
    query = work / "query.txt"
    query.write_text(prompt, encoding="utf-8")
    # The Hermes CLI normally spawns a detached gateway. Use its actual AIAgent
    # entry point so the benchmark retains every child in the Win32 job.
    command = [env["BENCH_HERMES_PYTHON"], str(Path(__file__).with_name("hermes_agent_runner.py")),
               env["BENCH_HERMES_RUNTIME"], str(query), toolset]
    start = time.perf_counter()
    timed_out = False
    try:
        result = subprocess.run(command, env=env, cwd=work, stdin=subprocess.DEVNULL, capture_output=True,
                                timeout=TIMEOUT + 45, creationflags=subprocess.CREATE_NO_WINDOW)
        output = result.stdout.decode("utf-8", "replace")
        code = result.returncode
        error = result.stderr.decode("utf-8", "replace").replace(key, "<redacted>") if key else ""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        output = (exc.stdout or b"").decode("utf-8", "replace")
        code, error = -1, "timeout"
    check_target(hwnd)
    elapsed = round(time.perf_counter() - start, 2)
    events = []
    for line in output.splitlines():
        try:
            data = json.loads(line)
        except (ValueError, TypeError):
            continue
        if isinstance(data, dict):
            events.append(data)
    final = next((event for event in reversed(events) if event.get("type") == "result"), {})
    trace = [{k: e.get(k) for k in ("type", "name", "tool", "tool_name", "status", "duration_ms", "images", "result_type") if k in e}
             for e in events if "tool" in str(e.get("type", ""))]
    answer = str(final.get("text", ""))[:400]
    if key:
        answer = answer.replace(key, "<redacted>")
    return {
        "provider": PROVIDER, "model": MODEL, "seconds": elapsed, "timeout": timed_out,
        "cli_ok": code == 0 and final.get("exit_code") == 0, "tool_calls": len(trace), "trace": trace,
        "tokens": final.get("tokens", {}), "answer": answer,
        "api_calls": final.get("api_calls", 0), "estimated_cost_usd": final.get("estimated_cost_usd"),
        "diagnostic": error[-350:] if code != 0 and error else "",
    }
