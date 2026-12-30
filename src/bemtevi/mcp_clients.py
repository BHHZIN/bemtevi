"""Per-invocation MCP settings for signed-in CLIs. No changes to global agent configuration."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .core.types import Mode

DESKTOP_TOOLS = ("bemtevi_observe", "bemtevi_act")
TOOLS = DESKTOP_TOOLS


def client_environment() -> dict[str, str]:
    """Use the CLI account even when a separate API key is saved in Bemtevi."""
    env = dict(os.environ)
    for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY",
                "OPENAI_BASE_URL", "ANTHROPIC_BASE_URL", "OPENCODE_API_KEY", "GEMINI_API_KEY",
                "GOOGLE_API_KEY", "DASHSCOPE_API_KEY"):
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


def list_claude_models(exe: str) -> list[dict]:
    """Ask the installed CLI for the session's model picker without sending a prompt."""
    request = {"type": "control_request", "request_id": "catalog", "request": {"subtype": "initialize"}}
    args = [
        *_launcher(exe), "-p", "--verbose", "--output-format", "stream-json", "--input-format", "stream-json",
        "--no-session-persistence", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
        "--tools", "", "--disable-slash-commands", "--setting-sources", "",
    ]
    with tempfile.TemporaryDirectory(prefix="bemtevi-models-") as cwd:
        result = subprocess.run(
            args, cwd=cwd, env=client_environment(), input=json.dumps(request) + "\n",
            capture_output=True, encoding="utf-8", errors="replace", timeout=16,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    for line in result.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "control_response":
            response = event["response"]
            if response.get("request_id") == request["request_id"] and response.get("subtype") == "success":
                return response["response"]["models"]
    raise RuntimeError("Claude Code did not return a model catalog.")


def desktop_command(mode: Mode, *, fake: bool = False, private: bool = False) -> list[str]:
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    command = [str(python), "-m", "bemtevi", "mcp", "--client-mode", mode.value]
    if private:
        command.append("--private")
    if fake:
        command.extend(["--fake", "--no-hooks", "--headless"])
    return command


_DESKTOP_INSTRUCTIONS_FILE = Path(__file__).resolve().parent / "resources" / "codex-desktop-instructions.txt"
DESKTOP_INSTRUCTIONS = _DESKTOP_INSTRUCTIONS_FILE.read_text(encoding="utf-8").strip()

# Desktop sessions connect a single MCP server, with images in tool replies.
# Keep the same tool restrictions on exec and on prepared app-server threads.
DESKTOP_DISABLED_FEATURES = (
    "shell_tool", "shell_snapshot", "hooks", "plugins", "apps", "multi_agent",
    "multi_agent_v2", "memories", "mcp_connection_sharing", "remote_control",
    "remote_plugin", "skill_mcp_dependency_install", "tool_suggest", "view_image",
)


def codex_desktop_prompt(text: str, mode: Mode) -> str:
    """The same compact desktop contract for a cold fallback and warm turn."""
    return f"{DESKTOP_INSTRUCTIONS} Mode: {mode.value}. User request: {text}"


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


def codex_command(exe: str, model: str, server: list[str], *, effort: str = "medium",
                  tool_names: tuple[str, ...] = TOOLS) -> CodexCommand:
    """Connect only this server for the turn. The prompt goes through stdin."""
    if effort not in ("low", "medium"):
        raise ValueError("Use low ou medium para o esforço do Codex.")
    if not tool_names or len(set(tool_names)) != len(tool_names) or not set(tool_names) <= set(TOOLS):
        raise ValueError("Conjunto de ferramentas MCP inválido.")
    launcher = _launcher(exe)
    cmd = [
        *launcher, "exec", "--ignore-user-config", "--ephemeral", "--sandbox", "read-only",
        "--skip-git-repo-check", "--disable", "shell_tool", "--json", "--model", model,
    ]
    settings = {
        "mcp_servers.bemtevi.command": server[0],
        "mcp_servers.bemtevi.args": server[1:],
        "mcp_servers.bemtevi.required": True,
        "mcp_servers.bemtevi.enabled_tools": list(tool_names),
        "mcp_servers.bemtevi.env_vars": [
            "BEMTEVI_HOME", "BEMTEVI_NO_AUTOSTART", "BEMTEVI_NO_VOICE", "BEMTEVI_NATIVE", "PYTHONUTF8",
            "BEMTEVI_AGENT_CURSOR", "BEMTEVI_NO_POPUP", "BEMTEVI_MCP_UI",
            "BEMTEVI_WORKSPACE", "BEMTEVI_WORKSPACE_INPUT", "BEMTEVI_SESSION_MODE",
            "BEMTEVI_MCP_TIMINGS", "BEMTEVI_ROUTINE_SESSION", "BEMTEVI_FRESH_TURN",
        ],
        "mcp_servers.bemtevi.startup_timeout_sec": 30,
        "mcp_servers.bemtevi.tool_timeout_sec": 180,
        "model_reasoning_effort": effort,
        "web_search": "disabled",
    }
    if "mcp" in server and "--client-mode" in server:
        # Keep the cold CLI aligned with the ephemeral desktop thread. Do
        # not load coding-project instructions into a desktop-only session.
        settings.update({
            "project_doc_max_bytes": 0,
            "skills.include_instructions": False,
            "skills.bundled.enabled": False,
            "model_instructions_file": str(_DESKTOP_INSTRUCTIONS_FILE),
            "model_reasoning_summary": "none",
            "model_verbosity": "low",
            "developer_instructions": (
                "For authorized desktop work, start with the tool call without a preamble. "
                "Respect the active safety mode. Report verified outcomes briefly."
            ),
        })
        settings.update({f"features.{feature}": False for feature in DESKTOP_DISABLED_FEATURES})
    # exec cannot prompt for individual RPCs. The limited Bemtevi server
    # enforces the user's own mode and physical confirmation at execution time.
    for name in tool_names:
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
        from .conversation_memory import DesktopTurnTrace
        from .core.refinement import VisualReceipt

        self.session_id = None
        self.text_chunks = 0
        self.error = False
        self.visual_receipt = VisualReceipt()
        self.desktop_trace = DesktopTurnTrace()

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
            if kind == "item.started" and item.get("tool") in TOOLS:
                self.visual_receipt.record(None)
                self.desktop_trace.started(item["tool"])
            if item.get("error") or item.get("status") == "failed":
                if kind == "item.completed" and item.get("tool") in TOOLS:
                    self.desktop_trace.record(item["tool"], None)
                self.error = True
                return [{"type": "error", "text": "Codex não conseguiu acessar a ferramenta do bemtevi. Confira o MCP."}]
            if kind == "item.completed" and item.get("tool") in TOOLS:
                self.visual_receipt.record(item.get("result"))
                self.desktop_trace.record(item["tool"], item.get("result"))
            return [{"type": "tool", "name": item.get("tool", "bemtevi"), "status": item.get("status", "")}]
        if kind == "item.completed" and item.get("type") == "agent_message" and item.get("text"):
            if item.get("phase") == "commentary":
                return [{"type": "progress", "text": item["text"]}]
            self.text_chunks += 1
            return [{"type": "text_delta", "text": item["text"]}]
        return []
