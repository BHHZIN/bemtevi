from __future__ import annotations

import json
import sys
from pathlib import Path

from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.overlay import NullHUD
from bemtevi.engines import (
    EngineRun,
    HermesStreamParser,
    OpenCodeStreamParser,
    bemtevi_mode_prompt,
    build_hermes_command,
    build_opencode_command,
    opencode_engine_base,
    opencode_engine_model,
    prepare_opencode_engine,
)
from bemtevi.runtime import Runtime

# ---------------------------------------------------------------------------
# command builders
# ---------------------------------------------------------------------------

def test_build_hermes_command():
    cmd = build_hermes_command("hermes", "abre o bloco de notas", cwd=r"C:\proj")
    assert cmd[:2] == ["hermes", "chat"]
    assert "-Q" in cmd and "--format" in cmd and "stream-json" in cmd
    assert "-s" in cmd and "bemtevi" in cmd
    assert "--in" in cmd and r"C:\proj" in cmd
    assert "--resume" not in cmd
    assert cmd[-1] == "--query=abre o bloco de notas"
    # resumed session: --resume, no --in (Hermes restores the session cwd)
    cmd2 = build_hermes_command("hermes", "-oi", session_id="local-abc", cwd=r"C:\proj")
    assert "--resume" in cmd2 and "local-abc" in cmd2 and "--in" not in cmd2
    assert cmd2[-1] == "--query=-oi"
    # bemtevi mode restricts the Hermes session to the native bemtevi toolset
    cmd3 = build_hermes_command("hermes", "olá", toolsets="bemtevi")
    assert cmd3[cmd3.index("-t") + 1] == "bemtevi"


def test_bemtevi_mode_prompt_and_isolated_opencode_engine(tmp_path, monkeypatch):
    prompt = bemtevi_mode_prompt("analise a tela")
    assert "[MODO BEMTEVI ATIVADO]" in prompt
    assert "bemtevi_observe" in prompt and "bemtevi_act" in prompt
    assert "open-computer-use" in prompt and "callout" in prompt and "say" in prompt
    assert "Skydive" in prompt and "webfetch" in prompt and "cliques" in prompt
    # person-like browsing recipes: new tab -> address bar -> type -> enter, never answer searches from memory
    for frag in ("press ctrl+t", "press ctrl+l", 'type \"termo\"', "press enter", "Pesquisar"):
        assert frag in prompt, frag
    assert prompt.endswith("Pedido do usuário: analise a tela")
    assert "\n" not in prompt  # Windows OpenCode CLI truncates multi-line positional messages

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    cfg = Config()
    base = opencode_engine_base()
    assert base == tmp_path / "xdg" / "opencode" / "bemtevi-engine"
    env = prepare_opencode_engine(cfg, planner="opencode-go:deepseek-v4.1-flash")
    assert env == {"XDG_CONFIG_HOME": str(base)}
    root = base / "opencode"
    conf = json.loads((root / "opencode.json").read_text(encoding="utf-8"))
    assert conf["model"] == "opencode-go/deepseek-v4.1-flash"
    assert conf["plugin"] == ["./plugins/bemtevi"] and conf["mcp"] == {}
    # Skydive-style computer use: built-in coding/web/skill tools are denied, bemtevi_* stays allowed
    perm = conf["permission"]
    for denied in ("webfetch", "websearch", "skill", "bash", "read", "edit", "glob", "grep", "list", "task", "todowrite"):
        assert perm[denied] == "deny", denied
    assert "bemtevi_observe" not in perm and "bemtevi_act" not in perm
    plugin_root = root / "plugins" / "bemtevi"
    assert (plugin_root / "index.js").exists() and (plugin_root / "plugin.toml").exists()
    gui = (plugin_root / "gui" / "init.js").read_text(encoding="utf-8")
    assert "__BEMTEVI_CMD_JSON__" not in gui
    skill = root / "skills" / "bemtevi" / "SKILL.md"
    assert skill.exists() and "name: bemtevi" in skill.read_text(encoding="utf-8")

    # explicit popup.opencode_model wins and colon syntax is normalized to provider/model
    cfg2 = Config({"popup": {"opencode_model": "opencode-go:glm-5.3-flash"}})
    prepare_opencode_engine(cfg2, planner="ollama:qwen4")
    conf2 = json.loads((root / "opencode.json").read_text(encoding="utf-8"))
    assert conf2["model"] == "opencode-go/glm-5.3-flash"
    assert opencode_engine_model(cfg, "fake:demo") == "opencode-go/deepseek-v4.1-flash"
    assert opencode_engine_model(cfg, "opencode-go:deepseek-v4.1-flash") == "opencode-go/deepseek-v4.1-flash"


