"""Wire protocols for realtime providers (pure JSON encoding/parsing, unit-testable without network/audio).

Supported providers:
  - gemini  : Gemini Live API (BidiGenerateContent WebSocket, v1beta)
  - openai  : OpenAI Realtime API (GA `session.update`, audio/pcm 24 kHz)
  - qwen    : Qwen-Omni-Realtime (DashScope WebSocket, OpenAI-style events, 16 kHz in / 24 kHz out)

Each protocol exposes the same small surface:
  url(key), headers(key), initial_events(instructions), encode_audio/encode_video/encode_text/
  encode_tool_result and parse_event(obj) -> list of tuples consumed by RealtimeSession.
"""

from __future__ import annotations

import base64
import json
from typing import Any
from urllib.parse import quote

OBSERVE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "private": {"type": "boolean", "description": "capturar só a janela em foco (resto preto)"},
    },
}

ACT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "commands": {
            "type": "string",
            "description": (
                "Comandos de desktop, um por linha: click #3 | click 640 360 | double #3 | right #3 | "
                'type #2 "texto" | type "texto" | press ctrl+s | scroll 640 360 0 3 | drag x1 y1 x2 y2 | '
                'open notepad | focus "Janela" | wait 400 | say "frase curta" | callout #3 "frase curta" | '
                'point #3 "rótulo" | circle #3 | highlight x y w h | clear | done "resumo" | fail "motivo"'
            ),
        },
        "mode": {
            "type": "string",
            "enum": ["dry-run", "review", "auto", "guide"],
            "description": "modo de segurança só desta chamada (padrão: o da sessão)",
        },
    },
    "required": ["commands"],
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "observe_screen",
        "description": (
            "Observa a tela agora: atualiza a observação (janela em foco + elementos de UI numerados #N com "
            "retângulos em pixels da imagem) e devolve o resumo em texto. Use antes de agir quando precisar "
            "de refs #N ou coordenadas exatas."
        ),
        "parameters": OBSERVE_SCHEMA,
    },
    {
        "name": "act",
        "description": (
            "Executa comandos de desktop (um por linha) pela trava de segurança: cliques, digitação, teclas, "
            "scroll, arrastar, abrir/focar apps, esperar, falar (say), desenhar balões numerados na tela "
            "(callout), apontar/circular/destacar, limpar anotações, concluir (done) ou falhar (fail). Ações de "
            "risco pedem confirmação física ao humano na tela (Enter/Esc ou voz). Devolve o resultado de cada "
            "comando + observação atualizada (use os novos #N no próximo act)."
        ),
        "parameters": ACT_SCHEMA,
    },
]


class ProtocolError(RuntimeError):
    pass


def _b64e(data: bytes) -> str:
    return base64.b64encode(bytes(data)).decode("ascii")


def _b64d(data: Any) -> bytes:
    try:
        return base64.b64decode(str(data or ""), validate=False)
    except Exception:
        return b""


def _parse_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        val = json.loads(str(raw))
        return val if isinstance(val, dict) else {"value": val}
    except Exception:
        return {}


