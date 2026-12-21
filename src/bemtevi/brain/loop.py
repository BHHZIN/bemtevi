"""The Dive loop: stream planner lines → safety gate → execute → observe → repeat."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable, Iterator
from typing import Any

from ..config import Config
from ..core.executor import Executor, progress_text
from ..core.grammar import InstantGrammar, parse_line
from ..core.journal import RunJournal
from ..core.policy import ACTION_KINDS, ANNOTATION_KINDS
from ..core.screen import image_diff_score
from ..core.stream import compose_strip
from ..core.types import (
    ActionResult,
    Command,
    CommandParseError,
    Mode,
    Observation,
    PolicyDecision,
    Verdict,
    format_command,
)
from .decider import BaseDecider, LocalDecider
from .prompts import build_turn_messages
from .providers.base import ChatProvider, ProviderError

GUARDED_KINDS = {"click", "double", "right"}
REACTIVE_KINDS = {"click", "double", "right", "drag", "open", "focus"}


def iter_stream_lines(chunks: Iterable[str]) -> Iterator[str]:
    """Turn arbitrary text deltas into complete lines as soon as a newline arrives."""
    buf = ""
    for chunk in chunks:
        if not chunk:
            continue
        buf += str(chunk)
        while True:
            idx = buf.find("\n")
            if idx < 0:
                break
            line = buf[:idx]
            buf = buf[idx + 1 :]
            yield line
    if buf.strip():
        yield buf


class DiveRunner:
    def __init__(
        self,
        goal: str,
        *,
        desktop,
        executor: Executor,
        config: Config,
        mode: Mode = Mode.REVIEW,
        provider: ChatProvider | None = None,
        decider: BaseDecider | None = None,
        journal: RunJournal | None = None,
        hud=None,
        max_turns: int | None = None,
        max_lines: int | None = None,
        private: bool | None = None,
        instant_grammar: InstantGrammar | None = None,
        instant_commands: list[Command] | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        context: list[str] | None = None,
        reactive: bool | None = None,
        background_mode: bool | None = None,
    ):
        self.goal = (goal or "").strip()
        self.instant_commands = instant_commands
        self.on_event = on_event
        self.context = list(context or [])
        self.reactive = bool(config.get("planner.reactive", True)) if reactive is None else bool(reactive)
        self.background_mode = background_mode
        self._change_threshold = float(config.get("planner.change_threshold", 0.03) or 0.03)
        self.desktop = desktop
        self.executor = executor
        self.config = config
        self.mode = mode
        self.provider = provider
        self.decider = decider or LocalDecider()
        self.journal = journal
        self.hud = hud or executor.hud
        self.max_turns = int(max_turns or config.get("planner.max_turns", 12))
        self.max_lines = int(max_lines or config.get("planner.max_lines_per_turn", 14))
        self.private = bool(config.get("safety.private", False)) if private is None else bool(private)
        self.instant_grammar = instant_grammar

        self.history: list[str] = []
        self.say_lines: list[str] = []
        self.status = "pending"
        self.summary = ""
        self.turns_used = 0
        self.command_count = 0
        self.stop_event = threading.Event()
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._updates: list[str] = []
        self._repeat: dict[str, int] = {}
        self._frame_count = 0
        self._started_at = 0.0
        self._started_mono = 0.0
        self._paused = threading.Event()
        self._pause_reason = ""
        self._force_obs = False
        self._pending_strip: bytes | None = None
        self._pending_strip_note = ""
        self.takeover_count = 0

    # -- control -------------------------------------------------------------
    def inject_user_update(self, text: str) -> None:
        t = (text or "").strip()
        if not t:
            return
        with self._lock:
            self._updates.append(t)
        self._wake.set()

    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    def pause(self, reason: str = "physical_input") -> bool:
        """User took over (physical mouse/keyboard): freeze the plan and wait; never counts as failure."""
        if self.stop_event.is_set() or self.status not in ("running", "pending"):
            return False
        first = not self._paused.is_set()
        self._pause_reason = str(reason or "physical_input")[:80]
        self._paused.set()
        if first:
            self.takeover_count += 1
            self._emit("takeover", paused=True, reason=self._pause_reason)
            if self.journal:
                try:
                    self.journal.add("takeover", paused=True, reason=self._pause_reason, turn=self.turns_used)
                except Exception:
                    pass
        return first

    def resume(self) -> bool:
        if not self._paused.is_set():
            return False
        self._paused.clear()
        self._force_obs = True
        self.inject_user_update(
            "o usuário assumiu o controle e devolveu; reobserve a tela (o que mudou foi feito por ele) e continue de onde faz sentido"
        )
        self._emit("takeover", paused=False)
        if self.journal:
            try:
                self.journal.add("takeover", paused=False, reason=self._pause_reason, turn=self.turns_used)
            except Exception:
                pass
        return True

    def _wait_if_paused(self) -> bool:
        """Block while paused (polling keeps stop responsive). True when it was paused and resumed."""
        if not self._paused.is_set():
            return False
        while self._paused.is_set() and not self.stop_event.is_set():
            self.stop_event.wait(0.05)
        return not self.stop_event.is_set()

    def _limit_reason(self) -> str:
        """Deterministic budget guard (safety.max_actions / safety.max_runtime_s)."""
        try:
            cap = int(self.config.get("safety.max_actions", 60) or 0)
        except Exception:
            cap = 60
        if cap and self.command_count >= cap:
            return f"limite de segurança: máximo de {cap} ações por tarefa atingido"
        try:
            rt = float(self.config.get("safety.max_runtime_s", 600) or 0)
        except Exception:
            rt = 600.0
        if rt and self._started_mono and (time.perf_counter() - self._started_mono) > rt:
            return f"limite de segurança: tempo máximo de {rt:.0f}s por tarefa atingido"
        return ""

    def stop(self) -> None:
        self.stop_event.set()
        self._paused.clear()
        self._wake.set()

    @property
    def running(self) -> bool:
        return self.status == "running"

    def _drain_updates(self) -> list[str]:
        with self._lock:
            ups = list(self._updates)
            self._updates.clear()
        return ups

    # -- observation helpers -------------------------------------------------
    def _observe(self, include_image: bool = True, include_elements: bool = True) -> Observation:
        cap = self.config
        return self.desktop.observe(
            private=self.private,
            include_image=include_image,
            include_elements=include_elements,
            max_width=int(cap.get("capture.max_width", 1280)),
            max_elements=int(cap.get("capture.max_elements", 120)),
        )

    def _save_frame(self, obs: Observation) -> str:
        """Optionally store a small JPEG per observation (console.store_frames = true) for real-frame replay."""
        if not obs.image or not bool(self.config.get("console.store_frames", False)) or not self.journal:
            return ""
        try:
            limit = int(self.config.get("console.max_frames", 120) or 120)
            if self._frame_count >= limit:
                return ""
            data = obs.image
            width = int(self.config.get("console.frame_width", 640) or 640)
            if width and obs.image_size[0] > width:
                import io

                from PIL import Image

                im = Image.open(io.BytesIO(obs.image)).convert("RGB")
                nh = max(1, round(im.height * width / max(1, im.width)))
                buf = io.BytesIO()
                im.resize((width, nh), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=68)
                data = buf.getvalue()
            frames_dir = self.journal.run_dir / "frames"
            frames_dir.mkdir(parents=True, exist_ok=True)
            name = f"frame_{self._frame_count + 1:04d}.jpg"
            (frames_dir / name).write_bytes(data)
            self._frame_count += 1
            return f"frames/{name}"
        except Exception:
            return ""

    def _log_obs(self, obs: Observation, turn: int) -> None:
        frame = self._save_frame(obs)
        if not self.journal:
            return
        self.journal.add(
            "observation",
            turn=turn,
            capture_ms=obs.capture_ms,
            uia_ms=obs.uia_ms,
            image_bytes=len(obs.image or b""),
            elements=len(obs.elements),
            foreground=(obs.foreground.process if obs.foreground else ""),
            foreground_title=(obs.foreground.title[:120] if obs.foreground else ""),
            private=obs.private,
            monitor=list(obs.monitor),
            capture=list(obs.capture),
            image_size=list(obs.image_size),
            frame=frame,
        )

    def _speak(self, text: str) -> None:
        if not text or not self.config.get("voice.speak_replies", False):
            return
        try:
            from ..voice.tts import speak

            speak(text)
        except Exception:
            pass

    # -- command execution ---------------------------------------------------
    def _history_line(self, raw: str, cmd: Command, decision: PolicyDecision, result: ActionResult) -> str:
        if result.dry_run:
            state = f"dry-run: {result.detail}"
        elif result.denied:
            state = f"DENIED: {result.detail}"
        elif result.ok:
            state = f"ok ({result.ms}ms)" + (f" {result.detail}" if result.detail else "")
        else:
            state = f"FAILED: {result.detail}"
        return f"- {raw[:160]} -> {state}"

    def _execute(self, cmd: Command, obs: Observation, turn: int) -> tuple[PolicyDecision, ActionResult]:
        if cmd.kind in GUARDED_KINDS:
            key = format_command(cmd)
            n = self._repeat.get(key, 0) + 1
            self._repeat[key] = n
            limit = int(self.config.get("safety.repeat_click_limit", 3))
            if n > limit:
                dec = PolicyDecision(Verdict.DENY, f"repetição bloqueada ({limit}x o mesmo clique); tente outro caminho", "medium")
                return dec, ActionResult(ok=False, kind=cmd.kind, detail=dec.reason, denied=True, ms=0)
        return self.executor.execute(cmd, obs, self.mode, allow_confirm=True, background=self.background_mode)

    def _quick_observe(self):
        """Cheap low-res capture for screen-change detection (no UIA, no full-size JPEG)."""
        try:
            return self.desktop.observe(private=self.private, include_image=True, include_elements=False, max_width=480)
        except Exception:
            return None

    def _emit(self, event_type: str, **fields: Any) -> None:
        """Best-effort UI callback (popup chat). Never breaks the loop."""
        cb = self.on_event
        if cb is None:
            return
        try:
            cb({"type": event_type, **fields})
        except Exception:
            pass

    def _emit_action(self, raw: str, cmd: Command, result: ActionResult) -> None:
        if cmd.kind in ("wait", "done", "fail", "point", "circle", "highlight", "callout", "clear"):
            return
        self._emit(
            "action", raw=raw[:140], kind=cmd.kind, ok=result.ok, denied=result.denied,
            dry_run=result.dry_run, detail=result.detail, ms=result.ms,
        )

    # -- instant commands (no model) -----------------------------------------
    def _run_instant(self, cmds: list[Command], obs: Observation) -> dict[str, Any]:
        self.turns_used = 0
        status = "done"
        summary = "comando instantâneo"
        for cmd in cmds:
            if self.stop_event.is_set():
                status, summary = "stopped", "parado pelo usuário"
                break
            if cmd.kind in ACTION_KINDS:
                limit_hit = self._limit_reason()
                if limit_hit:
                    status, summary = "failed", limit_hit
                    if self.journal:
                        self.journal.add("limit", turn=0, reason=limit_hit, commands=self.command_count)
                    break
            # Instant grammar works in screen coordinates; the executor works in observation space.
            if "ref" not in cmd.args and "x" in cmd.args and "y" in cmd.args and cmd.kind in ("click", "double", "right", "move", "scroll"):
                ix, iy = obs.map_to_image(float(cmd.args["x"]), float(cmd.args["y"]))
                cmd = Command(cmd.kind, {**cmd.args, "x": ix, "y": iy}, cmd.raw)
            decision, result = self._execute(cmd, obs, 0)
            self.command_count += 1
            self.history.append(self._history_line(cmd.raw or format_command(cmd), cmd, decision, result))
            if self.journal:
                self.journal.add(
                    "command", turn=0, raw=(cmd.raw or format_command(cmd))[:300], kind=cmd.kind, args=cmd.args,
                    decision=decision.to_dict(), action=result.to_dict(),
                )
            if cmd.kind == "say":
                self.say_lines.append(str(cmd.args.get("text", "")))
                self._speak(str(cmd.args.get("text", "")))
                self._emit("say", text=str(cmd.args.get("text", "")))
            else:
                self._emit_action(cmd.raw or format_command(cmd), cmd, result)
            if cmd.kind == "fail" or (not result.ok and not result.dry_run):
                status, summary = "failed", result.detail or "comando falhou"
                break
        self.status, self.summary = status, summary
        return {"status": status, "summary": summary, "instant": True, "turns": 0}

    # -- main loop -----------------------------------------------------------
    def run(self) -> dict[str, Any]:
        self._started_at = time.perf_counter()
        self._started_mono = time.perf_counter()
        try:
            res = self._run_inner()
        except Exception as exc:  # pragma: no cover - defensive
            self.status = "failed"
            self.summary = f"erro inesperado: {type(exc).__name__}: {exc}"
            if self.journal:
                self.journal.add("error", message=self.summary[:500])
            res = {"status": self.status, "summary": self.summary, "error": self.summary}
        finally:
            self._finish()
        self._emit("done", status=res.get("status", self.status), summary=res.get("summary", self.summary))
        return res

    def _run_inner(self) -> dict[str, Any]:
        if not self.goal:
            self.status, self.summary = "failed", "objetivo vazio"
            return {"status": self.status, "summary": self.summary}
        self.status = "running"
        if self.hud:
            self.hud.status(f"bemtevi: {self.goal[:56]}", "working")

        obs = self._observe()
        self._log_obs(obs, 0)

        # 1) Instant grammar fast path (no model turn).
        instant_cmds = self.instant_commands
        if instant_cmds is None and self.instant_grammar is not None:
            try:
                instant_cmds = self.instant_grammar.match(
                    self.goal, pointer=self.desktop.cursor_pos(), screen_size=self.desktop.mon_rect()[2:4]
                )
            except Exception:
                instant_cmds = None
        if instant_cmds:
            return self._run_instant(instant_cmds, obs)

        if self.provider is None:
            self.status, self.summary = "failed", "nenhum modelo planejador configurado"
            return {"status": self.status, "summary": self.summary}

        if self.hud:
            self.hud.status("bemtevi está pensando…", "working")

        turn = 1
        completed = False
        while turn <= self.max_turns:
            if self.stop_event.is_set():
                self.status, self.summary = "stopped", "parado pelo usuário"
                break
            if self._paused.is_set():
                self._wait_if_paused()
                self._force_obs = True
                if self.stop_event.is_set():
                    self.status, self.summary = "stopped", "parado pelo usuário"
                    break
            if self._force_obs:
                self._force_obs = False
                obs = self._observe()
                self._log_obs(obs, turn)
            updates = self._drain_updates()
            if updates:
                self._wake.clear()
            extra_images = None
            motion_note = ""
            if self._pending_strip:
                extra_images = [self._pending_strip]
                motion_note = self._pending_strip_note or (
                    "MOTION STRIP anexado: 2 quadros lado a lado (esquerda = antes da ação, direita = agora). "
                    "Compare para ver o que mudou (barras de progresso, carregamento, diálogos). "
                    "Se ainda estiver mudando, prefira `wait 500` e reavaliar antes de concluir."
                )
                self._pending_strip = None
                self._pending_strip_note = ""
            messages = build_turn_messages(
                self.goal, turn, self.max_turns, self.mode.value, obs, self.history, updates, self.max_lines,
                context=self.context, extra_images=extra_images, motion_note=motion_note,
            )
            max_tokens = int(self.config.get("planner.max_tokens", 1200) or 1200)
            eff = self.config.get("planner.reasoning_effort", "") or None
            timeout_s = float(self.config.get("planner.timeout_s", 90) or 90)
            t_req = time.perf_counter()
            ttft_ms: int | None = None
            first_action_ms: int | None = None
            lines_count = 0
            usage: dict[str, Any] = {}
            baseline_img = obs.image
            stream = None
            try:
                stream = self.provider.stream_chat(
                    messages, max_tokens=max_tokens, reasoning_effort=eff, timeout_s=timeout_s
                )
                for raw_line in iter_stream_lines(stream):
                    if self.stop_event.is_set() or self._wake.is_set():
                        break
                    if self._paused.is_set():
                        self._wait_if_paused()
                        if self._paused.is_set() or self.stop_event.is_set():
                            break
                        self.history.append("- [usuário assumiu o controle; plano restante cancelado — reobservando]")
                        break
                    line = raw_line.strip().strip("`").strip()
                    if not line or line.startswith("```"):
                        continue
                    if ttft_ms is None:
                        ttft_ms = int((time.perf_counter() - t_req) * 1000)
                    lines_count += 1
                    if lines_count > self.max_lines:
                        self.history.append(f"- [limite de {self.max_lines} linhas do turno atingido; restante ignorado]")
                        break
                    try:
                        cmd = parse_line(line)
                    except CommandParseError as exc:
                        self.history.append(f"- INVALIDO {line[:120]!r} -> {exc}")
                        if self.journal:
                            self.journal.add(
                                "command", turn=turn, raw=line[:200], kind="?", decision={"verdict": "deny", "reason": "parse"},
                                action={"ok": False, "detail": f"parse: {exc}", "denied": False},
                            )
                        continue
                    if cmd.kind not in ("say", "wait") and first_action_ms is None:
                        first_action_ms = int((time.perf_counter() - t_req) * 1000)
                    if cmd.kind in ACTION_KINDS:
                        limit_hit = self._limit_reason()
                        if limit_hit:
                            self.status, self.summary = "failed", limit_hit
                            self.history.append(f"- LIMITE: {limit_hit}")
                            if self.journal:
                                self.journal.add("limit", turn=turn, reason=limit_hit, commands=self.command_count)
                            self._emit("error", text=limit_hit)
                            break
                    if self.hud and cmd.kind not in ("say", "done", "fail", "wait", "point", "circle", "highlight", "callout", "clear"):
                        self.hud.status(f"bemtevi: {progress_text(cmd, obs)[:70]}", "working")
                    decision, result = self._execute(cmd, obs, turn)
                    self.command_count += 1
                    self.history.append(self._history_line(line, cmd, decision, result))
                    if self.journal:
                        self.journal.add(
                            "command", turn=turn, raw=line[:300], kind=cmd.kind, args=cmd.args,
                            decision=decision.to_dict(), action=result.to_dict(),
                        )
                    if cmd.kind == "say":
                        text = str(cmd.args.get("text", ""))
                        self.say_lines.append(text)
                        self._speak(text)
                        if self.journal:
                            self.journal.add("say", turn=turn, text=text)
                        self._emit("say", text=text)
                    else:
                        self._emit_action(line, cmd, result)
                    if cmd.kind == "done":
                        text = str(cmd.args.get("text", "")) or "Concluído"
                        ok_done, why = True, ""
                        if self.decider is not None and getattr(self.decider, "name", "local") != "local":
                            ok_done, why = self.decider.verify_done(self.goal, text, obs)
                        if ok_done:
                            self.status, self.summary, completed = "done", text, True
                        else:
                            self.history.append(
                                f"- VERIFICAÇÃO: o objetivo ainda NÃO parece concluído ({why or 'sem evidência'}). "
                                "Continue e só use done quando estiver visivelmente feito."
                            )
                            self._emit("note", text=f"verificação: objetivo ainda não parece concluído ({why or 'sem evidência'}) — continuando")
                        break
                    if cmd.kind == "fail":
                        self.status = "failed"
                        self.summary = str(cmd.args.get("text", "")) or "tarefa falhou"
                        completed = True
                        break
                    # Reactive loop: stop the rest of this plan when an action failed/was denied or when
                    # the screen visibly changed (re-observe happens before the next turn).
                    if self.provider is not None and self.reactive and not result.dry_run:
                        if (result.denied or not result.ok) and cmd.kind not in ANNOTATION_KINDS:
                            self.history.append(f"- [replanejando: '{cmd.kind}' não foi executado ({result.detail[:80]})]")
                            break
                        if cmd.kind in REACTIVE_KINDS and result.ok and baseline_img and not self._wake.is_set():
                            quick = self._quick_observe()
                            if quick is not None and quick.image:
                                try:
                                    score = image_diff_score(baseline_img, quick.image)
                                except Exception:
                                    score = 0.0
                                baseline_img = quick.image
                                if score >= self._change_threshold:
                                    self.history.append(
                                        f"- [a tela mudou após '{line[:60]}' (Δ={score:.2f}); resto do plano cancelado — replanejando com a nova observação]"
                                    )
                                    if self.journal:
                                        self.journal.add("replan", turn=turn, reason="screen_changed", after=line[:120], score=score)
                                    if bool(self.config.get("planner.motion_strip", True)) and obs.image and quick.image:
                                        try:
                                            tile_w = int(self.config.get("planner.motion_strip_tile_w", 360) or 360)
                                            self._pending_strip = compose_strip(
                                                [obs.image, quick.image],
                                                labels=[f"antes · {line[:26]}", "agora"],
                                                tile_w=max(160, min(640, tile_w)),
                                                quality=64,
                                            )
                                            self._pending_strip_note = (
                                                f"MOTION STRIP anexado: ANTES (logo após '{line[:40]}') à esquerda e AGORA à direita "
                                                f"(Δ={score:.2f} da tela mudou). Compare os dois quadros; se algo ainda estiver "
                                                "carregando/mudando, use `wait 500` e reavalie antes de concluir."
                                            )
                                        except Exception:
                                            self._pending_strip = None
                                    break
                    if self._wake.is_set() and self._updates:
                        break  # barge-in: leave the stream and pick up the update next turn
            except ProviderError as exc:
                self.status = "failed"
                self.summary = f"erro do provedor: {exc}"
                self.history.append(f"- ERRO DO PROVEDOR: {exc}")
                if self.journal:
                    self.journal.add("error", turn=turn, message=str(exc)[:500])
                self._emit("error", text=self.summary)
            except Exception as exc:
                self.status = "failed"
                self.summary = f"erro inesperado: {type(exc).__name__}: {exc}"
                if self.journal:
                    self.journal.add("error", turn=turn, message=f"{type(exc).__name__}: {exc}"[:500])
                self._emit("error", text=self.summary)
            finally:
                if stream is not None and hasattr(stream, "close"):
                    try:
                        stream.close()
                    except Exception:
                        pass
                total_ms = int((time.perf_counter() - t_req) * 1000)
                usage = dict(getattr(self.provider, "last_stats", {}) or {})
                self.turns_used = turn
                if self.journal:
                    self.journal.add(
                        "planner_turn", turn=turn, ttft_ms=ttft_ms, total_ms=total_ms, first_action_ms=first_action_ms,
                        lines=lines_count, usage=usage.get("usage"), allowance=usage.get("allowance"),
                    )

            if self.stop_event.is_set():
                self.status, self.summary = "stopped", "parado pelo usuário"
                break
            if completed or self.status == "failed":
                break
            if turn >= self.max_turns:
                turn += 1
                break
            turn += 1
            # Fresh observation for the next turn.
            obs = self._observe()
            self._log_obs(obs, turn)

        if self.status == "running" or self.status == "pending":
            self.status = "failed"
            self.summary = self.summary or f"limite de {self.max_turns} turnos atingido sem concluir"
        if self.hud:
            if self.status == "done":
                self.hud.status(f"bemtevi: {self.summary[:70]}", "ok")
            elif self.status == "failed":
                self.hud.status(f"bemtevi: falhou — {self.summary[:60]}", "error")
            else:
                self.hud.status("bemtevi parado", "info")
        return {"status": self.status, "summary": self.summary, "turns": self.turns_used, "commands": self.command_count}

    def _finish(self) -> None:
        self._paused.clear()
        duration_ms = int((time.perf_counter() - self._started_at) * 1000) if self._started_at else 0
        if self.journal:
            try:
                self.journal.finish(
                    self.status,
                    summary=self.summary,
                    duration_ms=duration_ms,
                    turns=self.turns_used,
                    commands=self.command_count,
                )
            except Exception:
                pass
