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
    assert "label" not in c and c["ms"] >= 0 and "from_x" in c and "from_y" in c
    # the cursor glides in first (separate annotation call), then the point bubble appears
    assert hud.kinds()[:2] == ["cursor", "point"]
    ex.execute(parse_line('callout #4 "olha o botão"'), obs, Mode.GUIDE)
    callout_cur = [c for c in hud.items("cursor") if (c["x"], c["y"]) == (1145, 637)]
    assert callout_cur and "label" not in callout_cur[0]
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
    assert hud.kinds() == ["cursor"]  # cursor glide only: no halo/ring/wave/label feedback
    assert any(c[0] == "bg_click" and c[2:4] == (1040, 637) for c in desk.calls)

    # classic foreground (own_cursor off, auto) does not draw the overlay sprite (the real pointer travels)
    _cfg, _desk, hud2, ex2, obs2 = _env(**{"desktop.background": False, "desktop.own_cursor": False})
    ex2.execute(parse_line("click #3"), obs2, Mode.AUTO)
    assert hud2.items("cursor") == []
    # "always" draws it even in foreground
    _cfg, _desk, hud3, ex3, obs3 = _env(
        **{"desktop.background": False, "desktop.own_cursor": False, "overlay.cursor": "always"}
    )
    ex3.execute(parse_line("click #3"), obs3, Mode.AUTO)
    assert len(hud3.items("cursor")) == 1
    # typing into an element in background mode also glides the cursor there
    _cfg, _desk, hud4, ex4, obs4 = _env(**{"desktop.background": True})
    ex4.execute(parse_line('type #2 "oi"'), obs4, Mode.AUTO)
    assert hud4.items("cursor") and (hud4.items("cursor")[0]["x"], hud4.items("cursor")[0]["y"]) == (640, 355)


def test_agent_cursor_continues_from_its_own_last_position():
    _cfg, desk, hud, ex, obs = _env()
    assert ex._agent_cursor is None

    _d, res = ex.execute(parse_line("click #3"), obs, Mode.AUTO)  # Salvar (1040, 637)
    assert res.ok and ex._agent_cursor == (1040.0, 637.0)
    first = hud.items("cursor")[-1]
    assert (first["from_x"], first["from_y"]) == (640.0, 360.0)  # first move starts at the human pointer
    assert desk.cursor == (640, 360)  # own lane never moved the physical pointer

    _d, res = ex.execute(parse_line("click #2"), obs, Mode.AUTO)  # Editor (640, 355)
    second = hud.items("cursor")[-1]
    assert res.ok and (second["x"], second["y"]) == (640, 355)
    assert (second["from_x"], second["from_y"]) == (1040.0, 637.0)  # not the human pointer (640, 360)
    assert ex._agent_cursor == (640.0, 355.0)


def test_cursor_move_ms_uses_agent_position_not_human_pointer():
    cfg, desk, _hud, ex, obs = _env()
    ex.execute(parse_line("click #3"), obs, Mode.AUTO)  # agent at (1040, 637), human pointer still (640, 360)
    assert desk.cursor == (640, 360)

    near_ms = ex._cursor_move_ms(1050, 637)  # 10px from the agent cursor
    fresh = Executor(desk, PolicyEngine(cfg), cfg, RecHUD(), NullMonitor())  # no agent position yet -> human pointer
    far_ms = fresh._cursor_move_ms(1050, 637)
    assert near_ms < far_ms
    assert ex._cursor_move_ms(1050, 637) == near_ms


def test_cursor_move_ms_fitts_uses_distance_target_size_and_speed_profile():
    cfg, _desk, _hud, ex, obs = _env()
    ex.execute(parse_line("click #3"), obs, Mode.AUTO)  # agent at (1040, 637)

    near = ex._cursor_move_ms(1050, 637)  # 10 px
    far = ex._cursor_move_ms(1400, 637)  # 360 px
    assert 65 <= near < far <= 160

    # Wider targets are faster to hit at the same distance; tiny targets clamp at 24 px.
    narrow = ex._cursor_move_ms(1080, 637, 24, 24)  # 40 px, target 24x24
    wide = ex._cursor_move_ms(1080, 637, 120, 60)  # 40 px, target 120x60 -> W=60
    assert 65 <= wide < narrow <= 160
    assert ex._cursor_move_ms(1080, 637, 10, 10) == narrow
    # No element rect -> 32 px default target.
    assert ex._cursor_move_ms(1080, 637) == ex._cursor_move_ms(1080, 637, 32, 32)

    # Speed profiles still scale cursor durations.
    fast = ex._cursor_move_ms(1080, 637, 120, 60)
    cfg.set("speed.profile", "slow")
    slow = ex._cursor_move_ms(1080, 637, 120, 60)
    cfg.set("speed.profile", "fast")
    assert slow > fast