class OpenAIProtocol:
    provider = "openai"
    input_rate = 24000
    output_rate = 24000
    max_video_fps = 1.0  # Client-side budget for individual image inputs.
    uses_audio = True
    default_model = "gpt-realtime"
    default_voice = "marin"
    api_key_envs: tuple[str, ...] = ("OPENAI_API_KEY",)
    default_url = "wss://api.openai.com/v1/realtime"

    def __init__(self, model: str = "", *, cfg: Any = None, voice: str = ""):
        self.cfg = cfg
        self.model = (model or self.default_model).strip() or self.default_model
        self.voice = (voice or self.default_voice).strip() or self.default_voice
        if self.provider == "openai":
            self.supports_video = self.model in {"gpt-realtime", "gpt-realtime-mini", "gpt-realtime-2.1"}

    def url(self, key: str) -> str:
        base = self.default_url
        try:
            base = str(self.cfg.provider_cfg(self.provider).get("realtime_url") or base) if self.cfg else base
        except Exception:
            pass
        return base + ("&" if "?" in base else "?") + "model=" + quote(self.model)

    def headers(self, key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {key}"}

    def _tools(self) -> list[dict[str, Any]]:
        return [
            {"type": "function", "name": t["name"], "description": t["description"], "parameters": t["parameters"]}
            for t in TOOLS
        ]

    def session_update(self, instructions: str) -> dict[str, Any]:
        return {
            "type": "session.update",
            "session": {
                "type": "realtime",
                "output_modalities": ["audio"],
                "instructions": instructions,
                "audio": {
                    "input": {
                        "format": {"type": "audio/pcm", "rate": self.input_rate},
                        "turn_detection": {"type": "server_vad"},
                    },
                    "output": {
                        "format": {"type": "audio/pcm", "rate": self.output_rate},
                        "voice": self.voice,
                    },
                },
                "tools": self._tools(),
                "tool_choice": "auto",
            },
        }

    def initial_events(self, instructions: str) -> list[dict[str, Any]]:
        return [self.session_update(instructions)]

    def encode_audio(self, pcm: bytes) -> list[dict[str, Any]]:
        return [{"type": "input_audio_buffer.append", "audio": _b64e(pcm)}]

    def encode_video(self, jpeg: bytes) -> list[dict[str, Any]]:
        if not self.supports_video or not jpeg:
            return []
        return [{
            "type": "conversation.item.create",
            "item": {"type": "message", "role": "user", "content": [
                {"type": "input_image", "image_url": "data:image/jpeg;base64," + _b64e(jpeg)},
            ]},
        }]

    def encode_cancel(self) -> list[dict[str, Any]]:
        '''Stop the in-flight response (used when the human takes over).'''
        return [{"type": "response.cancel"}]

    def encode_text(self, text: str) -> list[dict[str, Any]]:
        return [
            {
                "type": "conversation.item.create",
                "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": str(text)}]},
            },
            {"type": "response.create"},
        ]

    def encode_tool_result(self, call_id: str, name: str, result: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            {
                "type": "conversation.item.create",
                "item": {
                    "type": "function_call_output",
                    "call_id": call_id,
                    "output": json.dumps(result, ensure_ascii=False),
                },
            },
            {"type": "response.create"},
        ]

    def parse_event(self, obj: dict[str, Any]) -> list[tuple[Any, ...]]:
        events: list[tuple[Any, ...]] = []
        t = str(obj.get("type") or "")
        if t in ("session.created", "session.updated"):
            events.append(("ready",))
        elif t in ("response.output_audio.delta", "response.audio.delta"):
            pcm = _b64d(obj.get("delta"))
            if pcm:
                events.append(("audio", pcm))
        elif t in (
            "response.output_audio_transcript.delta", "response.audio_transcript.delta",
            "response.output_text.delta", "response.text.delta",
        ):
            delta = str(obj.get("delta") or "")
            if delta:
                events.append(("transcript", "assistant", delta, False))
        elif t in ("response.output_audio_transcript.done", "response.audio_transcript.done", "response.output_text.done"):
            tx = str(obj.get("transcript") or obj.get("text") or "")
            if tx:
                events.append(("assistant_done", tx))
        elif t == "conversation.item.input_audio_transcription.delta":
            delta = str(obj.get("delta") or obj.get("text") or "")
            if delta:
                events.append(("transcript", "user", delta, False))
        elif t == "conversation.item.input_audio_transcription.completed":
            events.append(("transcript", "user", str(obj.get("transcript") or obj.get("text") or ""), True))
        elif t == "input_audio_buffer.speech_started":
            events.append(("interrupted",))
        elif t == "response.function_call_arguments.done":
            events.append((
                "tool_call", str(obj.get("call_id") or ""), str(obj.get("name") or ""), _parse_args(obj.get("arguments")),
            ))
        elif t == "response.output_item.done":
            item = obj.get("item") if isinstance(obj.get("item"), dict) else {}
            if item.get("type") == "function_call":
                events.append((
                    "tool_call", str(item.get("call_id") or item.get("id") or ""), str(item.get("name") or ""),
                    _parse_args(item.get("arguments")),
                ))
        elif t == "response.done":
            resp = obj.get("response") if isinstance(obj.get("response"), dict) else {}
            for item in (resp.get("output") or []) if resp.get("status", "completed") == "completed" else []:
                if isinstance(item, dict) and item.get("type") == "function_call":
                    events.append((
                        "tool_call", str(item.get("call_id") or item.get("id") or ""), str(item.get("name") or ""),
                        _parse_args(item.get("arguments")),
                    ))
            events.append(("turn_end",))
        elif t == "error":
            err = obj.get("error")
            msg = (err.get("message") if isinstance(err, dict) else None) or obj.get("message") or "erro do provedor"
            events.append(("error", str(msg)))
        return events


