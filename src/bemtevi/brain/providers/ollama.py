"""Ollama: OpenAI-compatible chat endpoint + native model discovery (/api/tags, /api/show)."""

from __future__ import annotations

import base64
from typing import Any

import httpx

from .base import ModelCard, ProviderError
from .openai_compat import OpenAICompatProvider

_VISION_HINTS = ("qwen4", "qwen3-vl", "qwen2.5-vl", "qwen2-vl", "llava", "vision", "-vl", "gemma3", "minicpm-v", "moondream", "pixtral")


class OllamaProvider(OpenAICompatProvider):
    def __init__(self, spec: str, model: str, *, base_url: str = "http://127.0.0.1:11434/v1", **kwargs: Any):
        kwargs.pop("models_url", None)
        kwargs.pop("require_key", None)
        super().__init__(
            spec, model, base_url=base_url, models_url=None, require_key=False,
            api_key_env="OLLAMA_API_KEY", **kwargs,
        )
        root = base_url.rstrip("/")
        if root.endswith("/v1"):
            root = root[:-3]
        self.native_root = root

    def list_models(self) -> list[ModelCard]:
        try:
            with httpx.Client(timeout=httpx.Timeout(connect=1.5, read=8.0, write=5.0, pool=3.0), transport=self.transport) as client:
                resp = client.get(f"{self.native_root}/api/tags")
                if resp.status_code >= 400:
                    raise ProviderError(f"Ollama respondeu HTTP {resp.status_code} em {self.native_root}/api/tags")
                data = resp.json()
                cards: list[ModelCard] = []
                for m in data.get("models") or []:
                    name = str(m.get("name") or m.get("model") or "")
                    if not name:
                        continue
                    caps: list[str] = []
                    try:
                        show = client.post(f"{self.native_root}/api/show", json={"model": name, "name": name})
                        if show.status_code < 400:
                            sj = show.json()
                            caps = [str(c).lower() for c in (sj.get("capabilities") or [])]
                            if not caps:
                                # Heuristic from families / details
                                fam = " ".join(str(v) for v in (sj.get("details") or {}).values()).lower()
                                if "vision" in fam or "clip" in fam or "mllama" in fam:
                                    caps.append("vision")
                    except Exception:
                        pass
                    low = name.lower()
                    vision = ("vision" in caps) or any(h in low for h in _VISION_HINTS)
                    tools = ("tools" in caps) if caps else True
                    size_gb = round(float(m.get("size") or 0) / 1e9, 1)
                    cards.append(
                        ModelCard(
                            id=name,
                            provider="ollama",
                            name=f"{name} ({size_gb} GB)" if size_gb else name,
                            vision=vision,
                            tools=tools,
                            description="local via Ollama",
                            extra={"vision_known": bool(caps)},
                        )
                    )
                cards.sort(key=lambda c: (not c.vision, c.id))
                return cards
        except ProviderError:
            raise
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Ollama não está acessível em {self.native_root} ({type(exc).__name__}). Rode `ollama serve` ou configure providers.ollama.base_url."
            ) from exc


# b64 helper kept for future multimodal parts
def _b64(jpeg: bytes) -> str:  # pragma: no cover
    return base64.b64encode(jpeg).decode("ascii")
