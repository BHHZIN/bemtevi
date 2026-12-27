from __future__ import annotations

import json

import httpx
import pytest

from bemtevi.brain.providers import registry
from bemtevi.brain.providers.base import ModelCard, ProviderError
from bemtevi.brain.providers.fake import FakeProvider
from bemtevi.brain.providers.openai_compat import OpenAICompatProvider
from bemtevi.config import Config


def _provider(handler, **kw):
    base = dict(
        base_url="https://go.test/openai/v1",
        models_url="https://go.test/v1/models",
        api_key="sk-test-secret",
        api_key_env="OPENCODE_API_KEY",
        session_id="ses_bemtevi_test",
        extra_headers={"x-opencode-session": "ses_bemtevi_test"},
        transport=httpx.MockTransport(handler),
    )
    base.update(kw)
    return OpenAICompatProvider("opencode-go:deepseek-v4.1-flash", "deepseek-v4.1-flash", **base)


def test_stream_chat_parses_sse_and_captures_stats():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        sse = (
            'data: {"choices":[{"delta":{"reasoning_content":"pensando..."}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"click "}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"#3\\n"}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"done \\"ok\\""}}]}\n\n'
            'data: {"choices":[],"usage":{"prompt_tokens":10,"completion_tokens":2},"opencode":{"allowance":0.01}}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=sse.encode("utf-8"), headers={"content-type": "text/event-stream"})

    p = _provider(handler)
    out = "".join(p.stream_chat([{"role": "user", "content": "oi"}], max_tokens=50, reasoning_effort="low"))
    assert out == 'click #3\ndone "ok"'
    assert p.last_stats["usage"]["prompt_tokens"] == 10
    assert p.last_stats["allowance"] == {"allowance": 0.01}
    assert seen["url"] == "https://go.test/openai/v1/chat/completions"
    assert seen["headers"]["authorization"] == "Bearer sk-test-secret"
    assert seen["headers"]["user-agent"].startswith("bemtevi/")
    assert seen["headers"]["x-opencode-session"] == "ses_bemtevi_test"
    assert seen["body"]["model"] == "deepseek-v4.1-flash"
    assert seen["body"]["stream"] is True
    assert seen["body"]["max_tokens"] == 50
    assert seen["body"]["reasoning_effort"] == "low"


def test_stream_error_scrubs_key_and_reports_status():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "invalid api key sk-test-secret"}})

    p = _provider(handler)
    with pytest.raises(ProviderError) as ei:
        list(p.stream_chat([{"role": "user", "content": "oi"}]))
    msg = str(ei.value)
    assert "401" in msg and "OPENCODE_API_KEY" in msg
    assert "sk-test-secret" not in msg


def test_chat_non_streaming_and_plain_text_error():
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["stream"] is False if "stream" in body else True
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 3}, "opencode": {"allowance": 0.001}},
        )

    p = _provider(handler)
    assert p.chat([{"role": "user", "content": "oi"}], max_tokens=10) == "ok"
    assert p.last_stats["usage"]["prompt_tokens"] == 3


def test_missing_key_raises_only_when_calling():
    p = _provider(lambda r: httpx.Response(200, json={}), api_key=None)
    with pytest.raises(ProviderError) as ei:
        list(p.stream_chat([{"role": "user", "content": "oi"}]))
    assert "OPENCODE_API_KEY" in str(ei.value)
    with pytest.raises(ProviderError):
        p.chat([{"role": "user", "content": "oi"}])


