from __future__ import annotations

import base64
import json
import threading
import time

import pytest

from bemtevi.config import Config
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.overlay import NullHUD
from bemtevi.realtime import RealtimeError, RealtimeSession
from bemtevi.realtime.backends import (
    FakeRealtimeBackend,
    RealtimeBackendError,
    WSRealtimeBackend,
    make_backend,
)
from bemtevi.realtime.protocol import (
    GeminiProtocol,
    OpenAIProtocol,
    ProtocolError,
    QwenProtocol,
    make_protocol,
    split_realtime_spec,
)
from bemtevi.runtime import Runtime


class RecHUD(NullHUD):
    def __init__(self, confirm_answer: bool = False):
        super().__init__(answers=[confirm_answer])
        self.statuses: list[tuple[str, str]] = []
        self.annotations: list[tuple[list[dict], float]] = []
        self.anchors: list[tuple[str, object]] = []

    def status(self, text: str, state: str = "info") -> None:
        self.statuses.append((text, state))

    def annotate(self, items, ttl_s: float = 2.5) -> None:
        self.annotations.append((items, ttl_s))

    def ask_confirm(self, text: str, timeout_s: float = 45.0, anchor=None) -> bool:
        self.anchors.append((text, anchor))
        return super().ask_confirm(text, timeout_s, anchor)


def _rt(confirm_answer: bool = False):
    cfg = Config()
    cfg.set("desktop.own_cursor", False)  # keep classic foreground assertions; bg has its own test
    desk = FakeDesktop()
    hud = RecHUD(confirm_answer=confirm_answer)
    rt = Runtime(cfg, desktop=desk, hud=hud, headless=True, no_hooks=True, fake=True)
    return rt, desk, hud


