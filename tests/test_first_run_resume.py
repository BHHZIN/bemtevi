import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest

from bemtevi import onboard, popup
from bemtevi.config import Config
from bemtevi.console import ConsoleApp
from bemtevi.core.history import build_steps, can_resume, list_run_history, load_run, resume_draft
from bemtevi.core.journal import new_run


def interrupted(tmp_path, status="stopped", **overrides):
    meta = {"goal": "Finalizar relatório", "planner": "ollama:local", "mode": "review", **overrides}
    j = new_run(tmp_path, "relatório", meta)
    j.add("observation", foreground_title="janela pessoal", frame="frames/001.jpg")
    j.add("command", kind="type", args={"text": "conteúdo privado"}, raw="texto bruto", action={"ok": True})
    j.add("command", kind="click", action={"denied": True, "target": {"label": "Enviar"}})
    if status:
        j.finish(status, summary="saída do provedor")
    return load_run(j.run_dir)


@pytest.mark.parametrize("status", ["stopped", "failed"])
def test_resume_minimizes_data_and_requests_new_observation(tmp_path, status):
    run = interrupted(tmp_path, status)
    draft = resume_draft(run)
    assert "Finalizar relatório" in draft and "observe novamente" in draft
    assert "digitação" in draft and "negados (1)" in draft
    for content in ("Enviar", "janela pessoal", "conteúdo privado", "texto bruto", "frames/", "saída do provedor"):
        assert content not in draft
    assert load_run(run["dir"]) == run


@pytest.mark.parametrize("overrides", [
    {"status": "done"}, {"status": None}, {"planner": "fake:demo"}, {"private": True},
    {"goal": ""}, {"mode": "dry-run"}, {"mode": "guide"},
])
def test_resume_skips_ineligible_runs(tmp_path, overrides):
    run = interrupted(tmp_path, **overrides)
    assert not can_resume(run) and not resume_draft(run)


def test_new_observation_never_reuses_old_thumbnail():
    steps = build_steps([
        {"type": "observation", "frame": "frames/001.jpg"}, {"type": "command"},
        {"type": "observation"}, {"type": "command"},
    ])
    assert [s["frame"] for s in steps] == ["frames/001.jpg", ""]


@pytest.mark.parametrize("available", [True, False])
def test_review_only_stages_edited_draft_on_explicit_request(tmp_path, monkeypatch, available):
    staged = MagicMock(return_value=(available, "ok" if available else "barra ocupada"))
    monkeypatch.setattr(popup, "stage_popup_draft", staged)
    app = ConsoleApp.__new__(ConsoleApp)
    app.tk = MagicMock()
    app.root = MagicMock()
    app.current_run = interrupted(tmp_path)
    app._stop_play = MagicMock()
    app._flash = MagicMock()
    app._review_resume()
    staged.assert_not_called()
    editor = app.tk.Text.return_value
    editor.insert.assert_called_once_with("1.0", resume_draft(app.current_run))
    editor.get.return_value = "Objetivo revisado"
    buttons = {call.kwargs["text"]: call.kwargs["command"] for call in app.tk.Button.call_args_list}
    buttons["Revisar no bemtevi"]()
    dialog = app.tk.Toplevel.return_value
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        poll = dialog.after.call_args.args[1]
        dialog.after.reset_mock()
        poll()
        if not dialog.after.called:
            break
        time.sleep(0.01)
    staged.assert_called_once_with("Objetivo revisado")
    assert dialog.destroy.called == available
    app.root.clipboard_append.assert_not_called()
    if not available:
        assert "barra ocupada" in app.tk.Label.return_value.configure.call_args.kwargs["text"]
        buttons["Copiar rascunho"]()
        app.root.clipboard_append.assert_called_once_with("Objetivo revisado")


def test_demo_uses_simulated_guide_without_saving_setup():
    app = onboard.SetupApp.__new__(onboard.SetupApp)
    app.root = MagicMock()
    app.status_lbl = MagicMock()
    app._closed = False
    app._test_demo()
    deadline = time.monotonic() + 6
    while app._testing and time.monotonic() < deadline:
        time.sleep(0.02)
        app.root.after.call_args.args[1]()
    assert not app._testing
    run, = list_run_history()
    assert (run["planner"], run["mode"], run["decider"], run["status"]) == ("fake:callout", "guide", "local", "done")
    assert Config.load().role("planner") != "fake:callout"


