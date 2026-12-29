"""Real isolated QuickJS workers with synthetic, policy-like host callbacks."""

import json
import threading
import time

import pytest

from bemtevi.core.grammar import parse_line
from bemtevi.core.notebook import MAX_REFRESHES, MAX_SOURCE_BYTES, Notebook


def test_worker_launch_uses_actual_venv_interpreter_and_filters_secrets(tmp_path, monkeypatch):
    import os
    import sys

    from bemtevi.core.notebook import _worker_launch

    monkeypatch.setenv("OPENAI_API_KEY", "never-forward")
    monkeypatch.setenv("PYTHONPATH", "never-forward")
    monkeypatch.setenv("__PYVENV_LAUNCHER__", "untrusted")
    exe, env = _worker_launch(str(tmp_path))
    assert "OPENAI_API_KEY" not in env and "PYTHONPATH" not in env
    if (os.name == "nt" and sys.implementation.name == "cpython" and sys.prefix != sys.base_prefix
            and sys._base_executable and os.path.normcase(sys._base_executable) != os.path.normcase(sys.executable)):
        assert exe == sys._base_executable and env["__PYVENV_LAUNCHER__"] == sys.executable
    else:
        assert exe == sys.executable and "__PYVENV_LAUNCHER__" not in env


def test_worker_verification_failure_never_submits_code_or_input(monkeypatch):
    from bemtevi.core import notebook as module

    calls = []

    def reject(job, pid):
        raise RuntimeError("test verification failure")

    monkeypatch.setattr(module, "_verify_worker_job", reject)
    worker = Notebook()
    try:
        result = worker.run("click(12,13);", call=calls.append, observe=metadata, stop=lambda: False)
        assert result["status"] == "failed" and "resource limits" in result["detail"]
        assert not calls and worker._proc is None
    finally:
        worker.close()


def metadata(ref=3, **extra):
    return {"ok": True, "width": 320, "height": 240, "elements": [
        {"id": ref, "role": "Button", "name": "Test", "rect": [10, 20, 40, 50], "enabled": True},
        {"id": 8, "role": "Edit", "name": "PRIVATE_PASSWORD", "rect": [50, 60, 80, 90], "password": True},
    ], **extra}


@pytest.fixture
def notebook():
    instance = Notebook()
    try:
        yield instance
    finally:
        instance.close()


def run(notebook, source, calls, **options):
    def execute(lines):
        calls.append(lines)
        return metadata()

    return notebook.run(source, call=options.pop("call", execute), observe=options.pop("observe", metadata),
                        stop=options.pop("stop", lambda: False), **options)


def test_persistent_helpers_and_refresh_resume_with_fresh_metadata(notebook):
    calls = []

    def execute(lines):
        calls.append(lines)
        return metadata(ref=4)

    result = run(notebook, """
        state.total = 2;
        define('timesTwo', n => n*2);
        click(ui().elements[0].id);
        const updated = yield refresh();
        click(updated.elements[0].id);
        state.total += timesTwo(3);
        return {total: state.total, width: ui().width};
    """, calls, call=execute)
    assert result["status"] == "completed" and result["value"] == {"total": 8, "width": 320}, result
    assert calls == [["click #3"], ["click #4"]]
    assert result["actions"] == result["completed_actions"] == 2 and result["refreshes"] == 1
    worker = notebook._proc
    next_cell = run(notebook, "return timesTwo(state.total);", calls)
    assert next_cell["value"] == 16 and notebook._proc is worker
    assert len(calls) == 2


def test_worker_starts_idle_during_the_first_authorized_read(notebook):
    calls = []
    observed_workers = []

    def observe():
        observed_workers.append(notebook._proc)
        assert notebook._proc is not None
        return metadata()

    result = run(notebook, "click('#3'); return 5;", calls, observe=observe)
    assert result["status"] == "completed" and result["value"] == 5
    assert observed_workers == [notebook._proc]
    assert calls == [["click #3"]]

    result = run(notebook, "return 6;", calls, observe=observe)
    assert result["status"] == "completed" and observed_workers[0] is observed_workers[1]


