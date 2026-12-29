"""Native cubic trajectories, guarded continuous messages, and local precision."""

from __future__ import annotations

import math
import sys
from types import SimpleNamespace

import pytest

from bemtevi.config import Config
from bemtevi.core import background, workspace
from bemtevi.core.curves import cubic_path
from bemtevi.core.executor import Executor
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.policy import PolicyContext, PolicyEngine
from bemtevi.core.types import CommandParseError, ElementInfo, Mode, Verdict, format_command


def test_curve_command_roundtrip_is_guarded_drag():
    text = "curve 1 2 4 5 9 10 16 24 18 30 40 50 60 70"
    cmd = parse_line(text)
    assert cmd.kind == "drag" and cmd.args["via"] == []
    assert cmd.args["curve"] == [(4, 5), (9, 10), (16, 24), (18, 30), (40, 50), (60, 70)]
    assert (cmd.args["x2"], cmd.args["y2"]) == (60, 70)
    assert format_command(cmd) == text


@pytest.mark.parametrize("text", ["curve 1 2 3 4", "curve 0 0 3 4 5 6 7 8 9",
                                  "curve 0 0 1.2 4 5 6 7 8", "curve 0 0 3 4 5 6 70000 8",
                                  "curve 0 0" + " 1 2 3 4 5 6" * 65])
def test_malformed_curve_is_rejected(text):
    with pytest.raises(CommandParseError):
        parse_line(text)


def _distance_to_segment(point, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = min(1.0, max(0.0, ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / length)) if length else 0
    return math.dist(point, (a[0] + t * dx, a[1] + t * dy))


def test_adaptive_curve_has_native_pixel_precision_and_avoids_oversampling():
    start = (-1550, 300)
    controls = [(-1530, 100), (-1300, 900), (-1050, 400)]
    path = cubic_path(start, controls)
    assert path[0] == start and path[-1] == controls[-1]
    assert 3 < len(path) < 120
    # Compare against dense analytic samples independently of the flattener.
    p0, p1, p2, p3 = start, *controls
    for i in range(1001):
        t = i / 1000
        s = 1 - t
        weights = (s**3, 3 * s * s * t, 3 * s * t * t, t**3)
        point = tuple(sum(v[j] * w for v, w in zip((p0,p1,p2,p3), weights, strict=True)) for j in (0, 1))
        assert min(_distance_to_segment(point, a, b) for a, b in zip(path, path[1:], strict=False)) <= 1.25
    assert cubic_path((0, 0), [(100,0), (200,0), (300,0)]) == [(0,0), (300,0)]


def test_curve_preserves_loop_and_collinear_overshoot():
    loop = cubic_path((0, 0), [(300,300), (300,-300), (0,0)])
    assert len(loop) > 10 and loop[0] == loop[-1] == (0,0)
    over = cubic_path((0,0), [(250,0), (250,0), (20,0)])
    assert max(x for x, y in over) > 100 and over[-1] == (20, 0)
    chain = cubic_path((0,0), [(20,20), (80,20), (100,0), (120,-20), (180,-20), (200,0)])
    assert (100,0) in chain and chain[-1] == (200,0)
    with pytest.raises(ValueError):
        cubic_path((0,0), [(1,10000), (10000,-10000), (10000,1)], limit=3)


def test_continuous_trajectory_does_not_skip_policy_for_intermediate_destructive_target():
    obs = FakeDesktop().observe()
    obs.elements = [ElementInfo(1, "ButtonControl", "Delete", (170, 95, 230, 110))]
    pol = PolicyEngine(Config())
    cmd = parse_line("curve 20 100 120 100 280 100 380 100")
    assert pol.evaluate(cmd, PolicyContext(mode=Mode.REVIEW, observation=obs)).verdict == Verdict.CONFIRM
    assert pol.evaluate(cmd, PolicyContext(mode=Mode.GUIDE, observation=obs)).verdict == Verdict.DENY
    assert pol.evaluate(cmd, PolicyContext(mode=Mode.DRY_RUN, observation=obs)).verdict == Verdict.DENY


def test_curve_maps_native_coordinates_and_denies_out_of_bounds_before_dispatch():
    class Bound(FakeDesktop):
        isolated = True
        def stroke(self, hwnd, points, abort_check=None):
            self.calls.append(("stroke", points))
            return True, "stroke ok"

    desk = Bound()
    config = Config()
    ex = Executor(desk, PolicyEngine(config), config)
    obs = desk.observe()
    obs.capture = (-1000, 50, 800, 600)
    obs.image_size = (400, 300)
    cmd = parse_line("curve 10 20 20 30 90 30 100 20")
    result = ex.execute(cmd, obs, Mode.REVIEW)[1]
    assert result.ok
    path = desk.calls[-1][1]
    assert path[0] == (-980,90) and path[-1] == (-800,90) and len(path) > 2
    desk.calls.clear()
    bad = parse_line("curve 10 20 20 30 401 30 100 20")
    result = ex.execute(bad, obs, Mode.REVIEW)[1]
    assert not result.ok and not desk.calls


def _message_backend(monkeypatch, *, receiver_states=None):
    sent = []
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_winui_content_window", lambda h: False)
    monkeypatch.setattr(background, "_is_chromium_window", lambda h: False)
    monkeypatch.setattr(background, "_mouse_target", lambda h, x, y: (7, x))
    monkeypatch.setattr(background, "_client_lparam", lambda h, x, y: x)
    monkeypatch.setattr(background, "_sendmsg", lambda h, msg, wp, lp, *a: sent.append((h,msg,wp,lp)) or True)
    monkeypatch.setattr(background, "_post", lambda *a: pytest.fail("unexpected async fallback"))
    monkeypatch.setattr(background.time, "sleep", lambda _: None)
    monkeypatch.setattr("bemtevi.core.winapi.window_pid", lambda h: 50)
    monkeypatch.setitem(sys.modules, "win32con", SimpleNamespace(GA_ROOT=2))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(
        IsWindow=lambda h: True, GetAncestor=lambda h, flag: next(receiver_states) if receiver_states else 123,
    ))
    return sent


