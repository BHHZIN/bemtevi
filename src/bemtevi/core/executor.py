"""Executor: single path from a parsed Command to the desktop (policy → confirm → dispatch)."""

from __future__ import annotations

import math
import time
import unicodedata
from typing import Any

from ..config import Config
from ..ui import tr3 as T
from . import speed
from .act import glide_duration_ms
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
        verb = {
            "click": T("Clicar", "Click", "Hacer clic"),
            "double": T("Clicar duas vezes", "Double-click", "Hacer doble clic"),
            "right": T("Clicar com botão direito", "Right-click", "Hacer clic derecho"),
        }[cmd.kind]
        t = target()
        if t:
            return f"{verb} " + T("em ", "on ", "en ") + t
        return f"{verb} " + T("em ", "on ", "en ") + f"({a.get('x')},{a.get('y')})"
    if cmd.kind == "press":
        return T(f"Apertar {a.get('keys')}", f"Press {a.get('keys')}", f"Pulsar {a.get('keys')}")
    if cmd.kind == "type":
        txt = str(a.get("text", ""))
        if len(txt) > 40:
            txt = txt[:37] + "…"
        t = target()
        if t:
            return T(f'Digitar "{txt}" em {t}', f'Type "{txt}" in {t}', f'Escribir "{txt}" en {t}')
        return T(f'Digitar "{txt}"', f'Type "{txt}"', f'Escribir "{txt}"')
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
        if t:
            return T(f"clicando em {t}", f"clicking {t}", f"clicando en {t}")
        return T(f"clicando em ({a.get('x')},{a.get('y')})", f"clicking ({a.get('x')},{a.get('y')})", f"clicando en ({a.get('x')},{a.get('y')})")
    if k == "double":
        t = tgt()
        if t:
            return T(f"clicando 2x em {t}", f"double-clicking {t}", f"haciendo doble clic en {t}")
        return T("clicando duas vezes", "double-clicking", "haciendo doble clic")
    if k == "right":
        t = tgt()
        if t:
            return T(f"clique direito em {t}", f"right-clicking {t}", f"clic derecho en {t}")
        return T("clique direito", "right click", "clic derecho")
    if k == "type":
        txt = str(a.get("text", ""))
        short = (txt[:24] + "…") if len(txt) > 24 else txt
        t = tgt()
        return T(f'digitando "{short}"', f'typing "{short}"', f'escribiendo "{short}"') + (T(f" em {t}", f" in {t}", f" en {t}") if t else "")
    if k == "press":
        return T(f"teclando {a.get('keys', '')}", f"pressing {a.get('keys', '')}", f"pulsando {a.get('keys', '')}")
    if k == "open":
        return T(f"abrindo {str(a.get('target', ''))[:30]}", f"opening {str(a.get('target', ''))[:30]}", f"abriendo {str(a.get('target', ''))[:30]}")
    if k == "focus":
        return T("focando ", "focusing ", "enfocando ") + (tgt() or ('\"' + str(a.get('title', ''))[:30] + '\"'))
    if k == "drag":
        return T("arrastando", "dragging", "arrastrando")
    if k == "scroll":
        return T("rolando a tela", "scrolling the screen", "desplazando la pantalla")
    if k == "wait":
        return T(f"aguardando {int(a.get('ms', 0))} ms", f"waiting {int(a.get('ms', 0))} ms", f"esperando {int(a.get('ms', 0))} ms")
    if k == "callout":
        return T("apontando na tela", "pointing on screen", "señalando en pantalla")
    if k in ("point", "circle", "highlight"):
        return T("destacando na tela", "highlighting on screen", "resaltando en pantalla")
    if k == "say":
        return T("falando: ", "saying: ", "hablando: ") + str(a.get("text", ""))[:40]
    return k


