"""Concurrent Windows message batches on explicitly selected workspaces."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from threading import Event, Lock

from .config import Config, runs_dir
from .core.batches import MAX_COMMANDS
from .core.documents import calc_location, check_location, is_calc
from .core.executor import Executor
from .core.focus import dialog_trigger
from .core.grammar import parse_line
from .core.hooks import InputMonitor
from .core.journal import new_run
from .core.policy import PolicyEngine, mode_from_str
from .core.types import Mode, Verdict
from .core.uia import runtime_key
from .core.workspace import WorkspaceDesktop, contains


def _parse_batches(hwnds, batches):
    if not 2 <= len(hwnds) <= 4 or any(type(h) is not int or h <= 0 for h in hwnds):
        raise ValueError("Escolha de duas a quatro janelas por HWND positivo.")
    if len(set(hwnds)) != len(hwnds):
        raise ValueError("HWND repetido.")
    if not isinstance(batches, list) or len(batches) != len(hwnds):
        raise ValueError("Forneça uma lista de comandos por HWND.")
    commands = []
    for batch in batches:
        if not isinstance(batch, list) or not batch or not all(isinstance(s, str) for s in batch):
            raise ValueError("Cada lote precisa de uma lista não vazia de comandos.")
        if len(batch) > MAX_COMMANDS:
            raise ValueError(f"Use até {MAX_COMMANDS} comandos por janela.")
        row = [parse_line(s) for s in batch]
        for cmd in row:
            if (
                cmd.kind not in {"click", "move", "drag"}
                or "via" in cmd.args
                or "ref" in cmd.args
                or cmd.args.get("button", "left") != "left"
                or cmd.args.get("count", 1) != 1
            ):
                raise ValueError("Use move, click simples ou drag com coordenadas locais.")
        commands.append(row)
    return commands


@contextmanager
def _reserve_process(pid):
    """One parallel session per PID, even across independent CLI processes."""
    import win32api
    import win32event
    import winerror

    handle = win32event.CreateMutex(None, False, rf"Local\BemteviParallel-{pid}")
    try:
        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            raise RuntimeError("Processo em uso por outra sessão paralela.")
        yield
    finally:
        handle.Close()


def _independent_window(hwnd):
    import win32gui

    return win32gui.GetAncestor(hwnd, 3) == hwnd  # GA_ROOTOWNER


@dataclass(frozen=True)
class _Target:
    hwnd: int
    pid: int
    process: str
    class_name: str
    title: str
    rect: tuple[int, int, int, int]

    @classmethod
    def read(cls, desktop, window):
        # WorkspaceDesktop.foreground() checks the live PID, class, executable and monitor.
        binding = desktop.bind
        if (not window or window.hwnd != binding.hwnd or binding.pid <= 0
                or not window.process.strip() or window.process == "?" or not window.class_name
                or not window.title.strip(" *") or not _independent_window(binding.hwnd)):
            raise RuntimeError("Janela independente ou processo não identificado.")
        return cls(window.hwnd, binding.pid, window.process.casefold(), window.class_name,
                   window.title, window.rect)


def _validate_targets(desktops, hwnds):
    targets = []
    rects = []
    for d, hwnd in zip(desktops, hwnds, strict=True):
        target = _Target.read(d, d.foreground())
        if target.hwnd != hwnd:
            raise RuntimeError("A janela vinculada não corresponde ao HWND solicitado.")
        for other in targets:
            if other.pid == target.pid:
                if other.process != target.process:
                    raise RuntimeError("Processo inconsistente para o mesmo PID.")
                if other.title.strip(" *").casefold() == target.title.strip(" *").casefold():
                    raise RuntimeError("Documentos com títulos indistinguíveis no mesmo processo.")
        targets.append(target)
        l, t, r, b = target.rect
        if not (
            l < r and t < b and contains(d.bind.monitor, (l, t)) and contains(d.bind.monitor, (r - 1, b - 1))
        ):
            raise RuntimeError("Mantenha a janela inteira no monitor secundário.")
        if any(l < x2 and t < y2 and x1 < r and y1 < b for x1, y1, x2, y2 in rects):
            raise RuntimeError("Janelas sobrepostas.")
        rects.append((l, t, r, b))
    return targets


def _document_ids(obs):
    ids = set()
    for element in obs.elements:
        if element.role == "DocumentControl":
            key = runtime_key(element.runtime_id or "")
            if not key or key in ids:
                raise RuntimeError("Documento sem identificador único.")
            ids.add(key)
    return ids


def _preflight(executor, cmd, mode, target, documents):
    desktop = executor.desktop
    obs = desktop.observe(private=True, include_image=False)
    if not obs.pinned or _Target.read(desktop, obs.foreground) != target:
        raise RuntimeError("A observação não corresponde à janela vinculada.")
    if is_calc(obs.foreground):
        check_location(None, calc_location(obs.elements))
    ids = _document_ids(obs)
    if ids != documents.setdefault(target, ids):
        raise RuntimeError("O documento da janela mudou.")
    if any(other.pid == target.pid and other != target and ids & previous
           for other, previous in documents.items()):
        raise RuntimeError("Documento compartilhado entre janelas.")
    decision = executor.policy.evaluate(cmd, executor.context(obs, mode))
    if decision.verdict != Verdict.ALLOW or dialog_trigger(cmd.kind, cmd.args, obs):
        raise RuntimeError("Rodada bloqueada pela política, por confirmação necessária ou por diálogo.")
    for suffix in ("1", "2") if cmd.kind == "drag" else ("",):
        point = obs.map_to_screen(cmd.args["x" + suffix], cmd.args["y" + suffix])
        desktop.point_on_target(desktop.bind.hwnd, *point)
    return obs


def run_parallel(
    hwnds: list[int],
    batches: list[list[str]],
    *,
    config: Config | None = None,
    stop: Event | None = None,
) -> list[int]:
    """Return completed command counts. A failure stops all pending work, without rollback."""
    commands = _parse_batches(hwnds, batches)
    cfg = config or Config.load()
    mode = mode_from_str(cfg.get("safety.mode"), Mode.REVIEW)
    if mode not in (Mode.REVIEW, Mode.AUTO):
        raise RuntimeError("O modo configurado não permite execução paralela.")
    cancelled = stop if stop is not None else Event()
    with ExitStack() as stack:
        desktops = []
        for slot, hwnd in enumerate(hwnds, 1):
            d = WorkspaceDesktop(
                f"hwnd:{hwnd}", transport="messages", max_elements=int(cfg.get("capture.max_elements", 120))
            )
            stack.callback(d.close)
            d.pointer.slot = slot
            d.pointer_enabled = str(cfg.get("overlay.cursor", "auto")).lower() not in ("off", "none", "0", "false", "")
            desktops.append(d)
        targets = _validate_targets(desktops, hwnds)
        for pid in sorted({target.pid for target in targets}):
            stack.enter_context(_reserve_process(pid))
        documents = {}
        monitor = InputMonitor(mouse_takeover=True)
        monitor.scope_fn = lambda p, fg: any(d.input_in_scope(p, fg) for d in desktops)
        monitor.on_activity = monitor.on_kill = cancelled.set
        stack.callback(monitor.stop)
        if not monitor.start() or not monitor._mouse_hook:
            raise RuntimeError("Monitoramento físico de teclado e mouse indisponível.")

        def interrupted():
            if cancelled.is_set():
                return True
            try:
                if not monitor._kbd_hook or not monitor._mouse_hook:
                    cancelled.set()
                for desktop, target in zip(desktops, targets, strict=True):
                    if _Target.read(desktop, desktop.foreground()) != target or desktop.pointer.error:
                        cancelled.set()
                    desktop._guard(desktop.bind.hwnd, None, cancelled.is_set)
            except Exception:
                cancelled.set()
            return cancelled.is_set()

        executors = []
        for d in desktops:
            d.connect_monitor(monitor, False)
            executor = Executor(d, PolicyEngine(cfg), cfg, monitor=monitor)
            executor.batch_stop = cancelled
            executor.pause_check = interrupted
            executors.append(executor)

        journal = new_run(runs_dir(), "parallel", {"mode": mode.value, "windows": len(desktops), "private": True})
        journal_lock = Lock()

        def execute(executor, cmd, obs):
            try:
                if interrupted():
                    raise RuntimeError("Rodada interrompida antes do envio.")
                decision, result = executor.execute(cmd, obs, mode, allow_confirm=False)
                failed = not result.ok or result.denied or result.simulated
                if failed:
                    cancelled.set()
                with journal_lock:
                    journal.add("command", kind=cmd.kind, raw=cmd.kind, slot=executor.desktop.pointer.slot,
                                decision={"verdict": decision.verdict.value},
                                action={"ok": result.ok, "ms": result.ms, "denied": result.denied})
                if failed:
                    raise RuntimeError(f"Falha no cursor {executor.desktop.pointer.slot}.")
            except BaseException:
                cancelled.set()
                raise

        def close_journal():
            journal.finish("stopped" if cancelled.is_set() else "done")

        stack.callback(close_journal)

        with ThreadPoolExecutor(max_workers=len(desktops)) as pool:
            try:
                for index in range(max(map(len, commands))):
                    if interrupted():
                        raise RuntimeError("Intervenção ou janela indisponível.")
                    jobs = []
                    for executor, batch, target in zip(executors, commands, targets, strict=True):
                        if index < len(batch):
                            cmd = batch[index]
                            jobs.append((executor, cmd, _preflight(executor, cmd, mode, target, documents)))
                    if interrupted():
                        raise RuntimeError("Rodada interrompida antes do envio.")
                    futures = [pool.submit(execute, *job) for job in jobs]
                    for future in futures:
                        future.result()
                    if interrupted():
                        raise RuntimeError("Lotes interrompidos.")
            except BaseException:
                cancelled.set()
                raise
    return list(map(len, commands))