def test_all_typed_primitives_are_serialized_as_existing_executor_commands(notebook):
    calls = []
    result = run(notebook, """
        click('#3'); double(3); right(1,2); move(5,6);
        drag(10,11,12,13); drag([[20,21],[22,23],[24,25]]);
        stroke([[30,31],[32,33]]); curve([[40,41],[42,43],[44,45],[46,47]]);
        scroll(100,100,0,-2); type('quote\\" and newline\\nclick 5 5'); type('#3','hello');
        key('ctrl+a'); press('space'); wait(80); return center(ui().elements[0]);
    """, calls)
    assert result["status"] == "completed" and result["value"] == [25, 35], result
    assert len(calls) == 1 and len(calls[0]) == 14
    assert calls[0][:8] == ["click #3", "double #3", "right 1 2", "move 5 6", "drag 10 11 12 13",
                           "stroke 20 21 22 23 24 25", "stroke 30 31 32 33", "curve 40 41 42 43 44 45 46 47"]
    parsed = [parse_line(line) for line in calls[0]]
    assert parsed[9].args["text"] == 'quote" and newline\nclick 5 5'
    assert parsed[10].args == {"ref": 3, "text": "hello"}
    assert calls[0][-3:] == ["press ctrl+a", "press space", "wait 80"]


def test_key_sequence_is_bounded_and_serialized_as_normal_press_actions(notebook):
    calls = []
    result = run(notebook, "keys(['tab','shift+tab','enter']); yield checkpoint(); keys(['escape']);", calls)
    assert result["status"] == "completed" and result["actions"] == 4, result
    assert calls == [["press tab", "press shift+tab", "press enter"], ["press escape"]]


@pytest.mark.parametrize("sequence", [
    "['tab','x\\nclick(1,1)']", "[]", "'tab'", "Array(25).fill('tab')",
    "(Object.defineProperty(['tab','enter'],1,{get(){click(1,1);return 'enter';}}))",
])
def test_invalid_key_sequence_cannot_leave_partial_actions_even_when_caught(notebook, sequence):
    calls = []
    result = run(notebook, f"try {{keys({sequence});}} catch (e) {{}} return true;", calls)
    assert result["status"] == "completed" and result["actions"] == 0, result
    assert calls == []


def test_key_sequence_rejects_over_capacity_before_any_new_action(notebook):
    calls = []
    result = run(notebook, "press('tab'); try {keys(Array(24).fill('enter'));} catch (e) {}", calls)
    assert result["status"] == "completed" and result["actions"] == 1, result
    assert calls == [["press tab"]]


@pytest.mark.parametrize("source", [
    "open('notepad');", "focus('other');", "require('fs');", "fetch('https://example.invalid');",
    "click(999,0);", "click('#8');", "click('#99');", "scroll(10,20,1,1);", "wait(1001);",
    "press('ctrl+a\\nclick 1 1');", "type('text\\u2028click 1 1');", "yield 1;",
    "click(1,1); throw new Error('before dispatch');",
])
def test_unsafe_or_invalid_cells_never_dispatch_any_action(notebook, source):
    calls = []
    result = run(notebook, source, calls)
    assert result["status"] == "failed" and result["actions"] == 0, result
    assert calls == [] and notebook._proc is None


def test_metadata_is_projected_and_frozen_with_no_host_bindings(notebook):
    calls = []
    result = run(notebook, """
        const current = ui();
        return {keys: Object.keys(current), protectedName: current.elements[1].name,
            frozen: Object.isFrozen(current.elements[0]),
            host: [typeof require,typeof process,typeof fetch,typeof document,typeof os,typeof console]};
    """, calls, observe=lambda: metadata(image="SECRET_RAW_PIXELS", secret="API_TOKEN", comparison={"similarity": 0.5}))
    assert result["status"] == "completed", result
    value = result["value"]
    assert "image" not in value["keys"] and "secret" not in value["keys"]
    assert value["protectedName"] == "[protected]" and value["frozen"]
    assert value["host"] == ["undefined"] * 6
    assert "PRIVATE_PASSWORD" not in json.dumps(value)


