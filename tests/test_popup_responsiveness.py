"""Headless scheduler and synthetic panel checks for interaction latency."""

import queue
import tkinter as tk
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bemtevi.config import Config
from bemtevi.popup import PopupChat
from bemtevi.ui import create_root, set_language


def pump_fixture():
    app = object.__new__(PopupChat)
    app.root = Mock()
    app.q = queue.Queue()
    app._closed = False
    app.busy = True
    app._listening = app._transcribing = False
    app._handle = Mock()
    return app


def test_event_pump_preserves_fifo_across_time_slices(monkeypatch):
    app = pump_fixture()
    for i in range(75):
        app.q.put(("control", i))
    monkeypatch.setattr("bemtevi.popup.time", SimpleNamespace(
        perf_counter=lambda: app._handle.call_count * 0.006,
    ))

    app._pump()
    assert app._handle.call_count == 2
    assert app.root.after.call_args.args[0] == 1
    while not app.q.empty() or app._pending_events:
        app._pump()
    assert [call.args[1] for call in app._handle.call_args_list] == list(range(75))
    assert app.root.after.call_args.args[0] == 16


def test_event_pump_coalesces_only_adjacent_deltas_from_same_engine(monkeypatch):
    app = pump_fixture()
    monkeypatch.setattr("bemtevi.popup.time", SimpleNamespace(perf_counter=lambda: 0))
    for engine, text in [("codex", "a"), ("codex", "b"), ("hermes", "c")]:
        app.q.put(("engine_event", (engine, {"type": "text_delta", "text": text})))
    app.q.put(("hud_confirm", "test confirmation"))
    app.q.put(("engine_event", ("codex", {"type": "text_delta", "text": "d"})))
    app._pump()
    assert [c.args for c in app._handle.call_args_list] == [
        ("engine_event", ("codex", {"type": "text_delta", "text": "ab"})),
        ("engine_event", ("hermes", {"type": "text_delta", "text": "c"})),
        ("hud_confirm", "test confirmation"),
        ("engine_event", ("codex", {"type": "text_delta", "text": "d"})),
    ]


def test_presence_repeated_state_does_not_restart_animation():
    app = object.__new__(PopupChat)
    presence = Mock()
    for _ in range(18):
        app._set_presence_state(presence, True, "working")
    presence.set_active.assert_called_once_with(True, "working")
    app._set_presence_state(presence, True, "confirm")
    assert presence.set_active.call_count == 2


@pytest.fixture
def panel(monkeypatch, tk_display):
    try:
        root = create_root()
    except tk.TclError as exc:
        if "display" not in str(exc).lower():
            raise
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    monkeypatch.setattr(tk, "Tk", lambda: root)
    app = PopupChat(Config(), engine="hermes", fake=True, no_hooks=True, no_listen=True,
                    expanded=True, no_activate=True, mute=True)
    try:
        app._setup_tk()
        root.update_idletasks()
        yield app
    finally:
        app._closed = True
        for job in root.tk.call("after", "info"):
            root.after_cancel(job)
        root.destroy()
        set_language("pt")


def test_hover_restores_pill_base_style(panel):
    button = panel.btn_speed
    base = button.image
    assert button._pill_base_kind == "normal"
    panel._hover_label(button, True)
    assert button.image is not base
    panel._hover_label(button, False)
    assert button._pill_base_kind == "normal"
    assert button.image is base


def test_typing_coalesces_composer_callbacks_and_keeps_line_layout(panel):
    before = (panel._input_h, panel.entry.cget("wrap"), panel.root.winfo_geometry())
    panel.entry.insert("1.0", "a\nb\nc")
    for _ in range(20):
        panel._sync_composer_soon()
        assert panel._composer_job is not None
    job = panel._composer_job
    panel._sync_composer_soon()
    assert panel._composer_job == job
    panel.root.update_idletasks()
    assert panel._composer_job is None
    assert (panel._input_h, panel.entry.cget("wrap"), panel.root.winfo_geometry()) == before
    panel.entry.insert("end", "\n" + "long draft line\n" * 15)
    panel.entry.mark_set("insert", "end-1c")
    panel._sync_composer()
    panel.root.update_idletasks()
    assert panel._input_h == before[0]
    assert panel.entry.yview()[0] > 0
    # Tk's mandatory final newline can extend beyond the visible caret.
    assert panel.entry.yview()[1] >= 0.9
    line = panel.entry.dlineinfo("insert")
    assert line is not None and line[1] + line[3] <= panel.entry.winfo_height()


def test_activity_clock_keeps_canvas_items_when_rows_do_not_change(panel, monkeypatch):
    conv = panel._conversation
    monkeypatch.setattr(conv.canvas, "winfo_width", lambda: 380)
    monkeypatch.setattr(conv.canvas, "winfo_height", lambda: 210)
    panel._add_user("Sample task")
    panel.busy = True
    panel._set_status("Checking result", "working")
    panel._add_chip("Observed window", "chip_ok")
    conv._draw()
    original = conv.canvas.find_all()
    assert original
    conv.start -= 2
    conv._draw()
    assert conv.canvas.find_all() == original
    assert conv._timer_text.startswith("0:")
    panel._add_chip("Verified control", "chip_ok")
    conv._draw()
    assert conv.canvas.find_all() != original


