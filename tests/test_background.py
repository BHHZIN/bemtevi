from __future__ import annotations

from bemtevi.brain.loop import DiveRunner
from bemtevi.cli import build_parser
from bemtevi.config import Config
from bemtevi.core.executor import Executor
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.hooks import NullMonitor
from bemtevi.core.journal import new_run
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.types import Mode
from bemtevi.runtime import Runtime


class RecHUD(NullHUD):
    def __init__(self):
        super().__init__()
        self.annotations: list[tuple[list[dict], float]] = []

    def annotate(self, items, ttl_s: float = 2.5) -> None:
        self.annotations.append((items, ttl_s))

    def items(self) -> list[dict]:
        return [it for batch, _ttl in self.annotations for it in batch]


def _setup(cfg: Config | None = None, desk: FakeDesktop | None = None):
    cfg = cfg or Config()
    desk = desk or FakeDesktop()
    hud = RecHUD()
    ex = Executor(desk, PolicyEngine(cfg), cfg, hud, NullMonitor())
    obs = desk.observe(include_image=False)
    return ex, desk, hud, obs, cfg


def test_background_click_type_move_press_scroll_drag():
    ex, desk, hud, obs, _cfg = _setup()
    _d, res = ex.execute(parse_line("click #3"), obs, Mode.REVIEW, background=True)
    assert res.ok and res.detail == "fake background"
    assert ("bg_click", 101, 1040, 637, "left", 1) in desk.calls
    assert not any(c[0] == "click" for c in desk.calls)
    assert {it["kind"] for it in hud.items()} == {"cursor"}
    assert all("label" not in it for it in hud.items())

    desk.calls.clear()
    _d, res = ex.execute(parse_line('type #2 "olá"'), obs, Mode.REVIEW, background=True)
    assert res.ok and "fake background" in res.detail and "3 caracteres" in res.detail
    assert ("bg_type", 101, "olá", 2) in desk.calls and desk.text == "olá"
    assert not any(c[0] in ("type", "click") for c in desk.calls)
    assert {it["kind"] for it in hud.items()} == {"cursor"}  # no typing HUD

    desk.calls.clear()
    hud.annotations.clear()
    _d, res = ex.execute(parse_line("move 100 100"), obs, Mode.REVIEW, background=True)
    assert res.ok and res.detail == "background: cursor não movido"
    assert desk.calls == [] and hud.annotations == []

    _d, res = ex.execute(parse_line("press ctrl+s"), obs, Mode.REVIEW, background=True)
    assert res.ok and ("bg_press", 101, "ctrl+s") in desk.calls and not any(c[0] == "press" for c in desk.calls)
    assert hud.annotations == []  # no key-cap HUD

    _d, res = ex.execute(parse_line("scroll 640 360 0 3"), obs, Mode.REVIEW, background=True)
    assert res.ok and ("bg_scroll", 101, 640, 360, 0, 3) in desk.calls
    assert not any(c[0] == "scroll" for c in desk.calls)
    assert hud.annotations == []  # no scroll HUD

    _d, res = ex.execute(parse_line("drag 10 20 300 400"), obs, Mode.REVIEW, background=True)
    assert res.ok and ("bg_drag", 101, 10, 20, 300, 400) in desk.calls
    assert not any(c[0] == "drag" for c in desk.calls)
    assert {it["kind"] for it in hud.items()} == {"cursor_path"}  # cursor path only, no trail


def test_background_click_element_coords_use_obs_mapping():
    ex, desk, _hud, obs, _cfg = _setup()
    # background click #3 passes the element to click_background and its center screen coords
    _d, res = ex.execute(parse_line("click #3"), obs, Mode.REVIEW, background=True)
    assert res.ok and res.target["label"] == "Salvar"


class NoBgDesktop(FakeDesktop):
    def click_background(self, hwnd, x, y, button="left", count=1, element=None, abort_check=None):
        self.calls.append(("bg_attempt", int(hwnd), int(x), int(y)))
        return False, "sem suporte a background neste app"


