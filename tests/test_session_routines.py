"""Verified session routines with synthetic authorized host observations."""

import pytest

from bemtevi.core.notebook import Notebook

STEP = "{click:{role:'Button',name:'Open'},verify:{target:{role:'Button',name:'Close'},state:'visible'}}"


class Desktop:
    def __init__(self):
        self.open = False
        self.ref = 1
        self.calls = []
        self.simulated = False
        self.no_effect = False
        self.incomplete = False
        self.duplicate = False
        self.scope = 1
        self.metric = 0.1
        self.protected = False

    def observe(self):
        elements = [{"id": self.ref, "role": "Button", "name": "Open", "rect": [0, 0, 10, 10]}]
        if self.duplicate:
            elements.append({**elements[0], "id": 80})
        if self.open:
            elements.append({"id": 90, "role": "Button", "name": "Close", "rect": [10, 10, 20, 20]})
        if self.protected:
            elements.append({"id": 91, "role": "Edit", "name": "secret", "password": True,
                             "focused": True, "rect": [0, 0, 10, 10]})
        return {"ok": True, "width": 100, "height": 100, "elements_complete": not self.incomplete,
                "elements": elements, "comparison": {"scope_id": self.scope, "similarity": self.metric},
                "capabilities": {"transport": "cdp", "detached": True}}

    def call(self, lines):
        self.calls.append(lines)
        if not self.no_effect:
            self.open = True
            self.metric = 0.95
        return {**self.observe(), "simulated": self.simulated}

    def run(self, notebook, source):
        return notebook.run(source, call=self.call, observe=self.observe, stop=lambda: False)


@pytest.fixture
def notebook():
    worker = Notebook()
    try:
        yield worker
    finally:
        worker.close()


def test_verified_learning_then_reuse_with_fresh_reference_and_forget(notebook):
    desktop = Desktop()
    result = desktop.run(notebook, f"return yield* learnRoutine('open',[{STEP}]);")
    assert result["value"]["learned"] is True, result
    desktop.open = False
    desktop.ref = 7
    result = desktop.run(notebook, "return yield* runRoutine('open');")
    assert result["value"]["status"] == "completed", result
    assert desktop.calls == [["click #1"], ["click #7"]]
    assert desktop.run(notebook, "return listRoutines();")["value"] == ["open"]
    assert desktop.run(notebook, "return forgetRoutine('open');")["value"] is True
    assert desktop.run(notebook, "return listRoutines();")["value"] == []


@pytest.mark.parametrize("flag,reason,count", [
    ("no_effect", "verification_failed", 1),
    ("simulated", "action_not_delivered", 1),
    ("duplicate", "ambiguous_control", 0),
    ("incomplete", "verification_precondition_not_false", 0),
    ("open", "verification_precondition_not_false", 0),
])
def test_unverified_routine_never_saved_or_continued(notebook, flag, reason, count):
    desktop = Desktop()
    setattr(desktop, flag, True)
    result = desktop.run(notebook, f"yield* learnRoutine('open',[{STEP}]); click(3,3);")
    assert result["value"]["reason"] == reason, result
    assert len(desktop.calls) == count
    assert desktop.run(notebook, "return listRoutines();")["value"] == []


@pytest.mark.parametrize("action,command", [
    ("press:'w'", "press w"),
    ("click:[22,22]", "click 22 22"),
])
def test_visual_routine_requires_same_comparison_scope(notebook, action, command):
    desktop = Desktop()
    source = "return yield* learnRoutine('move',[{" + action + ",verify:{metric:'similarity',min:0.9}}]);"
    result = desktop.run(notebook, source)
    assert result["value"]["learned"] is True, result
    desktop.metric = 0.1
    desktop.scope = 2
    result = desktop.run(notebook, "return yield* runRoutine('move');")
    assert result["value"]["reason"] == "verification_precondition_not_false", result
    assert desktop.calls == [[command]]
    desktop.scope = 1
    result = desktop.run(notebook, "return yield* runRoutine('move');")
    assert result["value"]["status"] == "completed", result
    assert desktop.calls == [[command], [command]]


def test_protected_focus_blocks_saved_navigation(notebook):
    desktop = Desktop()
    desktop.protected = True
    result = desktop.run(notebook, "return yield* learnRoutine('move',[{press:'w',verify:{metric:'similarity',min:0.9}}]);")
    assert result["value"]["reason"] == "protected_focus", result
    assert desktop.calls == []


