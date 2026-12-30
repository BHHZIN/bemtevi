import threading
from concurrent.futures import Future
from unittest.mock import Mock

import pytest

from bemtevi.popup import PopupChat
from bemtevi.task_agenda import Goal, Intent, TaskAgenda, classify


@pytest.mark.parametrize(("utterance", "kind", "body"), [
    ("Antes disso, abra Calculadora", Intent.DETOUR, "abra Calculadora"),
    ("Pause esta tarefa e abra o Paint", Intent.DETOUR, "abra o Paint"),
    ("Forget that, open Docs", Intent.REPLACE, "open Docs"),
    ("Agora use azul", Intent.UPDATE, "Agora use azul"),
    ("Não, use azul", Intent.UPDATE, "Não, use azul"),
    ("Cancele esta tarefa e volte", Intent.RETURN, "Cancele esta tarefa e volte"),
    ("Esqueça as tarefas pendentes", Intent.CLEAR, "Esqueça as tarefas pendentes"),
    ("Retome a tarefa anterior", Intent.RESUME, "Retome a tarefa anterior"),
    ("obrigado!", Intent.ACK, "obrigado!"),
])
def test_classify_user_routes(utterance, kind, body):
    assert classify(utterance) == (kind, body)


def advance(agenda, outcome):
    next_goal = agenda.finish(outcome)
    if next_goal is not None:
        agenda.start(next_goal)
    return next_goal


def test_nested_detours_resume_lifo_and_preserve_original_goal():
    agenda = TaskAgenda()
    agenda.start(Goal("Organize os documentos"))
    agenda.switch(Intent.UPDATE, "Use pastas por ano")
    correction = advance(agenda, "cancelled")
    assert correction.text == "Organize os documentos" and correction.updates == ("Use pastas por ano",)
    assert not agenda.pending
    agenda.switch(Intent.DETOUR, "Abra Calculadora")
    assert agenda.active == correction
    assert advance(agenda, "cancelled").text == "Abra Calculadora"
    agenda.switch(Intent.DETOUR, "Confira o calendário")
    assert advance(agenda, "cancelled").text == "Confira o calendário"
    agenda.switch(Intent.RETURN, "")
    assert advance(agenda, "cancelled").text == "Abra Calculadora"
    original = advance(agenda, "done")
    assert original == correction.resume()
    assert "Observe novamente" in original.prompt()
    assert "sem repetir ações entregues" in original.prompt()
    assert "Use pastas por ano" in original.prompt()
    assert not agenda.pending
    assert advance(agenda, "done") is None


def test_stop_replacement_and_clear_never_resurrect_pending_goals():
    agenda = TaskAgenda()
    agenda.start(Goal("A"))
    agenda.switch(Intent.DETOUR, "B")
    advance(agenda, "cancelled")
    agenda.switch(Intent.REPLACE, "C")
    assert advance(agenda, "cancelled") == Goal("C")
    assert not agenda.pending
    agenda.switch(Intent.DETOUR, "D")
    agenda.clear_pending()
    advance(agenda, "cancelled")
    assert advance(agenda, "done") is None
    agenda.start(Goal("E"))
    agenda.switch(Intent.DETOUR, "F")
    agenda.stop()
    assert advance(agenda, "cancelled") is None


def test_failure_and_sensitive_goals_require_explicit_resume():
    agenda = TaskAgenda()
    agenda.start(Goal("Apague os arquivos duplicados"))
    agenda.switch(Intent.DETOUR, "Veja o calendário")
    advance(agenda, "cancelled")
    assert advance(agenda, "done") is None
    assert agenda.resume_pending().text == "Apague os arquivos duplicados"
    agenda.start(Goal("Edite o documento"))
    agenda.switch(Intent.DETOUR, "Veja o calendário")
    advance(agenda, "cancelled")
    assert advance(agenda, "failed") is None
    assert agenda.resume_pending().text == "Edite o documento"


def test_detour_race_with_completion_does_not_suspend_completed_goal():
    agenda = TaskAgenda()
    agenda.start(Goal("A"))
    agenda.switch(Intent.DETOUR, "B")
    assert advance(agenda, "done") == Goal("B")
    assert advance(agenda, "done") is None


@pytest.fixture
def bar():
    app = object.__new__(PopupChat)
    app._agenda = TaskAgenda()
    app._agenda_blocked = False
    app._agenda_emergency_stop = threading.Event()
    app.engine = "codex"
    app.expanded = True
    app._confirm_fut = None
    app._closed = False
    app._listening = app._transcribing = False
    app.busy = False
    app._active_runner = app._active_task_id = None
    app._engine_run = None
    app._stopping = False
    app.root = Mock()
    for method in (
        "_add_chip", "_add_user", "_start_engine", "_update_drawer_header", "_sync_buttons",
        "_sync_listen_pause", "_sync_presence", "_interrupt_speech", "_hide_subtitle", "_set_status",
    ):
        setattr(app, method, Mock())
    return app


def test_popup_waits_for_actual_terminal_event_before_switching(bar):
    bar._send("Edite o relatório")
    run = bar._engine_run = Mock()
    bar._send("Antes disso, veja o calendário")
    run.stop.assert_called_once()
    assert bar._start_engine.call_count == 1
    bar._engine_run = None
    bar._finish_busy(outcome="cancelled")
    assert bar._start_engine.call_count == 2
    assert bar._agenda.active.text == "veja o calendário"
    bar._finish_busy(outcome="done")
    prompt = bar._start_engine.call_args.args[1]
    assert "Edite o relatório" in prompt and "Observe novamente" in prompt


def test_popup_stop_invalidates_transition(bar):
    bar._send("Edite o relatório")
    bar._engine_run = Mock()
    bar._send("Antes disso, veja o calendário")
    bar._stop_current()
    bar._engine_run = None
    bar._finish_busy(outcome="cancelled")
    assert bar._start_engine.call_count == 1
    assert not bar._agenda.pending


def test_popup_confirmation_blocks_switch_and_human_takeover_blocks_return(bar):
    bar._send("Edite o relatório")
    bar._engine_run = Mock()
    bar._confirm_fut = Future()
    bar._send("Antes disso, veja o calendário")
    assert not bar._agenda.switching
    bar._confirm_fut = None
    bar._send("Antes disso, veja o calendário")
    bar._engine_run = None
    bar._finish_busy(outcome="cancelled")
    assert bar._start_engine.call_count == 2
    bar._on_takeover(True)
    bar._finish_busy(outcome="done")
    assert bar._start_engine.call_count == 2


def test_watchdog_without_terminal_event_cannot_launch_queued_goal(bar):
    bar._send("Edite o relatório")
    run = bar._engine_run = Mock()
    bar._send("Antes disso, veja o calendário")
    bar._last_engine_text = ""
    bar._end_stream = Mock()
    bar._arm_followup = Mock()
    bar._schedule_idle_status = Mock()
    bar._force_stop_engine(run)
    assert bar.busy is False
    assert bar._start_engine.call_count == 1
    assert not bar._agenda.switching



def test_independent_short_launch_suspends_goal_and_requires_observation_on_return(bar):
    bar._send("Edite o relatório")
    bar._engine_run = Mock()
    bar._send("Abra a calculadora")
    bar._engine_run = None
    bar._finish_busy(outcome="cancelled")
    assert [goal.text for goal in bar._agenda.pending] == ["Edite o relatório"]
    assert bar._agenda.active.text == "Abra a calculadora"
    bar._finish_busy(outcome="done")
    assert bar._agenda.active.continued
    assert "Observe novamente" in bar._agenda.active.prompt()
