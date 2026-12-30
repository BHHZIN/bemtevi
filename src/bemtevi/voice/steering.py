"""Stable, revisioned speech hypotheses. Provisional text stays in memory."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from .continuous import fold, is_stop

Intent = Literal["request", "correction", "append", "hold", "stop"]

_HOLD = {"pausa", "pause", "espera", "aguarde", "espere", "um momento", "wait", "hold on"}
_CORRECTIONS = (
    "na verdade", "quis dizer", "corrigindo", "em vez disso", "troque", "nao",
    "actually", "instead", "i meant", "scratch that", "no",
    "en realidad", "quise decir", "en vez de",
)
_APPENDS = ("e depois", "em seguida", "tambem", "and then", "also", "luego", "despues")
_REQUESTS = {
    "abra", "abre", "abrir", "open", "clique", "clica", "click", "feche", "fecha", "close",
    "digite", "escreva", "type", "press", "pressione", "role", "scroll", "procure", "pesquise",
    "search", "find", "leia", "read", "selecione", "select", "copie", "cole", "mova", "arraste",
    "salve", "save", "coloque", "crie", "create", "faca", "make", "va", "go", "entre",
    "mostre", "show", "analise", "analyze", "desenhe", "draw", "pinte", "paint",
    "apague", "delete", "envie", "send", "instale", "baixe", "busca", "escribe",
}
_DANGLING = {
    "e", "ou", "de", "do", "da", "dos", "das", "para", "pra", "com", "no", "na", "nos",
    "nas", "que", "o", "a", "um", "uma", "em", "and", "or", "to", "the", "with", "of",
    "in", "at", "el", "la", "y", "por",
}
_FILLERS = (
    "por favor", "voce pode", "pode", "eu quero que voce", "please", "can you", "could you",
    "puedes",
)


def _words(text: str) -> list[str]:
    return re.findall(r"[^\s,.;:!?]+", fold(text))


def _starts(words: list[str], prefixes: tuple[str, ...]) -> int:
    for prefix in prefixes:
        tokens = prefix.split()
        if words[:len(tokens)] == tokens:
            return len(tokens)
    return 0


def speech_intent(text: str) -> Intent:
    phrase = " ".join(_words(text))
    if is_stop(text) or phrase in {"para", "pare tudo", "cancel", "cancel it", "detente", "deten"}:
        return "stop"
    if phrase in _HOLD:
        return "hold"
    words = phrase.split()
    if _starts(words, _CORRECTIONS):
        return "correction"
    if _starts(words, _APPENDS):
        return "append"
    return "request"


def actionable_partial(text: str) -> bool:
    """Only explicit commands with an object, or explicit corrections with content."""
    words = _words(text)
    intent = speech_intent(text)
    if not words or words[-1] in _DANGLING:
        return False
    if intent == "correction":
        return len(words) > _starts(words, _CORRECTIONS) + 1
    if intent == "append":
        words = words[_starts(words, _APPENDS):]
    words = words[_starts(words, _FILLERS):]
    return len(words) >= 2 and words[0] in _REQUESTS


@dataclass(frozen=True)
class SpeechRevision:
    utterance_id: int
    revision: int
    text: str
    final: bool
    intent: Intent


class SpeechSteerer:
    """One local utterance at a time; emit whole stable clauses and a single final revision."""

    def __init__(self) -> None:
        self.utterance_id = 0
        self._open = False
        self.start()

    @property
    def active(self) -> bool:
        return self._open

    def start(self) -> int:
        self.utterance_id += 1
        self.revision = 0
        self._previous: list[str] = []
        self._emitted: list[str] = []
        self._open = True
        self._control_sent = False
        return self.utterance_id

    def cancel(self) -> None:
        self._open = False
        self._previous.clear()
        self._emitted.clear()

    def update(self, text: str, *, final: bool = False) -> SpeechRevision | None:
        if not self._open:
            return None
        text = " ".join((text or "").split())
        words = _words(text)
        if final:
            self._open = False
            if not words or self._control_sent:
                return None
        elif self._control_sent or not words:
            return None
        intent = speech_intent(text)
        control = intent in ("stop", "hold")
        if not final and not control:
            # Agreement across two successive hypotheses closes the shared tokens.
            # Keep original casing and accents in the revision sent to the runner.
            agreed = 0
            for previous, current in zip(self._previous, words, strict=False):
                if previous != current:
                    break
                agreed += 1
            self._previous = words
            if not agreed:
                return None
            tokens = list(re.finditer(r"[^\s,.;:!?]+", text))
            text = text[:tokens[agreed - 1].end()]
            words = words[:agreed]
            intent = speech_intent(text)
            if not actionable_partial(text) or words == self._emitted:
                return None
            if words[:len(self._emitted)] == self._emitted and self._emitted:
                if len(words) - len(self._emitted) < 2:
                    return None
        self._emitted = words
        self.revision += 1
        self._control_sent = control
        return SpeechRevision(self.utterance_id, self.revision, text, final, intent)
