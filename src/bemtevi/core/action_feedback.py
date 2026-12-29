"""Observed action effects for one MCP connection. Retain only bounded, local digests."""

from __future__ import annotations

import hashlib
import math
import secrets
import time
from dataclasses import dataclass, replace

from PIL import Image

from .types import Command, Observation
from .visual_regions import _frame

# A small grid of irreversible, keyed tile digests is sufficient for checking
# whether the target changed independently of a clock, chart or animation.
_COLS, _ROWS, _TILE = 40, 24, 8
_LIMIT = 32
_REPEAT_LIMIT = 2
_FIELD_ROLES = {"EditControl", "ComboBoxControl", "DocumentControl"}
_CONTROL_ROLES = {
    "ButtonControl", "RadioButtonControl", "CheckBoxControl", "ListItemControl",
    "TabItemControl", "TreeItemControl", "MenuItemControl", "ComboBoxControl",
    "SplitButtonControl", "HyperlinkControl", "ToggleButtonControl",
}
_EFFECT_KINDS = {"click", "double", "right", "type", "press", "scroll", "drag"}


@dataclass(frozen=True)
class Control:
    ident: bytes | None
    label: bytes
    role: str
    box: tuple[int, int, int, int]
    enabled: bool
    focused: bool
    toggle: int | None
    selected: bool | None


@dataclass(frozen=True)
class Frame:
    scope: bytes
    geometry: tuple
    at: float
    controls: tuple[Control, ...]
    tiles: tuple[bytes, ...] | None
    visual_at: float
    complete: bool


@dataclass(frozen=True)
class Target:
    intent: bytes
    point: tuple[int, int] | None
    control: Control | None
    activation: bool
    repeatable: bool

    def matches(self, other: Target) -> bool:
        if self.intent != other.intent or not (self.repeatable and other.repeatable):
            return False
        a, b = self.control, other.control
        if a and b and (a.ident and a.ident == b.ident):
            return True
        if a and b:
            return a.label == b.label and a.role == b.role and _boxes_near(a.box, b.box)
        return bool(self.point and other.point and math.dist(self.point, other.point) <= 12)


@dataclass(frozen=True)
class Attempt:
    target: Target
    before: Frame
    count: int
    blocked: bool


def _boxes_near(a, b):
    return max(abs(x - y) for x, y in zip(a, b, strict=True)) <= 12


