"""Safety gate: modes, deny lists, risky words/keys, password/elevation, secrets and destructive text."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass

from ..config import Config
from ..ui import tr3 as T
from .curves import cubic_path, path_crosses_rect
from .send_guard import SEND_KEYS, identify_send
from .types import Command, Mode, Observation, PolicyDecision, Verdict, WindowInfo

DRY_RUN_REASON = "dry-run"

ANNOTATION_KINDS = {"say", "done", "fail", "wait", "point", "circle", "highlight", "callout", "clear"}
ACTION_KINDS = {"move", "click", "double", "right", "drag", "scroll", "type", "press", "focus", "open"}

SEND_BY_KEY_COMBOS = SEND_KEYS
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
            return PolicyDecision(Verdict.DENY, T(f"abrir app protegido é bloqueado: {target}", f"opening a protected app is blocked: {target}", f"abrir una app protegida está bloqueado: {target}"), "high")
        if low.startswith(("javascript:", "data:", "vbscript:")):
            return PolicyDecision(Verdict.DENY, T(f"esquema perigoso bloqueado em open: {low.split(':', 1)[0]}:", f"dangerous scheme blocked in open: {low.split(':', 1)[0]}:", f"esquema peligroso bloqueado en open: {low.split(':', 1)[0]}:"), "high")
        is_url = low.startswith(("http://", "https://", "www."))
        if first in self.open_deny or base in self.open_deny or stem in self.open_deny:
            return PolicyDecision(Verdict.DENY, T(f"abrir shell/ferramenta de sistema é bloqueado: {target}", f"opening a shell/system tool is blocked: {target}", f"abrir shell/herramienta del sistema está bloqueado: {target}"), "high")
        if not is_url and not low.startswith(("mailto:", "tel:", "sms:")) and _SHELL_META.search(low):
            return PolicyDecision(Verdict.DENY, T("caracteres de shell no alvo de open são bloqueados", "shell characters in the open target are blocked", "los caracteres de shell en el objetivo de open están bloqueados"), "high")
        if low.startswith(("mailto:", "tel:", "sms:")) or low.startswith("file:"):
            return self._confirm(ctx, T(f"abrir link externo/local: {low.split(':', 1)[0]}:…", f"open external/local link: {low.split(':', 1)[0]}:…", f"abrir enlace externo/local: {low.split(':', 1)[0]}:…"), "medium")
        if any(base.endswith(ext) or low.endswith(ext) for ext in DANGEROUS_EXTENSIONS):
            return self._confirm(ctx, T(f"abrir arquivo executável/script: {base}", f"open executable/script file: {base}", f"abrir archivo ejecutable/script: {base}"), "high")
        return PolicyDecision(Verdict.ALLOW)

    def _typed_decision(self, text: str, ctx: PolicyContext) -> PolicyDecision:
        sec = self.find_secret(text)
        if sec:
            return PolicyDecision(Verdict.DENY, T("segredo detectado no texto digitado (padrão de chave/token); digitação bloqueada", "secret detected in the typed text (key/token pattern); typing blocked", "secreto detectado en el texto escrito (patrón de clave/token); escritura bloqueada"), "high")
        shell = self.find_shell_text(text)
        if shell:
            return PolicyDecision(Verdict.DENY, T("texto de shell destrutivo bloqueado (comando destrutivo detectado)", "destructive shell text blocked (destructive command detected)", "texto de shell destructivo bloqueado (comando destructivo detectado)"), "high")
        if "\n" in text or "\r" in text:
            return self._confirm(
                ctx, T("texto digitado contém quebra de linha (pode enviar mensagem/formulário)", "typed text contains a line break (may send a message/form)", "el texto escrito contiene un salto de línea (puede enviar mensaje/formulario)"), "medium",
                excerpt=T("texto: ", "text: ", "texto: ") + _excerpt(text),
            )
        return PolicyDecision(Verdict.ALLOW)

    # -- main --------------------------------------------------------------
    def scene_creation(self, ctx: PolicyContext, *, authorized: bool) -> PolicyDecision:
        """Local opt-in applies only to additive primitives in a new disposable Blender project."""
        fg = ctx.observation.foreground if ctx.observation else None
        if (authorized is not True or ctx.mode not in (Mode.AUTO, Mode.REVIEW)
                or not fg or not ctx.observation.pinned or ctx.target_elevated
                or fg.process.casefold() != "blender.exe" or self.app_denied(fg.process)):
            return PolicyDecision(Verdict.DENY, "A new authorized, non-elevated Blender scene is required.", "high")
        return PolicyDecision(Verdict.ALLOW)

    def evaluate(self, cmd: Command, ctx: PolicyContext) -> PolicyDecision:
        mode = ctx.mode
        kind = cmd.kind

        if kind not in ACTION_KINDS and kind not in ANNOTATION_KINDS:
            return PolicyDecision(Verdict.DENY, T(f"comando não permitido: {kind}", f"command not allowed: {kind}", f"comando no permitido: {kind}"), "high")

        if kind in ANNOTATION_KINDS:
            return PolicyDecision(Verdict.ALLOW)

        if mode == Mode.GUIDE:
            return PolicyDecision(Verdict.DENY, T("modo guide: apenas aponta e explica, não executa ações", "guide mode: only points and explains, never acts", "modo guide: solo señala y explica, no ejecuta acciones"), "low")

        if mode == Mode.DRY_RUN:
            return PolicyDecision(Verdict.DENY, DRY_RUN_REASON, "none")

        obs = ctx.observation
        fg = ctx.foreground or (obs.foreground if obs else None)

        # Protected apps and elevation.
        if kind != "open" and self.app_denied(fg.process if fg else None):
            return PolicyDecision(Verdict.DENY, T(f"app protegido pela política: {fg.process}", f"app protected by policy: {fg.process}", f"app protegida por la política: {fg.process}"), "high")
        if ctx.target_elevated and not ctx.self_elevated:
            return PolicyDecision(
                Verdict.DENY, T("janela alvo é elevada (UIPI): rode o bemtevi elevado ou evite esta janela", "target window is elevated (UIPI): run bemtevi elevated or avoid this window", "la ventana objetivo es elevada (UIPI): ejecuta bemtevi elevado o evita esta ventana"), "high"
            )

        # Validate element references exist in the current observation.
        if "ref" in cmd.args and obs is not None:
            ref = int(cmd.args["ref"])
            if obs.element(ref) is None:
                return PolicyDecision(Verdict.DENY, T(f"elemento #{ref} não existe na observação atual", f"element #{ref} is not in the current observation", f"el elemento #{ref} no existe en la observación actual"), "low")

        send = identify_send(cmd, obs)
        if send is not None and (kind == "double" or int(cmd.args.get("count", 1)) != 1):
            return PolicyDecision(Verdict.DENY, T("envio múltiplo bloqueado", "multiple send blocked", "envío múltiple bloqueado"), "high")

        if kind == "type":
            ref = cmd.args.get("ref")
            if ref is not None and obs is not None:
                el = obs.element(int(ref))
                if el is not None and el.password:
                    return PolicyDecision(Verdict.DENY, T("campo de senha: digitação bloqueada", "password field: typing blocked", "campo de contraseña: escritura bloqueada"), "high")
            if obs is not None:
                focused = next((e for e in obs.elements if e.focused), None)
                if focused is not None and focused.password and ref is None:
                    return PolicyDecision(Verdict.DENY, T("campo de senha focado: digitação bloqueada", "focused password field: typing blocked", "campo de contraseña enfocado: escritura bloqueada"), "high")
            if send is not None and send.control and str(send.control[0]).casefold() in {"buttoncontrol", "button", "menuitemcontrol", "splitbuttoncontrol", "hyperlinkcontrol"}:
                return PolicyDecision(Verdict.DENY, T("digitação em botão de envio bloqueada", "typing into a send button blocked", "escritura en botón de envío bloqueada"), "high")
            decision = self._typed_decision(str(cmd.args.get("text", "")), ctx)
            if decision.verdict != Verdict.DENY and send is not None:
                return PolicyDecision(Verdict.CONFIRM, T("digitação pode enviar mensagem", "typing may send a message", "escribir puede enviar un mensaje"), "high")
            return decision

        if kind == "press":
            combo = str(cmd.args.get("keys", "")).lower().replace(" ", "")
            if combo == "ctrl+alt+delete":
                return PolicyDecision(Verdict.DENY, T("ctrl+alt+delete não é permitido", "ctrl+alt+delete is not allowed", "ctrl+alt+delete no está permitido"), "high")
            if send is not None:
                return PolicyDecision(Verdict.CONFIRM, T("Enviar mensagem?", "Send message?", "¿Enviar mensaje?"), "high")
            if combo in SEND_BY_KEY_COMBOS:
                typed = (ctx.typed_recent or "").strip()
                if len(typed) >= self.send_text_min_chars:
                    return self._confirm(
                        ctx, T(f"enviar? {combo} após digitar {len(typed)} caracteres", f"send? {combo} after typing {len(typed)} characters", f"¿enviar? {combo} tras escribir {len(typed)} caracteres"), "high",
                        excerpt=T("texto: ", "text: ", "texto: ") + _excerpt(typed),
                    )
            if combo == "delete":
                proc = (fg.process if fg else "").lower()
                if proc.startswith("explorer"):
                    return self._confirm(ctx, T("apagar item no Explorador de Arquivos (Delete)", "delete item in File Explorer (Delete)", "borrar elemento en el Explorador de Archivos (Delete)"), "high")
            if combo in self.risky_keys:
                return self._confirm(ctx, T(f"atalho potencialmente destrutivo: {combo}", f"potentially destructive shortcut: {combo}", f"atajo potencialmente destructivo: {combo}"), "medium")
            return PolicyDecision(Verdict.ALLOW)

        if kind == "open":
            return self._open_decision(str(cmd.args.get("target", "")), ctx)

        if kind in ("click", "double", "right"):
            if "ref" in cmd.args and obs is not None:
                el = obs.element(int(cmd.args["ref"]))
                if el is not None and not el.enabled:
                    return PolicyDecision(Verdict.DENY, T(f"elemento #{el.id} está desabilitado", f"element #{el.id} is disabled", f"el elemento #{el.id} está deshabilitado"), "low")
            if send is not None and send.explicit_destination:
                return PolicyDecision(Verdict.CONFIRM, T("Enviar mensagem?", "Send message?", "¿Enviar mensaje?"), "high")
            label, _ = self._label_for(cmd, ctx)
            if send is not None:
                return self._confirm(ctx, T("Enviar mensagem?", "Send message?", "¿Enviar mensaje?"), "high")
            hit = self.risky_text(label)
            if hit:
                return self._confirm(ctx, T(f"ação de risco ({hit}) em: {label or 'alvo'}", f"risky action ({hit}) on: {label or 'target'}", f"acción de riesgo ({hit}) en: {label or 'objetivo'}"), "high")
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
                            ctx, T(f"ação de risco: arrastar para {end_name} (contém '{end_hit}')", f"risky action: drag to {end_name} (contains '{end_hit}')", f"acción de riesgo: arrastrar a {end_name} (contiene '{end_hit}')"), "high",
                            excerpt=T(f"origem: {_excerpt(start_name, 40)}", f"source: {_excerpt(start_name, 40)}", f"origen: {_excerpt(start_name, 40)}"),
                        )
                    danger = next((w for w in DRAG_DESTROY_WORDS if w in low_end), None)
                    if danger is not None:
                        return self._confirm(
                            ctx, T(f"arrastar para destino destrutivo ({danger}): {end_name or 'alvo'}", f"drag to destructive destination ({danger}): {end_name or 'target'}", f"arrastrar a destino destructivo ({danger}): {end_name or 'objetivo'}"), "high",
                            excerpt=f"origem: {_excerpt(start_name, 40)}",
                        )
                    src_danger = next((w for w in DRAG_DESTROY_WORDS if w in low_start), None)
                    if src_hit is not None or src_danger is not None:
                        return self._confirm(
                            ctx, T(f"arrastar item de risco ({src_hit or src_danger}): {start_name}", f"drag risky item ({src_hit or src_danger}): {start_name}", f"arrastrar elemento de riesgo ({src_hit or src_danger}): {start_name}"), "high"
                        )
                    if "via" in a:
                        # An interrupted continuous path may release the held
                        # button before the final endpoint. Check risky drop
                        # targets along the path as well as its endpoints.
                        candidates = [el for el in obs.elements if el.enabled and el.area
                                      and el.role != "WindowControl" and (
                                          self.risky_text(el.name) or any(w in el.name.lower() for w in DRAG_DESTROY_WORDS)
                                      )]
                        if candidates and ctx.mode != Mode.AUTO:
                            start = obs.map_to_screen(a["x1"], a["y1"])
                            if "curve" in a:
                                path = cubic_path(start, [obs.map_to_screen(x, y) for x, y in a["curve"]])
                            else:
                                path = [start, *(obs.map_to_screen(x, y) for x, y in a["via"]),
                                        obs.map_to_screen(a["x2"], a["y2"])]
                            for el in candidates:
                                l, t, r, b = el.rect
                                if path_crosses_rect(path, (l - 1, t - 1, r + 1, b + 1)):
                                    return self._confirm(ctx, T(
                                        f"trajetória cruza alvo de risco: {el.name}",
                                        f"path crosses risky target: {el.name}",
                                        f"trayectoria cruza objetivo de riesgo: {el.name}",
                                    ), "high")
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