def test_messages_path_has_one_press_release_and_ordered_samples(monkeypatch):
    sent = _message_backend(monkeypatch)
    path = [(10,10), (13,14), (17,18), (20,14), (25,10)]
    samples = []
    ok, _ = background.drag_background(123, *path[0], *path[-1], path=path, on_sample=samples.append)
    assert ok and samples == path
    assert [item[1] for item in sent].count(background.WM_LBUTTONDOWN) == 1
    assert [item[1] for item in sent].count(background.WM_LBUTTONUP) == 1
    assert [item[3] for item in sent if item[1] == background.WM_MOUSEMOVE] == [x for x, y in path]
    assert sent[-1] == (7, background.WM_LBUTTONUP, 0, 25)


def test_messages_path_cancellation_releases_last_confirmed_point(monkeypatch):
    sent = _message_backend(monkeypatch)
    path = [(10,10), (13,14), (17,18), (20,14)]
    ok, _ = background.drag_background(123, *path[0], *path[-1], path=path,
                                       abort_check=lambda: len(sent) >= 3)
    assert not ok and sent[-1] == (7, background.WM_LBUTTONUP, 0, 13)
    assert [item[1] for item in sent].count(background.WM_LBUTTONDOWN) == 1


def test_messages_path_does_not_release_to_reparented_receiver(monkeypatch):
    # Valid at initial validation, valid before DOWN, then reparented before move.
    sent = _message_backend(monkeypatch, receiver_states=iter((123,123,500,500)))
    with pytest.raises(RuntimeError, match="controle"):
        background.drag_background(123, 10,10, 20,20, path=[(10,10),(20,20)])
    assert [r[1] for r in sent] == [background.WM_MOUSEMOVE, background.WM_LBUTTONDOWN]


def test_message_workspace_checks_entire_path_before_press(monkeypatch):
    desk = object.__new__(workspace.WorkspaceDesktop)
    desk.bind = SimpleNamespace(hwnd=7)
    desk.transport = "messages"
    desk.fence = None
    desk._closed = False
    desk._calc = False
    covered = (-1005, 10)
    checked = []
    monkeypatch.setattr(desk, "_guard", lambda h,p,a: None)
    def check(h,p):
        checked.append(p)
        if p == covered:
            raise workspace.TouchInterrupted("covered")
    monkeypatch.setattr(desk, "_guard_point", check)
    monkeypatch.setattr(background, "drag_background", lambda *a,**k: pytest.fail("contact before preflight"))
    with pytest.raises(workspace.TouchInterrupted, match="covered"):
        desk.stroke(7, [(-1010,10), (-1000,10)])
    assert covered in checked
