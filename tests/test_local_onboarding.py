from __future__ import annotations

import httpx
import pytest

from bemtevi.config import Config, split_spec
from bemtevi.onboard import (
    OLLAMA_TIMEOUT_S,
    apply_onboarding,
    compose_planner,
    list_ollama_models,
    ollama_base_url,
)
from bemtevi.voice import stt

OLLAMA_ENV = ("OLLAMA_HOST", "BEMTEVI_OLLAMA_URL")


@pytest.fixture(autouse=True)
def _no_ollama_env(monkeypatch):
    for key in OLLAMA_ENV:
        monkeypatch.delenv(key, raising=False)


# ---------------------------------------------------------------------------
# Ollama model picker (onboarding)
# ---------------------------------------------------------------------------

def test_ollama_base_url_env_and_config_override(monkeypatch):
    cfg = Config()
    assert ollama_base_url(cfg) == "http://127.0.0.1:11434"
    assert ollama_base_url() == "http://127.0.0.1:11434"
    cfg.set("providers.ollama.base_url", "http://127.0.0.1:12345/v1")
    assert ollama_base_url(cfg) == "http://127.0.0.1:12345"
    monkeypatch.setenv("OLLAMA_HOST", "192.168.0.10:11434")
    assert ollama_base_url(cfg) == "http://192.168.0.10:11434"
    monkeypatch.setenv("BEMTEVI_OLLAMA_URL", "http://example.test:9999/")
    assert ollama_base_url(cfg) == "http://example.test:9999"
    assert OLLAMA_TIMEOUT_S <= 1.5  # onboarding must never hang on a dead local server


def test_list_ollama_models_ok(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"models": [
            {"name": "llama3:8b"}, {"name": "qwen4:latest"}, {"model": "qwen4:latest"},
        ]})

    models, hint = list_ollama_models(Config(), transport=httpx.MockTransport(handler))
    assert models == ["llama3:8b", "qwen4:latest"]  # sorted and deduped
    assert hint == ""
    assert seen["url"] == "http://127.0.0.1:11434/api/tags"


def test_list_ollama_models_unreachable_is_hinted(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    models, hint = list_ollama_models(Config(), timeout=0.2, transport=httpx.MockTransport(handler))
    assert models == []
    assert "http://127.0.0.1:11434" in hint and "ollama serve" in hint


def test_list_ollama_models_http_error_and_empty(monkeypatch):
    def err_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    models, hint = list_ollama_models(Config(), transport=httpx.MockTransport(err_handler))
    assert models == [] and "503" in hint and "http://127.0.0.1:11434" in hint

    def empty_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": []})

    models, hint = list_ollama_models(Config(), transport=httpx.MockTransport(empty_handler))
    assert models == [] and "ollama pull" in hint


def test_compose_planner_keeps_ollama_tags_and_provider_specs():
    assert compose_planner("ollama", "qwen4:latest") == "ollama:qwen4:latest"
    assert compose_planner("ollama", "qwen3-vl:8b") == "ollama:qwen3-vl:8b"
    assert compose_planner("ollama", "opencode-go:deepseek-v4.1-flash") == "opencode-go:deepseek-v4.1-flash"
    assert compose_planner("openai", "openrouter:modelo") == "openrouter:modelo"
    assert compose_planner("opencode-go", "glm-5.3-flash") == "opencode-go:glm-5.3-flash"
    assert split_spec("ollama:qwen4:latest") == ("ollama", "qwen4:latest")


# ---------------------------------------------------------------------------
# STT model menu + download (never touches the network here)
# ---------------------------------------------------------------------------

def test_whisper_catalog_and_role_normalization():
    assert stt.whisper_model_ids() == ["tiny", "base", "small", "medium", "large-v3"]
    assert "~480 MB" in stt.whisper_model_label("small")
    assert "GB" in stt.whisper_model_label("large-v3")
    assert stt.normalize_stt_role("small") == "local:faster-whisper:small"
    assert stt.normalize_stt_role("local:faster-whisper:medium") == "local:faster-whisper:medium"
    assert stt.normalize_stt_role("groq:whisper-large-v3-turbo") == "groq:whisper-large-v3-turbo"
    assert stt.normalize_stt_role("  ") == ""
    assert stt.parse_stt_role("local:faster-whisper:small") == ("local", "small")
    assert stt.parse_stt_role(stt.normalize_stt_role("large-v3")) == ("local", "large-v3")


def test_download_whisper_model_mocked(monkeypatch):
    calls = {}

    def fake(repo_id: str, *, progress=None):
        calls["repo"] = repo_id
        if progress:
            progress("50 MB / 480 MB", 0.5)
        return "C:/cache/faster-whisper-small"

    monkeypatch.setattr(stt, "_hf_snapshot_download", fake)
    events: list[tuple[str, float | None]] = []
    path = stt.download_whisper_model("small", progress=lambda msg, frac=None: events.append((msg, frac)))
    assert path.endswith("faster-whisper-small")
    assert calls["repo"] == "Systran/faster-whisper-small"
    assert events[0][0].startswith("Baixando") and events[-1][1] == 1.0
    assert any(frac == 0.5 for _msg, frac in events)
    with pytest.raises(stt.STTError):
        stt.download_whisper_model("huge")


def test_download_whisper_model_offline_error(monkeypatch):
    def boom(repo_id: str, *, progress=None):
        raise OSError("getaddrinfo failed")

    monkeypatch.setattr(stt, "_hf_snapshot_download", boom)
    with pytest.raises(stt.STTError) as ei:
        stt.download_whisper_model("base")
    msg = str(ei.value)
    assert "Systran/faster-whisper-base" in msg and "conexão" in msg and "OSError" in msg


def test_apply_onboarding_persists_stt_model():
    res = apply_onboarding(Config(), planner_spec="fake:demo", stt_model="medium")
    assert res["stt"] == "local:faster-whisper:medium"
    assert Config.load().role("stt") == "local:faster-whisper:medium"
    res2 = apply_onboarding(Config(), planner_spec="fake:demo", stt_model="groq:whisper-large-v3-turbo")
    assert res2["stt"] == "groq:whisper-large-v3-turbo"
    assert Config.load().role("stt") == "groq:whisper-large-v3-turbo"
