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
    notes: bytes


class ObservationDelta:
    """Keep one short-lived, client-addressed reference per server.

    A missing token, target or geometry change forces a full response. A private
    window is eligible only when the caller owns an exact binding. Execution and
    policy always see the original fresh observation.
    """

    def __init__(self, *, allow_pinned_private: bool = False) -> None:
        self.allow_pinned_private = allow_pinned_private
        self._last: _Snapshot | None = None
        # A verified text refresh can end the delta chain without invalidating
        # the last delivered image. It must never extend that image's lifetime.
        self._presented: _Snapshot | None = None
        self._implicit = False
        self._delta_count = 0
        self._lock = threading.Lock()

    def reset(self, *, keep_proof: bool = False) -> None:
        with self._lock:
            if not keep_proof:
                self._presented = None
            self._last = None
            self._implicit = False
            self._delta_count = 0

    def take_continuation(self, *, metadata=False) -> str:
        """Consume the last delivered frame once. A failed call breaks the chain."""
        with self._lock:
            eligible, self._implicit = self._implicit, False
            if eligible and self._last and (metadata or self._last.image) and self._delta_count < 4:
                return self._last.token
        return "start"

    def matches_presented_image(self, obs: Observation) -> bool:
        """Check a metadata refresh against the last image delivered to this client."""
        if not self.allow_pinned_private or not obs.pinned or not obs.image:
            return False
        with self._lock:
            previous = self._presented
        return bool(previous and previous.image and 0 <= time.monotonic() - previous.at < 30
                    and previous.surface == _digest((obs.foreground, obs.monitor, obs.capture, obs.image_size,
                                                     obs.image_mime, obs.private))
                    and previous.image == hashlib.sha256(obs.image).digest())

    def render(self, obs: Observation, since: str, *, rebind: bool = False,
               allow_continuation: bool = False, verified_metadata: bool = False,
               compact: bool = False, metadata_continuation: bool = False) -> tuple[Observation, str]:
        fg = obs.foreground
        pinned = self.allow_pinned_private and obs.pinned and bool(fg and fg.hwnd)
        keep_proof = verified_metadata and pinned and not rebind and not obs.image
        if not since or (obs.private and not pinned) or not fg or not fg.hwnd:
            self.reset(keep_proof=keep_proof)
            return obs, obs.text_summary()

        # Only diff the same 80 references as a normal text_summary. An element
        # newly entering this window must be sent even if it existed below the cutoff.
        elements = obs.elements[:80]
        # Streaming capture appends a new frame number/age to each read.
        # Forward that line every time without invalidating stable notices.
        stable_notes, frame_notes = [], []
        for note in obs.notes:
            if note.startswith("Local perception frame ") and note.endswith(" (MCP snapshot)."):
                frame_notes.append(note)
            else:
                stable_notes.append(note)
        current = _Snapshot(
            token=uuid.uuid4().hex,
            at=time.monotonic(),
            surface=_digest((fg, obs.monitor, obs.capture, obs.image_size, obs.image_mime, obs.private)),
            image=hashlib.sha256(obs.image).digest() if obs.image else None,
            elements={e.id: _digest(e) for e in elements},
            notes=_digest(stable_notes),
        )
        with self._lock:
            previous, self._last = self._last, current
            if not keep_proof:
                self._presented = current if pinned and current.image else None
            self._implicit = bool(allow_continuation and self.allow_pinned_private and obs.pinned
                                  and (current.image or metadata_continuation))
            if (rebind or not previous or previous.token != since or previous.surface != current.surface
                    or not 0 <= current.at - previous.at < 30):
                self._delta_count = 0
                previous = None
            else:
                self._delta_count += 1
        header = f"snapshot={current.token}"
        if previous is None:
            return obs, f"{header} full\n{obs.text_summary()}"

        changed = [e for e in elements if previous.elements.get(e.id) != current.elements[e.id]]
        removed = sorted(previous.elements.keys() - current.elements.keys())
        same_image = current.image is not None and previous.image == current.image
        delta = replace(obs, elements=changed, image=None if same_image else obs.image)
        lines = [f"{header} delta from {since}. Keep unlisted #N refs. Use since='start' for a full refresh."]
        if removed:
            lines.append("Removed: " + ", ".join(f"#{i}" for i in removed))
        if same_image:
            lines.append("Image unchanged (exact match).")
        if compact and pinned and obs.private:
            # Identical geometry and target metadata are already required for
            # this delta. Keep the foreground in the summary for clients that
            # track action delivery, but omit its redundant dimensions. Notes
            # are sent in full whenever their contents change.
            lines.append("Image geometry unchanged.")
            same_notes = previous.notes == current.notes
            summary = replace(delta, notes=frame_notes) if same_notes else delta
            if same_notes and stable_notes:
                lines.append("Notes unchanged.")
            lines.append(summary.text_summary(include_image_dims=False, delta=True))
        else:
            lines.append(delta.text_summary(delta=True))
        return delta, "\n".join(lines)
