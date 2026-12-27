from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest

from bemtevi.brain.decider import ChatDecider, LocalDecider, _parse_json_obj, make_decider
from bemtevi.config import Config, cache_dir, config_dir, dumps_toml, runs_dir, split_spec
from bemtevi.core.consent import ensure_consent, load_consents, provider_host, revoke_consents
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.journal import format_replay, new_run, summarize_events
from bemtevi.core.types import ElementInfo, Observation
from bemtevi.voice.stt import parse_stt_role

# ---------------------------------------------------------------------------
# config / toml
# ---------------------------------------------------------------------------

def test_config_roundtrip_and_defaults():
    cfg = Config.load()
    assert cfg.role("planner") == "opencode-go:deepseek-v4.1-flash"
    assert cfg.role("decider") == "local"
    assert cfg.get("safety.mode") == "review"
    assert cfg.get("nao.existe", "fallback") == "fallback"
    cfg.set("roles.planner", "ollama:qwen4")
    cfg.set("voice.speak_replies", True)
    cfg.set("safety.custom", ["a", "b"])
    p = cfg.save()
    again = Config.load()
    assert again.role("planner") == "ollama:qwen4"
    assert again.get("voice.speak_replies") is True
    assert again.get("safety.custom") == ["a", "b"]
    assert again.get("safety.risky_keys") == cfg.get("safety.risky_keys")  # defaults merged back
    assert p == config_dir() / "config.toml"


def test_dumps_toml_quotes_and_nesting():
    out = dumps_toml({"a": {"b": "x \"y\"", "n": 3, "f": True, "l": ["p", "q"]}, "z": {}})
    assert 'b = "x \\"y\\""' in out and "n = 3" in out and "f = true" in out
    assert 'l = ["p", "q"]' in out
    import tomllib

    parsed = tomllib.loads(out)
    assert parsed["a"]["b"] == 'x "y"' and parsed["a"]["l"] == ["p", "q"] and parsed["z"] == {}


def test_split_spec_and_paths():
    assert split_spec("go:hy4-flash") == ("opencode-go", "hy4-flash")
    assert split_spec("ollama:qwen4:35b") == ("ollama", "qwen4:35b")
    assert config_dir().exists() and cache_dir().exists() and runs_dir().exists()


def test_env_file_loading(tmp_path, monkeypatch):
    from bemtevi.config import load_env_file

    p = tmp_path / ".env"
    p.write_text('FOO_BEMTEVI="bar"\n# comment\nBAZ_BEMTEVI=qux\n', encoding="utf-8")
    load_env_file(p)
    assert os.environ.get("FOO_BEMTEVI") == "bar" and os.environ.get("BAZ_BEMTEVI") == "qux"
    monkeypatch.delenv("FOO_BEMTEVI", raising=False)
    monkeypatch.delenv("BAZ_BEMTEVI", raising=False)


# ---------------------------------------------------------------------------
# consent
# ---------------------------------------------------------------------------

def test_consent_flow():
    cfg = Config.load()
    assert ensure_consent("fake:demo", config=cfg, interactive=False) is True
    assert ensure_consent("opencode-go:deepseek-v4.1-flash", config=cfg, interactive=False) is False
    assert load_consents()["accepted"] == []
    assert ensure_consent("opencode-go:deepseek-v4.1-flash", config=cfg, assume_yes=True) is True
    key = "opencode-go@opencode.ai"
    assert key in load_consents()["accepted"]
    assert ensure_consent("opencode-go:deepseek-v4.1-flash", config=cfg, interactive=False) is True
    revoke_consents()
    assert load_consents()["accepted"] == []
    assert provider_host("ollama:qwen4", cfg) == "127.0.0.1:11434"
    assert provider_host("fake:demo", cfg).startswith("offline")


# ---------------------------------------------------------------------------
# journal
# ---------------------------------------------------------------------------

