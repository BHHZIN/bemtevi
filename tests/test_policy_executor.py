from __future__ import annotations

from bemtevi.config import Config
from bemtevi.core.executor import Executor
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.hooks import NullMonitor
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import DRY_RUN_REASON, PolicyContext, PolicyEngine
from bemtevi.core.types import Mode, Verdict


def _env(mode=Mode.REVIEW, answers=None, desktop=None, monitor=None):
    cfg = Config()
    cfg.set("desktop.own_cursor", False)  # policy tests assert the classic foreground calls
    desk = desktop or FakeDesktop()
    hud = NullHUD(answers=answers)
    pol = PolicyEngine(cfg)
    ex = Executor(desk, pol, cfg, hud, monitor or NullMonitor())
    obs = desk.observe(include_image=False)
    return cfg, desk, hud, pol, ex, obs


def _eval(pol, cmd, obs, mode=Mode.REVIEW, **ctx_kw):
    return pol.evaluate(cmd, PolicyContext(mode=mode, observation=obs, **ctx_kw))


# ---------------------------------------------------------------------------
# policy
# ---------------------------------------------------------------------------

def test_risky_click_by_ref_and_by_coordinate():
    _cfg, desk, _hud, pol, _ex, obs = _env()
    d = _eval(pol, parse_line("click #4"), obs)
    assert d.verdict == Verdict.CONFIRM and "Enviar" in d.reason
    d = _eval(pol, parse_line("click #6"), obs)
    assert d.verdict == Verdict.CONFIRM
    # clicking at coordinates over the "Enviar" button resolves the element label
    d = _eval(pol, parse_line("click 1150 640"), obs)
    assert d.verdict == Verdict.CONFIRM and "Enviar" in d.reason
    # safe element allowed
    assert _eval(pol, parse_line("click #3"), obs).verdict == Verdict.ALLOW
    # right click on risky element also asks
    assert _eval(pol, parse_line("right #6"), obs).verdict == Verdict.CONFIRM


def test_auto_mode_skips_soft_confirmation_but_not_hard_blocks():
    _cfg, desk, _hud, pol, _ex, obs = _env()
    assert _eval(pol, parse_line("click #4"), obs, mode=Mode.AUTO).verdict == Verdict.ALLOW
    assert _eval(pol, parse_line("press alt+f4"), obs, mode=Mode.AUTO).verdict == Verdict.ALLOW
    assert _eval(pol, parse_line("type #5 \"x\""), obs, mode=Mode.AUTO).verdict == Verdict.DENY
    assert _eval(pol, parse_line("press ctrl+alt+delete"), obs, mode=Mode.AUTO).verdict == Verdict.DENY


def test_dry_run_and_guide_modes():
    _cfg, desk, _hud, pol, _ex, obs = _env()
    for line in ("click #3", "type \"oi\"", "press ctrl+s", "scroll 10 10 0 1", "open \"notepad\"", "move 1 2"):
        d = _eval(pol, parse_line(line), obs, mode=Mode.DRY_RUN)
        assert d.verdict == Verdict.DENY and d.reason == DRY_RUN_REASON
    for line in ('say "oi"', 'done "ok"', "point #3", "wait 10", "clear"):
        assert _eval(pol, parse_line(line), obs, mode=Mode.DRY_RUN).verdict == Verdict.ALLOW
    # guide never acts, only points/explains
    assert _eval(pol, parse_line("click #3"), obs, mode=Mode.GUIDE).verdict == Verdict.DENY
    assert _eval(pol, parse_line("scroll 1 1 0 1"), obs, mode=Mode.GUIDE).verdict == Verdict.DENY
    assert _eval(pol, parse_line("point #3 \"olha\""), obs, mode=Mode.GUIDE).verdict == Verdict.ALLOW
    assert _eval(pol, parse_line("circle #3"), obs, mode=Mode.GUIDE).verdict == Verdict.ALLOW


