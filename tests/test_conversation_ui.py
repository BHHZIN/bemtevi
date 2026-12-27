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
    assert panel.headline.cget("text") == "¿Qué vamos a hacer?"
    assert "Explicar la pantalla" in panel.suggestions[0].cget("text")


def test_pending_confirmation_has_priority_over_suggestions(chat):
    chat._confirm_fut = Future()
    chat._conversation._suggest(0)
    assert not chat.entry.get("1.0", "end-1c")
    chat._send.assert_not_called()
    assert not chat._confirm_fut.done()


def test_unavailable_optional_voice_keeps_the_keyless_home_usable(chat, monkeypatch):
    listener = Mock()
    listener.start.side_effect = RuntimeError("missing optional audio")
    monkeypatch.setattr("bemtevi.popup.ContinuousListener", Mock(return_value=listener))
    chat.listen_enabled = True
    chat._start_continuous()
    assert chat._conversation.idle and chat._voice_unavailable and not chat.listen_enabled
    assert "[voice]" in chat.btn_mic._hint
    assert not chat.text.get("1.0", "end-1c")
