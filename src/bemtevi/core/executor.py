"""Executor: single path from a parsed Command to the desktop (policy → confirm → dispatch)."""

from __future__ import annotations

import time
import unicodedata
from typing import Any

from ..config import Config
from .desktop import BaseDesktop
from .hooks import NullMonitor
from .overlay import BaseHUD, NullHUD
from .policy import DRY_RUN_REASON, PolicyContext, PolicyEngine
from .types import ActionResult, Command, Mode, Observation, PolicyDecision, Verdict, format_command


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c)).lower()


def human_command(cmd: Command, obs: Observation | None = None) -> str:
    """Short human sentence for confirmation prompts."""
    a = cmd.args

    def target() -> str:
        if "ref" in a and obs is not None:
            el = obs.element(int(a["ref"]))
            if el is not None and el.name:
                return f'"{el.name}"'
        return ""

    if cmd.kind in ("click", "double", "right"):
        verb = {"click": "Clicar", "double": "Clicar duas vezes", "right": "Clicar com botão direito"}[cmd.kind]
        t = target()
        return f"{verb} em {t}" if t else f"{verb} em ({a.get('x')},{a.get('y')})"
    if cmd.kind == "press":
        return f"Apertar {a.get('keys')}"
    if cmd.kind == "type":
        txt = str(a.get("text", ""))
        if len(txt) > 40:
            txt = txt[:37] + "…"
        t = target()
        return f'Digitar "{txt}" em {t}' if t else f'Digitar "{txt}"'
    return format_command(cmd)


def progress_text(cmd: Command, obs: Observation | None = None) -> str:
    """Short human progress phrase for the HUD ('digitando "olá" em "Editor de texto"')."""
    a = cmd.args
    k = cmd.kind

    def tgt() -> str:
        if "ref" in a and obs is not None:
            el = obs.element(int(a["ref"]))
            if el is not None and el.name:
                return f'"{el.name[:34]}"'
        return ""

    if k == "click":
        t = tgt()
        return f"clicando em {t}" if t else f"clicando em ({a.get('x')},{a.get('y')})"
    if k == "double":
        t = tgt()
        return f"clicando 2x em {t}" if t else "clicando duas vezes"
    if k == "right":
        t = tgt()
        return f"clique direito em {t}" if t else "clique direito"
    if k == "type":
        txt = str(a.get("text", ""))
        short = (txt[:24] + "…") if len(txt) > 24 else txt
        t = tgt()
        return f'digitando "{short}"' + (f" em {t}" if t else "")
    if k == "press":
        return f"teclando {a.get('keys', '')}"
    if k == "open":
        return f"abrindo {str(a.get('target', ''))[:30]}"
    if k == "focus":
        return f"focando {tgt() or ('\"' + str(a.get('title', ''))[:30] + '\"')}"
    if k == "drag":
        return "arrastando"
    if k == "scroll":
        return "rolando a tela"
    if k == "wait":
        return f"aguardando {int(a.get('ms', 0))} ms"
    if k == "callout":
        return "apontando na tela"
    if k in ("point", "circle", "highlight"):
        return "destacando na tela"
    if k == "say":
        return f'falando: {str(a.get("text", ""))[:40]}'
    return k


