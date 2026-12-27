"""Local, mouse-only demonstrations bound to a selected Windows application."""

from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .config import Config, runs_dir
from .core.executor import Executor
from .core.focus import dialog_trigger
from .core.hooks import InputMonitor
from .core.journal import new_run
from .core.policy import PolicyEngine
from .core.privacy import check_hwnd, protected
from .core.types import Command, Mode, Verdict
from .core.winapi import enable_dpi_awareness, window_pid
from .core.workspace import WorkspaceDesktop, contains

MAX_ACTIONS = 128
MAX_SECONDS = 300
MAX_FILE = 128 * 1024
ROLES = frozenset({
    "ButtonControl", "CheckBoxControl", "RadioButtonControl", "TabItemControl",
    "ListItemControl", "TreeItemControl", "SliderControl", "ThumbControl",
    "ScrollBarControl", "MenuItemControl", "HyperlinkControl", "SplitButtonControl",
    "ListControl", "TreeControl", "PaneControl",
})
FORBIDDEN_ROLES = {"EditControl", "ComboBoxControl", "DocumentControl"}
Point = tuple[int, int]
Rect = tuple[int, int, int, int]
_DIGEST = r"^[0-9a-f]{64}$"
_INVALID = "Rotina inválida ou controle sem evidência suficiente."


class _Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Anchor(_Schema):
    role: str
    rect: Rect
    semantic: str = Field(pattern=_DIGEST)
    visual: str = Field(pattern=_DIGEST)


class Gesture(_Schema):
    kind: Literal["click", "drag", "scroll"]
    points: tuple[Point, ...]
    anchors: tuple[Anchor, ...]
    button: Literal["left", "right"] = "left"
    dx: int = Field(default=0, ge=-16, le=16)
    dy: int = Field(default=0, ge=-16, le=16)

    @model_validator(mode="after")
    def check_gesture(self):
        count = 2 if self.kind == "drag" else 1
        if len(self.points) != count or len(self.anchors) != count:
            raise ValueError(_INVALID)
        if self.kind == "scroll":
            if self.button != "left" or bool(self.dx) == bool(self.dy):
                raise ValueError(_INVALID)
        elif self.dx or self.dy or self.kind == "drag" and self.button != "left":
            raise ValueError(_INVALID)
        if self.kind == "click" and self.anchors[0].role in ("PaneControl", "ListControl", "TreeControl"):
            raise ValueError(_INVALID)
        if self.kind == "drag" and self.points[0] == self.points[1]:
            raise ValueError(_INVALID)
        for point, anchor in zip(self.points, self.anchors, strict=True):
            if anchor.role not in ROLES or not contains(anchor.rect, point):
                raise ValueError(_INVALID)
        return self

    def command(self) -> Command:
        x, y = self.points[0]
        if self.kind == "drag":
            x2, y2 = self.points[1]
            return Command("drag", {"x1": x, "y1": y, "x2": x2, "y2": y2})
        if self.kind == "scroll":
            return Command("scroll", {"x": x, "y": y, "dx": self.dx, "dy": self.dy})
        return Command("click", {"x": x, "y": y, "button": self.button})


class Routine(_Schema):
    version: Literal[1]
    application: str = Field(min_length=1, max_length=128, pattern=r"^[\w .()\-]+\.exe$")
    identity: str = Field(pattern=_DIGEST)
    size: tuple[int, int]
    dpi: int = Field(ge=48, le=768)
    actions: tuple[Gesture, ...] = Field(min_length=1, max_length=MAX_ACTIONS)

    @model_validator(mode="after")
    def check_bounds(self):
        w, h = self.size
        if protected(self.application) or not (0 < w <= 16384 and 0 < h <= 16384):
            raise ValueError(_INVALID)
        for action in self.actions:
            for point, anchor in zip(action.points, action.anchors, strict=True):
                l, t, r, b = anchor.rect
                if not (0 <= l < r <= w and 0 <= t < b <= h and contains(anchor.rect, point)):
                    raise ValueError(_INVALID)
        return self


def _validated(routine: Routine) -> Routine:
    # Revalidate even instances constructed through pydantic's unchecked model_construct.
    return Routine.model_validate_json(routine.model_dump_json())


def load_routine(path: str | Path) -> Routine:
    try:
        with Path(path).open("rb") as file:
            raw = file.read(MAX_FILE + 1)
        if len(raw) > MAX_FILE:
            raise ValueError(_INVALID)
        return Routine.model_validate_json(raw)
    except (ValueError, OSError):
        raise ValueError(_INVALID) from None


