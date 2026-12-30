"""Only one authorized popup conversation can carry routine records between connections."""

from contextlib import closing

from bemtevi.core.notebook import Notebook
from bemtevi.core.routine_session import ConversationRoutines, read_routines, write_routines

VIEW = (101, 41, "created", "window", "frame", "messages", "review")
STEP = "{click:{role:'Button',name:'Open'},verify:{target:{role:'Button',name:'Close'},state:'visible'}}"


def test_conversation_slot_rejects_other_windows_tampering_and_expired_owners():
    with closing(ConversationRoutines()) as owner, closing(ConversationRoutines()) as other:
        data = {"open": [{"sample": 5}]}
        write_routines(owner.token, VIEW, data)
        assert read_routines(owner.token, VIEW) == data
        assert read_routines(other.token, VIEW) == {}
        assert read_routines(owner.token, (*VIEW, "different")) == {}
        assert read_routines(owner.token, None) == {}
        owner._slot.buf[40] ^= 1
        assert read_routines(owner.token, VIEW) == {}
        write_routines(owner.token, VIEW, data)
        write_routines(owner.token, VIEW, {"large": "x" * 66000})
        assert read_routines(owner.token, VIEW) == {}
        write_routines(owner.token, VIEW, data)
    assert read_routines(owner.token, VIEW) == {}


def test_scoped_record_survives_reconnect_without_js_state_or_automatic_input():
    calls = []
    opened = False

    def observe():
        controls = [{"id": 1, "role": "Button", "name": "Open", "rect": [1, 1, 10, 10]}]
        if opened:
            controls.append({"id": 2, "role": "Button", "name": "Close", "rect": [40, 2, 50, 9]})
        return {"ok": True, "width": 100, "height": 100, "elements_complete": True, "elements": controls}

    def action(lines):
        nonlocal opened
        calls.extend(lines)
        opened = True
        return {**observe(), "simulated": False}

    def cell(interpreter, js):
        return interpreter.run(js, call=action, observe=observe, stop=lambda: False)

    with closing(ConversationRoutines()) as owner:
        with closing(Notebook()) as initial:
            initial.routine_table = {}
            learned = cell(initial, f"state.x=3; return yield* learnRoutine('open',[{STEP}]);")
            assert learned["value"]["learned"] is True
            assert "routineTable" not in learned
            write_routines(owner.token, VIEW, initial.routine_table)
        opened = False
        with closing(Notebook()) as later:
            later.routine_table = read_routines(owner.token, VIEW)
            assert cell(later, "return [state.x===undefined,listRoutines()];")["value"] == [True, ["open"]]
            assert calls == ["click #1"]
            assert cell(later, "return yield* runRoutine('open');")["value"]["status"] == "completed"
            assert calls == ["click #1", "click #1"]
            assert cell(later, "return forgetRoutine('open');")["value"] is True
            assert not later.routine_table


def test_imported_actions_must_pass_the_checked_navigation_parser():
    with closing(Notebook()) as interpreter:
        interpreter.routine_table = {"unknown": [{"action": {"press": "ctrl+v"},
                                      "verify": {"target": {"role": "Button", "name": "Done"}, "state": "visible"}}]}
        calls = []
        report = interpreter.run("return yield* runRoutine('unknown');", call=lambda x: calls.append(x),
                                 observe=lambda: {"ok": True, "width": 100, "height": 100,
                                                  "elements_complete": True, "elements": []}, stop=lambda: False)
        assert not calls and report["status"] == "failed"