def test_stream_updates_one_row_and_keeps_whitespace_and_status(panel, monkeypatch):
    conv = panel._conversation
    monkeypatch.setattr(conv.canvas, "winfo_width", lambda: 380)
    monkeypatch.setattr(conv.canvas, "winfo_height", lambda: 210)
    panel._add_user("Sample task")
    panel.busy = True
    panel._set_status("Checking result", "working")
    panel._add_stream("Sample")
    panel.root.update_idletasks()
    items = conv.canvas.find_all()
    assert conv._stream_item is not None
    panel._add_stream(" ")
    panel._add_stream("reply")
    panel.root.update_idletasks()
    assert conv.canvas.find_all() == items
    assert conv.canvas.itemcget(conv._stream_item, "text") == "Sample reply"
    assert "Checking result" in [conv.canvas.itemcget(i, "text") for i in items if conv.canvas.type(i) == "text"]
    panel._add_stream(" long" * 96 + " tail")
    panel.root.update_idletasks()
    assert conv.canvas.itemcget(conv._stream_item, "text").endswith("tail")


def test_draft_edits_update_controls_only_when_needed(panel, monkeypatch):
    paint = Mock(wraps=panel._paint_controls)
    monkeypatch.setattr(panel, "_paint_controls", paint)
    panel.entry.insert("1.0", "Draft")
    panel.root.update()
    assert panel._input_canvas.itemcget(panel._placeholder_win, "state") == "hidden"
    paint.reset_mock()
    panel.entry.insert("end", " continued")
    panel.root.update()
    paint.assert_not_called()
    panel.entry.delete("1.0", "end")
    panel.root.update()
    paint.assert_called_once()
    assert panel._input_canvas.itemcget(panel._placeholder_win, "state") == "normal"


def test_mini_to_settings_uses_only_final_geometry(panel, monkeypatch):
    monkeypatch.setattr("bemtevi.onboard.SetupApp._scan_devices", lambda _: None)
    panel._enter_mini(first=True)
    panel.root.update_idletasks()
    show = Mock()
    monkeypatch.setattr(panel, "_show", show)
    place = Mock(wraps=panel._place_geometry)
    monkeypatch.setattr(panel, "_place_geometry", place)
    panel._open_settings()
    panel.root.update_idletasks()
    assert panel._settings_open and panel.expanded and not panel.mini
    assert {call.args[:2] for call in place.call_args_list} == {panel._last_size}
    show.assert_called_once_with(expand=False, focus=False)
    panel._close_settings()
    assert panel._composer.winfo_manager() == panel._drawer.winfo_manager() == "pack"


def test_reading_position_is_preserved_until_new_request(panel, monkeypatch):
    conv = panel._conversation
    panel._add_user("Sample task")
    conv._toggle_detail()
    monkeypatch.setattr(panel.text, "yview", lambda: (0.4, 0.5))
    see = Mock()
    monkeypatch.setattr(panel.text, "see", see)
    conv._remember_follow(None)
    conv._toggle_detail()
    panel._add_stream("new text")
    conv._toggle_detail()
    conv._restore_follow(None)
    see.assert_not_called()
    panel._add_user("Next task")
    conv._toggle_detail()
    conv._restore_follow(None)
    see.assert_called_once_with("end")


def test_high_resolution_wheel_does_not_jump_three_lines(panel, monkeypatch):
    scroll = Mock()
    monkeypatch.setattr(panel.text, "yview_scroll", scroll)
    monkeypatch.setattr("bemtevi.popup.IS_WINDOWS", True)
    panel._ui_scale = 1.0
    for delta in (0, 10, -120, 240):
        assert panel._on_text_wheel(SimpleNamespace(delta=delta)) == "break"
    assert [c.args for c in scroll.call_args_list] == [(-4, "pixels"), (48, "pixels"), (-96, "pixels")]


def test_visible_resize_sizes_canvas_first_and_never_pumps_input(monkeypatch):
    monkeypatch.setattr("bemtevi.popup.IS_WINDOWS", True)
    app = object.__new__(PopupChat)
    app.root = Mock()
    app._canvas = Mock()
    app.mini = False
    app._geometry_key = (188, 80, 100, 100)
    calls = []
    app._canvas.place.side_effect = lambda **kw: calls.append((kw["width"], kw["height"]))
    app.root.geometry.side_effect = lambda geo: calls.append(geo)
    app._place_geometry(960, 660, 40, 40)
    assert calls == [(960, 660), "960x660+40+40"]
    app.root.update_idletasks.assert_called_once()
    app._place_geometry(960, 660, 40, 40)
    app._place_geometry(652, 660, 40, 40)
    assert app.root.update_idletasks.call_count == 2
    app.mini = app._mini_open = True
    app._place_geometry(228, 88, 40, 40)
    app._place_geometry(235, 88, 40, 40)
    assert app.root.update_idletasks.call_count == 3
    app.root.update.assert_not_called()
