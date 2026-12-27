from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest

from bemtevi import agent_hub
from bemtevi import demonstrations as demo
from bemtevi.config import Config
from bemtevi.core import hooks
from bemtevi.core.types import ElementInfo, Observation, WindowInfo
from bemtevi.core.workspace import contains


def anchor():
    return demo.Anchor(role="ButtonControl", rect=(2, 2, 60, 60), semantic="1" * 64, visual="2" * 64)


def gesture():
    return demo.Gesture(kind="click", points=((10, 10),), anchors=(anchor(),))


def routine(*actions):
    return demo.Routine(version=1, application="sample.exe", identity="3" * 64, dpi=96,
                        size=(100, 100), actions=actions or (gesture(),))


def test_versioned_serialization_and_preview(tmp_path):
    path = tmp_path / "routine.json"
    demo.save_routine(routine(), path)
    assert demo.load_routine(path) == routine()
    preview = demo.preview_routine(routine())
    assert preview == {
        "version": 1, "application": "sample.exe", "size": [100, 100], "action_count": 1,
        "actions": [{"kind": "click", "points": [[10, 10]], "button": "left"}],
    }
    with pytest.raises(FileExistsError):
        demo.save_routine(routine(), path)


@pytest.mark.parametrize("mutation", [
    lambda data: data.update(version=2),
    lambda data: data.pop("version"),
    lambda data: data.update(title="secreto"),
    lambda data: data.update(application="bitwarden.exe"),
    lambda data: data["actions"][0].update(kind="type"),
    lambda data: data["actions"][0].update(text="danger"),
    lambda data: data["actions"][0].update(points=[[100, 0]]),
    lambda data: data["actions"][0]["anchors"][0].update(role="EditControl"),
    lambda data: data["actions"][0]["anchors"][0].update(visual="texto"),
    lambda data: data["actions"][0]["anchors"][0].update(rect=[-2, 0, 30, 30]),
    lambda data: data["actions"][0].update(points=[[True, 1]]),
])
def test_schema_rejects_malformed_or_injected_content(tmp_path, mutation):
    path = tmp_path / "bad.json"
    data = json.loads(routine().model_dump_json())
    mutation(data)
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="Rotina inválida"):
        demo.load_routine(path)


class MockTarget:
    application = "sample.exe"
    identity = "3" * 64
    dpi = 96
    size = (100, 100)
    rect = (200, 100, 300, 200)
    pid = 555
    valid = True

    def __init__(self, hwnd):
        self.hwnd = hwnd

    def stable(self):
        return self.valid

    def check(self):
        if not self.valid:
            raise RuntimeError("Target changed")

    def manual_scope(self, point):
        return contains(self.rect, point)

    def anchor(self, point):
        return anchor()


@pytest.fixture
def recording(monkeypatch):
    class Hook:
        def __init__(self, recorder):
            self.recorder = recorder
            self.closed = False

        def start(self):
            return True

        def close(self):
            self.closed = True

    monkeypatch.setattr(demo, "_WindowsTarget", MockTarget)
    monkeypatch.setattr(demo, "_MouseHook", Hook)
    light = threading.Event()
    light.set()
    recorder = demo.DemonstrationRecorder(111, indicator=light.is_set)
    recorder.start()
    return recorder, light


def click(recorder, p=(210, 110)):
    recorder._event(hooks.WM_LBUTTONDOWN, p)
    recorder._event(hooks.WM_LBUTTONUP, p)


def test_scope_record_pause_scroll_drag(recording):
    recorder, _ = recording
    click(recorder, (10, 5))
    click(recorder)
    recorder.pause()
    click(recorder)
    recorder.resume()
    recorder._event(hooks.WM_MOUSEWHEEL, (212, 115), -240)
    recorder._event(hooks.WM_LBUTTONDOWN, (210, 110))
    recorder._event(hooks.WM_MOUSEMOVE, (215, 115))
    recorder._event(hooks.WM_LBUTTONUP, (230, 130))
    result = recorder.stop()
    assert [a.kind for a in result.actions] == ["click", "scroll", "drag"]
    assert result.actions[1].dy == 2
    assert result.actions[2].points == ((10, 10), (30, 30))
    assert recorder._hook.closed


def test_indicator_hidden_aborts_and_discards(recording):
    recorder, light = recording
    click(recorder)
    light.clear()
    assert not recorder._tick() and recorder.state == "failed" and recorder.action_count == 0
    with pytest.raises(RuntimeError):
        recorder.stop()


