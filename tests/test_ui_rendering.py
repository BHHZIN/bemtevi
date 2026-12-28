"""Regression checks for shared UI rendering."""

from unittest.mock import Mock, patch

from bemtevi import bar_ui
from bemtevi.core.skydive_ui import PresenceOrb
from bemtevi.ui import palette


def test_resizing_reuses_corner_tiles():
    p = palette("midnight")
    first = bar_ui.card_surface(460, 300, 24, p)
    before = bar_ui._rounded_tile.cache_info()
    for h in range(301, 381):
        img = bar_ui.card_surface(460, h, 24, p)
        assert img.size == (460, h)
        assert img.getpixel((230, h // 2)) == first.getpixel((230, 150))
    after = bar_ui._rounded_tile.cache_info()
    assert after.misses == before.misses
    assert after.hits > before.hits
    assert len(bar_ui._SURFACE_CACHE) <= bar_ui._CACHE_ITEMS
    assert sum(bar_ui._image_bytes(img) for img in bar_ui._SURFACE_CACHE.values()) <= bar_ui._CACHE_BYTES


def test_cached_button_does_not_load_font_again():
    p = palette("aurora")
    base = bar_ui.pill_surface("Select test window", p)
    with patch.object(bar_ui, "_face", side_effect=AssertionError("must not rasterize text")):
        assert bar_ui.pill_surface("Select test window", p) is base
    assert bar_ui.mic_icon(36, p) is bar_ui.mic_icon(36, p)
    assert bar_ui.mic_icon(36, p, hover=True) is not bar_ui.mic_icon(36, p)


def test_presence_transition_builds_only_current_frame():
    orb = PresenceOrb(Mock(), Mock(), pal=palette("midnight"))
    orb.win = Mock()
    orb.win.winfo_exists.return_value = True
    orb.cv = Mock()
    with patch("bemtevi.core.skydive_ui.orb_frame", return_value=Mock()) as render, patch("PIL.ImageTk.PhotoImage"):
        orb.set_active(True, "working")
        assert render.call_count == 1
        orb.set_active(True, "working")
        assert render.call_count == 1
        orb.set_active(True, "confirm")
        assert render.call_count == 2
        orb._frame_at(1)
        orb._frame_at(1)
        assert render.call_count == 3
