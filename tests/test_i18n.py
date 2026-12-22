"""Multilingual UI: pt/en/es strings and switching the language inside Settings."""

from __future__ import annotations

import sys

import pytest


def test_tr3_and_catalog_cover_three_languages():
    from bemtevi.ui import set_language, tr, tr3

    try:
        set_language("pt")
        assert tr3("olá", "hello", "hola") == "olá"
        assert tr("settings.title") == "Configurações" and tr("bar.stop") == "■ Parar"
        set_language("en")
        assert tr3("olá", "hello", "hola") == "hello"
        assert tr("settings.title") == "Settings" and tr("bar.stop") == "■ Stop"
        assert tr("safety.lang") == "Language"
        set_language("es")
        assert tr3("olá", "hello", "hola") == "hola"
        assert tr("settings.title") == "Configuración" and tr("bar.stop") == "■ Parar"
        assert tr("safety.lang") == "Idioma"
    finally:
        set_language("pt")


def _all_texts(widget) -> list[str]:
    out: list[str] = []
    try:
        txt = str(widget.cget("text"))
        if txt:
            out.append(txt)
    except Exception:
        pass
    for child in widget.winfo_children():
        out += _all_texts(child)
    return out


@pytest.mark.skipif(sys.platform != "win32", reason="Tk settings live-switch test runs on Windows desktop")
def test_changing_language_in_settings_applies_and_rebuilds_in_new_language():
    import time
    import tkinter as tk

    try:
        probe = tk.Tk()
        probe.withdraw()
        probe.destroy()
    except Exception:
        pytest.skip("Tk sem display")
    from bemtevi.config import Config
    from bemtevi.popup import PopupChat
    from bemtevi.ui import set_language

    p = None
    try:
        cfg = Config({"ui": {"language": "en"}})
        p = PopupChat(cfg, engine="opencode", no_hooks=True, no_listen=True, expanded=True)
        p._setup_tk()
        p.root.update()
        # Built in English from the saved config.
        assert getattr(p, "_settings_lang", None) is None
        assert p.mini_placeholder.cget("text") == "Type…"
        assert p.btn_expand._pill_text == "Collapse"

        # Open Settings from the gear; the embedded wizard is in English.
        p.btn_settings.event_generate("<Button-1>")
        p.root.update()
        app = p._settings_app
        assert p._settings_open and app is not None and app._embedded
        assert app._step_buttons["model"].cget("text") == "1. Model"
        assert app.btn_back.cget("text") == "← Back"

        # Go to Safety & look, choose Español and save from the Done step.
        app.btn_next.invoke()
        p.root.update()
        assert str(app.lang_var.get()) == "en"
        app.lang_var.set("es")
        app.btn_next.invoke()
        p.root.update()
        for var in app._integ_vars.values():
            var.set(False)
        app.btn_next.invoke()
        p.root.update()
        app.btn_next.invoke()  # Salvar / Guardar (async save thread; Tk loop keeps running)
        p.root.update()
        # The app must NOT freeze: Tk processes events while the save runs in the background.
        assert app._saving is True and str(app.btn_next.cget("state")) == "disabled"
        t0 = time.time()
        while time.time() - t0 < 6.0 and app.result is None:
            p.root.update()
            time.sleep(0.03)
        p.root.update()
        assert app.result is not None and p.cfg.get("ui.language") == "es"
        # The Settings screen is rebuilt in Spanish (new embedded SetupApp) and the popup chrome refreshes.
        t0 = time.time()
        while time.time() - t0 < 4.0:
            p.root.update()
            time.sleep(0.03)
            if p._settings_open and p._settings_app is not None and p._settings_app is not app:
                break
        app2 = p._settings_app
        assert app2 is not None and app2 is not app and p._settings_open
        assert app2._lang_at_open == "es" and str(app2.lang_var.get() if hasattr(app2, "lang_var") else "es") == "es"
        texts = _all_texts(app2._step_frames["model"])
        assert "¿Qué modelo debe usar el agente?" in texts
        assert p.btn_expand._pill_text == "Cerrar"
        assert p.mini_placeholder.cget("text") == "Escribe…"

        # Close settings -> back to the conversation in the same app; config persisted Spanish.
        app2.btn_close.invoke()
        p.root.update()
        assert not p._settings_open and p._composer.winfo_manager() == "pack"
        assert p.cfg.get("ui.language") == "es"
    finally:
        set_language("pt")
        if p is not None:
            try:
                p._quit()
            except Exception:
                pass