def _wait(pred, timeout: float = 5.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if pred():
            return True
        time.sleep(0.02)
    return False


class ScriptedBackend:
    uses_audio = False
    supports_video = False
    input_rate = 16000
    output_rate = 24000

    def __init__(self, supports_video: bool = False):
        self.supports_video = supports_video
        self.results: list[tuple[str, str, dict]] = []
        self.texts: list[str] = []
        self.audio: list[bytes] = []
        self.video: list[bytes] = []
        self.started = False
        self.closed = False
        self.session = None

    def start(self, session) -> None:
        self.session = session
        self.started = True
        session.on_ready()

    def close(self) -> None:
        self.closed = True

    def send_audio(self, pcm: bytes) -> None:
        self.audio.append(pcm)

    def send_video(self, jpeg: bytes) -> None:
        self.video.append(jpeg)

    def send_text(self, text: str) -> None:
        self.texts.append(text)

    def send_tool_result(self, call_id: str, name: str, result: dict) -> None:
        self.results.append((call_id, name, result))


class DummyAudio:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.started = False
        self.stopped = False
        self.played: list[bytes] = []
        self.cleared = 0

    def start(self) -> None:
        if self.fail:
            raise RuntimeError("sem microfone")
        self.started = True

    def play(self, pcm: bytes) -> None:
        self.played.append(pcm)

    def clear(self) -> None:
        self.cleared += 1

    def stop(self) -> None:
        self.stopped = True


# ---------------------------------------------------------------------------
# Protocol: encoding / parsing (no network)
# ---------------------------------------------------------------------------

def test_split_spec_and_protocol_factory():
    assert split_realtime_spec("google:gemini-3.8-live") == ("gemini", "gemini-3.8-live")
    assert split_realtime_spec("dashscope:qwen3.8-omni-flash-realtime") == ("qwen", "qwen3.8-omni-flash-realtime")
    assert split_realtime_spec("fake:demo") == ("fake", "demo")
    assert isinstance(make_protocol("gemini:gemini-3.8-live"), GeminiProtocol)
    assert isinstance(make_protocol("openai:gpt-realtime-2.1"), OpenAIProtocol)
    assert isinstance(make_protocol("qwen:qwen3.8-omni-flash-realtime"), QwenProtocol)
    with pytest.raises(ProtocolError):
        make_protocol("acme:model")


def test_openai_protocol_wire():
    p = OpenAIProtocol("gpt-realtime-2.1", voice="marin")
    assert p.input_rate == 24000 and p.output_rate == 24000
    assert p.url("k") == "wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1"
    assert p.headers("k") == {"Authorization": "Bearer k"}
    upd = p.initial_events("seja legal")[0]
    assert upd["type"] == "session.update"
    s = upd["session"]
    assert s["type"] == "realtime" and s["output_modalities"] == ["audio"] and s["instructions"] == "seja legal"
    assert s["audio"]["input"]["format"] == {"type": "audio/pcm", "rate": 24000}
    assert s["audio"]["output"]["voice"] == "marin"
    names = [t["name"] for t in s["tools"]]
    assert names == ["observe_screen", "act"] and s["tools"][0]["type"] == "function"
    # audio / text / tool result
    aud = p.encode_audio(b"\x01\x02\x03")[0]
    assert aud["type"] == "input_audio_buffer.append"
    assert base64.b64decode(aud["audio"]) == b"\x01\x02\x03"
    frames = p.encode_video(b"jpeg")
    assert len(frames) == 1 and frames[0]["type"] == "conversation.item.create"
    assert frames[0]["item"] == {"type": "message", "role": "user", "content": [
        {"type": "input_image", "image_url": "data:image/jpeg;base64,anBlZw=="},
    ]}
    assert OpenAIProtocol("gpt-4o-realtime-preview").encode_video(b"jpeg") == []
    txt = p.encode_text("oi")
    assert txt[0]["type"] == "conversation.item.create" and txt[0]["item"]["content"][0]["text"] == "oi"
    assert txt[1] == {"type": "response.create"}
    tr = p.encode_tool_result("call_1", "act", {"status": "ok", "message": "feito"})
    assert tr[0]["item"]["type"] == "function_call_output" and tr[0]["item"]["call_id"] == "call_1"
    assert json.loads(tr[0]["item"]["output"])["status"] == "ok"
    assert tr[1] == {"type": "response.create"}
    # parsing
    pcm = b"\x10\x20\x30\x40"
    ev = p.parse_event({"type": "session.updated", "session": {}})
    assert ev == [("ready",)]
    ev = p.parse_event({"type": "response.output_audio.delta", "delta": base64.b64encode(pcm).decode()})
    assert ev == [("audio", pcm)]
    ev = p.parse_event({"type": "response.output_audio_transcript.delta", "delta": "olá"})
    assert ev == [("transcript", "assistant", "olá", False)]
    ev = p.parse_event({"type": "conversation.item.input_audio_transcription.completed", "transcript": "abre o bloco"})
    assert ev == [("transcript", "user", "abre o bloco", True)]
    ev = p.parse_event({"type": "input_audio_buffer.speech_started"})
    assert ev == [("interrupted",)]
    ev = p.parse_event({
        "type": "response.function_call_arguments.done", "call_id": "c1", "name": "act",
        "arguments": json.dumps({"commands": "click #3"}),
    })
    assert ev == [("tool_call", "c1", "act", {"commands": "click #3"})]
    ev = p.parse_event({"type": "response.done", "response": {"output": [
        {"type": "function_call", "call_id": "c2", "name": "observe_screen", "arguments": "{}"},
    ]}})
    assert ("tool_call", "c2", "observe_screen", {}) in ev and ("turn_end",) in ev
    assert p.parse_event({"type": "error", "error": {"message": "chave inválida"}}) == [("error", "chave inválida")]


def test_qwen_protocol_wire():
    p = QwenProtocol("qwen3.8-omni-flash-realtime")
    assert p.input_rate == 16000 and p.output_rate == 24000 and p.supports_video
    assert p.url("k").startswith("wss://dashscope-intl.aliyuncs.com/api-ws/v1/realtime?model=")
    s = p.session_update("instruções")["session"]
    assert s["modalities"] == ["text", "audio"] and s["input_audio_format"] == "pcm16"
    assert s["voice"] == "Tina" and s["turn_detection"] == {"type": "server_vad"}
    assert s["tools"][1]["name"] == "act"
    img = p.encode_video(b"\xff\xd8jpeg")[0]
    assert img["type"] == "input_image_buffer.append" and base64.b64decode(img["image"]) == b"\xff\xd8jpeg"
    aud = p.encode_audio(b"\x00\x01")[0]
    assert aud == {"type": "input_audio_buffer.append", "audio": base64.b64encode(b"\x00\x01").decode()}
    ev = p.parse_event({"type": "response.audio_transcript.delta", "delta": "oi"})
    assert ev == [("transcript", "assistant", "oi", False)]


def test_gemini_protocol_wire():
    p = GeminiProtocol("gemini-3.8-live", voice="Aoede")
    assert p.input_rate == 16000 and p.output_rate == 24000 and p.supports_video
    assert p.url("abc").endswith("BidiGenerateContent?key=abc")
    setup = p.initial_events("seja útil")[0]["setup"]
    assert setup["model"] == "models/gemini-3.8-live"
    assert setup["generationConfig"]["responseModalities"] == ["AUDIO"]
    assert setup["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Aoede"
    assert setup["systemInstruction"]["parts"] == [{"text": "seja útil"}]
    decls = setup["tools"][0]["functionDeclarations"]
    assert [d["name"] for d in decls] == ["observe_screen", "act"]
    assert "parametersJsonSchema" in decls[1]
    assert setup["inputAudioTranscription"] == {} and setup["outputAudioTranscription"] == {}
    aud = p.encode_audio(b"\x01\x00")[0]
    assert aud == {"realtimeInput": {"audio": {"mimeType": "audio/pcm;rate=16000", "data": base64.b64encode(b"\x01\x00").decode()}}}
    vid = p.encode_video(b"\xff\xd8")[0]
    assert vid["realtimeInput"]["video"]["mimeType"] == "image/jpeg"
    txt = p.encode_text("oi")[0]
    assert txt["clientContent"]["turns"][0]["parts"][0]["text"] == "oi" and txt["clientContent"]["turnComplete"] is True
    tr = p.encode_tool_result("id1", "act", {"status": "ok"})[0]
    assert tr["toolResponse"]["functionResponses"] == [{"id": "id1", "name": "act", "response": {"status": "ok"}}]
    assert p.parse_event({"setupComplete": {}}) == [("ready",)]
    pcm = b"\x02\x03\x04\x05"
    ev = p.parse_event({"serverContent": {"modelTurn": {"parts": [
        {"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": base64.b64encode(pcm).decode()}},
    ]}}})
    assert ev == [("audio", pcm)]
    ev = p.parse_event({"serverContent": {"outputTranscription": {"text": "olá", "finished": False}}})
    assert ev == [("transcript", "assistant", "olá", False)]
    ev = p.parse_event({"serverContent": {"inputTranscription": {"text": "abre", "finished": True}}})
    assert ev == [("transcript", "user", "abre", True)]
    ev = p.parse_event({"serverContent": {"interrupted": True, "turnComplete": True}})
    assert ("interrupted",) in ev and ("turn_end",) in ev
    ev = p.parse_event({"toolCall": {"functionCalls": [{"id": "fc1", "name": "act", "args": {"commands": "click #3"}}]}})
    assert ev == [("tool_call", "fc1", "act", {"commands": "click #3"})]
    assert p.parse_event({"error": {"message": "quota"}}) == [("error", "quota")]


def test_make_backend_requires_key(monkeypatch):
    for env in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "DASHSCOPE_API_KEY"):
        monkeypatch.delenv(env, raising=False)
    with pytest.raises(RealtimeBackendError) as e:
        make_backend("gemini:gemini-3.8-live", Config())
    assert "GEMINI_API_KEY" in str(e.value)
    with pytest.raises(RealtimeBackendError):
        make_backend("openai:gpt-realtime", Config())
    with pytest.raises(RealtimeBackendError):
        make_backend("qwen:qwen3.8-omni-flash-realtime", Config())
    fake = make_backend("fake:demo", Config())
    assert isinstance(fake, FakeRealtimeBackend)