class Executor:
    def __init__(
        self,
        desktop: BaseDesktop,
        policy: PolicyEngine,
        config: Config,
        hud: BaseHUD | None = None,
        monitor: Any | None = None,
    ):
        self.desktop = desktop
        self.policy = policy
        self.config = config
        self.hud = hud or NullHUD()
        self.monitor = monitor or NullMonitor()

    # -- helpers -------------------------------------------------------------
    def context(self, obs: Observation | None, mode: Mode) -> PolicyContext:
        fg = obs.foreground if obs is not None else self.desktop.foreground()
        return PolicyContext(
            mode=mode,
            observation=obs,
            foreground=fg,
            target_elevated=self.desktop.target_elevated(obs) if obs is not None else False,
            self_elevated=False,
            confirm_timeout_s=float(self.config.get("safety.confirm_timeout_s", 45)),
        )

    def _smooth_ms(self) -> int:
        return int(self.config.get("safety.smooth_mouse_ms", 140))

    def _resolve(self, obs: Observation, args: dict[str, Any], xk: str = "x", yk: str = "y") -> tuple[int, int]:
        if "ref" in args:
            el = obs.element(int(args["ref"]))
            if el is None:
                raise LookupError(f"elemento #{args['ref']} não existe mais")
            return el.center
        return obs.map_to_screen(float(args[xk]), float(args[yk]))

    def _abort_check(self, started: float):
        # Pause if the human touched mouse/keyboard after the action started.
        return lambda: self.monitor.physical_activity_since(started)

    # -- main ----------------------------------------------------------------
    def execute(
        self,
        cmd: Command,
        obs: Observation | None,
        mode: Mode,
        *,
        allow_confirm: bool = True,
    ) -> tuple[PolicyDecision, ActionResult]:
        t0 = time.perf_counter()
        ctx = self.context(obs, mode)
        decision = self.policy.evaluate(cmd, ctx)
        kind = cmd.kind
        a = cmd.args

        if decision.verdict == Verdict.DENY:
            if decision.reason == DRY_RUN_REASON:
                detail = f"dry-run: {human_command(cmd, obs) if kind not in ('point', 'circle', 'highlight', 'clear') else format_command(cmd)}"
                return decision, ActionResult(ok=True, kind=kind, detail=detail, simulated=True, dry_run=True, ms=0)
            return decision, ActionResult(ok=False, kind=kind, detail=decision.reason, denied=True, ms=0)

        if decision.verdict == Verdict.CONFIRM:
            if not allow_confirm:
                return decision, ActionResult(ok=False, kind=kind, detail="confirmação necessária", denied=True, ms=0)
            prompt = f"{human_command(cmd, obs)}? ({decision.reason})"
            self.hud.status("Aguardando sua confirmação… (Enter = sim, Esc = não)", "confirm")
            hooked = hasattr(self.monitor, "key_decision_handler")
            if hooked:
                self.monitor.key_decision_handler = lambda answer: self.hud.resolve_confirm(bool(answer))
            try:
                ok = self.hud.ask_confirm(prompt, timeout_s=ctx.confirm_timeout_s)
            finally:
                if hooked:
                    self.monitor.key_decision_handler = None
            if not ok:
                return decision, ActionResult(ok=False, kind=kind, detail="confirmação negada ou expirada", denied=True, ms=int((time.perf_counter() - t0) * 1000))

        # Annotation and non-action kinds.
        if kind in ("say", "done", "fail"):
            text = str(a.get("text", ""))
            if kind == "say" and text:
                self.hud.status(text, "working")
            return decision, ActionResult(ok=True, kind=kind, detail=text, ms=int((time.perf_counter() - t0) * 1000))

        if kind == "wait":
            ms = int(a.get("ms", 0))
            time.sleep(min(ms, 30000) / 1000.0)
            return decision, ActionResult(ok=True, kind=kind, detail=f"{ms}ms", ms=int((time.perf_counter() - t0) * 1000))

        if kind in ("point", "circle", "highlight", "callout"):
            item = self._annotation_item(cmd, obs)
            if item is None:
                return decision, ActionResult(ok=False, kind=kind, detail="referência inválida para anotação", ms=0)
            self.hud.annotate([item], ttl_s=14.0 if kind == "callout" else 2.6)
            return decision, ActionResult(ok=True, kind=kind, detail="anotado", ms=0)

        if kind == "clear":
            self.hud.annotate([], ttl_s=0)
            return decision, ActionResult(ok=True, kind=kind, detail="anotações limpas", ms=0)

        # Real actions (need an observation for coordinate mapping).
        if obs is None:
            return decision, ActionResult(ok=False, kind=kind, detail="sem observação atual", ms=0)

        started = time.perf_counter()
        abort = self._abort_check(started)
        ring_at: tuple[int, int] | None = None
        try:
            ok, detail = True, ""
            if kind == "move":
                sx, sy = self._resolve(obs, a)
                ok = self.desktop.move(sx, sy, self._smooth_ms(), abort)
            elif kind in ("click", "double", "right"):
                if "ref" in a:
                    el = obs.element(int(a["ref"]))
                    hwnd = obs.foreground.hwnd if obs.foreground else 0
                    if el is None or not self.desktop.validate_element(hwnd, el):
                        return decision, ActionResult(ok=False, kind=kind, detail=f"elemento #{a['ref']} mudou antes de agir", ms=0)
                sx, sy = self._resolve(obs, a)
                button = a.get("button", "right" if kind == "right" else "left")
                count = int(a.get("count", 2 if kind == "double" else 1))
                ok = self.desktop.click(sx, sy, button, count, self._smooth_ms(), abort)
                ring_at = (sx, sy)
            elif kind == "drag":
                x1, y1 = self._resolve(obs, a, "x1", "y1")
                x2, y2 = self._resolve(obs, a, "x2", "y2")
                ok = self.desktop.drag(x1, y1, x2, y2, max(320, self._smooth_ms() * 2), abort)
            elif kind == "scroll":
                sx, sy = obs.map_to_screen(float(a.get("x", 0)), float(a.get("y", 0)))
                self.desktop.scroll(sx, sy, int(a.get("dx", 0)), int(a.get("dy", 0)))
                detail = f"scroll dx={a.get('dx', 0)} dy={a.get('dy', 0)}"
            elif kind == "type":
                if "ref" in a:
                    el = obs.element(int(a["ref"]))
                    hwnd = obs.foreground.hwnd if obs.foreground else 0
                    if el is None or not self.desktop.validate_element(hwnd, el):
                        return decision, ActionResult(ok=False, kind=kind, detail=f"elemento #{a['ref']} mudou antes de agir", ms=0)
                    self.desktop.click(el.center[0], el.center[1], "left", 1, self._smooth_ms(), abort)
                    ring_at = el.center
                text = str(a.get("text", ""))
                self.desktop.type_text(text)
                detail = f"{len(text)} caracteres"
            elif kind == "press":
                self.desktop.press(str(a.get("keys", "")))
                detail = str(a.get("keys", ""))
            elif kind == "focus":
                if "ref" in a:
                    hwnd = obs.foreground.hwnd if obs.foreground else 0
                    ok = self.desktop.focus_hwnd(hwnd) if hwnd else False
                else:
                    needle = _fold(str(a.get("title", "")))
                    target = None
                    for w in self.desktop.list_windows(60):
                        if needle and needle in _fold(w.title):
                            target = w
                            break
                    if target is None:
                        ok, detail = False, f'janela não encontrada: "{a.get("title")}"'
                    else:
                        ok = self.desktop.focus_hwnd(target.hwnd)
                detail = detail or "foco"
            elif kind == "open":
                ok, detail = self.desktop.open(str(a.get("target", "")))
            else:
                ok, detail = False, f"comando não suportado: {kind}"
            if not ok and not detail:
                detail = "ação interrompida (entrada física do usuário ou alvo não respondeu)"
        except Exception as exc:
            ok, detail = False, f"erro ao executar {kind}: {exc}"
        ms = int((time.perf_counter() - t0) * 1000)
        if ok and ring_at is not None:
            try:
                self.hud.annotate([{"kind": "ring", "x": ring_at[0], "y": ring_at[1]}], ttl_s=1.4)
            except Exception:
                pass
        return decision, ActionResult(ok=bool(ok), kind=kind, detail=detail, ms=ms)

    def _annotation_item(self, cmd: Command, obs: Observation | None) -> dict[str, Any] | None:
        a = cmd.args
        if obs is None:
            return None
        kind = cmd.kind
        if kind == "callout":
            text = str(a.get("text") or a.get("label") or "")[:220]
            if "ref" in a:
                el = obs.element(int(a["ref"]))
                if el is None:
                    return None
                sx, sy = el.center
                return {"kind": "callout", "tx": sx, "ty": sy, "text": text}
            sx, sy = obs.map_to_screen(float(a["x"]), float(a["y"]))
            return {"kind": "callout", "tx": sx, "ty": sy, "text": text}
        if "ref" in a:
            el = obs.element(int(a["ref"]))
            if el is None:
                return None
            l, t, r, b = el.rect
            label = str(a.get("label") or el.name or "")[:50]
            if kind == "point":
                return {"kind": "point", "x": el.center[0], "y": el.center[1], "label": label}
            pad = 6 if kind == "circle" else 0
            return {"kind": "rect", "l": l - pad, "t": t - pad, "r": r + pad, "b": b + pad, "label": label}
        if kind == "point":
            sx, sy = obs.map_to_screen(float(a["x"]), float(a["y"]))
            return {"kind": "point", "x": sx, "y": sy, "label": str(a.get("label", ""))[:50]}
        if kind == "circle":
            sx, sy = obs.map_to_screen(float(a["x"]), float(a["y"]))
            r = int(round(int(a.get("r", 40)) * obs.scale))
            return {"kind": "rect", "l": sx - r, "t": sy - r, "r": sx + r, "b": sy + r, "label": ""}
        if kind == "highlight":
            sx, sy = obs.map_to_screen(float(a["x"]), float(a["y"]))
            ex, ey = obs.map_to_screen(float(a["x"]) + float(a["w"]), float(a["y"]) + float(a["h"]))
            return {"kind": "rect", "l": sx, "t": sy, "r": ex, "b": ey, "label": ""}
        return None
