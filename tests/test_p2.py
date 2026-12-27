from __future__ import annotations

import json
import socket
import sys
import threading
from pathlib import Path

import pytest

from bemtevi.cli import build_parser
from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.history import load_run
from bemtevi.core.hooks import InputMonitor
from bemtevi.core.overlay import NullHUD
from bemtevi.core.remote_hud import RemoteHud, _dec
from bemtevi.core.secrets import apply_secrets_to_env, load_secrets, save_secret, secrets_path
from bemtevi.onboard import (
    INTEGRATION_TARGETS,
    apply_onboarding,
    compose_planner,
    env_key_status,
    integration_detected,
    integration_status_prefix,
    preset_for_spec,
)
from bemtevi.popup import _state_file
from bemtevi.runtime import Runtime

# ---------------------------------------------------------------------------
# RemoteHud bridge (MCP server -> floating bemtevi app)
# ---------------------------------------------------------------------------

class _FakePopupServer:
    def __init__(self, token: str = "tok", confirm_answer: bool = True):
        self.token = token
        self.confirm_answer = confirm_answer
        self.commands: list[str] = []
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.srv.settimeout(0.3)
        self.port = self.srv.getsockname()[1]
        self._stop = False
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self) -> None:
        while not self._stop:
            try:
                conn, _ = self.srv.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            try:
                conn.settimeout(1.5)
                data = b""
                while not data.endswith(b"\n"):
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data += chunk
                line = data.decode("utf-8").strip()
                tok, _, cmd = line.partition(" ")
                self.commands.append(cmd)
                if tok != self.token:
                    conn.sendall(b"err token\n")
                elif cmd.startswith("hud_confirm "):
                    conn.sendall(b"ok 1\n" if self.confirm_answer else b"ok 0\n")
                elif cmd == "status":
                    conn.sendall(b"ok pid=123 engine=dive busy=0\n")
                else:
                    conn.sendall(b"ok\n")
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

    def close(self) -> None:
        self._stop = True
        try:
            self.srv.close()
        except Exception:
            pass


def test_remote_hud_forwards_status_annotations_log_and_confirm():
    server = _FakePopupServer(confirm_answer=True)
    try:
        _state_file().parent.mkdir(parents=True, exist_ok=True)
        _state_file().write_text(json.dumps({"pid": 123, "port": server.port, "token": "tok"}), encoding="utf-8")
        hud = RemoteHud(Config(), auto_spawn=False)
        hud.status("bemtevi: clicando", "working")
        hud.annotate([{"kind": "callout", "tx": 10, "ty": 20, "text": "oi"}], ttl_s=12.0)
        hud.log("› click #3 · ok 12ms", "chip_ok")
        assert hud.ask_confirm('Clicar em "Salvar"?', timeout_s=3.0, anchor=(100, 200)) is True
        cmds = server.commands
        assert any(c.startswith("status") for c in cmds)
        st = _dec(next(c for c in cmds if c.startswith("hud_status ")).split(" ", 1)[1])
        assert st == {"text": "bemtevi: clicando", "state": "working"}
        an = _dec(next(c for c in cmds if c.startswith("hud_annotate ")).split(" ", 1)[1])
        assert an["items"][0]["kind"] == "callout" and an["ttl_s"] == 12.0
        lg = _dec(next(c for c in cmds if c.startswith("hud_log ")).split(" ", 1)[1])
        assert lg == {"text": "› click #3 · ok 12ms", "kind": "chip_ok"}
        cf = _dec(next(c for c in cmds if c.startswith("hud_confirm ")).split(" ", 1)[1])
        assert cf == {"text": 'Clicar em "Salvar"?', "timeout_s": 3.0, "anchor": [100, 200]}
        assert hud.remote_ok is True
        hud.close()
    finally:
        server.close()


def test_remote_hud_confirm_denied_reply():
    server = _FakePopupServer(confirm_answer=False)
    try:
        _state_file().parent.mkdir(parents=True, exist_ok=True)
        _state_file().write_text(json.dumps({"pid": 123, "port": server.port, "token": "tok"}), encoding="utf-8")
        hud = RemoteHud(Config(), auto_spawn=False)
        assert hud.ask_confirm("Confirma?", timeout_s=2.0, anchor=None) is False
        hud.close()
    finally:
        server.close()


def test_remote_hud_falls_back_when_no_popup(monkeypatch):
    monkeypatch.setattr("bemtevi.popup.popup_control", lambda *a, **k: (False, "não está rodando"))
    hud = RemoteHud(Config(), auto_spawn=False)
    # No popup and auto_spawn disabled: status/annotate/log must not raise even if TkHUD cannot start (headless CI).
    hud.status("x", "info")
    hud.annotate([{"kind": "callout", "tx": 1, "ty": 2, "text": "x"}], ttl_s=2.0)
    hud.log("x", "chip")
    hud.close()


