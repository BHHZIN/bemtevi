"""Bounded keyboard sequences. Every primitive still goes through the executor."""

from __future__ import annotations

import re

from .affinity import TargetUnavailable
from .grammar import parse_line
from .safe_html import parse_html
from .types import Command, CommandParseError, Observation

ARROWS = frozenset(("up", "down", "left", "right"))
MAX_COMMANDS = 24


def parse_batch(lines: list[str]) -> list[Command]:
    """Validate the entire batch before execution. Only directional keys can repeat."""
    parsed = []
    remaining = enumerate(lines, 1)
    for index, line in remaining:
        parts = line.split()
        if not parts:
            continue
        if parts and parts[0].lower() == "type_html":
            try:
                parsed.append(parse_html(line.lstrip()[len("type_html"):].lstrip(), remaining))
            except CommandParseError as exc:
                raise CommandParseError(f"linha {index}: {exc}") from exc
        elif parts and parts[0].lower() == "seek_color":
            if len(lines) != 1 or len(parts) != 11:
                raise CommandParseError("use seek_color COR DURAÇÃO PASSO X0 X1 Y L T R B sozinho")
            try:
                coords = tuple(int(n) for n in parts[4:])
                parsed.append(Command("seek_color", {
                    "color": parts[1], "duration_s": float(parts[2]),
                    "step_s": "auto" if parts[3] == "auto" else float(parts[3]),
                    "bar": coords[:3], "region": coords[3:],
                }, line))
            except ValueError as exc:
                raise CommandParseError("duração, passo, barra ou região inválidos") from exc
        elif parts[0].casefold() in {"act", "bemtevi_act"}:
            raise CommandParseError(f"linha {index}: envie apenas os comandos, sem o nome da ferramenta")
        elif parts and parts[0].lower() == "keys":
            if (len(parts) < 3 or not re.fullmatch(r"[1-9][0-9]?", parts[1])
                    or any(k.lower() not in ARROWS for k in parts[2:])):
                raise CommandParseError(f"linha {index}: use keys N up left down right")
            count = int(parts[1])
            if len(parsed) + count * (len(parts) - 2) > MAX_COMMANDS:
                raise CommandParseError("máximo de 24 comandos por lote")
            for _ in range(count):
                parsed.extend(parse_line("press " + key.lower()) for key in parts[2:])
        else:
            try:
                parsed.append(parse_line(line))
            except CommandParseError as exc:
                raise CommandParseError(f"linha {index}") from exc
        if len(parsed) > MAX_COMMANDS:
            raise CommandParseError("máximo de 24 comandos por lote")
    return parsed


def arrows_only(batch: list[Command]) -> bool:
    return bool(batch) and all(c.kind == "press" and c.args.get("keys") in ARROWS for c in batch)


def focused_document(elements):
    docs = [e for e in elements if e.role == "DocumentControl" and e.enabled
            and e.focused and not e.password and e.runtime_id]
    if len(docs) != 1 or any(e.focused and e.role not in ("DocumentControl", "WindowControl")
                            for e in elements):
        return None
    return docs[0].runtime_id, docs[0].rect


def counter_change(before, after) -> bool:
    """Accept only numeric changes in an otherwise identical browser title."""
    return bool(
        before and after and before.class_name == after.class_name == "Chrome_WidgetWin_1"
        and before.hwnd == after.hwnd and before.process == after.process and before.rect == after.rect
        and any(c.isalpha() for c in before.title)
        and re.split("[0-9]+", before.title) == re.split("[0-9]+", after.title)
    )


def refresh_navigation(desktop, obs: Observation) -> Observation:
    """Before a subsequent arrow, tolerate changed counters in the *same* focused document.

    This never replays an action. Only the caller that just delivered an
    arrow in this batch can ask for a refresh. Typing, clicks and cross-call
    reference changes keep the stricter identity rules.
    """
    target = obs.foreground
    if (not obs.pinned or not target or not getattr(desktop, "isolated", False)
            or target.class_name != "Chrome_WidgetWin_1" or desktop.matches_target(target)):
        return obs
    anchor = focused_document(obs.elements)
    if not anchor:
        raise TargetUnavailable("O documento perdeu o foco. Observe novamente.")
    from .workspace import WorkspaceDesktop

    options = {"_navigation_from": obs} if isinstance(desktop, WorkspaceDesktop) else {}
    fresh = desktop.observe(private=True, include_image=False, include_elements=True, **options)
    # Chromium sometimes rebuilds its accessibility tree between two frames.
    # Allow a second read on the same window only if no field reported focus.
    # Never retry a key, a different focused element or a changed binding.
    if (fresh.pinned and counter_change(target, fresh.foreground) and fresh.capture == obs.capture
            and not any(e.focused for e in fresh.elements)
            and desktop.matches_target(fresh.foreground)):
        fresh = desktop.observe(private=True, include_image=False, include_elements=True, **options)
    live = fresh.foreground
    if (
        not fresh.pinned or not counter_change(target, live) or fresh.capture != obs.capture
        or focused_document(fresh.elements) != anchor
    ):
        raise TargetUnavailable("A janela ou o documento mudou. Sequência interrompida.")
    return fresh
