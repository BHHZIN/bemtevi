"""OpenAI-compatible chat provider (Chat Completions, streaming SSE) used for Go, Ollama, LM Studio, vLLM..."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from ... import __version__
from .base import ChatProvider, ModelCard, ProviderError


def scrub(text: str, key: str | None) -> str:
    s = str(text)
    if key:
        s = s.replace(key, "***")
    return s


def _parse_card(pid: str, m: dict[str, Any]) -> ModelCard:
    modalities = m.get("modalities")
    architecture = m.get("architecture")
    mods = modalities.get("input") if isinstance(modalities, dict) else None
    if not mods and isinstance(architecture, dict):
        mods = architecture.get("input_modalities")
    mods = mods if isinstance(mods, list) else []
    vision_known = bool(mods)
    vision = any(x == "image" or str(x).startswith("image/") for x in mods)
    caps = m.get("capabilities") or {}
    tools_raw = caps.get("tools")
    tools = bool(tools_raw.get("supported")) if isinstance(tools_raw, dict) else bool(tools_raw)
    structured = bool(caps.get("structured_output", False))
    cost = (m.get("cost") or {}).get("text") or {}
    ip = (cost.get("input") or {}).get("price") if isinstance(cost.get("input"), dict) else None
    op = (cost.get("output") or {}).get("price") if isinstance(cost.get("output"), dict) else None
    go = m.get("go") or {}
    mu = None
    if isinstance(go.get("monthly_usage"), dict):
        mu = go["monthly_usage"].get("go")
    try:
        caps = m.get("capabilities") or {}
        tool_choices = [k for k in ("tools", "structured_output", "reasoning") if caps.get(k)]
        efforts = []
        reasoning = caps.get("reasoning") or {}
        if isinstance(reasoning, dict):
            efforts = list(reasoning.get("effort") or [])
        return ModelCard(
            id=str(m.get("id", "")),
            provider=pid,
            name=str(m.get("name") or m.get("id", "")),
            vision=vision,
            tools=tools,
            structured=structured,
            input_price=float(ip) if isinstance(ip, (int, float)) else None,
            output_price=float(op) if isinstance(op, (int, float)) else None,
            monthly_usage=float(mu) if isinstance(mu, (int, float)) else None,
            featured=bool(go.get("featured")),
            description=str(m.get("description") or "")[:140],
            extra={"vision_known": vision_known, "type": m.get("type", "chat"), "family": m.get("family", ""),
                   "efforts": efforts, "caps": tool_choices},
        )
    except Exception:
        # Defensive fallback: a malformed catalog entry must not break listing.
        return ModelCard(id=str(m.get("id", "")), provider=pid, name=str(m.get("name") or m.get("id", "")))


class OpenAICompatProvider(ChatProvider):
    def __init__(
        self,
        spec: str,
        model: str,
        *,
        base_url: str,
        api_key: str | None = None,
        api_key_env: str = "OPENAI_API_KEY",
        models_url: str | None = None,
        session_id: str = "ses_bemtevi",
        extra_headers: dict[str, str] | None = None,
        timeout_s: float = 90.0,
        require_key: bool = True,
        default_opts: dict[str, Any] | None = None,
        transport: Any = None,
    ):
        super().__init__(spec, model, session_id)
        self.transport = transport
        self.provider_id = spec.split(":", 1)[0]
        self.base_url = base_url.rstrip("/")
        self.models_url = models_url or f"{self.base_url}/models"
        self.api_key = api_key
        self.api_key_env = api_key_env
        self.timeout_s = float(timeout_s)
        self.require_key = require_key
        self.default_opts = dict(default_opts or {})
        self.headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": f"bemtevi/{__version__}",
        }
        if api_key:
            self.headers["Authorization"] = f"Bearer {api_key}"
        if extra_headers:
            self.headers.update(extra_headers)

    # -- errors --------------------------------------------------------------
    def _require_key(self) -> None:
        if self.require_key and not self.api_key:
            raise ProviderError(
                f"chave de API ausente para {self.provider_id}: defina a variável {self.api_key_env} no ambiente "
                f"(ou no arquivo .env da pasta de configuração do bemtevi)"
            )

    def _http_error(self, status: int, raw: str) -> str:
        msg = scrub(raw, self.api_key).strip().replace("\n", " ")[:300]
        if status in (401, 403):
            return f"acesso negado pelo provedor {self.provider_id} (HTTP {status}) — verifique {self.api_key_env}: {msg}"
        if status == 404:
            return f"modelo/endpoint não encontrado em {self.provider_id} (HTTP 404): {msg}"
        if status == 429:
            return f"limite de uso atingido em {self.provider_id} (HTTP 429): {msg}"
        return f"erro HTTP {status} do provedor {self.provider_id}: {msg}"

    def _timeout(self, timeout_s: float | None) -> httpx.Timeout:
        read = float(timeout_s or self.timeout_s)
        return httpx.Timeout(connect=15.0, read=read, write=30.0, pool=10.0)

    # -- chat ----------------------------------------------------------------
    def _body_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return messages

    def _build_body(self, messages: list[dict[str, Any]], *, stream: bool, max_tokens=None, temperature=None, reasoning_effort=None, extra_body=None) -> dict[str, Any]:
        body: dict[str, Any] = {"model": self.model, "messages": self._body_messages(messages)}
        if stream:
            body["stream"] = True
        if max_tokens:
            body["max_tokens"] = int(max_tokens)
        opts = dict(self.default_opts)
        if reasoning_effort is None:
            reasoning_effort = opts.get("reasoning_effort")
        if temperature is None:
            temperature = opts.get("temperature")
        if temperature is not None and str(temperature).strip() != "":
            body["temperature"] = float(temperature)
        if reasoning_effort:
            body["reasoning_effort"] = str(reasoning_effort)
        if extra_body:
            body.update(extra_body)
        return body

    def stream_chat(
        self,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
        reasoning_effort: str | None = None,
        timeout_s: float | None = None,
        extra_body: dict[str, Any] | None = None,
        interrupted: Callable[[], bool] | None = None,
        **_: Any,
    ) -> Iterator[str]:
        self._require_key()
        url = f"{self.base_url}/chat/completions"
        body = self._build_body(
            messages, stream=True, max_tokens=max_tokens, temperature=temperature,
            reasoning_effort=reasoning_effort, extra_body=extra_body,
        )
        timeout = self._timeout(timeout_s)
        last_err: Exception | None = None
        self.last_stats = {}
        for attempt in range(3):
            if interrupted is not None and interrupted():
                return
            yielded = False
            try:
                with httpx.Client(timeout=timeout, follow_redirects=False, transport=self.transport) as client:
                    with client.stream("POST", url, headers=self.headers, json=body) as resp:
                        if resp.status_code >= 400:
                            raw = resp.read().decode("utf-8", "replace")
                            err = ProviderError(self._http_error(resp.status_code, raw))
                            if resp.status_code in (429,) or resp.status_code >= 500:
                                last_err = err
                                if attempt < 2:
                                    time.sleep(1.5 * (attempt + 1))
                                    continue
                            raise err
                        stats: dict[str, Any] = {"usage": None, "allowance": None}
                        for line in resp.iter_lines():
                            # Heartbeats and reasoning-only chunks are also opportunities
                            # to release a stopped stream before a complete command arrives.
                            if interrupted is not None and interrupted():
                                return
                            if not line:
                                continue
                            if line.startswith(":"):
                                continue
                            data = line[5:].strip() if line.startswith("data:") else line.strip()
                            if not data or data == "[DONE]":
                                continue
                            try:
                                obj = json.loads(data)
                            except Exception:
                                continue
                            if not isinstance(obj, dict):
                                continue
                            if obj.get("usage"):
                                stats["usage"] = obj["usage"]
                            if obj.get("opencode"):
                                stats["allowance"] = obj["opencode"]
                            if obj.get("error"):
                                raise ProviderError("provedor retornou erro: " + scrub(json.dumps(obj["error"]), self.api_key)[:300])
                            choices = obj.get("choices") or []
                            if choices:
                                delta = choices[0].get("delta") or {}
                                content = delta.get("content")
                                if isinstance(content, list):
                                    content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
                                if content:
                                    yielded = True
                                    yield str(content)
                        self.last_stats = stats
                        return
            except ProviderError:
                raise
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if yielded:
                    raise ProviderError(f"conexão interrompida durante o streaming ({type(exc).__name__})") from exc
                last_err = exc
                if attempt < 2:
                    time.sleep(1.2 * (attempt + 1))
                    continue
                raise ProviderError(f"falha de rede ao chamar {self.provider_id}: {type(exc).__name__}: {exc}") from exc
        if last_err:
            raise ProviderError(str(last_err))

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
        reasoning_effort: str | None = None,
        timeout_s: float | None = None,
        extra_body: dict[str, Any] | None = None,
        **_: Any,
    ) -> str:
        self._require_key()
        url = f"{self.base_url}/chat/completions"
        body = self._build_body(
            messages, stream=False, max_tokens=max_tokens, temperature=temperature,
            reasoning_effort=reasoning_effort, extra_body=extra_body,
        )
        timeout = self._timeout(timeout_s)
        last_err: Exception | None = None
        for attempt in range(3):
            try:
                with httpx.Client(timeout=timeout, follow_redirects=False, transport=self.transport) as client:
                    resp = client.post(url, headers=self.headers, json=body)
                    if resp.status_code >= 400:
                        err = ProviderError(self._http_error(resp.status_code, resp.text))
                        if resp.status_code == 429 or resp.status_code >= 500:
                            last_err = err
                            if attempt < 2:
                                time.sleep(1.5 * (attempt + 1))
                                continue
                        raise err
                    obj = resp.json()
                    self.last_stats = {"usage": obj.get("usage"), "allowance": obj.get("opencode")}
                    choices = obj.get("choices") or []
                    if not choices:
                        return ""
                    msg = choices[0].get("message") or {}
                    content = msg.get("content")
                    if isinstance(content, list):
                        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
                    return str(content or "")
            except ProviderError:
                raise
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_err = exc
                if attempt < 2:
                    time.sleep(1.2 * (attempt + 1))
                    continue
                raise ProviderError(f"falha de rede ao chamar {self.provider_id}: {type(exc).__name__}: {exc}") from exc
        if last_err:
            raise ProviderError(str(last_err))
        return ""

    # -- models --------------------------------------------------------------
    def list_models(self) -> list[ModelCard]:
        headers = {k: v for k, v in self.headers.items() if k != "Content-Type"}
        try:
            with httpx.Client(timeout=httpx.Timeout(connect=8.0, read=20.0, write=10.0, pool=5.0), transport=self.transport) as client:
                resp = client.get(self.models_url, headers=headers)
        except httpx.HTTPError as exc:
            raise ProviderError(f"não consegui listar modelos de {self.provider_id} ({self.models_url}): {type(exc).__name__}") from exc
        if resp.status_code >= 400:
            raise ProviderError(self._http_error(resp.status_code, resp.text))
        try:
            data = resp.json()
        except Exception as exc:
            raise ProviderError(f"resposta inválida de {self.models_url}") from exc
        items = data.get("data") if isinstance(data, dict) else data
        if not isinstance(items, list):
            return []
        cards = []
        for m in items:
            if not isinstance(m, dict) or not m.get("id"):
                continue
            card = _parse_card(self.provider_id, m)
            if card.extra.get("type") not in (None, "", "chat"):
                continue
            cards.append(card)
        cards.sort(key=lambda c: (not c.featured, c.id))
        return cards
