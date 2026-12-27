"""Vendor wire contracts. All requests terminate in httpx.MockTransport."""

import json
import os
from unittest.mock import Mock

import httpx
import pytest

from bemtevi import onboard
from bemtevi.brain.providers import registry
from bemtevi.brain.providers.base import ProviderError, user_message
from bemtevi.brain.providers.native_api import CLAUDE_MODEL, OPENAI_MODEL, VisionAPI
from bemtevi.config import Config
from bemtevi.core import secrets
from bemtevi.core.consent import client_consent, load_consents, provider_host, revoke_consents

CASES = [("openai", OPENAI_MODEL), ("anthropic", CLAUDE_MODEL)]
MESSAGES = [{"role": "system", "content": "Respond with commands."},
            user_message("request", b"main", [b"second"])]


def api(monkeypatch, pid, model, handler):
    key = f"{pid.upper()}_API_KEY"
    monkeypatch.setenv(key, "unit-test-token")
    provider = registry.create_provider(f"{pid}:{model}", Config())
    assert isinstance(provider, VisionAPI)
    provider.transport = httpx.MockTransport(handler)
    return provider


@pytest.mark.parametrize(("pid", "model"), CASES)
def test_native_vision_stream_and_decider(monkeypatch, pid, model):
    requests = []
    usage = {"input_tokens": 9, "output_tokens": 4}
    text = 'done "pronto"'

    def handler(request):
        requests.append(request)
        assert request.headers["authorization"] == "Bearer unit-test-token"
        assert b"unit-test-token" not in request.content
        body = json.loads(request.content)
        assert body["model"] == model
        if pid == "openai":
            assert str(request.url) == "https://api.openai.com/v1/responses"
            assert body["store"] is False and body["max_output_tokens"] == 512
            assert body["instructions"] == MESSAGES[0]["content"]
            assert body["reasoning"] == {"effort": "medium"}
            parts = body["input"][0]["content"]
            assert [p["type"] for p in parts] == ["input_text", "input_image", "input_image"]
            assert parts[2]["image_url"] == "data:image/jpeg;base64,c2Vjb25k"
            response = {"output": [{"type": "reasoning"}, {"type": "message", "content": [
                {"type": "output_text", "text": text}
            ]}], "usage": usage}
            stream = [
                {"type": "response.created"},
                {"type": "response.output_text.delta", "delta": "done "},
                {"type": "response.output_text.delta", "delta": '"pronto"'},
                {"type": "response.completed", "response": response},
            ]
        else:
            assert str(request.url) == "https://api.anthropic.com/v1/messages"
            assert request.headers["anthropic-version"] == "2026-10-21"
            assert body["max_tokens"] == 512 and "reasoning" not in body
            assert body["system"] == MESSAGES[0]["content"] and len(body["messages"]) == 1
            parts = body["messages"][0]["content"]
            assert parts[1] == {"type": "image", "source": {
                "type": "base64", "data": "bWFpbg==", "media_type": "image/jpeg",
            }}
            assert parts[2]["source"]["data"] == "c2Vjb25k"
            response = {"content": [{"type": "thinking", "thinking": "ignore"}, {"type": "text", "text": text}],
                        "usage": usage}
            stream = [
                {"type": "message_start", "message": {"usage": {"input_tokens": 9}}},
                {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "ignore"}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "done "}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": '"pronto"'}},
                {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 4}},
                {"type": "message_stop"},
            ]
        if not body["stream"]:
            return httpx.Response(200, json=response)
        data = "".join(f"event: {x['type']}\ndata: {json.dumps(x)}\n\n" for x in stream)
        return httpx.Response(200, text=data)

    provider = api(monkeypatch, pid, model, handler)
    opts = {"max_tokens": 512, "reasoning_effort": "medium"}
    assert list(provider.stream_chat(MESSAGES, **opts)) == ["done ", '"pronto"']
    assert provider.last_stats["usage"]["prompt_tokens"] == 9
    assert provider.last_stats["usage"]["completion_tokens"] == 4
    assert provider.chat(MESSAGES, **opts) == text
    assert len(requests) == 2


@pytest.mark.parametrize(("pid", "model"), CASES)
def test_native_catalog_and_preview_do_not_upload_or_save_images(monkeypatch, pid, model):
    def handler(request):
        assert request.method == "GET" and request.url.path == "/v1/models" and not request.content
        assert request.headers["authorization"] == "Bearer unit-test-token"
        return httpx.Response(200, json={"data": [{"id": model}]})

    provider = api(monkeypatch, pid, model, handler)
    card, = provider.list_models()
    assert card.spec == f"{pid}:{model}" and card.vision
    monkeypatch.delenv(f"{pid.upper()}_API_KEY")
    monkeypatch.setattr(registry, "create_provider", lambda *a, **kw: provider)
    assert onboard.check_api_key(Config(), card.spec, "unit-test-token")[0]
    assert not secrets.secrets_path().exists()


@pytest.mark.parametrize(("pid", "model"), CASES)
@pytest.mark.parametrize("status", [401, 403, 404, 429, 500])
def test_rejection_never_echoes_credentials_or_content(monkeypatch, pid, model, status):
    handler = Mock(return_value=httpx.Response(status, text="unit-test-token private input"))
    provider = api(monkeypatch, pid, model, handler)
    with pytest.raises(ProviderError) as exc:
        provider.chat(MESSAGES)
    assert str(status) in str(exc.value) and "unit-test-token" not in str(exc.value)
    assert "private input" not in str(exc.value)
    handler.assert_called_once()


