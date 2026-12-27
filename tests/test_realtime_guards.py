"""Live desktop boundary tests. No audio, screen capture, real input or network."""

import threading

import pytest

from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.overlay import NullHUD
from bemtevi.core.types import ActionResult, Mode
from bemtevi.realtime import RealtimeSession
from bemtevi.runtime import Runtime


class Backend:
    supports_video = False

    def __init__(self):
        self.results = []

    def start(self, session):
        pass

    def close(self):
        pass

    def send_tool_result(self, cid, name, result):
        self.results.append((cid, result))


@pytest.fixture
def live():
    cfg = Config()
    cfg.set("desktop.own_cursor", False)
    rt = Runtime(cfg, desktop=FakeDesktop(), hud=NullHUD(), headless=True, no_hooks=True, fake=True)
    session = RealtimeSession(rt, "fake:demo", backend=Backend(), enable_audio=False)
    session.start()
    yield session
    session.stop()
    rt.stop()


@pytest.mark.parametrize("name", ["act", "observe_screen"])
def test_paused_and_stopped_never_observe(live, monkeypatch, name):
    monkeypatch.setattr(live.runtime, "observe", lambda **kw: pytest.fail("unexpected observation"))
    live.pause_for_human()
    live.on_tool_call("paused", name, {"commands": "click #3"})
    live._tool_threads[-1].join(1)
    [(cid, result)] = live.backend.results
    assert cid == "paused" and result["wait_for_user"] and result["paused_by_user"]
    assert not result["results"] and "observation" not in result
    live.stop()
    live.on_tool_call("stopped", name, {})
    assert len(live.backend.results) == 1


@pytest.mark.parametrize("stop", [False, True])
def test_interruption_during_capture_discards_result(live, monkeypatch, stop):
    observe = live.runtime.observe

    def interrupt(**kwargs):
        obs = observe(**kwargs)
        if stop:
            live.stop()
        else:
            live.pause_for_human()
            live.resume()
        return obs

    monkeypatch.setattr(live.runtime, "observe", interrupt)
    live.on_tool_call("c", "act", {"commands": "click #3"})
    live._tool_threads[-1].join(1)
    assert not live.runtime.desktop.calls and live.obs is None
    if stop:
        assert not live.backend.results
    else:
        assert live.backend.results[0][1]["paused_by_user"]
        assert "observation" not in live.backend.results[0][1]


def test_private_cannot_be_disabled_by_tool(live):
    live.runtime.config.set("safety.private", True)
    live.backend.supports_video = True
    assert not live._want_video()
    result = live._run_tool("observe_screen", {"private": False})
    assert "windows:" not in result["observation"]
    assert live.obs.private and live.runtime.desktop.private_observations == 1


@pytest.mark.parametrize("mode", [Mode.GUIDE, Mode.DRY_RUN, Mode.REVIEW])
def test_tool_cannot_escalate(live, mode):
    live.mode = mode
    result = live._run_act({"commands": "click #4", "mode": "auto"})
    assert result["status"] == ("ok" if mode == Mode.DRY_RUN else "denied")
    assert not live.runtime.desktop.calls


@pytest.mark.parametrize("commands", ['click #3\ntype "unfinished', "click #3\n" * 25])
def test_preflight_rejects_whole_batch(live, commands):
    result = live._run_act({"commands": commands})
    assert result["status"] == "error" and not live.runtime.desktop.calls


@pytest.mark.parametrize("denied", [True, False])
def test_failed_action_never_reports_done_or_replays(live, monkeypatch, denied):
    events, calls = [], []
    live.on_event = events.append

    def fail(cmd, *args, **kwargs):
        calls.append(cmd.kind)
        return None, ActionResult(ok=denied, kind=cmd.kind, denied=denied, dry_run=True)

    monkeypatch.setattr(live.runtime.executor, "execute", fail)
    args = {"commands": 'click #3\npress enter\ndone "ok"'}
    result = live._run_act(args)
    assert result["status"] == ("denied" if denied else "error")
    assert live._run_act(args)["wait_for_user"]
    assert calls == ["click"] and not any(e["type"] == "done" for e in events)


def test_overlap_does_not_queue(live, monkeypatch):
    started = threading.Event()
    release = threading.Event()
    observe = live.runtime.observe

    def slow(**kwargs):
        started.set()
        release.wait(2)
        return observe(**kwargs)

    monkeypatch.setattr(live.runtime, "observe", slow)
    live.on_tool_call("a", "act", {"commands": "click #3"})
    try:
        assert started.wait(1)
        live.on_tool_call("b", "act", {"commands": "press enter"})
        live._tool_threads[-1].join(1)
        assert live.backend.results[0][0] == "b" and not live.backend.results[0][1]["retryable"]
    finally:
        release.set()
        live._tool_threads[0].join(2)
    assert ("press", "enter") not in live.runtime.desktop.calls


def test_takeover_mid_batch_drops_remaining_actions(live):
    def callback(event):
        if event["type"] == "action":
            live.pause_for_human()
            live.resume()

    live.on_event = callback
    result = live._run_act({"commands": 'click #3\npress enter\ndone "x"'})
    assert result["paused_by_user"] and "observation" not in result
    assert ("press", "enter") not in live.runtime.desktop.calls
    assert live.runtime.executor.batch_stop is None


@pytest.mark.parametrize("mode", [Mode.DRY_RUN, Mode.REVIEW])
def test_typed_content_omitted(live, monkeypatch, mode):
    live.mode = mode
    events = []
    live.on_event = events.append
    monkeypatch.setattr(live, "_status", lambda *args: events.append(args))
    result = live._run_act({"commands": 'type "synthetic-example"\ndone "typed synthetic-example"'})
    assert result["status"] == "done"
    assert "synthetic-example" not in repr((events, result))


def test_failed_refresh_stops_batch(live, monkeypatch):
    observe = live.runtime.observe
    calls = []

    def lose_window(**kwargs):
        if calls:
            raise RuntimeError("private details")
        calls.append(True)
        return observe(**kwargs)

    monkeypatch.setattr(live.runtime, "observe", lose_window)
    result = live._run_act({"commands": 'click #3\npress enter\ndone "ok"'})
    assert result["status"] == "error" and "private details" not in repr(result)
    assert ("press", "enter") not in live.runtime.desktop.calls and live.obs is None


def test_unverified_open_blocks_next_tool(live):
    live._run_act({"commands": "open notepad"})
    result = live._run_act({"commands": 'type "wrong window"'})
    assert result["status"] == "error" and not live.runtime.desktop.text


def test_sensitive_action_not_repeated_by_coordinate(live):
    live.mode = Mode.AUTO
    assert live._run_act({"commands": "click #4"})["status"] == "ok"
    assert live._run_act({"commands": "click 1145 637"})["status"] == "denied"
    assert live.runtime.desktop.calls.count(("sent", "")) == 1
