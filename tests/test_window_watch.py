"""Synthetic window frames only. No Windows input, screen capture or remote MCP."""

import asyncio
import io
import json
import threading
from contextlib import ExitStack
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from bemtevi.agent_hub import AgentHub
from bemtevi.agent_link import AgentLink
from bemtevi.config import Config
from bemtevi.core import window_watch, workspace
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.batches import parse_batch
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.types import ActionResult, ElementInfo, Mode
from bemtevi.core.window_watch import VisualRefreshRequired, WindowWatch
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime


class Bound(FakeDesktop):
    isolated = True
    transport = "messages"
    dialog = False
    dot = None

    def __init__(self, hwnd=101, pid=1001):
        super().__init__(128, 80)
        self.foreground_hwnd = hwnd
        self.windows[0].hwnd = hwnd
        self.bind = SimpleNamespace(hwnd=hwnd, pid=pid)
        self.windows[0].rect = (-200, 20, -72, 100)
        self.reads = []

    def input_in_scope(self, point, foreground):
        return foreground == self.foreground_hwnd

    def _window(self):
        return self.windows[0]

    def _dialog_visible(self):
        return self.dialog

    def close(self):
        pass

    def observe(self, **kw):
        obs = super().observe(target_hwnd=self.foreground_hwnd, **kw)
        return replace(obs, capture=(-200, 20, 128, 80), private=True)

    def pixels(self, hwnd, rect):
        self.reads.append((hwnd, rect))
        image = Image.new("RGB", (128, 80), "white")
        if self.dot:
            image.putpixel(self.dot, (0, 0, 0))
        return image


@pytest.fixture
def desk(monkeypatch, tmp_path):
    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    desk = Bound()
    monkeypatch.setattr(workspace, "window_pixels", desk.pixels)
    return desk


@pytest.mark.parametrize("action", ["click 50 40", "double 50 40", "right 50 40",
                                    "drag 50 40 80 60", "drag 10 10 50 40"])
def test_only_local_changes_abort_and_buffers_are_dropped(desk, action):
    commands = parse_batch(["wait 100", action, action])
    obs = desk.observe(include_image=False)
    with WindowWatch(desk, obs, commands, threading.Event()) as watch:
        watch.check(commands[0], obs)
        desk.dot = (120, 10)
        watch.check(commands[1], obs)
        desk.dot = (50, 40)
        with pytest.raises(VisualRefreshRequired, match="regi"):
            watch.check(commands[2], obs)
        assert watch.frames >= 3 and watch.changes >= 1
        assert len(watch.latest) == 96 * 54 * 3
        assert set(desk.reads) == {(101, (-200, 20, -72, 100))}
    assert watch.latest is None and not watch.baseline and not watch.worker.is_alive()


def test_changed_control_center_triggers_refresh_before_dispatch(desk):
    obs = desk.observe(include_image=False)
    obs.elements = [ElementInfo(7, "ButtonControl", "Continue", (-160, 50, -140, 70))]
    commands = parse_batch(["wait 100", "click #7"])
    with WindowWatch(desk, obs, commands, None) as watch:
        watch.check(commands[0], obs)
        desk.dot = (50, 40)
        with pytest.raises(VisualRefreshRequired):
            watch.check(commands[1], obs)


def test_transient_change_is_observed_but_does_not_block_restored_target(desk):
    commands = parse_batch(["wait 100", "click 20 20"])
    obs = desk.observe(include_image=False)
    with WindowWatch(desk, obs, commands, threading.Event(), interval=0.05) as watch:
        watch.check(commands[0], obs)
        desk.dot = (20, 20)
        with watch.ready:
            assert watch.ready.wait_for(lambda: watch.changed, 2)
        desk.dot = None
        watch.check(commands[1], obs)
        assert not watch.changed and watch.changes >= 2


def test_boundary_after_last_command_reports_only_visual_evidence(desk):
    obs = desk.observe(include_image=False)
    commands = parse_batch(["press left", "press up"])
    with WindowWatch(desk, obs, commands, None) as watch:
        watch.check(commands[0], obs)
        watch.check(commands[1], obs)
        desk.dot = (30, 30)
        watch.finish()
        assert watch.effects == [False, True]
        assert "?+" in watch.summary()
        assert watch.frames >= 3


