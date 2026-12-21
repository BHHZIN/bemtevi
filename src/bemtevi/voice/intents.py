"""Shared voice intents: confirmation answers and stop words used by the popup and the overlay voice."""

from __future__ import annotations

from .continuous import fold, is_stop  # re-exported for callers

_APPROVE_EXACT = {
    "sim", "pode", "positivo", "claro", "isso", "manda", "aprovar", "aprova", "confirmar", "confirmo",
    "yes", "ok", "okay", "enter", "allow", "autorizo", "autoriza", "beleza", "fechado", "vai",
}
_DENY_EXACT = {
    "nao", "no", "negativo", "negar", "nego", "cancela", "cancelar", "recusa", "recuso", "esc",
    "escape", "deny", "rejeita", "rejeito", "para", "pare", "parar",
}


def confirm_intent(text: str) -> bool | None:
    """Classify a spoken answer to a pending confirmation: True (yes), False (no) or None (not an answer)."""
    f = fold(text).strip(" ,.!?:;-—")
    if not f:
        return None
    first = f.split()[0]
    if first in _APPROVE_EXACT:
        return True
    if first in _DENY_EXACT:
        return False
    if first.startswith(("confirm", "aprov", "autoriz", "pode")):
        return True
    if first.startswith(("cancel", "recus", "rejeit", "neg")):
        return False
    return None


_RESUME_EXACT = {
    "continuar", "continue", "continua", "retoma", "retome", "retomar", "volta", "volte", "voltar",
    "segue", "siga", "prossiga", "pode continuar", "pode seguir", "pode voltar", "resume", "go on",
    "keep going", "carry on", "continue please", "continua por favor",
}
_RESUME_PREFIXES = ("continuar", "continue", "retoma", "retome", "pode continuar", "pode seguir", "segue ", "pode voltar")


def resume_intent(text: str) -> bool:
    """True when the utterance means 'you can continue / take back control' (spoken after a takeover)."""
    f = fold(text).strip(" ,.!?:;-—")
    if not f:
        return False
    if f in _RESUME_EXACT:
        return True
    if any(f.startswith(p) for p in _RESUME_PREFIXES) and len(f.split()) <= 5:
        return True
    return False


__all__ = ["confirm_intent", "resume_intent", "fold", "is_stop"]