def save_routine(routine: Routine, path: str | Path) -> None:
    raw = _validated(routine).model_dump_json(indent=2)
    # Refuse to replace a file that may belong to a different demonstration.
    with Path(path).open("x", encoding="utf-8") as file:
        file.write(raw + "\n")


def preview_routine(routine: Routine) -> dict:
    routine = _validated(routine)
    return {
        "version": routine.version, "application": routine.application,
        "size": list(routine.size), "action_count": len(routine.actions),
        "actions": [
            {"kind": a.kind, "points": [list(p) for p in a.points],
             **({"button": a.button} if a.kind == "click" else {}),
             **({"dx": a.dx, "dy": a.dy} if a.kind == "scroll" else {})}
            for a in routine.actions
        ],
    }


def _digest(*values) -> str:
    return hashlib.sha256(json.dumps(values, ensure_ascii=True).encode()).hexdigest()


def _local(rect: Rect, point: Point) -> Point:
    return point[0] - rect[0], point[1] - rect[1]


def _screen(rect: Rect, point: Point) -> Point:
    return point[0] + rect[0], point[1] + rect[1]


class _WindowsTarget:
    """Use no GetWindowText, UIA Name, Value or text patterns while recording."""

    def __init__(self, hwnd: int):
        if os.name != "nt" or type(hwnd) is not int or hwnd <= 0:
            raise ValueError("Selecione explicitamente uma janela Windows por HWND.")
        import win32gui

        enable_dpi_awareness()
        self.gui = win32gui
        self.hwnd = hwnd
        self.pid = check_hwnd(hwnd)
        self.application, self.identity, self.rect, self.dpi = self._read()
        self.size = self.rect[2] - self.rect[0], self.rect[3] - self.rect[1]

    def _read(self):
        import ntpath
        from ctypes import wintypes

        from .core import windows
        from .core.winapi import process_elevated, self_elevated

        h, gui = self.hwnd, self.gui
        if (check_hwnd(h) != self.pid or not windows.window_alive(h)
                or gui.GetAncestor(h, 3) != h or not gui.IsWindowEnabled(h)):
            raise RuntimeError("Janela selecionada indisponível.")
        elevated = process_elevated(self.pid)
        if elevated is None or elevated and not self_elevated():
            raise RuntimeError("Não foi possível comprovar acesso à janela.")
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        api.OpenProcess.restype = wintypes.HANDLE
        api.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
        ]
        api.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = api.OpenProcess(0x1000, False, self.pid)
        if not handle:
            raise RuntimeError("Identidade de aplicativo indisponível.")
        try:
            path = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(path))
            if not api.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
                raise RuntimeError("Identidade de aplicativo indisponível.")
            application = ntpath.basename(path.value).casefold()
            identity = _digest(path.value.casefold(), gui.GetClassName(h))
        finally:
            api.CloseHandle(handle)
        user = ctypes.WinDLL("user32", use_last_error=True)
        user.GetDpiForWindow.argtypes = [wintypes.HWND]
        user.GetDpiForWindow.restype = wintypes.UINT
        dpi = user.GetDpiForWindow(h)
        return application, identity, tuple(gui.GetWindowRect(h)), dpi

    def check(self):
        if self._read() != (self.application, self.identity, self.rect, self.dpi):
            raise RuntimeError("A janela ou sua geometria mudou.")

    def stable(self):
        h = self.hwnd
        return (self.gui.IsWindow(h) and self.gui.IsWindowVisible(h)
                and not self.gui.IsIconic(h) and window_pid(h) == self.pid
                and tuple(self.gui.GetWindowRect(h)) == self.rect)

    def manual_scope(self, point: Point) -> bool:
        return self.gui.GetForegroundWindow() == self.hwnd and self.owns_point(point)

    def owns_point(self, point: Point) -> bool:
        if not contains(self.rect, point):
            return False
        l, t, r, b = self.gui.GetClientRect(self.hwnd)
        client = (*self.gui.ClientToScreen(self.hwnd, (l, t)),
                  *self.gui.ClientToScreen(self.hwnd, (r, b)))
        if not contains(client, point):
            return False
        child = self.gui.WindowFromPoint(point)
        return bool(child and self.gui.GetAncestor(child, 2) == self.hwnd and window_pid(child) == self.pid)

    def anchor(self, point: Point) -> Anchor:
        import uiautomation as auto

        self.check()
        if not self.owns_point(point):
            raise RuntimeError("Controle fora da janela selecionada.")
        with auto.UIAutomationInitializerInThread():
            root_control = auto.ControlFromHandle(self.hwnd)
            if not root_control:
                raise RuntimeError("Controle raiz indisponível.")
            root_id = root_control.GetRuntimeId()
            ctrl = auto.ControlFromPoint(*point)
            chosen = None
            root = False
            chain = []
            for _ in range(24):
                if ctrl is None or ctrl.ProcessId != self.pid or ctrl.IsPassword:
                    break
                role = ctrl.ControlTypeName
                if role in FORBIDDEN_ROLES:
                    raise RuntimeError("Controle de conteúdo não gravável.")
                chain.append((role, ctrl.AutomationId or "", ctrl.ClassName or ""))
                if chosen is None and role in ROLES and ctrl.IsEnabled and not ctrl.IsOffscreen:
                    box = ctrl.BoundingRectangle
                    rect = (box.left, box.top, box.right, box.bottom)
                    if contains(rect, point):
                        chosen = role, rect
                if ctrl.GetRuntimeId() == root_id:
                    root = True
                    break
                ctrl = ctrl.GetParentControl()
            if not root or not chosen:
                raise RuntimeError("Controle sem identificação segura.")
            role, (l, t, r, b) = chosen
            rect = (*_local(self.rect, (l, t)), *_local(self.rect, (r, b)))
            if not (0 <= rect[0] < rect[2] <= self.size[0] and 0 <= rect[1] < rect[3] <= self.size[1]):
                raise RuntimeError("Controle fora dos limites da janela.")
            # Sample only pixels that are currently owned by the selected window.
            # No frame, raw pixel, label or control identifier is persisted.
            pixels = self._visual((l, t, r, b))
            self.check()
            if not self.owns_point(point):
                raise RuntimeError("Controle mudou durante a leitura.")
            return Anchor(role=role, rect=rect, semantic=_digest(chain), visual=pixels)

    def _visual(self, rect: Rect) -> str:
        l, t, r, b = rect
        samples = []
        dc = self.gui.GetWindowDC(self.hwnd)
        if not dc:
            raise RuntimeError("Evidência visual indisponível.")
        try:
            for row in range(9):
                for column in range(9):
                    x = l + (r - l - 1) * column // 8
                    y = t + (b - t - 1) * row // 8
                    if not self.owns_point((x, y)):
                        raise RuntimeError("Controle encoberto.")
                    color = self.gui.GetPixel(dc, *_local(self.rect, (x, y)))
                    if color == -1 or color == 0xFFFFFFFF:
                        raise RuntimeError("Evidência visual indisponível.")
                    samples.append(color)
        finally:
            self.gui.ReleaseDC(self.hwnd, dc)
        if len(set(samples)) < 2:
            raise RuntimeError("Controle sem evidência visual distinta.")
        return _digest(samples)