def test_path_evidence_checks_midpoint_and_distinguishes_unobserved_drag(desk):
    obs = desk.observe(include_image=False)
    commands = parse_batch(["stroke 20 40 108 40", "drag 20 60 108 60"])
    with WindowWatch(desk, obs, commands, None) as watch:
        watch.check(commands[0], obs)
        desk.dot = (64, 40)
        watch.check(commands[1], obs)
        watch.finish()
        assert watch.path_evidence[0]["effect"] == "local_change_observed"
        assert watch.path_evidence[1]["effect"] == "no_local_change_observed"
        assert "PATH VISUAL EVIDENCE" in watch.summary()


def test_calc_samples_each_completed_cell_without_interrupting_edit_mode(desk):
    obs = desk.observe(include_image=False)
    commands = parse_batch(['click 14 22', 'type "Q1"', "press tab", 'type "25"', "press enter"])
    with WindowWatch(desk, obs, commands, None, grid=True) as watch:
        for i, cmd in enumerate(commands):
            count = len(desk.reads)
            watch.check(cmd, obs)
            assert len(desk.reads) == count + (cmd.kind != "press")
            if cmd.kind == "press":
                desk.dot = (12 * i, 34)
        watch.finish()
        assert watch.effects == [False, True, True]
        assert watch.frames == 4


def test_codex_private_window_can_be_unpinned_but_cannot_change_owner(desk, monkeypatch):
    from bemtevi.core import window_watch
    from bemtevi.core.desktop import WindowsDesktop

    private = object.__new__(WindowsDesktop)
    private.window_capture_only = True
    assert window_watch.can_watch(private)
    monkeypatch.setattr(window_watch, "window_pid", lambda hwnd: 1234)
    owner = [1234]

    def current(hwnd, pid):
        if owner[0] != pid:
            raise TargetUnavailable("janela substituída")
        return desk._window()

    monkeypatch.setattr(window_watch, "_codex_window", current)
    obs = replace(desk.observe(include_image=False), pinned=False)
    cmd = parse_batch(["click 50 50"])
    with WindowWatch(private, obs, cmd, None) as watch:
        watch.check(cmd[0], obs)
        owner[0] = 5678
        with pytest.raises(TargetUnavailable):
            watch.finish()
        assert watch.stop.is_set() and not watch.effects


@pytest.mark.parametrize("change", [dict(hwnd=88), dict(rect=(0, 0, 128, 80)), dict(process="other"),
                                    dict(title="private"), dict(class_name="other")])
def test_changed_target_is_never_sampled(desk, change):
    commands = parse_batch(["wait 100", "click 20 20"])
    obs = desk.observe(include_image=False)
    with WindowWatch(desk, obs, commands, threading.Event()) as watch:
        desk.windows[0] = replace(desk._window(), **change)
        with pytest.raises(TargetUnavailable):
            watch.check(commands[0], obs)
    assert not desk.reads


def test_changed_identity_during_capture_discards_frame_and_cancels(desk, monkeypatch):
    def moved(*args):
        desk.dialog = True
        return desk.pixels(*args)

    monkeypatch.setattr(workspace, "window_pixels", moved)
    commands = parse_batch(["wait 100", "click 20 20"])
    obs = desk.observe(include_image=False)
    stop = threading.Event()
    with WindowWatch(desk, obs, commands, stop) as watch:
        with pytest.raises(TargetUnavailable):
            watch.check(commands[0], obs)
        assert not watch.frames and stop.is_set()


def test_cancel_blocked_capture_cannot_poison_next_batch(desk, monkeypatch):
    unblock = threading.Event()
    entered = threading.Event()

    def blocked(*args):
        entered.set()
        unblock.wait(2)
        raise RuntimeError("private")

    monkeypatch.setattr(workspace, "window_pixels", blocked)
    commands = parse_batch(["press up", "press down"])
    stop = threading.Event()
    with WindowWatch(desk, desk.observe(include_image=False), commands, stop, interval=0.05) as watch:
        assert entered.wait(2)
        stop.set()
    stop.clear()
    unblock.set()
    watch.worker.join(2)
    assert not watch.worker.is_alive() and not stop.is_set() and "private" not in watch.summary()