class QwenProtocol(OpenAIProtocol):
    provider = "qwen"
    input_rate = 16000
    output_rate = 24000
    supports_video = True
    max_video_fps = 2.0  # DashScope input_image_buffer.append: at most ~2 frames/s
    default_model = "qwen3.8-omni-flash-realtime"
    default_voice = "Tina"
    api_key_envs = ("DASHSCOPE_API_KEY",)
    default_url = "wss://dashscope-intl.aliyuncs.com/api-ws/v1/realtime"

    def session_update(self, instructions: str) -> dict[str, Any]:
        session: dict[str, Any] = {
            "modalities": ["text", "audio"],
            "instructions": instructions,
            "voice": self.voice,
            "input_audio_format": "pcm16",
            "output_audio_format": "pcm16",
            "turn_detection": {"type": "server_vad"},
            "input_audio_transcription": {"model": "gummy-realtime-v1"},
            "tools": self._tools(),
            "tool_choice": "auto",
        }
        return {"type": "session.update", "session": session}

    def encode_video(self, jpeg: bytes) -> list[dict[str, Any]]:
        # DashScope realtime: raw base64 JPEG via input_image_buffer.append (at most 2/s, after audio started).
        return [{"type": "input_image_buffer.append", "image": _b64e(jpeg)}]


