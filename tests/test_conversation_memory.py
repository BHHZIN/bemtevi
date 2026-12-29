import json
import queue
from unittest.mock import Mock

from bemtevi import popup
from bemtevi.config import Config
from bemtevi.conversation_memory import ClientConversation, DesktopTurnTrace
from bemtevi.core.types import Mode


def test_compact_notebook_trace_uses_counts_and_ignores_result_text():
    trace = DesktopTurnTrace()
    receipt = {"groups": [{"delivered": 3}], "delivered_actions": 3, "status": "completed",
               "value": {"status": "needs_observation", "private": "synthetic label"}}
    trace.record("bemtevi_act", {"content": [{"type": "text", "text": "NOTEBOOK: " + json.dumps(receipt)}]})
    assert trace.accepted_actions == 3 and "fresh observation" in trace.last_result
    assert "synthetic label" not in str(trace.summary())


def test_memory_keeps_interruption_and_discards_raw_tool_content():
    memory = ClientConversation()
    memory.begin("Investigate why the taskbar froze")
    memory.progress("Both displays have the same symptom.")
    trace = DesktopTurnTrace()
    trace.record("bemtevi_observe", {"content": [
        {"type": "image", "data": "private screenshot"},
        {"type": "text", "text": "foreground: 'private title' [explorer.exe] class=Shell_TrayWnd hwnd=100\n#1 secret label"},
    ]})
    trace.record("bemtevi_act", {"content": [{"type": "text", "text": "RESULTADOS:\n- 'type private value' -> DENIED (private reason)"}]})
    trace.started("bemtevi_act")
    memory.trace(trace)
    memory.finish("interrupted")
    context = memory.prompt_context()
    assert "Investigate why the taskbar froze" in context
    assert "Both displays" in context and "interrupted" in context
    assert "explorer.exe (Shell_TrayWnd)" in context and '"blocked_actions": 1' in context
    assert '"unconfirmed_calls": {"bemtevi_act": 1}' in context
    assert "private" not in context and "secret label" not in context


def test_history_keeps_first_request_and_recent_question_within_budget():
    memory = ClientConversation(max_chars=2400, max_turns=4)
    memory.begin("Original task")
    memory.finish("ended", "First reply")
    for i in range(8):
        memory.begin(f"Follow-up {i}")
        memory.finish("ended", "A long response " * 300)
    context = memory.prompt_context()
    data = json.loads(context.split("\n")[-1])
    assert data["first_user_request"] == "Original task"
    assert data["recent_turns"][-1]["user"] == "Follow-up 7"
    assert len(context.split("\n")[-1]) <= 2400


def test_popup_private_client_receives_prior_goal_after_failed_turn(monkeypatch):
    runs = []

    class FakeRun:
        def __init__(self, _cmd, parser, **kwargs):
            self.parser = parser
            self.prompt = kwargs["prompt_stdin"]
            runs.append(self)

        def start(self):
            pass

    monkeypatch.setattr(popup, "find_exe", lambda _: "codex.exe")
    monkeypatch.setattr(popup, "codex_command", lambda *a, **kw: ["codex.exe"])
    monkeypatch.setattr(popup, "EngineRun", FakeRun)
    app = object.__new__(popup.PopupChat)
    app.cfg = Config({"safety": {"private": True}})
    app.engine, app.mode, app.fake = "codex", Mode.REVIEW, True
    app.cwd = "."
    app._client_context = {}
    app.q = queue.Queue()
    app.busy = True
    app._client_model = lambda _: "test-model"
    app._codex_effort = lambda: "low"
    app._can_preobserve = lambda: False
    app._context_summary = lambda: "Codex"
    for name in ("_caption_begin", "_set_status", "_add_chip", "_sync_buttons", "_end_stream", "_add_assistant",
                 "_arm_followup", "_finish_busy", "_schedule_idle_status"):
        setattr(app, name, Mock())
    app._start_engine("codex", "Minha barra de tarefas travou")
    first_id = app._engine_run_id
    app._on_engine_event("codex", {"type": "progress", "text": "Investiguei os dois monitores", "_run_id": first_id})
    runs[0].parser.desktop_trace.record("bemtevi_act", {"content": [{"type": "text", "text": "DENIED: no access"}]})
    app._on_engine_event("codex", {"type": "exit", "code": 1, "_run_id": first_id})

    app._start_engine("codex", "E então?")
    prompt = runs[1].prompt
    assert "E então?" in prompt and "Minha barra de tarefas travou" in prompt
    assert "Investiguei os dois monitores" in prompt and "engine error or incomplete" in prompt
    assert "denied, failed or requires fresh observation" in prompt
    assert "DENIED: no access" not in prompt

    # A late exit from a stopped process cannot finish the new conversation turn.
    app._on_engine_event("codex", {"type": "exit", "code": 0, "_run_id": first_id})
    assert app._client_context["codex"].active.user == "E então?"
    assert app._engine_run is runs[1]
