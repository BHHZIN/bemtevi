"""Synthetic window frames only. No Windows input, screen capture or remote MCP."""

import asyncio
import threading
from dataclasses import replace

import pytest
from PIL import Image

from bemtevi.config import Config
from bemtevi.core import workspace
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.batches import parse_batch
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.types import ActionResult, ElementInfo, Mode
from bemtevi.core.window_watch import WindowWatch
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime


class Bound(FakeDesktop):
    isolated = True
    transport = "messages"
    dialog = False
    dot = None

    def __init__(self):
        super().__init__(128, 80)
        self.windows[0].rect = (-200, 20, -72, 100)
        self.reads = []

    def input_in_scope(self, point, foreground):
        return foreground == 101

    def _window(self):
        return self.windows[0]

    def _dialog_visible(self):
        return self.dialog

    def observe(self, **kw):
        obs = super().observe(target_hwnd=101, **kw)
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
        with pytest.raises(TargetUnavailable, match="regi"):
            watch.check(commands[2], obs)
        assert watch.frames >= 3 and watch.changes >= 1
        assert len(watch.latest) == 96 * 54 * 3
        assert set(desk.reads) == {(101, (-200, 20, -72, 100))}
    assert watch.latest is None and not watch.baseline and not watch.worker.is_alive()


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
