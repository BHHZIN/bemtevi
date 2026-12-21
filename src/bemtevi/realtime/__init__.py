"""Realtime Live engine: full-duplex audio + screen frames + tool calling (Gemini Live, OpenAI Realtime, Qwen-Omni-Realtime, fake)."""

from __future__ import annotations

from .session import RealtimeError, RealtimeSession

__all__ = ["RealtimeError", "RealtimeSession"]