def test_independent_targets_capture_at_the_same_time(monkeypatch):
    entered = {101: threading.Event(), 102: threading.Event()}
    release = threading.Event()

    def pixels(hwnd, rect):
        entered[hwnd].set()
        release.wait(2)
        return Image.new("RGB", (128, 80), "white")

    monkeypatch.setattr(workspace, "window_pixels", pixels)
    first, second = Bound(101), Bound(102)
    commands = parse_batch(["wait 100", "click 20 20"])
    obs_one, obs_two = first.observe(include_image=False), second.observe(include_image=False)
    with WindowWatch(first, obs_one, commands, None, interval=30) as one:
        with WindowWatch(second, obs_two, commands, None, interval=30) as two:
            one.request.set()
            try:
                assert entered[101].wait(1)
                two.request.set()
                assert entered[102].wait(1), "Second authorized window could not capture during the first"
                assert not one.stop.is_set() and not two.stop.is_set()
            finally:
                release.set()
            one.check(commands[0], obs_one)
            two.check(commands[0], obs_two)
    assert not one.worker.is_alive() and not two.worker.is_alive()


def test_same_target_and_total_capture_limit_remain_fail_closed(monkeypatch):
    monkeypatch.setattr(window_watch, "_MAX_IN_FLIGHT_CAPTURES", 2)
    entered = {101: threading.Event(), 102: threading.Event()}
    release = threading.Event()
    reads = []

    def pixels(hwnd, rect):
        reads.append(hwnd)
        entered[hwnd].set()
        release.wait(2)
        return Image.new("RGB", (128, 80), "white")

    monkeypatch.setattr(workspace, "window_pixels", pixels)
    desks = [Bound(101), Bound(102), Bound(101), Bound(103)]
    commands = parse_batch(["click 20 20"])
    observations = [desk.observe(include_image=False) for desk in desks]
    with ExitStack() as stack:
        one, two, same, excess = [stack.enter_context(WindowWatch(desk, obs, commands, None, interval=30))
                                  for desk, obs in zip(desks, observations, strict=True)]
        try:
            one.request.set()
            assert entered[101].wait(1)
            # Conflicting HWND/PID must be rejected even with spare global capacity.
            with pytest.raises(TargetUnavailable):
                same.check(commands[0], observations[2])
            two.request.set()
            assert entered[102].wait(1)
            # Two stuck native captures fill this test's process-wide budget.
            with pytest.raises(TargetUnavailable):
                excess.check(commands[0], observations[3])
            assert reads == [101, 102]
        finally:
            release.set()
    assert not one.worker.is_alive() and not two.worker.is_alive()
    monkeypatch.setattr(workspace, "window_pixels", desks[3].pixels)
    with WindowWatch(desks[3], observations[3], commands, None, interval=30) as recovered:
        recovered.check(commands[0], observations[3])
    assert not window_watch._capture_targets


def test_closed_watcher_retains_native_capture_slot_only_until_worker_returns(monkeypatch):
    entered, release = threading.Event(), threading.Event()
    first, second = Bound(101), Bound(102)
    commands = parse_batch(["click 20 20"])
    obs1, obs2 = first.observe(include_image=False), second.observe(include_image=False)
    reads = []

    def pixels(hwnd, rect):
        reads.append(hwnd)
        if hwnd == 101:
            entered.set()
            release.wait(2)
        return Image.new("RGB", (128, 80), "white")

    monkeypatch.setattr(workspace, "window_pixels", pixels)
    with WindowWatch(first, obs1, commands, None, interval=30) as hung:
        hung.request.set()
        try:
            assert entered.wait(1)
            hung.close()
            assert hung.worker.is_alive()
            # A timeout/close cannot free a slot still used by PrintWindow.
            with WindowWatch(first, obs1, commands, None, interval=30) as conflict:
                with pytest.raises(TargetUnavailable):
                    conflict.check(commands[0], obs1)
            with WindowWatch(second, obs2, commands, None, interval=30) as unrelated:
                unrelated.check(commands[0], obs2)
            assert reads == [101, 102]
        finally:
            release.set()
            hung.worker.join(2)
    assert not hung.worker.is_alive() and not hung.frames
    with WindowWatch(first, obs1, commands, None, interval=30) as recovered:
        recovered.check(commands[0], obs1)
    assert not window_watch._capture_targets


