import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from PIL import Image

from bemtevi import cli, integrations, mcp_clients
from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.types import Mode
from bemtevi.engines import EngineRun
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime


@pytest.mark.parametrize("mode", [Mode.REVIEW, Mode.GUIDE, Mode.DRY_RUN])
def test_signed_in_clients_cannot_raise_permissions_or_start_a_second_model(mode):
    desktop = FakeDesktop()
    rt = Runtime(Config(), desktop=desktop, fake=True, headless=True, no_hooks=True)
    server = build_server(rt, client_mode=mode)

    async def flow():
        assert {t.name for t in await server.list_tools()} == set(mcp_clients.TOOLS)
        out = await server.call_tool("bemtevi_act", {
            "commands": "click #4", "mode": "auto", "include_image": False,
        })
        assert ("dry-run" if mode == Mode.DRY_RUN else "DENIED") in out.content[0].text
        assert not any(c[0] == "sent" for c in desktop.calls)

    asyncio.run(flow())


def test_bound_session_only_advertises_relevant_desktop_commands():
    desktop = FakeDesktop()
    desktop.isolated = True
    desktop.transport = "messages"
    desktop.input_in_scope = Mock(return_value=False)
    desktop.close = Mock()
    rt = Runtime(Config(), desktop=desktop, fake=True, headless=True, no_hooks=True)
    try:
        srv = build_server(rt, client_mode=Mode.REVIEW)
        tools = {t.name: t.description for t in asyncio.run(srv.list_tools())}
        assert set(tools) == set(mcp_clients.TOOLS)
        assert "grid CELL" in tools["bemtevi_act"] and "seek_color" in tools["bemtevi_act"]
        assert 'open "notepad"' not in tools["bemtevi_act"]
        assert "rebind=true" not in tools["bemtevi_observe"]
    finally:
        rt.stop()


def test_codex_and_claude_mcp_commands_only_connect_bemtevi():
    server = mcp_clients.desktop_command(Mode.REVIEW, fake=True)
    assert server[1:6] == ["-m", "bemtevi", "mcp", "--client-mode", "review"]
    assert "--fake" in server
    codex = mcp_clients.codex_command("codex", "gpt-6.1-terra", server)
    assert codex[-1] == "-" and "--ephemeral" in codex and "read-only" in codex and "--ignore-user-config" in codex
    settings = dict(codex[i+1].split("=", 1) for i, arg in enumerate(codex) if arg == "-c")
    assert json.loads(settings["mcp_servers.bemtevi.args"]) == server[1:]
    assert set(json.loads(settings["mcp_servers.bemtevi.enabled_tools"])) == set(mcp_clients.TOOLS)
    assert "BEMTEVI_HOME" in json.loads(settings["mcp_servers.bemtevi.env_vars"])
    assert not any("API_KEY" in opt or "bypass" in opt for opt in codex)
    claude = mcp_clients.claude_command("claude", "sonnet", server)
    assert "--strict-mcp-config" in claude and "--no-session-persistence" in claude
    cfg = json.loads(claude[claude.index("--mcp-config") + 1])
    assert cfg["mcpServers"] == {"bemtevi": {"command": server[0], "args": server[1:]}}
    assert claude[claude.index("--tools") + 1] == ""
    assert "--continue" not in claude


def test_client_runner_uses_stdin_and_does_not_forward_api_keys(monkeypatch, tmp_path):
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "CODEX_API_KEY", "OPENCODE_API_KEY"):
        monkeypatch.setenv(key, "not-for-clients")
    script = """import os, sys, json
assert not any(os.environ.get(k) for k in ('OPENAI_API_KEY','ANTHROPIC_API_KEY','CODEX_API_KEY','OPENCODE_API_KEY'))
assert 'my task' not in sys.argv and sys.stdin.read()=='my task'
print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'done'}}))
"""
    seen = []
    run = EngineRun([sys.executable, "-c", script], mcp_clients.CodexStreamParser(),
                    prompt_stdin="my task", on_event=seen.append)
    run.start()
    assert run.wait(10)
    assert seen[0] == {"type": "text_delta", "text": "done"}
    assert seen[-1]["code"] == 0 and not seen[-1]["tail"]