def test_journal_run_and_summary():
    j = new_run(runs_dir(), "meu teste incrível", {"goal": "g", "planner": "x:y", "mode": "review"})
    j.add("observation", turn=0, capture_ms=40, uia_ms=60, foreground="notepad.exe", elements=5)
    j.add("planner_turn", turn=1, ttft_ms=300, total_ms=900, first_action_ms=350, lines=3, usage={"prompt_tokens": 10})
    j.add("command", turn=1, raw="click #3", kind="click", decision={"verdict": "allow"}, action={"ok": True, "ms": 120, "denied": False, "dry_run": False})
    j.add("command", turn=1, raw="click #4", kind="click", decision={"verdict": "confirm"}, action={"ok": False, "ms": 0, "denied": True, "detail": "negado"})
    j.finish("done", summary="feito", duration_ms=1234)

    from bemtevi.core.journal import load_events

    events = load_events(j.run_dir)
    assert len(events) == 6
    s = summarize_events(events)
    assert s["status"] == "done" and s["turns"] == 1 and s["commands"] == 2
    assert s["commands_ok"] == 1 and s["denied"] == 1 and s["confirmations"] == 1
    assert s["planner_first_action_ms"]["p50"] == 350
    assert s["capture_ms"]["p50"] == 40 and s["uia_ms"]["p50"] == 60 and s["app_ms"]["p50"] == 60
    text = format_replay(events)
    assert "RUN meu teste incrível" in text and "END status=done" in text and "metrics:" in text
    meta = json.loads((j.run_dir / "run.json").read_text(encoding="utf-8"))
    assert meta["status"] == "done" and meta["duration_ms"] == 1234


# ---------------------------------------------------------------------------
# observation mapping
# ---------------------------------------------------------------------------

def test_observation_coordinate_mapping_and_element_at():
    obs = Observation(
        created_at=0,
        monitor=(0, 0, 1920, 1080),
        capture=(100, 50, 1920, 1080),
        image_size=(1280, 720),
        elements=[
            ElementInfo(1, "WindowControl", "Janela", (0, 0, 1920, 1080)),
            ElementInfo(2, "ButtonControl", "Salvar", (1000, 700, 1100, 760)),
        ],
    )
    assert obs.scale == pytest.approx(1.5)
    sx, sy = obs.map_to_screen(100, 50)
    assert abs(sx - 250) <= 1 and abs(sy - 125) <= 1
    ix, iy = obs.map_to_image(sx, sy)
    assert abs(ix - 100) <= 1 and abs(iy - 50) <= 1
    # maps back inside the button (screen 1050, 730 → image (633, 453))
    assert obs.element_at(633, 453).id == 2
    assert obs.element_at(10, 10).id == 1
    assert obs.element(2).center == (1050, 730)
    assert obs.element(99) is None
    txt = obs.text_summary()
    assert "image: 1280x720px" in txt and "#2 Button 'Salvar'" in txt and "1 image px = 1.500" in txt


def test_observation_private_note_shows_up():
    desk = FakeDesktop()
    obs = desk.observe(private=True)
    assert obs.private and "private mode" in obs.text_summary()


# ---------------------------------------------------------------------------
# decider
# ---------------------------------------------------------------------------

def test_decider_helpers():
    assert isinstance(make_decider("local", Config()), LocalDecider)
    assert isinstance(make_decider("garbage-no-colon", Config()), LocalDecider)
    c = make_decider("chat:fake:demo", Config())
    assert isinstance(c, ChatDecider)
    c2 = make_decider("structured:opencode-go:hy4-flash", Config())
    assert isinstance(c2, ChatDecider) and c2.spec == "opencode-go:hy4-flash"
    assert _parse_json_obj('bla {"answer":"no","reason":"x"} bla') == {"answer": "no", "reason": "x"}
    assert _parse_json_obj("sem json") == {}
    assert LocalDecider().is_for_me("oi") is True and LocalDecider().verify_done("g", "s")[0] is True


def test_chat_decider_uses_provider(monkeypatch):
    from bemtevi.brain import decider as decider_mod

    class P:
        replies = ['{"answer":"no","reason":"não é pra você"}', '{"answer":"yes","reason":"ok"}']

        def chat(self, messages, **kw):
            return self.replies.pop(0)

    monkeypatch.setattr(decider_mod, "create_provider", lambda spec, cfg, session_id=None: P())
    d = ChatDecider("fake:demo", Config())
    assert d.is_for_me("texto irrelevante") is False
    assert d.verify_done("g", "s")[0] is True


