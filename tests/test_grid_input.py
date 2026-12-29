"""Grid input uses a fake Calc name box and never touches a desktop."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from bemtevi.core import background, uia, workspace
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.grid_input import current_step, grid_step, parse_grid
from bemtevi.core.types import CommandParseError, ElementInfo, Observation, WindowInfo


def test_compact_grid_preserves_selection_values_and_policy():
    from bemtevi.core.grid_input import parse_grid_plan

    compact = parse_grid_plan("grid B3 80 90 Café,10|New York,09")
    regular = parse_grid_plan('grid B3 80 90 [["Café","10"],["New York","09"]]')
    assert compact == regular and compact.commands.width == regular.commands.width


@pytest.mark.parametrize("body", ["a,b|c", "a,=x", "a, b", "a,,b", "a,b|", "a,b\npress tab",
                                  "a,b|c,+4", "a,b,c,d,e,f,g,h,i,j,k,l,m", 'a,"b"', "a,1.5"])
def test_compact_grid_rejects_entire_unsafe_batch(body):
    from bemtevi.core.grid_input import parse_grid_plan

    with pytest.raises(CommandParseError):
        parse_grid_plan("grid B3 80 90 " + body)


@pytest.mark.parametrize(
    "body",
    [
        "",
        "null",
        "[]",
        "[[]]",
        "{}",
        "[1]",
        '[["one"],["x","y"]]',
        '[["one"],[1]]',
        '[["=A1"]]',
        '[["-23"]]',
        '[["+A"]]',
        '[["@fun"]]',
        '[[""]]',
        '[[" a"]]',
        '[["a "]]',
        r'[["a\r"]]',
        r'[["a\t"]]',
        r'[["\u0000"]]',
        '[["' + "a" * 65 + '"]]',
        "[" + ",".join(['["v"]'] * 13) + "]",
        '[["v"]]\npress tab',
    ],
)
def test_parse_rejects_whole_invalid_grid(body):
    with pytest.raises(CommandParseError):
        parse_grid("grid " + body)


def test_grid_expands_bounded_primitives_and_omits_text_from_raw():
    commands = parse_grid('grid [["São Paulo","12"],["Petrolina","49"]]')
    assert [cmd.args.get("keys") for cmd in commands[1::2]] == ["tab", "enter"] * 2
    assert all(cmd.kind == "type" and cmd.args["text"] not in cmd.raw for cmd in commands[::2])
    assert len(parse_grid("grid [" + ",".join(['["v"]'] * 12) + "]")) == 24


@pytest.fixture
def calc(monkeypatch):
    desk = object.__new__(workspace.WorkspaceDesktop)
    window = WindowInfo(44, "Doc — Calc", "soffice.bin", "SALFRAME", (-1000, 0, -100, 800))
    desk._window = lambda: window
    desk._rect = window.rect
    desk.fence = Mock()
    desk._guard = Mock()
    desk._calc, desk._location = True, "Z9"
    desk.bind = SimpleNamespace(hwnd=window.hwnd, class_name="SALFRAME")
    obs = Observation(
        0,
        window.rect,
        window.rect,
        (900, 800),
        foreground=window,
        pinned=True,
        elements=[
            ElementInfo(1, "ToolBarControl", "Formula toolbar", (-990, 15, -500, 50)),
            ElementInfo(2, "ComboBoxControl", "Z9", (-980, 20, -900, 45)),
        ],
    )
    monkeypatch.setattr(workspace, "window_pixels", Mock(side_effect=AssertionError))
    monkeypatch.setattr(background, "type_background", Mock(return_value=(True, "ok")))
    monkeypatch.setattr(background, "press_background", Mock(return_value=(True, "ok")))
    monkeypatch.setattr(uia, "IS_WINDOWS", False)
    monkeypatch.setattr(uia, "read_calc_location", Mock(return_value="Z9"))
    return desk, obs


def test_grid_observes_each_commit_without_replaying_or_capturing_frames(calc):
    desk, obs = calc
    batch = parse_grid('grid [["abc","123"],["def","456"]]')
    uia.read_calc_location.side_effect = [
        "Z9",
        "Z9",
        "Z9",
        "AA9",
        "AA9",
        "AA9",
        "Z10",
        "Z10",
        "Z10",
        "AA10",
        "AA10",
        "AA10",
        "Z11",
    ]
    for i, cmd in enumerate(batch):
        with grid_step(desk, obs, batch, i):
            if cmd.kind == "type":
                assert desk.type_background(44, **cmd.args)[0]
            else:
                assert desk.press_background(44, **cmd.args)[0]
        assert current_step(desk) is None
    assert desk._location == "Z11"
    assert background.type_background.call_count == background.press_background.call_count == 4
    assert desk.fence.arm.call_count == desk.fence.finish.call_count == len(batch)


@pytest.mark.parametrize("location", ["", None, "A1", "XFD9", "Z1048576", "Z9:AA9"])
def test_grid_requires_observed_single_cell_with_space_for_commits(calc, location):
    desk, obs = calc
    obs.elements = obs.elements[:1] + (
        [replace(obs.elements[1], name=location)] if location is not None else []
    )
    with pytest.raises(TargetUnavailable), grid_step(desk, obs, parse_grid('grid [["a","b"]]'), 0):
        pytest.fail("accepted unsafe selection")


@pytest.mark.parametrize("live", ["", None, "B2", InterruptedError()])
def test_grid_stops_on_uncertain_commit_and_clears_context(calc, live):
    desk, obs = calc
    batch = parse_grid('grid [["abc"]]')
    uia.read_calc_location.side_effect = ["Z9", live]
    with pytest.raises((TargetUnavailable, InterruptedError)), grid_step(desk, obs, batch, 1):
        desk.press_background(44, "enter")
    background.press_background.assert_called_once()
    assert current_step(desk) is None
    desk.fence.finish.assert_called_once()


def test_grid_cannot_replace_literal_with_formula_or_skip_normal_frame_checks(calc):
    desk, obs = calc
    with pytest.raises(TargetUnavailable), grid_step(desk, obs, parse_grid('grid [["abc"]]'), 0):
        desk.type_background(44, "=A1")
    background.type_background.assert_not_called()
    workspace.window_pixels.side_effect = None
    desk._settled_frame = Mock()
    desk.type_background(44, "=A1")
    workspace.window_pixels.assert_called_once()
    assert callable(background.type_background.call_args.kwargs["after_first"])
    desk._settled_frame.assert_called_once()


def test_grid_reads_live_name_box_without_scanning_the_window_between_keys(monkeypatch):
    import sys

    properties = []
    request = SimpleNamespace(AddProperty=properties.append)
    toolbar = {30003: 50021, 30001: (15, 5, 520, 36), 30005: "Formula toolbar"}
    box = {30003: 50003, 30001: (20, 10, 75, 20), 30005: "C1"}
    live = dict(box)
    live_snapshot = SimpleNamespace(GetCachedPropertyValue=live.get)
    update = Mock(return_value=live_snapshot)

    rows = [{**box, 30022: True}, box, toolbar]
    snapshot = SimpleNamespace(
        Length=len(rows),
        GetElement=lambda index: SimpleNamespace(
            GetCachedPropertyValue=rows[index].get,
            BuildUpdatedCache=update if index == 1 else None,
        ),
    )
    query = Mock(return_value=snapshot)
    api = SimpleNamespace(
        CreateCacheRequest=lambda: request,
        CreatePropertyCondition=lambda prop, value: value,
        CreateOrCondition=lambda *args: args,
    )
    auto = SimpleNamespace(
        ControlTypeNames={50003: "ComboBoxControl", 50021: "ToolBarControl"},
        ControlFromHandle=lambda hwnd: SimpleNamespace(Element=SimpleNamespace(FindAllBuildCache=query)),
        _AutomationClient=SimpleNamespace(instance=lambda: SimpleNamespace(IUIAutomation=api)),
    )
    monkeypatch.setitem(sys.modules, "uiautomation", auto)
    monkeypatch.setitem(sys.modules, "uiautomation.uiautomation", auto)
    monkeypatch.setattr(uia, "IS_WINDOWS", True)
    monkeypatch.setattr(uia, "read_calc_location", Mock(side_effect=AssertionError))
    read = uia.calc_grid_reader(33)
    assert read() == "C1"
    live[30005] = "D1"
    assert read() == "D1"
    live[30005] = ""
    assert read() == ""
    for prop, value in (
        (30008, True),
        (30019, True),
        (30022, True),
        (30001, (40, 20, 40, 10)),
        (30003, 50021),
    ):
        live.clear()
        live.update(box)
        live[prop] = value
        assert read() is None
    query.assert_called_once_with(4, (50021, 50003), request)
    assert update.call_count == 8
    assert set(properties) == {30001, 30003, 30005, 30008, 30019, 30022}
    update.side_effect = InterruptedError
    with pytest.raises(InterruptedError):
        read()


def test_grid_timeout_never_repeats_commit(calc, monkeypatch):
    desk, obs = calc
    monkeypatch.setattr(workspace, "time", SimpleNamespace(monotonic=Mock(side_effect=[0, 0, 1.21])))
    with pytest.raises(TargetUnavailable), grid_step(desk, obs, parse_grid('grid [["v"]]'), 1):
        desk.press_background(44, "enter")
    background.press_background.assert_called_once()


def test_grid_stops_before_typing_when_document_changes_during_accessibility_read(calc):
    desk, obs = calc
    desk.matches_target = Mock(side_effect=[True, True, False])
    with pytest.raises(TargetUnavailable), grid_step(desk, obs, parse_grid('grid [["v"]]'), 0):
        desk.type_background(44, "v")
    background.type_background.assert_not_called()


def test_grid_scope_drops_reader_even_when_execution_stops_early(calc, monkeypatch):
    import weakref

    from bemtevi.core.grid_input import grid_reader, grid_scope

    _, obs = calc
    readers = []

    def create(hwnd):
        def read():
            return "Z9"

        readers.append(weakref.ref(read))
        return read

    monkeypatch.setattr(uia, "calc_grid_reader", create)
    with pytest.raises(InterruptedError), grid_scope():
        assert grid_reader(obs.foreground)() == "Z9"
        assert grid_reader(obs.foreground)() == "Z9"
        assert len(readers) == 1
        with pytest.raises(TargetUnavailable):
            grid_reader(replace(obs.foreground, hwnd=51))
        raise InterruptedError
    assert readers[0]() is None
    with grid_scope():
        assert grid_reader(obs.foreground)() == "Z9"
        assert len(readers) == 2
    assert readers[1]() is None


def test_grid_delayed_commit_only_polls_unchanged_cell(calc, monkeypatch):
    desk, obs = calc
    clock = SimpleNamespace(monotonic=Mock(side_effect=[0, 0, 0.6, 0.9]), sleep=Mock())
    monkeypatch.setattr(workspace, "time", clock)
    uia.read_calc_location.side_effect = ["Z9", "Z9", "Z9", "Z10"]
    with grid_step(desk, obs, parse_grid('grid [["v"]]'), 1):
        assert desk.press_background(44, "enter")[0]
    background.press_background.assert_called_once()
    assert desk._location == "Z10"
    assert [call.args[0] for call in clock.sleep.call_args_list] == [0.008, 0.016]


@pytest.mark.parametrize("selection", ["Z9", "AA9", ""])
def test_grid_delayed_editor_rechecks_selection_before_text(calc, monkeypatch, selection):
    desk, obs = calc
    desk._office = True
    monkeypatch.setattr(background, "_thread_focus", Mock(side_effect=[0, 44, 44, 44]))
    monkeypatch.setattr(background, "_belongs_to", lambda hwnd, child: hwnd == child)
    monkeypatch.setattr(workspace, "time", SimpleNamespace(monotonic=lambda: 0, sleep=Mock()))
    uia.read_calc_location.side_effect = ["Z9", selection]
    with grid_step(desk, obs, parse_grid('grid [["v"]]'), 0):
        if selection == "Z9":
            assert desk.type_background(44, "v")[0]
            background.type_background.assert_called_once()
        else:
            with pytest.raises(TargetUnavailable):
                desk.type_background(44, "v")
            background.type_background.assert_not_called()
    workspace.time.sleep.assert_called_once()


@pytest.mark.parametrize("keys", ["enter", "tab"])
def test_grid_commit_releases_once_then_checks_selection_without_fixed_hold(monkeypatch, keys):
    events = []
    monkeypatch.setattr(background, "IS_WINDOWS", True)
    monkeypatch.setattr(background, "_focused_hwnd", lambda hwnd: hwnd)
    monkeypatch.setattr(background, "user32", SimpleNamespace(MapVirtualKeyW=lambda *args: 0))
    monkeypatch.setattr(background, "_post", lambda hwnd, msg, *args: events.append(msg) or True)
    monkeypatch.setattr(background, "time", SimpleNamespace(sleep=events.append))
    assert background.press_background(44, keys, grid_commit=True)[0]
    assert events == [background.WM_KEYDOWN, background.WM_KEYUP]
    events.clear()
    assert background.press_background(44, keys)[0]
    assert events == [background.WM_KEYDOWN, 0.02, background.WM_KEYUP]


def test_grid_interruption_after_commit_prevents_next_cell(calc):
    desk, obs = calc
    batch = parse_grid('grid [["A","B"]]')
    interrupted = Mock(return_value=False)

    def guard(hwnd, point, abort_check):
        if abort_check():
            raise InterruptedError()

    def commit(hwnd, keys, check, *, grid_commit):
        assert grid_commit and keys == "tab"
        interrupted.return_value = True
        return True, "posted"

    desk._guard.side_effect = guard
    background.press_background.side_effect = commit
    with pytest.raises(InterruptedError), grid_step(desk, obs, batch, 1):
        desk.press_background(44, "tab", abort_check=interrupted)
    assert desk._location == "Z9"
    assert current_step(desk) is None
    background.press_background.assert_called_once()
    background.type_background.assert_not_called()
    desk.fence.finish.assert_called_once()