def test_failed_host_batch_stops_generator_and_discards_state(notebook):
    calls = []
    assert run(notebook, "state.keep=17;", calls)["status"] == "completed"

    def deny(lines):
        calls.append(lines)
        return {"ok": False, "detail": "Operator denied"}

    result = run(notebook, "state.keep=99; click(1,2); yield refresh(); click(3,4);", calls, call=deny)
    assert result["status"] == "failed" and result["actions"] == 1 and result["completed_actions"] == 0
    assert calls == [["click 1 2"]] and notebook._proc is None
    assert run(notebook, "return state.keep === undefined;", calls)["value"] is True


def test_explicit_checkpoint_replans_cancelled_suffix_from_certified_receipt(notebook):
    calls = []

    def execute(lines):
        calls.append(lines)
        if len(calls) == 1:
            return metadata(ref=4, safe_refresh=True, completed_actions=1)
        return metadata(ref=5)

    result = run(notebook, """
        state.prefix = 7;
        click(1,1); click(2,2);
        const fresh = yield checkpoint();
        if (fresh.receipt.status === 'replan') click(fresh.elements[0].id);
        return fresh.receipt;
    """, calls, call=execute)
    assert result["status"] == "completed", result
    assert result["value"] == {"status": "replan", "completed": 1, "cancelled": 1}
    assert calls == [["click 1 1", "click 2 2"], ["click #4"]]
    assert result["actions"] == 3 and result["completed_actions"] == 2 and result["replans"] == 1
    assert run(notebook, "return state.prefix;", calls)["value"] == 7


@pytest.mark.parametrize("source", ["click(1,1); yield refresh(); click(3,3);", "click(1,1);"])
def test_partial_host_receipt_never_resumes_legacy_refresh_or_final_batch(notebook, source):
    calls = []

    def execute(lines):
        calls.append(lines)
        return metadata(safe_refresh=True, completed_actions=0)

    result = run(notebook, source, calls, call=execute)
    assert result["status"] == "failed" and notebook._proc is None
    assert calls == [["click 1 1"]]


@pytest.mark.parametrize("receipt", [
    {"safe_refresh": True, "completed_actions": 2},
    {"safe_refresh": True, "completed_actions": -1},
    {"safe_refresh": True, "completed_actions": True},
    {"safe_refresh": True, "completed_actions": 1, "ok": False},
])
def test_malformed_or_denied_partial_receipts_cannot_dispatch_more_input(notebook, receipt):
    calls = []

    def execute(lines):
        calls.append(lines)
        return metadata(**receipt)

    result = run(notebook, "click(1,1); click(2,2); yield checkpoint(); click(3,3);", calls, call=execute)
    assert result["status"] == "failed" and notebook._proc is None
    assert calls == [["click 1 1", "click 2 2"]]


def test_operator_stop_prevents_resuming_even_certified_partial_receipt(notebook):
    calls, stopped = [], threading.Event()

    def execute(lines):
        calls.append(lines)
        stopped.set()
        return metadata(safe_refresh=True, completed_actions=1)

    result = run(notebook, "click(1,1); click(2,2); yield checkpoint(); click(3,3);", calls,
                 call=execute, stop=stopped.is_set)
    assert result["status"] == "stopped" and notebook._proc is None
    assert calls == [["click 1 1", "click 2 2"]]


def test_wait_for_checks_fresh_metadata_after_queued_action_and_bounded_waits(notebook):
    calls = []

    def execute(lines):
        calls.append(lines)
        return metadata(ref=3 if len(calls) < 3 else 4)

    result = run(notebook, """
        click(1,1);
        const ready=yield* waitFor(obs => obs.elements[0].id===4,{attempts:3,intervalMs:30});
        if(ready) click(ready.elements[0].id);
        return ready.elements[0].id;
    """, calls, call=execute)
    assert result["status"] == "completed" and result["value"] == 4
    assert calls == [["click 1 1"], ["wait 30"], ["wait 30"], ["click #4"]]
    assert result["refreshes"] == 3