# ---------------------------------------------------------------------------
# STT role parsing
# ---------------------------------------------------------------------------

def test_parse_stt_role():
    assert parse_stt_role("local:faster-whisper:small") == ("local", "small")
    assert parse_stt_role("local:base") == ("local", "base")
    assert parse_stt_role("groq:whisper-large-v3-turbo") == ("groq", "whisper-large-v3-turbo")
    assert parse_stt_role("openai:gpt-4o-mini-transcribe") == ("openai", "gpt-4o-mini-transcribe")
    assert parse_stt_role("off") == ("off", "")
    assert parse_stt_role("") == ("local", "small")


# ---------------------------------------------------------------------------
# integrations
# ---------------------------------------------------------------------------

def test_setup_hermes_native_plugin_and_legacy_mcp(tmp_path, monkeypatch):
    import yaml

    from bemtevi.integrations import integration_status, setup_hermes

    hh = tmp_path / "hermes_home"
    monkeypatch.setenv("HERMES_HOME", str(hh))
    res = setup_hermes(write=False)
    assert Path(res["skill"]).exists() and "name: bemtevi" in Path(res["skill"]).read_text(encoding="utf-8")
    assert res["native"] is True and Path(res["plugin"]) == hh / "plugins" / "bemtevi"
    assert (hh / "plugins" / "bemtevi" / "plugin.yaml").exists()
    assert (hh / "plugins" / "bemtevi" / "__init__.py").exists()
    assert res.get("desktop") and any(Path(p).name == "plugin.js" for p in res["desktop"])
    assert (hh / "desktop-plugins" / "bemtevi" / "plugin.js").exists()
    assert not (hh / "config.yaml").exists()
    res = setup_hermes(write=True)
    assert res["native"] is True and res["wrote_config"] is False
    assert "mcp" in res["note"].lower()
    st = integration_status()
    assert st["hermes_skill"] and st["hermes_native"]
    # legacy MCP mode stays available via mcp=True
    res_mcp = setup_hermes(write=True, mcp=True)
    assert res_mcp["wrote_config"] is True and "mcp_servers:" in res_mcp["snippet"]
    parsed = yaml.safe_load((hh / "config.yaml").read_text(encoding="utf-8"))
    assert parsed["mcp_servers"]["bemtevi"]["args"][-1] == "mcp"
    assert (hh / "plugins" / "bemtevi-popup" / "__init__.py").exists()
    assert integration_status()["hermes_config"] is True


def test_setup_hermes_native_migrates_old_mcp_entry(tmp_path, monkeypatch):
    import yaml

    from bemtevi.integrations import setup_hermes

    hh = tmp_path / "hh"
    hh.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(hh))
    original = (
        'model: foo\nmcp_servers:\n  other:\n    command: x\n  bemtevi:\n    command: "C:\\x\\bemtevi.exe"\n'
        '    args: ["mcp"]\ntoolsets: [web]\n'
    )
    (hh / "config.yaml").write_text(original, encoding="utf-8")
    (hh / "plugins" / "bemtevi-popup").mkdir(parents=True)
    (hh / "plugins" / "bemtevi-popup" / "__init__.py").write_text("x", encoding="utf-8")
    res = setup_hermes(write=True)
    assert res["native"] is True and res["wrote_config"] is True
    parsed = yaml.safe_load((hh / "config.yaml").read_text(encoding="utf-8"))
    assert parsed["model"] == "foo" and parsed["toolsets"] == ["web"]
    assert set(parsed["mcp_servers"].keys()) == {"other"}
    assert (hh / "config.yaml.bak").read_text(encoding="utf-8") == original
    assert not (hh / "plugins" / "bemtevi-popup").exists()
    assert setup_hermes(write=True)["wrote_config"] is False
    # when bemtevi was the only MCP server, the empty mcp_servers block is dropped too
    (hh / "config.yaml").write_text(
        'mcp_servers:\n  bemtevi:\n    command: x\n    args: ["mcp"]\ntoolsets: [web]\n', encoding="utf-8"
    )
    res3 = setup_hermes(write=True)
    assert res3["wrote_config"] is True
    parsed3 = yaml.safe_load((hh / "config.yaml").read_text(encoding="utf-8"))
    assert "mcp_servers" not in parsed3 and parsed3["toolsets"] == ["web"]