def test_denied_apps_and_elevation():
    _cfg, desk, _hud, pol, _ex, obs = _env()
    obs.foreground.process = "KeePassXC.exe"
    assert _eval(pol, parse_line("click #3"), obs).verdict == Verdict.DENY
    assert _eval(pol, parse_line('say "oi"'), obs).verdict == Verdict.ALLOW
    obs.foreground.process = "notepad.exe"
    d = _eval(pol, parse_line("click #3"), obs, target_elevated=True, self_elevated=False)
    assert d.verdict == Verdict.DENY and "elevada" in d.reason
    assert _eval(pol, parse_line("click #3"), obs, target_elevated=True, self_elevated=True).verdict == Verdict.ALLOW


def test_password_fields_are_blocked():
    _cfg, desk, _hud, pol, _ex, obs = _env()
    d = _eval(pol, parse_line('type #5 "segredo"'), obs)
    assert d.verdict == Verdict.DENY and "senha" in d.reason.lower()
    # focused password field blocks typing without a ref
    desk.focused_id = 5
    obs2 = desk.observe(include_image=False)
    d = _eval(pol, parse_line('type "segredo"'), obs2)
    assert d.verdict == Verdict.DENY
    # clicking the field is not typing; typing later is caught
    assert _eval(pol, parse_line("click #5"), obs).verdict == Verdict.ALLOW


def test_missing_ref_disabled_element_and_risky_keys():
    _cfg, desk, _hud, pol, _ex, obs = _env()
    d = _eval(pol, parse_line("click #99"), obs)
    assert d.verdict == Verdict.DENY and "#99" in d.reason
    obs.elements[2].enabled = False  # #3 Salvar
    assert _eval(pol, parse_line("click #3"), obs).verdict == Verdict.DENY
    obs.elements[2].enabled = True
    assert _eval(pol, parse_line("press alt+f4"), obs).verdict == Verdict.CONFIRM
    assert _eval(pol, parse_line("press ctrl+w"), obs).verdict == Verdict.CONFIRM
    assert _eval(pol, parse_line("press ctrl+s"), obs).verdict == Verdict.ALLOW
    assert _eval(pol, parse_line("press ctrl+alt+delete"), obs).verdict == Verdict.DENY
    assert _eval(pol, parse_line('open "keepassxc"'), obs).verdict == Verdict.DENY
    assert _eval(pol, parse_line('open "notepad"'), obs).verdict == Verdict.ALLOW


# ---------------------------------------------------------------------------
# executor
# ---------------------------------------------------------------------------

def test_confirm_denied_by_default_does_nothing():
    _cfg, desk, hud, _pol, ex, obs = _env()
    dec, res = ex.execute(parse_line("click #4"), obs, Mode.REVIEW)
    assert dec.verdict == Verdict.CONFIRM and res.denied and not res.ok
    assert desk.calls == []
    assert len(hud.confirmations) == 1 and "Enviar" in hud.confirmations[0]


def test_confirm_accepted_executes():
    _cfg, desk, hud, _pol, ex, obs = _env(answers=[True])
    dec, res = ex.execute(parse_line("click #4"), obs, Mode.REVIEW)
    assert res.ok and not res.denied
    assert ("click", 1145, 637, "left", 1) in desk.calls
    assert ("sent", "") in desk.calls


def test_dry_run_never_touches_desktop():
    _cfg, desk, _hud, _pol, ex, obs = _env()
    dec, res = ex.execute(parse_line("click #3"), obs, Mode.DRY_RUN)
    assert res.ok and res.dry_run and res.simulated
    assert res.detail.startswith("dry-run")
    assert desk.calls == []


def test_type_with_ref_and_plain():
    _cfg, desk, _hud, _pol, ex, obs = _env()
    res = ex.execute(parse_line('type #2 "olá"'), obs, Mode.REVIEW)[1]
    assert res.ok and desk.text == "olá"
    assert ("click", 640, 355, "left", 1) in desk.calls
    res = ex.execute(parse_line('type " tudo bem?"'), obs, Mode.REVIEW)[1]
    assert res.ok and desk.text == "olá tudo bem?"


def test_type_into_password_denied_never_calls_desktop():
    _cfg, desk, _hud, _pol, ex, obs = _env()
    res = ex.execute(parse_line('type #5 "segredo"'), obs, Mode.REVIEW)[1]
    assert res.denied and not res.ok
    assert desk.text == "" and not any(c[0] == "type" for c in desk.calls)


