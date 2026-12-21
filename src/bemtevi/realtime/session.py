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
from ..core.policy import mode_from_str
from ..core.stream import Frame, LiveFrameSource
from ..core.types import CommandParseError, Mode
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
        self.private = bool(private)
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
        self._seen_calls: set[str] = set()
        self._tool_threads: list[threading.Thread] = []
        self._screen_thread: threading.Thread | None = None
        self._assistant_delta_seen = False

    # ------------------------------------------------------------------ emit / status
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
        src = self._make_source()
        self._source = src
        try:
            src.start()
        except Exception as exc:
            self._emit({"type": "warning", "message": f"stream de tela indisponível: {exc}"})
            self._source = None
            return
        last_send = 0.0
        last_keyframe = 0.0
        last_sent_seq = -1
        last_stats = time.monotonic()
        sent_window = 0
        try:
            while not self._stop.is_set():
                time.sleep(0.015)
                if self._paused_for_human.is_set():
                    last_send = 0.0  # on resume, send a fresh frame immediately
                    continue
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
                if should:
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
        self._paused_for_human.clear()
        self._emit({"type": "takeover", "paused": False})
        return True

    @property
    def paused(self) -> bool:
        return self._paused_for_human.is_set()

    def stop(self) -> None:
        was_stopped = self._stop.is_set()
        self._stop.set()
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

    def on_tool_call(self, call_id: str, name: str, args: dict[str, Any]) -> None:
        cid = str(call_id or f"{name}-{time.time_ns()}")
        with self._calls_lock:
            if cid in self._seen_calls:
                return
            self._seen_calls.add(cid)
        t = threading.Thread(target=self._tool_worker, args=(cid, str(name), args or {}), name="bemtevi-live-tool", daemon=True)
        self._tool_threads.append(t)
        t.start()

    def _tool_worker(self, call_id: str, name: str, args: dict[str, Any]) -> None:
        result = self._run_tool(name, args)
        if self._stop.is_set() or self.backend is None:
            return
        try:
            self.backend.send_tool_result(call_id, name, result)
        except Exception as exc:
            self.on_error(f"falha ao devolver resultado da ferramenta {name}: {exc}", fatal=False)

    # ------------------------------------------------------------------ tools
    def _observe(self, *, include_image: bool = False):
        obs = self.runtime.desktop.observe(
            private=self.private,
            include_image=include_image,
            include_elements=True,
            max_width=int(self.cfg.get("capture.max_width", 1280)),
            max_elements=int(self.cfg.get("capture.max_elements", 120)),
        )
        self.obs = obs
        return obs

    def _run_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "observe_screen":
            try:
                priv = bool(args.get("private", self.private))
                obs = self.runtime.desktop.observe(
                    private=priv, include_image=False, include_elements=True,
                    max_width=int(self.cfg.get("capture.max_width", 1280)),
                    max_elements=int(self.cfg.get("capture.max_elements", 120)),
                )
                self.obs = obs
                self._emit({"type": "observation", "foreground": obs.foreground.title[:80] if obs.foreground else ""})
                out = {
                    "status": "ok", "retryable": False,
                    "message": "observação atualizada; use os #N no próximo act",
                    "observation": obs.text_summary(),
                }
                if self._want_video():
                    out["motion"] = self.motion_state()
                return out
            except Exception as exc:
                return {"status": "error", "retryable": True, "message": f"falha ao observar: {exc}"}
        if name == "act":
            return self._run_act(args)
        return {"status": "error", "retryable": False, "message": f"ferramenta desconhecida: {name}"}

    def _run_act(self, args: dict[str, Any]) -> dict[str, Any]:
        raw_cmds = str(args.get("commands") or "").strip()
        lines = [ln.strip() for ln in raw_cmds.splitlines() if ln.strip()]
        if not lines:
            return {"status": "error", "retryable": False, "message": "nenhum comando em commands"}
        mode_arg = str(args.get("mode") or "").strip()
        mode = self.mode
        if mode_arg:
            m = mode_from_str(mode_arg, None)
            if m is None:
                return {"status": "error", "retryable": False, "message": f"modo inválido: {mode_arg!r}"}
            mode = m
        try:
            obs = self.obs if self.obs is not None else self._observe(include_image=False)
        except Exception as exc:
            return {"status": "error", "retryable": True, "message": f"sem observação atual: {exc}"}
        report: list[str] = []
        entries: list[dict[str, Any]] = []
        failed = denied = 0
        final_status = "ok"
        message = ""
        paused_by_user = False
        for raw_line in lines[:24]:
            if self._stop.is_set():
                break
            if self._paused_for_human.is_set():
                paused_by_user = True
                break
            try:
                cmd = parse_line(raw_line)
            except CommandParseError as exc:
                failed += 1
                entries.append({"line": raw_line, "status": "invalid", "detail": str(exc)})
                report.append(f"- {raw_line[:140]!r} -> INVÁLIDO: {exc}")
                continue
            if cmd.kind not in ("say", "wait", "done", "fail", "point", "circle", "highlight", "callout", "clear"):
                self._status(f"bemtevi: {progress_text(cmd, obs)[:70]}", "working")
            try:
                _decision, result = self.runtime.executor.execute(
                    cmd, obs, mode, allow_confirm=True, background=self.background
                )
            except Exception as exc:
                failed += 1
                entries.append({"line": raw_line, "status": "failed", "detail": f"{type(exc).__name__}: {exc}"})
                report.append(f"- {raw_line[:140]!r} -> FAILED ({type(exc).__name__}: {exc})")
                break
            state = "dry-run" if result.dry_run else ("denied" if result.denied else ("ok" if result.ok else "failed"))
            detail_txt = f" ({result.detail[:160]})" if result.detail else ""
            report.append(f"- {raw_line[:160]!r} -> {state} {int(result.ms)}ms{detail_txt}")
            entries.append({
                "line": raw_line[:200], "kind": cmd.kind, "status": state, "ok": bool(result.ok),
                "denied": bool(result.denied), "dry_run": bool(result.dry_run), "ms": int(result.ms),
                "detail": str(result.detail)[:240],
            })
            self._emit({
                "type": "action", "raw": raw_line[:200], "kind": cmd.kind, "status": state,
                "ok": bool(result.ok), "denied": bool(result.denied), "dry_run": bool(result.dry_run),
                "ms": int(result.ms), "detail": str(result.detail)[:200],
            })
            if cmd.kind == "say":
                self._emit({"type": "say", "text": str(cmd.args.get("text", ""))})
            elif cmd.kind == "done":
                self._emit({"type": "done", "summary": str(cmd.args.get("text", ""))})
            elif cmd.kind == "fail":
                self._emit({"type": "fail", "summary": str(cmd.args.get("text", ""))})
            if cmd.kind == "done":
                final_status, message = "done", str(cmd.args.get("text") or "Concluído")
                break
            if cmd.kind == "fail":
                final_status, message = "failed", str(cmd.args.get("text") or "falhou")
                break
            if state == "denied":
                denied += 1
                break
            if state == "failed":
                failed += 1
                break
            if state == "ok" and cmd.kind in ("click", "double", "right", "type", "press", "drag", "open", "focus"):
                try:
                    obs = self._observe(include_image=False)
                except Exception:
                    pass
        if final_status == "ok":
            if denied:
                final_status = "denied"
            elif failed:
                final_status = "error"
        if not message:
            message = report[-1] if report else final_status
        out: dict[str, Any] = {
            "status": final_status, "retryable": False, "message": message[:220],
            "results": entries, "report": "\n".join(report),
        }
        if paused_by_user:
            out["paused_by_user"] = True
            out["message"] = ("pausado: o usuário assumiu o controle (mouse/teclado). "
                              "Aguarde 'continue' antes de agir; não repita ações.")[:220]
            out["wait_for_user"] = True
            self._emit({"type": "takeover", "paused": True, "reason": "during_act"})
        elif self._paused_for_human.is_set():
            out["paused_by_user"] = True
            out["wait_for_user"] = True
        if self.obs is not None:
            try:
                out["observation"] = self.obs.text_summary()
            except Exception:
                pass
        if self._want_video():
            try:
                out["motion"] = self.motion_state()
            except Exception:
                pass
        self._status(f"Live: {message[:70]}", "ok" if final_status in ("ok", "done") else "info")
        return out


__all__ = ["RealtimeSession", "RealtimeError", "DEFAULT_REALTIME_MODEL"]
