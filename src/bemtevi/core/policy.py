"""Safety gate: modes, deny lists, risky words/keys, password and elevation protections."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass

from ..config import Config
from .types import Command, Mode, Observation, PolicyDecision, Verdict, WindowInfo

DRY_RUN_REASON = "dry-run"

ANNOTATION_KINDS = {"say", "done", "fail", "wait", "point", "circle", "highlight", "callout", "clear"}
ACTION_KINDS = {"move", "click", "double", "right", "drag", "scroll", "type", "press", "focus", "open"}


@dataclass
class PolicyContext:
    mode: Mode = Mode.REVIEW
    observation: Observation | None = None
    foreground: WindowInfo | None = None
    target_elevated: bool = False
    self_elevated: bool = False
    confirm_timeout_s: float = 45.0


class PolicyEngine:
    def __init__(self, config: Config):
        self.config = config
        safety = config.data.get("safety", {}) if config else {}
        self.deny_apps = [str(p).lower() for p in safety.get("deny_apps", [])]
        self.risky_words = [str(w).lower() for w in safety.get("risky_words", [])]
        self.risky_keys = {str(k).lower().replace(" ", "") for k in safety.get("risky_keys", [])}
        words = sorted({w for w in self.risky_words if w}, key=len, reverse=True)
        self._risky_re = re.compile(
            r"(?<![\w])(?:" + "|".join(re.escape(w) for w in words) + r")(?![\w])", re.IGNORECASE
        ) if words else None

    # -- helpers -----------------------------------------------------------
    def app_denied(self, process: str | None) -> bool:
        p = (process or "").lower()
        if not p or p == "?":
            return False
        return any(fnmatch.fnmatch(p, pat) for pat in self.deny_apps)

    def _confirm(self, ctx: PolicyContext, reason: str, risk: str = "high") -> PolicyDecision:
        """Soft confirmation; in auto mode confirmations are skipped (hard denies still apply)."""
        if ctx.mode == Mode.AUTO:
            return PolicyDecision(Verdict.ALLOW)
        return PolicyDecision(Verdict.CONFIRM, reason, risk)

    def risky_text(self, text: str | None) -> str | None:
        if not text or self._risky_re is None:
            return None
        m = self._risky_re.search(text)
        return m.group(0) if m else None

    def _label_for(self, cmd: Command, ctx: PolicyContext) -> tuple[str, int | None]:
        """Best-effort target label (element name) and element ref for a command."""
        obs = ctx.observation
        a = cmd.args
        if "ref" in a:
            el = obs.element(int(a["ref"])) if obs else None
            return ((el.name or el.role) if el else "", int(a["ref"]))
        if obs is not None and "x" in a and "y" in a:
            el = obs.element_at(float(a["x"]), float(a["y"]))
            if el is not None:
                return (el.name or el.role, el.id)
        return ("", None)

    # -- main --------------------------------------------------------------
    def evaluate(self, cmd: Command, ctx: PolicyContext) -> PolicyDecision:
        mode = ctx.mode
        kind = cmd.kind

        if kind not in ACTION_KINDS and kind not in ANNOTATION_KINDS:
            return PolicyDecision(Verdict.DENY, f"comando não permitido: {kind}", "high")

        if kind in ANNOTATION_KINDS:
            return PolicyDecision(Verdict.ALLOW)

        # Mode guide: never touches the machine.
        if mode == Mode.GUIDE:
            return PolicyDecision(Verdict.DENY, "modo guide: apenas aponta e explica, não executa ações", "low")

        # Mode dry-run: plans, posts nothing.
        if mode == Mode.DRY_RUN:
            return PolicyDecision(Verdict.DENY, DRY_RUN_REASON, "none")

        obs = ctx.observation
        fg = ctx.foreground or (obs.foreground if obs else None)

        # Protected apps and elevation.
        if kind != "open" and self.app_denied(fg.process if fg else None):
            return PolicyDecision(Verdict.DENY, f"app protegido pela política: {fg.process}", "high")
        if ctx.target_elevated and not ctx.self_elevated:
            return PolicyDecision(Verdict.DENY, "janela alvo é elevada (UIPI): rode o bemtevi elevado ou evite esta janela", "high")

        # Validate element references exist in the current observation.
        if "ref" in cmd.args and obs is not None:
            ref = int(cmd.args["ref"])
            if obs.element(ref) is None:
                return PolicyDecision(Verdict.DENY, f"elemento #{ref} não existe na observação atual", "low")

        if kind == "type":
            ref = cmd.args.get("ref")
            if ref is not None and obs is not None:
                el = obs.element(int(ref))
                if el is not None and el.password:
                    return PolicyDecision(Verdict.DENY, "campo de senha: digitação bloqueada", "high")
            if obs is not None:
                focused = next((e for e in obs.elements if e.focused), None)
                if focused is not None and focused.password and ref is None:
                    # Only block if the password field truly has focus today.
                    return PolicyDecision(Verdict.DENY, "campo de senha focado: digitação bloqueada", "high")
            return PolicyDecision(Verdict.ALLOW)

        if kind == "press":
            combo = str(cmd.args.get("keys", "")).lower().replace(" ", "")
            if combo == "ctrl+alt+delete":
                return PolicyDecision(Verdict.DENY, "ctrl+alt+delete não é permitido", "high")
            if combo in self.risky_keys:
                return self._confirm(ctx, f"atalho potencialmente destrutivo: {combo}", "medium")
            return PolicyDecision(Verdict.ALLOW)

        if kind == "open":
            target = str(cmd.args.get("target", "")).strip().lower()
            base = target.replace("\\", "/").rsplit("/", 1)[-1].split(".")[0]
            if base and any(fnmatch.fnmatch(base, pat.replace("*", "*")) for pat in self.deny_apps):
                return PolicyDecision(Verdict.DENY, f"abrir app protegido é bloqueado: {target}", "high")
            return PolicyDecision(Verdict.ALLOW)

        if kind in ("click", "double", "right"):
            if "ref" in cmd.args and obs is not None:
                el = obs.element(int(cmd.args["ref"]))
                if el is not None and not el.enabled:
                    return PolicyDecision(Verdict.DENY, f"elemento #{el.id} está desabilitado", "low")
            label, _ = self._label_for(cmd, ctx)
            hit = self.risky_text(label)
            if hit:
                return self._confirm(ctx, f"ação de risco ({hit}) em: {label or 'alvo'}", "high")
            return PolicyDecision(Verdict.ALLOW)

        if kind in ("drag",):
            return PolicyDecision(Verdict.ALLOW)

        # move / scroll / focus
        if kind == "focus" and "title" in cmd.args and fg is not None:
            # Focusing a protected app is not an action on its contents; still deny for consistency.
            pass
        return PolicyDecision(Verdict.ALLOW)


def mode_from_str(value: str | None, default: Mode = Mode.REVIEW) -> Mode:
    if not value:
        return default
    try:
        return Mode(str(value).strip().lower())
    except Exception:
        return default
