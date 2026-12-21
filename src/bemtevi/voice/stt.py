"""Speech-to-text: local faster-whisper (default, no key) or OpenAI-compatible cloud endpoints."""

from __future__ import annotations

import io
import os
import wave
from typing import Any

from ..config import Config


class STTError(RuntimeError):
    pass


def parse_stt_role(role: str) -> tuple[str, str]:
    """'local:faster-whisper:small' -> ('local', 'small'); 'groq:whisper-large-v3-turbo' -> ('groq', model)."""
    s = (role or "local:faster-whisper:small").strip()
    parts = [p.strip() for p in s.split(":") if p.strip()]
    if not parts or parts[0] == "local":
        if len(parts) >= 3 and parts[1] == "faster-whisper":
            return ("local", parts[2])
        if len(parts) == 2 and parts[1] != "faster-whisper":
            return ("local", parts[1])
        return ("local", "small")
    if parts[0] in ("groq", "openai", "off"):
        return (parts[0], parts[1] if len(parts) > 1 else "")
    return ("local", "small")


def _wav_bytes(audio_float32, sample_rate: int = 16000) -> bytes:
    import numpy as np

    pcm = np.clip(audio_float32 * 32767.0, -32768, 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return buf.getvalue()


_MODEL_CACHE: dict[tuple[str, str, str], Any] = {}


def _local_model(name: str, device: str = "cpu", compute_type: str = "int8"):
    key = (name, device, compute_type)
    if key not in _MODEL_CACHE:
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-not-found]
        except Exception as exc:  # pragma: no cover - optional dependency
            raise STTError(
                "faster-whisper não instalado. Instale com: uv tool install \"bemtevi[voice]\" "
                "(ou use um STT de nuvem: roles.stt = \"groq:whisper-large-v3-turbo\")"
            ) from exc
        _MODEL_CACHE[key] = WhisperModel(name, device=device, compute_type=compute_type)
    return _MODEL_CACHE[key]


def _cloud_transcribe(provider: str, model: str, wav: bytes, language: str | None) -> str:
    import httpx

    if provider == "groq":
        url = "https://api.groq.com/openai/v1/audio/transcriptions"
        key = os.environ.get("GROQ_API_KEY")
        env_name = "GROQ_API_KEY"
        model = model or "whisper-large-v3-turbo"
    elif provider == "openai":
        url = (os.environ.get("STT_OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/") + "/audio/transcriptions"
        key = os.environ.get("VOICE_TOOLS_OPENAI_KEY") or os.environ.get("OPENAI_API_KEY")
        env_name = "OPENAI_API_KEY"
        model = model or "gpt-4o-mini-transcribe"
    else:
        raise STTError(f"provedor de STT desconhecido: {provider}")
    if not key:
        raise STTError(f"{env_name} não definida para STT via {provider}")
    data = {"model": model, "response_format": "json"}
    if language:
        data["language"] = language
    files = {"file": ("audio.wav", wav, "audio/wav")}
    try:
        with httpx.Client(timeout=httpx.Timeout(connect=10.0, read=45.0, write=20.0, pool=5.0)) as client:
            resp = client.post(url, headers={"Authorization": f"Bearer {key}"}, data=data, files=files)
        if resp.status_code >= 400:
            raise STTError(f"STT {provider} HTTP {resp.status_code}: {resp.text[:200]}")
        return str(resp.json().get("text", "")).strip()
    except httpx.HTTPError as exc:
        raise STTError(f"falha de rede no STT {provider}: {type(exc).__name__}") from exc


def transcribe(audio, role: str, language: str | None = "pt", config: Config | None = None) -> str:
    """Transcribe a float32 mono 16 kHz numpy array."""
    provider, model = parse_stt_role(role)
    if provider == "off":
        return ""
    if provider == "local":
        m = _local_model(model)
        lang = (language or "").strip() or None
        segments, _info = m.transcribe(audio, language=lang, vad_filter=True, beam_size=1, condition_on_previous_text=False)
        return "".join(seg.text for seg in segments).strip()
    return _cloud_transcribe(provider, model, _wav_bytes(audio), (language or "").strip() or None)


def stt_available(role: str) -> tuple[bool, str]:
    provider, model = parse_stt_role(role)
    if provider == "off":
        return True, "desligado"
    if provider == "local":
        try:
            import faster_whisper  # type: ignore[import-not-found]  # noqa: F401
        except Exception:
            return False, "faster-whisper não instalado (extra [voice])"
        return True, f"local faster-whisper ({model})"
    if provider == "groq":
        return (bool(os.environ.get("GROQ_API_KEY")), "GROQ_API_KEY ausente" if not os.environ.get("GROQ_API_KEY") else f"groq ({model})")
    if provider == "openai":
        ok = bool(os.environ.get("VOICE_TOOLS_OPENAI_KEY") or os.environ.get("OPENAI_API_KEY"))
        return (ok, "OPENAI_API_KEY ausente" if not ok else f"openai ({model})")
    return False, f"provedor desconhecido: {provider}"