# ---------------------------------------------------------------------------
# Session: tools, events, audio, background, consent
# ---------------------------------------------------------------------------

def test_realtime_session_act_tool_executes_on_desktop():
    rt, desk, hud = _rt()
    backend = ScriptedBackend()
    events: list[dict] = []
    sess = RealtimeSession(rt, "fake:demo", backend=backend, on_event=events.append, enable_audio=False)
    sess.start()
    assert backend.started and sess._started
    sess.on_tool_call("c1", "act", {"commands": 'callout 640 360 "Olha aqui"\nclick #3\ndone "Feito"'})
    assert _wait(lambda: len(backend.results) == 1)
    call_id, name, res = backend.results[0]
    assert call_id == "c1" and name == "act"
    assert res["status"] == "done" and res["message"] == "Feito" and res["retryable"] is False
    statuses = [e["status"] for e in res["results"]]
    assert statuses == ["ok", "ok", "ok"]
    assert ("click", 1040, 637, "left", 1) in desk.calls
    assert "Bloco de Notas" in res["observation"]
    callouts = [it for items, _ttl in hud.annotations for it in items if it.get("kind") == "callout"]
    assert callouts and callouts[0]["text"] == "Olha aqui" and callouts[0]["tx"] == 640
    assert any(e["type"] == "action" and e.get("kind") == "click" and e.get("ok") for e in events)
    assert any(e["type"] == "done" and e.get("summary") == "Feito" for e in events)
    sess.stop()
    assert backend.closed and not sess._started
    assert any(e["type"] == "closed" for e in events)


