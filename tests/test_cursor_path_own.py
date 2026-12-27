from __future__ import annotations

import sys
import time

import pytest

from bemtevi.config import Config
from bemtevi.core import annotations as ann
from bemtevi.core import background as bg_mod
from bemtevi.core import cursor_hide as ch
from bemtevi.core.annotations import CursorPath
from bemtevi.core.executor import Executor
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.hooks import NullMonitor
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.types import Mode


class RecHUD(NullHUD):
    def __init__(self):
        super().__init__()
        self.calls: list[tuple[list[dict], float]] = []

    def annotate(self, items, ttl_s: float = 2.5) -> None:
        self.calls.append(([dict(i) for i in items], float(ttl_s)))

    def items(self, kind: str) -> list[dict]:
        return [it for items, _ttl in self.calls for it in items if it.get("kind") == kind]


class RealPointerFake(FakeDesktop):
    real_pointer = True

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fail_bg_drag = False

    def drag_background(self, hwnd, x1, y1, x2, y2, abort_check=None):
        if self.fail_bg_drag:
            self.calls.append(("bg_drag_attempt", int(hwnd), int(x1), int(y1)))
            return False, "background: arrasto não suportado nesta janela (WinUI/Paint)"
        return super().drag_background(hwnd, x1, y1, x2, y2, abort_check)


# ---------------------------------------------------------------------------
# Pure CursorPath
# ---------------------------------------------------------------------------

def test_cursor_path_lead_then_polyline_and_exact_end():
    p = CursorPath((0.0, 0.0), [(100.0, 0.0), (200.0, 0.0)], 300, lead_ms=100, started_at=10.0)
    assert p.position(9.0) == (0.0, 0.0)
    assert p.position(10.0) == (0.0, 0.0)
    lead_mid = p.position(10.05)
    assert 0.0 < lead_mid[0] < 100.0
    at_start = p.position(10.1)
    assert abs(at_start[0] - 100.0) < 1e-6
    path_mid = p.position(10.2)
    assert 100.0 < path_mid[0] < 200.0
    assert p.position(10.3) == (200.0, 0.0)
    assert p.done(10.3) and not p.done(10.2)
    assert p.end == (200.0, 0.0)
    assert 0.0 < p.progress(10.15) < 1.0 and p.progress(10.3) == 1.0


def test_cursor_path_without_lead_and_edge_cases():
    p = CursorPath((50.0, 50.0), [(150.0, 50.0), (150.0, 150.0)], 200, lead_ms=0, started_at=1.0)
    assert p.position(1.0) == (50.0, 50.0)
    mid = p.position(1.05)
    assert 50.0 <= mid[0] <= 150.0 and 50.0 <= mid[1] <= 150.0
    lin = CursorPath((0.0, 0.0), [(100.0, 0.0)], 200, started_at=0.0, profile="linear")
    assert abs(lin.position(0.05)[0] - 25.0) < 1e-6
    assert abs(lin.position(0.10)[0] - 50.0) < 1e-6
    empty = CursorPath((5.0, 6.0), [], 100, started_at=0.0)
    assert empty.position(0.01) == (5.0, 6.0) and empty.done(0.01)
    snap = CursorPath((0.0, 0.0), [(10.0, 10.0)], 0, started_at=0.0)
    assert snap.position(0.0) == (10.0, 10.0) and snap.done(0.0)
    bad = CursorPath((0.0, 0.0), [["x", 1], (10.0, 0.0)], 100, started_at=0.0)
    assert bad.end == (10.0, 0.0)


# ---------------------------------------------------------------------------
# AgentCursor.move_path (Tk real window, single persistent Toplevel)
# ---------------------------------------------------------------------------

def test_agent_cursor_move_path_animates_polyline_in_single_window():
    tk = pytest.importorskip("tkinter")
    root = None
    last = None
    for attempt in range(6):
        try:
            root = tk.Tk()
            root.withdraw()
            break
        except Exception as exc:
            last = exc
            time.sleep(0.02 * (attempt + 1))
    if root is None:
        pytest.skip(f"Tk sem display: {last!r}")
    layer = ann.AnnotationLayer(root, tk)
    try:
        layer.show([{
            "kind": "cursor_path", "points": [[110, 90], [180, 130]],
            "from_x": 30, "from_y": 40, "ms": 50, "lead_ms": 20,
        }])
        sprite = layer.cursor_sprite
        assert sprite is not None and sprite.win is not None
        assert sprite.moves == 1
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            root.update()
            if sprite.pos == (180.0, 130.0) and sprite._glide is None:
                break
            time.sleep(0.003)
        assert sprite.pos == (180.0, 130.0)
        assert sprite.frames > 0
        layer.show([{"kind": "cursor", "x": 60, "y": 70, "ms": 30}])
        assert sprite.pos[0] < 180.0 and sprite.win is not None
    finally:
        try:
            layer.destroy()
        except Exception:
            pass
        try:
            root.destroy()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Hidden system pointer + own-cursor drawing
