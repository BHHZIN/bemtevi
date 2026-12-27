"""Per-invocation MCP settings for signed-in CLIs. No changes to global agent configuration."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .core.types import Mode

TOOLS = ("bemtevi_observe", "bemtevi_act")


def client_environment() -> dict[str, str]:
    """Use the CLI account even when a separate API key is saved in Bemtevi."""
    env = dict(os.environ)
    for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY",
                "OPENAI_BASE_URL", "ANTHROPIC_BASE_URL", "OPENCODE_API_KEY"):
        env.pop(key, None)
    return env


def signed_in(client: str) -> bool:
    """Read the CLI's login status without exposing its raw output or account identity."""
    from .config import CLIENT_MODELS
    from .engines import find_exe

    exe = find_exe(CLIENT_MODELS[client][0])
    if not exe:
        return False
    args = ["login", "status"] if client == "codex" else ["auth", "status", "--json"]
    result = subprocess.run(
        [*_launcher(exe), *args], stdin=subprocess.DEVNULL, capture_output=True, env=client_environment(),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=12,
    )
    if result.returncode:
        return False
    return client == "codex" or json.loads(result.stdout).get("loggedIn") is True


def desktop_command(mode: Mode, *, fake: bool = False) -> list[str]:
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    command = [str(python), "-m", "bemtevi", "mcp", "--client-mode", mode.value]
    if fake:
        command.extend(["--fake", "--no-hooks", "--headless"])
    return command


def _launcher(exe: str) -> list[str]:
    """Never pass MCP JSON or arbitrary user text through cmd.exe."""
    if os.name == "nt" and exe.lower().endswith((".bat", ".cmd")):
        path = Path(exe)
        script = path.parent / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
        node = shutil.which("node.exe")
        if path.stem.lower() == "codex" and node and script.is_file():
            return [node, str(script)]
        native = shutil.which(path.stem + ".exe")
        if not native:
            raise ValueError(f"Instale o executável nativo de {path.stem} para usar o MCP.")
        return [native]
    return [exe]


class CodexCommand(list[str]):
    """Keep the structured launch parameters alongside the ordinary exec argv."""

    def __init__(self, args, launcher, model, settings):
        super().__init__(args)
        self.original = tuple(args)
        self.launcher = tuple(launcher)
        self.model = model
        self.settings = settings


def codex_command(exe: str, model: str, server: list[str], *, effort: str = "medium") -> CodexCommand:
    """Connect only this server for the turn. The prompt goes through stdin."""
    if effort not in ("low", "medium"):
        raise ValueError("Use low ou medium para o esforço do Codex.")
    launcher = _launcher(exe)
    cmd = [
        *launcher, "exec", "--ignore-user-config", "--ephemeral", "--sandbox", "read-only",
        "--skip-git-repo-check", "--disable", "shell_tool", "--json", "--model", model,
    ]
    settings = {
        "mcp_servers.bemtevi.command": server[0],
        "mcp_servers.bemtevi.args": server[1:],
        "mcp_servers.bemtevi.required": True,
        "mcp_servers.bemtevi.enabled_tools": list(TOOLS),
        "mcp_servers.bemtevi.env_vars": [
            "BEMTEVI_HOME", "BEMTEVI_NO_AUTOSTART", "BEMTEVI_NO_VOICE", "BEMTEVI_NATIVE", "PYTHONUTF8",
            "BEMTEVI_AGENT_CURSOR", "BEMTEVI_NO_POPUP",
        ],
        "mcp_servers.bemtevi.startup_timeout_sec": 30,
        "mcp_servers.bemtevi.tool_timeout_sec": 180,
        "model_reasoning_effort": effort,
        "web_search": "disabled",
    }
    # exec cannot prompt for individual RPCs. The limited Bemtevi server
    # enforces the user's own mode and physical confirmation at execution time.
    for name in TOOLS:
        settings[f"mcp_servers.bemtevi.tools.{name}.approval_mode"] = "approve"
    for name, value in settings.items():
        cmd.extend(["-c", name + "=" + json.dumps(value, ensure_ascii=False)])
    return CodexCommand([*cmd, "-"], launcher, model, settings)


def claude_command(exe: str, model: str, server: list[str]) -> list[str]:
    config = {"mcpServers": {"bemtevi": {"command": server[0], "args": server[1:]}}}
    return [
        *_launcher(exe), "-p", "--output-format", "json", "--no-session-persistence", "--strict-mcp-config",
        "--mcp-config", json.dumps(config, ensure_ascii=False), "--tools", "",
        "--allowedTools", ",".join(f"mcp__bemtevi__{name}" for name in TOOLS),
        "--model", model or "sonnet",
    ]


class CodexStreamParser:
    """Project JSONL into the small UI event vocabulary; never echo tool arguments or screenshots."""

    def __init__(self):
        self.session_id = None
        self.text_chunks = 0
        self.error = False

    def feed(self, line: str) -> list[dict]:
        try:
            event = json.loads(line)
        except ValueError:
            return []
        return self.feed_event(event)

    def feed_event(self, event: object) -> list[dict]:
        """Share projection between exec JSONL and already decoded app-server events."""
        if not isinstance(event, dict):
            return []
        item = event.get("item") or {}
        kind = event.get("type")
        if kind in ("error", "turn.failed") and not self.error:
            self.error = True
            return [{"type": "error", "text": "Codex não concluiu o turno. Confira o modelo e o login com codex login status."}]
        if not isinstance(item, dict) or kind not in ("item.started", "item.completed"):
            return []
        if item.get("type") == "mcp_tool_call" and item.get("server") == "bemtevi":
            if item.get("error") or item.get("status") == "failed":
                self.error = True
                return [{"type": "error", "text": "Codex não conseguiu acessar a ferramenta do bemtevi. Confira o MCP."}]
            return [{"type": "tool", "name": item.get("tool", "bemtevi"), "status": item.get("status", "")}]
        if kind == "item.completed" and item.get("type") == "agent_message" and item.get("text"):
            if item.get("phase") == "commentary":
                return [{"type": "progress", "text": item["text"]}]
            self.text_chunks += 1
            return [{"type": "text_delta", "text": item["text"]}]
        return []