@pytest.mark.parametrize("source", [
    "learnRoutine('x',[{type:'secret',verify:{metric:'similarity',min:1}}])",
    "learnRoutine('x',[{press:'ctrl+v',verify:{metric:'similarity',min:1}}])",
    "learnRoutine('x',[{click:[3,3],verify:{target:{role:'Button',name:'Close'},state:'visible'}}])",
])
def test_invalid_routine_has_no_actions(notebook, source):
    desktop = Desktop()
    result = desktop.run(notebook, "return yield* " + source)
    assert result["status"] == "failed", result
    assert desktop.calls == []


def test_routines_expire_on_notebook_close(notebook):
    desktop = Desktop()
    assert desktop.run(notebook, f"return yield* learnRoutine('open',[{STEP}]);")["value"]["learned"]
    notebook.close()
    assert desktop.run(notebook, "return listRoutines();")["value"] == []


def test_visual_fence_cancels_routine_without_replay(notebook):
    desktop = Desktop()

    def fence(lines):
        desktop.calls.append(lines)
        return {**desktop.observe(), "safe_refresh": True, "completed_actions": 0, "simulated": False}

    result = notebook.run(f"return yield* learnRoutine('open',[{STEP}]);", call=fence,
                          observe=desktop.observe, stop=lambda: False)
    assert result["value"]["reason"] == "action_not_confirmed", result
    assert desktop.calls == [["click #1"]]
    assert desktop.run(notebook, "return listRoutines();")["value"] == []


def test_cancelled_executor_cannot_save_a_routine(notebook):
    desktop = Desktop()
    cancelled = False

    def cancel_after_action(lines):
        nonlocal cancelled
        observed = desktop.call(lines)
        cancelled = True
        return observed

    result = notebook.run(f"return yield* learnRoutine('open',[{STEP}]);", call=cancel_after_action,
                          observe=desktop.observe, stop=lambda: cancelled)
    assert result["status"] == "stopped", result
    assert desktop.run(notebook, "return listRoutines();")["value"] == []


def test_shared_cdp_routine_stays_inside_original_page_rect(notebook):
    desktop = Desktop()
    raw_observe = desktop.observe
    rect = [10, 10, 80, 80]

    def observe():
        return {**raw_observe(), "capabilities": {"transport": "cdp", "detached": False, "page_rect": rect}}

    desktop.observe = observe
    result = desktop.run(notebook, "return yield* learnRoutine('move',[{click:[22,22],verify:{metric:'similarity',min:0.9}}]);")
    assert result["value"]["learned"] is True, result
    desktop.metric = 0.1
    rect[0] = 11
    result = desktop.run(notebook, "return yield* runRoutine('move');")
    assert result["value"]["reason"] == "coordinate_viewport_changed", result
    assert desktop.calls == [["click 22 22"]]


@pytest.mark.parametrize("point", ["[10,22]", "[79,22]", "[9,22]"])
def test_shared_cdp_routine_rejects_page_border_and_chrome(notebook, point):
    desktop = Desktop()
    raw_observe = desktop.observe

    def observe():
        return {**raw_observe(), "capabilities": {"transport": "cdp", "detached": False, "page_rect": [10, 10, 80, 80]}}

    desktop.observe = observe
    source = "return yield* learnRoutine('move',[{click:" + point + ",verify:{metric:'similarity',min:0.9}}]);"
    result = desktop.run(notebook, source)
    assert result["value"]["reason"] == "coordinate_out_of_bounds", result
    assert desktop.calls == []


def test_exclusive_page_routine_requires_a_fresh_viewport_and_local_authorization(notebook):
    desktop = Desktop()
    original = desktop.observe
    caps = {"transport": "messages", "coordinate_input": "accessibility_or_messages", "focus_mode": "exclusive",
            "page_rect": [10, 10, 90, 90], "physical_pointer_independent": True}
    desktop.observe = lambda: {**original(), "capabilities": caps}
    taught = desktop.run(notebook, "return yield* learnRoutine('walk',[{click:[50,50],verify:{metric:'similarity',min:0.9}}]);")
    assert taught["value"]["learned"]
    desktop.metric = 0.1
    caps.pop("focus_mode")
    replay = desktop.run(notebook, "return yield* runRoutine('walk');")
    assert replay["value"]["status"] == "needs_observation"
    assert len(desktop.calls) == 1