def test_cursor_press_flag_and_callsite_target_dimensions(monkeypatch):
    _cfg, _desk, hud, ex, obs = _env()
    seen: list[tuple] = []
    orig = ex._cursor_move_ms

    def spy(x, y, target_w=None, target_h=None):
        seen.append((int(x), int(y), target_w, target_h))
        return orig(x, y, target_w, target_h)

    monkeypatch.setattr(ex, "_cursor_move_ms", spy)

    # Clicks (left/double/right) request the press pulse and pass the element rect (Salvar 80x45).
    for line in ("click #3", "double #3", "right #3"):
        hud.calls.clear()
        seen.clear()
        _d, res = ex.execute(parse_line(line), obs, Mode.AUTO)
        assert res.ok
        cur = hud.items("cursor")
        assert len(cur) == 1 and cur[0]["press"] is True
        assert seen == [(1040, 637, 80.0, 45.0)]

    # Type passes the field rect (Editor 1120x490) and does not press.
    hud.calls.clear()
    seen.clear()
    _d, res = ex.execute(parse_line('type #2 "oi"'), obs, Mode.AUTO)
    assert res.ok
    cur = hud.items("cursor")
    assert len(cur) == 1 and cur[0]["press"] is False
    assert seen == [(640, 355, 1120.0, 490.0)]

    # Move without ref uses the 32 px default and does not press.
    hud.calls.clear()
    seen.clear()
    _d, res = ex.execute(parse_line("move 300 200"), obs, Mode.AUTO)
    assert res.ok
    cur = hud.items("cursor")
    assert len(cur) == 1 and cur[0]["press"] is False
    assert seen == [(300, 200, None, None)]

    # Annotations pass the referenced element rect (point #3 = 80x45, callout #2 = 1120x490).
    hud.calls.clear()
    seen.clear()
    _d, res = ex.execute(parse_line('point #3 "aqui"'), obs, Mode.REVIEW)
    assert res.ok
    cur = hud.items("cursor")
    assert len(cur) == 1 and cur[0]["press"] is False
    assert seen == [(1040, 637, 80.0, 45.0)]

    hud.calls.clear()
    seen.clear()
    _d, res = ex.execute(parse_line('callout #2 "olha"'), obs, Mode.REVIEW)
    assert res.ok
    cur = hud.items("cursor")
    assert len(cur) == 1 and cur[0]["press"] is False
    assert seen == [(640, 355, 1120.0, 490.0)]

    # Scroll and drag have no element rect -> default 32 px, no press.
    hud.calls.clear()
    seen.clear()
    _d, res = ex.execute(parse_line("scroll 640 360 0 3"), obs, Mode.AUTO)
    assert res.ok
    cur = hud.items("cursor")
    assert len(cur) == 1 and cur[0]["press"] is False
    assert seen == [(640, 360, None, None)]

    hud.calls.clear()
    seen.clear()
    _d, res = ex.execute(parse_line("drag 10 20 300 400"), obs, Mode.AUTO)
    assert res.ok
    paths = hud.items("cursor_path")
    assert len(paths) == 1 and paths[0]["press"] is False
    assert paths[0]["points"] == [[10, 20], [300, 400]]
    assert paths[0]["lead_ms"] >= 20 and paths[0]["ms"] > paths[0]["lead_ms"]
    assert seen == []  # drag paths use the polyline cursor path, not two single glides


def test_own_lane_move_and_drag_keep_cursor_continuity():
    _cfg, desk, hud, ex, obs = _env()

    ex.execute(parse_line("click #3"), obs, Mode.AUTO)
    hud.calls.clear()

    _d, res = ex.execute(parse_line("move 300 200"), obs, Mode.AUTO)
    assert res.ok and ex._agent_cursor == (300.0, 200.0)
    cur = hud.items("cursor")
    assert len(cur) == 1 and (cur[0]["from_x"], cur[0]["from_y"]) == (1040.0, 637.0)
    assert (cur[0]["x"], cur[0]["y"]) == (300, 200) and "label" not in cur[0]

    # next click leaves from where the own cursor stopped, not from the untouched human pointer
    hud.calls.clear()
    ex.execute(parse_line("click #2"), obs, Mode.AUTO)
    cur = hud.items("cursor")
    assert cur and (cur[0]["from_x"], cur[0]["from_y"]) == (300.0, 200.0)

    # drag: the own cursor follows a single polyline path from its previous position through
    # the stroke start to the release point (no jump, no labels)
    hud.calls.clear()
    _d, res = ex.execute(parse_line("drag 10 20 300 400"), obs, Mode.AUTO)
    assert res.ok and desk.cursor == (640, 360)
    paths = hud.items("cursor_path")
    assert len(paths) == 1 and "label" not in paths[0]
    assert (paths[0]["from_x"], paths[0]["from_y"]) == (640.0, 355.0)
    assert paths[0]["points"] == [[10, 20], [300, 400]]
    assert paths[0]["lead_ms"] >= 20 and paths[0]["ms"] > paths[0]["lead_ms"]
    assert ex._agent_cursor == (300.0, 400.0)

    hud.calls.clear()
    ex.execute(parse_line("click #2"), obs, Mode.AUTO)
    cur = hud.items("cursor")
    assert cur and (cur[0]["from_x"], cur[0]["from_y"]) == (300.0, 400.0)


