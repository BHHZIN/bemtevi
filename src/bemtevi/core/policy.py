"""Safety gate: modes, deny lists, risky words/keys, password/elevation, secrets and destructive text."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass

from ..config import Config
from .types import Command, Mode, Observation, PolicyDecision, Verdict, WindowInfo

DRY_RUN_REASON = "dry-run"

ANNOTATION_KINDS = {"say", "done", "fail", "wait", "point", "circle", "highlight", "callout", "clear"}
ACTION_KINDS = {"move", "click", "double", "right", "drag", "scroll", "type", "press", "focus", "open"}

SEND_BY_KEY_COMBOS = {"enter", "ctrl+enter", "ctrl+shift+enter", "alt+s"}
DANGEROUS_EXTENSIONS = (
    ".exe", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
    ".msi", ".msp", ".scr", ".hta", ".com", ".pif", ".reg", ".lnk", ".cpl", ".jar",
)
DRAG_DESTROY_WORDS = (
    "lixeira", "recycle", "trash", "excluir", "delete", "apagar", "remover", "erase", "deletar",
)
_SHELL_META = re.compile(r"[&|;<>^`]")


def _excerpt(text: str, limit: int = 90) -> str:
    flat = " ".join(str(text or "").replace("\r", " ").replace("\n", " ").split())
    return flat[:limit] + ("…" if len(flat) > limit else "")


@dataclass
class PolicyContext:
    mode: Mode = Mode.REVIEW
    observation: Observation | None = None
    foreground: WindowInfo | None = None
    target_elevated: bool = False
    self_elevated: bool = False
    confirm_timeout_s: float = 45.0
    typed_recent: str = ""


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
        self.open_deny = {str(p).lower() for p in safety.get("open_deny", [])}
        self.terminal_apps = {str(p).lower() for p in safety.get("terminal_apps", [])}
        self.send_text_min_chars = int(safety.get("send_text_min_chars", 25) or 25)
        self._secret_res = self._compile(safety.get("secret_patterns", []))
        self._shell_res = self._compile(safety.get("shell_patterns", []))

    @staticmethod
    def _compile(patterns: object) -> list[tuple[str, re.Pattern[str]]]:
        out: list[tuple[str, re.Pattern[str]]] = []
        for raw in patterns or []:
            try:
                out.append((str(raw), re.compile(str(raw), re.IGNORECASE)))
            except re.error:
                continue
        return out

    # -- helpers -----------------------------------------------------------
    def app_denied(self, process: str | None) -> bool:
        p = (process or "").lower()
        if not p or p == "?":
            return False
        return any(fnmatch.fnmatch(p, pat) for pat in self.deny_apps)

    def _confirm(self, ctx: PolicyContext, reason: str, risk: str = "high", excerpt: str = "") -> PolicyDecision:
        """Soft confirmation; in auto mode confirmations are skipped (hard denies still apply)."""
        if ctx.mode == Mode.AUTO:
            return PolicyDecision(Verdict.ALLOW)
        return PolicyDecision(Verdict.CONFIRM, reason, risk, excerpt=excerpt)

    def risky_text(self, text: str | None) -> str | None:
        if not text or self._risky_re is None:
            return None
        m = self._risky_re.search(text)
        return m.group(0) if m else None

    def find_secret(self, text: str) -> str | None:
        """Return the pattern that matched a credential shape (never the secret itself)."""
        for pat, rx in self._secret_res:
            if rx.search(text or ""):
                return pat
        return None

    def find_shell_text(self, text: str) -> str | None:
        for pat, rx in self._shell_res:
            if rx.search(text or ""):
                return pat
        return None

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

    def _open_decision(self, target: str, ctx: PolicyContext) -> PolicyDecision:
        low = target.strip().lower()
        first = (low.split()[0] if low.split() else low).strip('"').strip("'")
        base = first.replace("\\", "/").rsplit("/", 1)[-1]
        stem = base.split(".")[0]
        if base and any(fnmatch.fnmatch(base, pat) or fnmatch.fnmatch(stem, pat) for pat in self.deny_apps):
            return PolicyDecision(Verdict.DENY, f"abrir app protegido é bloqueado: {target}", "high")
        if low.startswith(("javascript:", "data:", "vbscript:")):
            return PolicyDecision(Verdict.DENY, f"esquema perigoso bloqueado em open: {low.split(':', 1)[0]}:", "high")
        is_url = low.startswith(("http://", "https://", "www."))
        if first in self.open_deny or base in self.open_deny or stem in self.open_deny:
            return PolicyDecision(Verdict.DENY, f"abrir shell/ferramenta de sistema é bloqueado: {target}", "high")
        if not is_url and not low.startswith(("mailto:", "tel:", "sms:")) and _SHELL_META.search(low):
            return PolicyDecision(Verdict.DENY, "caracteres de shell no alvo de open são bloqueados", "high")
        if low.startswith(("mailto:", "tel:", "sms:")) or low.startswith("file:"):
            return self._confirm(ctx, f"abrir link externo/local: {low.split(':', 1)[0]}:…", "medium")
        if any(base.endswith(ext) or low.endswith(ext) for ext in DANGEROUS_EXTENSIONS):
            return self._confirm(ctx, f"abrir arquivo executável/script: {base}", "high")
        return PolicyDecision(Verdict.ALLOW)

    def _typed_decision(self, text: str, ctx: PolicyContext) -> PolicyDecision:
        sec = self.find_secret(text)
        if sec:
            return PolicyDecision(Verdict.DENY, "segredo detectado no texto digitado (padrão de chave/token); digitação bloqueada", "high")
        shell = self.find_shell_text(text)
        if shell:
            return PolicyDecision(Verdict.DENY, "texto de shell destrutivo bloqueado (comando destrutivo detectado)", "high")
        if "\n" in text or "\r" in text:
            return self._confirm(
                ctx, "texto digitado contém quebra de linha (pode enviar mensagem/formulário)", "medium",
                excerpt="texto: " + _excerpt(text),
            )
        return PolicyDecision(Verdict.ALLOW)

    # -- main --------------------------------------------------------------
    def evaluate(self, cmd: Command, ctx: PolicyContext) -> PolicyDecision:
        mode = ctx.mode
        kind = cmd.kind

        if kind not in ACTION_KINDS and kind not in ANNOTATION_KINDS:
            return PolicyDecision(Verdict.DENY, f"comando não permitido: {kind}", "high")

        if kind in ANNOTATION_KINDS:
            return PolicyDecision(Verdict.ALLOW)

        if mode == Mode.GUIDE:
            return PolicyDecision(Verdict.DENY, "modo guide: apenas aponta e explica, não executa ações", "low")

        if mode == Mode.DRY_RUN:
            return PolicyDecision(Verdict.DENY, DRY_RUN_REASON, "none")

        obs = ctx.observation
        fg = ctx.foreground or (obs.foreground if obs else None)

        # Protected apps and elevation.
        if kind != "open" and self.app_denied(fg.process if fg else None):
            return PolicyDecision(Verdict.DENY, f"app protegido pela política: {fg.process}", "high")
        if ctx.target_elevated and not ctx.self_elevated:
            return PolicyDecision(
                Verdict.DENY, "janela alvo é elevada (UIPI): rode o bemtevi elevado ou evite esta janela", "high"
            )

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
                    return PolicyDecision(Verdict.DENY, "campo de senha focado: digitação bloqueada", "high")
            return self._typed_decision(str(cmd.args.get("text", "")), ctx)

        if kind == "press":
            combo = str(cmd.args.get("keys", "")).lower().replace(" ", "")
            if combo == "ctrl+alt+delete":
                return PolicyDecision(Verdict.DENY, "ctrl+alt+delete não é permitido", "high")
            if combo in SEND_BY_KEY_COMBOS:
                typed = (ctx.typed_recent or "").strip()
                if len(typed) >= self.send_text_min_chars:
                    return self._confirm(
                        ctx, f"enviar? {combo} após digitar {len(typed)} caracteres", "high",
                        excerpt="texto: " + _excerpt(typed),
                    )
            if combo == "delete":
                proc = (fg.process if fg else "").lower()
                if proc.startswith("explorer"):
                    return self._confirm(ctx, "apagar item no Explorador de Arquivos (Delete)", "high")
            if combo in self.risky_keys:
                return self._confirm(ctx, f"atalho potencialmente destrutivo: {combo}", "medium")
            return PolicyDecision(Verdict.ALLOW)

        if kind == "open":
            return self._open_decision(str(cmd.args.get("target", "")), ctx)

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

        if kind == "drag":
            if obs is not None:
                try:
                    a = cmd.args
                    start_el = obs.element_at(float(a.get("x1", 0)), float(a.get("y1", 0)))
                    end_el = obs.element_at(float(a.get("x2", 0)), float(a.get("y2", 0)))
                    end_name = ((end_el.name or "") if end_el is not None else "")
                    start_name = ((start_el.name or "") if start_el is not None else "")
                    low_end = end_name.lower()
                    low_start = start_name.lower()
                    src_hit = self.risky_text(start_name)
                    end_hit = self.risky_text(end_name)
                    _ = low_start
                    if end_hit is not None:
                        return self._confirm(
                            ctx, f"ação de risco: arrastar para {end_name} (contém '{end_hit}')", "high",
                            excerpt=f"origem: {_excerpt(start_name, 40)}",
                        )
                    danger = next((w for w in DRAG_DESTROY_WORDS if w in low_end), None)
                    if danger is not None:
                        return self._confirm(
                            ctx, f"arrastar para destino destrutivo ({danger}): {end_name or 'alvo'}", "high",
                            excerpt=f"origem: {_excerpt(start_name, 40)}",
                        )
                    src_danger = next((w for w in DRAG_DESTROY_WORDS if w in low_start), None)
                    if src_hit is not None or src_danger is not None:
                        return self._confirm(
                            ctx, f"arrastar item de risco ({src_hit or src_danger}): {start_name}", "high"
                        )
                except Exception:
                    pass
            return PolicyDecision(Verdict.ALLOW)

        # move / scroll / focus
        return PolicyDecision(Verdict.ALLOW)


def mode_from_str(value: str | None, default: Mode = Mode.REVIEW) -> Mode:
    if not value:
        return default
    try:
        return Mode(str(value).strip().lower())
    except Exception:
        return default