def test_setup_hermes_native_migrates_stale_popup_enabled_entry(tmp_path, monkeypatch):
    import yaml

    from bemtevi.integrations import _drop_hermes_enabled_plugin, setup_hermes

    hh = tmp_path / "hh"
    hh.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(hh))
    original = (
        "platform_toolsets:\n  cli:\n    - bemtevi\n    - bemtevi-popup\n"
        "plugins:\n  enabled:\n    - bemtevi\n    - bemtevi-popup\n    - disk-cleanup\n"
        "  disabled: []\nother:\n  enabled:\n    - bemtevi-popup\n"
    )
    cleaned, removed = _drop_hermes_enabled_plugin(original, "bemtevi-popup")
    assert removed is True
    parsed_clean = yaml.safe_load(cleaned)
    assert parsed_clean["plugins"]["enabled"] == ["bemtevi", "disk-cleanup"]
    assert parsed_clean["platform_toolsets"]["cli"] == ["bemtevi", "bemtevi-popup"]
    assert parsed_clean["other"]["enabled"] == ["bemtevi-popup"]
    assert _drop_hermes_enabled_plugin(cleaned, "bemtevi-popup") == (cleaned, False)

    (hh / "config.yaml").write_text(original, encoding="utf-8")
    res = setup_hermes(write=True)
    assert res["wrote_config"] is True and "bemtevi-popup" in res["note"]
    parsed = yaml.safe_load((hh / "config.yaml").read_text(encoding="utf-8"))
    assert parsed["plugins"]["enabled"] == ["bemtevi", "disk-cleanup"]
    assert parsed["other"]["enabled"] == ["bemtevi-popup"]
    assert (hh / "config.yaml.bak").read_text(encoding="utf-8") == original


def test_setup_hermes_legacy_mcp_inserts_into_existing_mcp_servers(tmp_path, monkeypatch):
    import yaml

    from bemtevi.integrations import setup_hermes

    hh = tmp_path / "hermes_home"
    hh.mkdir()
    original = 'model: foo\nmcp_servers:\n  other:\n    command: x\n    args: ["a"]\ntoolsets: [web]\n'
    (hh / "config.yaml").write_text(original, encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(hh))
    res = setup_hermes(write=True, mcp=True)
    assert res["wrote_config"] is True and "adicionada" in res["note"]
    parsed = yaml.safe_load((hh / "config.yaml").read_text(encoding="utf-8"))
    assert set(parsed["mcp_servers"].keys()) == {"other", "bemtevi"}
    assert parsed["toolsets"] == ["web"] and parsed["model"] == "foo"
    assert parsed["mcp_servers"]["other"] == {"command": "x", "args": ["a"]}
    assert parsed["mcp_servers"]["bemtevi"]["args"][-1] == "mcp"
    assert (hh / "config.yaml.bak").read_text(encoding="utf-8") == original
    res2 = setup_hermes(write=True, mcp=True)
    assert res2["wrote_config"] is False
    assert (hh / "config.yaml").read_text(encoding="utf-8").count("bemtevi:") == 1


def test_hermes_inline_mcp_servers_is_left_alone(tmp_path, monkeypatch):
    from bemtevi.integrations import setup_hermes

    hh = tmp_path / "hermes_home"
    hh.mkdir()
    original = "mcp_servers: {other: {command: x}}\n"
    (hh / "config.yaml").write_text(original, encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(hh))
    res = setup_hermes(write=True, mcp=True)
    assert res["wrote_config"] is False and "manual" in res["note"].lower()
    assert (hh / "config.yaml").read_text(encoding="utf-8") == original
    # native mode leaves inline mcp_servers untouched too (no bemtevi line to migrate)
    res_native = setup_hermes(write=True)
    assert res_native["native"] is True and res_native["wrote_config"] is False
    assert (hh / "config.yaml").read_text(encoding="utf-8") == original


