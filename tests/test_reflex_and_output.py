"""Fast reflexes (OpenCode variant/context slimming/prompts) and simple ELI5 outputs."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from bemtevi.config import Config
from bemtevi.engines import build_opencode_command, prepare_opencode_engine

ROOT = Path(__file__).resolve().parents[1]


def test_opencode_variant_and_context_config_defaults():
    cfg = Config()
    assert cfg.get("popup.opencode_variant") == "low"
    assert cfg.get("popup.opencode_context_slim") is True
    assert int(cfg.get("popup.opencode_context_keep_tools")) == 2
    assert int(cfg.get("popup.opencode_context_old_chars")) == 700
    assert cfg.get("popup.caption_autofit") is True

    cmd = build_opencode_command("opencode", "olá", variant="low", pure=False)
    assert cmd[:4] == ["opencode", "run", "--format", "json"]
    assert cmd[cmd.index("--variant") + 1] == "low"
    assert cmd[-1] == "olá"
    # No variant configured -> command unchanged (model default effort).
    assert "--variant" not in build_opencode_command("opencode", "olá")


def test_prepare_opencode_engine_copies_repo_skill_and_context_helper(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    env = prepare_opencode_engine(Config(), planner="opencode-go:deepseek-v4.1-flash")
    root = Path(env["XDG_CONFIG_HOME"]) / "opencode"
    repo_skill = ROOT / "skills" / "bemtevi" / "SKILL.md"
    copied = (root / "skills" / "bemtevi" / "SKILL.md").read_text(encoding="utf-8")
    # The source checkout must ship its own up-to-date skill (not a stale global copy).
    assert copied == repo_skill.read_text(encoding="utf-8")
    assert "Reflexos rápidos" in copied and "Fale simples (estilo ELI5)" in copied
    plugin = root / "plugins" / "bemtevi"
    assert (plugin / "context.js").exists()
    index = (plugin / "index.js").read_text(encoding="utf-8")
    assert "slimToolHistory" in index and "experimental.chat.messages.transform" in index
    # Default low reasoning effort lives in the engine config too (applies even without the CLI flag).
    conf = json.loads((root / "opencode.json").read_text(encoding="utf-8"))
    assert conf["agent"]["build"] == {"model": "opencode-go/deepseek-v4.1-flash", "variant": "low"}
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg2"))
    prepare_opencode_engine(Config({"popup": {"opencode_variant": ""}}), planner="opencode-go:deepseek-v4.1-flash")
    root2 = tmp_path / "xdg2" / "opencode" / "bemtevi-engine" / "opencode"
    conf2 = json.loads((root2 / "opencode.json").read_text(encoding="utf-8"))
    assert "agent" not in conf2


def test_popup_start_engine_passes_variant_and_context_env(tmp_path, monkeypatch):
    from bemtevi import popup as popup_mod
    from bemtevi.popup import PopupChat

    captured: dict = {}

    class FakeRun:
        def __init__(self, cmd, parser, *, cwd=None, on_event=None, env_extra=None):
            captured["cmd"] = list(cmd)
            captured["env"] = dict(env_extra or {})
            self.started = False

        def start(self):
            self.started = True

    monkeypatch.setattr(popup_mod, "find_exe", lambda name: "opencode.exe")
    monkeypatch.setattr(popup_mod, "prepare_opencode_engine", lambda cfg, planner=None: {"XDG_CONFIG_HOME": str(tmp_path)})
    monkeypatch.setattr(popup_mod, "EngineRun", FakeRun)

    p = object.__new__(PopupChat)
    p.cfg = Config({"popup": {"opencode_variant": "low", "opencode_context_slim": True, "opencode_context_keep_tools": 2}})
    p.cwd = str(tmp_path)
    p.planner = "opencode-go:deepseek-v4.1-flash"
    p.oc_session = None
    p.oc_continue = False
    p.hermes_session = None
    p.expanded = False
    p.mini = False
    p.busy = False
    p._caption = None
    p._caption_begin = lambda: None
    p._set_status = lambda *a, **k: None
    p._add_chip = lambda *a, **k: None
    p._sync_buttons = lambda: None
    p._finish_busy = lambda: None
    p._context_summary = lambda *a, **k: "OpenCode"
    p._start_engine("opencode", "jogar")
    cmd = captured["cmd"]
    assert cmd[cmd.index("--variant") + 1] == "low"
    assert captured["env"]["XDG_CONFIG_HOME"] == str(tmp_path)
    assert captured["env"]["BEMTEVI_CONTEXT_SLIM"] == "1"
    assert captured["env"]["BEMTEVI_CONTEXT_KEEP_TOOLS"] == "2"
    assert captured["env"]["BEMTEVI_CONTEXT_OLD_CHARS"] == "700"


def test_opencode_plugin_context_slimming_keeps_recent_tools():
    node = shutil.which("node")
    if not node:
        pytest.skip("node indisponível")
    ctx = ROOT / "src" / "bemtevi" / "resources" / "plugins" / "opencode" / "bemtevi" / "context.js"
    script = f"""
