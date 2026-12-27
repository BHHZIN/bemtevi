from __future__ import annotations

import math
import os
import sys
import time

import pytest

from bemtevi.core import annotations as ann
from bemtevi.core.annotations import (
    AgentCursor,
    AnnotationLayer,
    CursorGlide,
    cursor_arc_point,
    fitts_duration_ms,
    minimum_jerk,
)


# --------------------------------------------------------------------------- pure helpers
def test_cursor_arc_point_eased_curved_and_exact_at_endpoints():
    start, end = (0.0, 0.0), (200.0, 100.0)
    assert cursor_arc_point(start, end, 0.0) == start
    assert cursor_arc_point(start, end, 1.0) == end
    assert cursor_arc_point(start, end, -1.0) == start
    assert cursor_arc_point(start, end, 2.0) == end

    # Minimum-jerk: early progress covers far less than a linear path.
    early = cursor_arc_point(start, end, 0.1)
    assert early[0] < 10.0  # linear would be 20
    late = cursor_arc_point(start, end, 0.9)
    assert late[0] > 170.0  # linear would be 180

    # Gentle perpendicular arc: midpoint bows off the straight line by a few pixels.
    mid = cursor_arc_point(start, end, 0.5)
    line_y = mid[0] * (end[1] / end[0])
    assert abs(mid[1] - line_y) > 3.0
    assert abs(mid[1] - line_y) <= 10.2  # capped bend (9 px along the perpendicular)

    # Degenerate start == end returns the point; explicit arc=0 is a straight line.
    assert cursor_arc_point((5, 5), (5, 5), 0.5) == (5.0, 5.0)
    straight_mid = cursor_arc_point(start, end, 0.5, arc=0.0)
    assert math.isclose(straight_mid[1], straight_mid[0] * 0.5, abs_tol=1e-9)


def test_minimum_jerk_is_bell_shaped_and_zero_velocity_at_endpoints():
    assert minimum_jerk(0.0) == 0.0 and minimum_jerk(1.0) == 1.0
    assert minimum_jerk(-1.0) == 0.0 and minimum_jerk(2.0) == 1.0
    assert math.isclose(minimum_jerk(0.5), 0.5, abs_tol=1e-12)

    # Monotonic over the whole interval and symmetric around the midpoint.
    samples = [minimum_jerk(i / 40.0) for i in range(41)]
    assert all(b >= a for a, b in zip(samples, samples[1:], strict=False))
    assert all(b > a for a, b in zip(samples[:40], samples[1:], strict=False))
    for t in (0.1, 0.25, 0.37):
        assert math.isclose(minimum_jerk(1.0 - t), 1.0 - minimum_jerk(t), abs_tol=1e-12)

    # Zero velocity at both endpoints, peak velocity near the middle.
    h = 1e-3
    v0 = (minimum_jerk(h) - minimum_jerk(0.0)) / h
    v1 = (minimum_jerk(1.0) - minimum_jerk(1.0 - h)) / h
    vm = (minimum_jerk(0.5 + h) - minimum_jerk(0.5 - h)) / (2.0 * h)
    assert abs(v0) < 1e-4 and abs(v1) < 1e-4
    assert vm > 1.8 and vm > v0 * 100

    # Default cursor path uses minimum-jerk; linear/classic profiles remain available.
    start, end = (0.0, 0.0), (200.0, 0.0)
    p_early = cursor_arc_point(start, end, 0.1, arc=0.0)
    assert math.isclose(p_early[0], 200.0 * minimum_jerk(0.1), abs_tol=1e-9)
    p_quarter = cursor_arc_point(start, end, 0.25, arc=0.0)
    assert math.isclose(p_quarter[0], 200.0 * minimum_jerk(0.25), abs_tol=1e-9)
    lin = cursor_arc_point(start, end, 0.25, arc=0.0, profile="linear")
    assert math.isclose(lin[0], 50.0, abs_tol=1e-9)
    classic = cursor_arc_point(start, end, 0.25, arc=0.0, profile="classic")
    assert 0.0 < classic[0] < 50.0
    # Unknown profile falls back to the human-fast default.
    assert cursor_arc_point(start, end, 0.25, arc=0.0, profile="nope") == p_quarter


