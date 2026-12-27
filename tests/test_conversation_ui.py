"""Synthetic UI checks. No provider, input hook, or user desktop action."""

import tkinter as tk
from concurrent.futures import Future
from unittest.mock import Mock

import pytest

from bemtevi.config import Config
from bemtevi.conversation_ui import starters
from bemtevi.popup import PopupChat
from bemtevi.ui import create_root, set_language


@pytest.fixture()
def chat(monkeypatch):
    try:
        root = create_root()
    except tk.TclError as exc:
        if "display" not in str(exc).lower():
            raise
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    monkeypatch.setattr(tk, "Tk", lambda: root)
    app = PopupChat(
        Config(), engine="hermes", fake=True, no_hooks=True, no_listen=True,
        expanded=True, no_activate=True, mute=True,
    )
    app._send = Mock()
    app._focus_entry = Mock()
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


def test_starters_prepare_text_but_do_not_act_or_replace_a_draft(chat):
    panel = chat._conversation
    assert panel.idle and len(panel.suggestions) == 3
    panel._suggest(0)
    assert chat.entry.get("1.0", "end-1c") == starters()[0][2]
    panel._suggest(1)
    assert chat.entry.get("1.0", "end-1c") == starters()[0][2]
    chat._send.assert_not_called()
    assert chat._focus_entry.called
    assert chat.root.bind("<Control-n>") and chat.root.bind("<Control-comma>")
    assert all(c.bind("<Return>") and c.bind("<space>") for c in panel.suggestions)


def test_status_and_controls_follow_the_session(chat):
    panel = chat._conversation
    assert panel.new.winfo_manager() and not panel.stop.winfo_manager()
    chat._add_user("exemplo")
    chat.busy = True
    chat._sync_buttons()
    assert not panel.idle and panel.stop.winfo_manager() and not panel.new.winfo_manager()
    panel._suggest(1)
    assert not chat.entry.get("1.0", "end-1c")
    chat._finish_busy()
    chat._new_chat()
    assert panel.idle and not panel.stop.winfo_manager()
    assert not chat.text.get("1.0", "end-1c")
    set_language("es")
    chat._apply_language_live()
    assert panel.headline.cget("text") == "Acciones rápidas"
    assert "Explicar la pantalla" in panel.suggestions[0].cget("text")


def test_pending_confirmation_has_priority_over_suggestions(chat):
    chat._confirm_fut = Future()
    chat._conversation._suggest(0)
    assert not chat.entry.get("1.0", "end-1c")
    chat._send.assert_not_called()
    assert not chat._confirm_fut.done()


def test_desktop_panel_modes_timeline_and_details(chat):
    from bemtevi.core.types import Mode

    panel = chat._conversation
    panel._select_mode(Mode.GUIDE)
    assert chat.mode == Mode.GUIDE
    assert chat._panel_target() == "desktop"
    chat._add_user("Conferir os totais")
    chat.busy = True
    chat._set_status("Lendo a planilha", "working")
    chat._add_chip("Localizou a janela", "chip_ok")
    chat.root.update_idletasks()
    assert panel.goal == "Conferir os totais" and panel.steps[-1][0] == "chip_ok"
    assert panel.canvas.winfo_manager() == "place" and not chat.text.winfo_manager()
    assert chat._panel_phase() == "running"
    panel._select_mode(Mode.REVIEW)
    assert chat.mode == Mode.GUIDE
    panel._toggle_detail()
    assert chat.text.winfo_manager() == "place" and not panel.canvas.winfo_manager()
    assert "Localizou a janela" in chat.text.get("1.0", "end")
    assert all(item.bind("<Return>") and item.bind("<space>") for item in panel.modes.values())
    chat._finish_busy()
    chat._set_status("Pronto", "ok")
    chat._new_chat()
    assert panel.idle and not panel.steps and not panel.goal


def test_mini_signal_includes_stop_while_running(chat):
    from types import SimpleNamespace

    chat.busy = True
    chat._set_status("Lendo", "working")
    chat._set_expanded(False)
    chat._set_mini_open(False)
    chat._place()
    chat.root.update_idletasks()
    assert chat._mini_visible_size()[0] > chat._mini_orb_size
    assert chat._mini_badge.winfo_manager() == "place"
    chat._stop_current = Mock()
    chat._on_mini_badge(SimpleNamespace(x=165))
    chat._stop_current.assert_called_once()


def test_unavailable_optional_voice_keeps_the_keyless_home_usable(chat, monkeypatch):
    listener = Mock()
    listener.start.side_effect = RuntimeError("missing optional audio")
    monkeypatch.setattr("bemtevi.popup.ContinuousListener", Mock(return_value=listener))
    chat.listen_enabled = True
    chat._start_continuous()
    assert chat._conversation.idle and chat._voice_unavailable and not chat.listen_enabled
    assert "[voice]" in chat.btn_mic._hint
    assert not chat.text.get("1.0", "end-1c")