def test_remote_hud_without_popup_on_macos_denies_confirmation(monkeypatch):
    from bemtevi.core import overlay

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(overlay.TkHUD, "start", lambda self: pytest.fail("worker-thread Tk started"))
    hud = RemoteHud(Config(), auto_spawn=False)
    monkeypatch.setattr(hud, "_ensure_remote", lambda: False)
    try:
        hud.status("offline")
        assert isinstance(hud._fallback, overlay.NullHUD)
        assert not hud.ask_confirm("Confirm?", timeout_s=0)
    finally:
        hud.close()


# ---------------------------------------------------------------------------
# Local secrets (DPAPI on Windows) + onboarding helpers
# ---------------------------------------------------------------------------

def test_secrets_roundtrip_and_env(monkeypatch):
    monkeypatch.delenv("BEMTEVI_TEST_SECRET_KEY", raising=False)
    save_secret("BEMTEVI_TEST_SECRET_KEY", "sk-super-secret-123")
    assert secrets_path().exists()
    raw = secrets_path().read_bytes()
    if sys.platform == "win32":
        assert b"sk-super-secret-123" not in raw  # protected by Windows DPAPI
    assert load_secrets().get("BEMTEVI_TEST_SECRET_KEY") == "sk-super-secret-123"
    apply_secrets_to_env()
    import os

    assert os.environ.get("BEMTEVI_TEST_SECRET_KEY") == "sk-super-secret-123"
    save_secret("BEMTEVI_TEST_SECRET_KEY", None)
    assert "BEMTEVI_TEST_SECRET_KEY" not in load_secrets()
    monkeypatch.delenv("BEMTEVI_TEST_SECRET_KEY", raising=False)
    assert apply_secrets_to_env().get("BEMTEVI_TEST_SECRET_KEY") is None


def test_onboard_helpers(monkeypatch):
    assert preset_for_spec("opencode-go:deepseek-v4.1-flash")["id"] == "opencode-go"
    assert preset_for_spec("ollama:qwen4")["id"] == "ollama"
    assert compose_planner("opencode-go", "glm-5.3-flash") == "opencode-go:glm-5.3-flash"
    assert compose_planner("openai", "openrouter:modelo") == "openrouter:modelo"
    monkeypatch.setenv("MY_TEST_KEY", "abc")
    assert env_key_status("MY_TEST_KEY")[0] == "env"
    monkeypatch.delenv("MY_TEST_KEY")
    assert env_key_status("MY_TEST_KEY")[0] in ("missing", "secret")
    assert env_key_status("")[0] == "not_needed"
    assert INTEGRATION_TARGETS == ("opencode", "hermes", "claude-code")
    assert integration_status_prefix("claude-code") == "claude"
    assert integration_status_prefix("claude") == "claude"
    for target in INTEGRATION_TARGETS:
        assert isinstance(integration_detected(target), bool)
    assert integration_detected("codex") is False
    assert integration_detected("cursor") is False


def test_apply_onboarding_saves_config_and_integrates(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    cfg = Config()
    res = apply_onboarding(
        cfg, planner_spec="fake:demo", safety_mode="dry-run", theme="aurora", language="en",
        compact_style="orb", background=True, listen=False, consent=False,
        realtime_spec="fake:demo", env_key_name="BEMTEVI_TEST_OPENAI", env_key_value="sk-onboard",
        integrations=["opencode"],
    )
    assert res["planner"] == "fake:demo" and res["safety_mode"] == "dry-run"
    assert res["theme"] == "aurora" and res["language"] == "en" and res["compact_style"] == "orb"
    assert "chave BEMTEVI_TEST_OPENAI salva com DPAPI" in res["notes"]
    reloaded = Config.load()
    assert reloaded.role("planner") == "fake:demo"
    assert reloaded.get("safety.mode") == "dry-run"
    assert reloaded.get("ui.theme") == "aurora" and reloaded.get("ui.language") == "en"
    assert reloaded.get("popup.compact_style") == "orb"
    assert reloaded.get("desktop.background") is True and reloaded.get("voice.always_listen") is False
    assert reloaded.get("realtime.model") == "fake:demo"
    assert load_secrets().get("BEMTEVI_TEST_OPENAI") == "sk-onboard"
    assert res["installed"]["opencode"]["native"] is True
    plugin_dir = tmp_path / "xdg" / "opencode" / "plugins" / "bemtevi"
    assert (plugin_dir / "index.js").exists() and (plugin_dir / "plugin.toml").exists()
    assert not (tmp_path / "xdg" / "opencode" / "commands" / "bemtevi.md").exists()  # button, not "/" command
    assert (plugin_dir / "gui" / "init.js").read_text(encoding="utf-8").count("__BEMTEVI_CMD_JSON__") == 0
    # invalid/empty planner is rejected
    with pytest.raises(ValueError):
        apply_onboarding(Config(), planner_spec="  ")

    # legacy compact_style "pill" migrates to the new floating bar
    legacy = apply_onboarding(Config(), planner_spec="fake:demo", compact_style="pill")
    assert legacy["compact_style"] == "bar"
    assert Config.load().get("popup.compact_style") == "bar"


def test_apply_onboarding_only_supports_three_harnesses(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / ".codex"))
    monkeypatch.setenv("CURSOR_CONFIG_DIR", str(tmp_path / ".cursor"))
    res = apply_onboarding(Config(), planner_spec="fake:demo", integrations=["codex", "cursor"])
    assert res["installed"] == {}
    assert not (tmp_path / ".codex").exists()
    assert not (tmp_path / ".cursor").exists()
    assert not (tmp_path / ".agents").exists()