def test_build_opencode_command():
    cmd = build_opencode_command("opencode", "olá", cwd=r"C:\proj")
    # --pure skips external OpenCode plugins (broken goal plugin used to abort prompts with "Unexpected server error")
    assert cmd[:5] == ["opencode", "run", "--pure", "--format", "json"]
    assert "--continue" not in cmd and "--session" not in cmd
    assert cmd[cmd.index("--dir") + 1] == r"C:\proj"
    assert cmd[-1] == "olá"
    cmd_plugins = build_opencode_command("opencode", "olá", pure=False)
    assert cmd_plugins[:4] == ["opencode", "run", "--format", "json"]

    cmd2 = build_opencode_command("opencode", "continua", session_id="ses_123")
    assert cmd2[cmd2.index("--session") + 1] == "ses_123" and "--continue" not in cmd2

    cmd3 = build_opencode_command("opencode", "continua", continue_last=True)
    assert "--continue" in cmd3

    cmd4 = build_opencode_command("opencode", "-comeca com hifen")
    assert cmd4[-2:] == ["--", "-comeca com hifen"]


# ---------------------------------------------------------------------------
# Hermes stream-json parser
# ---------------------------------------------------------------------------

def test_hermes_parser_full_stream():
    p = HermesStreamParser()
    lines = [
        '{"type": "system", "subtype": "init", "model": "", "session_id": ""}',
        "Session: local-abc",
        '{"type": "text", "text": "Olá"}',
        '{"type": "text", "text": ", mundo!"}',
        "some plain log line",
        '{"type": "tool", "name": "bemtevi_observe", "status": "ok"}',
        '{"type": "result", "session_id": "local-xyz", "exit_code": 0, "text": "Olá, mundo!", "tokens": {"total": 10}, "duration_ms": 1234}',
        "session_id: local-xyz",
    ]
    events = []
    for ln in lines:
        events.extend(p.feed(ln))
    kinds = [e["type"] for e in events]
    assert kinds == ["text_delta", "text_delta", "tool", "result"]
    assert "".join(e["text"] for e in events if e["type"] == "text_delta") == "Olá, mundo!"
    res = next(e for e in events if e["type"] == "result")
    assert res["session_id"] == "local-xyz" and res["duration_ms"] == 1234 and res["tokens"]["total"] == 10
    assert p.session_id == "local-xyz"


def test_hermes_parser_errors_and_garbage():
    p = HermesStreamParser()
    assert p.feed("") == []
    assert p.feed("not json at all") == []
    assert p.feed("{broken json") == []
    ev = p.feed('{"type": "error", "error": {"message": "boom"}}')
    assert ev and ev[0]["type"] == "error" and "boom" in ev[0]["text"]


# ---------------------------------------------------------------------------
# OpenCode JSON parser (tolerant to schema variants)
# ---------------------------------------------------------------------------

def test_opencode_parser_handles_variants():
    p = OpenCodeStreamParser()
    events = []
    events += p.feed('{"type":"text","sessionID":"ses_1","part":{"text":"Olá"}}')
    events += p.feed('{"type":"text","sessionID":"ses_1","part":{"text":" mundo"}}')
    events += p.feed('{"type":"tool","sessionID":"ses_1","part":{"type":"tool","tool":"bemtevi_act","callID":"c1","state":{"status":"running"}}}')
    events += p.feed('{"type":"tool","sessionID":"ses_1","part":{"type":"tool","tool":"bemtevi_act","callID":"c1","state":{"status":"completed"}}}')
    events += p.feed('{"type":"message","properties":{"delta":"!"}}')
    events += p.feed("plain log line")
    events += p.feed("{not json")
    events += p.feed('{"type":"step_finish","foo":1}')
    kinds = [e["type"] for e in events]
    assert kinds == ["text_delta", "text_delta", "tool", "text_delta"]
    assert "".join(e["text"] for e in events if e["type"] == "text_delta") == "Olá mundo!"
    assert events[2] == {"type": "tool", "name": "bemtevi_act", "status": "running"}
    assert p.session_id == "ses_1"


def test_opencode_parser_error_event():
    p = OpenCodeStreamParser()
    ev = p.feed(json.dumps({"type": "error", "sessionID": "ses_9", "error": {"name": "UnknownError", "data": {"message": "Unexpected server error"}}}))
    assert ev[0]["type"] == "error" and "Unexpected server error" in ev[0]["text"]
    assert p.session_id == "ses_9"


# ---------------------------------------------------------------------------
# EngineRun end-to-end with a tiny python subprocess
# ---------------------------------------------------------------------------