def test_fitts_duration_scales_with_distance_target_size_and_speed():
    near = fitts_duration_ms(10)
    far = fitts_duration_ms(400)
    assert 65 <= near < far <= 260
    assert fitts_duration_ms(0) == 65
    assert fitts_duration_ms(10000) == 260

    # Default target is 32 px; explicit wider targets are faster to hit.
    assert fitts_duration_ms(100, 32) == fitts_duration_ms(100)
    narrow = fitts_duration_ms(100, 24)
    wide = fitts_duration_ms(100, 96)
    assert wide < fitts_duration_ms(100, 32) < narrow
    assert fitts_duration_ms(100, 5) == narrow  # target width clamped to >= 24 px
    assert fitts_duration_ms(100, -3) == fitts_duration_ms(100)

    # Speed multiplier applies after clamping; custom bounds respected.
    base = fitts_duration_ms(100, 32)
    assert 2 * base - 1 <= fitts_duration_ms(100, 32, speed=2.0) <= 2 * base + 1
    assert fitts_duration_ms(100, 32, min_ms=10, max_ms=120) == 120
    assert fitts_duration_ms(0, min_ms=60, max_ms=120) == 60
    assert fitts_duration_ms(100, 32, speed=0.0001, min_ms=65) == 1


def test_cursor_glide_is_time_based_and_retargets_from_current_position():
    g = CursorGlide((0.0, 0.0), (200.0, 0.0), 200, started_at=10.0)
    assert g.position(10.0) == (0.0, 0.0)
    assert g.position(9.0) == (0.0, 0.0)  # clamped before start
    assert not g.done(10.1)
    assert g.position(10.2) == (200.0, 0.0)
    assert g.done(10.2)

    # Mid-flight retarget starts exactly at the current interpolated position (no jump).
    mid_now = 10.1  # t = 0.5 -> midpoint with arc
    mid_pos = g.position(mid_now)
    new = g.retarget((320.0, 180.0), 100, now=mid_now)
    assert new.start == mid_pos
    assert new.position(mid_now) == mid_pos
    assert new.end == (320.0, 180.0)
    # Time-based: even if no frame was rendered in between, the target is reached on time.
    assert new.position(mid_now + 0.05) != mid_pos
    assert new.position(mid_now + 0.10) == (320.0, 180.0)
    assert new.done(mid_now + 0.10)

    # Zero duration / already-at-target glides resolve immediately.
    snap = CursorGlide((10.0, 20.0), (30.0, 40.0), 0, started_at=5.0)
    assert snap.position(5.0) == (30.0, 40.0) and snap.done(5.0)
    still = CursorGlide((7.0, 8.0), (7.0, 8.0), 50, started_at=0.0)
    assert still.position(10.0) == (7.0, 8.0)


def test_cursor_glide_profiles_and_retarget_keep_profile():
    g = CursorGlide((0.0, 0.0), (200.0, 0.0), 200, arc=0.0, started_at=10.0)
    assert g.profile == "human_fast"
    assert math.isclose(g.position(10.05)[0], 200.0 * minimum_jerk(0.25), abs_tol=1e-9)
    moved = g.retarget((300.0, 0.0), 100, now=10.05)
    assert moved.profile == "human_fast"
    assert moved.start == g.position(10.05)

    lin = CursorGlide((0.0, 0.0), (200.0, 0.0), 200, arc=0.0, started_at=10.0, profile="linear")
    assert math.isclose(lin.position(10.05)[0], 50.0, abs_tol=1e-9)
    classic = CursorGlide((0.0, 0.0), (200.0, 0.0), 200, arc=0.0, started_at=10.0, profile="classic")
    assert 0.0 < classic.position(10.05)[0] < 50.0
    assert classic.retarget((100.0, 0.0), 50, now=10.05).profile == "classic"


class _NoTk:
    def Toplevel(self, _root):
        raise RuntimeError("no display")


class _FakeRoot:
    def __init__(self):
        self.cancelled: list = []
        self.jobs: list = []

    def after(self, ms, fn):
        job = f"job-{len(self.jobs)}"
        self.jobs.append((job, ms, fn))
        return job

    def after_cancel(self, job):
        self.cancelled.append(job)


def test_agent_cursor_and_layer_survive_missing_display_and_bad_items():
    root = _FakeRoot()
    cursor = AgentCursor(root, _NoTk())
    cursor.move_to(120, 90, ms=40, from_x=10, from_y=10)
    assert cursor.win is None and cursor.pos == (120.0, 90.0)
    assert cursor.moves == 1
    cursor.hide()
    cursor.destroy()  # idempotent even without a window
    # Bad coordinates are ignored without raising or counting as a move.
    cursor.move_to("nope", None, ms=10)
    assert cursor.moves == 1

    layer = AnnotationLayer(root, _NoTk())
    layer.show(
        [
            {"kind": "cursor", "x": 50, "y": 60, "ms": 0, "label": "bemtevi"},
            "not-a-dict",
            {"kind": "cursor", "x": "bad", "y": 10},
            {"kind": "cursor", "x": 70, "y": 80, "ms": -5},
        ],
        ttl_s=1.0,
    )
    assert layer.cursor_sprite is not None
    assert layer.cursor_sprite.moves == 2
    assert layer.cursor_sprite.pos == (70.0, 80.0)
    assert layer.windows == [] and layer.jobs == []
    layer.clear()
    layer.destroy()


