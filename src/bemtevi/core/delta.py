"""Opt-in MCP response deltas. Only digests survive the call, never a usable observation."""

from __future__ import annotations

import hashlib
import threading
import time
import uuid
from dataclasses import dataclass, replace

from .types import Observation


def _digest(data: object) -> bytes:
    return hashlib.sha256(repr(data).encode("utf-8", "replace")).digest()


@dataclass(frozen=True)
class _Snapshot:
    token: str
    at: float
    surface: bytes
    image: bytes | None
    elements: dict[int, bytes]


class ObservationDelta:
    """Keep one short-lived, client-addressed reference per server.

    A missed response, client switch, rebind, private call or geometry change
    forces a full response. Execution and policy always see the original fresh observation.
    """

    def __init__(self) -> None:
        self._last: _Snapshot | None = None
        self._lock = threading.Lock()

    def render(self, obs: Observation, since: str, *, rebind: bool = False) -> tuple[Observation, str]:
        fg = obs.foreground
        if not since or obs.private or not fg or not fg.hwnd:
            with self._lock:
                self._last = None
            return obs, obs.text_summary()

        # Only diff the same 80 references as a normal text_summary. An element
        # newly entering this window must be sent even if it existed below the cutoff.
        elements = obs.elements[:80]
        current = _Snapshot(
            token=uuid.uuid4().hex,
            at=time.monotonic(),
            surface=_digest((fg, obs.monitor, obs.capture, obs.image_size, obs.image_mime)),
            image=hashlib.sha256(obs.image).digest() if obs.image else None,
            elements={e.id: _digest(e) for e in elements},
        )
        with self._lock:
            previous, self._last = self._last, current
        header = f"snapshot={current.token}"
        if (
            rebind or not previous or previous.token != since or previous.surface != current.surface
            or not 0 <= current.at - previous.at < 30
        ):
            return obs, f"{header} full\n{obs.text_summary()}"

        changed = [e for e in elements if previous.elements.get(e.id) != current.elements[e.id]]
        removed = sorted(previous.elements.keys() - current.elements.keys())
        same_image = current.image is not None and previous.image == current.image
        delta = replace(obs, elements=changed, image=None if same_image else obs.image)
        lines = [f"{header} delta from {since}. Keep unlisted #N refs. Omit since for a full refresh."]
        if removed:
            lines.append("Removed: " + ", ".join(f"#{i}" for i in removed))
        if same_image:
            lines.append("Image unchanged (exact match).")
        lines.append(delta.text_summary(delta=True))
        return delta, "\n".join(lines)