def test_wait_for_exhaustion_returns_null_without_extra_input(notebook):
    calls = []
    result = run(notebook, "return yield* waitFor(obs => obs.elements[0].id===99,{attempts:2,intervalMs:1});", calls)
    assert result["status"] == "completed" and result["value"] is None
    assert calls == [["wait 1"], ["wait 1"]]


def test_wait_for_predicate_cannot_queue_actions(notebook):
    calls = []
    result = run(notebook, "yield* waitFor(() => {click(3,3); return false;});", calls)
    assert result["status"] == "failed" and calls == []


def test_comparison_diagnostics_project_only_valid_image_regions_and_capabilities(notebook):
    calls = []
    region = {"issue": "color_mismatch", "analysis_pixels": 20, "target_rect": [1, 2, 3, 4],
              "reference_rect": [8, 9, 10, 11], "reference_rgb": [24, 25, 26],
              "target_rgb": [1, 2, False], "private": "SECRET"}
    metrics = {"issue_regions": [region, {**region, "target_rect": [-1, 2, 3, 4]}, {**region, "issue": "SECRET"}],
               "frame_geometry": {"image_size": [320, 240], "capture_screen_xywh": [-1500, 60, 640, 480],
                                  "screen_pixels_per_image_pixel": [2.0, 2.0],
                                  "rect_convention": "full-image pixels, right and bottom exclusive", "private": "SECRET"}}
    capabilities = {"transport": "cdp", "coordinate_input": "page_cdp_or_window", "continuous_path": "page_cdp",
                    "physical_pointer_independent": True, "private": "SECRET", "irrelevant": 4}
    result = run(notebook, "return {c:ui().comparison, caps:ui().capabilities};", calls,
                 observe=lambda: metadata(comparison=metrics, capabilities=capabilities))
    assert result["status"] == "completed", result
    assert result["value"]["c"]["issue_regions"] == [{k: region[k] for k in (
        "issue", "analysis_pixels", "target_rect", "reference_rect", "reference_rgb")}]
    assert result["value"]["c"]["frame_geometry"] == {"image_size": [320, 240],
        "screen_pixels_per_image_pixel": [2.0, 2.0], "rect_convention": "full-image pixels, right and bottom exclusive"}
    assert result["value"]["caps"] == {k: capabilities[k] for k in ("transport", "coordinate_input", "continuous_path", "physical_pointer_independent")}
    assert "SECRET" not in json.dumps(result)


def test_cooperative_blender_capabilities_are_explicitly_whitelisted(notebook):
    capabilities = {"transport": "blender", "coordinate_input": "blender_events",
                    "continuous_path": "blender_events", "physical_pointer_independent": True,
                    "secret": "hidden"}
    result = run(notebook, "return ui().capabilities;", [], observe=lambda: metadata(capabilities=capabilities))
    assert result["status"] == "completed", result
    assert result["value"] == {k: capabilities[k] for k in (
        "transport", "coordinate_input", "continuous_path", "physical_pointer_independent")}


@pytest.mark.parametrize("source", [
    "state.obj={payload:'x'.repeat(70000),toJSON(){return {};}}; click(1,1);",
    "Object.defineProperty(state,'hidden',{value:'x'.repeat(70000),enumerable:false,configurable:true}); click(1,1);",
    "Object.defineProperty(state,'getter',{get(){click(1,1);return 1;},enumerable:true,configurable:true}); return 1;",
    "state.value=function(){return 1;}; click(1,1);",
    "state.obj=Object.create({hidden:'x'.repeat(70000)}); click(1,1);",
    "state[Symbol('hidden')]='x'.repeat(70000); click(1,1);",
    "state.cycle=state; click(1,1);",
    "state.date=new Date(0); click(1,1);",
    "state.items=[1,2];state.items.hidden='x'.repeat(70000);click(1,1);",
])
def test_state_validation_rejects_hidden_payload_and_non_json_descriptors_before_dispatch(notebook, source):
    calls = []
    result = run(notebook, source, calls)
    assert result["status"] == "failed", result
    assert calls == [] and notebook._proc is None