def test_background_no_fallback_fails_cleanly_and_fallback_uses_foreground():
    cfg = Config()
    cfg.set("desktop.background", True)
    desk = NoBgDesktop()
    hud = RecHUD()
    ex = Executor(desk, PolicyEngine(cfg), cfg, hud, NullMonitor())
    obs = desk.observe(include_image=False)
    _d, res = ex.execute(parse_line("click #3"), obs, Mode.REVIEW)
    assert not res.ok and res.detail == "sem suporte a background neste app"
    assert ("bg_attempt", 101, 1040, 637) in desk.calls
    assert not any(c[0] == "click" for c in desk.calls)
    assert not any(
        it.get("kind") in ("halo", "ring", "ripple", "trail", "scroll", "key", "type") for it in hud.items()
    )
    assert all("label" not in it for it in hud.items())

    cfg.set("desktop.background_fallback", True)
    desk.calls.clear()
    _d, res = ex.execute(parse_line("click #3"), obs, Mode.REVIEW)
    assert res.ok and "foreground (fallback)" in res.detail
    assert any(c[0] == "click" for c in desk.calls)


def test_explicit_background_false_overrides_config():
    cfg = Config()
    cfg.set("desktop.background", True)
    ex, desk, _hud, obs, _cfg = _setup(cfg)
    _d, res = ex.execute(parse_line("click #3"), obs, Mode.REVIEW, background=False)
    assert res.ok and any(c[0] == "click" for c in desk.calls) and not any(c[0] == "bg_click" for c in desk.calls)


class OneTurnProvider:
    spec, model, session_id = "test:one", "one", "ses_one"

    def __init__(self):
        self.last_stats = {}

    def stream_chat(self, messages, **_kw):
        yield 'click #3\n'
        yield 'done "ok"\n'


def test_dive_runner_background_mode_uses_background_actions(tmp_path):
    cfg = Config()
    desk = FakeDesktop()
    rt = Runtime(cfg, desktop=desk, hud=NullHUD(), headless=True, no_hooks=True, fake=True)
    journal = new_run(tmp_path / "runs", "bg-test", {"goal": "click", "mode": "review", "planner": "test:one"})
    runner = DiveRunner(
        "click", desktop=desk, executor=rt.executor, config=cfg, mode=Mode.REVIEW, provider=OneTurnProvider(),
        decider=None, journal=journal, hud=NullHUD(), max_turns=3, reactive=True, background_mode=True,
    )
    res = runner.run()
    assert res["status"] == "done"
    assert ("bg_click", 101, 1040, 637, "left", 1) in desk.calls
    assert not any(c[0] == "click" for c in desk.calls)


def test_cli_background_flags():
    p = build_parser()
    assert p.parse_args(["act", "click #1"]).background is None
    assert p.parse_args(["act", "--background", "click #1"]).background is True
    assert p.parse_args(["run", "--foreground", "oi"]).background is False
    assert p.parse_args(["popup", "--background"]).background is True
    assert p.parse_args(["popup", "--engine", "live"]).engine == "live"


def test_mcp_input_choice_is_local_and_does_not_persist(monkeypatch, tmp_path):
    from bemtevi import cli, mcp_server

    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    initial = Config()
    initial.set("desktop.background_fallback", True)
    initial.save()
    settings = []
    monkeypatch.setattr(mcp_server, "run_mcp", lambda **kw: settings.append(kw["config"]))
    for flags in ([], ["--background"], ["--foreground"]):
        cli.cmd_mcp(build_parser().parse_args(["mcp", *flags]))
    assert settings[0].get("desktop.own_cursor") is True
    assert settings[0].get("desktop.own_cursor_fallback") == "never"
    assert settings[1].get("desktop.background") is True
    assert settings[1].get("desktop.background_fallback") is False
    assert settings[2].get("desktop.own_cursor") is False
    assert settings[2].get("desktop.background") is False
    assert Config.load().get("desktop.own_cursor") is True
    assert Config.load().get("desktop.background_fallback") is True
