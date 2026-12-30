"""Executor: single path from a parsed Command to the desktop (policy → confirm → dispatch)."""

from __future__ import annotations

import math
import re
import sqlite3
import threading
import time
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from typing import Any

from ..config import Config
from ..ui import tr3 as T
from . import speed
from .act import glide_duration_ms
from .annotations import clip_rect, fitts_duration_ms, merge_overlapping_rects
from .curves import cubic_path
from .desktop import BaseDesktop
from .hooks import NullMonitor
from .overlay import BaseHUD, NullHUD
from .policy import DRY_RUN_REASON, PolicyContext, PolicyEngine
from .send_guard import SendGuard, SendTarget, identify_send
from .types import (
    ActionResult,
    Command,
    ElementInfo,
    Mode,
    Observation,
    PolicyDecision,
    Verdict,
    format_command,
)
from .uia import TypingBlocked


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


# -- guide mode: automatic section highlights ---------------------------------
# Guide mode never acts, so its whole value is pointing at the right parts of the screen.
# These heuristics rank the observation's UI elements against the user's request (no model
# call) and feed plain rect items to the existing AnnotationLayer pipeline.
GUIDE_HIGHLIGHT_LIMIT = 5
GUIDE_HIGHLIGHT_TTL_S = 9.0
_GUIDE_MAX_CANDIDATES = 12
_GUIDE_MIN_SIDE = 8
_GUIDE_MIN_AREA = 160
_GUIDE_MAX_AREA_FRAC = 0.9

_GUIDE_STOPWORDS = frozenset({
    # pt
    "a", "o", "as", "os", "ao", "aos", "um", "uma", "uns", "umas", "de", "da", "do", "das", "dos",
    "em", "no", "na", "nos", "nas", "por", "para", "pra", "com", "sem", "que", "e", "ou", "se",
    "meu", "minha", "meus", "minhas", "esse", "essa", "isso", "este", "esta", "isto", "aqui", "ali",
    "onde", "como", "qual", "quais", "favor", "clique", "clicar", "clico", "aperte", "apertar",
    "digite", "digitar", "abra", "abrir", "mostre", "mostrar", "mostra", "quero", "queria",
    "preciso", "posso", "pode", "voce", "vc", "eu", "ele", "ela", "ser",
    "estao", "fazer", "faco", "uso", "usar", "la",
    # en
    "the", "an", "of", "to", "in", "on", "at", "for", "with", "and", "or", "is", "are", "it",
    "this", "that", "my", "your", "please", "click", "open", "type", "press", "show", "where",
    "how", "what", "can", "you", "i", "me", "we", "does", "want", "need",
    # es
    "el", "los", "las", "un", "una", "en", "con", "sin", "y", "mi", "tu", "hacer", "donde",
})

_GUIDE_ROLE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "botao": ("button",),
    "botoes": ("button",),
    "button": ("button",),
    "campo": ("edit", "text", "combo"),
    "caixa": ("edit", "text", "combo", "check"),
    "field": ("edit", "text"),
    "input": ("edit", "text"),
    "texto": ("edit", "text", "document"),
    "text": ("edit", "text", "document"),
    "menu": ("menu",),
    "aba": ("tab",),
    "tab": ("tab",),
    "link": ("link", "hyperlink"),
    "janela": ("window",),
    "window": ("window",),
    "lista": ("list",),
    "list": ("list",),
    "barra": ("bar", "toolbar", "statusbar"),
    "icone": ("image", "icon"),
    "icon": ("image", "icon"),
    "checkbox": ("check",),
    "check": ("check",),
    "combo": ("combo",),
    "dropdown": ("combo", "menu"),
    "slider": ("slider", "range"),
    "imagem": ("image",),
    "image": ("image",),
    "tabela": ("table", "grid", "data"),
    "table": ("table", "grid", "data"),
}


def _guide_tokens(text: str) -> list[str]:
    """Request keywords: folded, lowercased, deduped; stopwords and pure numbers dropped."""
    out: list[str] = []
    for tok in re.split(r"[^a-z0-9]+", _fold(str(text or ""))):
        if len(tok) < 2 or tok in _GUIDE_STOPWORDS or tok.isdigit() or tok in out:
            continue
        out.append(tok)
    return out


def _guide_score(tokens: list[str], el: ElementInfo) -> float:
    """Keyword-match score of one element (name beats role beats automation id)."""
    name = _fold(el.name or "")
    role = _fold(el.role or "")
    aid = _fold(el.automation_id or "")
    words = {w for w in re.split(r"[^a-z0-9]+", name) if w}
    score = 0.0
    for tok in tokens:
        best = 0.0
        if tok in words:
            best = 4.0
        elif any(w.startswith(tok) for w in words):
            best = 3.0
        elif tok in name:
            best = 2.0
        if tok in role:
            best = max(best, 1.5)
        elif any(frag in role for frag in _GUIDE_ROLE_SYNONYMS.get(tok, ())):
            best = max(best, 2.0)
        if aid and tok in aid:
            best = max(best, 1.0)
        score += best
    if score > 0 and el.focused:
        score += 0.5
    return score


def guide_highlight_items(
    request: str, obs: Observation | None, *, limit: int = GUIDE_HIGHLIGHT_LIMIT
) -> list[dict[str, Any]]:
    """Automatic guide-mode highlight rects for the request-relevant elements (pure, model-free).

    Ranks the observation's UI elements by keyword match against `request`, drops degenerate,
    tiny and nearly-whole-screen boxes, clips every rect to the observation capture (the image
    extent), unions heavily overlapping boxes and caps the result. Items use ``kind="highlight"``
    in screen coordinates, so they flow through the normal AnnotationLayer (click-through and
    excluded from captures).
    """
    tokens = _guide_tokens(request)
    if not tokens or obs is None or not obs.elements:
        return []
    try:
        cl, ct, cw, ch = (int(v) for v in obs.capture)
    except (TypeError, ValueError):
        return []
    if cw <= 0 or ch <= 0:
        return []
    bounds = (cl, ct, cl + cw, ct + ch)
    max_area = _GUIDE_MAX_AREA_FRAC * float(cw * ch)
    ranked: list[tuple[float, int, tuple[int, int, int, int]]] = []
    for el in obs.elements:
        score = _guide_score(tokens, el)
        if score <= 0:
            continue
        try:
            raw = tuple(int(v) for v in el.rect)
        except (TypeError, ValueError):
            continue
        clipped = clip_rect(raw, bounds)
        if clipped is None:
            continue
        w, h = clipped[2] - clipped[0], clipped[3] - clipped[1]
        area = w * h
        if w < _GUIDE_MIN_SIDE or h < _GUIDE_MIN_SIDE or area < _GUIDE_MIN_AREA:
            continue
        if area > max_area:
            continue
        ranked.append((score, area, clipped))
    ranked.sort(key=lambda it: (-it[0], it[1]))
    if ranked:
        # Role-only matches (e.g. every "Button" for "botão salvar") must not flood a request
        # whose best hit is much stronger: keep only items reasonably close to the top score.
        floor = ranked[0][0] * 0.5
        ranked = [it for it in ranked if it[0] >= floor]
    merged = merge_overlapping_rects([rect for _score, _area, rect in ranked[:_GUIDE_MAX_CANDIDATES]])
    try:
        cap = max(0, int(limit))
    except (TypeError, ValueError):
        cap = GUIDE_HIGHLIGHT_LIMIT
    return [{"kind": "highlight", "l": l, "t": t, "r": r, "b": b} for l, t, r, b in merged[:cap]]