class Executor:
    def __init__(
        self,
        desktop: BaseDesktop,
        policy: PolicyEngine,
        config: Config,
        hud: BaseHUD | None = None,
        monitor: Any | None = None,
        background: bool | None = None,
    ):
        self.desktop = desktop
        self.policy = policy
        self.config = config
        self.hud = hud or NullHUD()
        self.monitor = monitor or NullMonitor()
        self.background_override: bool | None = background
        self.pause_check = None  # optional callable -> True while the human holds control (takeover)
        # Consecutive typed text in the same window (for "Enter after composing sends a message" review).
        self._typed_burst = ""
        self._typed_ts = 0.0
        self._typed_hwnd: int | None = None
        self._typed_window_s = 180.0

    def _recent_typed(self, hwnd: int | None) -> str:
        if not self._typed_burst:
            return ""
        if (time.time() - self._typed_ts) > self._typed_window_s:
            self._typed_burst = ""
            return ""
        if self._typed_hwnd is not None and hwnd is not None and int(self._typed_hwnd) != int(hwnd):
            return ""
        return self._typed_burst

    def _reset_typed(self) -> None:
        self._typed_burst = ""
        self._typed_ts = 0.0
        self._typed_hwnd = None

    # -- helpers -------------------------------------------------------------
    def context(self, obs: Observation | None, mode: Mode) -> PolicyContext:
        fg = obs.foreground if obs is not None else self.desktop.foreground()
        fg_hwnd = int(fg.hwnd) if fg is not None else None
        try:
            from . import winapi

            elevated = bool(winapi.self_elevated())
        except Exception:
            elevated = False
        return PolicyContext(
            mode=mode,
            observation=obs,
            foreground=fg,
            target_elevated=self.desktop.target_elevated(obs) if obs is not None else False,
            self_elevated=elevated,
            confirm_timeout_s=float(self.config.get("safety.confirm_timeout_s", 45)),
            typed_recent=self._recent_typed(fg_hwnd),
        )

    def _smooth_ms(self) -> int:
        prof = speed.resolve(self.config)
        return max(20, int(round(int(self.config.get("safety.smooth_mouse_ms", 190)) * prof.move_pace)))

    def _move_ms_for(self, x: int, y: int, cap: int | None = None) -> int:
        """Distance-adaptive pointer glide (Skydive-fast: short hops snap, long moves stay legible)."""
        prof = speed.resolve(self.config)
        try:
            max_ms = int(cap if cap is not None else self.config.get("safety.smooth_mouse_ms", 190))
        except Exception:
            max_ms = 190
        try:
            sx, sy = self.desktop.cursor_pos()
            dist = math.hypot(float(x) - float(sx), float(y) - float(sy))
        except Exception:
            return max(70, int(round(min(max_ms, 120) * prof.move_pace)))
        base = glide_duration_ms(dist, max_ms)
        return max(25, int(round(base * prof.move_pace)))

    def _cursor_move_ms(self, x: int, y: int) -> int:
        prof = speed.resolve(self.config)
        try:
            cap = int(self.config.get("overlay.cursor_ms", 160) or 160)
        except Exception:
            cap = 160
        try:
            sx, sy = self.desktop.cursor_pos()
            dist = math.hypot(float(x) - float(sx), float(y) - float(sy))
        except Exception:
            dist = 160.0
        base = max(60, min(cap, int(round(58.0 + 0.11 * dist))))
        return max(30, int(round(base * prof.move_pace)))

    def _action_label(self, kind: str, a: dict[str, Any], el: Any = None) -> str:
        name = str(getattr(el, "name", "") or "").strip().rstrip(":")[:20]
        if kind == "click":
            return T(f"clique em {name}", f"click {name}", f"clic en {name}") if name else T("clique", "click", "clic")
        if kind == "double":
            return T(f"clique duplo em {name}", f"double-click {name}", f"doble clic en {name}") if name else T("clique duplo", "double-click", "doble clic")
        if kind == "right":
            return T(f"clique direito em {name}", f"right-click {name}", f"clic derecho en {name}") if name else T("clique direito", "right-click", "clic derecho")
        if kind == "drag":
            return T("arrastando", "dragging", "arrastrando")
        if kind == "type":
            return T("digitando", "typing", "escribiendo")
        if kind == "press":
            return T("tecla ", "key ", "tecla ") + str(a.get("keys", ""))[:18]
        if kind == "open":
            return T("abrindo ", "opening ", "abriendo ") + str(a.get("target", ""))[:18]
        if kind == "move":
            return T("movendo", "moving", "moviendo")
        return kind

    def _resolve(self, obs: Observation, args: dict[str, Any], xk: str = "x", yk: str = "y") -> tuple[int, int]:
        if "ref" in args:
            el = obs.element(int(args["ref"]))
            if el is None:
                raise LookupError(T(f"elemento #{args['ref']} não existe mais", f"element #{args['ref']} no longer exists", f"el elemento #{args['ref']} ya no existe"))
            return el.center
        return obs.map_to_screen(float(args[xk]), float(args[yk]))

    def _abort_check(self, started: float):
        # Pause if the human touched mouse/keyboard after the action started (or took over / paused).
        def _abort() -> bool:
            if self.monitor.physical_activity_since(started):
                return True
            pc = self.pause_check
            if pc is not None:
                try:
                    return bool(pc())
                except Exception:
                    return False
            return False

        return _abort

    def _own_cursor(self) -> bool:
        try:
            return bool(self.config.get("desktop.own_cursor", True))
        except Exception:
            return True

    def _lane(self, background: bool | None = None) -> str:
        """Input lane: explicit 'background'/'foreground' or 'own' (default: the agent's own cursor)."""
        if background is not None:
            return "background" if background else "foreground"
        if self.background_override is not None:
            return "background" if self.background_override else "foreground"
        try:
            if bool(self.config.get("desktop.background", False)):
                return "background"
        except Exception:
            pass
        return "own" if self._own_cursor() else "foreground"

    def use_background(self, background: bool | None = None) -> bool:
        """Resolve the input lane for this action: explicit arg → executor override → config."""
        return self._lane(background) != "foreground"

    def _borrow(self, fn):
        """Own-cursor fallback: run a foreground action, then put the human's cursor back where it was."""
        try:
            before = self.desktop.cursor_pos()
        except Exception:
            before = None
        try:
            return fn()
        finally:
            if before is not None:
                try:
                    self.desktop.set_cursor_pos(int(before[0]), int(before[1]))
                except Exception:
                    pass

    def _ensure_foreground(self, hwnd: int) -> None:
        """Own-cursor keyboard fallback: physical typing/keys need the target window focused."""
        if not hwnd:
            return
        try:
            fg = self.desktop.foreground()
            if fg is not None and int(fg.hwnd) == int(hwnd):
                return
        except Exception:
            pass
        try:
            self.desktop.focus_hwnd(int(hwnd))
        except Exception:
            pass

    def _bg_fallback(self) -> bool:
        try:
            return bool(self.config.get("desktop.background_fallback", False))
        except Exception:
            return False

    def _feedback(self, items: list[dict[str, Any]], ttl_s: float) -> None:
        try:
            self.hud.annotate(items, ttl_s=ttl_s)
        except Exception:
            pass

    def _overlay_cursor_mode(self) -> str:
        try:
            return str(self.config.get("overlay.cursor", "auto") or "auto").strip().lower()
        except Exception:
            return "auto"

    def _cursor_default_ms(self) -> int:
        prof = speed.resolve(self.config)
        try:
            base = int(self.config.get("overlay.cursor_ms", 160) or 160)
        except Exception:
            base = 160
        return max(30, int(round(base * prof.move_pace)))

    def _cursor_item(
        self, x: int, y: int, *, ms: int | None = None, from_xy: tuple[int, int] | None = None,
        label: str | None = None,
    ) -> dict[str, Any] | None:
        """Annotation item for the visible agent cursor sprite (None when overlay.cursor is off)."""
        mode = self._overlay_cursor_mode()
        if mode in ("off", "none", "0", "false", ""):
            return None
        try:
            if from_xy is not None:
                fx, fy = int(from_xy[0]), int(from_xy[1])
            else:
                fx, fy = self.desktop.cursor_pos()
        except Exception:
            fx, fy = int(x) - 70, int(y) - 26
        try:
            dur = int(ms if ms is not None else self._cursor_default_ms())
        except Exception:
            dur = 160
        label_txt = (
            str(label) if label is not None else str(self.config.get("overlay.cursor_label", "bemtevi") or "")
        )[:24]
        return {
            "kind": "cursor", "x": int(x), "y": int(y), "from_x": float(fx), "from_y": float(fy),
            "ms": dur, "label": label_txt,
        }

    def _emit_cursor(
        self, x: int, y: int, *, ms: int | None = None, from_xy: tuple[int, int] | None = None,
        label: str | None = None,
    ) -> None:
        """Glide the visible agent cursor sprite to (x, y) (overlay only; excluded from captures)."""
        item = self._cursor_item(x, y, ms=ms, from_xy=from_xy, label=label)
        if item is None:
            return
        try:
            ttl = float(self.config.get("overlay.cursor_ttl_s", 4.0) or 4.0)
        except Exception:
            ttl = 4.0
        self._feedback([item], max(1.5, ttl))

    def _point_target(self, x: int, y: int, el: Any = None, *, text: str | None = None) -> dict[str, Any]:
        t: dict[str, Any] = {"kind": "point", "x": int(x), "y": int(y)}
        if el is not None:
            t["rect"] = [int(v) for v in el.rect]
            t["label"] = (el.name or el.role or "")[:80]
            t["role"] = el.role
        if text is not None:
            t["text"] = text[:120]
        return t

    def _target_point(self, cmd: Command, obs: Observation | None) -> tuple[int, int] | None:
        """Screen point where a confirmation pill should be anchored (None → top-center fallback)."""
        if obs is None:
            return None
        kind, a = cmd.kind, cmd.args
        try:
            if kind in ("click", "double", "right", "move"):
                if "ref" in a:
                    el = obs.element(int(a["ref"]))
                    return el.center if el is not None else None
                return obs.map_to_screen(float(a.get("x", 0)), float(a.get("y", 0)))
            if kind == "type":
                if "ref" in a:
                    el = obs.element(int(a["ref"]))
                    return el.center if el is not None else None
                return self.desktop.cursor_pos()
            if kind == "drag":
                return self._resolve(obs, a, "x1", "y1")
            if kind == "scroll":
                return obs.map_to_screen(float(a.get("x", 0)), float(a.get("y", 0)))
            if kind == "press":
                return self.desktop.cursor_pos()
        except Exception:
            return None
        return None

    # -- main ----------------------------------------------------------------
    def execute(
        self,
        cmd: Command,
        obs: Observation | None,
        mode: Mode,
        *,
        allow_confirm: bool = True,
        background: bool | None = None,
    ) -> tuple[PolicyDecision, ActionResult]:
        t0 = time.perf_counter()
        speed.set_active(speed.resolve(self.config))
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
            if decision.excerpt:
                prompt = f"{prompt} · {decision.excerpt}"
            self.hud.status(T("Aguardando sua confirmação… (Enter = sim, Esc = não ou diga sim/não)", "Waiting for your confirmation… (Enter = yes, Esc = no or say yes/no)", "Esperando tu confirmación… (Enter = sí, Esc = no o di sí/no)"), "confirm")
            hooked = hasattr(self.monitor, "key_decision_handler")
            if hooked:
                self.monitor.key_decision_handler = lambda answer: self.hud.resolve_confirm(bool(answer))
            anchor = self._target_point(cmd, obs)
            try:
                try:
                    ok = self.hud.ask_confirm(prompt, timeout_s=ctx.confirm_timeout_s, anchor=anchor)
                except TypeError:
                    ok = self.hud.ask_confirm(prompt, timeout_s=ctx.confirm_timeout_s)
            finally:
                if hooked:
                    self.monitor.key_decision_handler = None
            if not ok:
                return decision, ActionResult(ok=False, kind=kind, detail=T("confirmação negada ou expirada", "confirmation denied or timed out", "confirmación negada o expirada"), denied=True, ms=int((time.perf_counter() - t0) * 1000))

        # Annotation and non-action kinds.
        if kind in ("say", "done", "fail"):
            text = str(a.get("text", ""))
            if kind == "say" and text:
                try:
                    self.hud.say(text)
                except Exception:
                    pass
                self.hud.status(text, "info")
            return decision, ActionResult(ok=True, kind=kind, detail=text, ms=int((time.perf_counter() - t0) * 1000))

        if kind == "wait":
            ms = int(a.get("ms", 0))
            time.sleep(min(ms, 30000) / 1000.0)
            return decision, ActionResult(ok=True, kind=kind, detail=f"{ms}ms", ms=int((time.perf_counter() - t0) * 1000))

        if kind in ("point", "circle", "highlight", "callout"):
            item = self._annotation_item(cmd, obs)
            if item is None:
                return decision, ActionResult(ok=False, kind=kind, detail=T("referência inválida para anotação", "invalid reference for annotation", "referencia inválida para la anotación"), ms=0)
            tgt = {k: item[k] for k in ("kind", "tx", "ty", "x", "y", "l", "t", "r", "b", "text", "label") if k in item}
            if item.get("kind") == "callout":
                cx, cy = int(item.get("tx", 0)), int(item.get("ty", 0))
            elif "x" in item:
                cx, cy = int(item["x"]), int(item["y"])
            else:
                cx, cy = int((item.get("l", 0) + item.get("r", 0)) // 2), int((item.get("t", 0) + item.get("b", 0)) // 2)
            # Visible agent cursor glides to the target first, then the bubble/outline appears.
            self._emit_cursor(cx, cy, ms=self._cursor_default_ms())
            self.hud.annotate([item], ttl_s=14.0 if kind == "callout" else 2.6)
            return decision, ActionResult(ok=True, kind=kind, detail=T("anotado", "annotated", "anotado"), ms=0, target=tgt)

        if kind == "clear":
            self.hud.annotate([], ttl_s=0)
            return decision, ActionResult(ok=True, kind=kind, detail=T("anotações limpas", "annotations cleared", "anotaciones limpias"), ms=0)

        # Real actions (need an observation for coordinate mapping).
        if obs is None:
            return decision, ActionResult(ok=False, kind=kind, detail=T("sem observação atual", "no current observation", "sin observación actual"), ms=0)

        started = time.perf_counter()
        abort = self._abort_check(started)
        ring_at: tuple[int, int] | None = None
        target: dict[str, Any] | None = None
        lane = self._lane(background)
        bg = lane != "foreground"
        own = lane == "own"
        bg_keys = lane == "background"
        fg_hwnd = int(obs.foreground.hwnd) if obs.foreground else 0
        try:
            ok, detail = True, ""
            if kind == "move":
                sx, sy = self._resolve(obs, a)
                target = self._point_target(sx, sy)
                self._feedback([{"kind": "halo", "x": sx, "y": sy}], 1.0)
                if bg:
                    if own:
                        self._emit_cursor(sx, sy, ms=self._cursor_move_ms(sx, sy), label="movendo")
                        detail = T("cursor próprio movido", "own cursor moved", "cursor propio movido")
                    else:
                        detail = T("background: cursor não movido", "background: cursor not moved", "background: cursor no movido")
                else:
                    ok = self.desktop.move(sx, sy, self._move_ms_for(sx, sy), abort)
            elif kind in ("click", "double", "right"):
                el = None
                if "ref" in a:
                    el = obs.element(int(a["ref"]))
                    if el is None or not self.desktop.validate_element(fg_hwnd, el):
                        return decision, ActionResult(ok=False, kind=kind, detail=T(f"elemento #{a['ref']} mudou antes de agir", f"element #{a['ref']} changed before acting", f"el elemento #{a['ref']} cambió antes de actuar"), ms=0)
                sx, sy = self._resolve(obs, a)
                button = a.get("button", "right" if kind == "right" else "left")
                count = int(a.get("count", 2 if kind == "double" else 1))
                target = self._point_target(sx, sy, el)
                lbl = self._action_label(kind, a, el)
                if bg or self._overlay_cursor_mode() == "always":
                    self._emit_cursor(sx, sy, ms=self._cursor_move_ms(sx, sy), label=lbl)
                self._feedback([{"kind": "halo", "x": sx, "y": sy}], 1.2)
                dur = self._move_ms_for(sx, sy)
                if bg:
                    ok, bdetail = self.desktop.click_background(
                        fg_hwnd, sx, sy, button, count, element=el, abort_check=abort
                    )
                    if ok:
                        detail = bdetail
                    elif self._bg_fallback() or own:
                        if own:
                            ok = self._borrow(lambda: self.desktop.click(sx, sy, button, count, 1, abort))
                            detail = ("cursor emprestado (fallback): " + bdetail) if ok else bdetail
                        else:
                            ok = self.desktop.click(sx, sy, button, count, dur, abort)
                            detail = ("foreground (fallback): " + bdetail) if ok else bdetail
                    else:
                        detail = bdetail
                else:
                    ok = self.desktop.click(sx, sy, button, count, dur, abort)
                if ok:
                    ring_at = (sx, sy)
            elif kind == "drag":
                x1, y1 = self._resolve(obs, a, "x1", "y1")
                x2, y2 = self._resolve(obs, a, "x2", "y2")
                target = {
                    "kind": "path", "x": x1, "y": y1, "x2": x2, "y2": y2,
                    "rect": [min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)],
                }
                self._feedback([{"kind": "halo", "x": x1, "y": y1}], 1.0)
                # trail appears as the drag starts so the path is visible while it happens
                self._feedback(
                    [{"kind": "trail", "x1": x1, "y1": y1, "x2": x2, "y2": y2}], 2.4,
                )
                dist = math.hypot(float(x2) - float(x1), float(y2) - float(y1))
                drag_ms = int(max(200, min(360, 170 + dist * 0.12)))
                if bg:
                    self._emit_cursor(x1, y1, ms=max(90, self._cursor_move_ms(x1, y1)), label="arrastando")
                    ok, bdetail = self.desktop.drag_background(fg_hwnd, x1, y1, x2, y2, abort_check=abort)
                    if ok:
                        detail = bdetail
                    elif self._bg_fallback() or own:
                        if own:
                            ok = self._borrow(lambda: self.desktop.drag(x1, y1, x2, y2, drag_ms, abort))
                            detail = ("cursor emprestado (fallback): " + bdetail) if ok else bdetail
                        else:
                            ok = self.desktop.drag(x1, y1, x2, y2, drag_ms, abort)
                            detail = ("foreground (fallback): " + bdetail) if ok else bdetail
                    else:
                        detail = bdetail
                else:
                    ok = self.desktop.drag(x1, y1, x2, y2, drag_ms, abort)
            elif kind == "scroll":
                sx, sy = obs.map_to_screen(float(a.get("x", 0)), float(a.get("y", 0)))
                dx, dy = int(a.get("dx", 0)), int(a.get("dy", 0))
                target = {"kind": "point", "x": sx, "y": sy, "dx": dx, "dy": dy}
                self._feedback([{"kind": "scroll", "x": sx, "y": sy, "dx": dx, "dy": dy}], 1.8)
                if bg:
                    if own:
                        self._emit_cursor(sx, sy, ms=self._cursor_move_ms(sx, sy), label="rolando")
                    ok, bdetail = self.desktop.scroll_background(fg_hwnd, sx, sy, dx, dy)
                    if not ok and (self._bg_fallback() or own):
                        if own:
                            self._borrow(lambda: self.desktop.scroll(sx, sy, dx, dy))
                            bdetail = T("cursor emprestado (fallback): ", "borrowed cursor (fallback): ", "cursor prestado (fallback): ") + bdetail
                        else:
                            self.desktop.scroll(sx, sy, dx, dy)
                            bdetail = T("foreground (fallback): ", "foreground (fallback): ", "foreground (fallback): ") + bdetail
                        ok = True
                    detail = f"scroll dx={dx} dy={dy}" + (f" — {bdetail}" if bdetail else "")
                else:
                    self.desktop.scroll(sx, sy, dx, dy)
                    detail = f"scroll dx={dx} dy={dy}"
            elif kind == "type":
                text = str(a.get("text", ""))
                prof = speed.resolve(self.config)
                try:
                    base_interval_ms = max(1, int(self.config.get("safety.type_interval_ms", 12) or 12))
                except Exception:
                    base_interval_ms = 12
                interval_ms = max(1, int(round(base_interval_ms * prof.type_scale)))
                interval_s = interval_ms / 1000.0
                if "ref" in a:
                    el = obs.element(int(a["ref"]))
                    if el is None or not self.desktop.validate_element(fg_hwnd, el):
                        return decision, ActionResult(ok=False, kind=kind, detail=T(f"elemento #{a['ref']} mudou antes de agir", f"element #{a['ref']} changed before acting", f"el elemento #{a['ref']} cambió antes de actuar"), ms=0)
                    target = self._point_target(el.center[0], el.center[1], el, text=text)
                    if bg or self._overlay_cursor_mode() == "always":
                        self._emit_cursor(el.center[0], el.center[1], ms=self._cursor_move_ms(el.center[0], el.center[1]), label="digitando")
                    self._feedback([{"kind": "halo", "x": el.center[0], "y": el.center[1]}], 1.1)
                    # live typing HUD appears as typing starts (grows with the text)
                    self._feedback([{"kind": "type", "x": el.center[0], "y": el.center[1], "text": text[:60]}], 2.2)
                    dur = self._move_ms_for(el.center[0], el.center[1])
                    if bg_keys:
                        ok, bdetail = self.desktop.type_background(fg_hwnd, text, element=el, abort_check=abort)
                        if ok:
                            detail = (T(f"{len(text)} caracteres — {bdetail}", f"{len(text)} characters — {bdetail}", f"{len(text)} caracteres — {bdetail}") if bdetail else T(f"{len(text)} caracteres", f"{len(text)} characters", f"{len(text)} caracteres"))
                        elif self._bg_fallback():
                            self.desktop.click(el.center[0], el.center[1], "left", 1, dur, abort)
                            ring_at = el.center
                            self.desktop.type_text(text, interval_s=interval_s, abort_check=abort)
                            ok = True
                            detail = T(f"{len(text)} caracteres — foreground (fallback)", f"{len(text)} characters — foreground (fallback)", f"{len(text)} caracteres — foreground (fallback)")
                        else:
                            detail = bdetail
                    elif own:
                        # Own cursor: focus the field without stealing the pointer, then type for real.
                        ok_focus, fdetail = self.desktop.click_background(
                            fg_hwnd, el.center[0], el.center[1], "left", 1, element=el, abort_check=abort
                        )
                        if not ok_focus:
                            ok_focus = self._borrow(
                                lambda: self.desktop.click(el.center[0], el.center[1], "left", 1, 1, abort)
                            )
                            fdetail = "cursor emprestado" if ok_focus else fdetail
                        if ok_focus:
                            self._ensure_foreground(fg_hwnd)
                            self.desktop.type_text(text, interval_s=interval_s, abort_check=abort)
                            ring_at = el.center
                            detail = T(f"{len(text)} caracteres · foco: {fdetail}", f"{len(text)} characters · focus: {fdetail}", f"{len(text)} caracteres · foco: {fdetail}")
                        else:
                            ok = False
                            detail = fdetail or "não consegui focar o campo"
                    else:
                        self.desktop.click(el.center[0], el.center[1], "left", 1, dur, abort)
                        ring_at = el.center
                        self.desktop.type_text(text, interval_s=interval_s, abort_check=abort)
                        detail = T(f"{len(text)} caracteres", f"{len(text)} characters", f"{len(text)} caracteres")
                else:
                    anchor_xy = self.desktop.cursor_pos()
                    target = self._point_target(anchor_xy[0], anchor_xy[1], text=text)
                    self._feedback([{"kind": "type", "x": anchor_xy[0], "y": anchor_xy[1], "text": text[:60]}], 2.2)
                    if bg_keys:
                        ok, bdetail = self.desktop.type_background(fg_hwnd, text, element=None, abort_check=abort)
                        if ok:
                            detail = (T(f"{len(text)} caracteres — {bdetail}", f"{len(text)} characters — {bdetail}", f"{len(text)} caracteres — {bdetail}") if bdetail else T(f"{len(text)} caracteres", f"{len(text)} characters", f"{len(text)} caracteres"))
                        elif self._bg_fallback():
                            self.desktop.type_text(text, interval_s=interval_s, abort_check=abort)
                            ok = True
                            detail = T(f"{len(text)} caracteres — foreground (fallback)", f"{len(text)} characters — foreground (fallback)", f"{len(text)} caracteres — foreground (fallback)")
                        else:
                            detail = bdetail
                    else:
                        if own:
                            self._ensure_foreground(fg_hwnd)
                        self.desktop.type_text(text, interval_s=interval_s, abort_check=abort)
                        detail = T(f"{len(text)} caracteres", f"{len(text)} characters", f"{len(text)} caracteres")
            elif kind == "press":
                keys = str(a.get("keys", ""))
                cx, cy = self.desktop.cursor_pos()
                target = self._point_target(cx, cy, text=keys)
                self._feedback([{"kind": "key", "x": cx, "y": cy, "text": keys}], 1.8)
                if bg_keys:
                    ok, bdetail = self.desktop.press_background(fg_hwnd, keys, abort_check=abort)
                    if ok:
                        detail = bdetail or keys
                    elif self._bg_fallback():
                        if own:
                            self._ensure_foreground(fg_hwnd)
                        self.desktop.press(keys)
                        ok = True
                        detail = "foreground (fallback): " + (bdetail or keys)
                    else:
                        detail = bdetail
                else:
                    if own:
                        self._ensure_foreground(fg_hwnd)
                    self.desktop.press(keys)
                    detail = keys
            elif kind == "focus":
                if "ref" in a:
                    ok = self.desktop.focus_hwnd(fg_hwnd) if fg_hwnd else False
                    if obs.foreground is not None:
                        l, t, r, b = obs.foreground.rect
                        target = {"kind": "rect", "rect": [l, t, r, b], "label": obs.foreground.title[:60]}
                else:
                    needle = _fold(str(a.get("title", "")))
                    target_w = None
                    for w in self.desktop.list_windows(60):
                        if needle and needle in _fold(w.title):
                            target_w = w
                            break
                    if target_w is None:
                        ok, detail = False, T(f'janela não encontrada: "{a.get("title")}"', f'window not found: "{a.get("title")}"', f'ventana no encontrada: "{a.get("title")}"')
                    else:
                        ok = self.desktop.focus_hwnd(target_w.hwnd)
                        l, t, r, b = target_w.rect
                        target = {"kind": "rect", "rect": [l, t, r, b], "label": target_w.title[:60]}
                detail = detail or "foco"
            elif kind == "open":
                ok, detail = self.desktop.open(str(a.get("target", "")))
            else:
                ok, detail = False, T(f"comando não suportado: {kind}", f"unsupported command: {kind}", f"comando no soportado: {kind}")
            if not ok and not detail:
                detail = T("ação interrompida (entrada física do usuário ou alvo não respondeu)", "action interrupted (physical user input or target did not respond)", "acción interrumpida (entrada física del usuario o el objetivo no respondió)")
        except Exception as exc:
            ok, detail = False, T(f"erro ao executar {kind}: {exc}", f"error running {kind}: {exc}", f"error al ejecutar {kind}: {exc}")
        ms = int((time.perf_counter() - t0) * 1000)
        # Track typed bursts (same window, 3 min) so Enter/alt+s after composing asks for review.
        if kind == "type":
            if ok:
                if self._typed_burst and self._typed_hwnd is not None and fg_hwnd and int(self._typed_hwnd) != int(fg_hwnd):
                    self._typed_burst = ""
                if not self._typed_burst:
                    self._typed_hwnd = fg_hwnd
                self._typed_burst += str(a.get("text", ""))
                self._typed_ts = time.time()
        elif kind in ("click", "double", "right", "drag", "scroll", "focus", "open", "press"):
            self._reset_typed()
        if ok and ring_at is not None:
            self._feedback([{"kind": "ring", "x": ring_at[0], "y": ring_at[1]}], 1.4)
            self._feedback([{"kind": "ripple", "x": ring_at[0], "y": ring_at[1]}], 1.0)
        return decision, ActionResult(ok=bool(ok), kind=kind, detail=detail, ms=ms, target=target)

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