class ActionFeedback:
    def __init__(self):
        self._key = secrets.token_bytes(32)
        self._latest: Frame | None = None
        self._attempts: list[Attempt] = []

    def reset(self):
        self._latest = None
        self._attempts.clear()

    def _digest(self, value: object) -> bytes:
        data = value if isinstance(value, bytes) else repr(value).encode("utf-8", "replace")
        return hashlib.blake2s(data, key=self._key, digest_size=16).digest()

    def _control(self, obs, element):
        # No field contents, labels, titles or password metadata are retained
        # in readable form. Password controls cannot be evidence targets.
        ident = self._digest((element.role, element.runtime_id)) if element.runtime_id else None
        l, t = obs.map_to_image(*element.rect[:2])
        r, b = obs.map_to_image(*element.rect[2:])
        return Control(ident, self._digest((element.role, element.automation_id, element.name)),
                       element.role, (l, t, r, b), element.enabled, element.focused,
                       getattr(element, "toggle_state", None), getattr(element, "selected", None))

    def _tiles(self, obs):
        if not obs.image:
            return None
        try:
            with _frame(obs) as image, image.resize((_COLS * _TILE, _ROWS * _TILE), Image.Resampling.BOX) as thumb:
                # Quantize to reduce the effect of low-level JPEG noise.
                raw = thumb.tobytes().translate(bytes(n // 16 for n in range(256)))
            stride = _COLS * _TILE * 3
            width = _TILE * 3
            return tuple(self._digest(b"".join(raw[offset:offset + width] for offset in
                                               range(y * stride + x * width,
                                                     (y + _TILE) * stride + x * width, stride)))
                         for y in range(0, _ROWS * _TILE, _TILE) for x in range(_COLS))
        except (ValueError, OSError):
            return None

    def snapshot(self, obs: Observation, *, previous_image=False) -> Frame:
        fg = obs.foreground
        scope = self._digest((fg.hwnd, fg.process, fg.class_name) if fg else None)
        geometry = (obs.capture, obs.image_size)
        if self._latest and self._latest.scope != scope:
            self.reset()
        now = time.monotonic()
        tiles = self._tiles(obs)
        frame = Frame(scope, geometry, now,
                      tuple(self._control(obs, e) for e in obs.elements[:256] if not e.password),
                      tiles, now if tiles else 0.0, obs.elements_complete)
        # Pre-action metadata is already refreshed by MCP. Reuse only a recent
        # image fingerprint from this exact observation geometry. This is visual
        # evidence from the last frame, not a second live capture.
        prior = self._latest
        if (previous_image and frame.tiles is None and prior and prior.tiles and prior.geometry == geometry
                and frame.at - prior.visual_at <= 30):
            frame = replace(frame, tiles=prior.tiles, visual_at=prior.visual_at)
        return frame

    def target(self, cmd: Command, obs: Observation, *, focus_known=True) -> Target | None:
        if cmd.kind not in _EFFECT_KINDS:
            return None
        a = cmd.args
        ref = a.get("ref")
        point = None
        el = obs.element(ref) if ref is not None else None
        if cmd.kind in {"click", "double", "right", "scroll"}:
            if el is not None:
                point = obs.map_to_image(*el.center)
            elif "x" in a and "y" in a:
                point = (a["x"], a["y"])
                el = obs.element_at(*point)
            if el is not None and el.password:
                return None
            if point is not None and (el is None or el.role not in _CONTROL_ROLES):
                sx, sy = obs.map_to_screen(*point)
                candidates = [e for e in obs.elements if e.role in _CONTROL_ROLES and not e.password
                              and e.rect[0] <= sx < e.rect[2] and e.rect[1] <= sy < e.rect[3]]
                el = min(candidates, key=lambda e: e.area, default=None)
        elif cmd.kind == "drag":
            if "x2" in a and "y2" in a:
                point = (a["x2"], a["y2"])
        else:
            if el is None and focus_known:
                el = next((e for e in obs.elements if e.focused), None)
            if el is not None:
                point = obs.map_to_image(*el.center)
        if el is not None and el.password:
            return None
        control = self._control(obs, el) if el is not None else None
        keys = str(a.get("keys", "")).lower()
        activation = cmd.kind == "click" and a.get("button", "left") == "left" or cmd.kind == "press" and keys in {"enter", "space"}
        repeatable = (cmd.kind in {"click", "double", "right"} or cmd.kind == "type" and bool(control)
                      or cmd.kind == "press" and activation and bool(control))
        if cmd.kind == "type":
            intent = self._digest((cmd.kind, a.get("text")))
        elif cmd.kind == "press":
            intent = self._digest((cmd.kind, keys))
        else:
            intent = self._digest((cmd.kind, a.get("button", "left")))
        return Target(intent, point, control, activation, repeatable)

    def _live_control(self, target: Target, observed: Frame) -> Control | None:
        before = target.control
        if before is None:
            return None
        matches = [c for c in observed.controls if c.ident and c.ident == before.ident]
        if len(matches) == 1:
            return matches[0]
        matches = [c for c in observed.controls if c.role == before.role and _boxes_near(c.box, before.box)
                   and (c.label == before.label or before.role in _FIELD_ROLES)]
        if len(matches) == 1:
            return matches[0]
        return None

    def _tile_indices(self, target: Target, frame: Frame):
        w, h = frame.geometry[1]
        if w <= 0 or h <= 0:
            return ()
        if target.control and target.control.role != "DocumentControl":
            l, t, r, b = target.control.box
        elif target.point is not None:
            x, y = target.point
            l, t, r, b = x - 24, y - 24, x + 25, y + 25
        else:
            return ()
        x1, x2 = max(0, l * _COLS // w), min(_COLS, (r * _COLS + w - 1) // w)
        y1, y2 = max(0, t * _ROWS // h), min(_ROWS, (b * _ROWS + h - 1) // h)
        return tuple(y * _COLS + x for y in range(y1, y2) for x in range(x1, x2))

    def _interface_transition(self, before: Frame, after: Frame) -> bool:
        if not (before.complete and after.complete):
            return False
        roles = _CONTROL_ROLES | _FIELD_ROLES | {"WindowControl"}
        def interactive(frame):
            return {(c.role, c.ident or (c.label, c.box)) for c in frame.controls if c.role in roles}

        # New or removed actionable controls provide evidence of a menu,
        # dialog or layout transition. Changing informational labels do not.
        return interactive(before) != interactive(after)

    def classify(self, target: Target, before: Frame, after: Frame) -> str:
        if before.scope != after.scope:
            return "inconclusive"
        live = self._live_control(target, after)
        old = target.control
        explicit_selection = bool(old and target.activation and (old.toggle is not None or old.selected is False))
        if explicit_selection and (live is None or (old.toggle is not None and live.toggle is None)
                                   or (old.selected is False and live.selected is None)):
            return "inconclusive"
        if old and live:
            if ((old.toggle is not None and live.toggle is not None and old.toggle != live.toggle)
                    or (old.selected is not None and live.selected is not None and old.selected != live.selected)):
                return "semantic_change_observed"
            # A hover, repaint or focus change cannot prove a requested toggle
            # or selection when the exposed selection state stayed unchanged.
            if target.activation and ((old.toggle is not None and live.toggle == old.toggle)
                                      or (old.selected is False and live.selected is False)):
                return "selection_state_unchanged"
            if old.label != live.label and old.role in _FIELD_ROLES:
                return "control_metadata_changed"
        if before.geometry != after.geometry:
            return "inconclusive"
        if target.control and self._interface_transition(before, after):
            return "interactive_structure_change_observed"
        if before.tiles and after.tiles:
            indices = self._tile_indices(target, before)
            if indices:
                if any(before.tiles[i] != after.tiles[i] for i in indices):
                    return "local_visual_change_observed"
                # A focus transition is a real observed state, but still does
                # not establish that an activated action succeeded.
                if old and live and not old.focused and live.focused:
                    return "focus_change_observed"
                return "no_local_change_observed"
        if old and live:
            if old.enabled != live.enabled:
                return "control_metadata_changed"
            if not old.focused and live.focused:
                return "focus_change_observed"
        return "inconclusive"

    def _find(self, target: Target) -> Attempt | None:
        return next((a for a in reversed(self._attempts) if a.target.matches(target)), None)

    def deny_repeat(self, target: Target | None) -> bool:
        if target is None:
            return False
        attempt = self._find(target)
        return bool(attempt and attempt.count >= _REPEAT_LIMIT)

    def needs_image(self, targets: list[Target]) -> bool:
        # A metadata-only response can still obtain local evidence of a
        # repeated input when the accessible state is not sufficient.
        return any(self._find(t) and not (t.activation and t.control and
                   (t.control.toggle is not None or t.control.selected is not None)) for t in targets)

    def completion_pending(self) -> bool:
        return any(a.blocked for a in self._attempts)

    def _progress(self, observed: Frame):
        # Generic peripheral changes do not erase a target's unresolved state.
        self._attempts = [
            attempt for attempt in self._attempts
            if self.classify(attempt.target, attempt.before, observed) not in
            {"semantic_change_observed", "control_metadata_changed", "local_visual_change_observed"}
        ]

    def _remember(self, current: Frame):
        prior = self._latest
        if (not current.tiles and prior and prior.tiles and current.scope == prior.scope
                and current.geometry == prior.geometry and current.at - prior.visual_at <= 30):
            current = replace(current, tiles=prior.tiles, visual_at=prior.visual_at)
        self._latest = current

    def observe(self, obs: Observation):
        current = self.snapshot(obs)
        self._progress(current)
        self._remember(current)

    def _record(self, target: Target, before: Frame, status: str, count: int, *, individual: bool):
        if not target.repeatable:
            return
        attempt = self._find(target)
        if status in {"selection_state_unchanged", "no_local_change_observed", "inconclusive", "focus_change_observed"}:
            count += attempt.count if attempt else 0
            blocked = (individual and status == "selection_state_unchanged" or count >= _REPEAT_LIMIT
                       or bool(attempt and attempt.blocked))
            if attempt is not None:
                self._attempts.remove(attempt)
            self._attempts.append(Attempt(target, before, count, blocked))
            self._attempts = self._attempts[-_LIMIT:]
        elif attempt is not None:
            self._attempts.remove(attempt)

    def finish(self, targets: list[Target], before: Frame, obs: Observation) -> dict:
        after = self.snapshot(obs)
        self._progress(after)
        self._remember(after)
        if not targets:
            return {}
        if before.scope != after.scope:
            return {"dispatched": len(targets), "effect": "inconclusive", "completion_pending": self.completion_pending()}
        # Group evidence is deliberately not attributed to individual input.
        # Track repeated target visits even when interleaved with other input.
        first = targets[0]
        same = len(targets) == 1 or all(first.matches(t) for t in targets[1:])
        if not same:
            remaining = list(targets)
            evidence = {}
            while remaining:
                target = remaining.pop(0)
                matches = [t for t in remaining if target.matches(t)]
                remaining = [t for t in remaining if not target.matches(t)]
                status = self.classify(target, before, after)
                evidence[status] = evidence.get(status, 0) + 1
                self._record(target, before, status, 1 + len(matches), individual=False)
            window_changed = (before.tiles != after.tiles if before.scope == after.scope and before.tiles and after.tiles
                              else None)
            return {"dispatched": len(targets), "effect": "group_inconclusive", "observed_targets": evidence,
                    "window_visual_change": window_changed, "completion_pending": self.completion_pending()}
        status = self.classify(first, before, after)
        self._record(first, before, status, len(targets), individual=len(targets) == 1)
        result = {"dispatched": len(targets), "effect": status if len(targets) == 1 else "group_" + status,
                  "completion_pending": self.completion_pending()}
        if len(targets) == 1 and status in {"semantic_change_observed", "selection_state_unchanged"}:
            live = self._live_control(first, after)
            state = {key: {"before": getattr(first.control, key), "after": getattr(live, key)}
                     for key in ("selected", "toggle") if getattr(first.control, key) is not None
                     and getattr(live, key) is not None}
            result["selection_state"] = state
        return result

    def unobserved(self, targets, before):
        if not targets:
            return {}
        for target in targets:
            self._record(target, before, "inconclusive", 1, individual=False)
        return {"dispatched": len(targets), "effect": "inconclusive",
                "completion_pending": self.completion_pending()}
