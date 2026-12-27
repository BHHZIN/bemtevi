"""Bounded literal Calc grids. Each type and commit is a normal executor action."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from threading import get_ident

from .affinity import TargetUnavailable
from .batches import MAX_COMMANDS
from .documents import calc_location, is_calc
from .types import Command, CommandParseError, Observation, WindowInfo


class GridBatch(list[Command]):
    """Keep the rectangle width alongside the ordinary executor commands."""

    def __init__(self, width: int):
        super().__init__()
        self.width = width


@dataclass(frozen=True)
class GridPlan:
    selection: Command
    start: str
    commands: GridBatch


def parse_grid_plan(text: str) -> GridPlan:
    """Keep selection separate from the capped input batch and verify its result."""
    parts = text.split(maxsplit=4)
    if (len(parts) != 5 or parts[0].lower() != "grid"
            or not re.fullmatch(r"[A-Za-z]{1,3}[1-9][0-9]{0,6}", parts[1])
            or not all(re.fullmatch("[0-9]{1,5}", x) for x in parts[2:4])):
        raise CommandParseError("use grid CÉLULA X Y [[...]] em uma linha separada")
    x, y = map(int, parts[2:4])
    body = parts[4]
    if len(body) <= 1024 and not body.startswith("[") and ("," in body or "|" in body):
        # This compact notation is deliberately not CSV. No quoting, escapes
        # or empty fields. The same literal-only validator owns both formats.
        if any(c in body for c in "\r\n\t"):
            raise CommandParseError("Use grid em uma única linha.")
        body = json.dumps([row.split(",") for row in body.split("|")], ensure_ascii=False)
    return GridPlan(Command("click", {"x": x, "y": y}, f"click {x} {y}"),
                    parts[1].upper(), parse_grid("grid " + body))


def verify_grid_selection(plan: GridPlan, before: Observation, after: Observation) -> None:
    if (not after.pinned or before.foreground != after.foreground or before.capture != after.capture
            or calc_location(after.elements) != plan.start):
        raise TargetUnavailable("A célula inicial não foi confirmada. Nenhum valor foi enviado.")


def parse_grid(line: str) -> GridBatch:
    error = "use grid com uma matriz JSON retangular de até 12 textos alfanuméricos de 1 a 64 caracteres"
    parts = line.split(maxsplit=1)
    if len(parts) != 2 or parts[0].lower() != "grid" or len(line) > 8192:
        raise CommandParseError(error)
    try:
        cells = json.loads(parts[1])
    except (ValueError, RecursionError):
        raise CommandParseError(error) from None
    if (
        not isinstance(cells, list)
        or not cells
        or not isinstance(cells[0], list)
        or not cells[0]
        or 2 * len(cells) * len(cells[0]) > MAX_COMMANDS
    ):
        raise CommandParseError(error)

    commands = GridBatch(len(cells[0]))
    for row in cells:
        if not isinstance(row, list) or len(row) != len(cells[0]):
            raise CommandParseError(error)
        for col, value in enumerate(row):
            if (
                not isinstance(value, str)
                or not 1 <= len(value) <= 64
                or value.strip() != value
                or not value.replace(" ", "").isalnum()
            ):
                raise CommandParseError(error)
            key = "enter" if col + 1 == len(row) else "tab"
            commands.append(Command("type", {"text": value}, "type [texto omitido]"))
            commands.append(Command("press", {"keys": key}, "press " + key))
    return commands


def _address(column: int, row: int) -> str:
    if column > 16384 or row > 1048576:
        raise TargetUnavailable("A grade ultrapassa o limite da planilha.")
    letters = ""
    while column:
        column, offset = divmod(column - 1, 26)
        letters = chr(65 + offset) + letters
    return f"{letters}{row}"


@dataclass(frozen=True)
class GridStep:
    desktop: object
    window: WindowInfo
    before: str
    after: str
    command: Command


@dataclass
class _ReaderScope:
    thread: int
    window: WindowInfo | None = None
    reader: Callable[[], str | None] | None = None


_scope: ContextVar[_ReaderScope | None] = ContextVar("calc_reader_scope", default=None)


@contextmanager
def grid_scope():
    """Release COM even on an early denial, exception or human interruption."""
    scope = _ReaderScope(get_ident())
    token = _scope.set(scope)
    try:
        yield
    finally:
        scope.reader = None
        _scope.reset(token)


def grid_reader(window: WindowInfo):
    from .uia import calc_grid_reader

    scope = _scope.get()
    if scope is None:
        return calc_grid_reader(window.hwnd)
    if scope.thread != get_ident() or (scope.window is not None and scope.window != window):
        raise TargetUnavailable("A janela vinculada ao lote mudou.")
    if scope.reader is None:
        scope.window = window
        scope.reader = calc_grid_reader(window.hwnd)
    return scope.reader


_active: ContextVar[GridStep | None] = ContextVar("calc_grid_step", default=None)


def current_step(desktop) -> GridStep | None:
    step = _active.get()
    return step if step and step.desktop is desktop else None


@contextmanager
def grid_step(desktop, obs: Observation, parsed: GridBatch, idx: int):
    """Scope the fast path to one primitive, even when the executor denies it."""
    window = obs.foreground
    if (
        not obs.pinned
        or not is_calc(window)
        or not getattr(desktop, "isolated", False)
        or not getattr(desktop, "_calc", False)
        or not desktop.matches_target(window)
    ):
        raise TargetUnavailable("Observe uma planilha do Calc vinculada antes de usar grid.")
    match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})", calc_location(obs.elements) or "")
    if not match or any(
        e.focused and (e.password or e.role in {"EditControl", "ComboBoxControl"}) for e in obs.elements
    ):
        raise TargetUnavailable("Selecione uma única célula do Calc fora do modo de edição.")
    start = 0
    for letter in match[1]:
        start = start * 26 + ord(letter) - 64
    width = parsed.width

    def address(index):
        row, col = divmod(index // 2, width)
        return _address(start + col, int(match[2]) + row)

    address(len(parsed) - 1)
    address(len(parsed))
    step = GridStep(desktop, window, address(idx), address(idx + 1), parsed[idx])
    if desktop._location != step.before:
        raise TargetUnavailable("A seleção do Calc mudou. Observe novamente.")
    token = _active.set(step)
    try:
        yield
    finally:
        _active.reset(token)