def test_agent_cursor_position_survives_overlay_disabled():
    cfg, _desk, hud, ex, obs = _env(**{"overlay.cursor": "off"})
    ex.execute(parse_line("click #3"), obs, Mode.AUTO)
    assert hud.items("cursor") == []
    assert ex._agent_cursor == (1040.0, 637.0)

    cfg.set("overlay.cursor", "auto")
    ex.execute(parse_line('point #2 "campo"'), obs, Mode.REVIEW)
    cur = hud.items("cursor")
    assert len(cur) == 1 and (cur[0]["x"], cur[0]["y"]) == (640, 355)
    assert (cur[0]["from_x"], cur[0]["from_y"]) == (1040.0, 637.0)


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
    p.cwd = r"D:\Projeto de exemplo"
    p.hermes_home = ""
    p.oc_session = None
    p.hermes_session = None
    p.expanded = False
    assert p._context_summary() == "OpenCode · Projeto de exemplo · sessão nova"
    assert p._context_detail(full=True) == r"D:\Projeto de exemplo · sessão nova"
    assert p._should_expand_on_send() is False
    p.oc_session = "ses_1234abcd000000000000000000"
    assert p._context_summary() == "OpenCode · Projeto de exemplo · ses_1234abcd…"
    p.engine = "hermes"
    p.hermes_home = r"C:\Users\X\AppData\Local\hermes\profiles\operator"
    summary = p._context_summary()
    assert summary.startswith("Hermes · Projeto de exemplo · operator · ")
    p.engine = "dive"
    assert p._should_expand_on_send() is True
    p.engine = "opencode"
    p.cfg.set("popup.harness_compact", False)
    assert p._should_expand_on_send() is True


def test_own_cursor_lane_handles_clicks_moves_and_typing_without_physical_pointer():
    cfg, desk, hud, ex, obs = _env()  # desktop.own_cursor defaults to true
    assert cfg.get("desktop.own_cursor") is True
    assert ex._lane() == "own"

    # Click: goes through the own-cursor (background) lane, glides the yellow sprite, never calls click.
    _d, res = ex.execute(parse_line("click #3"), obs, Mode.AUTO)
    assert res.ok and ("bg_click", 101, 1040, 637, "left", 1) in desk.calls
    assert not any(c[0] == "click" for c in desk.calls)
    cur = hud.items("cursor")
    assert cur and (cur[-1]["x"], cur[-1]["y"]) == (1040, 637) and "label" not in cur[-1]

    # Move: only the agent cursor moves; the human pointer is untouched.
    desk.calls.clear()
    hud.calls.clear()
    _d, res = ex.execute(parse_line("move 300 200"), obs, Mode.AUTO)
    assert res.ok and res.detail == "cursor próprio movido"
    assert not any(c[0] == "move" for c in desk.calls)
    cur = hud.items("cursor")
    assert cur and (cur[-1]["x"], cur[-1]["y"]) == (300, 200) and "label" not in cur[-1]

    # Keys and text stay scoped to the target even on one monitor.
    desk.calls.clear()
    _d, res = ex.execute(parse_line('type #2 "oi"'), obs, Mode.AUTO)
    assert res.ok and "2 caracteres" in res.detail
    assert ("bg_type", 101, "oi", 2) in desk.calls and desk.text == "oi"
    assert not any(c[0] in {"click", "focus", "type", "bg_click"} for c in desk.calls)

    desk.calls.clear()
    _d, res = ex.execute(parse_line("press ctrl+s"), obs, Mode.AUTO)
    assert res.ok and ("bg_press", 101, "ctrl+s") in desk.calls and not any(c[0] == "press" for c in desk.calls)
    desk.calls.clear()
    _d, res = ex.execute(parse_line('type "ok"'), obs, Mode.AUTO)
    assert res.ok and any(c[0] == "bg_type" for c in desk.calls) and not any(c[0] == "type" for c in desk.calls)


