"""Provider abstractions and shared helpers."""

from __future__ import annotations

import base64
from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any


class ProviderError(RuntimeError):
    pass


@dataclass
class ModelCard:
    id: str
    provider: str = ""
    name: str = ""
    vision: bool = False
    tools: bool = False
    structured: bool = False
    input_price: float | None = None
    output_price: float | None = None
    monthly_usage: float | None = None
    featured: bool = False
    description: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def spec(self) -> str:
        return f"{self.provider}:{self.id}"

    def vision_str(self) -> str:
        return "visão" if self.vision else "texto"

    def price_str(self) -> str:
        if self.input_price is None and self.output_price is None:
            return "-"
        i = "-" if self.input_price is None else f"{self.input_price:g}"
        o = "-" if self.output_price is None else f"{self.output_price:g}"
        return f"{i}/{o}"

    def usage_str(self) -> str:
        if self.monthly_usage is None:
            return "-"
        return f"${self.monthly_usage:g}"


def user_message(
    text: str, image_jpeg: bytes | None = None, extra_images: list[bytes] | None = None
) -> dict[str, Any]:
    """User message with a main screenshot plus optional extra images (e.g. a motion strip)."""
    images = [img for img in [image_jpeg, *(extra_images or [])] if img]
    if not images:
        return {"role": "user", "content": text}
    content: list[dict[str, Any]] = [{"type": "text", "text": text}]
    for img in images:
        b64 = base64.b64encode(img).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
    return {"role": "user", "content": content}


class ChatProvider(ABC):
    """A chat model that can stream text deltas and answer non-streaming requests."""

    provider_id: str = "?"
    model: str = "?"
    last_stats: dict[str, Any]

    def __init__(self, spec: str, model: str, session_id: str):
        self.spec = spec
        self.model = model
        self.session_id = session_id
        self.last_stats = {}

    @abstractmethod
    def stream_chat(self, messages: list[dict[str, Any]], **opts: Any) -> Iterator[str]:
        """Yield text deltas."""

    @abstractmethod
    def chat(self, messages: list[dict[str, Any]], **opts: Any) -> str:
        """Return the full assistant text for a non-streaming call."""

    @abstractmethod
    def list_models(self) -> list[ModelCard]:
        """Return selectable models (fetched live)."""