def test_successful_json_commit_preserves_in_cell_alias_and_discards_exotic_hidden_state(notebook):
    calls = []
    result = run(notebook, """
        state.items=[1]; const alias=state.items;
        yield refresh(); alias.push(2);
        const hidden=new Map([['payload','x'.repeat(70000)]]);
        Object.setPrototypeOf(hidden,Object.prototype);
        state.disguised=hidden;
        return state.items;
    """, calls)
    assert result["status"] == "completed" and result["value"] == [1,2], result
    result = run(notebook, """
        let internal = false;
        try { internal=Map.prototype.has.call(state.disguised,'payload'); } catch (e) {}
        return {items:state.items, keys:Object.keys(state.disguised), internal, proxy:typeof Proxy};
    """, calls)
    assert result["status"] == "completed" and result["value"] == {
        "items": [1,2], "keys": [], "internal": False, "proxy": "undefined",
    }, result


def test_old_reference_after_refresh_is_rejected_without_dispatch(notebook):
    calls = []
    def execute(lines):
        calls.append(lines)
        return metadata(ref=4)
    result = run(notebook, "click('#3'); yield refresh(); click('#3');", calls, call=execute)
    assert result["status"] == "failed" and result["completed_actions"] == 1
    assert calls == [["click #3"]]


@pytest.mark.parametrize("source", [
    "while(true){}", "let data=[]; while(true){data.push('x'.repeat(1000000));}",
    "state.tooBig='x'.repeat(70000); click(1,1);",
    "click(1,1); return 'x'.repeat(20000);",
    "for(let i=0;i<25;i++) click(1,1);",
])
def test_resource_and_action_limits_are_hard_and_reset_worker(notebook, source):
    calls = []
    start = time.monotonic()
    result = run(notebook, source, calls, timeout=5)
    assert result["status"] in {"failed", "stopped"}, result
    assert time.monotonic() - start < 5.5
    assert calls == [] and notebook._proc is None


def test_refresh_and_source_caps(notebook):
    calls, observations = [], []

    def observe():
        observations.append(1)
        return metadata()

    result = run(notebook, "for(let i=0;i<30;i++) yield refresh();", calls, observe=observe)
    assert result["status"] == "failed" and result["refreshes"] == MAX_REFRESHES
    assert len(observations) == MAX_REFRESHES + 1 and not calls
    result = run(notebook, " " * MAX_SOURCE_BYTES + ";", calls, observe=observe)
    assert result["status"] == "failed" and len(observations) == MAX_REFRESHES + 1


def test_operator_stop_kills_active_interpreter_and_no_new_action(notebook):
    calls = []
    assert run(notebook, "return 1;", calls)["status"] == "completed"
    old = notebook._proc
    stop = threading.Event()
    replies = []
    worker = threading.Thread(target=lambda: replies.append(run(notebook, "while(true){}", calls, stop=stop.is_set)))
    worker.start()
    time.sleep(0.05)
    stop.set()
    worker.join(2)
    assert not worker.is_alive() and replies[0]["status"] == "stopped"
    assert old.poll() is not None and notebook._proc is None and not calls


def test_cell_wall_deadline_signals_guarded_host_callback(notebook):
    calls = []
    assert run(notebook, "return 1;", calls)["status"] == "completed"
    cancelled = threading.Event()

    def execute(lines):
        calls.append(lines)
        assert cancelled.wait(2)
        return {"ok": False, "detail": "Batch cancelled"}

    result = run(notebook, "click(1,1); yield refresh(); click(2,2);", calls, call=execute,
                 timeout=0.3, cancel=cancelled.set)
    assert cancelled.is_set() and result["status"] == "stopped"
    assert calls == [["click 1 1"]] and notebook._proc is None


