"""Bounded, local observation of one messages workspace during an MCP batch."""

from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import replace

from .affinity import TargetUnavailable
from .batches import arrows_only, counter_change, focused_document
from .desktop import WindowsDesktop
from .types import Command, Observation
from .winapi import window_pid

# PrintWindow can block in an unresponsive application. Never pile up workers.
_capture_slot = threading.Lock()


def can_watch(desktop):
    return bool(
        (getattr(desktop, "isolated", False) and getattr(desktop, "transport", None) == "messages")
        or (isinstance(desktop, WindowsDesktop) and desktop.window_capture_only and desktop.shared_input_locked)
    )


def _codex_window(hwnd, pid):
    import win32gui

    from . import windows

    if not pid or window_pid(hwnd) != pid or not win32gui.IsWindowEnabled(hwnd) or win32gui.IsIconic(hwnd):
        raise TargetUnavailable("Janela privada indisponível.")
    popup = win32gui.GetWindow(hwnd, 6)  # GW_ENABLEDPOPUP
    if popup and popup != hwnd and win32gui.IsWindowVisible(popup):
        raise TargetUnavailable("A janela abriu um diálogo.")
    return windows.window_info(hwnd)


def _points(cmd: Command):
    a = cmd.args
    if cmd.kind in ("click", "right", "double") and "ref" not in a:
        return ((a["x"], a["y"]),)
    if cmd.kind == "drag":
        return ((a["x1"], a["y1"]), (a["x2"], a["y2"]))
    return ()


