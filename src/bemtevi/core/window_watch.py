"""Bounded, local observation of one messages workspace during an MCP batch."""

from __future__ import annotations

import hashlib
import json
import math
import threading
import time
from contextlib import contextmanager
from dataclasses import replace

from .affinity import TargetUnavailable
from .batches import arrows_only, counter_change, focused_document
from .desktop import WindowsDesktop
from .types import Command, Observation
from .winapi import window_pid

# PrintWindow can block in an unresponsive application. Different windows can
# be sampled independently, but a timed-out watcher keeps its target slot until
# the native call actually returns. This also caps orphaned workers per process.
_MAX_IN_FLIGHT_CAPTURES = 4
_capture_lock = threading.Lock()
_capture_targets: set[tuple[int, int]] = set()


class VisualRefreshRequired(TargetUnavailable):
    """The next coordinate was never dispatched because its visual patch changed."""


@contextmanager
def _capture_slot(target: tuple[int, int]):
    with _capture_lock:
        if target in _capture_targets:
            raise TargetUnavailable("Captura anterior ainda ocupada.")
        if len(_capture_targets) >= _MAX_IN_FLIGHT_CAPTURES:
            raise TargetUnavailable("Limite de capturas simultâneas atingido.")
        _capture_targets.add(target)
    try:
        yield
    finally:
        with _capture_lock:
            _capture_targets.remove(target)


