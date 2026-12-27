from __future__ import annotations

from bemtevi.core import hooks as hooks_mod
from bemtevi.core.hooks import (
    WM_LBUTTONDOWN,
    WM_MOUSEMOVE,
    InputMonitor,
)


def _mon(scope_fn=None, *, mouse_takeover=True, threshold=6.0):
    m = InputMonitor(move_threshold_px=threshold, mouse_takeover=mouse_takeover)
    m.scope_fn = scope_fn
    return m


def test_out_of_scope_keyboard_does_not_mark_activity_but_global_hotkeys_work(monkeypatch):
    monkeypatch.setattr(hooks_mod, "foreground_hwnd", lambda: 202)
    events = {"activity": 0, "kill": 0, "ptt_down": 0, "ptt_up": 0, "answers": []}
    # Out of scope while foreground is the human's window on another monitor.
    scope = {"mine": False}
    m = _mon(lambda point, fg: scope["mine"])
    m.on_activity = lambda: events.__setitem__("activity", events["activity"] + 1)
    m.on_kill = lambda: events.__setitem__("kill", events["kill"] + 1)
    m.on_ptt_down = lambda: events.__setitem__("ptt_down", events["ptt_down"] + 1)
    m.on_ptt_up = lambda: events.__setitem__("ptt_up", events["ptt_up"] + 1)
    m.key_decision_handler = lambda ans: events["answers"].append(ans)

    m._on_key(0x41, True, False, False, now=1.0)  # 'A'
    assert m.last_activity_ts == 0.0 and events["activity"] == 0

    # In scope: normal key marks activity.
    scope["mine"] = True
    m._on_key(0x42, True, False, False, now=2.0)
    assert m.last_activity_ts == 2.0 and events["activity"] == 1

    # Global features still work while out of scope.
    scope["mine"] = False
    m._on_key(0x0D, True, False, False, now=3.0)  # Enter answers confirmation
    assert events["answers"] == [True]
    m.key_decision_handler = None  # runtime clears it right after the confirmation resolves
    m._on_key(0x1B, True, False, False, now=4.0)
    m._on_key(0x1B, True, False, False, now=4.2)
    assert events["kill"] == 1
    # PTT ctrl+alt+space
    scope["mine"] = False
    for vk, down in ((0x11, True), (0x12, True), (0x20, True)):
        m._on_key(vk, down, not down, False, now=5.0)
    assert events["ptt_down"] == 1
    for vk in (0x20, 0x12, 0x11):
        m._on_key(vk, False, True, False, now=5.1)
    assert events["ptt_up"] == 1
    assert m.last_activity_ts == 2.0  # none of the global keys marked activity while out of scope

    # Injected keys never count or trigger shortcuts.
    scope["mine"] = True
    m._on_key(0x1B, True, False, True, now=6.0)
    m._on_key(0x1B, True, False, True, now=6.1)
    assert events["kill"] == 1 and m.last_activity_ts == 2.0


def test_out_of_scope_mouse_moves_and_clicks_are_ignored_but_in_scope_counts(monkeypatch):
    monkeypatch.setattr(hooks_mod, "foreground_hwnd", lambda: 202)
    scope = {"inside": False}
    m = _mon(lambda point, fg: bool(point and point[0] > 0) if scope["inside"] else False)
    hits = []
    m.on_activity = lambda: hits.append(1)

    # Mouse takeover enabled, human moving on the other monitor (negative x): ignored and accum reset.
    m._on_mouse(WM_MOUSEMOVE, -500, 100, False, 1.0)
    m._on_mouse(WM_MOUSEMOVE, -400, 100, False, 1.1)
    assert hits == [] and m.last_activity_ts == 0.0 and m._move_accum == 0.0
    m._on_mouse(WM_LBUTTONDOWN, -450, 100, False, 1.2)
    assert hits == [] and m.last_activity_ts == 0.0
    # Crossing back onto the agent monitor counts as physical activity.
    scope["inside"] = True
    m._on_mouse(WM_MOUSEMOVE, 100, 100, False, 2.0)
    assert hits == [1] and m.last_activity_ts > 0.0 and m._move_accum == 0.0
    m._on_mouse(WM_MOUSEMOVE, 104, 100, False, 2.1)  # 4 px < 6 px threshold
    assert hits == [1]
    # Out-of-scope move resets partial accumulation without marking.
    scope["inside"] = False
    m._on_mouse(WM_MOUSEMOVE, -10, 100, False, 2.2)
    assert len(hits) == 1 and m._move_accum == 0.0
    # Injected clicks are ignored even in scope.
    scope["inside"] = True
    m._on_mouse(WM_LBUTTONDOWN, 100, 100, True, 3.0)
    assert len(hits) == 1
    m._on_mouse(WM_LBUTTONDOWN, 100, 100, False, 3.1)
    assert len(hits) == 2


def test_no_scope_fn_keeps_legacy_global_activity(monkeypatch):
    monkeypatch.setattr(hooks_mod, "foreground_hwnd", lambda: 202)
    m = _mon(None)
    m._on_key(0x41, True, False, False, now=10.0)
    assert m.last_activity_ts == 10.0
    # mouse_takeover False (own cursor default): movement is free, but clicks still take priority
    m2 = _mon(None, mouse_takeover=False)
    m2._on_mouse(WM_MOUSEMOVE, 110, 110, False, 11.0)
    assert m2.last_activity_ts == 0.0 and m2.mouse_moved_since(10.9) and not m2.mouse_moved_since(11.1)
    m2._on_mouse(WM_LBUTTONDOWN, 100, 100, False, 12.0)
    assert m2.last_activity_ts == 12.0


def test_own_cursor_click_takeover_is_scoped_but_movement_is_free(monkeypatch):
    monkeypatch.setattr(hooks_mod, "foreground_hwnd", lambda: 202)
    hits = []
    m = _mon(lambda point, fg: bool(point and point[0] >= 0), mouse_takeover=False)
    m.on_activity = lambda: hits.append(1)
    # movement never pauses in own-cursor mode, but timestamps for borrowed-pointer abort guards
    m._on_mouse(WM_MOUSEMOVE, 100, 100, False, 1.0)
    assert hits == [] and m.last_activity_ts == 0.0
    assert m.mouse_moved_since(0.9) and not m.mouse_moved_since(1.0)
    # click on the agent's monitor marks activity even with mouse_takeover False
    m._on_mouse(WM_LBUTTONDOWN, 100, 100, False, 2.0)
    assert hits == [1] and m.last_activity_ts == 2.0
    # click on the other monitor is out of scope and ignored
    m._on_mouse(WM_LBUTTONDOWN, -100, 100, False, 3.0)
    assert hits == [1] and m.last_activity_ts == 2.0
    # in-scope confirmation Enter/Esc do not count as human takeover
    answered = []
    m.key_decision_handler = lambda ans: answered.append(ans)
    m._on_key(0x0D, True, False, False, now=4.0)
    assert answered == [True] and m.last_activity_ts == 2.0
