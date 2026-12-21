"""Voice daemon: push-to-talk → STT → route (Dive loop / OpenCode / Hermes / clipboard) with barge-in."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading

from ..agents import AGENT_TARGETS, build_agent_command, find_agent_exe, normalize_target
from ..brain.decider import LocalDecider, make_decider
from ..runtime import Runtime
from . import stt
from .listen import Recorder, RecorderError

STOP_WORDS = {"parar", "pare", "stop", "cancelar", "cancela", "chega"}


def _copy_clipboard(text: str) -> bool:
    try:
        import win32clipboard  # type: ignore[import-not-found]

        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        return True
    except Exception:
        return False


class VoiceDaemon:
    def __init__(
        self,
        runtime: Runtime,
        *,
        target: str | None = None,
        planner: str | None = None,
        decider: str | None = None,
        mode: str | None = None,
        cwd: str | None = None,
        opencode_continue: bool = True,
    ):
        self.rt = runtime
        self.cfg = runtime.config
        self.hud = runtime.hud
        self.target = normalize_target(target or str(self.cfg.get("voice.target", "dive"))) or "dive"
        self.planner = planner
        self.decider = decider
        self.mode = mode
        self.cwd = cwd or os.getcwd()
        self.opencode_continue = opencode_continue
        self.recorder = Recorder(
            sample_rate=int(self.cfg.get("voice.sample_rate", 16000)),
            max_seconds=float(self.cfg.get("voice.max_record_s", 30)),
        )
        self.stt_role = self.cfg.role("stt")
        self.language = str(self.cfg.get("voice.language", "pt") or "")
        self._state = "idle"
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._last_result: dict | None = None
        try:
            self._decider = make_decider(self.decider or self.cfg.role("decider"), self.cfg)
        except Exception:
            self._decider = LocalDecider()

    # -- hook callbacks (run on the hook thread: never block) ----------------
    def _on_ptt_down(self) -> None:
        with self._lock:
            if self._state != "idle":
                return
            self._state = "listening"
        self.hud.status("Ouvindo… solte para enviar (Esc cancela)", "listening")
        threading.Thread(target=self._begin_record, name="bemtevi-rec", daemon=True).start()

    def _begin_record(self) -> None:
        try:
            self.recorder.start()
        except RecorderError as exc:
            with self._lock:
                self._state = "idle"
            self._error(f"microfone: {exc}")

    def _on_ptt_up(self) -> None:
        with self._lock:
            if self._state != "listening":
                return
            self._state = "transcribing"
        threading.Thread(target=self._finish_record, name="bemtevi-stt", daemon=True).start()

    def _on_kill(self) -> None:
        self.recorder.cancel()
        with self._lock:
            self._state = "idle"
        self.hud.status("Parado (Esc×2)", "error")

    def _error(self, msg: str) -> None:
        print(f"[bemtevi] {msg}", file=sys.stderr)
        self.hud.status(f"bemtevi: {msg[:90]}", "error")

    # -- pipeline ------------------------------------------------------------
    def _finish_record(self) -> None:
        try:
            audio = self.recorder.stop()
            if audio is None or len(audio) < int(0.25 * self.recorder.sample_rate):
                self.hud.status("bemtevi", "info")
                return
            self.hud.status("Transcrevendo…", "working")
            text = stt.transcribe(audio, self.stt_role, self.language or None, self.cfg).strip()
            if not text:
                self.hud.status("Não entendi — tente de novo", "error")
                return
            if not isinstance(self._decider, LocalDecider) and not self._decider.is_for_me(text):
                self.hud.status("Fala ignorada (não parecia ser para mim)", "info")
                return
            self._dispatch(text)
        except stt.STTError as exc:
            self._error(str(exc))
        except Exception as exc:
            self._error(f"voz: {type(exc).__name__}: {exc}")
        finally:
            with self._lock:
                self._state = "idle"

    def _dispatch(self, text: str) -> None:
        norm = text.lower().strip(" .!?")
        if norm in STOP_WORDS:
            if self.rt.stop_active():
                self.hud.status("Parado.", "info")
            return
        active = self.rt.active_task()
        if active is not None:
            active.runner.inject_user_update(text)
            self.hud.status(f'Interrompendo: "{text[:44]}"', "working")
            return
        if self.target == "dive":
            res = self.rt.run_goal(
                text, background=True, mode=self.mode, planner=self.planner, decider=self.decider,
                use_instant=True, interactive=False,
            )
            self._last_result = res
            if res.get("status") == "failed":
                self._error(str(res.get("summary", "falha ao iniciar")))
            return
        if self.target in ("opencode", "hermes") or self.target in AGENT_TARGETS:
            threading.Thread(target=self._send_external, args=(self.target, text), name="bemtevi-ext", daemon=True).start()
            return
        if self.target == "clipboard":
            ok = _copy_clipboard(text)
            self.hud.status("Texto copiado para a área de transferência" if ok else "Não consegui copiar", "ok" if ok else "error")
            return
        self._error(
            f"destino de voz desconhecido: {self.target} "
            "(use dive, opencode, hermes, claude-code, codex, cursor ou clipboard)"
        )

    def _send_agent(self, tool: str, text: str) -> None:
        """Route a spoken prompt to Claude Code / Codex / Cursor CLI (headless, one-shot)."""
        exe, label = find_agent_exe(tool)
        if not exe:
            self._error(f"{label} não encontrado no PATH (instale o CLI ou use outro --target)")
            return
        primary, fallback = build_agent_command(tool, exe, text, continue_latest=self.opencode_continue)
        self.hud.status(f"Enviando ao {label}…", "working")
        try:
            proc = subprocess.run(
                primary, cwd=self.cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900
            )
            if proc.returncode != 0 and fallback:
                proc = subprocess.run(
                    fallback, cwd=self.cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900
                )
            out = (proc.stdout or "").strip().splitlines()
            last = out[-1][:90] if out else ""
            if proc.returncode == 0:
                self.hud.status(f"{label}: {last or 'ok'}", "ok")
            else:
                err = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip().splitlines()
                self._error(f"{label} falhou: {(err[-1] if err else 'erro')[:100]}")
        except subprocess.TimeoutExpired:
            self._error(f"{label} demorou demais (timeout)")
        except Exception as exc:
            self._error(f"{label}: {type(exc).__name__}: {exc}")

    def _send_external(self, tool: str, text: str) -> None:
        if tool in AGENT_TARGETS:
            self._send_agent(tool, text)
            return
        exe = shutil.which(tool)
        if not exe:
            self._error(f"{tool} não encontrado no PATH")
            return
        if tool == "opencode":
            base = [exe, "run", "--format", "default"]
            first = base + (["--continue"] if self.opencode_continue else []) + [text]
        else:
            first = [exe, "chat", "-q", text]
        self.hud.status(f"Enviando ao {tool}…", "working")
        try:
            proc = subprocess.run(
                first, cwd=self.cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900
            )
            if proc.returncode != 0 and tool == "opencode" and "--continue" in first:
                second = [exe, "run", "--format", "default", text]
                proc = subprocess.run(
                    second, cwd=self.cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900
                )
            out = (proc.stdout or "").strip().splitlines()
            last = out[-1][:90] if out else ""
            if proc.returncode == 0:
                self.hud.status(f"{tool}: {last or 'ok'}", "ok")
            else:
                err = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip().splitlines()
                self._error(f"{tool} falhou: {(err[-1] if err else 'erro')[:100]}")
        except subprocess.TimeoutExpired:
            self._error(f"{tool} demorou demais (timeout)")
        except Exception as exc:
            self._error(f"{tool}: {type(exc).__name__}: {exc}")

    # -- lifecycle -----------------------------------------------------------
    def run(self) -> int:
        self.rt.start()
        try:
            mon = self.rt.monitor
            mon.on_ptt_down = self._on_ptt_down
            mon.on_ptt_up = self._on_ptt_up
            mon.on_kill = self._on_kill
        except Exception:
            pass
        hotkey = str(self.cfg.get("voice.hotkey", "ctrl+alt+space"))
        print(f"[bemtevi] voz pronta — segure {hotkey} e fale. Destino: {self.target}. Ctrl+C para sair.", file=sys.stderr)
        self.hud.status(f"bemtevi pronto — segure {hotkey} e fale", "info")
        if not getattr(self.rt.monitor, "hooked", False):
            self._error("hooks globais indisponíveis: o atalho de voz não vai funcionar aqui")
        try:
            while not self._stop.wait(0.25):
                pass
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()
        return 0

    def stop(self) -> None:
        self._stop.set()
        try:
            self.recorder.cancel()
        except Exception:
            pass
        self.rt.stop()
