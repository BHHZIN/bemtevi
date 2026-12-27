"""Speech-to-text: local faster-whisper (default, no key) or OpenAI-compatible cloud endpoints."""

from __future__ import annotations

import io
import os
import wave
from collections.abc import Callable
from typing import Any

from ..config import Config


class STTError(RuntimeError):
    pass


# faster-whisper models published by Systran on Hugging Face. Sizes are approximate
# (CTranslate2 weights), only used to help the user pick in the onboarding menu.
WHISPER_MODELS: tuple[dict[str, Any], ...] = (
    {"id": "tiny", "size_mb": 75},
    {"id": "base", "size_mb": 145},
    {"id": "small", "size_mb": 480},
    {"id": "medium", "size_mb": 1500},
    {"id": "large-v3", "size_mb": 3100},
)

ProgressFn = Callable[[str, float | None], None]


def whisper_model_ids() -> list[str]:
    return [str(m["id"]) for m in WHISPER_MODELS]


def format_model_size(size_mb: float) -> str:
    mb = float(size_mb or 0)
    return f"{mb / 1000:.1f} GB" if mb >= 1000 else f"{mb:.0f} MB"


def whisper_model_label(model: str) -> str:
    for m in WHISPER_MODELS:
        if m["id"] == model:
            return f"{model} (~{format_model_size(float(m['size_mb']))})"
    return str(model)


def whisper_repo(model: str) -> str:
    return f"Systran/faster-whisper-{model}"


def normalize_stt_role(value: str) -> str:
    """Accept 'small', 'local:faster-whisper:small' or 'groq:...' and return a roles.stt spec."""
    v = str(value or "").strip()
    if not v:
        return ""
    head = v.split(":", 1)[0].strip().lower()
    if head in ("local", "groq", "openai", "off"):
        return v
    return f"local:faster-whisper:{v}"


def _bytes_human(n: float) -> str:
    n = float(n or 0)
    if n >= 1024**3:
        return f"{n / 1024**3:.1f} GB"
    if n >= 1024**2:
        return f"{n / 1024**2:.0f} MB"
    return f"{n / 1024:.0f} KB"


def _progress_tqdm(progress: ProgressFn):
    """tqdm subclass that forwards huggingface_hub download progress to `progress`."""
    from tqdm.auto import tqdm

    class _ProgressTqdm(tqdm):
        def update(self, n: int = 1):
            out = super().update(n)
            try:
                total = float(self.total) if self.total else None
                done = float(self.n or 0)
                frac = (done / total) if total else None
                if str(getattr(self, "unit", "") or "").upper().startswith("B"):
                    msg = f"{_bytes_human(done)} / {_bytes_human(total)}" if total else _bytes_human(done)
                else:
                    msg = f"{int(done)} / {int(total)}" if total else f"{int(done)}"
                progress(msg, frac)
            except Exception:
                pass
            return out

    return _ProgressTqdm


def _hf_snapshot_download(repo_id: str, *, progress: ProgressFn | None = None) -> str:
    """huggingface_hub.snapshot_download wrapper (lazy import; patched in tests)."""
    try:
        from huggingface_hub import snapshot_download
    except Exception as exc:
        raise STTError(
            "huggingface_hub não instalado. Instale o extra de voz: uv tool install \"bemtevi[voice]\""
        ) from exc
    kwargs: dict[str, Any] = {"repo_id": repo_id}
    if progress is not None:
        try:
            kwargs["tqdm_class"] = _progress_tqdm(progress)
        except Exception:
            pass
    return str(snapshot_download(**kwargs))


def download_whisper_model(model: str, *, progress: ProgressFn | None = None) -> str:
    """Download a faster-whisper model into the Hugging Face cache; returns the local path."""
    name = str(model or "").strip()
    if name not in whisper_model_ids():
        raise STTError(
            f"modelo de STT desconhecido: {name!r} (disponíveis: {', '.join(whisper_model_ids())})"
        )
    repo = whisper_repo(name)
    if progress is not None:
        progress(f"Baixando {repo}…", None)
    try:
        path = _hf_snapshot_download(repo, progress=progress)
    except STTError:
        raise
    except Exception as exc:
        raise STTError(
            f"não consegui baixar {repo}: {type(exc).__name__}: {exc}. "
            "Confira a conexão (sem internet o download não funciona) ou escolha um modelo já baixado."
        ) from exc
    if progress is not None:
        progress(f"✓ {name} baixado", 1.0)
    return path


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
