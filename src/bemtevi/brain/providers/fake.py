"""Offline scripted provider (`fake:demo`, `fake:enviar`, `fake:loop`, ...): no key, no network."""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

from .base import ChatProvider, ModelCard

SCRIPTS: dict[str, list[str]] = {
    # Works against FakeDesktop (see core/fake.py): types into the editor and clicks Salvar.
    "demo": [
        'say "Vou digitar no bloco de notas."',
        "click #2",
        'type "olá do bemtevi"',
        "wait 100",
        "click #3",
        'done "Texto salvo no bloco de notas."',
    ],
    # Exercises the confirmation gate: clicking "Enviar" is risky.
    "enviar": [
        'say "Vou preparar e enviar."',
        "click #2",
        'type "mensagem de teste"',
        "click #4",
        'done "Mensagem enviada."',
    ],
    # Endless loop for max-turns / guard tests.
    "loop": ["click 300 300", "wait 10"],
    # Guide/annotation path.
    "annotate": [
        "circle #3",
        'point #4 "botão enviar"',
        'say "Está aqui."',
        'done "Mostrado."',
    ],
    # Guide/teach path with anchored callouts (Skydive-style on-screen bubbles).
    "callout": [
        'callout #2 "Este é o editor de texto."',
        'callout #3 "Aqui você salva o arquivo."',
        'say "Está aqui."',
        'done "Mostrado."',
    ],
    # Password field must be denied by policy.
    "password": ['type #5 "segredo"', 'done "Tentou digitar no campo de senha."'],
    # Instant command sample.
    "instant": ['say "ok"', 'done "Feito."'],
}

FAKE_MODELS = {
    "demo": "scripted demo: digita no editor e salva",
    "enviar": "scripted: clica em Enviar (testa confirmação)",
    "loop": "scripted: loop infinito (testa limites)",
    "annotate": "scripted: circle/point/say",
    "callout": "scripted: callout balões ancorados (guide)",
    "password": "scripted: tenta digitar em campo de senha (deve ser bloqueado)",
    "instant": "scripted: mínimo",
}


class FakeProvider(ChatProvider):
    provider_id = "fake"

    def __init__(self, spec: str, model: str, session_id: str = "ses_fake", delay_s: float = 0.005):
        super().__init__(spec, model or "demo", session_id)
        self.delay_s = delay_s
        self._index = 0
        self._loops = 0

    def _lines(self) -> list[str]:
        key = self.model if self.model in SCRIPTS else "demo"
        return list(SCRIPTS[key])

    def stream_chat(self, messages: list[dict[str, Any]], **_: Any) -> Iterator[str]:
        lines = self._lines()
        while self._index < len(lines):
            line = lines[self._index]
            self._index += 1
            if line.startswith("done ") and self._index >= len(lines):
                yield line + "\n"
                return
            yield line + "\n"
            if self.delay_s:
                time.sleep(self.delay_s)
        if self.model == "loop":
            self._loops += 1
            while True:
                yield "click 300 300\n"
                yield "wait 10\n"
                if self.delay_s:
                    time.sleep(self.delay_s)
        elif self.model == "enviar" and self._loops == 0:
            self._loops += 1
            yield 'done "Mensagem enviada."\n'
        elif self.model == "password" and self._loops == 0:
            self._loops += 1
            yield 'fail "Campo de senha bloqueado."\n'
        self.last_stats = {"usage": {"prompt_tokens": 0, "completion_tokens": 0}, "allowance": None}

    def chat(self, messages: list[dict[str, Any]], **_: Any) -> str:
        return "ok"

    def list_models(self) -> list[ModelCard]:
        return [
            ModelCard(id=k, provider="fake", name=f"fake:{k}", vision=True, tools=False, description=v)
            for k, v in FAKE_MODELS.items()
        ]
