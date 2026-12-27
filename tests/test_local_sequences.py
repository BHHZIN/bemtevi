import asyncio
import threading
from dataclasses import replace
from unittest.mock import Mock

import pytest

from bemtevi.config import Config
from bemtevi.core.affinity import TargetUnavailable
from bemtevi.core.batches import arrows_only, parse_batch, refresh_navigation
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.remote_hud import RemoteHud
from bemtevi.core.types import CommandParseError, ElementInfo, Mode
from bemtevi.mcp_server import build_server
from bemtevi.runtime import Runtime


def test_arrow_count_is_bounded_after_expansion():
    commands = parse_batch(["keys 5 up left down right"])
    assert [c.args["keys"] for c in commands] == ["up", "left", "down", "right"] * 5
    assert arrows_only(commands)
    assert not arrows_only(parse_batch(["keys 2 up", 'type "hello"']))
    assert len(parse_batch(["keys 6 up left down right"])) == 24


@pytest.mark.parametrize("text", ["keys 0 down", "keys 2 enter", "keys 3 ctrl+x", "keys 3",
                                  "keys 25 left", "keys 24 left", "seek_color red 20 1 0 50 5 0 0 20 20"])
def test_bad_suffix_rejects_entire_batch(text):
    with pytest.raises(CommandParseError):
        parse_batch(["click 12 90", text])


def page():
    obs = FakeDesktop().observe()
    window = replace(obs.foreground, title="Progress 15%", class_name="Chrome_WidgetWin_1")
    doc = ElementInfo(1, "DocumentControl", "Progress 15%", (0, 0, 800, 600), focused=True, runtime_id="33.12")
    return replace(obs, pinned=True, foreground=window, elements=[doc])


def test_changed_counters_require_same_live_document():
    old = page()
    now = replace(old, foreground=replace(old.foreground, title="Progress 20%"))
    desk = Mock(isolated=True)
    desk.matches_target.return_value = False
    desk.observe.return_value = now
    assert refresh_navigation(desk, old) is now
    for broken in (
        replace(now, foreground=replace(now.foreground, title="Invoice 20%")),
        replace(now, foreground=replace(now.foreground, hwnd=849)),
        replace(now, foreground=replace(now.foreground, rect=(0, 0, 20, 20))),
        replace(now, elements=[replace(now.elements[0], runtime_id="33.13")]),
        replace(now, elements=[replace(now.elements[0], password=True)]),
        replace(now, elements=[replace(now.elements[0], role="EditControl")]),
        replace(now, elements=[]),
    ):
        desk.observe.return_value = broken
        with pytest.raises(TargetUnavailable):
            refresh_navigation(desk, old)


def test_accessibility_tree_can_finish_loading_before_next_key():
    old = page()
    now = replace(old, foreground=replace(old.foreground, title="Progress 20%"))
    desk = Mock(isolated=True)
    desk.matches_target.side_effect = [False, True]
    desk.observe.side_effect = [replace(now, elements=[]), now]
    assert refresh_navigation(desk, old) is now
    assert desk.observe.call_count == 2


def test_panel_stop_cancels_only_the_active_batch(monkeypatch):
    hud = RemoteHud(auto_spawn=False)
    replies = iter(["ok epoch=1-2", "ok epoch=1-3"])
    monkeypatch.setattr(hud, "_call", lambda *a, **k: next(replies, "ok epoch=1-3"))
    current, following = threading.Event(), threading.Event()
    with hud.watch_stop(current):
        assert current.wait(2)
    with hud.watch_stop(following):
        assert not following.is_set()


def test_mcp_cancels_remaining_arrows_after_user_input(monkeypatch):
    rt = Runtime(Config(), desktop=FakeDesktop(), fake=True, headless=True, no_hooks=True)
    real = rt.executor.execute
    dispatched = []

    def run(cmd, *args, **kwargs):
        dispatched.append(cmd.args["keys"])
        result = real(cmd, *args, **kwargs)
        rt.executor.batch_stop.set()
        return result

    monkeypatch.setattr(rt.executor, "execute", run)
    result = asyncio.run(build_server(rt).call_tool(
        "bemtevi_act", {"commands": "keys 5 up right", "include_image": False}
    ))
    assert dispatched == ["up"] and "cancelado" in result.content[0].text