def test_realtime_tool_dedupe_observe_and_unknown():
    rt, _desk, _hud = _rt()
    backend = ScriptedBackend()
    sess = RealtimeSession(rt, "fake:demo", backend=backend, enable_audio=False)
    sess.start()
    sess.on_tool_call("dup", "observe_screen", {})
    sess.on_tool_call("dup", "observe_screen", {})
    assert _wait(lambda: len(backend.results) == 1)
    time.sleep(0.15)
    assert len(backend.results) == 1
    res = backend.results[0][2]
    assert res["status"] == "ok" and "#" in res["observation"] and "Bloco de Notas" in res["observation"]
    sess.on_tool_call("x1", "ferramenta_inexistente", {})
    assert _wait(lambda: len(backend.results) == 2)
    bad = backend.results[1][2]
    assert bad["status"] == "error" and bad["retryable"] is False and "desconhecida" in bad["message"]
    sess.stop()


def test_realtime_denied_confirmation_returns_denied_with_anchor():
    rt, desk, hud = _rt(confirm_answer=False)
    backend = ScriptedBackend()
    sess = RealtimeSession(rt, "fake:demo", backend=backend, enable_audio=False)
    sess.start()
    sess.on_tool_call("c1", "act", {"commands": "click #4"})  # Enviar → risky, asks confirmation
    assert _wait(lambda: len(backend.results) == 1)
    res = backend.results[0][2]
    assert res["status"] == "denied" and res["results"][0]["denied"] is True
    assert not any(c[0] == "click" and c[1:3] == (1145, 637) for c in desk.calls)
    assert hud.anchors and hud.anchors[0][1] == (1145, 637)
    sess.stop()


