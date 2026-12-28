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
