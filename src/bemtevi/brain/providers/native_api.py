"""Vision and text adapters for OpenAI Responses and Anthropic Messages."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from ...config import CLAUDE_MODEL, OPENAI_MODEL
from .base import ModelCard, ProviderError
from .openai_compat import OpenAICompatProvider


def _parts(content, *, claude: bool) -> list[dict]:
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    parts = []
    for part in content:
        if part["type"] == "text":
            parts.append({"type": "text" if claude else "input_text", "text": part["text"]})
        elif part["type"] == "image_url":
            url = part["image_url"]["url"]
            head, _, data = url.partition(",")
            if not data or head not in ("data:image/jpeg;base64", "data:image/png;base64", "data:image/webp;base64"):
                raise ProviderError("A captura precisa ser uma imagem local em base64.")
            if claude:
                parts.append({"type": "image", "source": {
                    "type": "base64", "media_type": head[5:].split(";")[0], "data": data,
                }})
            else:
                parts.append({"type": "input_image", "image_url": url})
        else:
            raise ProviderError("Conteúdo de mensagem incompatível com o provedor.")
    return parts


class VisionAPI(OpenAICompatProvider):
    """Shared authenticated HTTP transport. Never retry a partially executed desktop turn."""

    @property
    def claude(self):
        return self.provider_id == "anthropic"

    def _body(self, messages, *, stream, max_tokens, reasoning_effort=None):
        instructions = "\n".join(str(m["content"]) for m in messages if m["role"] == "system")
        turns = [{"role": m["role"], "content": _parts(m["content"], claude=self.claude)}
                 for m in messages if m["role"] != "system"]
        body: dict[str, Any] = {"model": self.model, "stream": stream}
        if self.claude:
            body.update(messages=turns, max_tokens=max_tokens or 1200)
            if instructions:
                body["system"] = instructions
        else:
            body.update(input=turns, store=False)
            if max_tokens:
                body["max_output_tokens"] = max_tokens
            if instructions:
                body["instructions"] = instructions
            effort = reasoning_effort or self.default_opts.get("reasoning_effort")
            if effort:
                body["reasoning"] = {"effort": effort}
        return body

    def _check(self, response):
        if response.is_success:
            return
        code = response.status_code
        reason = {
            401: f"confira {self.api_key_env}", 403: "acesso negado ao modelo",
            404: "confira o identificador do modelo", 429: "limite de uso atingido",
        }.get(code, "o provedor recusou a solicitação")
        # Error payloads may echo private prompts or API credentials.
        raise ProviderError(f"{self.provider_id} HTTP {code}: {reason}")

    def _usage(self, value):
        if isinstance(value, dict):
            usage = self.last_stats.setdefault("usage", {})
            usage.update(value)
            for key, alias in (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens")):
                if key in usage:
                    usage[alias] = usage[key]

    def _generate(
        self, messages, *, stream, max_tokens=None, timeout_s=None, reasoning_effort=None,
        interrupted: Callable[[], bool] | None = None, **_: Any,
    ) -> Iterator[str]:
        self._require_key()
        self.last_stats = {}
        if interrupted and interrupted():
            return
        body = self._body(messages, stream=stream, max_tokens=max_tokens, reasoning_effort=reasoning_effort)
        url = self.base_url + ("/messages" if self.claude else "/responses")
        headers = {**self.headers, "Accept": "text/event-stream" if stream else "application/json"}
        try:
            with httpx.Client(timeout=self._timeout(timeout_s), transport=self.transport) as client:
                with client.stream("POST", url, headers=headers, json=body) as response:
                    self._check(response)
                    if not stream:
                        response.read()
                        obj = response.json()
                        self._usage(obj.get("usage"))
                        if obj.get("error") or obj.get("status") in ("failed", "incomplete", "cancelled"):
                            raise ProviderError(f"Resposta incompleta de {self.provider_id}.")
                        parts = obj["content"] if self.claude else [
                            p for item in obj["output"] if item.get("type") == "message" for p in item.get("content", [])
                        ]
                        text = "".join(p["text"] for p in parts if p.get("type") in ("output_text", "text"))
                        if not text:
                            raise ProviderError(f"{self.provider_id} não retornou texto.")
                        yield text
                        return
                    received = False
                    for line in response.iter_lines():
                        if interrupted and interrupted():
                            return
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if not data or data == "[DONE]":
                            continue
                        event = json.loads(data)
                        kind = event["type"]
                        if kind in ("error", "response.failed", "response.incomplete", "response.cancelled"):
                            raise ProviderError(f"{self.provider_id} interrompeu a resposta ({kind}).")
                        if kind == "message_start":
                            self._usage(event["message"].get("usage"))
                        if kind == "message_delta":
                            self._usage(event.get("usage"))
                            if event["delta"].get("stop_reason") in ("max_tokens", "refusal", "model_context_window_exceeded"):
                                raise ProviderError("Claude interrompeu a resposta antes de concluir.")
                        if kind == ("message_stop" if self.claude else "response.completed"):
                            if not self.claude:
                                self._usage(event["response"].get("usage"))
                            if not received:
                                raise ProviderError(f"{self.provider_id} não retornou texto.")
                            return
                        text = None
                        if self.claude and kind == "content_block_delta" and event["delta"]["type"] == "text_delta":
                            text = event["delta"]["text"]
                        elif not self.claude and kind == "response.output_text.delta":
                            text = event["delta"]
                        if text and isinstance(text, str):
                            received = True
                            yield text
                    raise ProviderError(f"Conexão encerrada sem resposta final de {self.provider_id}.")
        except httpx.HTTPError as exc:
            raise ProviderError(f"Falha de rede em {self.provider_id} ({type(exc).__name__}).") from None
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ProviderError(f"Resposta inválida de {self.provider_id}.") from None

    def stream_chat(self, messages, **opts):
        return self._generate(messages, stream=True, **opts)

    def chat(self, messages, **opts):
        return "".join(self._generate(messages, stream=False, **opts))

    def list_models(self) -> list[ModelCard]:
        self._require_key()
        try:
            with httpx.Client(timeout=self._timeout(10), transport=self.transport) as client:
                models = []
                params = {}
                seen = set()
                while True:
                    response = client.get(self.models_url, headers=self.headers, params=params)
                    self._check(response)
                    page = response.json()
                    if not isinstance(page["data"], list):
                        raise ValueError
                    models.extend(page["data"])
                    if not self.claude or not page.get("has_more"):
                        break
                    cursor = page.get("last_id")
                    if not isinstance(cursor, str) or not cursor or cursor in seen or len(seen) >= 100:
                        raise ValueError
                    seen.add(cursor)
                    params = {"after_id": cursor}
        except (httpx.HTTPError, KeyError, ValueError, TypeError):
            raise ProviderError(f"Falha ao listar modelos de {self.provider_id}.") from None
        cards = []
        for entry in models:
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
                continue
            model = entry["id"]
            if self.claude:
                vision = model.startswith("claude-")
            else:
                vision = model.startswith(("gpt-4o", "gpt-4.1", "gpt-5", "gpt-6", "o3", "o4")) and not any(
                    suffix in model for suffix in ("-audio", "-tts", "-transcribe", "-realtime", "-search", "-embedding")
                )
            cards.append(ModelCard(
                id=model, name=entry.get("display_name") or model, provider=self.provider_id,
                vision=vision, featured=model in (OPENAI_MODEL, CLAUDE_MODEL), extra={"vision_known": False},
            ))
        return sorted(cards, key=lambda c: (not c.featured, c.id))