class WindowWatch:
    """Keep one thumbnail and tiny fingerprints, never a queue of window images."""

    def __init__(self, desktop, obs: Observation, commands, batch_stop, *, navigation=False,
                 grid=False, interval=0.15, human_activity=lambda: False):
        self.desktop = desktop
        self.target = replace(obs.foreground) if obs.foreground else None
        self.private_window = isinstance(desktop, WindowsDesktop)
        self.pid = window_pid(self.target.hwnd) if self.private_window and self.target else None
        self.stop = batch_stop if batch_stop is not None else threading.Event()
        self.human_activity = human_activity
        self.navigation = navigation
        self.group_arrows = bool(
            navigation and len(commands) > 1 and arrows_only(commands)
            and obs.pinned and getattr(desktop, "isolated", False)
            and self.target and self.target.class_name == "Chrome_WidgetWin_1"
            and focused_document(obs.elements)
        )
        self.grid = grid
        self.interval = max(interval, 0.30 if navigation or grid else 0.05)
        self.points = {p for cmd in commands[1:] for p in _points(cmd)}
        self.first = commands[0]
        self.closed = threading.Event()
        self.request = threading.Event()
        self.ready = threading.Condition()
        self.worker = threading.Thread(target=self._run, name="bemtevi-window-watch", daemon=True)
        self.frames = self.changes = 0
        self.latest = None
        self.baseline = {}
        self.changed = set()
        self.error = ""
        self._requested = self._completed = 0
        self._before = None
        self.effects = []

    def __enter__(self):
        self.worker.start()
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self.closed.is_set():
            return
        with self.ready:
            self.closed.set()
            self.request.set()
            self.latest = None
            self._before = None
            self.baseline.clear()
            self.ready.notify_all()
        self.worker.join(timeout=0.05)

    def _validate(self):
        if self.closed.is_set() or self.stop.is_set() or self.human_activity():
            raise TargetUnavailable("Observação interrompida.")
        w = self.target
        if not w:
            raise TargetUnavailable("Janela indisponível.")
        live = _codex_window(w.hwnd, self.pid) if self.private_window else self.desktop._window()
        if (not w or not live or (w.hwnd, w.process, w.class_name, w.rect) !=
                (live.hwnd, live.process, live.class_name, live.rect)
                or (live.title != w.title and not (self.navigation and counter_change(w, live)))
                or (not self.private_window and self.desktop._dialog_visible())):
            raise TargetUnavailable("A janela vinculada mudou ou abriu um diálogo.")

    def _sample(self):
        from PIL import Image

        from .workspace import window_pixels

        self._validate()
        w = self.target
        with window_pixels(w.hwnd, w.rect) as image:
            self._validate()
            width, height = image.size
            if (width, height) != (w.rect[2] - w.rect[0], w.rect[3] - w.rect[1]):
                raise TargetUnavailable("Dimensão da janela mudou.")
            marks = {}
            for x, y in self.points:
                if not (0 <= x < width and 0 <= y < height):
                    raise TargetUnavailable("Coordenada fora da janela.")
                with image.crop((x - 16, y - 16, x + 17, y + 17)) as patch:
                    marks[x, y] = hashlib.blake2s(patch.tobytes(), digest_size=16).digest()
            with image.resize((96, 54), Image.Resampling.BOX) as thumb:
                return thumb.tobytes(), marks

    def _run(self):
        while not self.closed.is_set():
            self.request.wait(self.interval)
            if self.closed.is_set() or self.stop.is_set():
                return
            if self.grid and not self.request.is_set():
                # Calc is briefly in edit mode between typing and commit.
                # Never call PrintWindow in the middle of that transaction.
                continue
            try:
                if not _capture_slot.acquire(blocking=False):
                    raise TargetUnavailable("Captura anterior ainda ocupada.")
                try:
                    with self.ready:
                        self.request.clear()
                        request_id = self._requested
                    thumb, marks = self._sample()
                finally:
                    _capture_slot.release()
                with self.ready:
                    if self.closed.is_set() or self.stop.is_set():
                        return
                    if not self.frames:
                        self.baseline = marks
                    else:
                        self.changes += self.latest != thumb
                        self.changed = {p for p in marks if marks[p] != self.baseline[p]}
                    self.latest = thumb
                    self.frames += 1
                    self._completed = request_id
                    self.ready.notify_all()
            except Exception:
                with self.ready:
                    if not self.closed.is_set() and not self.stop.is_set():
                        self.error = "Janela indisponível, alterada ou observação interrompida."
                        self.stop.set()
                    self.ready.notify_all()
                return

    def _boundary(self, points=()):
        """One post-action sample is also the baseline for the next action."""
        with self.ready:
            since = time.monotonic()
            self._requested += 1
            self.request.set()
            while self._completed < self._requested:
                if self.stop.is_set() or self.closed.is_set() or time.monotonic() - since >= 1.5:
                    raise TargetUnavailable("Captura interrompida ou indisponível.")
                self.ready.wait(0.025)
            if self._before is not None:
                self.effects.append(self.changes > self._before)
            self._before = self.changes
            if self.changed.intersection(points):
                raise TargetUnavailable("A região do próximo clique ou arrasto mudou. Observe novamente.")

    def finish(self):
        """Call after the final successful primitive. Never replay uncertain input."""
        if self._before is not None:
            self._boundary()
            self._before = None

    def check(self, cmd: Command, obs: Observation):
        try:
            self._validate()
            if ((not obs.pinned and not self.private_window) or not obs.foreground
                    or obs.foreground.hwnd != self.target.hwnd):
                raise TargetUnavailable("Vínculo perdido.")
            if self.group_arrows and self._before is not None:
                # No coordinate targets. Keep the live guard on every key and
                # leave interim samples to the worker until the final boundary.
                return
            if self.grid and cmd.kind == "press":
                # The executor checks the live address both before and after
                # this commit. Sample the completed cell at the next boundary.
                return
            points = _points(cmd) if cmd is not self.first else ()
            self._boundary(points)
            self._validate()
        except TargetUnavailable:
            raise
        except Exception:
            raise TargetUnavailable("Não foi possível verificar a janela vinculada.") from None

    def summary(self):
        result = f"Janela local — {self.frames} amostra(s), {self.changes} mudança(s) na miniatura."
        if self.effects:
            unit = "seleção e célula concluída" if self.grid else "ação"
            if self.group_arrows:
                unit = "sequência completa de setas"
            result += f" Variação visual por {unit} (+ mudou, ? inconclusiva): " + "".join(
                "+" if changed else "?" for changed in self.effects
            ) + ". Verifique o resultado antes de concluir. Não repita ações incertas."
        return f"{result} {self.error}" if self.error else result