# ---------------------------------------------------------------------------

def test_system_cursor_hide_context_is_reentrant_and_restores(monkeypatch):
    events: list[str] = []
    monkeypatch.setattr(ch, "_ORIG_HIDE", lambda: events.append("hide") or True)
    monkeypatch.setattr(ch, "_ORIG_RESTORE", lambda: events.append("restore"))
    if sys.platform != "win32":
        pytest.skip("hide_system_cursor é no-op fora do Windows")
    with ch.hide_system_cursor():
        with ch.hide_system_cursor():
            assert events == ["hide"]
        assert events == ["hide"]
    assert events == ["hide", "restore"]

    # Exception inside still restores once.
    events.clear()
    with pytest.raises(RuntimeError):
        with ch.hide_system_cursor():
            raise RuntimeError("boom")
    assert events == ["hide", "restore"]


def test_foreground_drag_uses_cursor_path_and_hides_os_pointer(monkeypatch):
    events: list[str] = []
    monkeypatch.setattr(ch, "_ORIG_HIDE", lambda: events.append("hide") or True)
    monkeypatch.setattr(ch, "_ORIG_RESTORE", lambda: events.append("restore"))
    if sys.platform != "win32":
        pytest.skip("comportamento de esconder cursor só no Windows")
    cfg = Config()
    cfg.set("safety.human_quiet_ms", 0)
    desk = RealPointerFake()
    hud = RecHUD()
    ex = Executor(desk, PolicyEngine(cfg), cfg, hud, NullMonitor())
    obs = desk.observe(include_image=False)
    _d, res = ex.execute(parse_line("drag 10 20 300 400"), obs, Mode.AUTO, background=False)
    assert res.ok and ("drag", 10, 20, 300, 400) in desk.calls
    paths = hud.items("cursor_path")
    assert len(paths) == 1 and paths[0]["points"] == [[10, 20], [300, 400]]
    assert paths[0]["lead_ms"] >= 20 and paths[0]["ms"] > paths[0]["lead_ms"]
    assert events == ["hide", "restore"]
    assert ex._physical_actions == 0


def test_own_lane_drag_fallback_to_paint_hides_pointer_and_animates_path(monkeypatch):
    events: list[str] = []
    monkeypatch.setattr(ch, "_ORIG_HIDE", lambda: events.append("hide") or True)
    monkeypatch.setattr(ch, "_ORIG_RESTORE", lambda: events.append("restore"))
    if sys.platform != "win32":
        pytest.skip("comportamento de esconder cursor só no Windows")
    cfg = Config()
    cfg.set("safety.human_quiet_ms", 0)
    desk = RealPointerFake()
    desk.fail_bg_drag = True
    hud = RecHUD()
    ex = Executor(desk, PolicyEngine(cfg), cfg, hud, NullMonitor())
    obs = desk.observe(include_image=False)
    for fallback in ("never", "auto", "unexpected", True):
        cfg.set("desktop.own_cursor_fallback", fallback)
        _d, refused = ex.execute(parse_line("drag 100 120 220 240"), obs, Mode.AUTO)
        assert not refused.ok and "adiado" in refused.detail
        assert not events and not hud.items("cursor_path") and ex._physical_actions == 0
        assert all(c[0] == "bg_drag_attempt" for c in desk.calls)
    cfg.set("desktop.own_cursor_fallback", "always")
    _d, res = ex.execute(parse_line("drag 100 120 220 240"), obs, Mode.AUTO)
    assert res.ok and "cursor emprestado" in res.detail
    assert ("bg_drag_attempt", 101, 100, 120) in desk.calls
    assert ("drag", 100, 120, 220, 240) in desk.calls
    paths = hud.items("cursor_path")
    assert len(paths) == 1 and paths[0]["points"] == [[100, 120], [220, 240]]
    assert events == ["hide", "restore"]
    assert ex._physical_actions == 0
    assert ex._agent_cursor == (220.0, 240.0)


def test_paint_winui_drag_background_refuses_fast(monkeypatch):
    monkeypatch.setattr(bg_mod, "IS_WINDOWS", True)
    monkeypatch.setattr(bg_mod, "_winui_content_window", lambda hwnd: True)
    calls = []
    monkeypatch.setattr(bg_mod, "_sendmsg", lambda *a, **k: calls.append(a) or True)
    ok, detail = bg_mod.drag_background(101, 10, 10, 50, 50)
    assert ok is False and "WinUI/Paint" in detail
    assert calls == []
