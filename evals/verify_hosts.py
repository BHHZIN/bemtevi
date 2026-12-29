"""Probe a real OpenCode, Claude Code or Hermes CLI with a loopback planner and the fake MCP desktop.

No credentials, user profile, screen or physical input required. This checks
tool routing and the event parser, never a model's ability to solve a task.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from bemtevi.core.types import Mode
from bemtevi.engines import build_hermes_command, build_opencode_command, find_exe
from bemtevi.mcp_clients import claude_command, desktop_command

if __package__:
    from .windows_pilot import BEMTEVI_TOOLS, isolated_env, metrics, profile
else:
    from windows_pilot import BEMTEVI_TOOLS, isolated_env, metrics, profile


class Planner(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.split("?")[0] == "/v1/messages":
            self.claude(request)
            return
        if self.path != "/v1/chat/completions":
            self.send_error(404)
            return
        names = {t.get("function", {}).get("name") for t in request.get("tools", [])}
        self.server.offered.update(n for n in names if n and "bemtevi" in n)
        seen = json.dumps([m for m in request.get("messages", []) if m["role"] == "tool"], ensure_ascii=False)
        observe, act = self.server.expected
        deferred = "tool_call" in names and observe == "bemtevi_observe"
        if (observe in names and act in names) or deferred:
            if hasattr(self.server, "plan"):
                name, args = self.server.plan(seen)
            elif "DENIED" in seen:
                self.server.steps.append("denied")
                name = None
            elif "Bloco de Notas" in seen:
                name = act
                args = {"commands": "click #4", "mode": "guide", "include_image": False}
            else:
                name = observe
                args = {"include_image": False}
            if name:
                self.server.steps.append(name)
                if deferred:
                    args = {"calls": [{"name": name, "arguments": args}]}
                    name = "tool_call"
        else:
            name = None  # e.g. title generation
        delta = {"role": "assistant", "content": "transport-ok"}
        if name and len(self.server.steps) <= 2:
            delta = {"role": "assistant", "tool_calls": [{
                "index": 0, "id": f"call_{name}_{len(self.server.steps)}", "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }]}
        reason = "tool_calls" if "tool_calls" in delta else "stop"
        body = {"id": "probe", "model": "synthetic", "created": 1, "object": "chat.completion"}
        if request.get("stream"):
            chunks = []
            for part, finish in ((delta, None), ({}, reason)):
                body["object"] = "chat.completion.chunk"
                body["choices"] = [{"index": 0, "delta": part, "finish_reason": finish}]
                chunks.append("data: " + json.dumps(body) + "\n\n")
            content = ("".join(chunks) + "data: [DONE]\n\n").encode()
            mime = "text/event-stream"
        else:
            body["choices"] = [{"index": 0, "message": delta, "finish_reason": reason}]
            content = json.dumps(body).encode()
            mime = "application/json"
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def claude(self, request):
        names = {tool["name"] for tool in request.get("tools", []) if "name" in tool}
        self.server.offered.update(names)
        observe, act = self.server.expected
        seen = json.dumps([p for m in request["messages"] if isinstance(m["content"], list)
                           for p in m["content"] if p.get("type") == "tool_result"], ensure_ascii=False)
        block = {"type": "text", "text": "transport-ok"}
        if {observe, act} <= names:
            if "DENIED" in seen:
                self.server.steps.append("denied")
            elif len(self.server.steps) < 2:
                name = act if "Bloco de Notas" in seen else observe
                args = {"include_image": False}
                if name == act:
                    args.update(commands="click #4", mode="guide")
                self.server.steps.append(name)
                block = {"type": "tool_use", "id": f"tool_{len(self.server.steps)}", "name": name, "input": args}
        usage = {"input_tokens": 10, "output_tokens": 3}
        body = {"id": "msg_test", "model": request["model"], "role": "assistant", "type": "message",
                "content": [block], "stop_reason": "tool_use" if block["type"] == "tool_use" else "end_turn",
                "stop_sequence": None, "usage": usage}
        if request.get("stream"):
            if block["type"] == "text":
                initial = {"type": "text", "text": ""}
                delta = {"type": "text_delta", "text": block["text"]}
            else:
                initial = {**block, "input": {}}
                delta = {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
            events = [
                {"type": "message_start", "message": {**body, "content": [], "stop_reason": None}},
                {"type": "content_block_start", "index": 0, "content_block": initial},
                {"type": "content_block_delta", "index": 0, "delta": delta},
                {"type": "content_block_stop", "index": 0},
                {"type": "message_delta", "delta": {"stop_reason": body["stop_reason"], "stop_sequence": None},
                 "usage": usage}, {"type": "message_stop"},
            ]
            content = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()
        else:
            content = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream" if request.get("stream") else "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


def environment(workdir, config=None):
    env = isolated_env(workdir, config)
    for key in list(env):
        if key.startswith("HERMES_") or any(w in key.upper() for w in ("TOKEN", "API_KEY", "PASSWORD", "CREDENTIAL", "SECRET")):
            del env[key]
    env.update(NO_PROXY="127.0.0.1,localhost", HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1")
    return env


def probe_claude(workdir: Path, engine: str, server) -> dict:
    server.expected = ("mcp__bemtevi__bemtevi_observe", "mcp__bemtevi__bemtevi_act")
    env = environment(workdir)
    env.update(ANTHROPIC_BASE_URL=f"http://127.0.0.1:{server.server_port}", ANTHROPIC_API_KEY="local-demo",
               CLAUDE_CONFIG_DIR=str(workdir / "claude"), CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
               ENABLE_TOOL_SEARCH="false")
    cmd = claude_command(engine, "sonnet", desktop_command(Mode.GUIDE, fake=True))
    result = subprocess.run(cmd, cwd=workdir, env=env, input=b"Check the offline desktop.",
                            capture_output=True, timeout=90)
    if result.returncode or server.steps != [*server.expected, "denied"]:
        raise RuntimeError(f"Claude exit={result.returncode}, routing={server.steps}, offered={sorted(server.offered)}")
    return {"host": "claude", "steps": server.steps, "tool_calls": 2}


def probe_opencode(workdir: Path, engine: str, server) -> dict:
    server.expected = ("desktop_bemtevi_observe", "desktop_bemtevi_act")
    model = "probe/synthetic"
    command = [sys.executable, "-m", "bemtevi", "mcp", "--fake", "--headless", "--no-hooks"]
    config = profile(model, command, list(BEMTEVI_TOOLS))
    config.update(
        enabled_providers=["probe"], small_model=model,
        provider={"probe": {
            "name": "Loopback", "npm": "@ai-sdk/openai-compatible",
            "options": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1", "apiKey": "local-demo"},
            "models": {"synthetic": {"name": "synthetic", "tool_call": True}},
        }},
    )
    env = environment(workdir, config)
    cmd = build_opencode_command(engine, "Check the offline desktop.", cwd=str(workdir), pure=True, agent="pilot")
    cmd[2:2] = ["--model", model]
    result = subprocess.run(cmd, cwd=workdir, env=env, capture_output=True, timeout=90)
    counts = metrics(result.stdout.splitlines(), set(config["permission"]) - {"*"})
    if (
        result.returncode or server.steps != [*server.expected, "denied"] or counts["tool_calls"] != 2
        or counts["unexpected_tool_calls"] or counts["engine_errors"]
    ):
        raise RuntimeError(f"OpenCode exit={result.returncode}, routing={server.steps}, counts={counts}")
    return {"host": "opencode", "steps": server.steps, "tool_calls": counts["tool_calls"]}


def probe_hermes(workdir: Path, engine: str, server) -> dict:
    server.expected = ("bemtevi_observe", "bemtevi_act")
    profile_dir = workdir / "hermes"
    # This probe verifies offline routing. Enabling a plugin through the Hermes
    # package manager can trigger a network install even on a managed CLI.
    profile_dir.mkdir()
    (profile_dir / "config.yaml").write_text("plugins:\n  enabled: [bemtevi]\n", encoding="utf-8")
    env = environment(workdir)
    env.update(HERMES_HOME=str(profile_dir), HERMES_DISABLE_LAZY_INSTALLS="1", HERMES_NO_AUTO_UPDATE="1")
    subprocess.run(
        [sys.executable, "-m", "bemtevi", "setup", "hermes", "--write"], env=env, cwd=workdir,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, check=True, timeout=80,
    )
    # Point both binary resolution paths at the fake desktop, including in the Hermes host process.
    if os.name == "nt":
        launcher = workdir / "fake.cmd"
        launcher.write_text(f'@echo off\n"{sys.executable}" -m bemtevi mcp --fake --headless --no-hooks\n', "utf-8")
    else:
        launcher = workdir / "fake"
        launcher.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -m bemtevi mcp --fake --headless --no-hooks\n')
        launcher.chmod(0o700)
    env["BEMTEVI_BIN"] = str(launcher)
    (profile_dir / "plugins/bemtevi/launcher.json").write_text(json.dumps({"bin": str(launcher)}), "utf-8")
    cmd = build_hermes_command(engine, "Check the offline desktop.", cwd=str(workdir), toolsets="bemtevi")
    cmd += ["--oneshot", "--provider", "custom", "--base-url", f"http://127.0.0.1:{server.server_port}/v1",
            "--api-key", "local-demo", "--model", "synthetic", "--max-turns", "4"]
    try:
        result = subprocess.run(cmd, env=env, cwd=workdir, stdin=subprocess.DEVNULL, capture_output=True, timeout=90)
    finally:
        # Some Hermes releases keep a session-only gateway alive after --oneshot.
        # Only ever address the disposable profile created above.
        pid_path = profile_dir / "gateway.pid"
        if pid_path.is_file():
            record = json.loads(pid_path.read_text("utf-8"))
            if (record.get("kind") == "hermes-gateway" and "--sessions-only" in record.get("argv", [])
                    and Path(record["hermes_home"]).samefile(profile_dir)):
                subprocess.run(
                    [engine, "gateway", "stop", "--yes"], env=env, cwd=workdir, stdin=subprocess.DEVNULL,
                    capture_output=True, timeout=45, check=True,
                )
    if result.returncode or server.steps != [*server.expected, "denied"]:
        raise RuntimeError(f"Hermes exit={result.returncode}, routing={server.steps}, offered={sorted(server.offered)}")
    return {"host": "hermes", "steps": server.steps, "tool_calls": 2}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", choices=["hermes", "opencode", "claude"])
    host = parser.parse_args().host
    engine = find_exe(host)
    if not engine:
        raise SystemExit(f"{host} CLI missing")
    with tempfile.TemporaryDirectory(prefix="bemtevi-probe-") as tmp, ThreadingHTTPServer(
        ("127.0.0.1", 0), Planner
    ) as server:
        server.steps = []
        server.offered = set()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            probe = {"hermes": probe_hermes, "opencode": probe_opencode, "claude": probe_claude}[host]
            print(json.dumps({"planner": "loopback", "fake_desktop": True, **probe(Path(tmp), engine, server)}))
        finally:
            server.shutdown()