@pytest.mark.parametrize("mode", [Mode.DRY_RUN, Mode.GUIDE, Mode.REVIEW])
def test_seek_requires_local_bound_window_and_real_mode(mode):
    rt = Runtime(Config(), desktop=FakeDesktop(), fake=True, headless=True, no_hooks=True)
    result = asyncio.run(build_server(rt, client_mode=mode).call_tool(
        "bemtevi_act", {"commands": "seek_color red 20 1 10 500 450 20 20 500 380", "include_image": False}
    ))
    assert "DENIED" in result.content[0].text and not rt.desktop.calls


def chromium_workspace(monkeypatch, frames):
    from bemtevi.core import uia, workspace

    old = page()
    desk = object.__new__(workspace.WorkspaceDesktop)
    desk._closed = False
    desk.max_elements = 100
    target = old.foreground
    desk._rect = target.rect
    monitor = (0, 0, 1280, 720)
    desk.bind = workspace.Binding(target.hwnd, 50, target.process, target.class_name, monitor, monitor)
    desk._dialog_visible = lambda: False
    live = replace(target, title="Progress 20%")
    monkeypatch.setattr(workspace.windows, "window_info", lambda h: live)
    monkeypatch.setattr(workspace, "window_pid", lambda h: 50)
    monkeypatch.setattr(workspace, "_monitor", lambda h: (monitor, monitor))
    updates = iter(frames)

    def read(hwnd, **kwargs):
        nonlocal live
        title, elements = next(updates)
        live = replace(live, title=title)
        return elements

    monkeypatch.setattr(uia, "enumerate_bound_elements", read)
    l, t, r, b = target.rect
    return desk, replace(old, capture=(l, t, r - l, b - t))


def test_counter_can_advance_during_both_navigation_reads(monkeypatch):
    docs = page().elements
    frames = [("Progress 21%", docs), ("Progress 22%", docs)]
    desk, old = chromium_workspace(monkeypatch, frames)
    fresh = refresh_navigation(desk, old)
    assert fresh.foreground.title == "Progress 22%" and desk.matches_target(fresh.foreground)
    assert fresh.windows == [fresh.foreground] and fresh.image is None
    desk, old = chromium_workspace(monkeypatch, frames)
    with pytest.raises(TargetUnavailable):
        desk.observe(include_image=False)


@pytest.mark.parametrize("index", [0, 1])
@pytest.mark.parametrize("change", ["title", "focus", "runtime_id", "rect", "password"])
def test_counter_does_not_hide_document_or_title_change(monkeypatch, index, change):
    docs = page().elements
    frames = [("Progress 21%", docs), ("Progress 22%", docs)]
    if change == "title":
        frames[index] = ("Invoice 22%", docs)
    else:
        updates = {"focus": {"role": "EditControl"}, "runtime_id": {"runtime_id": "34"},
                   "rect": {"rect": (0, 0, 100, 100)}, "password": {"password": True}}
        frames[index] = (frames[index][0], [replace(docs[0], **updates[change])])
    desk, old = chromium_workspace(monkeypatch, frames)
    with pytest.raises(TargetUnavailable):
        refresh_navigation(desk, old)


def test_missing_focus_must_resolve_within_second_workspace_read(monkeypatch):
    frames = [("Progress 20%", []), ("Progress 21%", [])]
    desk, old = chromium_workspace(monkeypatch, frames)
    with pytest.raises(TargetUnavailable):
        refresh_navigation(desk, old)
    frames[1] = ("Progress 21%", old.elements)
    desk, old = chromium_workspace(monkeypatch, frames)
    assert refresh_navigation(desk, old).foreground.title == "Progress 21%"