def can_watch(desktop):
    return bool(
        (getattr(desktop, "isolated", False) and getattr(desktop, "transport", None) in ("messages", "cdp", "blender"))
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


def _points(cmd: Command, obs: Observation):
    a = cmd.args
    if cmd.kind in ("click", "right", "double"):
        if "ref" in a:
            element = obs.element(a["ref"])
            if not element:
                return ()
            return (obs.map_to_image(*element.center),)
        return ((a["x"], a["y"]),)
    if cmd.kind == "drag":
        return ((a["x1"], a["y1"]), (a["x2"], a["y2"]))
    return ()


def _path_samples(cmd: Command, obs: Observation, rect):
    """Bounded evidence near an actual proposed path, not a reconstructed drawing."""
    if cmd.kind != "drag":
        return ()
    a = cmd.args
    start, end = (a["x1"], a["y1"]), (a["x2"], a["y2"])
    if "curve" in a:
        from .curves import cubic_path

        try:
            points = cubic_path(start, a["curve"])
        except ValueError:
            return ()  # The command policy/executor owns invalid-path refusals.
    else:
        points = [start, *a.get("via", ()), end]
    # Sample by distance rather than vertex count. A long straight segment and
    # dense curves receive similar spatial coverage without retaining pixels.
    spans = [math.dist(a, b) for a, b in zip(points, points[1:], strict=False)]
    length = sum(spans)
    if not length:
        return ()
    samples = []
    segment = 0
    travelled = 0.0
    for index in range(9):
        distance = length * index / 8
        while segment < len(spans) - 1 and travelled + spans[segment] < distance:
            travelled += spans[segment]
            segment += 1
        ratio = min(1.0, (distance - travelled) / spans[segment]) if spans[segment] else 0.0
        a, b = points[segment:segment + 2]
        sx, sy = obs.map_to_screen(a[0] + ratio * (b[0] - a[0]), a[1] + ratio * (b[1] - a[1]))
        if rect[0] <= sx < rect[2] and rect[1] <= sy < rect[3]:
            samples.append((sx - rect[0], sy - rect[1]))
    return tuple(dict.fromkeys(samples))


class WindowWatch:
    """Keep one thumbnail and tiny fingerprints, never a queue of window images."""

    def __init__(self, desktop, obs: Observation, commands, batch_stop, *, navigation=False,
                 grid=False, interval=0.15, human_activity=lambda: False):
        self.desktop = desktop
        self.target = replace(obs.foreground) if obs.foreground else None
        self.geometry = (obs.capture, obs.image_size, obs.private, obs.pinned)
        self.private_window = isinstance(desktop, WindowsDesktop)
        self.pid = (window_pid(self.target.hwnd) if self.private_window and self.target
                    else getattr(getattr(desktop, "bind", None), "pid", None))
        self.scope_generation = getattr(desktop, "scope_generation", None)
        self.stop = batch_stop if batch_stop is not None else threading.Event()
        self.human_activity = human_activity
        self.navigation = navigation
        self.group_arrows = bool(
            navigation and len(commands) > 1 and arrows_only(commands)
            and obs.pinned and getattr(desktop, "isolated", False)
            and self.target and self.target.class_name == "Chrome_WidgetWin_1"
            and focused_document(obs.elements)
        )
        self.cooperative_blender = bool(
            obs.pinned and getattr(desktop, "isolated", False)
            and getattr(desktop, "transport", None) == "blender"
            and self.pid and self.target and self.target.class_name == "GHOST_WindowClass"
        )
        self.group_keys = self.cooperative_blender and not grid
        self._last_checked_kind = None
        self.grouped_keys = 0
        self.grid = grid
        self.interval = max(interval, 0.30 if navigation or grid else 0.05)
        self.points = {p for cmd in commands[1:] for p in _points(cmd, obs)}
        self.paths = {id(cmd): samples for cmd in commands
                      if self.target and (samples := _path_samples(cmd, obs, self.target.rect))}
        self.sample_points = self.points | {point for path in self.paths.values() for point in path}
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
        self.latest_marks = {}
        self._path_before = None
        self.path_evidence = []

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
            self.latest_marks.clear()
            self._path_before = None
            self._before = None
            self.baseline.clear()
            self.ready.notify_all()
        self.worker.join(timeout=0.05)

    def _validate(self):
        if self.closed.is_set() or self.stop.is_set() or self.human_activity():
            raise TargetUnavailable("Observação interrompida.")
        self._validate_target()

    def _validate_target(self):
        w = self.target
        if not w or getattr(self.desktop, "scope_generation", None) != self.scope_generation:
            raise TargetUnavailable("Janela indisponível ou vínculo alterado.")
        live = _codex_window(w.hwnd, self.pid) if self.private_window else self.desktop._window()
        if (not w or not live or (w.hwnd, w.process, w.class_name, w.rect) !=
                (live.hwnd, live.process, live.class_name, live.rect)
                or (self.cooperative_blender and getattr(getattr(self.desktop, "bind", None), "pid", None) != self.pid)
                or not (self._same_document_title(live) or (self.navigation and counter_change(w, live)))
                or (not self.private_window and self.desktop._dialog_visible())):
            raise TargetUnavailable("A janela vinculada mudou ou abriu um diálogo.")
        return live

    def _same_document_title(self, live):
        if self.cooperative_blender:
            # Blender adds/removes a leading unsaved-changes marker when a
            # project is edited/saved. Keep the rest of the title exact; the
            # cooperative binding independently pins the original project.
            return live.title.removeprefix("* ") == self.target.title.removeprefix("* ")
        return live.title == self.target.title

    def verify_refresh(self, obs=None):
        """Validate a new capture from the exact old target after cancelling a patch change.

        Closing the sampler is permitted; a lost lease, operator interruption,
        any target/dialog change, or a still-running capture is not recoverable.
        """
        if (self.stop.is_set() or self.human_activity() or self.error or not self.closed.is_set()
                or self.worker.is_alive()):
            raise TargetUnavailable("Não foi possível validar uma observação de recuperação.")
        if not self.private_window and getattr(getattr(self.desktop, "bind", None), "pid", None) != self.pid:
            raise TargetUnavailable("O processo da janela vinculada mudou.")
        live = self._validate_target()
        if not self._same_document_title(live):
            raise TargetUnavailable("O documento vinculado mudou.")
        if obs is not None:
            surface = obs.foreground
            if (not surface or (surface.hwnd, surface.process, surface.class_name, surface.rect, surface.title)
                    != (live.hwnd, live.process, live.class_name, live.rect, live.title)
                    or (obs.capture, obs.image_size, obs.private, obs.pinned) != self.geometry):
                raise TargetUnavailable("O quadro de recuperação não corresponde à janela vinculada.")

    def _sample(self):
        from PIL import Image

        from .workspace import window_pixels

        self._validate()
        w = self.target
        capture = getattr(self.desktop, "capture_pixels", None) or window_pixels
        with capture(w.hwnd, w.rect) as image:
            self._validate()
            width, height = image.size
            if (width, height) != (w.rect[2] - w.rect[0], w.rect[3] - w.rect[1]):
                raise TargetUnavailable("Dimensão da janela mudou.")
            marks = {}
            for x, y in self.sample_points:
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
                if not self.target or not self.target.hwnd or not self.pid:
                    raise TargetUnavailable("Janela indisponível.")
                with _capture_slot((self.target.hwnd, self.pid)):
                    with self.ready:
                        self.request.clear()
                        request_id = self._requested
                    thumb, marks = self._sample()
                with self.ready:
                    if self.closed.is_set() or self.stop.is_set():
                        return
                    if not self.frames:
                        self.baseline = marks
                    else:
                        self.changes += self.latest != thumb
                        self.changed = {p for p in marks if marks[p] != self.baseline[p]}
                    self.latest = thumb
                    self.latest_marks = marks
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
            if self._path_before is not None:
                local_changes = sum(self.latest_marks.get(p) != digest for p, digest in self._path_before.items())
                self.path_evidence.append({"sampled": len(self._path_before), "changed": local_changes,
                                           "effect": "local_change_observed" if local_changes else "no_local_change_observed"})
                self._path_before = None
            self._before = self.changes
            if self.changed.intersection(points):
                raise VisualRefreshRequired("A região do próximo clique ou arrasto mudou. Observe novamente.")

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
            if (self.group_keys and self._before is not None and cmd.kind == "press"
                    and self._last_checked_kind == "press"):
                # The preceding action and this key have no pixel target. The
                # target/dialog/operator checks above and normal executor and
                # app-local input guards still run for every key. A subsequent
                # coordinate action takes its ordinary visual boundary.
                self.grouped_keys += 1
                return
            if self.grid and cmd.kind == "press":
                # The executor checks the live address both before and after
                # this commit. Sample the completed cell at the next boundary.
                return
            points = _points(cmd, obs) if cmd is not self.first else ()
            self._boundary(points)
            self._validate()
            self._last_checked_kind = cmd.kind
            samples = self.paths.get(id(cmd))
            if samples:
                with self.ready:
                    self._path_before = {p: self.latest_marks[p] for p in samples}
        except VisualRefreshRequired:
            self._validate()
            raise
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
            elif self.grouped_keys:
                unit = "ação ou sequência completa de teclas"
            result += f" Variação visual por {unit} (+ mudou, ? inconclusiva): " + "".join(
                "+" if changed else "?" for changed in self.effects
            ) + ". Verifique o resultado antes de concluir. Não repita ações incertas."
        if self.path_evidence:
            result += "\nPATH VISUAL EVIDENCE: " + json.dumps(self.path_evidence, separators=(",", ":"))
            result += "\nA dispatch receipt is not proof of a completed drag. Inspect paths with no local change; do not blindly repeat them."
        return f"{result} {self.error}" if self.error else result
