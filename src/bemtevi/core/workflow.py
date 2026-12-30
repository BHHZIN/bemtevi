"""Choose an execution path for a bounded set of declarative desktop operations.

The planner describes controls and desired effects. It cannot supply Python, an
external script path, API credentials or an endpoint. No route is retried after
the first dispatch. Generating a local notebook cell is not an input grant.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .affinity import TargetUnavailable
from .batches import MAX_COMMANDS, parse_batch
from .types import CommandParseError


@dataclass(frozen=True)
class Route:
    kind: str
    payload: str | list


def _selector(raw):
    if (not isinstance(raw, dict) or set(raw) != {"role", "name"}
            or not all(isinstance(v, str) and v.strip() and len(v) <= 80 for v in raw.values())):
        raise ValueError("A control requires its exact role and name.")
    return {"role": raw["role"], "name": raw["name"]}


def _group(step):
    if not isinstance(step, dict):
        raise ValueError("Expected a control action.")
    kinds = set(step) & {"click", "double", "right"}
    if len(kinds) != 1 or set(step) - kinds - {"waitFor", "verify"}:
        raise ValueError("Use one control action per step and optional waitFor or verify selectors.")
    kind = kinds.pop()
    group = {"actions": [{kind: _selector(step[kind])}]}
    for key in ("waitFor", "verify"):
        if key in step:
            group[key] = _selector(step[key])
    return group


def choose(steps: list[dict[str, Any]], controls, *, scene_enabled: bool = False) -> Route:
    if not isinstance(steps, list) or not 1 <= len(steps) <= 64 or any(not isinstance(step, dict) for step in steps):
        raise ValueError("Expected one bounded list of operations.")
    if any("create" in step for step in steps):
        if not all(set(step) == {"create"} for step in steps):
            raise ValueError("Do not mix scene creation with other actions.")
        if not scene_enabled:
            raise TargetUnavailable("No locally authorized empty Blender scene. Observe and use supported UI actions.")
        from .blender_events import validate_primitives

        return Route("scene", validate_primitives([step["create"] for step in steps]))
    if any("command" in step for step in steps):
        if len(steps) > MAX_COMMANDS:
            raise ValueError("Too many commands.")
        lines = []
        for step in steps:
            line = step.get("command")
            if (set(step) != {"command"} or not isinstance(line, str) or not line.strip()
                    or len(line) > 2048 or len(line.splitlines()) != 1):
                raise ValueError("Expected one unambiguous UI command per step.")
            lines.append(line)
        parsed = parse_batch(lines)
        if any(cmd.kind not in {"click", "double", "right", "move", "press", "scroll", "wait", "type", "drag"}
               for cmd in parsed):
            raise CommandParseError("Use a standalone command for application changes or completion.")
        return Route("ui", "\n".join(lines))
    if len(steps) > 12:
        raise ValueError("Use at most 12 dependent control steps.")
    groups = [_group(step) for step in steps]
    if len(groups) == 1 and len(groups[0]) == 1:
        action = groups[0]["actions"][0]
        kind, target = next(iter(action.items()))
        hits = [el for el in controls if el.role == target["role"] and el.name == target["name"]]
        if len(hits) != 1 or not hits[0].enabled or hits[0].password:
            raise TargetUnavailable("The visible control is unavailable or ambiguous. Observe again.")
        return Route("ui", f"{kind} #{hits[0].id}")
    # Serialize twice so neither a control label nor a user value is source.
    # runPlan resolves each selector from a new observation and cancels stale
    # suffixes. The notebook cannot access a shell or the host's filesystem.
    data = json.dumps(groups, ensure_ascii=True, separators=(",", ":"))
    return Route("notebook", f"return yield* runPlan(JSON.parse({json.dumps(data)}), {{retries:0}});")