class Executor:
    def __init__(
        self,
        desktop: BaseDesktop,
        policy: PolicyEngine,
        config: Config,
        hud: BaseHUD | None = None,
        monitor: Any | None = None,
        background: bool | None = None,
        affinity: Any | None = None,
    ):
        self.desktop = desktop
        self.policy = policy
        self.config = config
        self.hud = hud or NullHUD()
        self.monitor = monitor or NullMonitor()
        self.background_override: bool | None = background
        self.affinity = affinity
        self.batch_stop: threading.Event | None = None
        self.pause_check = None  # optional callable -> True while the human holds control (takeover)
        # While the agent borrows the real pointer / steals focus for a physical fallback, any
        # physical mouse movement aborts the action instead of fighting the human.
        self._physical_actions = 0
        # Last known position of the visible agent cursor (None until its first action; the human pointer seeds it).
        self._agent_cursor: tuple[float, float] | None = None
        # Consecutive typed text in the same window (for "Enter after composing sends a message" review).
        self._typed_burst = ""
        self._typed_ts = 0.0
        self._typed_hwnd: int | None = None
        self._typed_window_s = 180.0
        self._send_guard = SendGuard()
        # Guide mode: request text used to rank automatic section highlights (set by callers)
        # and the last (observation, request) already annotated so batches never stack duplicates.
        self.guide_request = ""
        self._guide_last: tuple[Observation, str] | None = None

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

    # -- monitor co-work helpers ---------------------------------------------
    def _co_work(self, obs: Observation | None) -> bool:
        """True when the agent is pinned to its window and the human is on another monitor."""
        if obs is None or not getattr(obs, "pinned", False):
            return False
        try:
            if not bool(self.config.get("desktop.monitor_isolation", True)):
                return False
        except Exception:
            pass
        try:
            # A batch can outlive its observation. Check the current foreground before
            # borrowing a shared device, even if the previous frame showed just the agent.
            human = self.desktop.foreground()
            if human is None:
                return True
            ml, mt, mw, mh = obs.monitor
            hl, ht, hr, hb = human.rect
            hx, hy = (hl + hr) // 2, (ht + hb) // 2
            return not (ml <= hx < ml + mw and mt <= hy < mt + mh)
        except Exception:
            return True

    def _borrow_allowed(self) -> bool:
        """Only a local opt-in may lend the shared pointer/keyboard.

        A foreground window or a quiet monitor is not consent. In particular
        legacy 'auto' configurations must also remain isolated.
        """
        if getattr(self.desktop, "isolated", False) or getattr(self.desktop, "shared_input_locked", False):
            return False
        try:
            raw = self.config.get("desktop.own_cursor_fallback", "never")
        except Exception:
            return False
        return str(raw).strip().lower() == "always"

    @staticmethod
    def _deferred(reason: str) -> str:
        return T(
            "Uso físico adiado para manter seu mouse e teclado livres. ",
            "Physical input deferred to keep your mouse and keyboard free. ",
            "Uso físico aplazado para dejar libres el ratón y el teclado. ",
        ) + reason

    def _restore_foreground(self, prev_hwnd: int, target_hwnd: int = 0) -> None:
        """Give the human's foreground window back after an unavoidable short focus steal."""
        if not prev_hwnd:
            return
        if target_hwnd and int(prev_hwnd) == int(target_hwnd):
            return
        try:
            if not bool(self.config.get("desktop.focus_restore", True)):
                return
        except Exception:
            pass
        cur = self.desktop.foreground()
        if cur and (cur.hwnd == prev_hwnd or (target_hwnd and cur.hwnd != target_hwnd)):
            # Focus is already back or someone chose a third window.
            return
        restore = getattr(self.desktop, "restore_foreground", None)
        if not cur or not callable(restore) or not restore(int(prev_hwnd)) or not self._has_foreground(prev_hwnd):
            raise RuntimeError(T(
                "não foi possível restaurar o foco após a ação",
                "could not restore focus after the action",
                "no se pudo restaurar el foco tras la acción",
            ))

    def _pin_after_focus(self, win: Any) -> None:
        aff = getattr(self, "affinity", None)
        if aff is None or win is None:
            return
        try:
            aff.pin_window(int(win.hwnd), win, source="focus")
        except Exception:
            pass

    def _pin_after_open(self, before_ids: set[int], requested: str, abort) -> int:
        """Require one new matching app window. Keep the old pin on uncertainty."""
        from pathlib import PureWindowsPath

        from .windows import APP_ALIASES

        name = _fold(requested.strip())
        app = APP_ALIASES.get(name, name)
        if "://" in app or app.startswith(("mailto:", "www.")):
            return 0
        expected = PureWindowsPath(app).name.removesuffix(".exe")
        if not expected:
            return 0
        processes = {
            "calc": {"calc", "calculatorapp", "calculator"},
            "wt": {"wt", "windowsterminal"},
        }.get(expected, {expected})
        deadline = time.perf_counter() + 0.6
        while True:
            if abort():
                raise InterruptedError("abertura interrompida")
            fresh = [
                w for w in self.desktop.list_windows(60)
                if w.hwnd and w.hwnd not in before_ids
                and _fold(w.process).removesuffix(".exe") in processes
            ]
            if len(fresh) > 1:
                return 0
            if fresh:
                win = fresh[0]
                if abort():
                    raise InterruptedError("abertura interrompida")
                if self.affinity is not None and self.affinity.enabled:
                    pin = self.affinity.pin_window(win.hwnd, win, source="open")
                    return win.hwnd if pin and pin.hwnd == win.hwnd else 0
                return win.hwnd if self._has_foreground(win.hwnd) else 0
            if time.perf_counter() >= deadline:
                return 0
            time.sleep(0.05)

    def _has_foreground(self, hwnd: int) -> bool:
        check = getattr(self.desktop, "has_foreground", None)
        if callable(check):
            return check(hwnd)
        fg = self.desktop.foreground()
        return bool(hwnd and fg and fg.hwnd == hwnd)

    @contextmanager
    def _keyboard_target(self, hwnd: int, abort, *, activate: bool, restore: bool):
        """Guard each physical burst, including the time spent waiting for activation."""
        self._physical_actions += 1
        previous = 0

        def interrupted() -> bool:
            return abort() or not self._has_foreground(hwnd)

        try:
            if abort() or not hwnd:
                raise InterruptedError(T("entrada interrompida", "input interrupted", "entrada interrumpida"))
            if activate:
                fg = self.desktop.foreground()
                if fg and fg.hwnd != hwnd:
                    previous = fg.hwnd
                    if abort() or not self.desktop.focus_hwnd(hwnd):
                        raise RuntimeError(T("falha ao focar o alvo", "target focus failed", "falló el enfoque"))
            if interrupted():
                raise RuntimeError(T("alvo sem foco", "target is not focused", "objetivo sin foco"))
            yield interrupted
            # The last key can still be held when the human resumes input.
            if abort():
                raise InterruptedError("entrada interrompida")
        finally:
            try:
                if previous and restore and not abort():
                    self._restore_foreground(previous, hwnd)
            finally:
                self._physical_actions -= 1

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

    def _cursor_origin(self) -> tuple[float, float] | None:
        """Last known agent-cursor position, or the human pointer before its first action (None if unreadable)."""
        if self._agent_cursor is not None:
            return self._agent_cursor
        try:
            sx, sy = self.desktop.cursor_pos()
            return float(sx), float(sy)
        except Exception:
            return None

    def _remember_cursor(self, x: float, y: float) -> None:
        self._agent_cursor = (float(x), float(y))

    def _cursor_move_ms(
        self, x: int, y: int, target_w: float | None = None, target_h: float | None = None
    ) -> int:
        """Fitts-style cursor glide from the agent's last position, scaled by the speed profile.

        `target_w`/`target_h` come from the target element's rect when known; the smaller side
        (min 24 px) is used as Fitts target width, defaulting to 32 px with no element rect.
        """
        prof = speed.resolve(self.config)
        try:
            cap = int(self.config.get("overlay.cursor_ms", 160) or 160)
        except Exception:
            cap = 160
        origin = self._cursor_origin()
        if origin is None:
            dist = 160.0
        else:
            sx, sy = origin
            dist = math.hypot(float(x) - float(sx), float(y) - float(sy))
        dims: list[float] = []
        for v in (target_w, target_h):
            if v is None:
                continue
            try:
                fv = float(v)
                if math.isfinite(fv) and fv > 0:
                    dims.append(fv)
            except (TypeError, ValueError):
                pass
        target_size = max(24.0, min(dims)) if dims else None
        return fitts_duration_ms(dist, target_size, speed=prof.move_pace, min_ms=65, max_ms=cap)

    @staticmethod
    def _rect_dims(el: Any) -> tuple[float | None, float | None]:
        """(width, height) of an observed element rect, or (None, None) when unavailable."""
        if el is None:
            return None, None
        try:
            l, t, r, b = el.rect
            return float(r) - float(l), float(b) - float(t)
        except Exception:
            return None, None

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
            if self.batch_stop is not None and self.batch_stop.is_set():
                return True
            session_safe = getattr(self.desktop, "session_input_still_safe", None)
            if session_safe is not None and not session_safe():
                return True
            if self.monitor.physical_activity_since(started):
                return True
            if getattr(self, "_physical_actions", 0) > 0:
                moved = getattr(self.monitor, "global_input_since", None) or getattr(self.monitor, "mouse_moved_since", None)
                if callable(moved):
                    try:
                        if moved(started):
                            return True
                    except Exception:
                        pass
            pc = self.pause_check
            if pc is not None:
                try:
                    return bool(pc())
                except Exception:
                    return False
            return False

        return _abort

    def _wait_human_quiet(self) -> tuple[bool, str]:
        """Wait briefly for the human to stop clicking/typing before acting (avoid conflicts).

        Returns (True, "") when safe to act; (False, reason) when human input kept arriving past
        the guard timeout (the action is deferred instead of blending with the human's click).
        """
        try:
            quiet_ms = int(self.config.get("safety.human_quiet_ms", 250) or 0)
            max_ms = int(self.config.get("safety.human_guard_max_wait_ms", 800) or 0)
        except Exception:
            quiet_ms, max_ms = 250, 800
        if quiet_ms <= 0 or max_ms <= 0 or self.monitor is None:
            return True, ""
        quiet_s = quiet_ms / 1000.0
        max_s = max_ms / 1000.0
        try:
            last = float(getattr(self.monitor, "last_activity_ts", 0.0) or 0.0)
        except Exception:
            return True, ""
        if last <= 0.0 or (time.perf_counter() - last) >= quiet_s:
            return True, ""
        deadline = time.perf_counter() + max_s
        while True:
            now = time.perf_counter()
            try:
                last = float(getattr(self.monitor, "last_activity_ts", 0.0) or 0.0)
            except Exception:
                return True, ""
            remain = quiet_s - (now - last)
            if remain <= 0.0:
                return True, ""
            if now >= deadline:
                return False, T(
                    "você está usando o mouse/teclado — ação adiada para não conflitar",
                    "you are using the mouse/keyboard — action deferred to avoid conflicting",
                    "estás usando el ratón/teclado — acción diferida para no conflictuar",
                )
            time.sleep(max(0.005, min(remain, 0.05, deadline - now)))

    def _own_cursor(self) -> bool:
        try:
            return bool(self.config.get("desktop.own_cursor", True))
        except Exception:
            return True

    def _lane(self, background: bool | None = None) -> str:
        """Input lane: explicit 'background'/'foreground' or 'own' (default: the agent's own cursor)."""
        if getattr(self.desktop, "isolated", False) or getattr(self.desktop, "shared_input_locked", False):
            return "own"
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

    def _borrow(self, fn, *, action_point: tuple[int, int], hwnd: int, abort):
        """Own-cursor fallback: run a foreground action, then restore the human's cursor/window."""
        if getattr(self.desktop, "shared_input_locked", False):
            raise PermissionError("O cursor do sistema está bloqueado.")
        try:
            before = self.desktop.cursor_pos()
        except Exception:
            before = None
        try:
            prev_fg = self.desktop.foreground()
        except Exception:
            prev_fg = None
        self._physical_actions += 1
        try:
            with self._hide_pointer_ctx():
                result = fn()
                if abort():
                    raise InterruptedError(T("ação interrompida", "action interrupted", "acción interrumpida"))
                return result
        finally:
            try:
                taken_over = abort()
            finally:
                self._physical_actions -= 1
            if before is not None:
                try:
                    cur = self.desktop.cursor_pos()
                    skip = taken_over and cur != before
                    if action_point is not None and cur != (int(before[0]), int(before[1])):
                        # If the pointer is no longer at the borrowed action point, the human moved it.
                        if abs(int(cur[0]) - int(action_point[0])) + abs(int(cur[1]) - int(action_point[1])) > 12:
                            skip = True
                    if not skip:
                        self.desktop.set_cursor_pos(int(before[0]), int(before[1]))
                except Exception:
                    pass
            if not taken_over and prev_fg is not None:
                self._restore_foreground(prev_fg.hwnd, hwnd)

    def _bg_fallback(self) -> bool:
        if getattr(self.desktop, "shared_input_locked", False):
            return False
        try:
            # An MCP client asking for background must not unlock a different
            # fallback policy than the one chosen locally for the own cursor.
            if self._lane() == "own" and not self._borrow_allowed():
                return False
            return self.config.get("desktop.background_fallback", False) is True
        except Exception:
            return False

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
        press: bool = False,
    ) -> dict[str, Any] | None:
        """Annotation item for the visible agent cursor sprite (None when overlay.cursor is off)."""
        mode = self._overlay_cursor_mode()
        if mode in ("off", "none", "0", "false", ""):
            return None
        try:
            if from_xy is not None:
                fx, fy = int(from_xy[0]), int(from_xy[1])
            else:
                origin = self._cursor_origin()
                if origin is None:
                    fx, fy = int(x) - 70, int(y) - 26
                else:
                    fx, fy = origin[0], origin[1]
        except Exception:
            fx, fy = int(x) - 70, int(y) - 26
        try:
            dur = int(ms if ms is not None else self._cursor_default_ms())
        except Exception:
            dur = 160
        return {
            "kind": "cursor", "x": int(x), "y": int(y), "from_x": float(fx), "from_y": float(fy),
            "ms": dur, "press": bool(press),
        }

    def _emit_cursor(
        self, x: int, y: int, *, ms: int | None = None, from_xy: tuple[int, int] | None = None,
        press: bool = False,
    ) -> None:
        """Glide the visible agent cursor sprite to (x, y) (overlay only; excluded from captures)."""
        item = self._cursor_item(x, y, ms=ms, from_xy=from_xy, press=press)
        # Track the logical cursor even while the overlay sprite is hidden, so re-enabling it stays in sync.
        self._remember_cursor(x, y)
        if item is None:
            return
        if getattr(self.desktop, "isolated", False):
            self.desktop.show_cursor((x,y))
            return
        pointer = getattr(self.desktop, "mcp_pointer", None)
        if pointer is not None:
            pointer.show((x, y))
            return
        try:
            ttl = float(self.config.get("overlay.cursor_ttl_s", 4.0) or 4.0)
        except Exception:
            ttl = 4.0
        try:
            self.hud.annotate([item], ttl_s=max(1.5, ttl))
        except Exception:
            pass

    def _keyboard_cursor(self, obs: Observation) -> None:
        """Mark the focused field, last click or window header. Never follow the user's cursor."""
        if not obs.foreground or not (
            getattr(self.desktop, "isolated", False) or getattr(self.desktop, "mcp_pointer", None)
        ):
            return
        l, t, r, b = obs.foreground.rect
        if l >= r or t >= b:
            return

        def inside(p):
            return p is not None and l <= p[0] < r and t <= p[1] < b

        fields = [e for e in obs.elements if e.focused and e.depth and not e.password and inside(e.center)]
        point = min(fields, key=lambda e: e.area).center if fields else self._agent_cursor
        if not inside(point):
            point = min(l + 24, r - 1), min(t + 20, b - 1)
        self._emit_cursor(int(point[0]), int(point[1]))

    def _emit_cursor_path(
        self, points: list[tuple[float, float]], *, ms: int, lead_ms: int = 0,
        from_xy: tuple[float, float] | None = None, press: bool = False,
    ) -> None:
        """Animate the agent cursor along a polyline (drag/drawing), staying visible over Paint."""
        norm: list[list[int]] = []
        for pt in points or []:
            try:
                x, y = int(round(float(pt[0]))), int(round(float(pt[1])))
            except (TypeError, ValueError, IndexError):
                continue
            if not norm or norm[-1] != [x, y]:
                norm.append([x, y])
        if not norm:
            return
        end = norm[-1]
        try:
            if from_xy is not None:
                fx, fy = float(from_xy[0]), float(from_xy[1])
            else:
                origin = self._cursor_origin()
                if origin is None:
                    fx, fy = float(norm[0][0]) - 70.0, float(norm[0][1]) - 26.0
                else:
                    fx, fy = float(origin[0]), float(origin[1])
        except Exception:
            fx, fy = float(norm[0][0]) - 70.0, float(norm[0][1]) - 26.0
        self._remember_cursor(float(end[0]), float(end[1]))
        if getattr(self.desktop, "isolated", False) or getattr(self.desktop, "mcp_pointer", None):
            # The workspace pointer follows the delivered samples directly.
            return
        mode = self._overlay_cursor_mode()
        if mode in ("off", "none", "0", "false", ""):
            return
        try:
            ttl = float(self.config.get("overlay.cursor_ttl_s", 4.0) or 4.0)
        except Exception:
            ttl = 4.0
        item = {
            "kind": "cursor_path", "points": norm,
            "from_x": float(fx), "from_y": float(fy),
            "ms": max(0, int(ms)), "lead_ms": max(0, int(lead_ms)), "press": bool(press),
        }
        try:
            self.hud.annotate([item], ttl_s=max(1.5, ttl))
        except Exception:
            pass

    def _hide_pointer_ctx(self):
        if not self._own_cursor() or not getattr(self.desktop, "real_pointer", False):
            return nullcontext()
        try:
            from .cursor_hide import hide_system_cursor

            return hide_system_cursor()
        except Exception:
            return nullcontext()

    @contextmanager
    def _agent_pointer_guard(self, check_input) -> Iterator[None]:
        """Physical pointer action while own-cursor mode is on: hide the OS pointer + guard."""
        self._physical_actions += 1
        try:
            with self._hide_pointer_ctx():
                check_input()
                yield
                check_input()
        finally:
            self._physical_actions -= 1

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
        request: str | None = None,
        continuing_arrows: bool = False,
    ) -> tuple[PolicyDecision, ActionResult]:
        session_guard = getattr(self.desktop, "session_input_guard", None)
        if session_guard is not None and cmd.kind not in {"say", "done", "fail", "point", "circle", "highlight", "clear", "callout"}:
            try:
                session_guard()
                target = getattr(self.desktop, "session_target", None)
                if target and (not obs or not obs.pinned or not obs.foreground or obs.foreground.hwnd != target[0]
                               or cmd.kind in {"open", "focus"}):
                    raise PermissionError("The isolated input session is bound to one exact window.")
            except Exception as exc:
                return PolicyDecision(Verdict.DENY, str(exc), "high"), ActionResult(False, cmd.kind, str(exc), denied=True)
        options = dict(allow_confirm=allow_confirm, background=background, request=request,
                       continuing_arrows=continuing_arrows)
        send = identify_send(cmd, obs) if mode not in (Mode.GUIDE, Mode.DRY_RUN) else None
        if send is None or self.policy.evaluate(cmd, self.context(obs, mode)).verdict == Verdict.DENY:
            return self._execute(cmd, obs, mode, **options)
        assert obs is not None and obs.foreground is not None
        draft = self._recent_typed(obs.foreground.hwnd)
        if cmd.kind == "type":
            draft += str(cmd.args.get("text", ""))
        try:
            token, prior = self._send_guard.reserve(send, draft.strip())
        except (OSError, sqlite3.Error):
            return self._send_denied(cmd, T("não foi possível reservar o envio com segurança", "could not safely reserve the send", "no se pudo reservar el envío con seguridad"))
        if token is None:
            return self._send_denied(cmd, T("envio sensível já tentado; confira o destino antes de continuar", "sensitive send already attempted; check the destination before continuing", "envío sensible ya intentado; comprueba el destino antes de continuar"))
        result = None
        try:
            result = self._execute(cmd, obs, mode, send=send, send_token=token, force_send_confirm=prior, **options)
            return result
        finally:
            try:
                self._send_guard.finish(token, uncertain=result is None or not result[1].ok)
            except (OSError, sqlite3.Error):
                # The pending reservation remains valid even if finalization fails.
                pass

    @staticmethod
    def _send_denied(cmd: Command, reason: str) -> tuple[PolicyDecision, ActionResult]:
        return PolicyDecision(Verdict.DENY, reason, "high"), ActionResult(
            ok=False, kind=cmd.kind, denied=True, detail=reason,
        )

    def _match_send_target(self, cmd: Command, obs: Observation, send: SendTarget) -> bool:
        try:
            assert obs.foreground is not None
            live = self.desktop.observe(
                include_image=False, include_elements=True, private=obs.private,
                target_hwnd=obs.foreground.hwnd if obs.pinned else None,
            )
            point = self._target_point(cmd, obs) if cmd.kind in ("click", "double") else None
            return identify_send(cmd, live, screen_point=point) == send
        except Exception:
            return False

    def _execute(
        self,
        cmd: Command,
        obs: Observation | None,
        mode: Mode,
        *,
        allow_confirm: bool = True,
        background: bool | None = None,
        request: str | None = None,
        continuing_arrows: bool = False,
        send: SendTarget | None = None,
        send_token: str | None = None,
        force_send_confirm: bool = False,
    ) -> tuple[PolicyDecision, ActionResult]:
        t0 = time.perf_counter()
        speed.set_active(speed.resolve(self.config))
        ctx = self.context(obs, mode)
        decision = self.policy.evaluate(cmd, ctx)
        if send is not None and force_send_confirm and decision.verdict == Verdict.ALLOW:
            decision = PolicyDecision(Verdict.CONFIRM, T("novo envio ao destino", "new send to destination", "nuevo envío al destino"), "high")
        kind = cmd.kind
        a = cmd.args
        guarded = getattr(self.desktop, "isolated", False) or getattr(self.desktop, "shared_input_locked", False)
        if guarded and mode not in (Mode.GUIDE, Mode.DRY_RUN):
            from .focus import dialog_trigger
            # A detached window cannot take the user's foreground. Permit
            # a single click there only after re-checking desktop isolation.
            # The regular policy and per-dispatch identity checks still apply.
            can_open = getattr(self.desktop, "can_open_owned_dialog", None)
            if (decision.verdict != Verdict.DENY and dialog_trigger(kind, a, obs)
                    and not (kind == "click" and a.get("button", "left") == "left" and a.get("count", 1) == 1
                             and callable(can_open) and can_open() is True)):
                reason = T(
                    "Diálogo que pode assumir o foco. Abra-o manualmente ou use uma ação direta na janela.",
                    "This dialog can take focus. Open it manually or use an action within the window.",
                    "El diálogo puede tomar el foco. Ábrelo manualmente o usa una acción en la ventana.",
                )
                return PolicyDecision(Verdict.DENY, reason, "high"), ActionResult(
                    ok=False, kind=kind, denied=True, detail=reason
                )
            if kind in ("open", "focus") or background is False:
                reason = T(
                    "Sessão protegida. Não é permitido mudar o foco ou usar o mouse físico.",
                    "Protected session. Changing focus or using the physical mouse is disabled.",
                    "Sesión protegida. No se puede cambiar el foco ni usar el ratón físico.",
                )
                return PolicyDecision(Verdict.DENY, reason, "high"), ActionResult(
                    ok=False, kind=kind, denied=True, detail=reason
                )

        if mode == Mode.GUIDE:
            if kind == "clear":
                self._guide_last = None
            else:
                self._emit_guide_highlights(cmd, obs, request)

        target: dict[str, Any] | None = {"window_verified": False} if kind == "open" else None
        if decision.verdict == Verdict.DENY:
            if decision.reason == DRY_RUN_REASON:
                detail = f"dry-run: {human_command(cmd, obs) if kind not in ('point', 'circle', 'highlight', 'clear') else format_command(cmd)}"
                return decision, ActionResult(ok=True, kind=kind, target=target, detail=detail, simulated=True, dry_run=True, ms=0)
            return decision, ActionResult(ok=False, kind=kind, target=target, detail=decision.reason, denied=True, ms=0)

        if send is not None and not self._match_send_target(cmd, obs, send):
            return self._send_denied(cmd, T("destino de envio mudou; observe novamente", "send destination changed; observe again", "el destino de envío cambió; observa de nuevo"))

        if decision.verdict == Verdict.CONFIRM:
            if not allow_confirm:
                return decision, ActionResult(ok=False, kind=kind, target=target, detail="confirmação necessária", denied=True, ms=0)
            prompt = f"{human_command(cmd, obs)}? ({decision.reason})"
            if send is not None:
                prompt = f"{T('Destino', 'Destination', 'Destino')}: {send.label} · {prompt}"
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
                return decision, ActionResult(ok=False, kind=kind, target=target, detail=T("confirmação negada ou expirada", "confirmation denied or timed out", "confirmación negada o expirada"), denied=True, ms=int((time.perf_counter() - t0) * 1000))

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
            seconds = min(ms, 30000) / 1000.0
            event = self.batch_stop
            deadline = time.monotonic() + seconds
            while True:
                paused = False
                if self.pause_check is not None:
                    try:
                        paused = bool(self.pause_check())
                    except Exception:
                        pass
                if paused or (event is not None and event.is_set()):
                    return decision, ActionResult(
                        ok=False, kind=kind, detail=T("espera interrompida", "wait interrupted", "espera interrumpida"),
                        ms=int((time.perf_counter() - t0) * 1000),
                    )
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                step = min(remaining, .05) if self.pause_check is not None else remaining
                if event is None:
                    time.sleep(step)
                else:
                    event.wait(step)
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
            tw = th = None
            if "ref" in a and obs is not None:
                tw, th = self._rect_dims(obs.element(int(a["ref"])))
            elif item.get("kind") == "rect":
                tw = float(item.get("r", 0)) - float(item.get("l", 0))
                th = float(item.get("b", 0)) - float(item.get("t", 0))
            self._emit_cursor(cx, cy, ms=self._cursor_move_ms(cx, cy, tw, th))
            self.hud.annotate([item], ttl_s=14.0 if kind == "callout" else 2.6)
            return decision, ActionResult(ok=True, kind=kind, detail=T("anotado", "annotated", "anotado"), ms=0, target=tgt)

        if kind == "clear":
            self.hud.annotate([], ttl_s=0)
            return decision, ActionResult(ok=True, kind=kind, detail=T("anotações limpas", "annotations cleared", "anotaciones limpias"), ms=0)

        # Real actions (need an observation for coordinate mapping).
        if obs is None:
            return decision, ActionResult(ok=False, kind=kind, target=target, detail=T("sem observação atual", "no current observation", "sin observación actual"), ms=0)

        lane = self._lane(background)
        t_quiet0 = time.perf_counter()
        quiet_ok, quiet_detail = self._wait_human_quiet()
        if not quiet_ok:
            return decision, ActionResult(
                ok=False, kind=kind, target=target, detail=quiet_detail,
                ms=int((time.perf_counter() - t_quiet0) * 1000),
            )
        started = time.perf_counter()
        abort = self._abort_check(started)
        bg = lane != "foreground"
        own = lane == "own"
        isolated = own and not self._borrow_allowed()
        bg_keys = lane == "background" or isolated
        fg_hwnd = int(obs.foreground.hwnd) if obs.foreground else 0

        def check_input() -> None:
            if abort():
                raise InterruptedError(T("ação interrompida", "action interrupted", "acción interrumpida"))

        def check_pointer(x: int, y: int) -> None:
            check_input()
            hit = getattr(self.desktop, "point_on_target", None)
            if obs.pinned and callable(hit) and not hit(fg_hwnd, x, y):
                raise RuntimeError(T("alvo encoberto ou deslocado", "target covered or moved", "objetivo cubierto o movido"))

        try:
            ok, detail = True, ""
            check_input()
            match = getattr(self.desktop, "matches_target", None)
            if obs.pinned and kind not in ("focus", "open") and (
                not fg_hwnd or (callable(match) and not match(obs.foreground))
            ):
                if continuing_arrows and kind == "press" and getattr(self.desktop, "isolated", False):
                    from .batches import arrows_only, refresh_navigation

                    if arrows_only([cmd]):
                        # The previous key may have updated a counter during the quiet
                        # interval. We have not dispatched this key yet. Re-enter the
                        # policy gate once with the newly verified document.
                        fresh = refresh_navigation(self.desktop, obs)
                        check_input()
                        return self.execute(cmd, fresh, mode, allow_confirm=allow_confirm,
                                            background=background, request=request)
                raise RuntimeError(T("janela fixada mudou", "pinned window changed", "ventana fijada cambió"))
            if send is not None and (not self._match_send_target(cmd, obs, send) or not send_token or not self._send_guard.valid(send_token)):
                return self._send_denied(cmd, T("destino ou reserva de envio mudou; observe novamente", "send destination or reservation changed; observe again", "el destino o reserva de envío cambió; observa de nuevo"))
            check_input()
            if bg and obs.foreground and obs.foreground.class_name == "SALFRAME" and kind in (
                "click", "double", "right", "drag", "scroll", "type", "press"
            ):
                check_document = getattr(self.desktop, "check_document", None)
                if callable(check_document):
                    check_document(obs.foreground)
                    check_input()
            if kind == "move":
                sx, sy = self._resolve(obs, a)
                target = self._point_target(sx, sy)
                if bg:
                    if own or getattr(self.desktop, "mcp_pointer", None):
                        mw, mh = self._rect_dims(obs.element(int(a["ref"])) if "ref" in a else None)
                        self._emit_cursor(sx, sy, ms=self._cursor_move_ms(sx, sy, mw, mh))
                        detail = T("cursor próprio movido", "own cursor moved", "cursor propio movido")
                    else:
                        detail = T("background: cursor não movido", "background: cursor not moved", "background: cursor no movido")
                    move_background = getattr(self.desktop, "move_background", None)
                    if callable(move_background):
                        delivered = move_background(fg_hwnd, sx, sy, abort_check=abort)
                        if delivered is not None:
                            ok, detail = delivered
                else:
                    if self._own_cursor() or self._overlay_cursor_mode() == "always":
                        self._emit_cursor(sx, sy, ms=self._move_ms_for(sx, sy))
                    with self._agent_pointer_guard(check_input):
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
                if (el is None and bg and isolated and button == "left" and count == 1
                        and getattr(self.desktop, "requested_transport", None) == "auto"
                        and getattr(self.desktop, "transport", None) == "messages"
                        and not getattr(self.desktop, "_office", False)):
                    from .background import shared_chromium_window, state_pattern

                    # A pixel over a unique web control can use the same
                    # verified pattern as a reference. Never promote a canvas,
                    # an overlapping control or arbitrary text to a button.
                    web = shared_chromium_window(fg_hwnd)
                    hits = [e for e in obs.elements if e.rect[0] <= sx < e.rect[2]
                            and e.rect[1] <= sy < e.rect[3] and (state_pattern(e)
                            or web and e.enabled and not e.password and e.runtime_id
                            and e.role in {"ButtonControl", "HyperlinkControl"})]
                    if len(hits) == 1 and obs.element_at(float(a["x"]), float(a["y"])) is hits[0]:
                        el = hits[0]
                target = self._point_target(sx, sy, el)
                if bg or self._own_cursor() or self._overlay_cursor_mode() == "always":
                    tw, th = self._rect_dims(el)
                    self._emit_cursor(
                        sx, sy, ms=self._cursor_move_ms(sx, sy, tw, th), press=True
                    )
                dur = self._move_ms_for(sx, sy)
                if bg:
                    ok, bdetail = self.desktop.click_background(
                        fg_hwnd, sx, sy, button, count, element=el, abort_check=abort
                    )
                    if ok:
                        detail = bdetail
                    elif send is None and (self._bg_fallback() or own):
                        if own:
                            if isolated:
                                ok = False
                                detail = self._deferred(bdetail)
                            else:
                                check_pointer(sx, sy)
                                ok = self._borrow(
                                    lambda: self.desktop.click(sx, sy, button, count, 1, abort),
                                    action_point=(sx, sy), hwnd=fg_hwnd, abort=abort,
                                )
                                detail = ("cursor emprestado (fallback): " + bdetail) if ok else bdetail
                        else:
                            with self._agent_pointer_guard(check_input):
                                check_pointer(sx, sy)
                                ok = self.desktop.click(sx, sy, button, count, dur, abort)
                            detail = ("foreground (fallback): " + bdetail) if ok else bdetail
                    else:
                        detail = bdetail
                else:
                    with self._agent_pointer_guard(check_input):
                        check_pointer(sx, sy)
                        ok = self.desktop.click(sx, sy, button, count, dur, abort)
            elif kind == "drag":
                x1, y1 = self._resolve(obs, a, "x1", "y1")
                x2, y2 = self._resolve(obs, a, "x2", "y2")
                path = [(x1, y1)]
                continuous = "via" in a or "curve" in a
                if continuous:
                    child_path = bool(getattr(self.desktop, "session_target", None) and not bg
                                      and getattr(self.desktop, "session_input_guard", None))
                    if not (getattr(self.desktop, "isolated", False) or child_path) or len(a.get("via", ())) > 1022:
                        raise RuntimeError("stroke requer janela vinculada ou sessão isolada autorizada e até 1024 pontos")
                    if "curve" in a:
                        controls = a["curve"]
                        start = (a["x1"], a["y1"])
                        iw, ih = obs.image_size
                        if (not controls or tuple(controls[-1]) != (a["x2"], a["y2"])
                                or any(not (0 <= x < iw and 0 <= y < ih) for x, y in (start, *controls))):
                            raise ValueError("Curva fora da imagem observada")
                        # Flatten in physical coordinates, after scaling the model's image.
                        # The transport checks the entire sampled path before delivery.
                        cl, ct, cw, ch = obs.capture
                        def to_screen(point):
                            return cl + point[0] * cw / iw, ct + point[1] * ch / ih

                        path = cubic_path(to_screen(start), [to_screen(point) for point in controls])
                    else:
                        path.extend(obs.map_to_screen(x, y) for x, y in a["via"])
                if "curve" not in a:
                    path.append((x2, y2))
                target = {
                    "kind": "path", "x": x1, "y": y1, "x2": x2, "y2": y2,
                    "rect": [min(p[0] for p in path), min(p[1] for p in path),
                             max(p[0] for p in path), max(p[1] for p in path)],
                }
                dist = sum(math.dist(p, q) for p, q in zip(path, path[1:], strict=False))
                drag_ms = int(max(200, min(360, 170 + dist * 0.12)))
                prof_d = speed.resolve(self.config)
                lead_ms = max(20, int(round(90 * prof_d.move_pace)))
                path_ms = max(60, int(round(drag_ms * prof_d.drag_pace))) \
                    + max(0, int(getattr(prof_d, "drag_pause_ms", 0) or 0)) * 2
                show_path = bg or self._own_cursor() or self._overlay_cursor_mode() == "always"

                def _path() -> None:
                    if show_path:
                        self._emit_cursor_path(
                            path, ms=lead_ms + path_ms, lead_ms=lead_ms
                        )
                    else:
                        self._remember_cursor(float(x2), float(y2))

                if continuous:
                    _path()
                    ok, detail = self.desktop.stroke(fg_hwnd, path, abort_check=abort)
                elif bg:
                    ok, bdetail = self.desktop.drag_background(fg_hwnd, x1, y1, x2, y2, abort_check=abort)
                    if ok:
                        _path()
                        detail = bdetail
                    elif self._bg_fallback() or own:
                        if own:
                            if isolated:
                                ok = False
                                detail = self._deferred(bdetail)
                            else:
                                _path()
                                check_pointer(x1, y1)
                                ok = self._borrow(
                                    lambda: self.desktop.drag(x1, y1, x2, y2, drag_ms, abort),
                                    action_point=(x2, y2), hwnd=fg_hwnd, abort=abort,
                                )
                                detail = ("cursor emprestado (fallback): " + bdetail) if ok else bdetail
                        else:
                            with self._agent_pointer_guard(check_input):
                                check_pointer(x1, y1)
                                ok = self.desktop.drag(x1, y1, x2, y2, drag_ms, abort)
                            if ok:
                                _path()
                            detail = ("foreground (fallback): " + bdetail) if ok else bdetail
                    else:
                        detail = bdetail
                else:
                    _path()
                    with self._agent_pointer_guard(check_input):
                        check_pointer(x1, y1)
                        ok = self.desktop.drag(x1, y1, x2, y2, drag_ms, abort)
            elif kind == "scroll":
                sx, sy = obs.map_to_screen(float(a.get("x", 0)), float(a.get("y", 0)))
                dx, dy = int(a.get("dx", 0)), int(a.get("dy", 0))
                target = {"kind": "point", "x": sx, "y": sy, "dx": dx, "dy": dy}

                def scroll():
                    guarded = getattr(self.desktop, "scroll_guarded", None)
                    if callable(guarded):
                        guarded(sx, sy, dx, dy, abort)
                    else:
                        check_input()
                        self.desktop.scroll(sx, sy, dx, dy)

                if bg:
                    if own or getattr(self.desktop, "mcp_pointer", None):
                        self._emit_cursor(sx, sy, ms=self._cursor_move_ms(sx, sy))

                    def dispatch_scroll():
                        check_input()
                        send = getattr(self.desktop, "scroll_background_guarded", None)
                        if callable(send):
                            return send(fg_hwnd, sx, sy, dx, dy, abort)
                        return self.desktop.scroll_background(fg_hwnd, sx, sy, dx, dy)

                    verify = getattr(self.desktop, "shared_input_locked", False) or (
                        getattr(self.desktop, "isolated", False)
                        and getattr(self.desktop, "transport", None) == "messages"
                    )
                    if verify:
                        from .action_effect import verified_scroll

                        ok, bdetail = verified_scroll(
                            self.desktop, obs.foreground, sx, sy, dx, dy, check_input, dispatch_scroll
                        )
                    else:
                        ok, bdetail = dispatch_scroll()
                    if not verify and not ok and (self._bg_fallback() or own):
                        if own:
                            if isolated:
                                ok = False
                                bdetail = self._deferred(bdetail)
                            else:
                                check_pointer(sx, sy)
                                self._borrow(
                                    scroll, action_point=(sx, sy), hwnd=fg_hwnd, abort=abort
                                )
                                bdetail = T("cursor emprestado (fallback): ", "borrowed cursor (fallback): ", "cursor prestado (fallback): ") + bdetail
                                ok = True
                        else:
                            with self._agent_pointer_guard(check_input):
                                check_pointer(sx, sy)
                                scroll()
                            bdetail = T("foreground (fallback): ", "foreground (fallback): ", "foreground (fallback): ") + bdetail
                            ok = True
                    detail = f"scroll dx={dx} dy={dy}" + (f" — {bdetail}" if bdetail else "")
                else:
                    if self._own_cursor() or self._overlay_cursor_mode() == "always":
                        self._emit_cursor(sx, sy, ms=self._cursor_move_ms(sx, sy))
                    with self._agent_pointer_guard(check_input):
                        check_pointer(sx, sy)
                        scroll()
                    detail = f"scroll dx={dx} dy={dy}"
            elif kind == "type":
                text = str(a.get("text", ""))
                prof = speed.resolve(self.config)
                try:
                    base_interval_ms = max(1, int(self.config.get("safety.type_interval_ms", 12) or 12))
                except Exception:
                    base_interval_ms = 12
                interval_s = max(1, int(round(base_interval_ms * prof.type_scale))) / 1000.0
                el = None
                if "ref" in a:
                    el = obs.element(int(a["ref"]))
                    if el is None or not self.desktop.validate_element(fg_hwnd, el):
                        return decision, ActionResult(ok=False, kind=kind, detail=T(f"elemento #{a['ref']} mudou antes de agir", f"element #{a['ref']} changed before acting", f"el elemento #{a['ref']} cambió antes de actuar"), ms=0)
                    if bg or self._overlay_cursor_mode() == "always":
                        tw, th = self._rect_dims(el)
                        self._emit_cursor(*el.center, ms=self._cursor_move_ms(*el.center, tw, th))
                point = el.center if el else self.desktop.cursor_pos()
                target = self._point_target(*point, el, text=text)
                check_focus = getattr(self.desktop, "check_typing_focus", None)
                if el is None and callable(check_focus):
                    check_focus(fg_hwnd, None)
                    check_input()
                if el is None and bg_keys:
                    self._keyboard_cursor(obs)
                co_work = self._co_work(obs)
                attempt_bg = bg_keys or (own and co_work and self.config.get("desktop.background_typing", True))
                chars = T(f"{len(text)} caracteres", f"{len(text)} characters", f"{len(text)} caracteres")
                if attempt_bg:
                    ok, detail = self.desktop.type_background(fg_hwnd, text, element=el, abort_check=abort)
                    if ok:
                        detail = chars + (f" · {detail}" if detail else "")
                        if own:
                            detail += T(" (sem roubar foco)", " (no focus steal)", " (sin robar foco)")
                if not ok and isolated:
                    detail = self._deferred(detail)
                elif not attempt_bg or (send is None and not ok and (own or self._bg_fallback())):
                    check_input()
                    ok = True
                    if el is not None:
                        ok = False
                        if own:
                            ok, detail = self.desktop.click_background(
                                fg_hwnd, *point, "left", 1, element=el, abort_check=abort
                            )
                        if not ok:
                            check_pointer(*point)
                            if own:
                                ok = self._borrow(
                                    lambda: self.desktop.click(*point, "left", 1, 1, abort),
                                    action_point=point, hwnd=fg_hwnd, abort=abort,
                                )
                            else:
                                with self._agent_pointer_guard(check_input):
                                    ok = self.desktop.click(*point, "left", 1, self._move_ms_for(*point), abort)
                            detail = "" if ok else T("clique interrompido", "click interrupted", "clic interrumpido")
                    if ok:
                        with self._keyboard_target(fg_hwnd, abort, activate=own, restore=co_work) as stop:
                            def typing_stopped() -> bool:
                                if stop():
                                    return True
                                if callable(check_focus):
                                    check_focus(fg_hwnd, el)
                                return stop()

                            if typing_stopped():
                                raise InterruptedError()
                            sent = self.desktop.type_text(text, interval_s=interval_s, abort_check=typing_stopped)
                        sent_n = int(sent) if sent is not None else len(text)
                        ok = sent_n >= len(text)
                        if own and el:
                            chars += T(" · foco: ", " · focus: ", " · foco: ") + (detail or "cursor")
                        detail = chars if ok else T(
                            f"digitação interrompida após {sent_n} de {len(text)} caracteres",
                            f"typing interrupted after {sent_n} of {len(text)} characters",
                            f"escritura interrumpida tras {sent_n} de {len(text)} caracteres",
                        )
                        if ok and bg_keys:
                            detail += " — foreground (fallback)"
            elif kind == "press":
                keys = str(a.get("keys", ""))
                target = self._point_target(*self.desktop.cursor_pos(), text=keys)
                if bg_keys:
                    self._keyboard_cursor(obs)
                    ok, detail = self.desktop.press_background(fg_hwnd, keys, abort_check=abort)
                if not ok and isolated:
                    detail = self._deferred(detail)
                elif not bg_keys or (send is None and not ok and self._bg_fallback()):
                    with self._keyboard_target(fg_hwnd, abort, activate=own, restore=self._co_work(obs)) as stop:
                        guarded = getattr(self.desktop, "press_guarded", None)
                        if callable(guarded):
                            guarded(keys, stop)
                        else:
                            self.desktop.press(keys)
                    ok = True
                    detail = "foreground (fallback): " + keys if bg_keys else keys
            elif kind == "focus":
                target_win = None
                if "ref" in a:
                    ok = self.desktop.focus_hwnd(fg_hwnd) if fg_hwnd else False
                    if obs.foreground is not None:
                        l, t, r, b = obs.foreground.rect
                        target = {"kind": "rect", "rect": [l, t, r, b], "label": obs.foreground.title[:60]}
                        target_win = obs.foreground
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
                        target_win = target_w
                if ok and target_win is not None:
                    target["hwnd"] = target_win.hwnd
                    self._pin_after_focus(target_win)
                detail = detail or "foco"
            elif kind == "open":
                requested = str(a.get("target", ""))
                co_work = self._co_work(obs)
                previous = self.desktop.list_windows(60)
                before_ids = {w.hwnd for w in previous}
                if obs.human_foreground:
                    before_ids.add(obs.human_foreground.hwnd)
                before_ids.add(fg_hwnd)
                check_input()
                ok, detail = self.desktop.open(requested)
                if ok:
                    # A truncated snapshot cannot prove that the candidate is new.
                    hwnd = self._pin_after_open(before_ids, requested, abort) if len(previous) < 60 else 0
                    if hwnd:
                        target = {"window_verified": True, "hwnd": hwnd}
                    elif co_work or self._co_work(obs):
                        ok = False
                        detail = T(
                            "abertura solicitada, nova janela não verificada",
                            "launch requested, new window not verified",
                            "apertura solicitada, nueva ventana sin verificar",
                        )
            else:
                ok, detail = False, T(f"comando não suportado: {kind}", f"unsupported command: {kind}", f"comando no soportado: {kind}")
            if not ok and not detail:
                detail = T("ação interrompida (entrada física do usuário ou alvo não respondeu)", "action interrupted (physical user input or target did not respond)", "acción interrumpida (entrada física del usuario o el objetivo no respondió)")
        except TypingBlocked as exc:
            reason = (
                T("campo de senha: digitação bloqueada", "password field: typing blocked", "campo de contraseña: escritura bloqueada")
                if exc.password else
                T("campo em foco mudou", "focused field changed", "el campo enfocado cambió")
            )
            return PolicyDecision(Verdict.DENY, reason, "high"), ActionResult(
                ok=False, kind=kind, denied=True, detail=reason, ms=int((time.perf_counter() - t0) * 1000),
            )
        except InterruptedError:
            ok, detail = False, T("ação interrompida", "action interrupted", "acción interrumpida")
        except Exception as exc:
            ok, detail = False, T(f"erro ao executar {kind}: {exc}", f"error running {kind}: {exc}", f"error al ejecutar {kind}: {exc}")
        ms = int((time.perf_counter() - t0) * 1000)
        # Track typed bursts (same window, 3 min) so Enter/alt+s after composing asks for review.
        if kind == "type":
            if send is not None:
                self._reset_typed()
            elif ok:
                if self._typed_burst and self._typed_hwnd is not None and fg_hwnd and int(self._typed_hwnd) != int(fg_hwnd):
                    self._typed_burst = ""
                if not self._typed_burst:
                    self._typed_hwnd = fg_hwnd
                self._typed_burst += str(a.get("text", ""))
                self._typed_ts = time.time()
        elif kind in ("click", "double", "right", "drag", "scroll", "focus", "open", "press"):
            self._reset_typed()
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

    # -- guide mode: automatic section highlights -----------------------------
    def _guide_request_for(self, cmd: Command, obs: Observation | None, request: str | None) -> str:
        """Request text to rank guide highlights: explicit arg > guide_request > command target/text."""
        if request is not None and str(request).strip():
            return str(request)
        stored = getattr(self, "guide_request", "")
        if stored and str(stored).strip():
            return str(stored)
        a = cmd.args
        parts: list[str] = []
        if cmd.kind in ("callout", "say"):
            parts.append(str(a.get("text") or a.get("label") or ""))
        if "ref" in a and obs is not None:
            try:
                el = obs.element(int(a["ref"]))
            except (TypeError, ValueError):
                el = None
            if el is not None:
                parts.append(f"{el.name} {el.role}")
        elif obs is not None and "x" in a and "y" in a:
            try:
                el = obs.element_at(float(a["x"]), float(a["y"]))
            except (TypeError, ValueError):
                el = None
            if el is not None:
                parts.append(f"{el.name} {el.role}")
        return " ".join(p for p in parts if p).strip()

    def _emit_guide_highlights(self, cmd: Command, obs: Observation | None, request: str | None) -> None:
        """Guide mode only: auto-highlight the elements relevant to the request (annotation only).

        Never touches desktop input: it only pushes rect items through the HUD/AnnotationLayer.
        One emission per (observation, request) so a multi-line guide batch never stacks rects.
        """
        if obs is None or cmd.kind in ("done", "fail", "wait"):
            return
        text = self._guide_request_for(cmd, obs, request)
        key = " ".join(_guide_tokens(text))
        if not key:
            return
        last = self._guide_last
        if last is not None and last[0] is obs and last[1] == key:
            return
        self._guide_last = (obs, key)
        try:
            items = guide_highlight_items(text, obs)
        except Exception:
            items = []
        if not items:
            return
        try:
            self.hud.annotate(items, ttl_s=GUIDE_HIGHLIGHT_TTL_S)
        except Exception:
            pass