def control(ref, name, *, role="Button", rect=None, **extra):
    return {"id": ref, "name": name, "role": role, "rect": rect or [10, 20, 40, 50], **extra}


def plan_metadata(*elements, **extra):
    return metadata(elements=list(elements), elements_complete=True, **extra)


_SELECTION_PLAN = """
    const selected={role:'Button',name:'Select'};
    const destination={role:'Button',name:'Destination'};
    return yield* selectThen([selected],destination,{attempts:2,intervalMs:10});
"""


def test_selection_then_wait_resolves_moved_enabled_destination_from_fresh_metadata(notebook):
    calls = []

    def execute(lines):
        calls.append(lines)
        if len(calls) == 1:
            return plan_metadata(control(7, "Destination", enabled=False))
        return plan_metadata(control(11, "Destination", rect=[90, 40, 140, 80]))

    result = run(notebook, _SELECTION_PLAN, calls, call=execute,
                 observe=lambda: plan_metadata(control(3, "Select"), control(4, "Destination", enabled=False)))
    assert result["status"] == "completed", result
    assert result["value"] == {"status": "completed", "groups": 2, "completed": 2, "cancelled": 0, "replans": 0}
    assert calls == [["click #3"], ["wait 10"], ["click #11"]]
    assert result["completed_actions"] == 3  # ordinary wait consumes the existing action budget


@pytest.mark.parametrize("elements,reason", [
    ([control(7, "Destination"), control(8, "Destination", enabled=False)], "ambiguous_control"),
    ([control(7, "Destination", selectable=False)], "control_protected"),
    ([control(7, "Destination", visible=False)], "control_not_visible"),
    ([control(7, "Destination", rect=[-1, 20, 40, 50])], "control_not_visible"),
    ([control(7, "Destination", enabled=False)], "control_disabled"),
    ([], "control_missing"),
])
def test_selection_never_acts_on_ambiguous_invisible_disabled_or_missing_destination(notebook, elements, reason):
    calls = []

    def execute(lines):
        calls.append(lines)
        return plan_metadata(*elements)

    result = run(notebook, _SELECTION_PLAN, calls, call=execute,
                 observe=lambda: plan_metadata(control(3, "Select")))
    assert result["status"] == "completed" and result["value"]["status"] == "needs_observation", result
    assert result["value"]["reason"] == reason and result["value"]["completed"] == 1
    assert all(lines == ["wait 10"] for lines in calls[1:])
    assert calls[0] == ["click #3"]


def test_plan_retries_only_certified_semantic_suffix_with_new_ids(notebook):
    calls = []
    source = """
        return yield* runPlan([{actions:[{click:{role:'Button',name:'First'}},
            {click:{role:'Button',name:'Second'}}],verify:{role:'Button',name:'Finished'} }]);
    """

    def execute(lines):
        calls.append(lines)
        if len(calls) == 1:
            return plan_metadata(control(13, "First"), control(14, "Second"), safe_refresh=True, completed_actions=1)
        return plan_metadata(control(17, "Finished"))

    result = run(notebook, source, calls, call=execute,
                 observe=lambda: plan_metadata(control(3, "First"), control(4, "Second")))
    assert result["status"] == "completed", result
    assert result["value"] == {"status": "completed", "groups": 1, "completed": 2, "cancelled": 1, "replans": 1}
    assert calls == [["click #3", "click #4"], ["click #14"]]


def test_plan_never_retries_coordinate_suffix_even_if_certified_unsent(notebook):
    calls = []

    def execute(lines):
        calls.append(lines)
        return metadata(safe_refresh=True, completed_actions=1)

    source = "return yield* runPlan([{actions:[{click:[10,10]},{click:[20,20]}]}]);"
    result = run(notebook, source, calls, call=execute)
    assert result["status"] == "completed" and result["value"]["reason"] == "coordinate_requires_observation", result
    assert calls == [["click 10 10", "click 20 20"]]
    assert result["value"]["completed"] == 1


