"""CLI model picker contracts and credential boundaries."""

import json
from types import SimpleNamespace

import httpx
import pytest

from bemtevi import codex_warm, engines, mcp_clients, onboard
from bemtevi.brain.providers import registry
from bemtevi.brain.providers.base import ProviderError
from bemtevi.config import CLIENT_MODELS, PROVIDER_IDS, Config


def test_cli_picker_pages_are_read_without_an_agent_turn(monkeypatch):
    calls = []

    class Server:
        def __init__(self, command, env, cwd):
            assert "OPENAI_API_KEY" not in env

        def initialize(self, stop):
            pass

        def call(self, stop, method, params):
            assert method == "model/list" and not params["includeHidden"]
            calls.append(params.get("cursor"))
            if len(calls) == 1:
                return {"data": [{"id": "a"}, {"id": "private", "hidden": True}], "nextCursor": "second"}
            return {"data": [{"id": "b"}, {"id": "a"}]}

        def close(self):
            calls.append("closed")

    monkeypatch.setattr(codex_warm, "_Server", Server)
    monkeypatch.setattr(engines, "find_exe", lambda _: "codex.exe")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic")
    assert onboard.catalog_ids(Config(), "codex") == ["a", "b"]
    assert calls == [None, "second", "closed"]


def test_claude_catalog_only_uses_initialize_and_filtered_environment(monkeypatch):
    def request(args, **kwargs):
        assert "ANTHROPIC_API_KEY" not in kwargs["env"]
        message = json.loads(kwargs["input"])
        assert message["request"] == {"subtype": "initialize"}
        models = [{"value": "opus[1m]"}, {"value": "sonnet"}]
        response = {"request_id": message["request_id"], "subtype": "success", "response": {"models": models}}
        return SimpleNamespace(stdout=json.dumps({"type": "control_response", "response": response}))

    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic")
    monkeypatch.setattr(engines, "find_exe", lambda _: "claude.exe")
    monkeypatch.setattr(mcp_clients.subprocess, "run", request)
    assert onboard.catalog_ids(Config(), "claude-code") == ["opus[1m]", "sonnet"]


def test_every_supported_provider_has_a_picker_and_model_ids_round_trip():
    assert {p["id"] for p in onboard.PRESETS} == set(PROVIDER_IDS) | set(CLIENT_MODELS)
    assert onboard.compose_planner("openrouter", "company/name:free") == "openrouter:company/name:free"
    assert onboard.compose_planner("lmstudio", "local-model:8b") == "lmstudio:local-model:8b"


def test_anthropic_catalog_resolves_all_pages_and_stops_on_cycles(monkeypatch):
    requested = []

    def response(request):
        assert request.method == "GET" and not request.content
        assert request.headers["Authorization"] == "Bearer test"
        requested.append(request.url.params.get("after_id"))
        return httpx.Response(200, json={"has_more": len(requested) != 2, "last_id": "model-a",
                                         "data": [{"id": "model-a" if len(requested) == 1 else "model-b"}]})

    provider = registry.probe_provider("anthropic", Config())
    provider.transport = httpx.MockTransport(response)
    monkeypatch.setattr(registry, "probe_provider", lambda *_: provider)
    assert onboard.catalog_ids(Config(), "anthropic", "test") == ["model-a", "model-b"]
    assert requested == [None, "model-a"]
    with pytest.raises(ProviderError):
        onboard.catalog_ids(Config(), "anthropic", "test")


def test_unsaved_key_is_not_sent_to_overridden_api_endpoint():
    cfg = Config({"providers": {"openai": {"base_url": "https://example.invalid/v1"}}})
    with pytest.raises(ValueError):
        onboard.catalog_ids(cfg, "openai", "test")