def test_native_plugin_packages_are_bundled_and_valid(tmp_path):
    import importlib.util

    from bemtevi.integrations import native_plugin_source

    hsrc = native_plugin_source("hermes")
    assert (hsrc / "plugin.yaml").exists() and (hsrc / "__init__.py").exists()
    assert "name: bemtevi" in (hsrc / "plugin.yaml").read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("bemtevi_native_plugin_unit", hsrc / "__init__.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class Ctx:
        def __init__(self):
            self.tools, self.commands, self.hooks = [], [], []

        def register_tool(self, **kw):
            self.tools.append((kw["name"], kw["toolset"], kw["schema"], kw["handler"]))

        def register_command(self, name, handler, **kw):
            self.commands.append(name)

        def register_hook(self, name, callback, **kw):
            self.hooks.append(name)

    ctx = Ctx()
    mod.register(ctx)
    names = [t[0] for t in ctx.tools]
    for required in ("bemtevi_observe", "bemtevi_act", "bemtevi_run_task", "bemtevi_task_status",
                     "bemtevi_stop", "bemtevi_set_mode", "bemtevi_models", "bemtevi_confirm", "bemtevi_popup"):
        assert required in names
    assert all(t[1] == "bemtevi" for t in ctx.tools)
    obs_schema = next(t[2] for t in ctx.tools if t[0] == "bemtevi_observe")
    assert obs_schema["parameters"]["type"] == "object" and "include_image" in obs_schema["parameters"]["properties"]
    assert ctx.commands == []  # no slash commands: the button (desktop plugin) opens bemtevi
    hsrc_root = native_plugin_source("hermes")
    assert (hsrc_root / "desktop" / "plugin.js").exists()
    assert (hsrc_root / "dashboard" / "manifest.json").exists() and (hsrc_root / "dashboard" / "plugin_api.py").exists()
    assert "bemtevi" in (hsrc_root / "desktop" / "plugin.js").read_text(encoding="utf-8")

    osrc = native_plugin_source("opencode")
    index = (osrc / "index.js").read_text(encoding="utf-8")
    assert (osrc / "package.json").exists() and (osrc / "mcp-client.js").exists()
    assert 'id: "bemtevi"' in index and "async setup(ctx)" in index and "async server(" in index
    for name in ("bemtevi_observe", "bemtevi_act", "bemtevi_run_task", "bemtevi_popup"):
        assert name in index
    pkg = json.loads((osrc / "package.json").read_text(encoding="utf-8"))
    assert "exports" not in pkg  # root layout: index.js server + root plugin.toml GUI
    assert (osrc / "plugin.toml").exists() and (osrc / "gui" / "init.js").exists()
    assert 'entry = "gui/init.js"' in (osrc / "plugin.toml").read_text(encoding="utf-8")
    gui = (osrc / "gui" / "init.js").read_text(encoding="utf-8")
    assert "AddComposerPill" in gui and "opencode" in gui and "--cwd" in gui


def test_setup_opencode_native_and_legacy_mcp(tmp_path, monkeypatch):
    from bemtevi.integrations import setup_opencode

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    base = tmp_path / "xdg" / "opencode"
    res = setup_opencode(write=True)
    assert res["native"] is True and Path(res["skill"]).exists()
    pdir = Path(res["plugin"])
    assert pdir == base / "plugins" / "bemtevi"
    assert (pdir / "index.js").exists() and (pdir / "package.json").exists() and (pdir / "mcp-client.js").exists()
    assert not (base / "opencode.json").exists() and res["wrote_config"] is False
    assert "mcp" in res["note"].lower()
    gui_init = (pdir / "gui" / "init.js").read_text(encoding="utf-8")
    assert "__BEMTEVI_CMD_JSON__" not in gui_init and '"program"' in gui_init
    cmds = base / "commands"
    assert not (cmds / "bemtevi.md").exists() and not (cmds / "bemtevi-guia.md").exists()
    # legacy slash commands installed earlier are removed by a native --write run
    cmds.mkdir(parents=True, exist_ok=True)
    (cmds / "bemtevi.md").write_text("old", encoding="utf-8")
    setup_opencode(write=True)
    assert not (cmds / "bemtevi.md").exists()
    # project scope: .opencode/plugins/bemtevi
    proj = tmp_path / "proj"
    res_p = setup_opencode(write=True, project_dir=str(proj))
    assert Path(res_p["plugin"]) == proj / ".opencode" / "plugins" / "bemtevi"
    assert (proj / ".opencode" / "plugins" / "bemtevi" / "index.js").exists()
    assert (proj / ".opencode" / "skills" / "bemtevi" / "SKILL.md").exists()
    # legacy MCP mode
    res_m = setup_opencode(write=True, mcp=True)
    cfg_path = Path(res_m["config"])
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert data["mcp"]["servers"]["bemtevi"]["type"] == "local"
    assert data["mcp"]["servers"]["bemtevi"]["command"][-1] == "mcp"
    data["model"] = "opencode-go/deepseek-v4.1-flash"
    cfg_path.write_text(json.dumps(data), encoding="utf-8")
    setup_opencode(write=True, mcp=True)
    data2 = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert data2["model"] == "opencode-go/deepseek-v4.1-flash" and "bemtevi" in data2["mcp"]["servers"]
    proj2 = tmp_path / "proj2"
    setup_opencode(write=True, project_dir=str(proj2), mcp=True)
    assert json.loads((proj2 / "opencode.json").read_text(encoding="utf-8"))["mcp"]["servers"]["bemtevi"]


def test_setup_opencode_jsonc_flat_with_comments(tmp_path, monkeypatch):
    """Mirrors the real OpenCode 1.19.x global config: JSONC with comments and flat mcp.<name> entries."""
    from bemtevi.integrations import parse_jsonc, setup_opencode

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    base = tmp_path / "xdg" / "opencode"
    base.mkdir(parents=True)
    original = (
        "{\n"
        "  // meu comentário importante\n"
        '  "model": "opencode-go/deepseek-v4.1-flash",\n'
        '  "mcp": {\n'
        '    "duckduckgo": {\n'
        '      "type": "local",\n'
        '      "command": ["npx", "-y", "duckduckgo-mcp"],\n'
        '      "enabled": true\n'
        "    }\n"
        "  },\n"
        '  "experimental": { "mcp_apps": true }\n'
        "}\n"
    )
    cfg = base / "opencode.jsonc"
    cfg.write_text(original, encoding="utf-8")
    res = setup_opencode(write=True, mcp=True)
    assert res["wrote_config"] is True and res["config"].endswith("opencode.jsonc")
    new_text = cfg.read_text(encoding="utf-8")
    assert "// meu comentário importante" in new_text  # comments preserved
    data = parse_jsonc(new_text)
    assert data["model"] == "opencode-go/deepseek-v4.1-flash"
    assert data["experimental"] == {"mcp_apps": True}
    assert set(data["mcp"].keys()) == {"duckduckgo", "bemtevi"}
    assert data["mcp"]["bemtevi"]["type"] == "local" and data["mcp"]["bemtevi"]["enabled"] is True
    assert data["mcp"]["bemtevi"]["command"][-1] == "mcp"
    assert data["mcp"]["duckduckgo"]["command"][0] == "npx"
    res2 = setup_opencode(write=True, mcp=True)
    assert res2["wrote_config"] is False
    # A source checkout may also contain the literal "bemtevi" in python -m bemtevi.
    assert cfg.read_text(encoding="utf-8") == new_text
    assert new_text.count('"bemtevi":') == 1


def test_setup_opencode_native_removes_legacy_mcp_and_keeps_comments(tmp_path, monkeypatch):
    from bemtevi.integrations import parse_jsonc, setup_opencode

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    base = tmp_path / "xdg" / "opencode"
    base.mkdir(parents=True)
    original = (
        "{\n"
        "  // meu comentário importante\n"
        '  "model": "opencode-go/deepseek-v4.1-flash",\n'
        '  "mcp": {\n'
        '    "duckduckgo": { "type": "local", "command": ["npx"], "enabled": true },\n'
        '    "bemtevi": { "type": "local", "command": ["C:\\\\x\\\\bemtevi.exe", "mcp"], "enabled": true }\n'
        "  },\n"
        '  "experimental": { "mcp_apps": true }\n'
        "}\n"
    )
    cfg = base / "opencode.jsonc"
    cfg.write_text(original, encoding="utf-8")
    res = setup_opencode(write=True)
    assert res["native"] is True and res["wrote_config"] is True
    text = cfg.read_text(encoding="utf-8")
    assert "// meu comentário importante" in text and "duckduckgo" in text
    data = parse_jsonc(text)
    assert set(data["mcp"].keys()) == {"duckduckgo"} and data["experimental"] == {"mcp_apps": True}
    assert data["model"] == "opencode-go/deepseek-v4.1-flash"
    assert (base / "opencode.jsonc.bak").read_text(encoding="utf-8") == original
    assert (base / "plugins" / "bemtevi" / "index.js").exists()
    res2 = setup_opencode(write=True)
    assert res2["wrote_config"] is False


def test_setup_opencode_jsonc_v2_style_and_no_mcp(tmp_path, monkeypatch):
    from bemtevi.integrations import parse_jsonc, setup_opencode

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    base = tmp_path / "xdg" / "opencode"
    base.mkdir(parents=True)
    v2 = base / "opencode.jsonc"
    v2.write_text(
        '{\n  "$schema": "https://opencode.ai/config.json",\n  "mcp": {\n    "servers": {\n'
        '      "other": { "type": "local", "command": ["x"] }\n    }\n  }\n}\n',
        encoding="utf-8",
    )
    res = setup_opencode(write=True, mcp=True)
    assert res["wrote_config"] is True
    d = parse_jsonc(v2.read_text(encoding="utf-8"))
    assert set(d["mcp"]["servers"].keys()) == {"other", "bemtevi"}
    assert "enabled" not in d["mcp"]["servers"]["bemtevi"]

    # native migration removes mcp.servers.bemtevi and keeps other servers
    res_native = setup_opencode(write=True)
    assert res_native["wrote_config"] is True
    d2 = parse_jsonc(v2.read_text(encoding="utf-8"))
    assert set(d2["mcp"]["servers"].keys()) == {"other"}

    # file without mcp key gets a new mcp.servers block in legacy MCP mode
    base2 = tmp_path / "xdg2" / "opencode"
    base2.mkdir(parents=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg2"))
    plain = base2 / "opencode.json"
    plain.write_text('{\n  "model": "x/y"\n}\n', encoding="utf-8")
    res = setup_opencode(write=True, mcp=True)
    assert res["wrote_config"] is True, res["note"]
    d = parse_jsonc(plain.read_text(encoding="utf-8"))
    assert d["model"] == "x/y" and "bemtevi" in d["mcp"]["servers"]


# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------

def test_mcp_server_tools_roundtrip(tmp_path):
    from bemtevi.mcp_server import build_server
    from bemtevi.runtime import Runtime

    cfg = Config.load()
    desk = FakeDesktop()
    rt = Runtime(cfg, desktop=desk, hud=None, headless=True, no_hooks=True, fake=True)
    # build_server expects a HUD with status/ask_confirm; headless NullHUD is fine
    srv = build_server(rt)

    async def flow():
        tools = await srv.list_tools()
        names = {t.name for t in tools}
        assert {"bemtevi_observe", "bemtevi_act", "bemtevi_run_task", "bemtevi_task_status", "bemtevi_stop", "bemtevi_set_mode", "bemtevi_models"} <= names

        r = await srv.call_tool("bemtevi_observe", {"include_image": False})
        text = r.content[0].text
        assert "foreground:" in text and "'Demo — Bloco de Notas'" in text and "#2" in text

        r = await srv.call_tool("bemtevi_observe", {"include_image": True})
        assert any(getattr(c, "type", "") == "image" for c in r.content)

        r = await srv.call_tool("bemtevi_act", {"commands": 'click #2\ntype "oi mcp"\nclick #3', "include_image": False})
        res_text = r.content[0].text
        assert "ok" in res_text and desk.text == "oi mcp" and ("saved", "oi mcp") in desk.calls

        # risky action without HUD answers → denied, not executed
        r = await srv.call_tool("bemtevi_act", {"commands": "click #4", "include_image": False})
        assert "DENIED" in r.content[0].text and ("sent", "") not in desk.calls

        r = await srv.call_tool("bemtevi_set_mode", {"mode": "dry-run"})
        assert json.loads(r.content[0].text)["mode"] == "dry-run"
        r = await srv.call_tool("bemtevi_act", {"commands": "click #3", "include_image": False})
        assert "dry-run" in r.content[0].text
        r = await srv.call_tool("bemtevi_set_mode", {"mode": "review"})

        r = await srv.call_tool("bemtevi_run_task", {"text": "demo", "provider": "fake:demo"})
        tid = json.loads(r.content[0].text)["task_id"]
        t = rt.tasks[tid]
        t.thread.join(timeout=5.0)
        r = await srv.call_tool("bemtevi_task_status", {"task_id": tid})
        snap = json.loads(r.content[0].text)
        assert snap["status"] == "done" and snap["planner"] == "fake:demo"

        r = await srv.call_tool("bemtevi_stop", {})
        assert json.loads(r.content[0].text)["stopped"] in (True, False)

    asyncio.run(flow())


def test_cli_demo_and_replay_and_config(tmp_path, capsys, monkeypatch):
    from bemtevi.cli import main

    assert main(["demo", "--type", "demo"]) == 0
    out = capsys.readouterr().out
    assert "status=done" in out
    assert main(["replay", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["metrics"]["status"] == "done" and data["metrics"]["commands"] == 6
    assert main(["config", "set", "roles.decider", "local"]) == 0
    capsys.readouterr()
    assert main(["config", "get", "roles.decider"]) == 0
    assert capsys.readouterr().out.strip() == '"local"'
    assert main(["config", "show"]) == 0
    assert "planner = " in capsys.readouterr().out
    assert main(["consent", "--yes", "--spec", "opencode-go:deepseek-v4.1-flash"]) == 0
    capsys.readouterr()
    assert main(["consent", "--show"]) == 0
    assert "opencode-go@opencode.ai" in capsys.readouterr().out
    assert main(["consent", "--revoke"]) == 0
    assert "revogados" in capsys.readouterr().out


def test_mcp_act_uses_minimal_observations():
    import asyncio

    from bemtevi.mcp_server import build_server
    from bemtevi.runtime import Runtime

    class CountingDesktop(FakeDesktop):
        def __init__(self):
            super().__init__()
            self.obs_calls = []

        def observe(self, **kw):
            self.obs_calls.append({k: kw.get(k) for k in ("include_image", "include_elements")})
            return super().observe(**kw)

    cfg = Config.load()
    cfg.set("safety.mode", "auto")
    desk = CountingDesktop()
    rt = Runtime(cfg, desktop=desk, hud=None, headless=True, no_hooks=True, fake=True)
    srv = build_server(rt)

    async def flow():
        # coordinate/annotation-only batch: one ~1 ms observation + one final observation (no intermediate scans)
        r = await srv.call_tool("bemtevi_act", {"commands": "say \"oi\"\nwait 10\ncallout 20 20 \"aqui\"", "include_image": False})
        assert "ok" in r.content[0].text
        assert desk.obs_calls == [
            {"include_image": False, "include_elements": False},
            {"include_image": False, "include_elements": True},
        ], desk.obs_calls
        # batch with #N refs: initial observation loads the UIA elements once, then only the final fresh one
        desk.obs_calls.clear()
        r = await srv.call_tool("bemtevi_act", {"commands": "click #2\nwait 10\nclick #3", "include_image": False})
        assert desk.obs_calls == [
            {"include_image": False, "include_elements": True},
            {"include_image": False, "include_elements": True},
        ], desk.obs_calls
        # focus/open changes the foreground window: only when a later line uses #N do we scan UIA again
        desk.obs_calls.clear()
        r = await srv.call_tool("bemtevi_act", {"commands": 'focus "Bloco de Notas"\nclick #2\nwait 5\nclick #3', "include_image": False})
        assert "ok" in r.content[0].text
        assert desk.obs_calls == [
            {"include_image": False, "include_elements": True},
            {"include_image": False, "include_elements": True},
            {"include_image": False, "include_elements": True},
        ], desk.obs_calls
        desk.obs_calls.clear()
        r = await srv.call_tool("bemtevi_act", {"commands": 'focus "Bloco de Notas"\nwait 5', "include_image": False})
        assert desk.obs_calls == [
            {"include_image": False, "include_elements": False},
            {"include_image": False, "include_elements": True},
        ], desk.obs_calls

    asyncio.run(flow())