@pytest.mark.parametrize(("pid", "model"), CASES)
def test_missing_key_and_interruption_never_contact_the_provider(monkeypatch, pid, model):
    provider = registry.create_provider(f"{pid}:{model}", Config())
    handler = Mock(side_effect=AssertionError)
    provider.transport = httpx.MockTransport(handler)
    with pytest.raises(ProviderError, match=pid.upper() + "_API_KEY"):
        provider.chat(MESSAGES)
    provider = api(monkeypatch, pid, model, handler)
    assert not list(provider.stream_chat(MESSAGES, interrupted=lambda: True))
    handler.assert_not_called()


@pytest.mark.parametrize("data", ['{"type":"response.failed"}', '{"type":"response.incomplete"}',
                                 '{"type":"error"}', 'invalid', '{"type":"ping"}'])
def test_broken_stream_never_restarts_a_turn(monkeypatch, data):
    handler = Mock(return_value=httpx.Response(200, text=(
        'data: {"type":"response.output_text.delta","delta":"click #1\\n"}\n\n'
        f'data: {data}\n\n'
    )))
    stream = api(monkeypatch, "openai", OPENAI_MODEL, handler).stream_chat(MESSAGES)
    assert next(stream) == "click #1\n"
    with pytest.raises(ProviderError):
        next(stream)
    handler.assert_called_once()


def test_claude_alias_and_separate_hosts():
    cfg = Config()
    assert registry.create_provider("claude:sonnet", cfg).spec == "anthropic:sonnet"
    assert provider_host("claude:sonnet", cfg) == "api.anthropic.com"
    assert provider_host("openai:x", cfg) == "api.openai.com"
    assert onboard.preset_for_spec("claude:test")["id"] == "anthropic"
    assert onboard.key_for_spec(cfg, "openrouter:any") == "OPENROUTER_API_KEY"
    cfg.set("providers.openai.base_url", "http://localhost:7777/v1")
    assert not isinstance(registry.create_provider("openai:legacy", cfg), VisionAPI)
    with pytest.raises(ValueError):
        onboard.check_api_key(cfg, "openai:test", "unit-test-token")


@pytest.mark.parametrize(("pid", "model"), CASES)
def test_key_storage_and_explicit_consent(monkeypatch, pid, model):
    key = f"{pid.upper()}_API_KEY"
    cfg = Config()
    kwargs = {"planner_spec": f"{pid}:{model}", "env_key_value": "synthetic-only",
              "env_key_name": key, "consent": True, "realtime_spec": "gemini:live"}
    if not secrets.IS_WINDOWS:
        with pytest.raises(ValueError, match=key):
            onboard.apply_onboarding(cfg, **kwargs)
        assert not secrets.secrets_path().exists()
        return
    monkeypatch.setenv(key, "")
    result = onboard.apply_onboarding(cfg, **kwargs)
    assert secrets.load_secrets()[key] == os.environ[key] == "synthetic-only"
    assert b"synthetic-only" not in secrets.secrets_path().read_bytes()
    assert "synthetic-only" not in cfg.path.read_text("utf8") + str(result)
    assert load_consents()["accepted"] == [f"{pid}@api.{pid}.com"]
    assert not client_consent("codex")


@pytest.mark.parametrize("engine", ["codex", "claude-code"])
def test_mcp_choice_is_independent_from_dive_and_keys(engine):
    cfg = Config()
    previous = cfg.role("planner")
    spec = engine + ":" + onboard.CLIENT_MODELS[engine][2]
    result = onboard.apply_onboarding(cfg, planner_spec=spec, consent=True)
    assert result["engine"] == engine and onboard.active_model(Config.load()) == spec
    assert cfg.role("planner") == previous and client_consent(engine)
    assert not secrets.secrets_path().exists()
    revoke_consents()
    assert not client_consent(engine)
    onboard.apply_onboarding(cfg, planner_spec="claude:custom")
    assert cfg.get("popup.engine") == "dive" and cfg.role("planner") == "anthropic:custom"


def test_wrong_provider_key_is_rejected():
    with pytest.raises(ValueError, match="chave"):
        onboard.apply_onboarding(Config(), planner_spec="claude:test", env_key_name="OPENAI_API_KEY",
                                 env_key_value="unit-test-token")
    assert not secrets.secrets_path().exists()


def test_wrong_vendor_never_receives_a_key(monkeypatch):
    contact = Mock(side_effect=AssertionError("unexpected network request"))
    monkeypatch.setattr(VisionAPI, "list_models", contact)
    with pytest.raises(ValueError, match="chave"):
        onboard.check_api_key(Config(), "openai:sample", "sk-ant-fake-only")
    contact.assert_not_called()


def test_unreadable_store_is_not_overwritten():
    store = secrets.secrets_path()
    store.write_bytes(b"invalid")
    with pytest.raises(RuntimeError, match="preservado"):
        secrets.save_secret("OPENAI_API_KEY", "new")
    assert store.read_bytes() == b"invalid"


def test_no_plaintext_fallback_when_windows_protection_fails(monkeypatch):
    import sys

    monkeypatch.setattr(secrets, "IS_WINDOWS", True)
    monkeypatch.setitem(sys.modules, "win32crypt", None)
    with pytest.raises(RuntimeError, match="DPAPI"):
        secrets.save_secret("ANTHROPIC_API_KEY", "synthetic-only")
    assert not secrets.secrets_path().exists()
