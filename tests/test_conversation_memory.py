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


def _history(memory, **kwargs):
    return json.loads(memory.prompt_context(**kwargs).split("\n")[-1])


def test_precompacted_history_preserves_correction_and_exact_recent_delta(monkeypatch):
    memory = ClientConversation()
    memory.begin("Prepare the draft for Project Cobalt.")
    memory.finish("turn ended with a reply", "Draft created.")
    memory.begin("Correction: use invoice-992.pdf; do not send anything.")
    memory.finish("turn ended with a reply", "I refused to send the draft.")
    for i in range(3, 31):
        memory.begin(f"Review item {i}")
        memory.finish("turn ended with a reply", f"Review {i}: " + "synthetic observations " * 120)
    data = _history(memory)
    compacted = data["compacted_turns"]
    recent = data["recent_turns"]
    assert data["first_user_request"] == "Prepare the draft for Project Cobalt."
    assert any(entry["user"] == "Correction: use invoice-992.pdf; do not send anything."
               and "refused" in entry["assistant"] for entry in compacted)
    assert recent[-1]["user"] == "Review item 30"
    assert recent[-1]["assistant"].startswith("Review 30:")
    assert all(entry["turn"] <= data["compacted_through"] for entry in compacted)
    assert [entry["turn"] for entry in recent] == list(range(data["compacted_through"] + 1, 31))
    assert data["omitted_compacted_turns"] == data["compacted_through"] - len(compacted)
    assert len(memory.prompt_context().split("\n")[-1]) <= memory.max_chars
    assert len(json.dumps(memory._archive, ensure_ascii=False)) <= memory.max_chars // 3

    # The normal request path uses the snapshot already prepared at finish().
    expected = memory.prompt_context()
    monkeypatch.setattr(memory, "_prepare", Mock(side_effect=AssertionError("unexpected request-time compaction")))
    assert memory.prompt_context() == expected


def test_active_continuation_does_not_commit_watermark_or_duplicate_turns():
    memory = ClientConversation(max_chars=4000, max_turns=2)
    memory.begin("Create a sample report")
    memory.finish("ended", "Report drafted.")
    committed = memory.prompt_context()
    memory.begin("Não envie. Corrijo: deixar como rascunho.")
    memory.progress("The report is still a draft.")
    live = _history(memory, include_active=True)
    assert live["recent_turns"][-1]["user"] == "Não envie. Corrijo: deixar como rascunho."
    assert live["recent_turns"][-1]["progress"] == ["The report is still a draft."]
    assert live["recent_turns"][-1]["outcome"] == "in progress"
    assert live["compacted_through"] == 1
    assert memory.prompt_context() == committed
    memory.finish("cancelled or interrupted")
    done = _history(memory)
    assert done["recent_turns"][-1]["outcome"] == "cancelled or interrupted"
    assert [item["turn"] for item in done["compacted_turns"] + done["recent_turns"]] == [1, 2]


def test_compaction_retains_denied_and_pending_delivery_without_raw_content():
    memory = ClientConversation(max_turns=2)
    memory.begin("Adjust a synthetic document")
    denied = DesktopTurnTrace()
    denied.record("bemtevi_act", {"content": [{"type": "text", "text": "DENIED: synthetic private reason"}]})
    denied.started("bemtevi_act")
    denied.record("bemtevi_observe", {"content": [{"type": "image", "data": "synthetic private screenshot"}]})
    memory.trace(denied)
    memory.trace(denied)  # Repeated callback for a completed parser.
    for i in range(5):
        trace = DesktopTurnTrace()
        trace.record("bemtevi_act", {"content": [
            {"type": "text", "text": f"- synthetic value {i} -> ok 3ms"},
        ]})
        memory.trace(trace)
    memory.finish("engine error or incomplete")
    memory.begin("Check the result")
    memory.finish("ended", "Still reviewing")
    history = _history(memory)
    receipt = history["compacted_turns"][0]["desktop"]
    assert receipt["accepted_actions"] == 5
    assert receipt["unconfirmed_results"] == 1
    assert receipt["unconfirmed_calls"] == {"bemtevi_act": 1}
    assert receipt["action_calls"] == 6
    assert "synthetic private" not in memory.prompt_context()
    assert "synthetic value" not in memory.prompt_context()


def test_bounded_escaping_and_conversation_isolation():
    first = ClientConversation(max_chars=2400, max_turns=3)
    first.begin("Original synthetic request" + '"\\' * 1600 + " End of goal.")
    first.finish("ended", "x" * 2800)
    for _ in range(6):
        first.begin("Review updated draft" + '"\\' * 1300 + " Do not send.")
        first.finish("ended", '"\\' * 2500)
    context = first.prompt_context()
    data = _history(first)
    assert len(context.split("\n")[-1]) <= 2400
    assert data["first_user_request"].startswith("Original synthetic request")
    assert data["recent_turns"][-1]["user"].startswith("Review updated draft")
    assert data["recent_turns"][-1]["user"].endswith("Do not send.")
    other = ClientConversation()
    assert other.prompt_context() == ""
    other.begin("A separate conversation")
    other.finish("ended")
    assert "Original synthetic" not in other.prompt_context()


def test_desktop_trace_preserves_guard_failures_and_simulation_receipts():
    trace = DesktopTurnTrace()
    for line in ("- DENIED: synthetic guard", "- FAILED: synthetic guard",
                 "- synthetic click -> INTERRUPTED (synthetic focus)",
                 "- synthetic click -> VISUAL REFRESH REQUIRED (synthetic change)",
                 "ACTION EFFECTS: " + json.dumps({"effect": "group_inconclusive", "private": "synthetic effect"})):
        trace.record("bemtevi_act", {"content": [{"type": "text", "text": line}]})
    trace.record("bemtevi_act", {"content": [{"type": "text", "text": "- synthetic click -> dry-run"}]})
    trace.record("bemtevi_act", {"content": []})
    summary = trace.summary()
    assert summary["unconfirmed_results"] == 6
    assert summary["blocked_actions"] == 2
    assert summary["simulated_actions"] == 1 and summary["accepted_actions"] == 0
    assert "synthetic" not in str(summary)
