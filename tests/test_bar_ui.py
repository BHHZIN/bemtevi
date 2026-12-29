from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from bemtevi import bar_ui
from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.overlay import NullHUD
from bemtevi.engines import ClaudeCodeStreamParser, build_claude_code_command
from bemtevi.mcp_server import _maybe_autostart_popup, build_server, popup_tool_action
from bemtevi.popup import ENGINE_LABEL, ENGINES, PopupChat
from bemtevi.runtime import Runtime
from bemtevi.ui import PALETTES, palette

# ---------------------------------------------------------------------------
# Floating bar visuals (Pillow only, no Tk display needed)
# ---------------------------------------------------------------------------

def test_bar_ui_renders_all_themes():
    for name in PALETTES:
        pal = palette(name)
        card = bar_ui.card_surface(780, 122, 24, pal)
        assert card.size == (780, 122) and card.mode == "RGB"
        assert card.getpixel((2, 2)) == bar_ui._rgb(pal["BAR_SHADOW"])
        assert card.getpixel((390, 60)) == bar_ui._rgb(pal["BAR"])
        inp = bar_ui.input_surface(560, 52, pal, focus=True)
        assert inp.size == (560, 52)
        assert inp.getpixel((0, 0)) == bar_ui._rgb(pal["BAR"])
        assert bar_ui.orb_logo(26, pal).size == (26, 26)
        assert bar_ui.mic_icon(38, pal, listening=True, recording=False, hover=True).size == (38, 38)
        assert bar_ui.send_icon(38, pal, mode="send", enabled=True, hover=True).size == (38, 38)
        assert bar_ui.send_icon(38, pal, mode="stop", enabled=False).size == (38, 38)
        icon = bar_ui.app_icon(64, pal)
        assert icon.size == (64, 64) and icon.mode == "RGBA"
        assert icon.getpixel((0, 0))[3] == 0  # transparent corners


def test_bar_ui_color_mix():
    assert bar_ui.mix("#000000", "#ffffff", 0.5) == "#808080"
    assert bar_ui.mix("#ffb000", "#ffb000", 1.0) == "#ffb000"
    assert bar_ui.mix("#ffb000", "#000000", -1.0) == "#ffb000"


# ---------------------------------------------------------------------------
# Floating bar engines (Claude Code added)
# ---------------------------------------------------------------------------

def test_claude_code_engine_and_command_builder():
    assert "claude-code" in ENGINES
    assert ENGINE_LABEL["claude-code"] == "Claude Code"
    cmd = build_claude_code_command("claude", "abra o bloco de notas")
    assert cmd == ["claude", "-p", "--output-format", "json", "abra o bloco de notas"]
    cmd2 = build_claude_code_command("claude", "continua", continue_latest=True, model="sonnet")
    assert cmd2 == ["claude", "-p", "--output-format", "json", "--continue", "--model", "sonnet", "continua"]


def test_claude_code_parser_result_and_errors():
    p = ClaudeCodeStreamParser()
    assert p.feed("not json") == []
    assert p.feed("") == []
    ev = p.feed(json.dumps({"type": "result", "subtype": "success", "result": "Pronto!", "session_id": "abc"}))
    assert ev == [{"type": "text_delta", "text": "Pronto!"}]
    assert p.session_id == "abc" and p.text_chunks == 1
    # a second result object on the same output must not duplicate the answer
    assert p.feed(json.dumps({"type": "result", "result": "Pronto!"})) == []
    err = ClaudeCodeStreamParser().feed(json.dumps({"type": "result", "is_error": True, "result": "sem permissão"}))
    assert err and err[0]["type"] == "error" and "sem permissão" in err[0]["text"]
    # list-shaped output (stream-json fallback) is tolerated
    arr = ClaudeCodeStreamParser().feed(json.dumps([{"type": "result", "result": "Oi", "session_id": "s2"}]))
    assert arr == [{"type": "text_delta", "text": "Oi"}]


# ---------------------------------------------------------------------------
# MCP bemtevi_popup tool + autostart
# ---------------------------------------------------------------------------