def test_plan_checks_coordinate_group_after_transition_before_dispatch(notebook):
    calls = []
    source = """
        return yield* runPlan([{actions:[{click:[10,10]}]},
          {waitFor:{role:'Button',name:'Next'}, actions:[{click:[25,30]}]}]);
    """

    def execute(lines):
        calls.append(lines)
        return plan_metadata(control(7, "Next", rect=[80, 90, 100, 120]))

    result = run(notebook, source, calls, call=execute)
    assert result["value"]["reason"] == "coordinate_requires_observation", result
    assert calls == [["click 10 10"]]


@pytest.mark.parametrize("failure", [{"ok": False, "detail": "Unknown delivery"},
                                     {"ok": True, "safe_refresh": True, "completed_actions": -1}])
def test_plan_never_retries_uncertain_or_invalid_receipt(notebook, failure):
    calls = []

    def execute(lines):
        calls.append(lines)
        return failure

    result = run(notebook, _SELECTION_PLAN, calls, call=execute,
                 observe=lambda: plan_metadata(control(3, "Select")))
    assert result["status"] == "failed", result
    assert calls == [["click #3"]]


def test_plan_interruption_after_selection_prevents_wait_and_destination(notebook):
    calls, stop = [], threading.Event()

    def execute(lines):
        calls.append(lines)
        stop.set()
        return plan_metadata(control(7, "Destination"))

    result = run(notebook, _SELECTION_PLAN, calls, call=execute, stop=stop.is_set,
                 observe=lambda: plan_metadata(control(3, "Select")))
    assert result["status"] == "stopped", result
    assert calls == [["click #3"]]


def test_incomplete_metadata_cannot_authorize_semantic_actions(notebook):
    calls = []
    result = run(notebook, _SELECTION_PLAN, calls,
                 observe=lambda: metadata(elements=[control(3, "Select")], elements_complete=False))
    assert result["value"]["reason"] == "metadata_incomplete", result
    assert not calls


def test_find_control_resolves_exact_unique_and_is_redacted(notebook):
    result = run(notebook, """
        return [findControl({name:'Unique',role:'Button'}).id,
                findControl({name:'unique',role:'Button'}),
                findControl({name:'Duplicate',role:'Button'}),
                findControl({name:'Hidden',role:'Button'})];
    """, [], observe=lambda: plan_metadata(control(3, "Unique"), control(4, "Duplicate"),
                   control(5, "Duplicate", enabled=False), control(6, "Hidden", visible=False)))
    assert result["value"] == [3, None, None, None], result


def test_wait_for_predicate_caught_error_cannot_leave_hidden_action(notebook):
    calls = []
    result = run(notebook, """
        try {yield* waitFor(() => {click(1,2); return true;});} catch(e) {}
        return true;
    """, calls)
    assert result["status"] == "completed" and result["actions"] == 0, result
    assert not calls


def test_plan_stop_during_certified_partial_group_never_resumes(notebook):
    calls, stop = [], threading.Event()

    def execute(lines):
        calls.append(lines)
        stop.set()
        return plan_metadata(control(14, "Second"), safe_refresh=True, completed_actions=1)

    source = """
        return yield* runPlan([{actions:[{click:{role:'Button',name:'First'}},
                {click:{role:'Button',name:'Second'}}]}]);
    """
    result = run(notebook, source, calls, call=execute, stop=stop.is_set,
                 observe=lambda: plan_metadata(control(3, "First"), control(4, "Second")))
    assert result["status"] == "stopped", result
    assert calls == [["click #3", "click #4"]]