@pytest.mark.parametrize("mode", [Mode.REVIEW, Mode.AUTO, Mode.GUIDE, Mode.DRY_RUN])
def test_mcp_rechecks_after_execution_without_exposing_frame(desk, mode, monkeypatch):
    rt = Runtime(Config(), desktop=desk, fake=True, headless=True, no_hooks=True)
    actions = []

    def execute(cmd, *a, **kw):
        desk.dot = (40, 40)
        actions.append(cmd.kind)
        return None, ActionResult(True, cmd.kind, "ok")

    monkeypatch.setattr(rt.executor, "execute", execute)
    result = asyncio.run(build_server(rt, client_mode=mode).call_tool(
        "bemtevi_act", {"commands": "click 10 10\nclick 40 40\npress down", "include_image": False}
    ))
    assert len(result.content) == 1
    if mode in (Mode.REVIEW, Mode.AUTO):
        assert actions == ["click"]
        assert "2 comando(s) cancelado(s)" in result.content[0].text
        assert "Janela local" in result.content[0].text
    else:
        assert not desk.reads and actions == ["click", "click", "press"]


def _refresh_fixture(desk, monkeypatch, failure=None):
    rt = Runtime(Config(), desktop=desk, fake=True, headless=True, no_hooks=True)
    hub = AgentHub()
    link = AgentLink(hub, pid_lookup=lambda _: desk.bind.pid)
    server = build_server(rt, agent_link=link, client_mode=Mode.REVIEW)
    actions = []
    original = desk.observe

    def execute(cmd, *args, **kwargs):
        desk.dot = (85, 40)
        actions.append(cmd.kind)
        return None, ActionResult(True, cmd.kind, "ok")

    def observe(**kwargs):
        fresh = original(**kwargs)
        if not kwargs.get("include_image", True):
            return fresh
        if actions and failure == "human":
            rt.human_paused.set()
        elif actions and failure == "dialog":
            desk.dialog = True
        elif actions and failure == "identity":
            desk.windows[0] = replace(desk._window(), title="Replaced")
        elif actions and failure == "lease":
            hub.cancel(link.session.id)
        with Image.new("RGB", fresh.image_size, "white") as image, io.BytesIO() as out:
            draw = ImageDraw.Draw(image)
            draw.rectangle((10, 10, 25, 25), fill="red" if actions and failure == "reference" else "black")
            if desk.dot:
                image.putpixel(desk.dot, (0, 0, 0))
            image.save(out, "PNG")
            return replace(fresh, image=out.getvalue(), image_mime="image/png")

    monkeypatch.setattr(rt.executor, "execute", execute)
    monkeypatch.setattr(desk, "observe", observe)
    return rt, link, server, actions


def _response_text(result):
    return "\n".join(item.text for item in result.content if item.type == "text")


def _gate_metrics(result):
    line = next(line for line in _response_text(result).splitlines() if line.startswith("VISUAL COMPARISON: "))
    return json.loads(line.removeprefix("VISUAL COMPARISON: "))


def test_notebook_checkpoint_replans_only_the_certified_unsent_suffix(desk, monkeypatch):
    pytest.importorskip("quickjs")
    rt, link, server, actions = _refresh_fixture(desk, monkeypatch)
    dispatched = []
    original = rt.executor.execute

    def execute(cmd, *args, **kwargs):
        dispatched.append((cmd.args.get("x"), cmd.args.get("y")))
        return original(cmd, *args, **kwargs)

    monkeypatch.setattr(rt.executor, "execute", execute)

    async def flow():
        await server.call_tool("bemtevi_observe", {})
        result = await server.call_tool("bemtevi_act", {"program":
            "click(10,40); click(85,40); const next=yield checkpoint(); "
            "if(next.receipt.status==='replan') click(10,60); return next.receipt;"})
        line = next(line for line in _response_text(result).splitlines() if line.startswith("NOTEBOOK: "))
        receipt = json.loads(line.removeprefix("NOTEBOOK: "))
        assert receipt["status"] == "completed", _response_text(result)
        assert receipt["replans"] == 1
        assert receipt["value"] == {"status": "replan", "completed": 1, "cancelled": 1}
        assert actions == ["click", "click"]
        assert dispatched == [(10,40), (10,60)]

    try:
        asyncio.run(flow())
    finally:
        server._bemtevi_close_notebook()
        link.close()
        rt.stop()