def test_realtime_background_mode_uses_background_actions():
    rt, desk, _hud = _rt()
    backend = ScriptedBackend()
    sess = RealtimeSession(rt, "fake:demo", backend=backend, enable_audio=False, background=True)
    sess.start()
    sess.on_tool_call("c1", "act", {"commands": "click #3"})
    assert _wait(lambda: len(backend.results) == 1)
    res = backend.results[0][2]
    assert res["status"] == "ok" and res["results"][0]["ok"] is True
    assert ("bg_click", 101, 1040, 637, "left", 1) in desk.calls
    assert not any(c[0] == "click" for c in desk.calls)
    assert "fake background" in res["results"][0]["detail"]
    sess.stop()


def test_realtime_audio_callbacks_and_interrupt():
    rt, _desk, _hud = _rt()
    backend = ScriptedBackend()
    audio = DummyAudio()
    events: list[dict] = []
    sess = RealtimeSession(
        rt, "fake:demo", backend=backend, audio=audio, enable_audio=True, on_event=events.append
    )
    sess.start()
    assert audio.started
    sess.on_audio(b"\x00\x01")
    assert audio.played == [b"\x00\x01"]
    sess.on_interrupted()
    assert audio.cleared == 1 and any(e["type"] == "interrupted" for e in events)
    sess.send_text("olá")
    assert backend.texts == ["olá"]
    sess.stop()
    assert audio.stopped and backend.closed
    assert sum(1 for e in events if e["type"] == "closed") == 1
    sess.stop()
    assert sum(1 for e in events if e["type"] == "closed") == 1


def test_realtime_audio_failure_warns_but_session_keeps_working():
    rt, _desk, _hud = _rt()
    backend = ScriptedBackend()
    events: list[dict] = []
    sess = RealtimeSession(
        rt, "fake:demo", backend=backend, audio=DummyAudio(fail=True), enable_audio=True, on_event=events.append
    )
    sess.start()
    assert any(e["type"] == "warning" and "voz ao vivo" in e["message"] for e in events)
    assert backend.started and sess.audio is None
    sess.stop()


def test_realtime_transcript_events():
    rt, _desk, _hud = _rt()
    backend = ScriptedBackend()
    events: list[dict] = []
    sess = RealtimeSession(rt, "fake:demo", backend=backend, enable_audio=False, on_event=events.append)
    sess.start()
    sess.on_transcript("user", "abre", False)
    sess.on_transcript("user", "o bloco", True)
    sess.on_transcript("assistant", "abrindo", False)
    sess.on_assistant_done("texto final com deltas")  # same turn already streamed → ignored
    sess.on_turn_end()
    assert [e for e in events if e["type"] == "user_transcript"][0]["text"] == "abre"
    assert any(e["type"] == "assistant_transcript" and e["text"] == "abrindo" for e in events)
    assert not any(e.get("text") == "texto final com deltas" for e in events)
    sess.on_assistant_done("outra resposta")  # next turn, no deltas → emitted
    assert any(e.get("text") == "outra resposta" for e in events)
    assert any(e["type"] == "turn_end" for e in events)
    sess.stop()


def test_realtime_audio_is_gated_until_ready():
    rt, _desk, _hud = _rt()

    class NotReadyYet(ScriptedBackend):
        def start(self, session) -> None:
            self.session = session
            self.started = True

    backend = NotReadyYet()
    audio = DummyAudio()
    sess = RealtimeSession(rt, "fake:demo", backend=backend, audio=audio, enable_audio=True)
    sess.start()
    sess.send_audio(b"\x01\x02")
    assert backend.audio == []
    sess.on_ready()
    sess.send_audio(b"\x01\x02")
    assert backend.audio == [b"\x01\x02"]
    sess.stop()


def test_realtime_consent_required_before_connecting():
    rt, _desk, _hud = _rt()
    sess = RealtimeSession(rt, "gemini:gemini-live-2.5-flash-native-audio", enable_audio=False)
    with pytest.raises(RealtimeError) as e:
        sess.start()
    assert "consentimento" in str(e.value) and sess.backend is None


