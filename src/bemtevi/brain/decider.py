"""Fast, bounded decisions (is this speech for me? is the goal done?): local heuristics or a small chat model."""

from __future__ import annotations

import json
import re
from typing import Any

from ..config import Config, split_spec
from ..core.consent import ensure_consent
from .providers.base import user_message
from .providers.registry import create_provider, new_session_id

_DECIDER_SYSTEM = (
    "You answer verification questions for a computer-use agent. "
    "Reply with ONLY a compact JSON object like {\"answer\":\"yes\",\"reason\":\"...\"} or "
    "{\"answer\":\"no\",\"reason\":\"...\"}. No markdown, no extra text."
)


def _parse_json_obj(text: str) -> dict[str, Any]:
    if not text:
        return {}
    m = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not m:
        return {}
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


class BaseDecider:
    name = "local"

    def is_for_me(self, text: str) -> bool:
        return True

    def verify_done(self, goal: str, summary: str, obs: Any = None) -> tuple[bool, str]:
        return True, ""


class LocalDecider(BaseDecider):
    """Offline heuristics: every push-to-talk utterance is for us; `done` is trusted."""

    name = "local"


class ChatDecider(BaseDecider):
    def __init__(self, spec: str, config: Config):
        self.spec = spec
        self.config = config
        self.name = spec
        self._provider = None
        self._sid = new_session_id()
        self.verification_error = ""

    def _provider_or_none(self):
        if self._provider is None:
            try:
                self._provider = create_provider(self.spec, self.config, session_id=self._sid)
            except Exception:
                self._provider = False
        return self._provider or None

    def _ask(self, prompt: str, image_jpeg: bytes | None = None, max_tokens: int = 100) -> dict[str, Any]:
        # The decider may use a different host than the planner.
        if not ensure_consent(self.spec, config=self.config, interactive=False):
            return {}
        provider = self._provider_or_none()
        if provider is None:
            return {}
        try:
            text = provider.chat(
                [{"role": "system", "content": _DECIDER_SYSTEM}, user_message(prompt, image_jpeg)],
                max_tokens=max_tokens,
            )
            return _parse_json_obj(text)
        except Exception:
            return {}

    def is_for_me(self, text: str) -> bool:
        prompt = (
            "The user pressed the push-to-talk key of their desktop assistant and said the utterance below. "
            "Is it addressed to the assistant as a request/instruction (not background speech, not a side conversation)? "
            'Answer {"answer":"yes"|"no","reason":"..."}.\n\nUtterance: ' + text[:600]
        )
        ans = self._ask(prompt)
        a = str(ans.get("answer", "yes")).strip().lower()
        return a not in ("no", "não", "nao", "false")

    def verify_done(self, goal: str, summary: str, obs: Any = None) -> tuple[bool, str]:
        prompt = (
            "A computer-use agent says it finished the user's goal. Looking at the screenshot (and the summary), "
            "was the goal visibly completed? If unsure, answer yes only when there is clear evidence.\n"
            f"GOAL: {goal[:600]}\nAGENT SUMMARY: {summary[:400]}\n"
            'Answer {"answer":"yes"|"no","reason":"..."}.'
        )
        img = getattr(obs, "image", None) if obs is not None else None
        ans = self._ask(prompt, image_jpeg=img, max_tokens=120)
        a = str(ans.get("answer", "")).strip().lower()
        self.verification_error = ""
        if a not in ("yes", "no"):
            self.verification_error = "verificação indisponível ou inválida, confira o consentimento e o modelo decisor"
            return False, self.verification_error
        return a == "yes", str(ans.get("reason", ""))[:200]


def make_decider(spec: str, config: Config) -> BaseDecider:
    s = (spec or "local").strip()
    if s.lower() in ("", "local", "off", "none", "heuristic"):
        return LocalDecider()
    low = s.lower()
    if low.startswith("structured:"):
        s = s.split(":", 1)[1].strip()
    elif low.startswith("chat:"):
        s = s.split(":", 1)[1].strip()
    try:
        split_spec(s)
    except Exception:
        return LocalDecider()
    return ChatDecider(s, config)
