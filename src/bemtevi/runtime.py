"""Runtime: wires config, desktop, HUD, input monitor, policy, executor and background tasks."""

from __future__ import annotations

import os
import re
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from .brain.decider import make_decider
from .brain.loop import DiveRunner
from .brain.providers.base import ProviderError
from .brain.providers.registry import create_provider, new_session_id
from .config import Config, runs_dir
from .core.affinity import MonitorAffinity, TargetUnavailable, observe_with_affinity
from .core.consent import ensure_consent
from .core.desktop import WindowsDesktop, create_desktop
from .core.executor import Executor
from .core.grammar import InstantGrammar
from .core.hooks import InputMonitor, NullMonitor
from .core.journal import RunJournal, new_run
from .core.overlay import BaseHUD, NullHUD, TkHUD, create_hud
from .core.policy import PolicyEngine, mode_from_str
from .core.types import Mode
from .ui import tr3 as T
from .voice.steering import SpeechRevision


def _eprint(*args: Any) -> None:
    print(*args, file=sys.stderr)


def _legacy_touch_allowed(config: Config, selector: str, *, protected: bool) -> bool:
    """Require an exact persisted, locally opted-in legacy target.

    A model, MCP client or environment-supplied workspace request cannot make
    an independent session use desktop-global pointer injection.
    """
    if protected or config.get("desktop.allow_legacy_global_touch") is not True:
        return False
    stored = Config.load()
    selected = selector.strip().casefold()
    return bool(re.fullmatch(r"hwnd:[1-9][0-9]*:pid:[1-9][0-9]*", selected)
                and selected == str(stored.get("desktop.workspace", "")).strip().casefold()
                and stored.get("desktop.workspace_input") == "touch"
                and stored.get("desktop.allow_legacy_global_touch") is True)


@dataclass
class Task:
    id: str
    goal: str
    mode: Mode
    planner: str
    decider: str
    runner: DiveRunner
    journal: RunJournal
    thread: threading.Thread | None = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    error: str = ""

    def snapshot(self) -> dict[str, Any]:
        r = self.runner
        return {
            "task_id": self.id,
            "goal": self.goal if r.voice_pending else r.goal,
            "status": r.status,
            "summary": r.summary or self.error,
            "mode": self.mode.value,
            "planner": self.planner,
            "decider": self.decider,
            "turns": r.turns_used,
            "commands": r.command_count,
            "say": r.say_lines[-3:],
            "recent": r.history[-6:],
            "run_dir": str(self.journal.run_dir),
            "created_at": round(self.created_at, 3),
            "updated_at": round(self.updated_at, 3),
        }