@pytest.mark.parametrize("response", [[1], {"models": "bad"}, {"models": [None, {}, 1]}])
def test_ollama_invalid_response_returns_retry_hint(response, monkeypatch):
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    monkeypatch.delenv("BEMTEVI_OLLAMA_URL", raising=False)
    models, hint = onboard.list_ollama_models(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=response)))
    assert not models and hint


def test_ollama_cached_results_are_visible_when_reselecting():
    url = onboard.ollama_base_url(Config())
    app = SimpleNamespace(cfg=Config(), key_status_lbl=MagicMock(), ollama_models_frame=MagicMock(),
                          ollama_hint_lbl=MagicMock(), _ollama_cache={url: (["model:tag"], "")},
                          _render_ollama_models=MagicMock())
    onboard.SetupApp._refresh_ollama_models(app)
    app.ollama_models_frame.pack.assert_called_once()
    app.ollama_hint_lbl.pack.assert_called_once()
    app._render_ollama_models.assert_called_once_with(["model:tag"], "")


def test_hermes_native_only_and_mixed_state_warning(monkeypatch):
    state = {"hermes_ready": True, "hermes_skill": True, "hermes_native": True, "hermes_config": True}
    assert onboard.integration_state(state, "hermes") == "partial"
    setup = MagicMock(return_value={"native": True})
    monkeypatch.setattr(onboard.integ, "setup_hermes", setup)
    onboard.apply_onboarding(Config(), planner_spec="fake:demo", integrations=["hermes"])
    setup.assert_called_once_with(write=True)


def test_console_filters_rebuild_selection_without_restarting_replay(tmp_path):
    app = ConsoleApp.__new__(ConsoleApp)
    app.current_run = None
    app.runs = [interrupted(tmp_path, "done"), interrupted(tmp_path)]
    app.runs_lb = MagicMock()
    app.count_lbl = MagicMock()
    app.search_var = MagicMock()
    app.search_var.get.return_value = "relatório"
    app.interrupted_only = MagicMock()
    app.interrupted_only.get.return_value = True
    app._select_run = MagicMock()
    app._apply_search()
    app._select_run.assert_called_once_with(app.runs[1])
    assert app.runs_lb.insert.call_args.kwargs["values"][1] == "Finalizar relatório"
    app.current_run = app.runs[1]
    app.runs_lb.selection.return_value = ("0",)
    app._on_run_select()
    app._select_run.assert_called_once()
    app.search_var.get.return_value = "outra tarefa"
    app._apply_search()
    app._select_run.assert_called_with(None)


def test_console_shortcuts_select_text_and_clear_both_filters():
    app = ConsoleApp.__new__(ConsoleApp)
    app.search_entry = MagicMock()
    app.search_var = MagicMock()
    app.interrupted_only = MagicMock()
    app.refresh = MagicMock()
    assert app._focus_search() == "break"
    app.search_entry.focus_set.assert_called_once()
    app.search_entry.selection_range.assert_called_once_with(0, "end")
    assert app._reset_filters() == "break"
    app.search_var.set.assert_called_once_with("")
    app.interrupted_only.set.assert_called_once_with(False)
    app.refresh.assert_called_once()


def test_settings_focus_scrolls_only_when_control_is_outside_view():
    app = onboard.SetupApp.__new__(onboard.SetupApp)
    app.viewport = MagicMock()
    app.viewport.winfo_height.return_value = 300
    app.viewport.winfo_rooty.return_value = 10
    app.viewport.canvasy.return_value = 0
    app.content = MagicMock()
    app.content.winfo_height.return_value = 800
    event = SimpleNamespace(widget=MagicMock())
    event.widget.winfo_height.return_value = 40
    event.widget.winfo_rooty.return_value = 200
    app._reveal_focus(event)
    app.viewport.yview_moveto.assert_not_called()
    event.widget.winfo_rooty.return_value = 510
    app._reveal_focus(event)
    app.viewport.yview_moveto.assert_called_once_with(0.5)