import {{ slimToolHistory, compactToolOutput }} from {json.dumps(ctx.as_uri())};
const mkTool = (i) => ({{
  type: "tool", tool: "bemtevi_act", callID: "c" + i,
  state: {{ status: "completed", input: {{commands: "click " + i}}, title: "x", metadata: {{}},
    output: "RESULTADOS:\\n- \\"click " + i + "\\" -> ok 120ms\\n\\nOBSERVAÇÃO ATUAL:\\nimage: 1280x720px\\n" + "x".repeat(4000),
    time: {{start: i, end: i + 1}},
    attachments: [{{type: "file", mime: "image/jpeg", url: "data:image/jpeg;base64,AAAA", filename: "b" + i + ".jpg"}}] }}
}});
const mkAssistant = (i) => ({{ info: {{ role: "assistant" }}, parts: [ {{type: "reasoning", text: "r".repeat(500)}}, mkTool(i), {{type: "text", text: "step " + i}} ] }});
const messages = [{{ info: {{role: "user"}}, parts: [{{type: "text", text: "goal"}}] }}];
for (let i = 0; i < 6; i++) messages.push(mkAssistant(i));
const stats = slimToolHistory(messages, {{ keepTools: 2, oldChars: 300, keepReasoning: 1 }});
const tools = messages.flatMap(m => (m.parts || []).filter(p => p.type === "tool"));
const out = {{
  stats,
  toolOutputLens: tools.map(t => t.state.output.length),
  toolAtts: tools.map(t => (t.state.attachments || []).length),
  oldHasStaleObs: tools[0].state.output.includes("OBSERVAÇÃO ATUAL"),
  oldHasResults: tools[0].state.output.includes("RESULTADOS"),
  oldReasoning: messages[1].parts[0].text.length,
  newReasoning: messages[6].parts[0].text.length,
  disabled: slimToolHistory(messages, {{ enabled: false }}).compacted,
}};
console.log(JSON.stringify(out));
"""
    import subprocess

    proc = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    assert data["stats"]["compacted"] == 4 and data["stats"]["droppedImages"] == 4
    assert data["stats"]["droppedReasoning"] == 5
    # Old tool results lose their screenshot and stale observation (tiny results text stays);
    # the newest two keep full output + image for the model to see the current screen.
    assert data["toolAtts"] == [0, 0, 0, 0, 1, 1]
    assert data["oldHasStaleObs"] is False and data["oldHasResults"] is True
    assert data["toolOutputLens"][0] < 300 and data["toolOutputLens"][-1] > 4000
    assert data["oldReasoning"] == 0 and data["newReasoning"] == 500
    assert data["disabled"] == 0


def test_reflex_and_eli5_guidance_in_prompts_skill_and_plugin():
    from bemtevi.brain.prompts import PLANNER_SYSTEM
    from bemtevi.engines import bemtevi_mode_prompt
    from bemtevi.mcp_server import MCP_INSTRUCTIONS

    prompt = bemtevi_mode_prompt("jogar")
    for frag in ("REFLEXO RÁPIDO", "ELI5", "2–6 comandos", "200–500", "3–6 bullets"):
        assert frag in prompt, frag
    # Examples must show a literal \n between commands so the model copies line-separated batches
    # (collapsed spaces made it send `click #1 wait 300 click #2` as a single invalid command).
    assert "click A\\nwait 250\\nclick B" in prompt
    assert "\n" not in prompt
    for frag in ("FAST REFLEXES", "200–500", "SIMPLE LANGUAGE (ELI5", "3–6 short bullets"):
        assert frag in PLANNER_SYSTEM, frag
    for frag in ("ELI5", "2-6", "200-500"):
        assert frag in MCP_INSTRUCTIONS, frag
    skill = (ROOT / "skills" / "bemtevi" / "SKILL.md").read_text(encoding="utf-8")
    for frag in ("## Reflexos rápidos", "## Fale simples (estilo ELI5)", "2–6 comandos", "3–6 bullets"):
        assert frag in skill, frag
    index = (ROOT / "src" / "bemtevi" / "resources" / "plugins" / "opencode" / "bemtevi" / "index.js").read_text(
        encoding="utf-8"
    )
    assert "REFLEXO RÁPIDO" in index and "ELI5" in index


def test_set_popup_clickthrough_toggles_overlays_and_restores_them(monkeypatch):
    import ctypes
    import types

    from bemtevi.core import windows as win_mod

    transparent = 0x20
    styles = {
        100: 0x00000000,             # main popup window
        200: 0x08000000 | 0x80,      # caption overlay (interactive by default)
        300: 0x08000000 | 0x80 | transparent,  # annotation overlay (already click-through)
    }
    changed: list[int] = []

    class FakeUser32:
        def GetWindowLongW(self, hwnd, _idx):
            return styles.get(int(hwnd), 0)

        def SetWindowLongW(self, hwnd, _idx, value):
            styles[int(hwnd)] = int(value)
            changed.append(int(hwnd))

        def SetWindowPos(self, *_a):
            return 1

        def IsWindow(self, hwnd):
            return int(hwnd) in styles

    monkeypatch.setattr(win_mod, "IS_WINDOWS", True)
    monkeypatch.setattr(win_mod, "popup_main_hwnd", lambda: 100)
    monkeypatch.setattr(win_mod, "popup_process_id", lambda: 4242)
    monkeypatch.setattr(win_mod, "_popup_overlay_hwnds", lambda pid: [200, 300])
    monkeypatch.setattr(win_mod, "_PASSTHROUGH_OVERLAYS", set())
    monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(user32=FakeUser32()), raising=False)

    assert win_mod.set_popup_clickthrough(True) is True
    assert styles[100] & transparent and styles[200] & transparent and styles[300] & transparent
    assert win_mod._PASSTHROUGH_OVERLAYS == {200}  # 300 already transparent: left to its owner
    assert win_mod.set_popup_clickthrough(False) is True
    assert not (styles[100] & transparent) and not (styles[200] & transparent)
    assert styles[300] & transparent  # annotation keeps its own click-through
    assert win_mod._PASSTHROUGH_OVERLAYS == set()