class Runtime:
    def __init__(
        self,
        config: Config | None = None,
        *,
        desktop=None,
        hud: BaseHUD | None = None,
        monitor=None,
        headless: bool = False,
        no_hooks: bool = False,
        fake: bool = False,
        assume_yes: bool = False,
        background: bool | None = None,
        mcp_session: bool = False,
        mcp_ui: bool = False,
    ):
        self.config = config or Config.load()
        self.fake = fake
        self.headless = headless
        self.assume_yes = assume_yes
        self.mcp_session = mcp_session
        self.mcp_ui = mcp_ui
        self.no_hooks = no_hooks
        # Codex may run the CLI directly instead of using its configured
        # MCP server. Never treat an agent-supplied flag as human consent.
        self.agent_session = not fake and bool(
            os.getenv("CODEX_THREAD_ID") or os.getenv("CODEX_SESSION_ID")
            or os.getenv("BEMTEVI_AGENT_CURSOR") == "1"
        )
        from .core.session_input import authorized_session, console_is_separate

        self.isolated_input = authorized_session(self.config) if not fake and not no_hooks else None
        if self.isolated_input:
            # The input cursor belongs to this verified child session, separate
            # from the active console's pointer. Keep physical input here only.
            background = False
            self.config.set("desktop.own_cursor", False)

        selector = str(self.config.get("desktop.workspace", "") or "").strip()
        if desktop is None and selector and not fake and not self.isolated_input:
            from .core.workspace import WorkspaceDesktop

            transport = self.config.get("desktop.workspace_input", "auto")
            requested_touch = transport == "touch"
            legacy = requested_touch and _legacy_touch_allowed(
                self.config, selector, protected=self.agent_session or mcp_session or no_hooks)
            if requested_touch and not legacy:
                transport = "auto"
            desktop = WorkspaceDesktop(
                selector, transport=transport,
                max_elements=int(self.config.get("capture.max_elements", 120)),
                allow_global_touch=legacy,
            )
            desktop.touch_unavailable = requested_touch and not legacy
        if desktop is None:
            desktop = create_desktop(
                fake=fake,
                max_width=int(self.config.get("capture.max_width", 1280)),
                max_elements=int(self.config.get("capture.max_elements", 120)),
                quality=int(self.config.get("capture.quality", 72)),
                cursor=bool(self.config.get("capture.cursor", True)),
            )
        if getattr(desktop, "isolated", False) and getattr(desktop, "transport", None) == "touch":
            bound = getattr(desktop, "bind", None)
            if not _legacy_touch_allowed(self.config, getattr(bound, "selector", ""),
                                         protected=self.agent_session or mcp_session or no_hooks):
                desktop.close()
                raise ValueError("Global touch is unavailable in a protected or unapproved local session.")
        self.desktop = desktop
        if isinstance(desktop, WindowsDesktop):
            # A stored fallback, planner or environment cannot opt into
            # sharing input. The local, explicit CLI foreground switch can.
            desktop.window_capture_only = self.agent_session or bool(self.isolated_input)
            desktop.shared_input_locked = (self.agent_session or self.mcp_session or background is not False) and not self.isolated_input
            if self.isolated_input:
                from .core.winapi import window_pid

                session_id, exact_target = self.isolated_input
                desktop.session_target = exact_target

                def fast_guard():
                    if not console_is_separate(session_id):
                        return False
                    if exact_target:
                        hwnd, pid = exact_target
                        return window_pid(hwnd) == pid and desktop.has_foreground(hwnd)
                    return True

                def verify_session():
                    if authorized_session(self.config) != self.isolated_input or not fast_guard():
                        raise TargetUnavailable("Authorized isolated input session or target is no longer available.")

                desktop.session_input_guard = verify_session
                desktop.session_input_still_safe = fast_guard
        self.isolated = bool(getattr(desktop, "isolated", False))
        self._default_desktop = None if self.isolated else desktop
        if self.isolated:
            self.desktop.pointer_enabled = str(self.config.get("overlay.cursor", "auto")).lower() not in (
                "off", "none", "0", "false", "",
            )
            if mcp_session and getattr(self.desktop, "touch", None) is not None:
                self.desktop.touch.show_indicator = mcp_ui

        if hud is None:
            if headless or fake or not self.config.get("hud.enabled", True):
                hud = NullHUD()
            elif self.agent_session and not mcp_session:
                # A skill can invoke the local CLI directly instead of using stdio.
                # Preserve explicit confirmations/annotations without routine panels.
                from .core.remote_hud import RemoteHud

                opt_in = os.environ.get("BEMTEVI_MCP_UI")
                visible = opt_in == "1" if opt_in is not None else bool(self.config.get("hud.mcp_visible", False))
                remote_enabled = (bool(self.config.get("hud.remote_popup", True))
                                  and os.environ.get("BEMTEVI_REMOTE_HUD", "1") != "0")
                if visible:
                    hud = create_hud(True, headless=False)
                else:
                    hud = RemoteHud(self.config, auto_spawn=False, quiet=True, connect_popup=remote_enabled)
            else:
                hud = create_hud(True, headless=False)
        self.hud: BaseHUD = hud

        if monitor is None:
            if (headless and not self.isolated and not self.agent_session and not mcp_session) or fake or no_hooks:
                monitor = NullMonitor()
            else:
                from .core.hooks import mouse_takeover_for_config

                monitor = InputMonitor(
                    combo=str(self.config.get("voice.hotkey", "ctrl+alt+space")),
                    toggle_combo=str(self.config.get("popup.hotkey", "ctrl+alt+b") or "") or None,
                    listen_combo=str(self.config.get("voice.listen_hotkey", "ctrl+shift+space") or "") or None,
                    move_threshold_px=float(self.config.get("safety.takeover_move_px", 6) or 6),
                    mouse_takeover=self.isolated or self.agent_session or mouse_takeover_for_config(self.config),
                )
        self.monitor = monitor
        if self.isolated and hasattr(self.desktop,"connect_monitor"):
            self.desktop.connect_monitor(monitor, self.config.get("desktop.focus_restore",True))

        try:
            iso = bool(self.config.get("desktop.monitor_isolation", True))
            ttl = float(self.config.get("desktop.monitor_isolation_ttl_s", 120) or 0)
        except Exception:
            iso, ttl = True, 120.0
        self.affinity = MonitorAffinity(iso, ttl_s=ttl)
        try:
            raw_scope = self.config.get("safety.input_scope", "monitor")
            if isinstance(raw_scope, str):
                scope_on = raw_scope.strip().lower() not in ("global", "off", "false", "0", "none")
            else:
                scope_on = bool(raw_scope)
        except Exception:
            scope_on = True
        self._monitor_scope = scope_on
        if self.isolated and scope_on:
            self.monitor.scope_fn = self.desktop.input_in_scope
        elif scope_on and self.affinity.enabled:
            try:
                self.monitor.scope_fn = self.affinity.input_in_scope
            except Exception:
                pass

        self.policy = PolicyEngine(self.config)
        self.executor = Executor(self.desktop, self.policy, self.config, self.hud, self.monitor, background=background)
        if not fake:
            self.attach_agent_pointer()
        try:
            self.executor.affinity = self.affinity
        except Exception:
            pass
        self.grammar = InstantGrammar()
        self.session_id = new_session_id()
        self.tasks: dict[str, Task] = {}
        self._lock = threading.Lock()
        self._local_task = threading.local()
        self._started = False
        # Hands-on takeover: physical input pauses the agent and hands control back to the human.
        self.human_paused = threading.Event()
        self.takeover_listeners: list[Any] = []
        self.takeover_watch: Any = None  # callable -> bool (additional local work)
        self._takeover_reason = ""
        try:
            self.executor.pause_check = self._input_paused
        except Exception:
            pass
        try:
            self.monitor.on_kill = self._on_kill
            self.monitor.on_activity = self._on_activity
        except Exception:
            pass

    def _input_paused(self) -> bool:
        if self.human_paused.is_set():
            return True
        runner = getattr(self._local_task, "runner", None)
        return runner is not None and (runner.voice_interrupted or runner.stop_event.is_set())

    def observe(self, *, task_active: bool | None = None, **kwargs: Any):
        """Observe through monitor affinity (pinned target when the human uses another monitor)."""
        if self.isolated or self.isolated_input:
            return self.desktop.observe(**kwargs)
        if task_active is None:
            task_active = self.active_task() is not None
        return observe_with_affinity(self.desktop, self.affinity, task_active=bool(task_active), **kwargs)

    def refresh_workspace(self) -> bool:
        """Adopt safe workspace changes only before an explicit idle observation."""
        refresh = getattr(self.desktop, "refresh_scope", None)
        if not self.isolated or not callable(refresh):
            return False
        if self.active_task() or self.executor.batch_stop is not None or self._takeover_busy()[0]:
            raise RuntimeError("Pare a tarefa atual antes de atualizar a janela.")
        changed = refresh()
        if changed:
            self.executor._agent_cursor = None
            self.affinity.release("workspace-scope")
        return changed

    def attach_agent_pointer(self):
        """One native marker for the whole session, independent of the popup process."""
        from .core.workspace_pointer import WorkspacePointer

        marker = self.agent_session
        desk = self.desktop
        visible = marker or self.executor._overlay_cursor_mode() not in ("off", "none", "0", "false", "")
        if self.isolated:
            desk.pointer_enabled = visible
            return
        if (not isinstance(desk, WindowsDesktop) or not desk.shared_input_locked or not visible
                or desk.mcp_pointer is not None or (self.fake and self.headless)):
            return
        try:
            ttl = float(self.config.get("overlay.cursor_ttl_s", 3) or 3)
        except (TypeError, ValueError):
            ttl = 3.0
        desk.mcp_pointer = WorkspacePointer(ttl=max(30.0, ttl))

    def select_workspace(self, selector: str = "", transport: str = "auto") -> None:
        """Change the scoped window only at an idle session boundary."""
        from .core.hooks import mouse_takeover_for_config
        from .core.workspace import WorkspaceDesktop

        if self.active_task() or self.executor.batch_stop is not None or self._takeover_busy()[0]:
            raise RuntimeError("Pare a tarefa atual antes de trocar a janela.")
        if selector:
            requested_touch = transport == "touch"
            legacy = requested_touch and _legacy_touch_allowed(
                self.config, selector, protected=self.agent_session or self.mcp_session or self.no_hooks)
            if requested_touch and not legacy:
                transport = "auto"
            if self.fake:
                raise RuntimeError("Use uma sessão real para acessar outra tela.")
            next_desktop = WorkspaceDesktop(selector, transport=transport,
                                            max_elements=int(self.config.get("capture.max_elements", 120)),
                                            allow_global_touch=legacy)
            next_desktop.touch_unavailable = requested_touch and not legacy
            if getattr(self, "mcp_session", False):
                next_desktop.touch.show_indicator = self.mcp_ui
            next_desktop.pointer_enabled = self.executor._overlay_cursor_mode() not in ("off", "none", "0", "false", "")
            if hasattr(next_desktop,"connect_monitor"):
                next_desktop.connect_monitor(self.monitor,self.config.get("desktop.focus_restore",True))
        elif self._default_desktop is not None:
            next_desktop = self._default_desktop
        else:
            next_desktop = create_desktop(
                fake=self.fake, max_width=int(self.config.get("capture.max_width", 1280)),
                max_elements=int(self.config.get("capture.max_elements", 120)),
                quality=int(self.config.get("capture.quality", 72)),
                cursor=bool(self.config.get("capture.cursor", True)),
            )
            if isinstance(next_desktop, WindowsDesktop):
                next_desktop.shared_input_locked = True
                next_desktop.window_capture_only = self.agent_session or self.mcp_session
            self._default_desktop = next_desktop

        previous = self.desktop
        self.isolated = bool(selector)
        self.desktop = self.executor.desktop = next_desktop
        if getattr(previous, "mcp_pointer", None):
            previous.mcp_pointer.hide()
        if not self.fake:
            self.attach_agent_pointer()
        self.affinity.release("workspace")
        self.executor._agent_cursor = None
        if self._monitor_scope:
            if self.isolated:
                self.monitor.scope_fn = next_desktop.input_in_scope
            else:
                self.monitor.scope_fn = self.affinity.input_in_scope if self.affinity.enabled else None
        self.monitor.mouse_takeover = self.isolated or self.agent_session or mouse_takeover_for_config(self.config)
        if previous is not next_desktop and getattr(previous, "isolated", False):
            previous.close()

    def rebind_affinity(self, reason: str = "rebind") -> None:
        """Forget the pinned monitor/window so the next observe binds to the current foreground."""
        if self.isolated:
            return
        try:
            self.affinity.release(reason)
        except Exception:
            pass

    # -- lifecycle -----------------------------------------------------------
    def start(self) -> None:
        if self._started:
            return
        self._started = True
        if isinstance(self.hud, TkHUD) and not self.hud.ok:
            self.hud.start()
        if isinstance(self.monitor, InputMonitor):
            self.monitor.start()
            if not self.monitor.hooked:
                _eprint(T("[bemtevi] aviso: não consegui instalar os hooks globais de teclado/mouse (Esc×2 pode não funcionar)", "[bemtevi] warning: could not install the global keyboard/mouse hooks (Esc×2 may not work)", "[bemtevi] aviso: no pude instalar los hooks globales de teclado/ratón (Esc×2 puede no funcionar)"))

    def stop(self) -> None:
        if self.isolated:
            self.desktop.close()
        if getattr(self._default_desktop, "mcp_pointer", None) is not None:
            self._default_desktop.mcp_pointer.close()
            self._default_desktop.mcp_pointer = None
        try:
            if isinstance(self.monitor, InputMonitor):
                self.monitor.stop()
        except Exception:
            pass
        try:
            if isinstance(self.hud, TkHUD):
                self.hud.stop()
        except Exception:
            pass
        self._started = False

    def _on_kill(self) -> None:
        batch = self.executor.batch_stop
        if batch is not None:
            batch.set()
        self.stop_active()
        try:
            self.hud.status("Parado (Esc×2)", "error")
        except Exception:
            pass

    # -- hands-on takeover -----------------------------------------------------
    def _on_activity(self) -> None:
        """Hook callback for physical mouse/keyboard input (injected events are filtered by hooks)."""
        try:
            if not bool(self.config.get("safety.takeover_pause", True)):
                return
            self.request_takeover("physical_input")
        except Exception:
            pass

    def _takeover_busy(self) -> tuple[bool, Task | None]:
        task = self.active_task()
        busy = task is not None
        if not busy and self.takeover_watch is not None:
            try:
                busy = bool(self.takeover_watch())
            except Exception:
                busy = False
        return busy, task

    def _notify_takeover(self, paused: bool, reason: str) -> None:
        for cb in list(self.takeover_listeners):
            try:
                cb(bool(paused), str(reason))
            except Exception:
                pass

    def request_takeover(self, reason: str = "physical_input") -> bool:
        """Human touched mouse/keyboard while an agent task is active: pause everything."""
        if self.human_paused.is_set():
            return False
        busy, task = self._takeover_busy()
        if not busy:
            return False
        self._takeover_reason = str(reason or "physical_input")[:80]
        paused_any = False
        if task is not None:
            try:
                paused_any = bool(task.runner.pause(self._takeover_reason))
            except Exception:
                paused_any = False
        self.human_paused.set()
        if paused_any:
            try:
                self.hud.status(T("pausado — você está no controle (diga “continuar” ou ▶ para retomar)", "paused — you are in control (say “continue” or ▶ to resume)", "en pausa — tienes el control (di “continuar” o ▶ para retomar)"), "confirm")
            except Exception:
                pass
        self._notify_takeover(True, self._takeover_reason)
        return True

    def resume(self) -> bool:
        """Give control back to the agent (voice/text 'continuar', ▶ button, or an empty Enter)."""
        if not self.human_paused.is_set():
            return False
        self.human_paused.clear()
        with self._lock:
            targets = [t for t in self.tasks.values() if t.runner.status in ("running", "pending")]
        resumed = False
        for t in targets:
            try:
                resumed = bool(t.runner.resume()) or resumed
            except Exception:
                pass
        if resumed:
            try:
                self.hud.status(T("retomando — o agente vai reobservar a tela…", "resuming — the agent will re-observe the screen…", "retomando — el agente volverá a observar la pantalla…"), "working")
            except Exception:
                pass
        self._notify_takeover(False, self._takeover_reason)
        return True

    def clear_takeover(self) -> None:
        """Reset pause state without resuming (used when the user stops everything)."""
        was = self.human_paused.is_set()
        self.human_paused.clear()
        if was:
            self._notify_takeover(False, "stopped")

    # -- tasks ---------------------------------------------------------------
    def active_task(self) -> Task | None:
        with self._lock:
            for t in reversed(list(self.tasks.values())):
                if t.runner.status in ("running", "pending"):
                    return t
        return None

    def latest_task(self) -> Task | None:
        with self._lock:
            vals = list(self.tasks.values())
            return vals[-1] if vals else None

    def get_task(self, task_id: str | None = None) -> Task | None:
        if task_id:
            with self._lock:
                return self.tasks.get(task_id)
        return self.active_task() or self.latest_task()

    def stop_active(self, task_id: str | None = None) -> bool:
        stopped = False
        with self._lock:
            if task_id and task_id not in self.tasks:
                return False
            targets = [self.tasks[task_id]] if task_id else list(self.tasks.values())
        for t in targets:
            if t.runner.status in ("running", "pending"):
                t.runner.stop()
                stopped = True
        if stopped or not task_id:
            self.clear_takeover()
        return stopped

    def _prune_tasks(self) -> None:
        if len(self.tasks) > 30:
            for tid in list(self.tasks.keys())[:-30]:
                t = self.tasks[tid]
                if t.runner.status not in ("running", "pending"):
                    self.tasks.pop(tid, None)

    # -- goal execution ------------------------------------------------------
    def run_goal(
        self,
        goal: str,
        *,
        mode: str | Mode | None = None,
        planner: str | None = None,
        decider: str | None = None,
        private: bool | None = None,
        use_instant: bool = True,
        background: bool = False,
        interactive: bool | None = None,
        label: str | None = None,
        max_turns: int | None = None,
        on_event: Any = None,
        context: list[str] | None = None,
        background_mode: bool | None = None,
        agent_link=None,
        voice_revision: SpeechRevision | None = None,
    ) -> dict[str, Any]:
        goal = (goal or "").strip()
        if not goal:
            return {"status": "failed", "summary": "objetivo vazio"}
        provisional = voice_revision is not None and not voice_revision.final
        if provisional and not background:
            return {"status": "failed", "summary": "provisional voice requires a background task"}
        try:
            self.affinity.release("new_task")
        except Exception:
            pass
        if self.isolated and agent_link is None:
            try:
                self.refresh_workspace()
            except (RuntimeError, OSError, ValueError) as exc:
                return {"status": "failed", "summary": str(exc)}
        mode_obj = mode if isinstance(mode, Mode) else mode_from_str(mode or self.config.get("safety.mode"), Mode.REVIEW)
        planner_spec = str(planner or self.config.role("planner"))
        decider_spec = str(decider or self.config.role("decider"))

        instant_cmds = None
        if use_instant and not provisional:
            try:
                instant_cmds = self.grammar.match(
                    goal, pointer=self.desktop.cursor_pos(), screen_size=self.desktop.mon_rect()[2:4]
                )
            except Exception:
                instant_cmds = None

        journal_goal = "" if provisional else goal
        journal_label = "voice" if provisional else (label or goal or "task")
        journal = new_run(
            runs_dir(),
            journal_label,
            {
                "goal": journal_goal,
                "mode": mode_obj.value,
                "planner": "instant" if instant_cmds else planner_spec,
                "decider": decider_spec,
                "stt": self.config.role("stt"),
                "private": bool(self.config.get("safety.private", False)) if private is None else bool(private),
            },
        )

        def prepare_provider():
            assume = self.assume_yes or (interactive is False)
            if not ensure_consent(planner_spec, config=self.config, assume_yes=self.assume_yes, interactive=interactive):
                _ = assume
                raise ProviderError(
                    T(
                        f"consentimento não registrado para enviar tela/texto ao provedor ({planner_spec}). "
                        "Rode `bemtevi consent --yes` ou `bemtevi run ... --yes`.",
                        f"consent not recorded to send screen/text to the provider ({planner_spec}). "
                        "Run `bemtevi consent --yes` or `bemtevi run ... --yes`.",
                        f"consentimiento no registrado para enviar pantalla/texto al proveedor ({planner_spec}). "
                        "Ejecuta `bemtevi consent --yes` o `bemtevi run ... --yes`.",
                    )
                )
            provider = create_provider(planner_spec, self.config, session_id=self.session_id)
            return provider, make_decider(decider_spec, self.config)

        provider = None
        dec = None
        if not instant_cmds and not provisional:
            try:
                provider, dec = prepare_provider()
            except Exception as exc:
                msg = str(exc)
                journal.add("error", message=msg[:500])
                journal.finish("failed", summary=msg, duration_ms=0)
                return {"status": "failed", "summary": msg, "run_dir": str(journal.run_dir)}

        runner = DiveRunner(
            goal,
            desktop=self.desktop,
            executor=self.executor,
            config=self.config,
            mode=mode_obj,
            provider=provider,
            decider=dec,
            journal=journal,
            hud=self.hud,
            max_turns=max_turns,
            private=private,
            instant_commands=instant_cmds,
            instant_grammar=self.grammar if provisional and use_instant else None,
            voice_revision=voice_revision,
            prepare_provider=prepare_provider if provisional else None,
            on_event=on_event,
            context=context,
            background_mode=background_mode,
            affinity=self.affinity,
        )
        runner.agent_link = agent_link
        task = Task(
            id="task_" + uuid.uuid4().hex[:8],
            goal=journal_goal,
            mode=mode_obj,
            planner="instant" if instant_cmds else planner_spec,
            decider=decider_spec,
            runner=runner,
            journal=journal,
        )
        with self._lock:
            self.tasks[task.id] = task
            self._prune_tasks()

        if background:
            def _target() -> None:
                self._local_task.runner = task.runner
                try:
                    task.runner.run()
                except Exception as exc:  # pragma: no cover - defensive
                    task.error = str(exc)
                finally:
                    self._local_task.runner = None
                    task.updated_at = time.time()

            t = threading.Thread(target=_target, name=f"bemtevi-{task.id}", daemon=True)
            task.thread = t
            t.start()
            return {"task_id": task.id, "status": "running", "run_dir": str(journal.run_dir), "goal": journal_goal}

        self._local_task.runner = runner
        try:
            res = runner.run()
        finally:
            self._local_task.runner = None
            task.updated_at = time.time()
        res = dict(res)
        res.update({"task_id": task.id, "run_dir": str(journal.run_dir)})
        return res