def test_engine_run_streams_events_and_exit():
    script = (
        'import json,sys\n'
        'print("log line", flush=True)\n'
        'print(json.dumps({"type":"text","text":"ok"}), flush=True)\n'
        'print(json.dumps({"type":"result","session_id":"local-zzz","exit_code":0,"text":"ok","duration_ms":5,"tokens":{"total":3}}), flush=True)\n'
        'sys.exit(0)\n'
    )
    got: list[dict] = []
    run = EngineRun([sys.executable, "-c", script], HermesStreamParser(), on_event=got.append)
    run.start()
    assert run._thread is not None
    run._thread.join(timeout=15)
    kinds = [e["type"] for e in got]
    assert kinds == ["text_delta", "result", "exit"]
    assert got[-1]["code"] == 0 and got[-1]["session_id"] == "local-zzz" and got[-1]["cancelled"] is False


def test_engine_run_missing_executable_emits_error():
    got: list[dict] = []
    run = EngineRun(["definitely-not-a-real-exe-bemtevi-xyz"], OpenCodeStreamParser(), on_event=got.append)
    run.start()
    assert run._thread is not None
    run._thread.join(timeout=10)
    assert any(e["type"] == "error" for e in got)


# ---------------------------------------------------------------------------
# DiveRunner on_event callbacks (popup chat bubbles/chips)
# ---------------------------------------------------------------------------

def _rt(tmp_path, answers=None):
    cfg = Config.load()
    desk = FakeDesktop()
    hud = NullHUD(answers=answers)
    rt = Runtime(cfg, desktop=desk, hud=hud, headless=True, no_hooks=True, fake=True)
    return rt, desk, hud


def test_on_event_demo_emits_say_action_and_done(tmp_path):
    rt, desk, _hud = _rt(tmp_path)
    events: list[dict] = []
    res = rt.run_goal("demo", planner="fake:demo", interactive=False, on_event=events.append)
    assert res["status"] == "done"
    says = [e["text"] for e in events if e["type"] == "say"]
    assert says == ["Vou digitar no bloco de notas."]
    actions = [e for e in events if e["type"] == "action"]
    assert any(a["kind"] == "click" and a["ok"] and a["raw"] == "click #2" for a in actions)
    # waits are not emitted as chips
    assert all(a["kind"] != "wait" for a in actions)
    done = [e for e in events if e["type"] == "done"]
    assert len(done) == 1 and done[0]["status"] == "done" and "Texto salvo" in done[0]["summary"]
    assert events[-1]["type"] == "done"


def test_on_event_dry_run_and_denied(tmp_path):
    rt, _desk, _hud = _rt(tmp_path)
    ev: list[dict] = []
    rt.run_goal("demo", planner="fake:demo", mode="dry-run", interactive=False, on_event=ev.append)
    acts = [e for e in ev if e["type"] == "action"]
    assert acts and all(a["dry_run"] for a in acts) and all(a["ok"] for a in acts)

    ev2: list[dict] = []
    rt.run_goal("manda", planner="fake:enviar", interactive=False, on_event=ev2.append)
    denied = [e for e in ev2 if e["type"] == "action" and e["denied"]]
    assert denied and denied[0]["raw"] == "click #4"


def test_on_event_instant_command(tmp_path):
    rt, desk, _hud = _rt(tmp_path)
    ev: list[dict] = []
    res = rt.run_goal("rolar para baixo", planner="fake:demo", interactive=False, on_event=ev.append)
    assert res["status"] == "done"
    acts = [e for e in ev if e["type"] == "action"]
    assert acts and acts[0]["kind"] == "scroll" and acts[0]["raw"] == "scroll 640 360 0 3"
    assert ev[-1]["type"] == "done"


def test_on_event_callback_errors_do_not_break_the_loop(tmp_path):
    rt, desk, _hud = _rt(tmp_path)

    def boom(_ev):
        raise RuntimeError("ui bug")

    res = rt.run_goal("demo", planner="fake:demo", interactive=False, on_event=boom)
    assert res["status"] == "done" and desk.text == "olá do bemtevi"


def test_on_event_provider_error(tmp_path):
    rt, _desk, _hud = _rt(tmp_path)
    ev: list[dict] = []
    # fake:password still succeeds at provider level; an unknown provider spec fails before running
    res = rt.run_goal("x não é instantâneo", planner="opencode-go:inexistente", interactive=False, on_event=ev.append)
    assert res["status"] == "failed"


# ---------------------------------------------------------------------------
# integrations: OpenCode /bemtevi command + Hermes /bemtevi-popup plugin
# ---------------------------------------------------------------------------

