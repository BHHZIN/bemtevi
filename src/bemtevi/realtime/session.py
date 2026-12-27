"""RealtimeSession: connects a realtime provider to live audio, screen frames and desktop tools.

The session is provider-agnostic; the backend (WebSocket protocol or fake) calls the callbacks below.
Tool calls run on worker threads so the receive loop never blocks; desktop actions go through the same
Executor/PolicyEngine/confirmation capsule as every other bemtevi path.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from ..config import Config
from ..core.consent import ensure_consent
from ..core.executor import progress_text
from ..core.grammar import parse_line
from ..core.policy import ACTION_KINDS, mode_from_str
from ..core.stream import Frame, LiveFrameSource
from ..core.types import CommandParseError, Mode, Verdict, format_command
from .backends import RealtimeBackendError, make_backend
from .protocol import split_realtime_spec

DEFAULT_REALTIME_MODEL = "gemini:gemini-live-2.5-flash-native-audio"


class RealtimeError(RuntimeError):
    pass


class RealtimeSession:
    def __init__(
        self,
        runtime: Any,
        spec: str | None = None,
        *,
        config: Config | None = None,
        mode: str | Mode | None = None,
        private: bool = False,
        background: bool | None = None,
        backend: Any | None = None,
        on_event: Any | None = None,
        audio: Any | None = None,
        enable_audio: bool | None = None,
        frame_source: Any | None = None,
    ):
        self.runtime = runtime
        self.cfg = config or getattr(runtime, "config", None) or Config.load()
        self.spec = str(spec or self.cfg.get("realtime.model", DEFAULT_REALTIME_MODEL) or DEFAULT_REALTIME_MODEL).strip()
        self.provider, self.model = split_realtime_spec(self.spec)
        if isinstance(mode, Mode):
            self.mode = mode
        else:
            self.mode = mode_from_str(str(mode or self.cfg.get("safety.mode", "review")), Mode.REVIEW)
        self.private = bool(private or self._private_config())
        self.background = background
        self.backend = backend
        self.audio = audio
        self.enable_audio = enable_audio
        self.on_event = on_event
        self.frame_source = frame_source  # injectable (tests): object with .ring/.start()/.stop()
        self._source: LiveFrameSource | None = None
        self.frames_sent = 0
        self._paused_for_human = threading.Event()

        self.obs: Any | None = None
        self._stop = threading.Event()
        self._started = False
        self._closed_notified = False
        self._ready_sent = False
        self._ready = False
        self._state_lock = threading.Lock()
        self._calls_lock = threading.Lock()
        self._desktop_lock = threading.Lock()
        self._cancel = threading.Event()
        self._resume_at = 0.0
        self._needs_user = False
        self._sent: set[str] = set()
        self._clicks: dict[str, int] = {}
        self._expected_hwnd: int | None = None
        self._seen_calls: set[str] = set()
        self._tool_threads: list[threading.Thread] = []
        self._screen_thread: threading.Thread | None = None
        self._assistant_delta_seen = False

    # ------------------------------------------------------------------ emit / status
    def _private_config(self) -> bool:
        return bool(
            self.cfg.get("safety.private", False)
            or getattr(self.runtime, "config", self.cfg).get("safety.private", False)
        )

    def _emit(self, ev: dict[str, Any]) -> None:
        cb = self.on_event
        if cb is None:
            return
        try:
            cb(ev)
        except Exception:
            pass

    def _status(self, text: str, state: str = "working") -> None:
        try:
            self.runtime.hud.status(str(text)[:120], state)
        except Exception:
            pass

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        try:
            self.runtime.rebind_affinity("live")
        except Exception:
            pass
        if self._started:
            return
        if self.provider != "fake":
            try:
                ok = ensure_consent(
                    self.spec, config=self.cfg, assume_yes=bool(getattr(self.runtime, "assume_yes", False)),
                    interactive=False,
                    what=[
                        "áudio do microfone em streaming contínuo",
                        "frames da tela em foco (~1 fps, redimensionados)",
                        "texto dos elementos de interface (nunca senhas) e comandos executados",
                        f"para: {self.provider} — modelo {self.model}",
                    ],
                )
            except Exception:
                ok = False
            if not ok:
                raise RealtimeError(
                    f"consentimento não registrado para o provedor realtime {self.spec}. "
                    f'Rode: bemtevi consent --yes --spec "{self.spec}"'
                )
        if self.backend is None:
            try:
                self.backend = make_backend(self.spec, self.cfg, voice=str(self.cfg.get("realtime.voice", "") or ""))
            except RealtimeBackendError as exc:
                raise RealtimeError(str(exc)) from exc

        want_audio = bool(getattr(self.backend, "uses_audio", False)) if self.enable_audio is None else bool(self.enable_audio)
        if want_audio and self.audio is None:
            try:
                from .audio import AudioIO

                self.audio = AudioIO(
                    int(getattr(self.backend, "input_rate", 16000)),
                    int(getattr(self.backend, "output_rate", 24000)),
                    self.send_audio,
                )
            except Exception as exc:
                self.audio = None
                self._emit({"type": "warning", "message": f"voz ao vivo indisponível ({exc})"})
        if want_audio and self.audio is not None:
            try:
                self.audio.start()
            except Exception as exc:
                self.audio = None
                self._emit({"type": "warning", "message": f"voz ao vivo indisponível ({exc}); digite no popup para falar com o Live"})

        try:
            self.backend.start(self)
        except Exception as exc:
            self._stop.set()
            if self.audio is not None:
                try:
                    self.audio.stop()
                except Exception:
                    pass
                self.audio = None
            raise RealtimeError(f"não consegui iniciar o motor realtime: {exc}") from exc

        self._started = True
        if self._want_video():
            self._screen_thread = threading.Thread(target=self._stream_loop, name="bemtevi-live-screen", daemon=True)
            self._screen_thread.start()
        self._status(f"Live {self.provider}:{self.model} — fale ou digite…", "working")

    def _want_video(self) -> bool:
        # Neither native nor Python video guarantees window isolation on capture failure.
        if self.private or self._private_config():
            return False
        try:
            if not bool(self.cfg.get("realtime.send_screen", True)):
                return False
        except Exception:
            pass
        return bool(getattr(self.backend, "supports_video", False))

    def motion_state(self) -> dict[str, Any]:
        """Current motion info from the live frame ring (for observe_screen results / status)."""
        src = self._source
        if src is None:
            return {"active": False, "score": 0.0, "peak_recent": 0.0, "last_motion_ms_ago": -1, "sent_frames": self.frames_sent}
        try:
            quiet_s = float(self.cfg.get("stream.quiet_s", 0.8) or 0.8)
        except Exception:
            quiet_s = 0.8
        m = src.ring.motion(quiet_s=quiet_s)
        m["sent_frames"] = self.frames_sent
        m["source"] = getattr(src, "mode", "?")
        return m

    def _make_source(self) -> Any:
        if self.frame_source is not None:
            return self.frame_source
        try:
            width = int(self.cfg.get("realtime.screen_width", 768) or 768)
        except Exception:
            width = 768
        try:
            quality = int(self.cfg.get("realtime.screen_quality", 68) or 68)
        except Exception:
            quality = 68
        return LiveFrameSource(
            self.runtime, self.cfg, private=self.private, max_width=width, quality=quality,
            fps=float(self.cfg.get("stream.fps", 15.0) or 15.0),
        )

    def _stream_loop(self) -> None:
        """Adaptive screen stream: idle keyframes + motion-triggered bursts capped by the provider."""
        cfg = self.cfg
        try:
            idle_fps = max(0.2, min(3.0, float(cfg.get("realtime.screen_fps", 1.0) or 1.0)))
        except Exception:
            idle_fps = 1.0
        adaptive = str(cfg.get("realtime.screen_mode", "adaptive") or "adaptive").strip().lower() != "fixed"
        try:
            cap = float(getattr(self.backend, "max_video_fps", 2.0) or 0.0)
        except Exception:
            cap = 2.0
        if cap <= 0:
            cap = idle_fps
        try:
            active_fps = max(idle_fps, float(cfg.get("realtime.screen_active_fps", 2.0) or 2.0))
        except Exception:
            active_fps = 2.0
        active_fps = max(idle_fps, min(active_fps, cap)) if adaptive else idle_fps
        try:
            keyframe_s = max(0.5, float(cfg.get("realtime.screen_keyframe_s", 2.0) or 2.0))
        except Exception:
            keyframe_s = 2.0
        try:
            quiet_s = float(cfg.get("stream.quiet_s", 0.8) or 0.8)
        except Exception:
            quiet_s = 0.8
        try:
            motion_threshold = float(cfg.get("stream.motion_threshold", 0.01) or 0.01)
        except Exception:
            motion_threshold = 0.01
        if self._stop.is_set() or not self._want_video():
            return
        src = self._make_source()
        self._source = src
        running = False
        last_send = 0.0
        last_keyframe = 0.0
        last_sent_seq = -1
        last_stats = time.monotonic()
        sent_window = 0
        try:
            while not self._stop.is_set():
                time.sleep(0.015)
                if self._stop.is_set() or not self._want_video():
                    break
                if self.paused:
                    if running:
                        src.stop()
                        src.ring.clear()
                        running = False
                    last_send = 0.0  # on resume, send a fresh frame immediately
                    continue
                if not running:
                    try:
                        src.start()
                        running = True
                    except Exception:
                        self._emit({"type": "warning", "message": "stream de tela indisponível"})
                        return
                if not self._ready or self.backend is None:
                    continue
                now = time.monotonic()
                try:
                    frame: Frame | None = src.ring.latest()
                except Exception:
                    frame = None
                if frame is None or not frame.image:
                    continue
                try:
                    m = src.ring.motion(now, quiet_s=quiet_s, threshold=motion_threshold)
                except Exception:
                    m = {"active": False}
                interval = 1.0 / (active_fps if (adaptive and m.get("active")) else idle_fps)
                due = (now - last_send) >= (interval - 0.005)
                if adaptive:
                    new = frame.seq != last_sent_seq
                    keyframe_due = (now - last_keyframe) >= keyframe_s
                    should = (last_send == 0.0) or (new and due) or (keyframe_due and due)
                else:
                    should = due
                if should and not self.paused and not self._stop.is_set() and self._want_video() and frame.ts >= self._resume_at:
                    try:
                        self.backend.send_video(frame.image)
                        last_send = now
                        last_sent_seq = frame.seq
                        self.frames_sent += 1
                        sent_window += 1
                        if (now - last_keyframe) >= keyframe_s:
                            last_keyframe = now
                    except Exception:
                        pass
                if now - last_stats >= 2.0:
                    self._emit({
                        "type": "stream_stats",
                        "sent": self.frames_sent,
                        "fps": round(sent_window / max(0.001, now - last_stats), 2),
                        "motion": bool(m.get("active")),
                        "mode": getattr(src, "mode", "?"),
                        "pacing": "adaptive" if adaptive else "fixed",
                    })
                    sent_window = 0
                    last_stats = now
        finally:
            try:
                src.stop()
            except Exception:
                pass
            try:
                src.ring.clear()
            except Exception:
                pass
            self._source = None

    def pause_for_human(self, reason: str = "physical_input") -> bool:
        """User took over (mouse/keyboard/voice). Freeze frames + audio, tell the provider to cancel."""
        if self._stop.is_set() or not self._started:
            return False
        first = not self._paused_for_human.is_set()
        self._paused_for_human.set()
        self._cancel.set()
        self.obs = None  # element refs are stale after the human touched the screen
        if self.audio is not None:
            try:
                self.audio.clear()
            except Exception:
                pass
        if first and self.backend is not None and hasattr(self.backend, "send_cancel"):
            try:
                self.backend.send_cancel()
            except Exception:
                pass
        if first:
            self._emit({"type": "takeover", "paused": True, "reason": str(reason)[:80]})
        return first

    def resume(self) -> bool:
        if not self._paused_for_human.is_set():
            return False
        self._resume_at = time.monotonic()
        self._cancel = threading.Event()
        self._paused_for_human.clear()
        self._emit({"type": "takeover", "paused": False})
        return True

    @property
    def paused(self) -> bool:
        return self._paused_for_human.is_set()

    def stop(self) -> None:
        was_stopped = self._stop.is_set()
        self._stop.set()
        self._cancel.set()
        self.obs = None
        audio = self.audio
        self.audio = None
        if audio is not None:
            try:
                audio.stop()
            except Exception:
                pass
        backend = self.backend
        if backend is not None:
            try:
                backend.close()
            except Exception:
                pass
        th = self._screen_thread
        if th is not None and th is not threading.current_thread():
            try:
                th.join(timeout=0.8)
            except Exception:
                pass
        self._screen_thread = None
        self._started = False
        if not was_stopped:
            self._emit_closed()

    def _emit_closed(self) -> None:
        with self._state_lock:
            if self._closed_notified:
                return
            self._closed_notified = True
        self._emit({"type": "closed"})

    def notify_closed(self) -> None:
        self._emit_closed()
        self.stop()

    # ------------------------------------------------------------------ input from the UI
    def send_audio(self, pcm: bytes) -> None:
        if self._stop.is_set() or not self._ready or self.backend is None or self._paused_for_human.is_set():
            return
        try:
            self.backend.send_audio(pcm)
        except Exception:
            pass

    def send_text(self, text: str) -> None:
        text = str(text or "").strip()
        if not text or self._stop.is_set() or self.backend is None:
            return
        if self._paused_for_human.is_set():
            self.resume()
        self._new_request()
        self._assistant_delta_seen = False
        try:
            self.backend.send_text(text)
        except Exception as exc:
            self._emit({"type": "error", "message": f"falha ao enviar texto: {exc}", "fatal": False})

    # ------------------------------------------------------------------ backend callbacks
    def on_ready(self) -> None:
        self._ready = True
        if self._ready_sent:
            return
        self._ready_sent = True
        self._emit({"type": "ready", "provider": self.provider, "model": self.model})

    def on_audio(self, pcm: bytes) -> None:
        if pcm and self.audio is not None and not self._stop.is_set():
            try:
                self.audio.play(pcm)
            except Exception:
                pass

    def on_transcript(self, role: str, text: str, final: bool) -> None:
        text = str(text or "")
        if not text and not final:
            return
        if role == "assistant":
            if text:
                self._assistant_delta_seen = True
            self._emit({"type": "assistant_transcript", "text": text, "final": bool(final)})
        else:
            if final and text.strip():
                self._new_request()
            self._emit({"type": "user_transcript", "text": text, "final": bool(final)})

    def on_assistant_done(self, text: str) -> None:
        text = str(text or "")
        if text and not self._assistant_delta_seen:
            self.on_transcript("assistant", text, False)
        self._assistant_delta_seen = True

    def on_turn_end(self) -> None:
        self._emit({"type": "turn_end"})
        self._assistant_delta_seen = False

    def on_interrupted(self) -> None:
        if self.audio is not None:
            try:
                self.audio.clear()
            except Exception:
                pass
        self._emit({"type": "interrupted"})

    def on_error(self, message: str, fatal: bool = False) -> None:
        self._emit({"type": "error", "message": str(message)[:300], "fatal": bool(fatal)})
        if fatal:
            self._status(f"Live erro: {str(message)[:80]}", "error")

    def _new_request(self) -> None:
        # A delayed transcript must not unlock a batch that is still running.
        if self._desktop_lock.acquire(blocking=False):
            try:
                self._needs_user = False
                self._sent.clear()
                self._clicks.clear()
                self._expected_hwnd = None
            finally:
                self._desktop_lock.release()

    def on_tool_call(self, call_id: str, name: str, args: dict[str, Any]) -> None:
        cid = str(call_id or f"{name}-{time.time_ns()}")
        with self._calls_lock:
            if self._stop.is_set() or cid in self._seen_calls:
                return
            self._seen_calls.add(cid)
            cancel = self._cancel
            # Reserve before starting the worker. A second request must never overtake it.
            reserved = self._desktop_lock.acquire(blocking=False)
        t = threading.Thread(
            target=self._tool_worker, args=(cid, str(name), args or {}, cancel, reserved),
            name="bemtevi-live-tool", daemon=True,
        )
        self._tool_threads.append(t)
        try:
            t.start()
        except RuntimeError:
            if reserved:
                self._desktop_lock.release()
            raise

    def _blocked(self, cancel: threading.Event) -> dict[str, Any] | None:
        stopped = self._stop.is_set()
        if not (stopped or self.paused or cancel.is_set() or self.runtime.human_paused.is_set()):
            return None
        return {
            "status": "stopped" if stopped else "paused", "retryable": False,
            "paused_by_user": not stopped, "wait_for_user": True, "results": [],
            "message": "Interrompido pelo usuário. Aguarde nova instrução e não repita ações.",
        }

    def _tool_worker(self, call_id, name, args, cancel, reserved) -> None:
        result = self._run_tool(name, args, cancel, reserved)
        if self._stop.is_set() or self.backend is None:
            return
        try:
            self.backend.send_tool_result(call_id, name, self._blocked(cancel) or result)
        except Exception:
            self.on_error("falha ao devolver resultado da ferramenta", fatal=False)

    # ------------------------------------------------------------------ tools
    def _observe(self, cancel, *, private=False):
        if self._blocked(cancel):
            return None
        kw = dict(
            private=bool(private or self.private or self._private_config()),
            include_image=False, include_elements=True,
            max_width=int(self.cfg.get("capture.max_width", 1280)),
            max_elements=int(self.cfg.get("capture.max_elements", 120)),
        )
        self.obs = None
        observe_fn = getattr(self.runtime, "observe", None)
        obs = observe_fn(task_active=True, **kw) if callable(observe_fn) else self.runtime.desktop.observe(**kw)
        if self._blocked(cancel):
            return None
        if kw["private"] and not obs.private:
            raise RealtimeError("observação sem isolamento")
        self.obs = obs
        return obs

    def _run_tool(self, name, args, cancel=None, reserved=None) -> dict[str, Any]:
        cancel = cancel or self._cancel
        if reserved is None:
            reserved = self._desktop_lock.acquire(blocking=False)
        if not reserved:
            return self._blocked(cancel) or self._error("Lote em andamento. Não repita ações.")
        try:
            if blocked := self._blocked(cancel):
                return blocked
            if self.runtime.active_task() is not None or self.runtime.executor.batch_stop is not None:
                return self._error("Desktop ocupado. Aguarde o término da tarefa.")
            if name == "observe_screen":
                obs = self._observe(cancel, private=args.get("private", False))
                if blocked := self._blocked(cancel):
                    return blocked
                self._emit({"type": "observation", "foreground": obs.foreground.title[:80] if obs.foreground else ""})
                out = {
                    "status": "ok", "retryable": False,
                    "message": "observação atualizada; use os #N no próximo act",
                    "observation": obs.text_summary(),
                }
                if self._want_video():
                    out["motion"] = self.motion_state()
            elif name == "act":
                if self._needs_user:
                    return {**self._error("Aguarde nova instrução do usuário."), "wait_for_user": True}
                self.runtime.executor.batch_stop = cancel
                try:
                    out = self._execute_batch(args, cancel)
                finally:
                    if self.runtime.executor.batch_stop is cancel:
                        self.runtime.executor.batch_stop = None
                if out["status"] in ("denied", "failed", "error"):
                    self._needs_user = True
                    out["wait_for_user"] = True
            else:
                return self._error("ferramenta desconhecida")
            return self._blocked(cancel) or out
        except Exception:
            if name == "act":
                self._needs_user = True
            return self._blocked(cancel) or self._error("Falha na ferramenta. Confira a tela antes de continuar.")
        finally:
            self._desktop_lock.release()

    @staticmethod
    def _error(message):
        return {"status": "error", "retryable": False, "results": [], "message": message}

    def _run_act(self, args: dict[str, Any]) -> dict[str, Any]:
        return self._run_tool("act", args)

    def _execute_batch(self, args, cancel):
        lines = [ln.strip() for ln in str(args.get("commands") or "").splitlines() if ln.strip()]
        if not 1 <= len(lines) <= 24:
            return self._error("Use de 1 a 24 comandos por lote.")
        try:
            parsed = [parse_line(raw) for raw in lines]
        except CommandParseError:
            return self._error("Comando inválido. Nenhuma ação executada.")
        typed_texts = [str(c.args["text"]) for c in parsed if c.kind == "type" and c.args.get("text")]

        def redact(text):
            for value in typed_texts:
                text = text.replace(value, "[texto omitido]")
            return text

        mode = self.mode
        if args.get("mode"):
            requested = mode_from_str(str(args["mode"]), None)
            if requested is None:
                return self._error("Modo inválido.")
            if mode == Mode.AUTO or requested in (Mode.GUIDE, Mode.DRY_RUN):
                mode = requested
        started = time.perf_counter()
        obs = self._observe(cancel)
        report, entries = [], []
        status, message = "ok", ""
        for raw, cmd in zip(lines, parsed, strict=True):
            if blocked := self._blocked(cancel):
                return blocked
            if self.runtime.monitor.physical_activity_since(started):
                self.pause_for_human()
                return self._blocked(cancel) or self._error("Entrada humana durante o lote.")
            action = cmd.kind in ACTION_KINDS
            if action and mode not in (Mode.GUIDE, Mode.DRY_RUN) and self._expected_hwnd is not None:
                if not self._expected_hwnd or not obs.foreground or obs.foreground.hwnd != self._expected_hwnd:
                    status, message = "error", "Janela de destino não verificada. Lote cancelado."
                    break
            signature = format_command(cmd)
            if cmd.kind == "press":
                signature = signature.casefold().replace(" ", "")
            if cmd.kind in ("click", "double", "right"):
                a = cmd.args
                el = obs.element(a["ref"]) if "ref" in a else obs.element_at(a["x"], a["y"])
                if el and el.name:
                    signature = f"button:{el.name.casefold()}"
                if mode not in (Mode.GUIDE, Mode.DRY_RUN):
                    self._clicks[signature] = self._clicks.get(signature, 0) + 1
                    if self._clicks[signature] > int(self.cfg.get("safety.repeat_click_limit", 3)):
                        status, message = "denied", "Limite de cliques atingido."
                        break
            if action and mode not in (Mode.GUIDE, Mode.DRY_RUN) and signature in self._sent:
                status, message = "denied", "Ação sensível já realizada. Não repita."
                break
            raw = "type [texto omitido]" if cmd.kind == "type" else redact(raw)
            if action:
                progress = "digitando" if cmd.kind == "type" else progress_text(cmd, obs)
                self._status(f"bemtevi: {redact(progress)[:70]}", "working")
            executor = self.runtime.executor
            sensitive = cmd.kind == "open"
            if action and mode == Mode.AUTO:
                review = executor.policy.evaluate(cmd, executor.context(obs, Mode.REVIEW))
                sensitive |= review.verdict == Verdict.CONFIRM
            if blocked := self._blocked(cancel):
                return blocked
            try:
                decision, result = executor.execute(cmd, obs, mode, allow_confirm=True, background=self.background)
            except Exception:
                status, message = "error", "Falha ao executar ação. Lote cancelado."
                break
            if result.ok and not result.denied and not result.dry_run and action:
                if sensitive or getattr(decision, "verdict", None) == Verdict.CONFIRM:
                    self._sent.add(signature)
                self._expected_hwnd = None
                if cmd.kind in ("open", "focus"):
                    target = result.target or {}
                    verified = target.get("window_verified", cmd.kind == "focus") is True
                    hwnd = target.get("hwnd")
                    self._expected_hwnd = hwnd if verified and type(hwnd) is int and hwnd > 0 else 0
            if blocked := self._blocked(cancel):
                return blocked
            state = "denied" if result.denied else "failed" if not result.ok else "dry-run" if result.dry_run else "ok"
            detail = "" if typed_texts else str(result.detail)[:200]
            report.append(f"- {raw[:160]!r} -> {state} {int(result.ms)}ms {detail}".rstrip())
            entry = {
                "kind": cmd.kind, "status": state, "ok": bool(result.ok),
                "denied": bool(result.denied), "dry_run": bool(result.dry_run),
                "ms": int(result.ms), "detail": detail,
            }
            entries.append({"line": raw[:200], **entry})
            self._emit({"type": "action", "raw": raw[:200], **entry})
            if blocked := self._blocked(cancel):
                return blocked
            if result.denied or not result.ok:
                status = "denied" if result.denied else "error"
                break
            if cmd.kind == "say":
                self._emit({"type": "say", "text": redact(str(cmd.args.get("text", "")))})
            if cmd.kind in ("done", "fail"):
                status = "done" if cmd.kind == "done" else "failed"
                message = redact(str(cmd.args.get("text") or status))
                self._emit({"type": cmd.kind, "summary": message})
                break
            if not result.dry_run and (action or cmd.kind == "wait"):
                try:
                    obs = self._observe(cancel)
                except Exception:
                    status, message = "error", "Falha ao atualizar a observação. Lote cancelado."
                    break
        if blocked := self._blocked(cancel):
            return blocked
        message = message or (report[-1] if report else status)
        out = {
            "status": status, "retryable": False, "message": message[:220],
            "results": entries, "report": "\n".join(report),
        }
        if not typed_texts and obs is not None and status in ("ok", "done"):
            out["observation"] = obs.text_summary()
        if self._want_video():
            out["motion"] = self.motion_state()
        self._status(f"Live: {message[:70]}", "ok" if status in ("ok", "done") else "info")
        return out


__all__ = ["RealtimeSession", "RealtimeError", "DEFAULT_REALTIME_MODEL"]
