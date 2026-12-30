"""Volatile agenda for popup-owned tasks. Only user requests change the stack."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum, auto

from .voice.continuous import fold


class Intent(Enum):
    ACK = auto()
    HOLD = auto()
    DETOUR = auto()
    UPDATE = auto()
    REPLACE = auto()
    RETURN = auto()
    CLEAR = auto()
    RESUME = auto()


_ACK = {"ok", "okay", "obrigado", "obrigada", "valeu", "perfeito", "beleza", "thanks", "thank you", "gracias", "perfecto", "entendido"}
_HOLD = {"pausa", "pause", "espere", "espera", "aguarde", "wait", "hold on", "espera un momento"}
_RETURN = {
    "cancele esta tarefa e volte", "cancela esta tarefa e volta", "cancelar atual e voltar",
    "cancele a tarefa atual e volte", "cancele e volte", "cancel current and resume",
    "cancel this task and go back", "cancela esta tarea y vuelve",
}
_CLEAR = {
    "esqueca as tarefas pendentes", "apague as pendencias", "limpe as tarefas pendentes",
    "descarte as tarefas pendentes", "clear pending tasks", "forget pending tasks", "olvida las tareas pendientes",
}
_RESUME = {"retome a tarefa anterior", "retomar tarefa anterior", "resume previous task", "retoma la tarea anterior"}
_DETOUR = re.compile(
    r"^(?:antes disso|primeiro|paus[ea] (?:esta|a|essa) tarefa e|"
    r"interrompa (?:esta|a) tarefa e|before that|first|pause (?:this|the) task and|"
    r"antes de eso|primero|pausa esta tarea y)[ ,:]+(.+)$"
)
_REPLACE = re.compile(
    r"^(?:esqueca isso|deixe isso|em vez disso|forget that|never mind|instead|"
    r"olvida eso|en vez de eso)[ ,:]+(.+)$"
)


_SENSITIVE = re.compile(
    r"\b(?:delete|erase|remove|uninstall|send|submit|buy|purchase|pay|"
    r"apag(?:ue|ar)|exclu(?:a|ir)|remov(?:a|er)|desinstal(?:e|ar)|envi(?:e|ar)|"
    r"compr(?:e|ar)|pagu?e|elimin(?:a|ar)|enviar|comprar)\b"
)
_CLOSE = re.compile(r"\b(?:close|quit|exit|feche|fechar|encerre|encerrar|cierra|cerrar)\b")


def _normalized(text: str) -> str:
    return " ".join(fold(text).strip(" ,.?!;:").split())


def reported_failure(text: str) -> bool:
    # The CLI's successful process exit alone does not certify the user's task.
    return bool(re.search(
        r"\b(?:nao consegui|nao foi possivel|nao pude|could not|couldn't|unable to|"
        r"no pude|no fue posible|no logre|did not complete|nao conclu[iu])\b",
        fold(text),
    ))


def classify(text: str) -> tuple[Intent, str]:
    normalized = _normalized(text)
    for values, intent in ((_ACK, Intent.ACK), (_HOLD, Intent.HOLD), (_RETURN, Intent.RETURN), (_CLEAR, Intent.CLEAR), (_RESUME, Intent.RESUME)):
        if normalized in values:
            return intent, text
    for pattern, intent in ((_DETOUR, Intent.DETOUR), (_REPLACE, Intent.REPLACE)):
        # Accent folding preserves Latin character offsets. Retain the supplied text.
        match = pattern.match(fold(text).strip())
        if match:
            return intent, text.strip()[match.start(1):].strip()
    return Intent.UPDATE, text


@dataclass(frozen=True)
class Goal:
    text: str
    updates: tuple[str, ...] = ()
    continued: bool = False

    def repeats(self, text: str) -> bool:
        return any(_normalized(text) == _normalized(previous) for previous in (self.text, *self.updates))

    def update(self, text: str) -> Goal:
        return Goal(self.text, (*self.updates[-5:], text), True)

    def resume(self) -> Goal:
        return Goal(self.text, self.updates, True)

    @property
    def requires_explicit_resume(self) -> bool:
        return any(_SENSITIVE.search(fold(value)) for value in (self.text, *self.updates))

    def prompt(self) -> str:
        if not self.continued:
            return self.text
        lines = [
            "Retomada da tarefa em andamento. Observe novamente o aplicativo relevante antes de agir. "
            "Verifique o que já foi realizado pelo agente ou usuário (inclusive ações cujo resultado é incerto). "
            "Faça apenas o que falta, sem repetir ações entregues e sem presumir sucesso. "
            "Se não puder verificar o estado, pergunte ao usuário antes de agir.",
            f"Objetivo original do usuário: {self.text}",
        ]
        lines.extend(f"Atualização do usuário: {update}" for update in self.updates)
        return "\n".join(lines)


class TaskAgenda:
    """Serialize a handoff through the terminal event of the old runner.

    A cancellation requested by an agenda transition is distinct from stopping
    execution. Failures and outside intervention invalidate queued transitions.
    """

    def __init__(self, *, max_pending: int = 4):
        self.active: Goal | None = None
        self.pending: list[Goal] = []
        self.max_pending = max(1, max_pending)
        self.switching = False
        self._next: Goal | None = None
        self._suspended: Goal | None = None

    def start(self, goal: Goal) -> None:
        self.active = goal

    def clear_pending(self) -> None:
        self.pending.clear()
        self._suspended = None

    def stop(self) -> None:
        self.clear_pending()
        self.active = None
        self._next = None
        self.switching = False

    def switch(self, intent: Intent, body: str) -> None:
        if self.active is None or self.switching:
            raise RuntimeError("No active task available for handoff.")
        if intent not in (Intent.DETOUR, Intent.RETURN, Intent.REPLACE, Intent.UPDATE):
            raise ValueError("Only a task transition can switch goals.")
        self.switching = True
        if intent == Intent.DETOUR:
            self._suspended = self.active
            self._next = Goal(body)
        elif intent == Intent.RETURN:
            self._next = None
        elif intent == Intent.REPLACE:
            self.clear_pending()
            self._next = Goal(body)
        else:
            self._next = self.active.update(body)

    def _pop(self, *, explicit: bool = False) -> Goal | None:
        if not self.pending or (not explicit and self.pending[-1].requires_explicit_resume):
            return None
        return self.pending.pop().resume()

    def finish(self, outcome: str) -> Goal | None:
        finished = self.active
        self.active = None
        switching, next_goal, suspended = self.switching, self._next, self._suspended
        self.switching = False
        self._next = self._suspended = None
        if outcome not in ("done", "cancelled") or (outcome == "cancelled" and not switching):
            # Keep older explicitly paused requests available for a manual return.
            # The active goal and the queued switch are never restarted after failure.
            return None
        if switching:
            if suspended is not None and outcome == "cancelled":
                self.pending.append(suspended)
                del self.pending[:-self.max_pending]
            return next_goal or self._pop(explicit=True)
        if finished is not None and _CLOSE.search(fold(finished.text)):
            # The detour may have closed the original target. Require a new instruction.
            return None
        return self._pop()

    def resume_pending(self) -> Goal | None:
        return self._pop(explicit=True)