def test_click_ref_revalidation_failure():
    class Desk(FakeDesktop):
        def validate_element(self, hwnd, el):
            return False

    _cfg, desk, _hud, _pol, ex, obs = _env(desktop=Desk())
    res = ex.execute(parse_line("click #3"), obs, Mode.REVIEW)[1]
    assert not res.ok and "mudou" in res.detail
    assert desk.calls == []


def test_physical_takeover_aborts_action():
    class BusyMonitor(NullMonitor):
        def physical_activity_since(self, ts):
            return True

    cfg, desk, _hud, pol, _ex, _obs = _env()
    ex = Executor(desk, pol, cfg, NullHUD(), BusyMonitor())
    obs = desk.observe(include_image=False)
    res = ex.execute(parse_line("click #3"), obs, Mode.REVIEW)[1]
    assert not res.ok and "interrompida" in res.detail
    assert desk.calls == []


def test_annotations_map_coordinates_and_missing_ref():
    class RecHUD(NullHUD):
        def __init__(self):
            super().__init__()
            self.items = []

        def annotate(self, items, ttl_s=2.5):
            self.items.append((items, ttl_s))

    cfg = Config()
    desk = FakeDesktop()
    pol = PolicyEngine(cfg)
    hud = RecHUD()
    ex = Executor(desk, pol, cfg, hud, NullMonitor())
    obs = desk.observe(include_image=False)
    assert ex.execute(parse_line("circle 100 100 20"), obs, Mode.REVIEW)[1].ok
    assert hud.items[-1][0][0]["kind"] == "rect"
    assert (hud.items[-1][0][0]["l"], hud.items[-1][0][0]["t"], hud.items[-1][0][0]["r"], hud.items[-1][0][0]["b"]) == (80, 80, 120, 120)
    assert ex.execute(parse_line('point #4 "enviar"'), obs, Mode.REVIEW)[1].ok
    it = hud.items[-1][0][0]
    assert it["kind"] == "point" and it["x"] == 1145 and it["y"] == 637 and it["label"] == "enviar"
    assert ex.execute(parse_line("clear"), obs, Mode.REVIEW)[1].ok
    assert hud.items[-1][0] == []
    assert not ex.execute(parse_line("circle #99"), obs, Mode.REVIEW)[1].ok


def test_focus_open_wait_press_scroll_drag():
    _cfg, desk, _hud, _pol, ex, obs = _env()
    assert ex.execute(parse_line('focus "Demo"'), obs, Mode.REVIEW)[1].ok
    assert ("focus", 101) in desk.calls
    res = ex.execute(parse_line('focus "Inexistente"'), obs, Mode.REVIEW)[1]
    assert not res.ok and "não encontrada" in res.detail
    assert ex.execute(parse_line('open "notepad"'), obs, Mode.REVIEW)[1].ok
    assert desk.opened == ["notepad"]
    assert ex.execute(parse_line("wait 5"), obs, Mode.REVIEW)[1].ok
    assert ex.execute(parse_line("press ctrl+s"), obs, Mode.REVIEW)[1].ok
    assert ("press", "ctrl+s") in desk.calls
    assert ex.execute(parse_line("scroll 10 20 0 3"), obs, Mode.REVIEW)[1].ok
    assert ("scroll", 10, 20, 0, 3) in desk.calls
    assert ex.execute(parse_line("drag 1 2 3 4"), obs, Mode.REVIEW)[1].ok
    assert ("drag", 1, 2, 3, 4) in desk.calls


def test_invalid_observation_ref_on_coordinates_without_image():
    # observation without image still maps image coords (image_size is the scaled size)
    cfg, desk, _hud, _pol, ex, _obs = _env()
    obs = desk.observe(include_image=False)
    assert obs.image is None and obs.image_size == (1280, 720)
    res = ex.execute(parse_line("click 640 360"), obs, Mode.REVIEW)[1]
    assert res.ok and ("click", 640, 360, "left", 1) in desk.calls