def test_notebook_later_uncertain_failure_cannot_reexpose_previous_recovery_frame(desk, monkeypatch):
    pytest.importorskip("quickjs")
    rt, link, server, actions = _refresh_fixture(desk, monkeypatch)
    original = rt.executor.execute

    def execute(cmd, *args, **kwargs):
        if actions:
            return None, ActionResult(False, cmd.kind, "uncertain delivery")
        return original(cmd, *args, **kwargs)

    monkeypatch.setattr(rt.executor, "execute", execute)

    async def flow():
        await server.call_tool("bemtevi_observe", {})
        result = await server.call_tool("bemtevi_act", {"program":
            "click(10,40); click(85,40); const next=yield checkpoint(); "
            "if(next.receipt.status==='replan') click(10,60); yield checkpoint();"})
        line = next(line for line in _response_text(result).splitlines() if line.startswith("NOTEBOOK: "))
        receipt = json.loads(line.removeprefix("NOTEBOOK: "))
        assert receipt["status"] == "failed", _response_text(result)
        assert receipt["state_reset"] is True and receipt["replans"] == 1
        assert not receipt.get("visual_refresh_required")
        assert not any(part.type == "image" for part in result.content)
        assert actions == ["click"]

    try:
        asyncio.run(flow())
    finally:
        server._bemtevi_close_notebook()
        link.close()
        rt.stop()


def test_recoverable_patch_refresh_returns_fresh_gate_and_usable_lease(desk, monkeypatch):
    rt, link, server, actions = _refresh_fixture(desk, monkeypatch)

    async def flow():
        first = await server.call_tool("bemtevi_observe", {"comparison": {
            "reference": [0, 0, 64, 80], "target": [64, 0, 128, 80], "verify_on_done": True,
        }})
        digest = _gate_metrics(first)["reference_digest"]
        partial = await server.call_tool("bemtevi_act", {"commands": "click 10 10\nclick 85 40\npress down"})
        report = _response_text(partial)
        assert "VISUAL REFRESH REQUIRED:" in report and "2 comando(s) cancelado(s)" in report, report
        assert "DENIED" not in report and "FAILED" not in report
        assert actions == ["click"]
        assert any(item.type == "image" for item in partial.content)
        assert _gate_metrics(partial)["reference_digest"] == digest
        assert link.snapshot and link.session.generation(*link.snapshot[:2]) == link.snapshot[2]
        # Replanning a new action must be able to reserve the newly observed
        # generation directly, without executing any of the cancelled commands.
        replanned = await server.call_tool("bemtevi_act", {"commands": "click 90 50"})
        assert "DENIED" not in _response_text(replanned) and actions == ["click", "click"]

    try:
        asyncio.run(flow())
    finally:
        link.close()
        rt.stop()


@pytest.mark.parametrize("failure", ["human", "dialog", "identity", "lease", "reference"])
def test_recoverable_patch_does_not_expose_frame_or_token_on_new_failure(desk, monkeypatch, failure):
    rt, link, server, actions = _refresh_fixture(desk, monkeypatch, failure)

    async def flow():
        await server.call_tool("bemtevi_observe", {"comparison": {
            "reference": [0, 0, 64, 80], "target": [64, 0, 128, 80], "verify_on_done": True,
        }})
        result = await server.call_tool("bemtevi_act", {"commands": "click 10 10\nclick 85 40\npress down"})
        report = _response_text(result)
        assert actions == ["click"]
        assert "DENIED" in report and "VISUAL REFRESH REQUIRED" not in report, report
        assert "VISUAL COMPARISON:" not in report
        assert all(item.type == "text" for item in result.content) and link.snapshot is None

    try:
        asyncio.run(flow())
    finally:
        link.close()
        rt.stop()


def browser_page(desk):
    desk.windows[0] = replace(desk._window(), class_name="Chrome_WidgetWin_1", title="Score 1")
    doc = ElementInfo(1, "DocumentControl", "Score", desk._window().rect, focused=True, runtime_id="1")
    return replace(desk.observe(include_image=False), elements=[doc])


def test_arrow_sequence_uses_one_visual_result_and_two_boundaries(desk):
    obs = browser_page(desk)
    commands = parse_batch(["keys 6 up left right down"])
    with WindowWatch(desk, obs, commands, None, navigation=True, interval=30) as watch:
        for cmd in commands:
            watch.check(cmd, obs)
        desk.dot = (30, 30)
        watch.finish()
        assert len(desk.reads) == 2
        assert watch.effects == [True]
        assert "sequência completa de setas" in watch.summary()


@pytest.mark.parametrize("change", ["dialog", "stop", "human", "title", "owner"])
def test_arrow_guards_remain_synchronous_between_visual_samples(desk, change):
    obs = browser_page(desk)
    commands = parse_batch(["keys 2 up"])
    human = threading.Event()
    with WindowWatch(desk, obs, commands, None, navigation=True, interval=30,
                     human_activity=human.is_set) as watch:
        watch.check(commands[0], obs)
        if change == "dialog":
            desk.dialog = True
        elif change == "stop":
            watch.stop.set()
        elif change == "human":
            human.set()
        elif change == "title":
            desk.windows[0] = replace(desk._window(), title="Other 2")
        else:
            desk.windows[0] = replace(desk._window(), process="other")
        with pytest.raises(TargetUnavailable):
            watch.check(commands[1], obs)
        assert len(desk.reads) == 1 and not watch.effects


