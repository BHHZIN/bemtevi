"""Bind one stdio connection to a validated observation and a per-window queue."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from .core.affinity import TargetUnavailable
from .core.winapi import window_pid
from .core.workspace_pointer import client_label

_REOBSERVE = "O destino mudou ou está ocupado. Observe a janela novamente antes de agir."
_OFFLINE = "Central de agentes indisponível. Entrada interrompida. Confira a janela."


class AgentLink:
    def __init__(self, hub, *, pid_lookup=window_pid):
        self.hub = hub
        self.session = None
        self.snapshot = None
        self.pid_lookup = pid_lookup
        self._observed_target = None
        self._observed_scope = None

    def connect(self, client):
        if self.session is None:
            try:
                self.session = self.hub.register(client_label(client))
            except (sqlite3.Error, OSError) as exc:
                raise TargetUnavailable(_OFFLINE) from exc

    def close(self):
        if self.session is not None:
            self.session.close()
            self.session = None
        self.snapshot = None
        self._observed_target = None
        self._observed_scope = None

    def _target(self, obs):
        hwnd = obs.foreground.hwnd if obs.foreground else 0
        pid = self.pid_lookup(hwnd) if hwnd else 0
        if not hwnd or not pid:
            raise TargetUnavailable(_REOBSERVE)
        return hwnd, pid

    def observe(self, desktop, read, *, private, include_image, include_elements=True):
        """Bracket the actual read. Never hand out a frame from inside another batch."""
        self.snapshot = None
        self._observed_target = None
        self._observed_scope = None
        try:
            binding = getattr(desktop, "bind", None)
            if binding:
                key = binding.hwnd, binding.pid
                surface = getattr(desktop, "active_binding", binding)
                expected = surface.hwnd, surface.pid
            else:
                # For an unbound session affinity resolves the target at read time.
                key = self._target(read(private=True, include_image=False, include_elements=False))
                expected = key
            scope = getattr(desktop, "scope_generation", None)
            generation = self.session.observe(*key)
            if generation is None:
                raise TargetUnavailable(_REOBSERVE)
            obs = read(private=private, include_image=include_image, include_elements=include_elements)
            if (self._target(obs) != expected or self.session.generation(*key) != generation
                    or getattr(desktop, "scope_generation", None) != scope
                    or getattr(desktop, "_scope_invalid", False)):
                raise TargetUnavailable(_REOBSERVE)
            self.snapshot = (*key, generation)
            self._observed_target = expected
            self._observed_scope = (desktop, scope)
            return obs
        except (sqlite3.Error, OSError) as exc:
            raise TargetUnavailable(_OFFLINE) from exc

    @contextmanager
    def reserve(self, stop, count):
        observed, self.snapshot = self.snapshot, None
        target, self._observed_target = self._observed_target, None
        scope, self._observed_scope = self._observed_scope, None
        if not observed:
            raise TargetUnavailable("Use bemtevi_observe antes de agir.")
        hwnd, pid, generation = observed
        try:
            with self.session.batch(hwnd, pid, generation, count, cancel_event=stop) as batch:
                if batch.stale:
                    raise TargetUnavailable(_REOBSERVE)
                if batch.cancelled:
                    raise TargetUnavailable("Lote cancelado pela central. Observe novamente.")
                target = target or (hwnd, pid)
                if (self.pid_lookup(hwnd) != pid or self.pid_lookup(target[0]) != target[1]
                        or (scope and (getattr(scope[0], "scope_generation", None) != scope[1]
                                       or getattr(scope[0], "_scope_invalid", False)))):
                    raise TargetUnavailable(_REOBSERVE)
                batch.observed_target = target
                batch.observed_scope = scope
                batch.failed = True
                yield batch
        except (sqlite3.Error, OSError) as exc:
            self.snapshot = None
            raise TargetUnavailable(_OFFLINE) from exc

    def check_target(self, batch, obs):
        expected = getattr(batch, "observed_target", (batch.hwnd, batch.pid))
        scope = getattr(batch, "observed_scope", None)
        if (batch.cancelled or self._target(obs) != expected
                or (scope and (getattr(scope[0], "scope_generation", None) != scope[1]
                                       or getattr(scope[0], "_scope_invalid", False)))):
            raise TargetUnavailable(_REOBSERVE)

    def verify(self, batch, obs):
        self.check_target(batch, obs)
        if not batch.mark_started():
            raise TargetUnavailable(_REOBSERVE)

    @contextmanager
    def task_scope(self, runner):
        """Reserve the initial target for a delegated Dive while its planner runs."""
        previous = runner.executor.batch_stop
        with self.reserve(runner.stop_event, 0) as batch:
            runner.executor.batch_stop = runner.stop_event
            runner.agent_batch = batch
            try:
                yield
                batch.failed = runner.status != "done"
            finally:
                runner.executor.batch_stop = previous
                runner.agent_batch = None
