"""Effect verification uses only synthetic controls and images."""

import asyncio
import io
import json
from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.types import ActionResult, ElementInfo
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime


@pytest.fixture
def session(monkeypatch, tmp_path):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    desktop = FakeDesktop(width=400, height=240)
    desktop.windows[0].rect = (0, 0, 400, 240)
    state = {"selected": None, "toggle": None, "target_visual": False, "peripheral": 0, "popup": False, "open_on_click": False, "select_on_click": False, "dispatches": []}
    original = desktop.observe

    def observe(**kwargs):
        obs = original(**kwargs)
        selector = ElementInfo(7, "RadioButtonControl", "Mode selector", (40, 30, 100, 60), runtime_id="17")
        selector.selected = state["selected"]
        selector.toggle_state = state["toggle"]
        # UIA can expose a small nested text item at the actual click position.
        label = ElementInfo(8, "TextControl", "Selector label", (50, 35, 95, 53), runtime_id="18", depth=1)
        other = ElementInfo(9, "ButtonControl", "Other control", (250, 30, 330, 60), runtime_id="19")
        image = None
        if kwargs.get("include_image", True):
            with Image.new("RGB", (400, 240), "white") as frame, io.BytesIO() as buffer:
                draw = ImageDraw.Draw(frame)
                draw.rectangle((40, 30, 100, 60), fill="green" if state["target_visual"] else "gray")
                draw.rectangle((330, 180, 395, 235), fill=(state["peripheral"] % 256, 0, 128))
                frame.save(buffer, "PNG")
                image = buffer.getvalue()
        elements = [selector, label, other]
        if state["popup"]:
            elements.append(ElementInfo(10, "MenuItemControl", "New option", (230, 130, 320, 162), runtime_id="20"))
        return replace(obs, elements=elements if kwargs.get("include_elements", True) else [],
                       elements_complete=True, image=image, image_mime="image/png")

    desktop.observe = observe
    runtime = Runtime(Config(), desktop=desktop, fake=True, headless=True, no_hooks=True)
    server = build_server(runtime)

    def execute(command, _, mode, **kwargs):
        from bemtevi.core.types import Mode

        if mode == Mode.DRY_RUN:
            return None, ActionResult(True, command.kind, dry_run=True)
        state["dispatches"].append(command.kind)
        if command.kind in ("click", "right", "double"):
            state["peripheral"] += 32
            if state["open_on_click"]:
                state["popup"] = True
            if state["select_on_click"]:
                state["selected"] = True
        return None, ActionResult(True, command.kind)

    monkeypatch.setattr(runtime.executor, "execute", execute)

    def call(tool, **options):
        result = asyncio.run(server.call_tool(tool, options))
        return "\n".join(item.text for item in result.content if item.type == "text")

    def act(commands, **options):
        return call("bemtevi_act", commands=commands, **options)

    try:
        yield state, call, act
    finally:
        runtime.stop()


def receipt(report):
    line = next(row for row in report.splitlines() if row.startswith("ACTION EFFECTS: "))
    return json.loads(line.removeprefix("ACTION EFFECTS: "))


def test_selection_receipt_uses_accessible_state_without_image(session):
    state, call, act = session
    state["selected"] = False
    call("bemtevi_observe", include_image=False)
    report = act("click 60 43", include_image=False)
    assert "dispatch acknowledged" in report
    observed = receipt(report)
    assert observed["dispatched"] == 1 and observed["effect"] == "selection_state_unchanged"
    assert observed["completion_pending"] and observed["selection_state"]["selected"] == {"before": False, "after": False}
    assert "ACTION VERIFICATION PENDING" in act('done "finished"')
    assert state["dispatches"] == ["click"]
    # A later verified accessibility state resolves the completion gate.
    state["selected"] = True
    call("bemtevi_observe", include_image=False)
    assert "ACTION VERIFICATION PENDING" not in act('done "finished"')
    assert state["dispatches"][-1] == "done"


def test_repeated_coordinates_and_ref_cannot_be_replayed_despite_peripheral_change(session):
    state, call, act = session
    call("bemtevi_observe")
    first = receipt(act("click #7"))
    assert first["effect"] == "no_local_change_observed" and not first["completion_pending"]
    second = receipt(act("click 58 45"))
    assert second["effect"] == "no_local_change_observed" and second["completion_pending"]
    call("bemtevi_observe")
    assert "repeated input" in act("click 62 47")
    assert "ACTION VERIFICATION PENDING" in act('done "finished"')
    assert state["dispatches"] == ["click", "click"]


def test_explicit_toggle_unchanged_even_when_target_repaints_and_done_same_batch(session):
    state, call, act = session
    state["toggle"] = 0
    call("bemtevi_observe")
    state["target_visual"] = True
    report = act('click #7\ndone "finished"')
    assert receipt(report)["effect"] == "selection_state_unchanged"
    assert "ACTION VERIFICATION PENDING" in report
    assert state["dispatches"] == ["click"]


def test_visual_progress_at_target_can_resolve_repeated_visual_only_uncertainty(session):
    state, call, act = session
    call("bemtevi_observe")
    act("click #7")
    act("click #7")
    assert "repeated input" in act("click #7")
    state["target_visual"] = True
    call("bemtevi_observe")
    assert "repeated input" not in act("click #7")
    assert "ACTION VERIFICATION PENDING" not in act('done "finished"')


def test_different_controls_and_group_are_not_individual_verification(session):
    state, call, act = session
    call("bemtevi_observe")
    report = act("click #7\nclick #9")
    assert receipt(report)["effect"] == "group_inconclusive"
    assert receipt(report)["window_visual_change"]
    # An interleaved attempt at the same first control still contributes to a
    # repeat even when other controls and peripheral pixels have changed.
    report = act("click #7")
    assert receipt(report)["completion_pending"]
    assert "repeated input" in act("click #7")
    assert state["dispatches"] == ["click", "click", "click"]


def test_dry_run_does_not_create_evidence_or_repeat_block(session):
    state, call, act = session
    state["selected"] = False
    call("bemtevi_observe")
    for _ in range(3):
        report = act("click #7", mode="dry-run")
        assert "dry-run" in report and "ACTION EFFECTS" not in report
    assert state["dispatches"] == []
    assert receipt(act("click #7"))["effect"] == "selection_state_unchanged"
    assert state["dispatches"] == ["click"]

def test_preexisting_menu_state_is_not_credited_to_the_dispatch(session):
    state, call, act = session
    call("bemtevi_observe")
    # Expose a menu only in the next post-action observation.
    state["popup"] = True
    report = act("click #7")
    # The live pre-read already saw the popup, so a preexisting state cannot
    # be credited to the subsequent dispatch.
    assert receipt(report)["effect"] == "no_local_change_observed"

def test_new_interactive_controls_are_observed_even_when_target_pixels_unchanged(session):
    state, call, act = session
    call("bemtevi_observe")
    state["open_on_click"] = True
    assert receipt(act("click #7"))["effect"] == "interactive_structure_change_observed"


def test_selection_change_reports_before_and_after_accessibility_state(session):
    state, call, act = session
    state["selected"] = False
    state["select_on_click"] = True
    call("bemtevi_observe", include_image=False)
    observed = receipt(act("click #7", include_image=False))
    assert observed["effect"] == "semantic_change_observed"
    assert observed["selection_state"]["selected"] == {"before": False, "after": True}
    assert not observed["completion_pending"]
    assert "ACTION VERIFICATION PENDING" not in act('done "finished"')