def _bounded_anchor(target, point, *, timeout=0.25):
    """A stalled accessibility provider must not block the human mouse hook."""
    result = []
    finished = threading.Event()

    def capture():
        try:
            result.append(target.anchor(point))
        except Exception:
            pass
        finally:
            finished.set()

    worker = threading.Thread(target=capture, daemon=True, name="bemtevi-demonstration-anchor")
    worker.start()
    if not finished.wait(timeout) or not result:
        raise RuntimeError("Controle sem evidência visual ou semântica disponível.")
    return result[0]


class _MouseHook:
    """Low-level physical mouse only. Never install a keyboard hook."""

    def __init__(self, recorder):
        self.recorder = recorder
        self.ready = threading.Event()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True, name="bemtevi-demonstration")
        self.available = False

    def start(self):
        self.thread.start()
        return self.ready.wait(2) and self.available

    def close(self):
        self.stop.set()
        if self.thread is not threading.current_thread():
            self.thread.join(timeout=2)

    def _run(self):
        import win32gui

        from .core import hooks

        def callback(code, message, pointer):
            try:
                if code >= 0 and not self.stop.is_set():
                    event = ctypes.cast(pointer, ctypes.POINTER(hooks.MSLLHOOKSTRUCT)).contents
                    if not event.flags & (hooks.LLMHF_INJECTED | hooks.LLMHF_LOWER_IL_INJECTED):
                        delta = ctypes.c_short(event.mouseData >> 16).value
                        self.recorder._event(message, (event.pt.x, event.pt.y), delta)
            except Exception:
                self.recorder._fail()
            return hooks.user32.CallNextHookEx(None, code, message, pointer)

        proc = hooks.HOOKPROC(callback)
        hook = hooks.user32.SetWindowsHookExW(hooks.WH_MOUSE_LL, proc, None, 0)
        self.available = bool(hook)
        self.ready.set()
        if not hook:
            return
        try:
            while not self.stop.wait(0.015):
                if not self.recorder._tick():
                    break
                win32gui.PumpWaitingMessages()
        except Exception:
            self.recorder._fail()
        finally:
            hooks.user32.UnhookWindowsHookEx(hook)
            self.available = False