# --------------------------------------------------------------------------- Tk
def _tk_root():
    tk = pytest.importorskip("tkinter")
    last: Exception | None = None
    # Tk/Tcl initialization on Windows can intermittently fail to read its tcl library
    # right after a previous root was torn down; retry briefly before skipping.
    for attempt in range(6):
        try:
            root = tk.Tk()
            root.withdraw()
            return root, tk
        except Exception as exc:
            last = exc
            time.sleep(0.02 * (attempt + 1))
    pytest.skip(f"Tk sem display: {last!r}"[:200])


def _pump(root, predicate, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            root.update()
        except Exception:
            return False
        if predicate():
            return True
        time.sleep(0.002)
    return False


def _toplevels(root, tk):
    return [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]


def _pump_until_past(root, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        root.update()
        time.sleep(0.003)
    root.update()


def _arrived(cursor: AgentCursor, target: tuple[int, int]) -> bool:
    return cursor.pos == (float(target[0]), float(target[1])) and cursor._glide is None


def _assert_no_label_items(sprite: AgentCursor) -> None:
    assert sprite.label == ""
    cv = sprite.canvas
    if cv is None:  # Windows per-pixel-alpha layered window: no Tk canvas at all
        return
    assert cv.find_withtag("label") == ()
    texts = [cv.itemcget(i, "text") for i in cv.find_all() if cv.type(i) == "text"]
    assert texts == []


def test_persistent_cursor_single_toplevel_survives_ttl_and_chains_from_previous_target():
    root, tk = _tk_root()
    layer = AnnotationLayer(root, tk)
    try:
        assert layer.cursor_sprite is None
        first = (150, 130)
        layer.show(
            [{"kind": "cursor", "x": first[0], "y": first[1], "from_x": 40, "from_y": 45, "ms": 40, "label": "bemtevi"}],
            ttl_s=0.05,
        )
        sprite = layer.cursor_sprite
        assert isinstance(sprite, AgentCursor)
        win = sprite.win
        assert win is not None
        assert layer.windows == [] and layer.jobs == []
        assert _toplevels(root, tk) == [win]
        assert sprite.moves == 1
        assert sprite._glide.start == (40, 45)  # seeded by from_x/from_y
        assert sprite._pos == (40, 45)  # first placement before Tk handles the next frame

        assert _pump(root, lambda: _arrived(sprite, first))
        root.update()
        assert sprite.pos == (float(first[0]), float(first[1]))
        assert sprite.frames > 0
        # Window geometry puts the arrow hot spot at the target.
        assert abs(win.winfo_x() + ann.CURSOR_HX - first[0]) <= 2
        assert abs(win.winfo_y() + ann.CURSOR_HY - first[1]) <= 2

        # TTL expiry does not destroy or hide the cursor (it is not in the window group).
        _pump_until_past(root, 0.09)
        assert win.winfo_exists()
        assert str(win.state()) != "withdrawn"
        assert _arrived(sprite, first)
        assert layer.windows == [] and layer.jobs == []

        # Second target: same Toplevel, starts from previous target (not the human pointer 10,10).
        second = (320, 220)
        layer.show(
            [{"kind": "cursor", "x": second[0], "y": second[1], "from_x": 10, "from_y": 10, "ms": 40, "label": "clique em Salvar"}]
        )
        assert sprite.win is win
        assert _toplevels(root, tk) == [win]
        assert sprite.moves == 2
        assert sprite._glide.start == first
        _assert_no_label_items(sprite)  # labels are ignored and never drawn
        assert _pump(root, lambda: _arrived(sprite, second))
        root.update()
        assert sprite.pos == (float(second[0]), float(second[1]))
        assert win.winfo_exists() and _toplevels(root, tk) == [win]

        # Third target: still the same window; empty label changes nothing visually.
        third = (210, 290)
        layer.show(
            [{"kind": "cursor", "x": third[0], "y": third[1], "from_x": 99, "from_y": 99, "ms": 40, "label": ""}]
        )
        assert sprite.win is win and sprite.moves == 3
        assert sprite._glide.start == second
        _assert_no_label_items(sprite)
        assert _pump(root, lambda: _arrived(sprite, third))
        root.update()
        assert sprite.pos == (float(third[0]), float(third[1]))
        assert _toplevels(root, tk) == [win]
    finally:
        layer.destroy()
        try:
            root.destroy()
        except Exception:
            pass


def test_midflight_retarget_is_continuous_and_clear_hides_without_recreating():
    root, tk = _tk_root()
    layer = AnnotationLayer(root, tk)
    now = 0.0
    layer.cursor_sprite = AgentCursor(root, tk, clock=lambda: now)
    try:
        layer.show([{"kind": "cursor", "x": 170, "y": 140, "from_x": 30, "from_y": 40, "ms": 80, "label": "bemtevi"}])
        sprite = layer.cursor_sprite
        win = sprite.win
        assert sprite.pos[0] < 90.0  # still near the start point

        # Let Tk render a frame at a fixed instant even on a busy machine.
        now += 0.035
        assert _pump(root, lambda: sprite._pos == sprite.pos)
        assert sprite._glide is not None  # still animating (80 ms total)
        pos_before = sprite.pos
        layer.show(
            [{"kind": "cursor", "x": 360, "y": 250, "from_x": 5, "from_y": 5, "ms": 70, "label": "clique em Salvar"}]
        )
        pos_after = sprite.pos
        assert pos_before == pos_after
        assert math.dist(pos_after, (5, 5)) > 20.0  # from_x/from_y ignored after first placement
        assert sprite.win is win and sprite.moves == 2
        assert _toplevels(root, tk) == [win]

        # Retarget again mid-flight of the second leg.
        now += 0.025
        assert _pump(root, lambda: sprite._pos == sprite.pos)
        assert sprite._glide is not None
        pos_before2 = sprite.pos
        layer.show([{"kind": "cursor", "x": 270, "y": 110, "ms": 60, "from_x": 900, "from_y": 900, "label": "digitando"}])
        pos_after2 = sprite.pos
        assert pos_before2 == pos_after2
        assert sprite.moves == 3 and sprite.win is win

        now += 0.060
        assert _pump(root, lambda: _arrived(sprite, (270, 110)))
        root.update()
        assert sprite.pos == (270.0, 110.0)
        assert _toplevels(root, tk) == [win]

        # ms <= 0 snaps immediately.
        layer.show([{"kind": "cursor", "x": 90, "y": 80, "ms": 0, "label": "snap"}])
        assert sprite.pos == (90.0, 80.0)
        assert sprite.moves == 4 and sprite.win is win
        root.update()
        assert _toplevels(root, tk) == [win]

        # Same-position move snaps without animation.
        layer.show([{"kind": "cursor", "x": 90, "y": 80, "ms": 500, "label": "snap"}])
        assert sprite.pos == (90.0, 80.0)
        assert sprite._glide is None

        # clear() withdraws the persistent window, destroys annotation windows, keeps the object.
        layer.show([{"kind": "point", "x": 20, "y": 20, "label": "P"}], ttl_s=5.0)
        assert len(layer.windows) == 1
        layer.clear()
        assert layer.windows == [] and layer.jobs == []
        assert layer.counter == 0
        assert layer.cursor_sprite is sprite
        assert win.winfo_exists()
        assert str(win.state()) == "withdrawn"
        assert _toplevels(root, tk) == [win]

        # Next cursor show reuses the very same withdrawn window and continues from last pos.
        layer.show([{"kind": "cursor", "x": 230, "y": 170, "from_x": 1000, "from_y": 1000, "ms": 40, "label": "bemtevi"}])
        assert sprite.win is win
        assert sprite.pos == (90, 80)
        assert str(win.state()) != "withdrawn"
        now += 0.040
        assert _pump(root, lambda: _arrived(sprite, (230, 170)))
        root.update()
        assert sprite.pos == (230.0, 170.0)
        assert _toplevels(root, tk) == [win]

        # destroy() closes the single window.
        layer.destroy()
        assert layer.cursor_sprite is sprite
        assert sprite.win is None
        assert _toplevels(root, tk) == []
    finally:
        try:
            layer.destroy()
        except Exception:
            pass
        try:
            root.destroy()
        except Exception:
            pass


def test_timer_resolution_balanced_and_cursor_jobs_do_not_accumulate(monkeypatch):
    begins: list[int] = []
    ends: list[int] = []
    monkeypatch.setattr(ann, "_time_begin_1ms", lambda: begins.append(1))
    monkeypatch.setattr(ann, "_time_end_1ms", lambda: ends.append(1))

    root, tk = _tk_root()
    layer = AnnotationLayer(root, tk)
    now = 0.0
    layer.cursor_sprite = AgentCursor(root, tk, clock=lambda: now)
    try:
        layer.show([{"kind": "cursor", "x": 140, "y": 120, "from_x": 30, "from_y": 30, "ms": 25, "label": "bemtevi"}])
        sprite = layer.cursor_sprite
        assert len(begins) == 1 and len(ends) == 0
        now += 0.025
        assert _pump(root, lambda: _arrived(sprite, (140, 120)))
        assert sprite._anim_job is None
        assert len(begins) == len(ends) == 1
        assert layer.jobs == []  # cursor animation jobs never pile up in layer.jobs

        # Retarget mid-flight: timer stays active (no extra begin) and balances on final arrival.
        layer.show([{"kind": "cursor", "x": 300, "y": 200, "ms": 90}])
        now += 0.020
        assert _pump(root, lambda: sprite._pos == sprite.pos)
        assert len(begins) == len(ends) + 1
        layer.show([{"kind": "cursor", "x": 260, "y": 180, "ms": 20}])
        assert len(begins) == len(ends) + 1
        now += 0.020
        assert _pump(root, lambda: _arrived(sprite, (260, 180)))
        assert len(begins) == len(ends) == 2
        assert layer.jobs == []

        # clear() during an animation cancels it and balances the timer.
        layer.show([{"kind": "cursor", "x": 180, "y": 160, "ms": 180}])
        now += 0.015
        assert _pump(root, lambda: sprite._pos == sprite.pos)
        assert len(begins) == len(ends) + 1
        layer.clear()
        assert len(begins) == len(ends) == 3
        assert sprite._timer_active is False and sprite._anim_job is None
        assert layer.jobs == []
    finally:
        layer.destroy()
        root.destroy()


def test_mixed_show_routes_cursor_outside_ttl_group_and_ttl_expires_only_others():
    root, tk = _tk_root()
    layer = AnnotationLayer(root, tk)
    try:
        layer.show(
            [
                {"kind": "cursor", "x": 200, "y": 150, "from_x": 40, "from_y": 40, "ms": 20, "label": "bemtevi"},
                {"kind": "point", "x": 30, "y": 30, "label": "alvo"},
                "garbage",
                {"kind": "cursor", "x": "bad"},
            ],
            ttl_s=0.04,
        )
        sprite = layer.cursor_sprite
        assert sprite is not None and sprite.moves == 1
        win = sprite.win
        assert win is not None and win not in layer.windows
        assert len(layer.windows) == 1 and len(layer.jobs) == 1
        ttl_job = layer.jobs[0]
        assert _pump(root, lambda: _arrived(sprite, (200, 150)))
        assert sprite.pos == (200.0, 150.0)

        # Let the TTL job expire: the point window goes away, the cursor stays.
        _pump_until_past(root, 0.10)
        assert layer.windows == []
        assert layer.jobs == [ttl_job]  # cursor never appended animation jobs here
        assert sprite._anim_job is None
        assert layer.counter == 0
        assert win.winfo_exists() and str(win.state()) != "withdrawn"
        assert sprite.win is win and sprite.pos == (200.0, 150.0)
        assert _toplevels(root, tk) == [win]

        # show([]) still clears (hides) the persistent cursor like clear().
        layer.show([])
        assert str(win.state()) == "withdrawn"
        assert win.winfo_exists()
    finally:
        layer.destroy()
        root.destroy()


def test_press_squashes_arrow_only_without_ring_and_restores_without_new_window():
    root, tk = _tk_root()
    layer = AnnotationLayer(root, tk)
    try:
        layer.show(
            [
                {
                    "kind": "cursor", "x": 150, "y": 120, "from_x": 150, "from_y": 120,
                    "ms": 0, "label": "clique", "press": True,
                }
            ]
        )
        sprite = layer.cursor_sprite
        win = sprite.win
        assert sprite.presses == 1
        assert sprite.arrow_scale == pytest.approx(ann.CURSOR_PRESS_SCALE)
        assert ann.CURSOR_PRESS_SCALE >= 0.85  # subtle squash, not a big jump
        assert sprite.pressing is True
        # No ring/ripple/pulse widgets or jobs exist on the sprite.
        assert not hasattr(sprite, "_ring_item")
        assert not hasattr(sprite, "_pulse_job")
        assert _assert_no_label_items(sprite) is None
        assert _toplevels(root, tk) == [win]
        assert layer.jobs == []

        assert _pump(root, lambda: not sprite.pressing)
        root.update()
        assert sprite.arrow_scale == 1.0
        assert sprite._press_job is None and _toplevels(root, tk) == [win]

        # Press during a glide fires on arrival, still reusing the single Toplevel.
        layer.show([{"kind": "cursor", "x": 220, "y": 180, "ms": 25, "label": "clique", "press": True}])
        assert sprite.presses == 1  # pending until arrival
        assert _pump(root, lambda: _arrived(sprite, (220, 180)) and sprite.presses == 2)
        assert _pump(root, lambda: not sprite.pressing)
        assert sprite.arrow_scale == 1.0
        assert _toplevels(root, tk) == [win] and layer.jobs == []

        # Hiding mid-press cancels the press job and restores the arrow cleanly.
        layer.show([{"kind": "cursor", "x": 150, "y": 120, "ms": 0, "press": True}])
        assert sprite.presses == 3 and sprite.pressing and sprite.arrow_scale < 1.0
        layer.clear()
        assert sprite.arrow_scale == 1.0 and sprite._press_job is None and not sprite.pressing
        assert sprite._visual_job is None and sprite._anim_job is None
        assert str(win.state()) == "withdrawn" and win.winfo_exists()
        assert _toplevels(root, tk) == [win]
    finally:
        layer.destroy()
        try:
            root.destroy()
        except Exception:
            pass


def test_agent_cursor_accepts_classic_and_linear_profiles_on_single_toplevel():
    root, tk = _tk_root()
    layer = AnnotationLayer(root, tk)
    try:
        layer.show(
            [{"kind": "cursor", "x": 160, "y": 120, "from_x": 20, "from_y": 30, "ms": 25, "profile": "classic"}]
        )
        sprite = layer.cursor_sprite
        win = sprite.win
        assert sprite._glide is not None and sprite._glide.profile == "classic"
        assert _pump(root, lambda: _arrived(sprite, (160, 120)))

        layer.show([{"kind": "cursor", "x": 260, "y": 200, "ms": 25, "profile": "linear"}])
        assert sprite._glide is not None and sprite._glide.profile == "linear"
        assert _pump(root, lambda: _arrived(sprite, (260, 200)))

        layer.show([{"kind": "cursor", "x": 180, "y": 150, "ms": 20, "profile": "human_fast"}])
        assert sprite._glide is not None and sprite._glide.profile == "human_fast"
        assert _pump(root, lambda: _arrived(sprite, (180, 150)))
        assert sprite.win is win and _toplevels(root, tk) == [win]
    finally:
        layer.destroy()
        try:
            root.destroy()
        except Exception:
            pass


class _FakeWin:
    def __init__(self):
        self.geometries: list[str] = []

    def winfo_exists(self):
        return True

    def geometry(self, spec):
        self.geometries.append(spec)


@pytest.mark.parametrize("finish", ["tick", "cancel", "hide", "late"])
def test_press_restores_exact_scale_after_near_final_frame(finish):
    class Canvas:
        factor = 1.0

        def scale(self, tag, x, y, sx, sy):
            self.factor *= sx

    root = _FakeRoot()
    now = 0.0
    sprite = AgentCursor(root, _NoTk(), clock=lambda: now)
    sprite.win = _FakeWin()
    sprite.canvas = Canvas()
    sprite._start_press()
    assert sprite.arrow_scale == ann.CURSOR_PRESS_SCALE
    assert sprite.canvas.factor == sprite.arrow_scale

    # A Tk callback can run just before the deadline, within 1e-6 of full scale.
    now = (ann.CURSOR_PRESS_MS - 0.1) / 1000
    root.jobs[-1][2]()
    assert 0 < 1.0 - sprite.arrow_scale < 1e-6
    job, delay, callback = root.jobs[-1]
    assert sprite._press_job == job and delay == 1
    if finish in ("tick", "late"):
        now = ann.CURSOR_PRESS_MS / 1000 + (1 if finish == "late" else 0)
        callback()
    else:
        if finish == "hide":
            sprite.hide()
        else:
            sprite._cancel_press()
        assert job in root.cancelled
    assert not sprite.pressing
    assert sprite.arrow_scale == 1.0
    assert sprite.canvas.factor == pytest.approx(1.0, abs=1e-14)


def test_place_prefers_native_setwindowpos_and_falls_back_to_geometry(monkeypatch):
    cursor = AgentCursor(_FakeRoot(), _NoTk())
    fake = _FakeWin()
    cursor.win = fake
    native: list[tuple[int, int, int]] = []
    monkeypatch.setattr(ann, "_resolve_hwnd", lambda win: 4242)
    monkeypatch.setattr(
        ann, "_native_set_window_pos", lambda hwnd, x, y: native.append((hwnd, x, y)) or True
    )
    cursor._place(100.4, 80.6)
    assert native == [(4242, int(round(100.4)) - ann.CURSOR_HX, int(round(80.6)) - ann.CURSOR_HY)]
    assert fake.geometries == [] and cursor._hwnd == 4242

    # Native failure falls back to Tk geometry (cached hwnd, no re-resolution needed).
    monkeypatch.setattr(ann, "_native_set_window_pos", lambda hwnd, x, y: False)
    cursor._place(55, 44)
    assert fake.geometries == [f"{55 - ann.CURSOR_HX:+d}{44 - ann.CURSOR_HY:+d}"]

    # Unresolved HWND (non-Windows / unmapped) goes straight to geometry.
    cursor2 = AgentCursor(_FakeRoot(), _NoTk())
    cursor2.win = fake
    monkeypatch.setattr(ann, "_resolve_hwnd", lambda win: 0)
    cursor2._place(10, 20)
    assert fake.geometries[-1] == f"{10 - ann.CURSOR_HX:+d}{20 - ann.CURSOR_HY:+d}"


def test_place_native_path_moves_real_toplevel_on_windows():
    if sys.platform != "win32":
        pytest.skip("Windows-only native SetWindowPos path")
    root, tk = _tk_root()
    layer = AnnotationLayer(root, tk)
    try:
        layer.show(
            [{"kind": "cursor", "x": 240, "y": 180, "from_x": 100, "from_y": 100, "ms": 15, "label": "nativo"}]
        )
        sprite = layer.cursor_sprite
        assert _pump(root, lambda: _arrived(sprite, (240, 180)))
        root.update()
        win = sprite.win
        assert sprite._hwnd != 0
        assert abs(win.winfo_x() + ann.CURSOR_HX - 240) <= 2
        assert abs(win.winfo_y() + ann.CURSOR_HY - 180) <= 2
    finally:
        layer.destroy()
        try:
            root.destroy()
        except Exception:
            pass


# --------------------------------------------------------------------------- new pointer sprite / motion
def test_sprite_frame_pure_alpha_navy_pointer_and_fixed_tip():
    from PIL import Image

    frame = ann.render_cursor_frame(breath=0.0, lean_deg=0.0, arrow_scale=1.0)
    assert isinstance(frame, Image.Image) and frame.mode == "RGBA"
    assert frame.size == (ann.CURSOR_W, ann.CURSOR_H)
    # Fully transparent corners/edges: no cloud orb box, ring or label pill.
    for xy in (
        (0, 0), (ann.CURSOR_W - 1, 0), (0, ann.CURSOR_H - 1),
        (ann.CURSOR_W - 1, ann.CURSOR_H - 1), (ann.CURSOR_W - 4, ann.CURSOR_H // 2),
    ):
        assert frame.getpixel(xy)[3] == 0
    # Opaque dark-navy pointer body (blue-dominant, dark).
    r, g, b, a = frame.getpixel((ann.CURSOR_HX + 5, ann.CURSOR_HY + 12))
    assert a == 255 and b > r + 30 and r < 60 and b < 160
    # Only a faint halo/shadow outside the silhouette (no orb/ring/flower).
    halo_alphas = [frame.getpixel((x, ann.CURSOR_HY + 12))[3] for x in range(0, ann.CURSOR_HX - 3)]
    assert 0 < max(halo_alphas) < 80
    # Glow/rim/halo are warm yellow-amber, not cyan/blue: halo pixels are warm (R >> B).
    halo_px = [frame.getpixel((x, ann.CURSOR_HY + 12)) for x in range(4, ann.CURSOR_HX - 3)]
    warm_halo = [p for p in halo_px if p[3] > 4]
    assert warm_halo and all(p[0] > p[2] + 100 and p[1] > 120 for p in warm_halo)
    # Golden rim pixels along the silhouette edge are bright and warm (no cyan rim left).
    warm_rim = [
        frame.getpixel((x, y))
        for y in range(frame.size[1])
        for x in range(frame.size[0])
        if (lambda p: p[3] > 150 and p[0] > 190 and p[1] > 130 and p[2] < 160)(
            frame.getpixel((x, y))
        )
    ]
    assert len(warm_rim) > 20
    # The tip stays anchored across lean, press and breathing (hotspot accuracy).
    for kw in (
        {"lean_deg": 10.0}, {"lean_deg": -10.0}, {"arrow_scale": ann.CURSOR_PRESS_SCALE},
        {"breath": 1.0}, {"lean_deg": 11.0, "arrow_scale": 0.9, "motion_scale": 0.97, "breath": 0.8},
    ):
        other = ann.render_cursor_frame(**kw)
        assert other.size == frame.size and other.getpixel((ann.CURSOR_HX, ann.CURSOR_HY + 1))[3] > 200
        assert other.tobytes() != frame.tobytes()
    # No oversized tether/wave around the arrow: alpha silhouette stays small.
    bbox = frame.getchannel("A").getbbox()
    assert bbox is not None and bbox[2] - bbox[0] <= 46 and bbox[3] - bbox[1] <= 52


def test_cursor_lean_pure_helper_and_premultiplied_cache():
    assert ann.cursor_lean_for_velocity(0, 0) == 0.0
    assert ann.cursor_lean_for_velocity(2, -1) == 0.0  # too slow to lean
    right = ann.cursor_lean_for_velocity(900, 0)
    left = ann.cursor_lean_for_velocity(-900, 0)
    assert 0 < right <= ann.CURSOR_LEAN_MAX_DEG
    assert -ann.CURSOR_LEAN_MAX_DEG <= left < 0
    assert ann.cursor_lean_for_velocity(10000, 0) == ann.CURSOR_LEAN_MAX_DEG
    assert ann.cursor_lean_for_velocity(float("nan"), 0) == 0.0

    img = ann.render_cursor_frame()
    packed = ann.cursor_premultiplied_bgra(img)
    assert len(packed) == ann.CURSOR_W * ann.CURSOR_H * 4
    from PIL import Image

    probe = Image.new("RGBA", (2, 1), (200, 100, 50, 128))
    raw = ann.cursor_premultiplied_bgra(probe)
    assert raw[:4] == bytes([25, 50, 100, 128])  # B,G,R,A premultiplied
    f1 = ann.cursor_frame_for(3, 4.0, 1.0, 1.0)
    f2 = ann.cursor_frame_for(3, 4.2, 1.0, 1.0)
    assert f1 is f2  # quantized cache hit


def test_layered_cursor_style_breathing_and_press_updates_on_windows():
    if sys.platform != "win32":
        pytest.skip("Windows layered window test")
    root, tk = _tk_root()
    layer = AnnotationLayer(root, tk)
    try:
        layer.show([{"kind": "cursor", "x": 180, "y": 140, "from_x": 60, "from_y": 60, "ms": 40}], 1.0)
        sprite = layer.cursor_sprite
        if not sprite._layered:
            pytest.skip("layered rendering unavailable in this environment")
        assert sprite.canvas is None and _toplevels(root, tk) == [sprite.win]
        assert _pump(root, lambda: _arrived(sprite, (180, 140)))
        up0 = sprite.visual_updates
        frames0 = sprite.frames
        # Idle breathing keeps pushing subtle new frames without moving the window.
        _pump_until_past(root, 0.45)
        assert sprite.visual_updates > up0
        assert sprite.frames == frames0
        assert sprite._visual_job is not None
        assert _toplevels(root, tk) == [sprite.win]
        # Press squashes the arrow and restores cleanly with no extra windows.
        layer.show([{"kind": "cursor", "x": 180, "y": 140, "ms": 0, "press": True, "label": "clique"}])
        assert sprite.arrow_scale == pytest.approx(ann.CURSOR_PRESS_SCALE)
        assert sprite._press_job is not None
        assert _pump(root, lambda: sprite.arrow_scale == 1.0 and not sprite.pressing)
        assert _toplevels(root, tk) == [sprite.win]
        # Window is layered, click-through/no-activate and excluded from captures.
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetWindowLongW.restype = ctypes.c_ssize_t
        style = int(user32.GetWindowLongW(int(sprite._hwnd), -20))
        for bit in (0x80000, 0x20, 0x08000000):
            assert style & bit
        if not os.environ.get("BEMTEVI_CAPTURE_DEBUG"):
            user32.GetWindowDisplayAffinity.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            user32.GetWindowDisplayAffinity.restype = wintypes.BOOL
            aff = wintypes.DWORD(0)
            if user32.GetWindowDisplayAffinity(int(sprite._hwnd), ctypes.byref(aff)):
                assert int(aff.value) in (0x11, 0x1)
        layer.show([])
        assert sprite._visual_job is None and sprite._anim_job is None and not sprite.pressing
    finally:
        layer.destroy()
        try:
            root.destroy()
        except Exception:
            pass