@pytest.mark.parametrize("kind", ["cancel", "timeout", "scope", "geometry"])
def test_recording_ends_safely(recording, kind):
    recorder, _ = recording
    click(recorder)
    if kind == "cancel":
        recorder.cancel()
        assert recorder.action_count == 0 and recorder.state == "cancelled"
    elif kind == "timeout":
        recorder._deadline = 0
        assert not recorder._tick()
        assert recorder.stop().actions == (gesture(),)
    elif kind == "scope":
        recorder._event(hooks.WM_LBUTTONDOWN, (210, 110))
        recorder._event(hooks.WM_MOUSEMOVE, (5, 5))
        assert recorder.state == "failed" and recorder.action_count == 0
    else:
        recorder.target.valid = False
        assert not recorder._tick() and recorder.action_count == 0


@pytest.fixture
def replay(monkeypatch, tmp_path):
    state = SimpleNamespace(clicks=[], risk=False, evidence=True, stop=threading.Event(), changed=False)
    hub = agent_hub.AgentHub(tmp_path / "hub.sqlite")
    monkeypatch.setattr(agent_hub, "AgentHub", lambda: hub)
    monkeypatch.setattr(demo, "runs_dir", lambda: tmp_path / "runs")
    monkeypatch.setattr(demo, "_WindowsTarget", MockTarget)
    monitor = demo.InputMonitor(mouse_takeover=True)
    monitor.start = lambda: True
    monitor.stop = lambda: None
    monitor._mouse_hook = monitor._kbd_hook = 1
    monkeypatch.setattr(demo, "InputMonitor", lambda **kwargs: monitor)
    state.monitor = monitor

    class Desktop:
        isolated = True
        transport = "messages"

        def __init__(self, selector, transport):
            assert selector == "hwnd:111:pid:555" and transport == "messages"
            self.bind = SimpleNamespace(hwnd=111, pid=555)
            self.window = WindowInfo(111, "Texto privado", "sample.exe", "Window", MockTarget.rect)
            self.closed = False
            state.desktop = self

        def connect_monitor(self, monitor, restore):
            assert not restore

        def input_in_scope(self, point, foreground):
            return contains((200, 0, 400, 300), point) if point else foreground == 111

        def observe(self, **kwargs):
            assert kwargs["private"] and not kwargs["include_image"]
            return Observation(0, (200, 0, 200, 300), (200, 100, 100, 100), (100, 100),
                               pinned=True, foreground=self.window, elements=[
                                   ElementInfo(1, "ButtonControl", "Excluir" if state.risk else "Ajustar",
                                               (202, 102, 260, 160), runtime_id="1.2")
                               ])

        def verify(self):
            if not state.evidence:
                raise RuntimeError("Controle alterado")

        def validate_element(self, hwnd, element):
            return hwnd == 111 and element.id == 1

        def foreground(self):
            return self.window

        def target_elevated(self, obs):
            return False

        def matches_target(self, window):
            return self.window == window

        def show_cursor(self, point):
            assert contains(MockTarget.rect, point)

        def cursor_pos(self):
            return (0, 0)

        def click_background(self, hwnd, x, y, *args, abort_check, **kwargs):
            self.verify()
            assert hub.list_agents()[0]["state"] == "running"
            if state.changed:
                monitor._on_mouse(hooks.WM_LBUTTONDOWN, 210, 110, False)
            if abort_check():
                return False, "cancelado"
            state.clicks.append((hwnd, x, y))
            return True, "delivered"

        def close(self):
            self.closed = True

    monkeypatch.setattr(demo, "_ReplayDesktop", Desktop)
    return state, hub


def run(state, actions=None, **kwargs):
    return demo.replay_routine(routine(*(actions or [gesture(), gesture()])), 111,
                               approved=kwargs.pop("approved", True), stop=state.stop,
                               config=kwargs.pop("config", Config()), **kwargs)


def test_real_executor_and_agent_hub(replay):
    state, hub = replay
    assert run(state) == 2
    assert state.clicks == [(111, 210, 110), (111, 210, 110)]
    assert state.desktop.closed and hub.list_agents() == []
    assert not state.monitor.scope_fn((10, 10), 12)


@pytest.mark.parametrize("reason", ["risk", "visual", "intervention", "mode", "review", "geometry"])
def test_replay_fails_before_input(replay, monkeypatch, reason):
    state, hub = replay
    kwargs = {}
    if reason == "risk":
        state.risk = True
    elif reason == "visual":
        state.evidence = False
    elif reason == "intervention":
        state.changed = True
    elif reason == "mode":
        kwargs["config"] = Config({"safety": {"mode": "guide"}})
    elif reason == "review":
        kwargs["approved"] = False
    else:
        monkeypatch.setattr(MockTarget, "dpi", 120)
    with pytest.raises((RuntimeError, PermissionError)):
        run(state, **kwargs)
    assert state.clicks == [] and hub.list_agents() == []