def test_setup_opencode_writes_bemtevi_command(tmp_path, monkeypatch):
    from bemtevi.integrations import integration_status, opencode_command_text, setup_opencode

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    # Native mode (default): no "/" chat commands; button via GUI plugin (composer pill + palette).
    res = setup_opencode(write=False)
    assert res["native"] is True and (Path(res["plugin"]) / "gui" / "init.js").exists()
    assert not (tmp_path / "xdg" / "opencode" / "commands" / "bemtevi.md").exists()
    assert not (tmp_path / "xdg" / "opencode" / "command" / "bemtevi.md").exists()
    assert integration_status()["opencode_command"] is False
    # Legacy MCP mode still ships the markdown slash commands.
    legacy = setup_opencode(write=False, mcp=True)
    cmd_new = tmp_path / "xdg" / "opencode" / "commands" / "bemtevi.md"
    cmd_legacy = tmp_path / "xdg" / "opencode" / "command" / "bemtevi.md"
    assert cmd_new.exists() and cmd_legacy.exists()
    text = cmd_new.read_text(encoding="utf-8")
    assert text == opencode_command_text() == cmd_legacy.read_text(encoding="utf-8")
    assert "$ARGUMENTS" in text and "MODO BEMTEVI" in text and "callout #N" in text
    assert "!`" not in text and "popup --show --quiet" not in text
    assert legacy["command"].endswith("bemtevi.md")
    guide = cmd_new.with_name("bemtevi-guia.md")
    gtext = guide.read_text(encoding="utf-8")
    assert guide.exists() and "MODO GUIA" in gtext and 'mode="guide"' in gtext
    assert integration_status()["opencode_command"] is True


def test_setup_opencode_project_command(tmp_path, monkeypatch):
    from bemtevi.integrations import setup_opencode

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    proj = tmp_path / "proj"
    # Native: project plugin (with GUI button), no slash command files.
    setup_opencode(write=False, project_dir=str(proj))
    assert (proj / ".opencode" / "plugins" / "bemtevi" / "plugin.toml").exists()
    assert not (proj / ".opencode" / "commands" / "bemtevi.md").exists()
    # Legacy MCP keeps commands in both directories.
    res = setup_opencode(write=False, project_dir=str(proj), mcp=True)
    assert (proj / ".opencode" / "commands" / "bemtevi.md").exists()
    assert (proj / ".opencode" / "command" / "bemtevi.md").exists()
    assert ".opencode" in res["command"]


def test_setup_hermes_installs_popup_plugin(tmp_path, monkeypatch):
    import ast

    from bemtevi.integrations import integration_status, setup_hermes

    hh = tmp_path / "hermes_home"
    monkeypatch.setenv("HERMES_HOME", str(hh))
    res = setup_hermes(write=False)
    pdir = hh / "plugins" / "bemtevi"
    assert (pdir / "plugin.yaml").exists() and (pdir / "__init__.py").exists()
    assert res["plugin"] == str(pdir) and res["native"] is True
    src = (pdir / "__init__.py").read_text(encoding="utf-8")
    ast.parse(src)
    assert "register_command" not in src and "bemtevi-popup" not in src
    assert "@plugin.tool" in src and "bemtevi_observe" in src and "bemtevi_act" in src
    assert (pdir / "bridge.py").is_file()
    assert "name: bemtevi" in (pdir / "plugin.yaml").read_text(encoding="utf-8")
    assert (pdir / "desktop" / "plugin.js").exists() and (pdir / "dashboard" / "plugin_api.py").exists()
    st = integration_status()
    assert st["hermes_plugin"] is True and st["hermes_native"] is True
    # legacy MCP mode still ships the tiny /bemtevi-popup plugin
    legacy = setup_hermes(write=False, mcp=True)
    ldir = hh / "plugins" / "bemtevi-popup"
    assert (ldir / "plugin.yaml").exists() and legacy["plugin"] == str(ldir)
    assert "name: bemtevi-popup" in (ldir / "plugin.yaml").read_text(encoding="utf-8")


def test_popup_control_without_running_instance(tmp_path):
    from bemtevi.popup import popup_control

    ok, reply = popup_control("status", timeout=0.5)
    assert ok is False and "não está rodando" in reply


def test_skydive_style_recipes_in_tool_descriptions_and_skill():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    js = (root / "src" / "bemtevi" / "resources" / "plugins" / "opencode" / "bemtevi" / "index.js").read_text(encoding="utf-8")
    assert "press ctrl+t" in js and "press ctrl+l" in js and "Inspect the result" in js
    assert js.count("mcp.ensure().catch") == 2  # pre-warmed in V2 setup and V1 server
    hm = (root / "src" / "bemtevi" / "resources" / "plugins" / "hermes" / "bemtevi" / "__init__.py").read_text(encoding="utf-8")
    assert "press ctrl+t" in hm and "press ctrl+l" in hm
    skill = (root / "skills" / "bemtevi" / "SKILL.md").read_text(encoding="utf-8")
    assert "Search the web" in skill and "press ctrl+t" in skill and "press ctrl+l" in skill
    assert "not `webfetch`" in skill
