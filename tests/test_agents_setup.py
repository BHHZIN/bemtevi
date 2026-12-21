from __future__ import annotations

import json
import subprocess

import pytest

from bemtevi.agents import AGENT_TARGETS, build_agent_command, find_agent_exe, normalize_target
from bemtevi.cli import build_parser
from bemtevi.integrations import (
    integration_status,
    mcp_command,
    setup_claude_code,
)
from bemtevi.voice.daemon import VoiceDaemon


def _isolated_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / ".claude"))
    monkeypatch.setenv("CLAUDE_CONFIG_JSON", str(tmp_path / ".claude.json"))
    return tmp_path


# ---------------------------------------------------------------------------
# agent command builders (scope: Claude Code only)
# ---------------------------------------------------------------------------

def test_normalize_and_build_claude_code_commands():
    assert AGENT_TARGETS == ("claude-code",)
    assert normalize_target("claude") == "claude-code"
    assert normalize_target("Claude_Code") == "claude-code"
    assert normalize_target("") is None

    p, fb = build_agent_command("claude-code", "/x/claude", "oi", continue_latest=True)
    assert p == ["/x/claude", "-p", "--continue", "oi"] and fb == ["/x/claude", "-p", "oi"]
    p, fb = build_agent_command("claude", "/x/claude", "oi", continue_latest=False)
    assert p == ["/x/claude", "-p", "oi"] and fb is None

    with pytest.raises(ValueError):
        build_agent_command("nope", "/x/nope", "oi")
    # Codex / Cursor were removed from the supported harness scope.
    for gone in ("codex", "codex-cli", "cursor", "cursor-agent", "agent"):
        with pytest.raises(ValueError):
            build_agent_command(gone, "/x/agent", "oi")


def test_find_agent_exe_candidates():
    exe, label = find_agent_exe("claude", which=lambda name: "/bin/claude" if name == "claude" else None)
    assert exe == "/bin/claude" and label == "Claude Code"
    exe, label = find_agent_exe("claude-code", which=lambda name: None)
    assert exe is None and label == "Claude Code"
    # Removed targets are not looked up even if a matching binary exists.
    seen: list[str] = []

    def which(name: str) -> str:
        seen.append(name)
        return f"/bin/{name}"

    exe, _ = find_agent_exe("codex", which=which)
    assert exe is None and seen == []
    exe, _ = find_agent_exe("cursor", which=which)
    assert exe is None and seen == []


def test_unsupported_harnesses_removed_from_integrations_and_cli():
    import bemtevi.integrations as integ

    assert not hasattr(integ, "setup_codex") and not hasattr(integ, "setup_cursor")
    assert not hasattr(integ, "codex_mcp_block") and not hasattr(integ, "cursor_dir")
    p = build_parser()
    for argv in (
        ["setup", "codex"],
        ["setup", "cursor"],
        ["voice", "--target", "codex"],
        ["voice", "--target", "cursor"],
    ):
        with pytest.raises(SystemExit):
            p.parse_args(argv)


# ---------------------------------------------------------------------------
# setups
# ---------------------------------------------------------------------------

def test_setup_claude_code_merges_and_is_idempotent(monkeypatch, tmp_path):
    home = _isolated_home(monkeypatch, tmp_path)
    cfg = home / ".claude.json"
    original = json.dumps({"mcpServers": {"other": {"command": "x", "args": []}}, "theme": "dark"})
    cfg.write_text(original, encoding="utf-8")
    res = setup_claude_code(write=True)
    assert res["wrote_config"] is True
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data["theme"] == "dark" and data["mcpServers"]["other"] == {"command": "x", "args": []}
    cmd, args = mcp_command()
    assert data["mcpServers"]["bemtevi"] == {"command": cmd, "args": list(args)}
    assert (home / ".claude.json.bak").read_text(encoding="utf-8") == original
    assert (home / ".claude" / "skills" / "bemtevi" / "SKILL.md").exists()
    assert (home / ".claude" / "commands" / "bemtevi.md").exists()
    assert (home / ".claude" / "commands" / "bemtevi-guia.md").exists()
    assert any(c.endswith("bemtevi.md") for c in res["commands"])
    st = integration_status()
    assert st["claude_skill"] and st["claude_config"] and st["claude_command"]
    assert not any("codex" in k or "cursor" in k for k in st)
    # second write: already present, nothing changes
    again = setup_claude_code(write=True)
    assert again["wrote_config"] is False and "já tem" in again["note"]
    # dry run
    dry = setup_claude_code(write=False)
    assert dry["wrote_config"] is False and "mcpServers.bemtevi" in dry["note"]
    assert "mcpServers" in dry["snippet"]


