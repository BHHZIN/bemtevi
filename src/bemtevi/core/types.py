from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Mode(str, Enum):
    DRY_RUN = "dry-run"
    REVIEW = "review"
    AUTO = "auto"
    GUIDE = "guide"


class Verdict(str, Enum):
    ALLOW = "allow"
    CONFIRM = "confirm"
    DENY = "deny"


@dataclass
class PolicyDecision:
    verdict: Verdict
    reason: str = ""
    risk: str = "low"
    excerpt: str = ""  # optional short review excerpt shown in the confirmation capsule

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"verdict": self.verdict.value, "reason": self.reason, "risk": self.risk}
        if self.excerpt:
            out["excerpt"] = self.excerpt[:140]
        return out


@dataclass
class Command:
    kind: str
    args: dict[str, Any] = field(default_factory=dict)
    raw: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "args": self.args, "raw": self.raw or format_command(self)}


class CommandParseError(ValueError):
    pass


@dataclass
class ElementInfo:
    id: int
    role: str
    name: str
    rect: tuple[int, int, int, int]  # screen physical pixels: left, top, right, bottom
    focused: bool = False
    password: bool = False
    enabled: bool = True
    automation_id: str = ""
    runtime_id: str = ""
    depth: int = 0
    toggle_state: int | None = None
    selected: bool | None = None
    expanded: bool | None = None

    @property
    def center(self) -> tuple[int, int]:
        l, t, r, b = self.rect
        return ((l + r) // 2, (t + b) // 2)

    @property
    def area(self) -> int:
        l, t, r, b = self.rect
        return max(0, r - l) * max(0, b - t)

    def label(self) -> str:
        bits = [self.role.replace("Control", "")]
        if self.name:
            bits.append(f'"{self.name}"')
        if self.password:
            bits.append("[senha]")
        return " ".join(bits)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "role": self.role,
            "name": self.name,
            "rect": list(self.rect),
            "focused": self.focused,
            "password": self.password,
            "enabled": self.enabled,
            "automation_id": self.automation_id,
            "depth": self.depth,
            **({"toggle_state": self.toggle_state} if not self.password and self.toggle_state is not None else {}),
            **({"selected": self.selected} if not self.password and self.selected is not None else {}),
            **({"expanded": self.expanded} if not self.password and self.expanded is not None else {}),
        }


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    process: str
    class_name: str
    rect: tuple[int, int, int, int]
    foreground: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "hwnd": self.hwnd,
            "title": self.title,
            "process": self.process,
            "class_name": self.class_name,
            "rect": list(self.rect),
            "foreground": self.foreground,
        }