def test_cli_has_onboard_settings_and_orb():
    p = build_parser()
    assert p.parse_args(["onboard"]).step == 0
    assert p.parse_args(["onboard", "--step", "2"]).step == 2
    assert p.parse_args(["settings"]).func.__name__ == "cmd_settings"
    assert p.parse_args(["popup", "--orb"]).orb is True
    assert p.parse_args(["popup"]).orb is False


# ---------------------------------------------------------------------------
# Global listening shortcut parsing + Console frames
# ---------------------------------------------------------------------------

def test_input_monitor_listen_combo_parsing():
    mon = InputMonitor(combo="ctrl+alt+space", toggle_combo="ctrl+alt+b", listen_combo="ctrl+shift+space")
    assert mon._listen_main == "space"
    assert mon._listen_mods == frozenset({"ctrl", "shift"})
    assert mon.on_listen_toggle is None
    mon2 = InputMonitor()
    assert mon2._listen_main == ""


def test_input_monitor_uses_perf_counter_clock_and_move_threshold():
    import time as _time

    mon = InputMonitor(move_threshold_px=6.0)
    fired = []
    mon.on_activity = lambda: fired.append(1)
    t0 = _time.perf_counter()
    t1 = t0 + 0.001  # physical event arrives shortly after the action started (same perf_counter clock)
    # small jitter (< 6 px) does not count as physical takeover
    mon._note_mouse_move(100, 100, t1)
    mon._note_mouse_move(102, 100, t1)
    mon._note_mouse_move(104, 101, t1)
    assert mon.physical_activity_since(t0) is False and fired == []
    mon._note_mouse_move(107, 101, t1)      # accumulated >= 6 px -> activity at perf_counter time
    assert mon.physical_activity_since(t0) is True and len(fired) == 1
    # clock consistency with Executor: an activity now is NOT "since" a later perf_counter instant
    mon._mark_activity()
    assert mon.physical_activity_since(_time.perf_counter() - 0.5) is True
    assert mon.physical_activity_since(_time.perf_counter() + 5.0) is False
    # a fresh monitor with no input never aborts actions started at perf_counter ~ uptime
    fresh = InputMonitor()
    assert fresh.physical_activity_since(_time.perf_counter()) is False
    fresh._mark_activity()
    assert fresh.physical_activity_since(_time.perf_counter() - 0.2) is True


def test_console_frames_recording_and_steps(monkeypatch, tmp_path):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path / "home"))
    cfg = Config()
    cfg.set("console.store_frames", True)
    cfg.set("console.max_frames", 2)
    cfg.set("console.frame_width", 320)
    rt = Runtime(cfg, desktop=FakeDesktop(), hud=NullHUD(), headless=True, no_hooks=True, fake=True)
    res = rt.run_goal("mostra", planner="fake:callout", interactive=False)
    assert res["status"] == "done"
    run_dir = Path(res["run_dir"])
    frames = sorted((run_dir / "frames").glob("*.jpg"))
    assert 1 <= len(frames) <= 2
    from PIL import Image

    with Image.open(frames[0]) as im:
        assert im.width <= 320 and im.format == "JPEG"
    run = load_run(run_dir)
    callout_steps = [s for s in run["steps"] if s["kind"] == "callout"]
    assert callout_steps and callout_steps[0]["frame"].startswith("frames/")
    obs_events = [e for e in run["events"] if e["type"] == "observation"]
    assert obs_events[0]["frame"].startswith("frames/")


def test_console_frames_off_by_default(monkeypatch, tmp_path):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path / "home"))
    rt = Runtime(Config(), desktop=FakeDesktop(), hud=NullHUD(), headless=True, no_hooks=True, fake=True)
    res = rt.run_goal("mostra", planner="fake:callout", interactive=False)
    run_dir = Path(res["run_dir"])
    assert not (run_dir / "frames").exists()
    run = load_run(run_dir)
    assert all(s.get("frame") == "" for s in run["steps"])