def test_popup_tool_action_show_hide_ask_and_status(monkeypatch):
    calls: list[str] = []
    ensured: list[dict] = []

    def fake_control(cmd, timeout=2.0):
        calls.append(cmd)
        if cmd == "hide":
            return True, "ok"
        if cmd == "status":
            return True, "ok pid=1 engine=dive busy=False expanded=0 mode=review"
        if cmd.startswith("ask "):
            return True, "ok"
        if cmd == "new":
            return True, "ok"
        return True, "ok"

    def fake_ensure(**kwargs):
        ensured.append(kwargs)
        return True, "bemtevi: popup aberto"

    monkeypatch.setattr("bemtevi.popup.popup_control", fake_control)
    monkeypatch.setattr("bemtevi.popup.ensure_popup", fake_ensure)

    res = json.loads(popup_tool_action("show"))
    assert res["ok"] is True and res["detail"] == "bemtevi: popup aberto"
    assert ensured and ensured[-1]["show"] is True
    assert json.loads(popup_tool_action("hide"))["ok"] is True
    assert json.loads(popup_tool_action("new"))["ok"] is True
    sent = json.loads(popup_tool_action("ask", "olá app"))
    assert sent["ok"] is True and "ask olá app" in calls
    assert json.loads(popup_tool_action("ask", ""))["ok"] is False
    st = json.loads(popup_tool_action("status"))
    assert st["ok"] is True and "expanded=0" in st["detail"]
    bad = json.loads(popup_tool_action("dance"))
    assert bad["ok"] is False and "inválida" in bad["detail"]
    # ask on a non-running popup: ensure_popup launches it, then the message is delivered
    calls.clear()
    ensured.clear()

    def control_then_ok(cmd, timeout=2.0):
        calls.append(cmd)
        return (True, "ok") if cmd.startswith("ask ") and len(calls) >= 2 else (False, "não está rodando")

    monkeypatch.setattr("bemtevi.popup.popup_control", control_then_ok)
    again = json.loads(popup_tool_action("ask", "oi"))
    assert again["ok"] is True and ensured and calls[-1] == "ask oi"


def test_mcp_popup_autostart_flags_and_spawn(monkeypatch):
    monkeypatch.delenv("BEMTEVI_MCP_UI", raising=False)
    monkeypatch.delenv("BEMTEVI_REMOTE_HUD", raising=False)
    monkeypatch.delenv("BEMTEVI_NO_POPUP", raising=False)
    monkeypatch.delenv("BEMTEVI_NO_AUTOSTART", raising=False)
    cfg = Config()
    assert cfg.get("popup.autostart") is True
    assert cfg.get("popup.opencode_pure") is True
    spawned: list[dict] = []

    class ImmediateThread:
        def __init__(self, target=None, name=None, daemon=None):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr("bemtevi.mcp_server.threading.Thread", ImmediateThread)
    monkeypatch.setattr("bemtevi.popup.ensure_popup", lambda **kw: spawned.append(kw) or (True, "bemtevi: popup aberto"))
    monkeypatch.setattr("bemtevi.popup.popup_control", lambda *a, **k: (False, "não está rodando"))
    assert _maybe_autostart_popup(cfg) is False and not spawned
    cfg.set("hud.mcp_visible", True)
    assert _maybe_autostart_popup(cfg) is True
    assert spawned and spawned[0]["show"] is True
    # already running: do not respawn
    spawned.clear()
    monkeypatch.setattr("bemtevi.popup.popup_control", lambda *a, **k: (True, "ok pid=1"))
    assert _maybe_autostart_popup(cfg) is False and not spawned
    # explicit opt-outs
    monkeypatch.setattr("bemtevi.popup.popup_control", lambda *a, **k: (False, "não está rodando"))
    assert _maybe_autostart_popup(cfg, fake=True) is False
    assert _maybe_autostart_popup(cfg, headless=True) is False
    cfg.set("popup.autostart", False)
    assert _maybe_autostart_popup(cfg) is False
    cfg.set("popup.autostart", True)
    monkeypatch.setenv("BEMTEVI_NO_AUTOSTART", "1")
    assert _maybe_autostart_popup(cfg) is False
    monkeypatch.delenv("BEMTEVI_NO_AUTOSTART")
    monkeypatch.setenv("BEMTEVI_NO_POPUP", "1")
    assert _maybe_autostart_popup(cfg) is False
    assert not spawned


def test_popup_single_instance_mutex():
    import sys

    if sys.platform != "win32":
        return
    a = PopupChat(Config())
    b = PopupChat(Config())
    assert a._acquire_single_instance() is True
    try:
        assert b._acquire_single_instance() is False
    finally:
        a._release_single_instance()
    assert b._acquire_single_instance() is True
    b._release_single_instance()