@dataclass
class Observation:
    created_at: float
    monitor: tuple[int, int, int, int]  # left, top, width, height
    capture: tuple[int, int, int, int]  # left, top, width, height (physical screen pixels)
    image_size: tuple[int, int]  # width, height of the (possibly downscaled) image
    image: bytes | None = None
    image_mime: str = "image/jpeg"
    elements: list[ElementInfo] = field(default_factory=list)
    windows: list[WindowInfo] = field(default_factory=list)
    foreground: WindowInfo | None = None
    capture_ms: int = 0
    uia_ms: int = 0
    private: bool = False
    notes: list[str] = field(default_factory=list)
    # Monitor affinity: when pinned, `foreground` is the agent's target window (and capture is its
    # monitor) even if the human's real foreground is on another monitor (`human_foreground`).
    human_foreground: WindowInfo | None = None
    pinned: bool = False
    elements_complete: bool = False

    @property
    def scale(self) -> float:
        if self.image_size[0] <= 0:
            return 1.0
        return self.capture[2] / self.image_size[0]

    def map_to_screen(self, x: float, y: float) -> tuple[int, int]:
        cl, ct, cw, ch = self.capture
        iw, ih = self.image_size
        if iw <= 0 or ih <= 0:
            return (int(cl + x), int(ct + y))
        return (int(round(cl + x * cw / iw)), int(round(ct + y * ch / ih)))

    def map_to_image(self, sx: float, sy: float) -> tuple[int, int]:
        cl, ct, cw, ch = self.capture
        iw, ih = self.image_size
        if cw <= 0 or ch <= 0:
            return (int(sx), int(sy))
        return (int(round((sx - cl) * iw / cw)), int(round((sy - ct) * ih / ch)))

    def element(self, ref: int) -> ElementInfo | None:
        for el in self.elements:
            if el.id == ref:
                return el
        return None

    def element_at(self, img_x: float, img_y: float) -> ElementInfo | None:
        """Smallest visible element containing the image-space point."""
        sx, sy = self.map_to_screen(img_x, img_y)
        best: ElementInfo | None = None
        for el in self.elements:
            l, t, r, b = el.rect
            if l <= sx <= r and t <= sy <= b:
                if best is None or el.area < best.area:
                    best = el
        return best

    def text_summary(self, max_elements: int = 80, include_image_dims: bool = True, *, delta: bool = False) -> str:
        lines: list[str] = []
        cl, ct, cw, ch = self.capture
        iw, ih = self.image_size
        if include_image_dims:
            lines.append(
                f"image: {iw}x{ih}px (capture {cw}x{ch} at screen {cl},{ct}; "
                f"1 image px = {self.scale:.3f} screen px)"
            )
        fg = self.foreground
        if fg:
            suffix = " (pinned)" if self.pinned else ""
            lines.append(
                f"foreground: {fg.title!r} [{fg.process}] class={fg.class_name} hwnd={fg.hwnd}{suffix}"
            )
        human = self.human_foreground
        if not self.private and self.pinned and human is not None and fg is not None and int(human.hwnd) != int(fg.hwnd):
            ml, mt, mw, mh = self.monitor
            hl, ht, hr, hb = human.rect
            hx, hy = (hl + hr) // 2, (ht + hb) // 2
            elsewhere = not (ml <= hx < ml + mw and mt <= hy < mt + mh)
            where = "outro monitor — ignorado" if elsewhere else "mesmo monitor"
            lines.append(f"humano: {human.title!r} [{human.process}] hwnd={human.hwnd} ({where})")
        if self.windows and not self.private:
            lines.append("windows:")
            for w in self.windows[:14]:
                mark = "*" if w.foreground else " "
                lines.append(f" {mark} {w.process}: {w.title[:70]!r}")
        if self.elements:
            lines.append("elements (changed or new):" if delta else "elements (use #N in commands):")
            for el in self.elements[:max_elements]:
                l, t, r, b = el.rect
                ix, iy = self.map_to_image(l, t)
                ix2, iy2 = self.map_to_image(r, b)
                flags = ""
                if el.focused:
                    flags += " focused"
                if el.password:
                    flags += " PASSWORD"
                if not el.enabled:
                    flags += " disabled"
                if not el.password and el.toggle_state in (0, 1, 2):
                    flags += (" unchecked", " checked", " indeterminate")[el.toggle_state]
                if not el.password and el.selected is not None:
                    flags += " selected" if el.selected else " unselected"
                if not el.password and el.expanded is not None:
                    flags += " expanded" if el.expanded else " collapsed"
                name = "[protected]" if el.password else el.name[:70]
                lines.append(
                    f" #{el.id} {el.role.replace('Control', '')} {name!r} img=({ix},{iy})-({ix2},{iy2}){flags}"
                )
        else:
            lines.append("elements: (no additions or changes)" if delta else "elements: (none captured)")
        if self.notes:
            lines.extend(f"note: {n}" for n in self.notes)
        return "\n".join(lines)


@dataclass
class ActionResult:
    ok: bool
    kind: str
    detail: str = ""
    ms: int = 0
    simulated: bool = False
    denied: bool = False
    dry_run: bool = False
    target: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        out = {
            "ok": self.ok,
            "kind": self.kind,
            "detail": self.detail,
            "ms": self.ms,
            "simulated": self.simulated,
            "denied": self.denied,
            "dry_run": self.dry_run,
        }
        if self.target:
            out["target"] = self.target
        return out


def format_command(cmd: Command) -> str:
    """Human/planner readable single-line form of a command."""
    a = cmd.args
    k = cmd.kind
    if k == "click":
        return f"click {a.get('x')} {a.get('y')}" + (f" {a['button']}" if a.get("button") not in (None, "left") else "")
    if k == "move":
        return f"move {a.get('x')} {a.get('y')}"
    if k == "drag":
        if "curve" in a:
            controls = " ".join(f"{x} {y}" for x, y in a["curve"])
            return f"curve {a['x1']} {a['y1']} {controls}"
        if "via" in a:
            middle = " ".join(f"{x} {y}" for x, y in a["via"])
            return f"stroke {a['x1']} {a['y1']} {middle} {a['x2']} {a['y2']}".replace("  ", " ")
        return f"drag {a.get('x1')} {a.get('y1')} {a.get('x2')} {a.get('y2')}"
    if k == "scroll":
        return f"scroll {a.get('x')} {a.get('y')} {a.get('dx', 0)} {a.get('dy', 0)}"
    if k == "type":
        return f'type {a.get("text", "")!r}'
    if k == "press":
        return f"press {a.get('keys', '')}"
    if k in ("double", "right"):
        return f"{k} {a.get('x')} {a.get('y')}"
    if k == "wait":
        return f"wait {a.get('ms')}"
    if k == "say":
        return f'say {a.get("text", "")!r}'
    if k in ("done", "fail"):
        return f'{k} {a.get("text", "")!r}'
    if k == "callout":
        where = f"#{a['ref']}" if "ref" in a else f"{a.get('x')} {a.get('y')}"
        return f'callout {where} "{a.get("text", "")}"'
    if k in ("point", "circle", "highlight"):
        return f"{k} " + " ".join(f"{kk}={vv}" for kk, vv in a.items())
    return f"{k} " + " ".join(f"{kk}={vv}" for kk, vv in a.items())
