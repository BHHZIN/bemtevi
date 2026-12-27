from __future__ import annotations

from dataclasses import dataclass, field

from bemtevi.core import affinity as aff
from bemtevi.core.affinity import (
    MonitorAffinity,
    monitor_at_point,
    monitor_for_rect,
    observe_with_affinity,
    point_on_monitor,
    rect_on_monitor,
)
from bemtevi.core.types import Observation

A = {"left": 0, "top": 0, "width": 1920, "height": 1080, "is_primary": True}
B = {"left": -1920, "top": 0, "width": 1920, "height": 1080, "is_primary": False}


@dataclass
class Win:
    hwnd: int
    title: str = ""
    rect: tuple[int, int, int, int] = (0, 0, 100, 100)
    pid: int = 0
    foreground: bool = False


@dataclass
class Obs:
    foreground: Win | None = None
    human_foreground: Win | None = None
    pinned: bool = False
    notes: list[str] = field(default_factory=list)


class Clock:
    def __init__(self, t: float = 0.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


def _aff(clock=None, **kw):
    return MonitorAffinity(True, ttl_s=120.0, clock=clock or Clock(), monitor_lister=lambda: [A, B], **kw)


def _win_a(hwnd=101, title="Notepad", pid=1001):
    return Win(hwnd, title, (100, 100, 1100, 800), pid)


def _win_b(hwnd=202, title="Brave", pid=2002):
    return Win(hwnd, title, (-1820, 60, -100, 980), pid)


def test_pure_monitor_helpers():
    assert point_on_monitor((0, 0, 1920, 1080), 10, 10)
    assert not point_on_monitor((0, 0, 1920, 1080), -10, 10)
    assert point_on_monitor((-1920, 0, 1920, 1080), -100, 500)
    assert not point_on_monitor(None, 0, 0)
    assert rect_on_monitor((100, 100, 1100, 800), (0, 0, 1920, 1080))
    assert rect_on_monitor((-1820, 60, -100, 980), (-1920, 0, 1920, 1080))
    assert not rect_on_monitor((-1820, 60, -100, 980), (0, 0, 1920, 1080))
    assert not rect_on_monitor((0, 0, 0, 0), (0, 0, 1920, 1080))
    assert not rect_on_monitor(None, (0, 0, 1920, 1080))
    assert monitor_for_rect((100, 100, 1100, 800), [A, B]) == (0, 0, 1920, 1080)
    assert monitor_for_rect((-1820, 60, -100, 980), [A, B]) == (-1920, 0, 1920, 1080)
    assert monitor_for_rect(None, [A, B]) == (0, 0, 1920, 1080)
    assert monitor_for_rect((1, 1, 2, 2), []) is None
    assert monitor_at_point(-50, 50, [A, B]) == (-1920, 0, 1920, 1080)
    assert monitor_at_point(50, 50, [A, B]) == (0, 0, 1920, 1080)
    assert monitor_at_point(5000, 5000, [A, B]) is None


def test_disabled_or_unbound_behaves_like_legacy(monkeypatch):
    clock = Clock(0)
    off = MonitorAffinity(False, clock=clock)
    assert off.target_hwnd() == 0
    assert off.input_in_scope((10, 10), 0) is True
    assert off.input_in_scope(None, 0) is True
    assert off.sync(Obs(_win_a(), _win_a(), pinned=True)) is None
    assert off.pin is None

    on = _aff(clock)
    assert on.target_hwnd() == 0
    assert on.input_in_scope((-100, 10), 999) is True  # unbound -> legacy
    assert on.input_in_scope(None, 999) is True


def test_sync_binds_and_follows_only_within_pinned_monitor(monkeypatch):
    clock = Clock(10)
    affinity = _aff(clock)
    a, b = _win_a(), _win_b()

    # First observe: no pin yet -> bind to foreground on A.
    pin = affinity.sync(Obs(a, a, pinned=True), monitors=[A, B])
    assert pin is not None and pin.hwnd == a.hwnd and pin.monitor == (0, 0, 1920, 1080)
    assert pin.pid == a.pid and affinity.target_hwnd() == a.hwnd

    # Human clicks Brave on B -> observation remains pinned to A; sync keeps the pin.
    clock.t = 20
    kept = affinity.sync(Obs(a, b, pinned=True), monitors=[A, B])
    assert kept is not None and kept.hwnd == a.hwnd and kept.monitor == (0, 0, 1920, 1080)
    assert kept.touched_at == 20 and affinity.target_hwnd() == a.hwnd

    # Another window on the same monitor (A) -> follow within the monitor.
    clock.t = 30
    other_a = _win_a(hwnd=111, title="Explorer", pid=1111)
    followed = affinity.sync(Obs(other_a, other_a, pinned=True), monitors=[A, B])
    assert followed is not None and followed.hwnd == 111 and followed.pinned_at == 10
    assert followed.monitor == (0, 0, 1920, 1080)

    # Dead pinned target: desktop fell back (pinned=False) -> rebind to real foreground (B).
    clock.t = 40
    rebound = affinity.sync(Obs(b, b, pinned=False), monitors=[A, B])
    assert rebound is not None and rebound.hwnd == b.hwnd and rebound.monitor == (-1920, 0, 1920, 1080)


def test_same_process_dialog_follows_across_monitors(monkeypatch):
    clock = Clock(0)
    affinity = _aff(clock)
    a = _win_a()
    affinity.sync(Obs(a, a, pinned=True), monitors=[A, B])
    # A dialog from the same PID appears on B: follow it and move the pin to B's monitor.
    dialog = Win(303, "Save As", (-1500, 200, -800, 600), pid=a.pid)
    pin = affinity.sync(Obs(dialog, dialog, pinned=True), monitors=[A, B])
    assert pin is not None and pin.hwnd == 303 and pin.monitor == (-1920, 0, 1920, 1080)


def test_second_window_of_same_browser_does_not_move_the_agent_to_the_human_monitor():
    affinity = _aff(Clock(0))
    agent = _win_a()
    human = Win(303, "Human", (-1500, 200, -800, 600), pid=agent.pid)
    affinity.sync(Obs(agent, agent, pinned=False), monitors=[A, B])
    pin = affinity.sync(Obs(agent, human, pinned=True), monitors=[A, B])
    assert pin.hwnd == agent.hwnd and pin.monitor == (0, 0, 1920, 1080)


def test_ttl_expires_idle_pin_but_never_active_task():
    clock = Clock(0)
    affinity = _aff(clock)
    a = _win_a()
    affinity.sync(Obs(a, a, pinned=True), monitors=[A, B])
    assert affinity.target_hwnd(task_active=False, now=119) == a.hwnd
    assert affinity.target_hwnd(task_active=True, now=9999) == a.hwnd
    assert affinity.target_hwnd(task_active=False, now=121) == 0
    assert affinity.pin is None


def test_on_resume_keeps_pin_when_human_is_on_another_monitor():
    clock = Clock(0)
    affinity = _aff(clock)
    a, b = _win_a(), _win_b()
    affinity.sync(Obs(a, a, pinned=True), monitors=[A, B])
    # Human resumes while foreground is on B -> keep A.
    kept = affinity.on_resume(b, monitors=[A, B])
    assert kept is not None and kept.hwnd == a.hwnd
    # Human resumes with foreground on A (same monitor) -> follow it.
    other = Win(404, "Notes", (200, 200, 900, 700), pid=4004)
    moved = affinity.on_resume(other, monitors=[A, B])
    assert moved is not None and moved.hwnd == 404 and moved.source == "resume"


def test_input_scope_matrix(monkeypatch):
    clock = Clock(0)
    affinity = _aff(clock)
    a, b = _win_a(), _win_b()
    affinity.sync(Obs(a, a, pinned=True), monitors=[A, B])

    # Pinned window / monitor -> in scope.
    assert affinity.input_in_scope((500, 500), a.hwnd) is True
    assert affinity.input_in_scope(None, a.hwnd) is True
    # Keyboard in the pinned app (other window, same process) -> in scope; another app on A -> in scope.
    on_a_other = Win(999, "Calc", (300, 200, 800, 700), pid=3003)
    monkeypatch.setattr(
        aff,
        "_pid_of_hwnd",
        lambda hwnd: {a.hwnd: a.pid, b.hwnd: b.pid, on_a_other.hwnd: on_a_other.pid}.get(int(hwnd), 0),
    )
    monkeypatch.setattr(
        aff,
        "_rect_of_hwnd",
        lambda hwnd: {a.hwnd: a.rect, b.hwnd: b.rect, on_a_other.hwnd: on_a_other.rect}.get(int(hwnd), (0, 0, 0, 0)),
    )
    assert affinity.input_in_scope(None, on_a_other.hwnd) is True  # another app on A -> in scope
    # Human on B: keyboard/mouse out of scope.
    assert affinity.input_in_scope(None, b.hwnd) is False
    assert affinity.input_in_scope((-500, 500), b.hwnd) is False
    # Mouse on agent monitor counts even if foreground is B.
    assert affinity.input_in_scope((700, 500), b.hwnd) is True
    # Unknown keyboard foreground -> conservative True; unknown mouse fg off-monitor -> False.
    assert affinity.input_in_scope(None, 0) is True
    assert affinity.input_in_scope((-100, 100), 0) is False


def test_observe_with_affinity_passes_target_and_updates_pin():
    class Desk:
        def __init__(self):
            self.targets = []

        def observe(self, target_hwnd=None, **kw):
            self.targets.append(target_hwnd)
            a = _win_a()
            return Obs(a, a, pinned=True)

    desk = Desk()
    clock = Clock(0)
    affinity = _aff(clock)
    obs = observe_with_affinity(desk, affinity, task_active=True, include_image=False, monitors=[A, B])
    assert desk.targets == [0]
    assert obs.pinned and affinity.pin is not None and affinity.pin.hwnd == 101
    obs2 = observe_with_affinity(desk, affinity, task_active=True, include_image=False)
    assert desk.targets == [0, 101]
    assert obs2 is not None


def test_observe_with_affinity_tolerates_legacy_desktop_without_target_kwarg():
    class Desk:
        def __init__(self):
            self.calls = 0

        def observe(self, **kw):
            self.calls += 1
            return Observation(
                created_at=0.0,
                monitor=(0, 0, 1920, 1080),
                capture=(0, 0, 1920, 1080),
                image_size=(1920, 1080),
                foreground=None,
                pinned=True,
            )

    affinity = _aff(Clock(0))
    obs = observe_with_affinity(Desk(), affinity)
    assert obs.pinned is True and affinity.pin is None  # no fg to bind