def test_cli_and_defaults_for_floating_bar():
    from bemtevi.cli import build_parser

    p = build_parser()
    args = p.parse_args(["popup", "--engine", "claude-code"])
    assert args.engine == "claude-code" and args.func is not None
    assert p.parse_args(["popup"]).no_activate is False
    assert p.parse_args(["popup", "--no-activate"]).no_activate is True
    cfg = Config()
    assert cfg.get("popup.compact_style") == "bar"
    assert cfg.get("popup.bar_width") == 460 and cfg.get("popup.bar_height") == 462
    assert cfg.get("popup.autostart") is True
    assert cfg.get("popup.opencode_pure") is True


def test_mcp_app_bemtevi_button_resource():
    from bemtevi.app_ui import APP_URI, BEMTEVI_APP_HTML

    rt = Runtime(Config(), desktop=FakeDesktop(), hud=NullHUD(), headless=True, no_hooks=True, fake=True)
    srv = build_server(rt)
    tools = asyncio.run(srv.list_tools())
    app_tool = next(t for t in tools if t.name == "bemtevi_app")
    assert app_tool.meta == {"ui": {"resourceUri": APP_URI}}
    res = asyncio.run(srv.read_resource(APP_URI))
    assert res and res[0].mime_type == "text/html;profile=mcp-app"
    assert res[0].content == BEMTEVI_APP_HTML
    # The HTML card is a self-contained MCP App view with an Open button calling bemtevi_popup via the host bridge.
    assert "Open Bemtevi bar" in BEMTEVI_APP_HTML
    assert 'id="open"' in BEMTEVI_APP_HTML and 'id="new"' in BEMTEVI_APP_HTML
    assert "ui/initialize" in BEMTEVI_APP_HTML and "tools/call" in BEMTEVI_APP_HTML
    assert "bemtevi_popup" in BEMTEVI_APP_HTML and "action: \"show\"" in BEMTEVI_APP_HTML


def test_gui_python_prefers_pythonw():
    from bemtevi.popup import _gui_python

    exe = Path(_gui_python())
    if sys.platform == "win32":
        assert exe.name.lower() in ("pythonw.exe", "python.exe")
        if Path(sys.executable).with_name("pythonw.exe").exists():
            assert exe.name.lower() == "pythonw.exe"
    else:
        assert exe.name.lower().startswith("python")


def test_cli_shortcut_and_app_command():
    from bemtevi.cli import build_parser
    from bemtevi.integrations import opencode_app_command_text

    p = build_parser()
    assert p.parse_args(["shortcut"]).func.__name__ == "cmd_shortcut"
    assert p.parse_args(["shortcut", "--desktop"]).desktop is True
    assert p.parse_args(["shortcut"]).desktop is False
    cmd = opencode_app_command_text()
    assert "bemtevi_app" in cmd and "MCP App" in cmd and "$ARGUMENTS" in cmd


def test_gear_icon_draws_a_circular_settings_button():
    from bemtevi import bar_ui
    from bemtevi.ui import palette

    pal = palette("midnight")
    gear = bar_ui.gear_icon(26, pal)
    chat = bar_ui.chat_icon(26, pal)
    assert gear.size == (26, 26) and chat.size == (26, 26)
    assert gear.tobytes() != chat.tobytes()
    # lit gear pixels around the hub (inside the circular button, away from the dark fill)
    lit = 0
    for y in range(4, 22):
        for x in range(4, 22):
            r, g, b = gear.getpixel((x, y))
            if r > 90 and g > 95 and b > 105:
                lit += 1
    assert lit >= 40
    hover = bar_ui.gear_icon(26, pal, hover=True)
    assert hover.tobytes() != gear.tobytes()


def test_gear_pill_renders_without_symbol_fonts(monkeypatch):
    from PIL import ImageFont

    from bemtevi import bar_ui
    from bemtevi.ui import palette

    def unavailable(*args, **kwargs):
        raise AssertionError("The settings icon must not need an installed font")

    monkeypatch.setattr(ImageFont, "truetype", unavailable)
    pal = palette("midnight")
    gear = bar_ui.pill_surface("⚙", pal, height=28, font_size=10, pad_x=8)
    assert gear.size == (28, 28)
    row = [gear.getpixel((x, 14)) for x in range(8, 20)]
    assert any(r > 150 and g > 150 and b > 150 for r, g, b in row)
    assert gear.tobytes() != bar_ui.pill_surface("⋯", pal, height=28, font_size=10, pad_x=8).tobytes()
