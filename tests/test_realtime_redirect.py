"""RC12 Live tests using synthetic PCM and window frames."""
import time
from types import SimpleNamespace

from PIL import Image

from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.overlay import NullHUD
from bemtevi.realtime import RealtimeSession
from bemtevi.realtime.backends import FakeRealtimeBackend, WSRealtimeBackend
from bemtevi.realtime.protocol import OpenAIProtocol
from bemtevi.runtime import Runtime


def wait_until(check, timeout=2):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if check():
            return True
        time.sleep(0.01)
    return False


def make_rt():
    return Runtime(Config(), desktop=FakeDesktop(), hud=NullHUD(), headless=True, no_hooks=True, fake=True)


def test_voice_cancels_active_wait_and_drops_old_tool_result():
    rt = make_rt()
    backend = FakeRealtimeBackend()
    sess = RealtimeSession(rt, "fake:demo", backend=backend)
    sess.start()
    try:
        sess.on_tool_call("old", "act", {"commands": "wait 5000\npress enter"})
        assert wait_until(lambda: rt.executor.batch_stop is not None)
        cancellation = rt.executor.batch_stop
        # Explicit microphone input enabled, with synthetic PCM only.
        sess.enable_audio = True
        assert wait_until(lambda: sess._ready)
        sess.send_audio(b"\x00\x08" * 640)
        assert cancellation.is_set()
        assert wait_until(lambda: rt.executor.batch_stop is None)
        assert not rt.desktop.calls and not any(k == "tool_result" for k, _ in backend.calls)
        sess.on_tool_call("late", "act", {"commands": "press enter"})
        assert not rt.desktop.calls
        backend.feed_user_transcript("clique em salvar")
        assert sess._run_act({"commands": "click #3"})["status"] == "error"
        assert sess._run_tool("observe_screen", {})["status"] == "ok"
        assert sess._run_act({"commands": "click #3"})["status"] == "ok"
    finally:
        sess.stop()
        rt.stop()


def test_bound_private_opt_in_streams_during_wait_and_stops_on_rebind(monkeypatch):
    rt = make_rt()
    desk = rt.desktop
    desk.isolated = True
    desk.bind = SimpleNamespace(hwnd=101)
    desk._window = desk.foreground
    captures = []

    def capture(hwnd, rect):
        captures.append(hwnd)
        return Image.new("RGB", (320, 180), "red" if len(captures) % 2 else "blue")

    monkeypatch.setattr("bemtevi.realtime.video.window_pixels", capture)
    backend = FakeRealtimeBackend()
    sess = RealtimeSession(rt, "fake:demo", backend=backend, private=True, share_bound_video=True)
    sess.start()
    try:
        assert wait_until(lambda: backend.video)
        assert backend.video[0][:2] == b"\xff\xd8"
        previous = len(backend.video)
        sess.on_tool_call("batch", "act", {"commands": "wait 1500"})
        assert wait_until(lambda: rt.executor.batch_stop is not None)
        assert wait_until(lambda: len(backend.video) > previous, timeout=1.0)
        desk.bind = SimpleNamespace(hwnd=999)
        assert wait_until(lambda: sess._source is None)
        assert set(captures) == {101}
        assert sess._run_tool("observe_screen", {})["status"] == "error"
    finally:
        sess.stop()
        rt.stop()


def test_default_privacy_and_response_identity():
    rt = make_rt()
    backend = WSRealtimeBackend(OpenAIProtocol(), "synthetic")
    sess = RealtimeSession(rt, "fake:demo", backend=backend, private=True)
    backend.session = sess
    assert not sess.enable_audio and not sess._want_video()
    assert backend._accept_event({"type": "response.created", "response": {"id": "old"}})
    backend._invalidate_response()
    assert not backend._accept_event({"type": "response.function_call_arguments.done", "response_id": "old"})
    assert backend._accept_event({"type": "response.created", "response": {"id": "new"}})
    assert not backend._accept_event({"type": "response.output_audio.delta", "response_id": "old"})
    rt.stop()