def test_plan_stops_when_certified_suffix_target_becomes_ambiguous(notebook):
    calls = []
    source = """
        return yield* runPlan([{actions:[{click:{role:'Button',name:'First'}},
                {click:{role:'Button',name:'Second'}}]}]);
    """

    def execute(lines):
        calls.append(lines)
        return plan_metadata(control(9, "Second"), control(10, "Second"), safe_refresh=True, completed_actions=1)

    result = run(notebook, source, calls, call=execute,
                 observe=lambda: plan_metadata(control(3, "First"), control(4, "Second")))
    assert result["value"]["reason"] == "ambiguous_control", result
    assert calls == [["click #3", "click #4"]]


def test_plan_recovery_attempts_are_bounded(notebook):
    calls = []
    source = "return yield* runPlan([{actions:[{click:{role:'Button',name:'Test'}}]}],{retries:1});"

    def execute(lines):
        calls.append(lines)
        return metadata(ref=3+len(calls), safe_refresh=True, completed_actions=0)

    result = run(notebook, source, calls, call=execute)
    assert result["value"]["reason"] == "recovery_limit", result
    assert calls == [["click #3"], ["click #4"]]
    assert result["actions"] == 2 and result["value"]["completed"] == 0 and result["value"]["cancelled"] == 2


@pytest.mark.parametrize("group", ["{actions:[]}", "{actions:[{click:{name:'Test'}}]}",
    "{actions:[{click:[1,2,3]}]}", "{actions:[{click:[1,2]}], waitFor:{role:'Button'}}"])
def test_entire_plan_structure_is_validated_before_first_group_dispatch(notebook, group):
    calls = []
    result = run(notebook, f"return yield* runPlan([{{actions:[{{click:[1,1]}}]}},{group}]);", calls)
    assert result["status"] == "failed", result
    assert not calls


def test_nested_wait_for_predicate_cannot_unset_input_guard(notebook):
    calls = []
    result = run(notebook, """
        try {yield* waitFor(() => {waitFor(() => true).next(); click(1,2); return true;});} catch(e) {}
        return true;
    """, calls)
    assert result["status"] == "completed" and result["actions"] == 0, result
    assert not calls


@pytest.mark.parametrize("after_pause", [
    "click(1,2);",
    "try {click(1,2);} catch(e) {} return 99;",
    "result.status='completed';",
    "try {result.next.name='Different';} catch(e) {} return {status:'completed'};",
    "yield refresh(); click(1,2);",
    "yield checkpoint(); click(1,2);",
    "throw new Error('ignored pause');",
    "try {yield* runPlan([{actions:[{click:[1,2]}]}]);} catch(e) {} return true;",
])
def test_plan_pause_cannot_be_ignored_overwritten_or_followed_by_input(notebook, after_pause):
    calls, observations = [], []

    def observe():
        observations.append(True)
        return plan_metadata(control(3, "Select"))

    def execute(lines):
        calls.append(lines)
        return plan_metadata(control(7, "Destination"), control(8, "Destination"))

    source = """
        const result=yield* selectThen([{role:'Button',name:'Select'}],{role:'Button',name:'Destination'});
    """ + after_pause
    result = run(notebook, source, calls, call=execute, observe=observe)
    assert result["status"] == "completed", result
    assert result["value"] == {"status": "needs_observation", "group": 1, "reason": "ambiguous_control",
                               "next": {"role": "Button", "name": "Destination"}, "completed": 1,
                               "cancelled": 0, "replans": 0}
    assert calls == [["click #3"]] and len(observations) == 1
    assert result["refreshes"] == 1 and result["completed_actions"] == 1


def test_plan_pause_retains_only_state_from_before_pause_and_next_cell_can_run(notebook):
    calls = []
    source = """
        state.count=7;
        yield* selectThen([{role:'Button',name:'Missing'}],{role:'Button',name:'Destination'});
        state.count=99;
        return 'ignored';
    """
    result = run(notebook, source, calls, observe=lambda: plan_metadata(control(3, "Select")))
    assert result["value"]["status"] == "needs_observation", result
    assert calls == []
    result = run(notebook, "click(1,2); return state.count;", calls)
    assert result["status"] == "completed" and result["value"] == 7, result
    assert calls == [["click 1 2"]]
