from __future__ import annotations

from bemtevi.config import Config
from bemtevi.core.executor import Executor
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.hooks import NullMonitor
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.types import Mode


class RecHUD(NullHUD):
    def __init__(self, answers=None):
        super().__init__(answers=answers)
        self.calls: list[tuple[list[dict], float]] = []

    def annotate(self, items, ttl_s: float = 2.5) -> None:
        self.calls.append(([dict(i) for i in items], float(ttl_s)))

    def kinds(self) -> list[str]:
        return [str(it.get("kind")) for items, _ in self.calls for it in items]

    def items(self, kind: str) -> list[dict]:
        return [it for items, _ in self.calls for it in items if it.get("kind") == kind]


def _env(**cfg_overrides):
    cfg = Config()
    for k, v in cfg_overrides.items():
        cfg.set(k, v)
    desk = FakeDesktop()
    hud = RecHUD(answers=[True, True])
    ex = Executor(desk, PolicyEngine(cfg), cfg, hud, NullMonitor())
    obs = desk.observe(include_image=False)
    return cfg, desk, hud, ex, obs


def test_point_and_callout_emit_gliding_agent_cursor_in_auto_mode():
    _cfg, _desk, hud, ex, obs = _env()  # overlay.cursor = "auto" by default
    ex.execute(parse_line('point #3 "aqui"'), obs, Mode.REVIEW)
    cursors = hud.items("cursor")
    assert len(cursors) == 1
    c = cursors[0]
    assert (c["x"], c["y"]) == (1040, 637)  # center of #3 Salvar
    assert c["label"] == "bemtevi" and c["ms"] >= 0 and "from_x" in c and "from_y" in c
    # the cursor glides in first (separate annotation call), then the point bubble appears
    assert hud.kinds()[:2] == ["cursor", "point"]
    ex.execute(parse_line('callout #4 "olha o botão"'), obs, Mode.GUIDE)
    callout_cur = [c for c in hud.items("cursor") if (c["x"], c["y"]) == (1145, 637)]
    assert callout_cur and callout_cur[0]["label"] == "bemtevi"
    # guide mode never acts but still glides the cursor to explain
    assert not any(c[0] in ("click", "bg_click") for c in _desk.calls)


def test_overlay_cursor_off_disables_the_sprite():
    _cfg, _desk, hud, ex, obs = _env(**{"overlay.cursor": "off", "desktop.background": True})
    ex.execute(parse_line('point #3 "aqui"'), obs, Mode.REVIEW)
    ex.execute(parse_line("click #3"), obs, Mode.AUTO)
    assert hud.items("cursor") == []
    assert any(c[0] == "bg_click" for c in _desk.calls)


def test_background_click_emits_cursor_before_action_and_always_mode_in_foreground():
    cfg, desk, hud, ex, obs = _env(**{"desktop.background": True})
    ex.execute(parse_line("click #3"), obs, Mode.AUTO)
    cur = hud.items("cursor")
    assert len(cur) == 1 and (cur[0]["x"], cur[0]["y"]) == (1040, 637)
    assert cur[0]["from_x"] == 640 and cur[0]["from_y"] == 360  # FakeDesktop.cursor_pos()
    assert hud.kinds().index("cursor") == 0  # emitted before the halo/ring feedback
    assert any(c[0] == "bg_click" and c[2:4] == (1040, 637) for c in desk.calls)

    # default "auto" in foreground does not draw the overlay sprite (the real pointer travels)
    _cfg, _desk, hud2, ex2, obs2 = _env(**{"desktop.background": False})
    ex2.execute(parse_line("click #3"), obs2, Mode.AUTO)
    assert hud2.items("cursor") == []
    # "always" draws it even in foreground
    _cfg, _desk, hud3, ex3, obs3 = _env(**{"desktop.background": False, "overlay.cursor": "always"})
    ex3.execute(parse_line("click #3"), obs3, Mode.AUTO)
    assert len(hud3.items("cursor")) == 1
    # typing into an element in background mode also glides the cursor there
    _cfg, _desk, hud4, ex4, obs4 = _env(**{"desktop.background": True})
    ex4.execute(parse_line('type #2 "oi"'), obs4, Mode.AUTO)
    assert hud4.items("cursor") and (hud4.items("cursor")[0]["x"], hud4.items("cursor")[0]["y"]) == (640, 355)


def test_smooth_move_uses_eased_curved_pointer_path(monkeypatch):
    from bemtevi.core import act

    pts: list[tuple[int, int]] = []
    monkeypatch.setattr(act, "get_cursor_pos", lambda: (0, 0))
    monkeypatch.setattr(act, "mouse_move_abs", lambda x, y: pts.append((int(x), int(y))))
    monkeypatch.setattr(act, "_begin_1ms", lambda: None)
    monkeypatch.setattr(act, "_end_1ms", lambda: None)
    monkeypatch.setattr(act, "_wait_until", lambda target: None)

    assert act.smooth_move(200, 100, 60) is True
    assert pts[-1] == (200, 100) and len(pts) >= 4
    # ease-in: the first frame covers far less than a linear path would
    assert 0 < pts[0][0] < 20
    # the path bows off the straight line instead of moving in a rigid diagonal
    assert any(abs(y - x / 2) >= 2 for x, y in pts[:-1])
    # physical takeover aborts mid-flight without snapping to the target
    pts.clear()
    assert act.smooth_move(200, 100, 60, abort_check=lambda: len(pts) >= 2) is False
    assert pts[-1] != (200, 100)


def test_harness_context_summary_and_compact_mode():
    from bemtevi.popup import PopupChat

    p = object.__new__(PopupChat)
    p.cfg = Config()
    p.engine = "opencode"
    p.cwd = r"D:\Skydive for Hermes"
    p.hermes_home = ""
    p.oc_session = None
    p.hermes_session = None
    p.expanded = False
    assert p._context_summary() == "OpenCode · Skydive for Hermes · sessão nova"
    assert p._context_detail(full=True) == r"D:\Skydive for Hermes · sessão nova"
    assert p._should_expand_on_send() is False
    p.oc_session = "ses_d64ebbd72ffead7MwikhB9keH0"
    assert p._context_summary() == "OpenCode · Skydive for Hermes · ses_d64ebbd7…"
    p.engine = "hermes"
    p.hermes_home = r"C:\Users\X\AppData\Local\hermes\profiles\operator"
    summary = p._context_summary()
    assert summary.startswith("Hermes · Skydive for Hermes · operator · ")
    p.engine = "dive"
    assert p._should_expand_on_send() is True
    p.engine = "opencode"
    p.cfg.set("popup.harness_compact", False)
    assert p._should_expand_on_send() is True
