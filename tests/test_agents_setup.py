from __future__ import annotations

import json
import subprocess
import tomllib

import pytest

from bemtevi.agents import build_agent_command, find_agent_exe, normalize_target
from bemtevi.cli import build_parser
from bemtevi.integrations import (
    integration_status,
    mcp_command,
    setup_claude_code,
    setup_codex,
    setup_cursor,
)
from bemtevi.voice.daemon import VoiceDaemon


def _isolated_home(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / ".claude"))
    monkeypatch.setenv("CLAUDE_CONFIG_JSON", str(tmp_path / ".claude.json"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / ".codex"))
    monkeypatch.setenv("CURSOR_CONFIG_DIR", str(tmp_path / ".cursor"))
    return tmp_path


# ---------------------------------------------------------------------------
# agent command builders
# ---------------------------------------------------------------------------

def test_normalize_and_build_agent_commands():
    assert normalize_target("claude") == "claude-code"
    assert normalize_target("Claude_Code") == "claude-code"
    assert normalize_target("cursor-agent") == "cursor"
    assert normalize_target("") is None

    p, fb = build_agent_command("claude-code", "/x/claude", "oi", continue_latest=True)
    assert p == ["/x/claude", "-p", "--continue", "oi"] and fb == ["/x/claude", "-p", "oi"]
    p, fb = build_agent_command("claude", "/x/claude", "oi", continue_latest=False)
    assert p == ["/x/claude", "-p", "oi"] and fb is None

    p, fb = build_agent_command("codex", "/x/codex", "oi", continue_latest=True)
    assert p == ["/x/codex", "exec", "resume", "--last", "oi"] and fb == ["/x/codex", "exec", "oi"]
    p, fb = build_agent_command("codex", "/x/codex", "oi", continue_latest=False)
    assert p == ["/x/codex", "exec", "oi"] and fb is None

    p, fb = build_agent_command("cursor", "/x/cursor-agent", "oi", continue_latest=True)
    assert p == ["/x/cursor-agent", "-p", "--continue", "oi"] and fb == ["/x/cursor-agent", "-p", "oi"]
    with pytest.raises(ValueError):
        build_agent_command("nope", "/x/nope", "oi")


def test_find_agent_exe_candidates():
    exe, label = find_agent_exe("cursor", which=lambda name: "/bin/agent" if name == "agent" else None)
    assert exe == "/bin/agent" and label == "Cursor"
    exe, label = find_agent_exe("claude", which=lambda name: "/bin/claude" if name == "claude" else None)
    assert exe == "/bin/claude" and label == "Claude Code"
    exe, label = find_agent_exe("codex", which=lambda name: None)
    assert exe is None and label == "Codex"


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


def test_setup_codex_merges_toml_and_replaces_block(monkeypatch, tmp_path):
    home = _isolated_home(monkeypatch, tmp_path)
    cfg = home / ".codex" / "config.toml"
    cfg.parent.mkdir(parents=True)
    original = 'model = "gpt-5"\n\n[mcp_servers.other]\ncommand = "x"\nargs = ["y"]\n'
    cfg.write_text(original, encoding="utf-8")
    res = setup_codex(write=True)
    assert res["wrote_config"] is True
    text = cfg.read_text(encoding="utf-8")
    data = tomllib.loads(text)
    assert data["model"] == "gpt-5" and data["mcp_servers"]["other"]["command"] == "x"
    cmd, args = mcp_command()
    assert data["mcp_servers"]["bemtevi"] == {"command": cmd, "args": list(args)}
    assert (home / ".codex" / "config.toml.bak").read_text(encoding="utf-8") == original
    assert (home / ".agents" / "skills" / "bemtevi" / "SKILL.md").exists()
    assert (home / ".codex" / "prompts" / "bemtevi.md").exists()
    assert (home / ".codex" / "prompts" / "bemtevi-guia.md").exists()
    st = integration_status()
    assert st["codex_skill"] and st["codex_config"] and st["codex_command"]
    # rerun replaces the block in place (still valid TOML, block appears once)
    text2 = text.replace('command = "' + cmd.replace("\\", "\\\\") + '"', 'command = "old"', 1)
    cfg.write_text(text2, encoding="utf-8")
    again = setup_codex(write=True)
    assert again["wrote_config"] is True and "atualizado" in again["note"]
    final = cfg.read_text(encoding="utf-8")
    assert final.count("[mcp_servers.bemtevi]") == 1
    parsed = tomllib.loads(final)
    assert parsed["mcp_servers"]["bemtevi"]["command"] == cmd and parsed["mcp_servers"]["other"]["command"] == "x"