def test_codex_parser_does_not_echo_tool_payloads():
    p = mcp_clients.CodexStreamParser()
    item = {"type": "mcp_tool_call", "server": "bemtevi", "tool": "bemtevi_act",
            "arguments": {"commands": "private input"}, "result": {"content": ["private screenshot"]}}
    started = p.feed(json.dumps({"type": "item.started", "item": {**item, "status": "in_progress"}}))
    assert started == [{"type": "tool", "name": "bemtevi_act", "status": "in_progress"}]
    error = p.feed(json.dumps({"type": "item.completed", "item": {**item, "error": {"message": "private"}}}))
    assert error[0]["type"] == "error" and "private" not in str(error)
    assert not p.feed("not json")


def test_setup_mcp_json_has_no_credentials_or_global_writes(monkeypatch, capsys):
    monkeypatch.setattr(integrations, "mcp_command", lambda: ("app", ["mcp"]))
    monkeypatch.setenv("OPENAI_API_KEY", "private")
    assert cli.main(["setup", "mcp"]) == 0
    assert json.loads(capsys.readouterr().out) == {"mcpServers": {"bemtevi": {
        "command": "app", "args": ["mcp"],
    }}}


def test_run_uses_the_configured_mcp_client_instead_of_dive(monkeypatch):
    cfg = Config({"popup": {"engine": "codex", "codex_model": "gpt-6.1-terra"}})
    cfg.save()
    runner = Mock(return_value=0)
    monkeypatch.setattr(cli, "_run_mcp_client", runner)
    assert cli.main(["run", "desenhe"]) == 0
    assert runner.call_args.args[2:] == ("codex:gpt-6.1-terra", "desenhe")
    assert cli.main(["run", "--model", "claude-code:opus", "compare"]) == 0
    assert runner.call_args.args[2:] == ("claude-code:opus", "compare")


def test_mcp_cli_needs_consent_before_invoking_client(monkeypatch):
    monkeypatch.setattr("bemtevi.engines.find_exe", lambda _: "codex")
    run = Mock(side_effect=AssertionError("should not launch"))
    monkeypatch.setattr("bemtevi.engines.EngineRun", run)
    assert cli.main(["run", "--model", "codex:gpt-6.1-terra", "teste"]) == 2
    run.assert_not_called()


@pytest.mark.parametrize(("client", "status", "code", "expected"), [
    ("codex", b"", 0, True), ("codex", b"", 1, False), ("claude-code", b'{"loggedIn":true}', 0, True),
    ("claude-code", b'{"loggedIn":false}', 0, False),
])
def test_check_login_uses_cli_account_only(monkeypatch, client, status, code, expected):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-only")
    monkeypatch.setenv("OPENAI_API_KEY", "fake-only")
    monkeypatch.setattr("bemtevi.engines.find_exe", lambda exe: exe)
    run = Mock(return_value=Mock(returncode=code, stdout=status))
    monkeypatch.setattr(mcp_clients.subprocess, "run", run)
    assert mcp_clients.signed_in(client) is expected
    env = run.call_args.kwargs["env"]
    assert not {"ANTHROPIC_API_KEY", "OPENAI_API_KEY"} & env.keys()
    assert "status" in run.call_args.args[0]


def test_cli_choose_client_and_switch_back_to_dive(monkeypatch):
    monkeypatch.setattr("bemtevi.brain.providers.registry.list_all_models", lambda *a, **kw: {})
    assert cli.main(["choose", "planner", "--set", "codex:gpt-6.1-terra"]) == 0
    assert Config.load().get("popup.engine") == "codex"
    assert cli.main(["choose", "planner", "--set", "claude:claude-sonnet-5-6"]) == 0
    cfg = Config.load()
    assert cfg.get("popup.engine") == "dive"
    assert cfg.role("planner") == "anthropic:claude-sonnet-5-6"


def test_drawing_harness_replays_only_model_actions(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "evals"))
    from draw_mcp import replay, server

    async def flow():
        srv = server(tmp_path)
        assert {t.name for t in await srv.list_tools()} == set(mcp_clients.TOOLS)
        await srv.call_tool("bemtevi_act", {"commands": "click #2\ndrag 20 100 85 100\nclick 120 110"})
        image = Image.open(tmp_path / "drawing.png")
        assert image.getpixel((40, 40)) == (240, 139, 50)
        assert image.getpixel((40, 100)) == (255, 255, 255)
        assert replay(tmp_path)["actions"] == {"drag": 1, "tool": 1, "dot": 1}

    asyncio.run(flow())