class GeminiProtocol:
    provider = "gemini"
    input_rate = 16000
    output_rate = 24000
    supports_video = True
    max_video_fps = 2.0  # Gemini Live video: idle keyframes + motion bursts, capped ~2 fps
    uses_audio = True
    default_model = "gemini-live-2.5-flash-native-audio"
    default_voice = "Zephyr"
    api_key_envs: tuple[str, ...] = ("GEMINI_API_KEY", "GOOGLE_API_KEY")
    default_url = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"

    def __init__(self, model: str = "", *, cfg: Any = None, voice: str = ""):
        self.cfg = cfg
        self.model = (model or self.default_model).strip() or self.default_model
        self.voice = (voice or self.default_voice).strip() or self.default_voice

    def url(self, key: str) -> str:
        base = self.default_url
        try:
            base = str(self.cfg.provider_cfg(self.provider).get("realtime_url") or base) if self.cfg else base
        except Exception:
            pass
        return base + ("&" if "?" in base else "?") + "key=" + quote(key, safe="")

    def headers(self, key: str) -> dict[str, str]:
        return {}

    def initial_events(self, instructions: str) -> list[dict[str, Any]]:
        model_ref = self.model if self.model.startswith("models/") else f"models/{self.model}"
        decls = [
            {
                "name": t["name"],
                "description": t["description"],
                "parametersJsonSchema": t["parameters"],
                "behavior": "BLOCKING",
            }
            for t in TOOLS
        ]
        setup: dict[str, Any] = {
            "model": model_ref,
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.voice}}},
            },
            "systemInstruction": {"parts": [{"text": instructions}]},
            "tools": [{"functionDeclarations": decls}],
            "inputAudioTranscription": {},
            "outputAudioTranscription": {},
        }
        return [{"setup": setup}]

    def encode_audio(self, pcm: bytes) -> list[dict[str, Any]]:
        return [{"realtimeInput": {"audio": {"mimeType": f"audio/pcm;rate={self.input_rate}", "data": _b64e(pcm)}}}]

    def encode_video(self, jpeg: bytes) -> list[dict[str, Any]]:
        return [{"realtimeInput": {"video": {"mimeType": "image/jpeg", "data": _b64e(jpeg)}}}]

    def encode_cancel(self) -> list[dict[str, Any]]:
        # Gemini Live has no client-side response.cancel; dropping queued audio + frames is the pause.
        return []

    def encode_text(self, text: str) -> list[dict[str, Any]]:
        return [{
            "clientContent": {
                "turns": [{"role": "user", "parts": [{"text": str(text)}]}],
                "turnComplete": True,
            }
        }]

    def encode_tool_result(self, call_id: str, name: str, result: dict[str, Any]) -> list[dict[str, Any]]:
        return [{
            "toolResponse": {
                "functionResponses": [{"id": call_id, "name": name, "response": result}],
            }
        }]

    def parse_event(self, obj: dict[str, Any]) -> list[tuple[Any, ...]]:
        events: list[tuple[Any, ...]] = []
        if "setupComplete" in obj:
            events.append(("ready",))
        cancelled = obj.get("toolCallCancellation")
        if isinstance(cancelled, dict):
            events.append(("tool_cancelled", list(cancelled.get("ids") or [])))
        sc = obj.get("serverContent")
        if isinstance(sc, dict):
            if sc.get("interrupted"):
                events.append(("interrupted",))
            tr_in = sc.get("inputTranscription")
            if isinstance(tr_in, dict) and (tr_in.get("text") or tr_in.get("finished")):
                events.append(("transcript", "user", str(tr_in.get("text") or ""), bool(tr_in.get("finished"))))
            tr_out = sc.get("outputTranscription") if isinstance(sc.get("outputTranscription"), dict) else {}
            has_out_tr = bool(tr_out.get("text"))
            model_turn = sc.get("modelTurn") if isinstance(sc.get("modelTurn"), dict) else {}
            for part in model_turn.get("parts") or []:
                if not isinstance(part, dict):
                    continue
                inline = part.get("inlineData") if isinstance(part.get("inlineData"), dict) else {}
                data = inline.get("data")
                mime = str(inline.get("mimeType") or "")
                if data and ("audio" in mime.lower() or not mime):
                    pcm = _b64d(data)
                    if pcm:
                        events.append(("audio", pcm))
                if part.get("text") and not part.get("thought") and not has_out_tr:
                    events.append(("transcript", "assistant", str(part["text"]), False))
            if has_out_tr:
                events.append(("transcript", "assistant", str(tr_out.get("text")), bool(tr_out.get("finished"))))
            if sc.get("turnComplete"):
                events.append(("turn_end",))
        tc = obj.get("toolCall")
        if isinstance(tc, dict):
            for fc in tc.get("functionCalls") or []:
                if isinstance(fc, dict):
                    events.append((
                        "tool_call", str(fc.get("id") or ""), str(fc.get("name") or ""),
                        fc.get("args") if isinstance(fc.get("args"), dict) else {},
                    ))
        err = obj.get("error")
        if err:
            msg = err.get("message") if isinstance(err, dict) else str(err)
            events.append(("error", str(msg or "erro do Gemini")))
        return events


PROTOCOLS: dict[str, type[Any]] = {
    "gemini": GeminiProtocol,
    "openai": OpenAIProtocol,
    "qwen": QwenProtocol,
}
PROVIDER_ALIASES = {"google": "gemini", "gemini-live": "gemini", "dashscope": "qwen", "qwen-omni": "qwen"}
REALTIME_PROVIDERS = ("gemini", "openai", "qwen", "fake")


def split_realtime_spec(spec: str) -> tuple[str, str]:
    s = str(spec or "").strip()
    provider, _, model = s.partition(":")
    p = provider.strip().lower()
    return PROVIDER_ALIASES.get(p, p), model.strip()


def make_protocol(spec: str, cfg: Any = None, voice: str = ""):
    provider, model = split_realtime_spec(spec)
    cls = PROTOCOLS.get(provider)
    if cls is None:
        raise ProtocolError(f"provedor realtime não suportado: {provider!r} (use gemini, openai, qwen ou fake)")
    return cls(model, cfg=cfg, voice=voice)


__all__ = [
    "TOOLS", "OBSERVE_SCHEMA", "ACT_SCHEMA", "ProtocolError", "OpenAIProtocol", "QwenProtocol",
    "GeminiProtocol", "PROTOCOLS", "REALTIME_PROVIDERS", "split_realtime_spec", "make_protocol",
]