def test_list_models_parses_go_catalog():
    payload = {
        "object": "list",
        "data": [
            {
                "id": "deepseek-v4.1-flash",
                "object": "model",
                "name": "DeepSeek V4.1 Flash 1214",
                "modalities": {"input": ["text", "image/jpeg", "image/png"], "output": ["text"]},
                "capabilities": {"tools": {"supported": True}, "structured_output": True},
                "cost": {"text": {"input": {"price": 0.15}, "output": {"price": 0.6}}},
                "go": {"monthly_usage": {"go": 100, "go-plus": 200}, "featured": True},
                "description": "flash with computer use",
            },
            {
                "id": "deepseek-v4-pro",
                "name": "DeepSeek V4 Pro",
                "modalities": {"input": ["text"], "output": ["text"]},
                "capabilities": {"tools": {"supported": True}},
                "cost": {"text": {"input": {"price": 0.66}, "output": {"price": 1.98}}},
                "go": {"monthly_usage": {"go": 15}},
            },
            {"id": "jev-1.16", "name": "Jev", "type": "decision", "modalities": {"input": ["text", "image/png"]}},
            {"id": "qwen3.8-flash", "name": "Qwen", "modalities": {"input": ["image/png", "text"]}, "capabilities": {}},
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://go.test/v1/models"
        return httpx.Response(200, json=payload)

    p = _provider(handler)
    cards = p.list_models()
    ids = [c.id for c in cards]
    assert "jev-1.16" not in ids  # non-chat models are skipped
    flash = next(c for c in cards if c.id == "deepseek-v4.1-flash")
    assert flash.vision and flash.tools and flash.structured and flash.featured
    assert flash.input_price == 0.15 and flash.output_price == 0.6 and flash.monthly_usage == 100
    assert flash.spec == "opencode-go:deepseek-v4.1-flash"
    pro = next(c for c in cards if c.id == "deepseek-v4-pro")
    assert pro.vision is False and pro.extra["vision_known"] is True
    qwen = next(c for c in cards if c.id == "qwen3.8-flash")
    assert qwen.vision is True
    # featured first
    assert ids.index("deepseek-v4.1-flash") < ids.index("deepseek-v4-pro")


def test_registry_parses_specs_and_builds_go_provider(monkeypatch):
    cfg = Config()
    assert registry.split_spec("go:deepseek-v4.1-flash") == ("opencode-go", "deepseek-v4.1-flash")
    assert registry.split_spec("demo:x") == ("fake", "x")
    with pytest.raises(ValueError):
        registry.split_spec("unknown-provider:model")
    with pytest.raises(ValueError):
        registry.split_spec("sem-dois-pontos")

    monkeypatch.setenv("OPENCODE_API_KEY", "oc_sk_test")
    p = registry.create_provider("opencode-go:deepseek-v4.1-flash", cfg, session_id="ses_fixed")
    assert p.headers["Authorization"] == "Bearer oc_sk_test"
    assert p.headers["x-opencode-session"] == "ses_fixed"
    assert p.headers["User-Agent"].startswith("bemtevi/")
    assert p.base_url == "https://opencode.ai/inference/go/openai/v1"
    assert p.models_url == "https://opencode.ai/inference/go/v1/models"

    f = registry.create_provider("fake:demo", cfg)
    assert isinstance(f, FakeProvider)
    cards = f.list_models()
    assert any(c.id == "demo" and c.vision for c in cards)

    oll = registry.create_provider("ollama:qwen4", cfg)
    assert oll.base_url == "http://127.0.0.1:11434/v1"
    assert oll.native_root == "http://127.0.0.1:11434"


def test_registry_catalog_cache_and_refresh(monkeypatch):
    calls = {"n": 0}

    class Stub:
        def list_models(self):
            calls["n"] += 1
            return [ModelCard(id="m1", provider="opencode-go", vision=True)]

    monkeypatch.setattr(registry, "probe_provider", lambda pid, cfg: Stub())
    cfg = Config()
    first = registry.list_all_models(cfg, ["opencode-go"])
    assert first["opencode-go"]["cached"] is False and calls["n"] == 1
    second = registry.list_all_models(cfg, ["opencode-go"])
    assert second["opencode-go"]["cached"] is True and calls["n"] == 1
    assert second["opencode-go"]["models"][0].id == "m1"
    registry.list_all_models(cfg, ["opencode-go"], refresh=True)
    assert calls["n"] == 2


def test_ollama_list_models(monkeypatch):
    from bemtevi.brain.providers.ollama import OllamaProvider

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen4:latest", "size": 20_000_000_000}, {"name": "llama3:8b", "size": 4_500_000_000}]})
        if request.url.path == "/api/show":
            body = json.loads(request.content)
            if body["model"].startswith("qwen4"):
                return httpx.Response(200, json={"capabilities": ["completion", "vision", "tools"]})
            return httpx.Response(200, json={"capabilities": ["completion"]})
        return httpx.Response(404)

    p = OllamaProvider("ollama:qwen4", "qwen4", base_url="http://127.0.0.1:11434/v1", transport=httpx.MockTransport(handler))
    cards = p.list_models()
    q = next(c for c in cards if c.id == "qwen4:latest")
    assert q.vision and q.tools and q.provider == "ollama"
    l3 = next(c for c in cards if c.id == "llama3:8b")
    assert not l3.vision and not l3.tools


def test_ollama_unreachable_is_a_provider_error():
    from bemtevi.brain.providers.ollama import OllamaProvider

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    p = OllamaProvider("ollama:qwen4", "qwen4", base_url="http://127.0.0.1:11434/v1", transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderError):
        p.list_models()


def test_interruption_stops_at_reasoning_only_sse_and_never_enters_body():
    seen = []

    def handler(request):
        body = json.loads(request.content)
        assert "interrupted" not in body
        seen.append(body)
        return httpx.Response(200, content=(
            b'data: {"choices":[{"delta":{"reasoning_content":"thinking"}}]}\n\n'
            b'data: {"choices":[{"delta":{"content":"click #1"}}]}\n\n'
        ))

    result = list(_provider(handler).stream_chat([], interrupted=lambda: bool(seen)))
    assert not result and len(seen) == 1
