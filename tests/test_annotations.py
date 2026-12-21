from __future__ import annotations

from bemtevi.core.annotations import _callout_layout, _monitor_bounds_for_point


def test_callout_layout_stays_on_negative_coordinate_monitor():
    # Secondary monitor placed to the LEFT of the primary (virtual desktop x in [-1920, 0)).
    bounds = (-1920, 0, 1920, 1080)
    bl, bt, above = _callout_layout(-1080, 480, 300, 60, bounds)
    assert above is True
    assert -1920 <= bl and bl + 300 <= 0  # bubble inside the left monitor, not clamped to primary x>=6
    assert bl == -1080 - 150 and bt == 480 - 30 - 60


def test_callout_layout_clamps_inside_target_monitor_edges():
    bounds = (-1920, 0, 1920, 1080)
    # Target near the left edge of the left monitor: bubble shifts right but stays on that monitor.
    bl, _bt, _above = _callout_layout(-1915, 300, 300, 60, bounds)
    assert bl == -1920 + 6
    # Target near the top-left corner: no room above -> below the target.
    bl2, bt2, above2 = _callout_layout(-1900, 10, 300, 60, bounds)
    assert above2 is False and bl2 == -1920 + 6 and bt2 == 40
    # Primary monitor target near the right edge: clamped to primary right margin.
    bl3, _bt3, _a3 = _callout_layout(1910, 300, 300, 60, (0, 0, 1920, 1080))
    assert bl3 == 1920 - 300 - 6


def test_monitor_bounds_fall_back_and_contain_point():
    bounds = _monitor_bounds_for_point(123, 45, (1600, 900))
    left, top, width, height = bounds
    assert width > 0 and height > 0
    assert left <= 123 < left + width and top <= 45 < top + height