def test_own_cursor_fallback_borrows_and_restores_the_human_pointer():
    class NoBgDesktop(FakeDesktop):
        def click_background(self, hwnd, x, y, button="left", count=1, element=None, abort_check=None):
            self.calls.append(("bg_attempt", int(x), int(y)))
            return False, "sem suporte a background neste app"

        def drag_background(self, hwnd, x1, y1, x2, y2, abort_check=None):
            self.calls.append(("bg_drag_attempt", int(x1), int(y1)))
            return False, "sem suporte a background neste app"

        def scroll_background(self, hwnd, x, y, dx, dy):
            self.calls.append(("bg_scroll_attempt", int(x), int(y)))
            return False, "sem suporte a background neste app"

    cfg = Config()
    desk = NoBgDesktop()
    cfg.set("desktop.own_cursor_fallback", "always")
    desk.cursor = (111, 222)
    hud = RecHUD(answers=[True, True])
    ex = Executor(desk, PolicyEngine(cfg), cfg, hud, NullMonitor())
    obs = desk.observe(include_image=False)

    # Click fallback: background fails → snap/click/restore; the human's cursor position is put back.
    _d, res = ex.execute(parse_line("click #3"), obs, Mode.AUTO)
    assert res.ok and "cursor emprestado" in res.detail and "sem suporte" in res.detail
    assert ("bg_attempt", 1040, 637) in desk.calls and ("click", 1040, 637, "left", 1) in desk.calls
    assert ("set_cursor", 111, 222) in desk.calls and desk.cursor == (111, 222)

    # Drag fallback also restores the pointer after the drag.
    desk.calls.clear()
    _d, res = ex.execute(parse_line("drag 10 20 300 400"), obs, Mode.AUTO)
    assert res.ok and "cursor emprestado" in res.detail and ("drag", 10, 20, 300, 400) in desk.calls
    assert ("set_cursor", 111, 222) in desk.calls and desk.cursor == (111, 222)

    # Scroll fallback restores the pointer too.
    desk.calls.clear()
    _d, res = ex.execute(parse_line("scroll 640 360 0 3"), obs, Mode.AUTO)
    assert res.ok and "cursor emprestado" in res.detail and ("scroll", 640, 360, 0, 3) in desk.calls
    assert ("set_cursor", 111, 222) in desk.calls and desk.cursor == (111, 222)


def test_own_cursor_off_keeps_the_classic_foreground_lane():
    cfg, desk, hud, ex, obs = _env(**{"desktop.own_cursor": False})
    assert ex._lane() == "foreground"
    _d, res = ex.execute(parse_line("click #3"), obs, Mode.AUTO)
    assert res.ok and ("click", 1040, 637, "left", 1) in desk.calls and not any(c[0].startswith("bg_") for c in desk.calls)
    assert hud.items("cursor") == []


def test_mouse_takeover_follows_own_cursor_mode():
    from bemtevi.core.hooks import mouse_takeover_for_config

    assert mouse_takeover_for_config(Config()) is False  # own cursor: human mouse movement does not pause the agent
    cfg = Config()
    cfg.set("desktop.own_cursor", False)
    assert mouse_takeover_for_config(cfg) is True
    cfg3 = Config()
    cfg3.set("safety.takeover_on_mouse", True)
    assert mouse_takeover_for_config(cfg3) is True  # explicit override still pauses on mouse
    cfg4 = Config()
    cfg4.set("desktop.own_cursor", False)
    cfg4.set("safety.takeover_on_mouse", False)
    assert mouse_takeover_for_config(cfg4) is False


def test_actions_emit_no_automatic_visual_feedback_only_cursor():
    """Auto halo/ring/ripple/trail/scroll/key/type HUDs and cursor labels are retired."""
    for lane in ({}, {"desktop.background": True}):
        _cfg, _desk, hud, ex, obs = _env(**lane)
        for line in (
            "click #3", "double #3", "right #3", 'type #2 "oi"', "move 300 200",
            "scroll 640 360 0 3", "drag 10 20 300 400", "press ctrl+s",
        ):
            hud.calls.clear()
            _d, res = ex.execute(parse_line(line), obs, Mode.AUTO)
            assert res.ok, (lane, line)
            kinds = set(hud.kinds())
            assert kinds <= {"cursor", "cursor_path"}, (lane, line, kinds)
            for items, _ttl in hud.calls:
                for it in items:
                    assert "label" not in it
        # explicit model-requested annotations still render alongside the cursor glide
        hud.calls.clear()
        _d, res = ex.execute(parse_line('point #3 "Salvar"'), obs, Mode.REVIEW)
        assert res.ok and {"cursor", "point"} <= set(hud.kinds())
        hud.calls.clear()
        _d, res = ex.execute(parse_line('callout #2 "Editor"'), obs, Mode.REVIEW)
        assert res.ok and {"cursor", "callout"} <= set(hud.kinds())
        hud.calls.clear()
        _d, res = ex.execute(parse_line("clear"), obs, Mode.REVIEW)
        assert res.ok and hud.kinds() == []
        hud.calls.clear()
        _d, res = ex.execute(parse_line('circle #3 30'), obs, Mode.REVIEW)
        assert res.ok and hud.kinds() == ["cursor", "rect"]