def test_setup_claude_code_rejects_invalid_json(monkeypatch, tmp_path):
    home = _isolated_home(monkeypatch, tmp_path)
    (home / ".claude.json").write_text("{not json", encoding="utf-8")
    res = setup_claude_code(write=True)
    assert res["wrote_config"] is False and "não é JSON válido" in res["note"]
    assert (home / ".claude.json").read_text(encoding="utf-8") == "{not json"


# ---------------------------------------------------------------------------
# voice routing to the Claude Code CLI
# ---------------------------------------------------------------------------

class StubDaemon:
    def __init__(self):
        self.cwd = "."
        self.opencode_continue = True
        self.statuses: list[tuple[str, str]] = []
        self.errors: list[str] = []
        outer = self

        class _Hud:
            def status(self, text, state="info"):
                outer.statuses.append((str(text), state))

        self.hud = _Hud()

    def _error(self, msg: str) -> None:
        self.errors.append(str(msg))


def test_voice_daemon_routes_to_agent_with_continue_fallback(monkeypatch):
    calls: list[list[str]] = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        if len(calls) == 1:
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="no session")
        return subprocess.CompletedProcess(argv, 0, stdout="resposta final\n", stderr="")

    monkeypatch.setattr("bemtevi.voice.daemon.find_agent_exe", lambda tool: ("/fake/claude", "Claude Code"))
    monkeypatch.setattr("bemtevi.voice.daemon.subprocess.run", fake_run)
    stub = StubDaemon()
    VoiceDaemon._send_agent(stub, "claude-code", "abra o bloco de notas")
    assert calls == [
        ["/fake/claude", "-p", "--continue", "abra o bloco de notas"],
        ["/fake/claude", "-p", "abra o bloco de notas"],
    ]
    assert stub.statuses[-1] == ("Claude Code: resposta final", "ok")
    assert stub.statuses[0] == ("Enviando ao Claude Code…", "working")
    assert stub.errors == []


def test_voice_daemon_agent_missing_and_failure(monkeypatch):
    stub = StubDaemon()
    monkeypatch.setattr("bemtevi.voice.daemon.find_agent_exe", lambda tool: (None, "Claude Code"))
    VoiceDaemon._send_agent(stub, "claude-code", "oi")
    assert stub.errors and "Claude Code não encontrado no PATH" in stub.errors[0]

    stub2 = StubDaemon()
    monkeypatch.setattr("bemtevi.voice.daemon.find_agent_exe", lambda tool: ("/fake/claude", "Claude Code"))
    monkeypatch.setattr(
        "bemtevi.voice.daemon.subprocess.run",
        lambda argv, **kw: subprocess.CompletedProcess(argv, 1, stdout="", stderr="not logged in\n"),
    )
    VoiceDaemon._send_agent(stub2, "claude-code", "oi")
    assert stub2.errors and "Claude Code falhou" in stub2.errors[0] and "not logged in" in stub2.errors[0]


def test_cli_accepts_supported_setup_and_voice_targets():
    p = build_parser()
    for tgt, expected in (("claude-code", "claude-code"), ("claude", "claude")):
        assert p.parse_args(["setup", tgt]).target == expected
    assert p.parse_args(["voice", "--target", "claude-code"]).target == "claude-code"