def test_setup_codex_rejects_invalid_toml(monkeypatch, tmp_path):
    home = _isolated_home(monkeypatch, tmp_path)
    cfg = home / ".codex" / "config.toml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("model = [unterminated", encoding="utf-8")
    res = setup_codex(write=True)
    assert res["wrote_config"] is False and "não seria válido" in res["note"]
    assert cfg.read_text(encoding="utf-8") == "model = [unterminated"


def test_setup_codex_creates_new_config_and_snippet(monkeypatch, tmp_path):
    home = _isolated_home(monkeypatch, tmp_path)
    dry = setup_codex(write=False)
    assert dry["wrote_config"] is False and "[mcp_servers.bemtevi]" in dry["snippet"]
    assert not (home / ".codex" / "config.toml").exists()
    res = setup_codex(write=True)
    assert res["wrote_config"] is True and "adicionado" in res["note"]
    data = tomllib.loads((home / ".codex" / "config.toml").read_text(encoding="utf-8"))
    assert data["mcp_servers"]["bemtevi"]["args"] == ["mcp"]


def test_setup_cursor_merges_mcp_json(monkeypatch, tmp_path):
    home = _isolated_home(monkeypatch, tmp_path)
    cfg = home / ".cursor" / "mcp.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"mcpServers": {"foo": {"command": "foo", "args": []}}}), encoding="utf-8")
    res = setup_cursor(write=True)
    assert res["wrote_config"] is True
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data["mcpServers"]["foo"] == {"command": "foo", "args": []}
    cmd, args = mcp_command()
    assert data["mcpServers"]["bemtevi"] == {"command": cmd, "args": list(args)}
    assert (home / ".cursor" / "skills" / "bemtevi" / "SKILL.md").exists()
    assert (home / ".cursor" / "commands" / "bemtevi.md").exists()
    st = integration_status()
    assert st["cursor_skill"] and st["cursor_config"] and st["cursor_command"]
    dry = setup_cursor(write=False)
    assert dry["wrote_config"] is False and "mcpServers.bemtevi" in dry["note"]


# ---------------------------------------------------------------------------
# voice routing to coding-agent CLIs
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

    monkeypatch.setattr("bemtevi.voice.daemon.find_agent_exe", lambda tool: ("/fake/codex", "Codex"))
    monkeypatch.setattr("bemtevi.voice.daemon.subprocess.run", fake_run)
    stub = StubDaemon()
    VoiceDaemon._send_agent(stub, "codex", "abra o bloco de notas")
    assert calls == [
        ["/fake/codex", "exec", "resume", "--last", "abra o bloco de notas"],
        ["/fake/codex", "exec", "abra o bloco de notas"],
    ]
    assert stub.statuses[-1] == ("Codex: resposta final", "ok")
    assert stub.statuses[0] == ("Enviando ao Codex…", "working")
    assert stub.errors == []


def test_voice_daemon_agent_missing_and_failure(monkeypatch):
    stub = StubDaemon()
    monkeypatch.setattr("bemtevi.voice.daemon.find_agent_exe", lambda tool: (None, "Cursor"))
    VoiceDaemon._send_agent(stub, "cursor", "oi")
    assert stub.errors and "Cursor não encontrado no PATH" in stub.errors[0]

    stub2 = StubDaemon()
    monkeypatch.setattr("bemtevi.voice.daemon.find_agent_exe", lambda tool: ("/fake/claude", "Claude Code"))
    monkeypatch.setattr(
        "bemtevi.voice.daemon.subprocess.run",
        lambda argv, **kw: subprocess.CompletedProcess(argv, 1, stdout="", stderr="not logged in\n"),
    )
    VoiceDaemon._send_agent(stub2, "claude-code", "oi")
    assert stub2.errors and "Claude Code falhou" in stub2.errors[0] and "not logged in" in stub2.errors[0]


def test_cli_accepts_new_setup_and_voice_targets():
    p = build_parser()
    for tgt, expected in (("claude-code", "claude-code"), ("claude", "claude"), ("codex", "codex"), ("cursor", "cursor")):
        assert p.parse_args(["setup", tgt]).target == expected
    assert p.parse_args(["voice", "--target", "claude-code"]).target == "claude-code"
    assert p.parse_args(["voice", "--target", "cursor"]).target == "cursor"