def blender_page(desk):
    desk.transport = "blender"
    desk.windows[0] = replace(desk._window(), process="blender.exe", class_name="GHOST_WindowClass",
                              title="Scene [C:\\scratch\\Scene.blend] - Blender")
    return desk.observe(include_image=False)


def test_cooperative_key_sequence_shares_two_boundaries(desk):
    obs = blender_page(desk)
    assert window_watch.can_watch(desk)
    commands = parse_batch(["press tab", "press a", "press b", "press enter"])
    with WindowWatch(desk, obs, commands, None, interval=30) as watch:
        for cmd in commands:
            watch.check(cmd, obs)
        desk.dot = (30, 30)
        watch.finish()
        assert len(desk.reads) == 2
        assert watch.grouped_keys == 3 and watch.effects == [True]
        assert "sequência completa de teclas" in watch.summary()


def test_key_group_cannot_skip_next_coordinate_visual_boundary(desk):
    obs = blender_page(desk)
    commands = parse_batch(["press a", "press b", "click 50 40"])
    with WindowWatch(desk, obs, commands, None, interval=30) as watch:
        watch.check(commands[0], obs)
        watch.check(commands[1], obs)
        desk.dot = (50, 40)
        with pytest.raises(VisualRefreshRequired):
            watch.check(commands[2], obs)
        assert len(desk.reads) == 2 and watch.grouped_keys == 1


@pytest.mark.parametrize("change", ["dialog", "stop", "human", "title", "owner", "pid", "rect", "class"])
def test_cooperative_group_validates_target_between_each_key(desk, change):
    obs = blender_page(desk)
    commands = parse_batch(["press a", "press b"])
    human = threading.Event()
    with WindowWatch(desk, obs, commands, None, interval=30, human_activity=human.is_set) as watch:
        watch.check(commands[0], obs)
        if change == "dialog":
            desk.dialog = True
        elif change == "stop":
            watch.stop.set()
        elif change == "human":
            human.set()
        elif change == "title":
            desk.windows[0] = replace(desk._window(), title="Other [C:\\scratch\\Other.blend] - Blender")
        elif change == "owner":
            desk.windows[0] = replace(desk._window(), process="other")
        elif change == "pid":
            desk.bind.pid = 99
        elif change == "rect":
            desk.windows[0] = replace(desk._window(), rect=(0, 0, 128, 80))
        else:
            desk.windows[0] = replace(desk._window(), class_name="Other")
        with pytest.raises(TargetUnavailable):
            watch.check(commands[1], obs)
        assert len(desk.reads) == 1 and not watch.effects


def test_blender_dirty_marker_is_only_same_document_when_cooperatively_bound(desk):
    obs = blender_page(desk)
    commands = parse_batch(["press a", "press b"])
    with WindowWatch(desk, obs, commands, None, interval=30) as watch:
        watch.check(commands[0], obs)
        desk.windows[0] = replace(desk._window(), title="* " + obs.foreground.title)
        watch.check(commands[1], obs)
        watch.finish()
        watch.close()
        fresh = desk.observe(include_image=False)
        watch.verify_refresh(fresh)
        with pytest.raises(TargetUnavailable):
            watch.verify_refresh(obs)

    desk.transport = "messages"
    original = desk.observe(include_image=False)
    with WindowWatch(desk, original, commands, None, interval=30) as watch:
        watch.check(commands[0], original)
        desk.windows[0] = replace(desk._window(), title=obs.foreground.title)
        with pytest.raises(TargetUnavailable):
            watch.check(commands[1], original)


def test_cooperative_group_still_rejects_different_file_with_dirty_prefix(desk):
    obs = blender_page(desk)
    commands = parse_batch(["press a", "press b"])
    with WindowWatch(desk, obs, commands, None, interval=30) as watch:
        watch.check(commands[0], obs)
        desk.windows[0] = replace(desk._window(), title="* Scene [C:\\other\\Scene.blend] - Blender")
        with pytest.raises(TargetUnavailable):
            watch.check(commands[1], obs)
