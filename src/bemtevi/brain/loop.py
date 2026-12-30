"""The Dive loop: stream planner lines → safety gate → execute → observe → repeat."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from typing import Any

from ..config import Config
from ..core.executor import Executor, progress_text
from ..core.grammar import InstantGrammar, parse_line
from ..core.journal import RunJournal
from ..core.policy import ACTION_KINDS, SEND_BY_KEY_COMBOS, PolicyContext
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
from ..voice.steering import SpeechRevision
from .decider import BaseDecider, LocalDecider
from .prompts import build_turn_messages
from .providers.base import ChatProvider, ProviderError

GUARDED_KINDS = {"click", "double", "right"}
REACTIVE_KINDS = {"click", "double", "right", "drag", "open", "focus"}


def iter_stream_lines(chunks: Iterable[str], interrupted: Callable[[], bool] | None = None) -> Iterator[str]:
    """Turn arbitrary text deltas into complete lines as soon as a newline arrives."""
    buf = ""
    for chunk in chunks:
        if interrupted is not None and interrupted():
            return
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
    if buf.strip() and not (interrupted is not None and interrupted()):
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
        affinity: Any | None = None,
        voice_revision: SpeechRevision | None = None,
        prepare_provider: Callable[[], tuple[ChatProvider, BaseDecider]] | None = None,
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
        self.affinity = affinity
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
        self.agent_link = None
        self.agent_batch = None
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._updates: list[str] = []
        self._repeat: dict[str, int] = {}
        self._frame_count = 0
        self._started_at = 0.0
        self._started_mono = 0.0
        self._paused = threading.Event()
        self._pause_reason = ""
        self._sensitive: set[str] = set()
        self._pending_window: tuple[str, int, int] | None = None
        self.takeover_count = 0
        self._voice_revision = voice_revision
        self._voice_initial = voice_revision is not None and not voice_revision.final
        self._voice_pending = threading.Event()
        self._voice_interrupt = threading.Event()
        self._voice_deadline = 0.0
        self._voice_epoch = 0
        self._prepare_provider = prepare_provider
        if self._voice_initial:
            self._voice_pending.set()
            self._voice_deadline = time.monotonic() + 30

    # -- control -------------------------------------------------------------
    def inject_user_update(self, text: str) -> None:
        t = (text or "").strip()
        if not t:
            return
        with self._lock:
            self._updates.append(t)
            self._wake.set()

    @property
    def voice_pending(self) -> bool:
        return self._voice_initial

    @property
    def voice_interrupted(self) -> bool:
        """True while a spoken revision invalidates an executing batch."""
        return self._voice_interrupt.is_set()

    def steer_voice(self, revision: SpeechRevision) -> bool:
        """Keep only the newest hypothesis; execution waits for final text."""
        with self._lock:
            if self.stop_event.is_set() or self.status not in ("running", "pending"):
                return False
            current = self._voice_revision
            if self._voice_initial and current is not None and revision.utterance_id != current.utterance_id:
                return False
            if current is not None and (
                revision.utterance_id < current.utterance_id
                or (revision.utterance_id == current.utterance_id
                    and (current.final or revision.revision <= current.revision))
            ):
                return False
            self._voice_revision = revision
            self._voice_epoch += 1
            if self._voice_initial:
                self.goal = revision.text
            else:
                self._voice_interrupt.set()
                self._wake.set()
                if revision.final:
                    self._updates.append(revision.text)
            if revision.final:
                self._voice_pending.clear()
            else:
                self._voice_deadline = time.monotonic() + 30
                self._voice_pending.set()
            return True

    def cancel_voice(self, utterance_id: int) -> bool:
        """Release a superseded hypothesis; a provisional task has no prior goal."""
        with self._lock:
            current = self._voice_revision
            if current is None or current.utterance_id != utterance_id or current.final:
                return False
            self._voice_revision = replace(current, text="", final=True)
            self._voice_epoch += 1
            if self._voice_initial:
                self.stop_event.set()
            self._voice_pending.clear()
            return True

    def _wait_voice(self) -> None:
        while self._voice_pending.is_set() and not self.stop_event.is_set():
            if time.monotonic() >= self._voice_deadline:
                self.stop_event.set()
                break
            self.stop_event.wait(.05)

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
        self.inject_user_update(
            "o usuário assumiu o controle e devolveu; reobserve a tela (o que mudou foi feito por ele) e continue de onde faz sentido"
        )
        self._paused.clear()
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
            if not self._voice_pending.is_set():
                self._wake.clear()
                self._voice_interrupt.clear()
        return ups

    # -- observation helpers -------------------------------------------------
    def _observe(self, include_image: bool = True, include_elements: bool = True) -> Observation:
        cap = self.config
        kw = dict(
            private=self.private,
            include_image=include_image,
            include_elements=include_elements,
            max_width=int(cap.get("capture.max_width", 1280)),
            max_elements=int(cap.get("capture.max_elements", 120)),
        )
        if self.affinity is not None:
            from ..core.affinity import observe_with_affinity

            obs = observe_with_affinity(self.desktop, self.affinity, task_active=True, **kw)
        else:
            obs = self.desktop.observe(**kw)
        if self.agent_batch is not None:
            self.agent_link.check_target(self.agent_batch, obs)
        return obs

    def _save_frame(self, obs: Observation) -> str:
        """Optionally store a small JPEG per observation (console.store_frames = true) for real-frame replay."""
        if self.private or obs.private or not obs.image or not bool(self.config.get("console.store_frames", False)) or not self.journal:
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
        if result.denied:
            state = f"DENIED: {result.detail}"
        elif result.dry_run and result.ok:
            state = f"dry-run: {result.detail}"
        elif result.ok:
            state = f"ok ({result.ms}ms)" + (f" {result.detail}" if result.detail else "")
        else:
            state = f"FAILED: {result.detail}"
        return f"- {raw[:160]} -> {state}"

    def _execute(self, cmd: Command, obs: Observation, turn: int) -> tuple[PolicyDecision, ActionResult]:
        signature = format_command(cmd)
        if cmd.kind == "press":
            signature = signature.lower().replace(" ", "")
        if cmd.kind in GUARDED_KINDS:
            # A coordinate and an element reference can denote the same button.
            a = cmd.args
            el = obs.element(a["ref"]) if "ref" in a else obs.element_at(a["x"], a["y"])
            if el and el.name:
                signature = f"button:{el.name.casefold()}"
        if signature in self._sensitive:
            dec = PolicyDecision(Verdict.DENY, "ação sensível já realizada nesta tarefa", "high")
            return dec, ActionResult(False, cmd.kind, dec.reason, denied=True)
        if cmd.kind in GUARDED_KINDS:
            key = f"{cmd.kind} #{cmd.args['ref']}" if "ref" in cmd.args else format_command(cmd)
            n = self._repeat.get(key, 0) + 1
            self._repeat[key] = n
            limit = int(self.config.get("safety.repeat_click_limit", 3))
            if n > limit:
                dec = PolicyDecision(Verdict.DENY, f"repetição bloqueada ({limit}x o mesmo clique); tente outro caminho", "medium")
                return dec, ActionResult(ok=False, kind=cmd.kind, detail=dec.reason, denied=True, ms=0)
        sensitive = False
        if self.mode == Mode.AUTO and cmd.kind in ACTION_KINDS:
            # Auto skips soft confirmations. Only submit shortcuts need recent typing context.
            ctx = PolicyContext(observation=obs)
            if cmd.kind == "press" and str(cmd.args.get("keys", "")).lower().replace(" ", "") in SEND_BY_KEY_COMBOS:
                ctx = self.executor.context(obs, Mode.REVIEW)
            sensitive = self.executor.policy.evaluate(cmd, ctx).verdict == Verdict.CONFIRM
        if self.agent_batch is not None:
            self.agent_link.verify(self.agent_batch, obs)
        decision, result = self.executor.execute(cmd, obs, self.mode, allow_confirm=True, background=self.background_mode)
        if self.agent_batch is not None:
            self.agent_batch.progress(cmd.kind)
        if result.ok and not result.denied and not result.dry_run:
            if cmd.kind in ACTION_KINDS:
                self._pending_window = None
            elif cmd.kind == "wait" and self._pending_window:
                kind, hwnd, _ = self._pending_window
                self._pending_window = (kind, hwnd, turn)
            if sensitive or decision.verdict == Verdict.CONFIRM or cmd.kind == "open":
                self._sensitive.add(signature)
            if cmd.kind in ("open", "focus"):
                target = result.target or {}
                verified = target.get("window_verified", cmd.kind == "focus") is True
                hwnd = target.get("hwnd") if verified else 0
                if type(hwnd) is not int:
                    hwnd = 0
                self._pending_window = (cmd.kind, hwnd, turn)
        return decision, result

    def _window_observation(self, obs: Observation, turn: int) -> Observation | None:
        """Only a fresh snapshot of the executor's destination may authorize further input."""
        if not self._pending_window:
            return obs
        kind, expected, origin = self._pending_window
        if expected > 0:
            # A new planner turn already observed the desktop. Instant batches use turn zero.
            if origin == turn:
                obs = self._observe(include_image=bool(obs.image))
                self._log_obs(obs, turn)
            if obs.foreground and obs.foreground.hwnd == expected:
                return obs
        self.summary = f"janela de destino não verificada após {kind}, ações restantes canceladas"
        self.history.append(f"- {self.summary}")
        self._emit("error", text=self.summary)
        return None

    def _interrupted(self) -> bool:
        return self.stop_event.is_set() or self.paused or self._wake.is_set() or self._voice_pending.is_set()

    def _motion(self, before: bytes, after: bytes, line: str, score: float):
        try:
            width = int(self.config.get("planner.motion_strip_tile_w", 360) or 360)
            strip = compose_strip(
                [before, after], labels=[f"antes · {line[:26]}", "agora"],
                tile_w=max(160, min(640, width)), quality=64,
            )
            return [strip], f"MOTION STRIP anexado: antes de '{line[:40]}' à esquerda e agora à direita (Δ={score:.2f})."
        except Exception:
            return None, ""

    def _quick_observe(self):
        """Cheap low-res capture for screen-change detection (no UIA, no full-size JPEG)."""
        try:
            from ..core.affinity import observe_with_affinity

            kw = dict(private=self.private, include_image=True, include_elements=False, max_width=480)
            if self.affinity is not None:
                return observe_with_affinity(self.desktop, self.affinity, task_active=True, **kw)
            return self.desktop.observe(**kw)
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
        if cmd.kind == "type":
            raw = "type [texto omitido]"
        self._emit(
            "action", raw=raw[:140], kind=cmd.kind, ok=result.ok, denied=result.denied,
            dry_run=result.dry_run, detail="" if cmd.kind == "type" and result.dry_run else result.detail, ms=result.ms,
        )

    # -- instant commands (no model) -----------------------------------------
    def _run_instant(self, cmds: list[Command], obs: Observation) -> dict[str, Any]:
        self.turns_used = 0
        status = "done"
        summary = "comando instantâneo"
        for cmd in cmds:
            if self._interrupted():
                status, summary = "stopped", "parado pelo usuário"
                break
            if cmd.kind in ACTION_KINDS:
                limit_hit = self._limit_reason()
                if limit_hit:
                    status, summary = "failed", limit_hit
                    if self.journal:
                        self.journal.add("limit", turn=0, reason=limit_hit, commands=self.command_count)
                    break
                obs = self._window_observation(obs, 0)
                if obs is None:
                    status, summary = "failed", self.summary
                    break
                if self._interrupted():
                    status, summary = "stopped", "parado pelo usuário"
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
            if cmd.kind == "say" and result.ok and not result.denied:
                self.say_lines.append(str(cmd.args.get("text", "")))
                self._speak(str(cmd.args.get("text", "")))
                self._emit("say", text=str(cmd.args.get("text", "")))
            else:
                self._emit_action(cmd.raw or format_command(cmd), cmd, result)
            if cmd.kind == "fail" or result.denied or not result.ok:
                status, summary = "failed", result.detail or "comando falhou"
                break
        if self._interrupted():
            status, summary = "stopped", "parado pelo usuário"
        self.status, self.summary = status, summary
        return {"status": status, "summary": summary, "instant": True, "turns": 0}

    # -- main loop -----------------------------------------------------------
    def run(self) -> dict[str, Any]:
        self._started_at = time.perf_counter()
        self._started_mono = time.perf_counter()
        try:
            if self.agent_link is None:
                res = self._run_inner()
            else:
                with self.agent_link.task_scope(self):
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
        if self._voice_initial:
            self._wait_voice()
            self._wait_if_paused()
            if self.stop_event.is_set():
                self.status, self.summary = "stopped", "parado pelo usuário"
                return {"status": self.status, "summary": self.summary}
            self._voice_initial = False
            if self.journal:
                self.journal.meta["goal"] = self.goal
                self.journal.meta["label"] = self.goal[:40]
                self.journal.add("voice_final", goal=self.goal)
        if self.hud:
            self.hud.status(f"bemtevi: {self.goal[:56]}", "working")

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
            if self.journal:
                self.journal.meta["planner"] = "instant"
            # Preserve geometry, protected-field checks and opt-in frame replay.
            obs = self._observe(include_image=self.private or bool(self.journal and self.config.get("console.store_frames", False)))
            self._log_obs(obs, 0)
            return self._run_instant(instant_cmds, obs)

        if self.provider is None and self._prepare_provider is not None:
            try:
                self.provider, self.decider = self._prepare_provider()
            except Exception as exc:
                self.status, self.summary = "failed", str(exc)
                return {"status": self.status, "summary": self.summary}
        if self.provider is None:
            self.status, self.summary = "failed", "nenhum modelo planejador configurado"
            return {"status": self.status, "summary": self.summary}

        if self.hud:
            self.hud.status("bemtevi está pensando…", "working")

        turn = 1
        completed = False
        motion = None
        while turn <= self.max_turns:
            self._wait_voice()
            self._wait_if_paused()
            if self.stop_event.is_set():
                self.status, self.summary = "stopped", "parado pelo usuário"
                break
            generation = self.takeover_count
            voice_epoch = self._voice_epoch
            obs = self._observe()
            updates = self._drain_updates()
            if (self.paused or generation != self.takeover_count or self.stop_event.is_set()
                    or voice_epoch != self._voice_epoch or self._voice_pending.is_set()):
                with self._lock:
                    self._updates[:0] = updates
                continue
            self._log_obs(obs, 0 if turn == 1 else turn)
            extra_images = None
            motion_note = ""
            if motion and not updates and obs.image and self.config.get("planner.motion_strip", True):
                before, after_line = motion
                score = image_diff_score(before, obs.image)
                if score >= self._change_threshold:
                    extra_images, motion_note = self._motion(before, obs.image, after_line, score)
            motion = None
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
            planner_image_bytes = len(obs.image or b"") + sum(map(len, extra_images or []))
            changed = False
            verify = getattr(self.decider, "name", "local") != "local" and self.mode != Mode.DRY_RUN
            probes = probe_bytes = 0
            stream = None
            terminal_denial = False
            try:
                stream = self.provider.stream_chat(
                    messages, max_tokens=max_tokens, reasoning_effort=eff, timeout_s=timeout_s,
                    interrupted=self._interrupted,
                )
                for raw_line in iter_stream_lines(stream, self._interrupted):
                    if self._interrupted():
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
                        break
                    refreshed = False
                    if cmd.kind in ACTION_KINDS and self._pending_window:
                        previous = obs
                        obs = self._window_observation(obs, turn)
                        if obs is None:
                            self.status = "failed"
                            break
                        refreshed = obs is not previous
                        if self._interrupted():
                            break
                    # At EOF the next turn's full observation already provides the after frame.
                    if motion and not (cmd.kind == "done" and verify) and not (
                        self._pending_window and cmd.kind in ("say", "wait")
                    ):
                        before, after_line = motion
                        quick = obs if refreshed else self._quick_observe()
                        if not refreshed:
                            probes += 1
                            probe_bytes += len(quick.image or b"") if quick else 0
                        if self._interrupted() or quick is None or not quick.image:
                            self.history.append("- [verificação visual interrompida; lote cancelado]")
                            break
                        score = image_diff_score(before, quick.image)
                        if score >= self._change_threshold:
                            self.history.append(f"- [a tela mudou após '{after_line[:60]}' (Δ={score:.2f}); lote cancelado]")
                            if self.journal:
                                self.journal.add("replan", turn=turn, reason="screen_changed", after=after_line[:120], score=score)
                            break
                        baseline_img = quick.image
                        motion = None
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
                        progress = "digitando" if cmd.kind == "type" else progress_text(cmd, obs)
                        self.hud.status(f"bemtevi: {progress[:70]}", "working")
                    if self._interrupted():
                        break
                    decision, result = self._execute(cmd, obs, turn)
                    self.command_count += 1
                    self.history.append(self._history_line(line, cmd, decision, result))
                    if self.journal:
                        self.journal.add(
                            "command", turn=turn, raw=line[:300], kind=cmd.kind, args=cmd.args,
                            decision=decision.to_dict(), action=result.to_dict(),
                        )
                    if cmd.kind == "say" and result.ok and not result.denied:
                        text = str(cmd.args.get("text", ""))
                        self.say_lines.append(text)
                        self._speak(text)
                        if self.journal:
                            self.journal.add("say", turn=turn, text=text)
                        self._emit("say", text=text)
                    else:
                        self._emit_action(line, cmd, result)
                    if result.denied:
                        terminal_denial = True
                        self.status, self.summary = "failed", result.detail or "comando negado"
                        break
                    if self.voice_interrupted:
                        break
                    if not result.ok:
                        self.status, self.summary = "failed", result.detail or "comando falhou"
                        break
                    if self._interrupted():
                        break
                    if cmd.kind == "done":
                        text = str(cmd.args.get("text", "")) or "Concluído"
                        ok_done, why = True, ""
                        if verify:
                            if changed:
                                obs = self._observe()
                                self._log_obs(obs, turn)
                            if self._interrupted():
                                break
                            if not obs.image:
                                self.status, self.summary = "failed", "sem imagem para verificar o resultado"
                                break
                            ok_done, why = self.decider.verify_done(self.goal, text, obs)
                            if self._interrupted():
                                break
                            if getattr(self.decider, "verification_error", ""):
                                self.status, self.summary = "failed", why
                                break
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
                    if not result.dry_run and (cmd.kind in ACTION_KINDS or cmd.kind == "wait"):
                        changed = True
                        if self.reactive and cmd.kind in REACTIVE_KINDS:
                            if not baseline_img:
                                self.history.append("- [sem imagem para verificar a ação; lote cancelado]")
                                break
                            motion = (baseline_img, line)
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
                        probes=probes, probe_bytes=probe_bytes,
                        planner_image_bytes=planner_image_bytes,
                    )

            if self.stop_event.is_set():
                self.status, self.summary = "stopped", "parado pelo usuário"
                break
            if terminal_denial:
                break
            if self.voice_interrupted:
                self.status, self.summary, completed = "running", "", False
                turn += 1
                continue
            if completed or self.status == "failed":
                break
            turn += 1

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
