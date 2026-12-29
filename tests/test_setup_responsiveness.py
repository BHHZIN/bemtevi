"""Setup navigation stays independent of credential and integration discovery."""

from __future__ import annotations

import threading
import time

import pytest

from bemtevi import onboard
from bemtevi.config import Config
from bemtevi.core import hermes_profile
from bemtevi.ui import set_language


@pytest.fixture
def metadata(monkeypatch):
    monkeypatch.setattr(onboard.integ, "integration_status", lambda: {"hermes_config": True})
    monkeypatch.setattr(onboard, "integration_detected", lambda _target: True)
    monkeypatch.setattr(hermes_profile, "profile_choices", lambda _cfg: {"profiles": ["active"], "active": "active"})
    monkeypatch.setattr(onboard, "load_secrets", lambda: {"OPENAI_API_KEY": "synthetic"})


def _until(app, predicate):
    deadline = time.monotonic() + 3.0
    while not predicate() and time.monotonic() < deadline:
        app.root.update()
        time.sleep(0.01)
    assert predicate()


def test_slow_setup_discovery_does_not_block_navigation_or_replace_reviewed_choices(
    metadata, monkeypatch, tk_display,
):
    entered = threading.Event()
    release = threading.Event()
    workers = []

    def discover():
        workers.append(threading.get_ident())
        entered.set()
        release.wait(5)
        return {"hermes_config": True}

    monkeypatch.setattr(onboard.integ, "integration_status", discover)
    app = onboard.SetupApp(mode="settings", config=Config({"ui": {"language": "en"},
                                                           "popup": {"hermes_profile": "saved-profile"}}))
    try:
        assert entered.wait(2)
        assert len(workers) == 1 and workers[0] != threading.get_ident()
        assert app._integration_info is None
        # The wizard can complete navigation before the slow probe returns.
        app._show_step(app.steps.index("integrations"))
        app._integ_vars["hermes"].set(True)  # explicit migration request
        app._integ_vars["opencode"].set(False)
        app._show_step(app.steps.index("done"))
        assert app._hermes_profile_map[app.hermes_profile_var.get()] == "saved-profile"
        release.set()
        _until(app, lambda: app._integration_info is not None)
        assert app._integ_vars["hermes"].get()
        assert not app._integ_vars["opencode"].get()
        assert not app._integ_vars["claude-code"].get()  # never install a late-discovered client silently
        assert app._hermes_profile_map[app.hermes_profile_var.get()] == "saved-profile"
    finally:
        release.set()
        app._close()
        set_language("pt")


def test_provider_reselection_and_typing_reuse_existing_controls(metadata, monkeypatch, tk_display):
    reads = []

    def secrets():
        reads.append(threading.get_ident())
        return {"OPENAI_API_KEY": "synthetic"}

    monkeypatch.setattr(onboard, "load_secrets", secrets)
    app = onboard.SetupApp(mode="settings", config=Config({"ui": {"language": "en"}}))
    try:
        _until(app, lambda: app._integration_info is not None)
        app._select_preset("openai")
        chips = list(app.preset_models_frame.winfo_children())
        app.model_var.set("custom-model")
        app.key_var.set("private-test-draft")
        app._select_preset("openai")
        assert app.model_var.get() == "custom-model"
        assert app.key_var.get() == "private-test-draft"
        assert app.preset_models_frame.winfo_children() == chips
        for size in range(10):
            app.model_var.set(f"model-{size}")
        assert len(reads) == 1
        assert reads[0] != threading.get_ident()
    finally:
        app._close()
        set_language("pt")


def test_catalog_response_cannot_overwrite_a_draft_or_another_provider(metadata, tk_display, monkeypatch):
    entered, release = threading.Event(), threading.Event()

    def load(_cfg, pid, _key):
        if pid == "codex":
            entered.set()
            release.wait(5)
            return ["late"]
        return ["first", "second"]

    monkeypatch.setattr(onboard, "catalog_ids", load)
    app = onboard.SetupApp(mode="settings", config=Config())
    try:
        app._select_preset("codex")
        _until(app, entered.is_set)
        app._select_preset("claude-code")
        app.model_var.set("my-draft")
        release.set()
        _until(app, lambda: "second" in app.model_picker.cget("values"))
        assert "late" not in app.model_picker.cget("values")
        assert app.model_var.get() == "my-draft"
        app.model_picker.current(1)
        assert app._chosen_planner() == "claude-code:second"
    finally:
        release.set()
        app._close()
        set_language("pt")


def test_setup_reflows_provider_cards_without_losing_draft(metadata, tk_display):
    app = onboard.SetupApp(mode="settings", config=Config({"ui": {"language": "en"}}))
    try:
        app.root.geometry("680x590")
        app.root.update()
        app.model_var.set("typed-model")
        app._select_preset(app._preset_id)
        model_button = app._step_buttons["model"]
        model_button.event_generate("<Enter>")
        app._show_step(app.steps.index("safety"))
        model_button.event_generate("<Leave>")
        assert model_button.cget("bg") == app._c("BG")
        body = app.viewport.nametowidget(app.viewport.winfo_parent())
        rail = next(w for w in body.winfo_children() if w.winfo_class() in ("TScrollbar", "Scrollbar"))
        for sequence in ("<Home>", "<End>", "<Up>", "<Down>", "<Prior>", "<Next>", "<MouseWheel>"):
            assert rail.bind(sequence)
        app.root.update()
        app.viewport.yview_moveto(0)
        assert app.viewport.yview()[1] < 1
        rail.event_generate("<MouseWheel>", delta=-120)
        app.root.update()
        assert app.viewport.yview()[0] > 0
        widths = [app.viewport.winfo_width()]
        for _ in range(4):
            app._show_step(app.steps.index("safety"))
            app.root.update()
            app._show_step(app.steps.index("model"))
            app.root.update()
            widths.append(app.viewport.winfo_width())
        assert len(set(widths)) == 1  # scroll rail stays reserved on every page
        assert app.model_var.get() == "typed-model"
        assert rail.winfo_exists()
    finally:
        app._close()
        set_language("pt")


def test_open_bar_waits_off_tk_thread(metadata, monkeypatch, tk_display):
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def open_bar(**kwargs):
        calls.append(threading.get_ident())
        entered.set()
        release.wait(3)
        return True, "opened"

    monkeypatch.setattr("bemtevi.popup.ensure_popup", open_bar)
    app = onboard.SetupApp(config=Config({"ui": {"language": "en"}}))
    try:
        app._show_step(app.steps.index("done"))
        app._open_popup()
        app._open_popup()
        assert entered.wait(1) and calls == [calls[0]]
        assert calls[0] != threading.get_ident()
        app._show_step(app.steps.index("model"))
        assert app._opening_popup
        release.set()
        _until(app, lambda: not app._opening_popup)
        assert len(calls) == 1
    finally:
        release.set()
        app._close()
        set_language("pt")