def test_realtime_fake_backend_full_flow():
    rt, _desk, hud = _rt()
    events: list[dict] = []
    backend = FakeRealtimeBackend()
    sess = RealtimeSession(rt, "fake:demo", backend=backend, on_event=events.append, enable_audio=False)
    sess.start()
    assert _wait(lambda: any(e["type"] == "ready" for e in events))
    sess.send_text("faça um callout")
    assert _wait(lambda: any(e["type"] == "action" and e.get("kind") == "callout" for e in events))
    assert _wait(lambda: any(e["type"] == "turn_end" for e in events))
    assert any(it.get("kind") == "callout" and "Motor Live (fake)" in it.get("text", "") for items, _ in hud.annotations for it in items)
    assert any(e["type"] == "assistant_transcript" for e in events)
    sess.stop()


def test_realtime_screen_loop_streams_frames():
    rt, _desk, _hud = _rt()
    rt.config.set("realtime.screen_fps", 5.0)
    backend = ScriptedBackend(supports_video=True)
    sess = RealtimeSession(rt, "fake:demo", backend=backend, enable_audio=False)
    sess.start()
    assert _wait(lambda: len(backend.video) >= 1, timeout=3.0)
    assert backend.video[0][:2] == b"\xff\xd8"  # JPEG
    sess.stop()


# ---------------------------------------------------------------------------
# WebSocket transport: local fake OpenAI-Realtime server
# ---------------------------------------------------------------------------

def _start_local_openai_server(received: list[dict], errors: list[str]):
    pytest.importorskip("websockets")
    from websockets.sync.server import serve

    def handler(conn):
        try:
            first = json.loads(conn.recv(timeout=5))
            received.append(first)
            conn.send(json.dumps({"type": "session.updated", "session": {}}))
            conn.send(json.dumps({"type": "response.output_audio_transcript.delta", "delta": "olá do servidor"}))
            conn.send(json.dumps({
                "type": "response.output_audio.delta",
                "delta": base64.b64encode(b"\x00\x01\x02\x03").decode(),
            }))
            conn.send(json.dumps({"type": "input_audio_buffer.speech_started"}))
            conn.send(json.dumps({"type": "response.done", "response": {"output": []}}))
            for raw in conn:
                received.append(json.loads(raw))
        except Exception as exc:  # pragma: no cover - test server helper
            errors.append(f"{type(exc).__name__}: {exc}")

    server = serve(handler, "127.0.0.1", 0)
    port = server.socket.getsockname()[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, port


def test_websocket_transport_with_local_fake_realtime_server():
    rt, _desk, _hud = _rt()
    received: list[dict] = []
    errors: list[str] = []
    server, port = _start_local_openai_server(received, errors)
    try:
        cfg = Config()
        cfg.set("providers.openai.realtime_url", f"ws://127.0.0.1:{port}/realtime")
        proto = OpenAIProtocol("gpt-realtime-test", cfg=cfg)
        backend = WSRealtimeBackend(proto, "test-key", cfg)
        audio = DummyAudio()
        events: list[dict] = []
        sess = RealtimeSession(
            rt, "fake:demo", backend=backend, audio=audio, enable_audio=True,
            on_event=events.append, config=cfg,
        )
        sess.start()
        assert _wait(lambda: any(e["type"] == "ready" for e in events))
        assert _wait(lambda: any(e["type"] == "turn_end" for e in events))
        assert any(e["type"] == "assistant_transcript" and e["text"] == "olá do servidor" for e in events)
        assert audio.played == [b"\x00\x01\x02\x03"]
        assert audio.cleared >= 1 and any(e["type"] == "interrupted" for e in events)
        sess.send_text("oi servidor")
        assert _wait(lambda: len(received) >= 3)
        assert received[0]["type"] == "session.update"
        assert received[0]["session"]["instructions"]
        assert received[1]["type"] == "conversation.item.create" and received[1]["item"]["content"][0]["text"] == "oi servidor"
        assert received[2] == {"type": "response.create"}
        sess.stop()
        assert backend._closed and not errors
    finally:
        server.shutdown()