class DemonstrationRecorder:
    def __init__(self, hwnd: int, *, max_seconds: int = 120, indicator: Callable[[], bool]):
        if type(max_seconds) is not int or not 1 <= max_seconds <= MAX_SECONDS or not callable(indicator):
            raise ValueError("Duração ou indicador inválido.")
        self.target = _WindowsTarget(hwnd)
        self.indicator = indicator
        self.max_seconds = max_seconds
        self._state = "idle"
        self._lock = threading.RLock()
        self._hook = None
        self._deadline = 0.0
        self._actions: list[Gesture] = []
        self._pending = None

    @property
    def state(self):
        return self._state

    @property
    def action_count(self):
        return len(self._actions)

    def _visible(self):
        try:
            return self.indicator() is True
        except Exception:
            return False

    def start(self):
        with self._lock:
            if self._state != "idle" or not self._visible():
                raise RuntimeError("Mostre o indicador antes de iniciar a gravação.")
            self.target.check()
            self._deadline = time.monotonic() + self.max_seconds
            self._state = "recording"
            self._hook = _MouseHook(self)
        if not self._hook.start():
            self._fail()
            self._hook.close()
            raise RuntimeError("Observação física de mouse indisponível.")

    def _fail(self):
        with self._lock:
            if self._state in ("recording", "paused"):
                self._state = "failed"
                self._pending = None
                self._actions.clear()

    def _tick(self):
        with self._lock:
            if self._state not in ("recording", "paused"):
                return False
            if not self._visible() or not self.target.stable():
                self._fail()
                return False
            if time.monotonic() >= self._deadline:
                self._state = "stopped"
                self._pending = None
                return False
            return True

    def pause(self):
        with self._lock:
            if self._state != "recording":
                raise RuntimeError("A gravação não está ativa.")
            self._state = "paused"
            self._pending = None

    def resume(self):
        with self._lock:
            if self._state != "paused" or not self._tick():
                raise RuntimeError("A gravação não pode ser retomada.")
            self.target.check()
            self._state = "recording"

    def cancel(self):
        with self._lock:
            self._state = "cancelled"
            self._pending = None
            self._actions.clear()
        if self._hook is not None:
            self._hook.close()

    def stop(self) -> Routine:
        with self._lock:
            if self._state not in ("recording", "paused", "stopped"):
                raise RuntimeError("Nenhuma gravação válida.")
            self._state = "stopped"
            self._pending = None
        if self._hook is not None:
            self._hook.close()
        with self._lock:
            if not self._actions:
                raise RuntimeError("Gravação sem ações completas.")
            return Routine(version=1, application=self.target.application, identity=self.target.identity,
                           size=self.target.size, dpi=self.target.dpi, actions=tuple(self._actions))

    def _append(self, action):
        self._actions.append(action)
        if len(self._actions) >= MAX_ACTIONS:
            self._state = "stopped"
            self._pending = None

    def _event(self, message: int, point: Point, delta: int = 0):
        from .core import hooks

        with self._lock:
            if not self._tick() or self._state != "recording":
                return
            if not self.target.manual_scope(point):
                if self._pending is not None:
                    self._fail()
                return
            if message == hooks.WM_MOUSEMOVE:
                if self._pending is not None:
                    path = self._pending[2]
                    if len(path) >= 2048:
                        self._fail()
                    else:
                        path.append(point)
                return
            if message in (hooks.WM_LBUTTONDOWN, hooks.WM_RBUTTONDOWN):
                if self._pending is not None:
                    self._fail()
                    return
                button = "left" if message == hooks.WM_LBUTTONDOWN else "right"
                self._pending = (button, _bounded_anchor(self.target, point), [point])
            elif message in (hooks.WM_LBUTTONUP, hooks.WM_RBUTTONUP):
                if self._pending is None:
                    return
                button, anchor, path = self._pending
                self._pending = None
                if (message == hooks.WM_LBUTTONUP) != (button == "left"):
                    self._fail()
                    return
                start = path[0]
                local_start = _local(self.target.rect, start)
                distance = math.dist(start, point)
                if distance < 4 and all(math.dist(start, p) < 4 for p in path):
                    if anchor.role in ("PaneControl", "ListControl", "TreeControl"):
                        self._fail()
                        return
                    self._append(Gesture(kind="click", points=(local_start,), anchors=(anchor,), button=button))
                    return
                if button != "left" or distance < 4 or not _straight(path, start, point):
                    self._fail()
                    return
                end = _bounded_anchor(self.target, point)
                self._append(Gesture(kind="drag", points=(local_start, _local(self.target.rect, point)),
                                     anchors=(anchor, end)))
            elif message in (hooks.WM_MOUSEWHEEL, hooks.WM_MOUSEHWHEEL):
                if self._pending is not None or delta % 120 or not 1 <= abs(delta // 120) <= 16:
                    self._fail()
                    return
                steps = delta // 120
                dx = steps if message == hooks.WM_MOUSEHWHEEL else 0
                dy = -steps if message == hooks.WM_MOUSEWHEEL else 0
                self._append(Gesture(kind="scroll", points=(_local(self.target.rect, point),),
                                     anchors=(_bounded_anchor(self.target, point),), dx=dx, dy=dy))
            else:
                self._fail()


def _straight(path, start, end):
    """Messages replay straight drags only; reject loops and curved gestures."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    projections = [((p[0] - start[0]) * dx + (p[1] - start[1]) * dy) / length for p in path]
    return all(abs((p[0] - start[0]) * dy - (p[1] - start[1]) * dx) / length <= 6 for p in path) and all(
        -4 <= projection <= length + 4 for projection in projections
    ) and all(b >= a - 4 for a, b in zip(projections, projections[1:], strict=False))


class _ReplayDesktop(WorkspaceDesktop):
    """Recheck the same evidence at the final message dispatch boundary."""

    expected: Gesture | None = None
    target: _WindowsTarget

    def verify(self):
        action = self.expected
        if action is None:
            raise RuntimeError("Ação fora da rotina.")
        self.target.check()
        for point, anchor in zip(action.points, action.anchors, strict=True):
            xy = _screen(self.target.rect, point)
            self.point_on_target(self.bind.hwnd, *xy)
            if _bounded_anchor(self.target, xy, timeout=0.75) != anchor:
                raise RuntimeError("Controle visual ou semântico diferente.")

    def click_background(self, *args, **kwargs):
        self.verify()
        return super().click_background(*args, **kwargs)

    def drag_background(self, *args, **kwargs):
        self.verify()
        return super().drag_background(*args, **kwargs)

    def scroll_background_guarded(self, *args, **kwargs):
        self.verify()
        return super().scroll_background_guarded(*args, **kwargs)


def replay_routine(
    routine: Routine, hwnd: int, *, approved: bool = False,
    stop: threading.Event | None = None, config: Config | None = None,
) -> int:
    """Review and execute the recorded gestures through the shared agent queue."""
    from .agent_hub import AgentHub

    routine = _validated(routine)
    if approved is not True:
        raise PermissionError("Revise a rotina e confirme o alvo antes de executar.")
    cfg = config or Config.load()
    if cfg.get("safety.mode") != Mode.REVIEW.value:
        raise RuntimeError("A execução exige o modo review.")
    if len(routine.actions) > int(cfg.get("safety.max_actions", MAX_ACTIONS)):
        raise RuntimeError("Rotina acima do limite configurado de ações.")
    target = _WindowsTarget(hwnd)
    if (routine.application, routine.identity, routine.size, routine.dpi) != (
            target.application, target.identity, target.size, target.dpi):
        raise RuntimeError("Aplicativo, tamanho ou escala diferente da demonstração.")
    cancelled = stop if stop is not None else threading.Event()
    deadline = time.monotonic() + int(cfg.get("safety.max_runtime_s", 600))
    desktop = _ReplayDesktop(f"hwnd:{hwnd}:pid:{target.pid}", transport="messages")
    desktop.target = target
    # The cursor sprite could obscure the exact pixel evidence of the next control.
    desktop.pointer_enabled = False
    input_monitor = InputMonitor(mouse_takeover=True)

    def interrupted():
        try:
            if (not input_monitor._mouse_hook or not input_monitor._kbd_hook
                    or not target.stable() or time.monotonic() >= deadline):
                cancelled.set()
        except Exception:
            cancelled.set()
        return cancelled.is_set()
    session = None
    journal = None
    completed = 0
    try:
        if not desktop.isolated or desktop.transport != "messages":
            raise RuntimeError("Transporte de janela indisponível.")
        input_monitor.scope_fn = desktop.input_in_scope
        input_monitor.on_activity = input_monitor.on_kill = cancelled.set
        if not input_monitor.start() or not input_monitor._mouse_hook:
            raise RuntimeError("Monitor de intervenção indisponível.")
        desktop.connect_monitor(input_monitor, False)
        executor = Executor(desktop, PolicyEngine(cfg), cfg, monitor=input_monitor, background=True)
        executor.batch_stop = cancelled
        executor.pause_check = interrupted
        session = AgentHub().register("Rotina")
        generation = session.observe(hwnd, target.pid)
        if generation is None or interrupted():
            raise RuntimeError("Janela ocupada ou execução interrompida.")
        # A separate watcher also cancels while waiting for another process's batch.
        monitor_done = threading.Event()

        def monitor():
            while not monitor_done.wait(0.02):
                if interrupted():
                    return

        watcher = threading.Thread(target=monitor, daemon=True, name="bemtevi-demonstration-replay")
        watcher.start()
        try:
            with session.batch(hwnd, target.pid, generation, len(routine.actions), cancel_event=cancelled) as batch:
                if batch.cancelled or batch.stale:
                    raise RuntimeError("A janela mudou na fila de agentes.")
                journal = new_run(runs_dir(), "demonstration", {"mode": "review", "private": True})
                for action in routine.actions:
                    if interrupted() or batch.cancelled:
                        raise RuntimeError("Rotina interrompida.")
                    obs = desktop.observe(private=True, include_image=False, target_hwnd=hwnd)
                    if not obs.pinned or not obs.foreground or obs.foreground.hwnd != hwnd:
                        raise RuntimeError("Observação fora da janela selecionada.")
                    cmd = action.command()
                    # Only live policy evaluation uses control names. The routine, logs and
                    # displayed errors contain no names or other content from this observation.
                    desktop.expected = action
                    desktop.verify()
                    for point, anchor in zip(action.points, action.anchors, strict=True):
                        xy = _screen(target.rect, point)
                        elements = [el for el in obs.elements if contains(el.rect, xy)]
                        matched = [el for el in elements if el.role == anchor.role
                                   and el.rect == (*_screen(target.rect, anchor.rect[:2]),
                                                   *_screen(target.rect, anchor.rect[2:]))]
                        if (len(matched) != 1 or matched[0].password or not matched[0].enabled
                                or not desktop.validate_element(hwnd, matched[0])):
                            raise RuntimeError("Controle não validado pela observação atual.")
                        if any(el.password or executor.policy.risky_text(el.name) for el in elements):
                            raise RuntimeError("Controle de risco bloqueado.")
                    decision = executor.policy.evaluate(cmd, executor.context(obs, Mode.REVIEW))
                    if decision.verdict != Verdict.ALLOW or dialog_trigger(cmd.kind, cmd.args, obs):
                        raise RuntimeError("Ação bloqueada pela política de revisão.")
                    if interrupted() or not batch.mark_started():
                        raise RuntimeError("Rotina interrompida antes do envio.")
                    decision, result = executor.execute(cmd, obs, Mode.REVIEW, allow_confirm=False)
                    ok = decision.verdict == Verdict.ALLOW and result.ok and not result.denied and not result.simulated
                    journal.add("command", kind=cmd.kind, decision={"verdict": decision.verdict.value},
                                action={"ok": ok, "ms": result.ms})
                    if not ok or interrupted() or batch.cancelled:
                        raise RuntimeError("Ação não confirmada. Confira a janela antes de continuar.")
                    completed += 1
                    batch.progress(cmd.kind)
        finally:
            monitor_done.set()
            watcher.join(timeout=1)
    except Exception:
        cancelled.set()
        raise RuntimeError(f"Rotina interrompida após {completed} ações completas.") from None
    finally:
        try:
            input_monitor.stop()
            if journal is not None:
                journal.finish("stopped" if cancelled.is_set() else "done", completed=completed)
        finally:
            try:
                if session is not None:
                    session.close()
            finally:
                desktop.close()
    return completed
