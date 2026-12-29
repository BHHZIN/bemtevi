"""Bounded detail views and a session-local visual completion contract."""
from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from typing import Annotated

from PIL import Image
from pydantic import BaseModel, Field

from .affinity import TargetUnavailable
from .types import Observation

Rect = tuple[int, int, int, int]
StrictCoordinate = Annotated[int, Field(strict=True)]
StrictRect = tuple[StrictCoordinate, StrictCoordinate, StrictCoordinate, StrictCoordinate]
_MAX_REGIONS = 4
_MAX_PIXELS = 2_000_000
_MAX_FRAME_PIXELS = 24_000_000
_MAX_IMAGE_BYTES = 128 * 1024 * 1024


class ComparisonRequest(BaseModel):
    reference: StrictRect = Field(description="Reference rectangle left,top,right,bottom in full observation image pixels")
    target: StrictRect = Field(description="Result rectangle left,top,right,bottom in the same image")
    threshold: float = Field(default=0.85, ge=0.0, le=1.0, description="Required similarity, 0–1")
    tolerance: int = Field(default=18, ge=0, le=255, description="Per-channel RGB tolerance")
    include_heatmap: bool = Field(default=False, description="Include an optional difference heatmap")
    include_details: bool = Field(default=False, description="Include bounded pairs of native-resolution detail crops for local discrepancies")
    verify_on_done: bool = Field(default=False, description="Register a completion gate using observe before executing the task")


def validate_rect(rect: Rect, size: tuple[int, int]) -> Rect:
    if not isinstance(rect, (tuple, list)) or len(rect) != 4 or any(type(value) is not int for value in rect):
        raise ValueError("Region rectangle requires four integer image coordinates.")
    l, t, r, b = rect
    w, h = size
    if not (0 <= l < r <= w and 0 <= t < b <= h):
        raise ValueError(f"Region rectangle must fit within the {w}x{h} observation.")
    return l, t, r, b


def _frame(obs: Observation) -> Image.Image:
    from .visual_compare import _rgb_crop

    if not obs.image or len(obs.image) > _MAX_IMAGE_BYTES:
        raise ValueError("A bounded observation image is required for regional vision.")
    try:
        with Image.open(io.BytesIO(obs.image)) as image:
            if (image.size != obs.image_size or image.width * image.height > _MAX_FRAME_PIXELS
                    or getattr(image, "n_frames", 1) != 1):
                raise ValueError("Observation image geometry is inconsistent or too large.")
            return _rgb_crop(image, image.size)
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Observation image could not be decoded.") from exc


def region_images(obs: Observation, regions: list[Rect]) -> list[tuple[Rect, bytes]]:
    """Lossless crops of this exact fresh frame, with full-frame coordinates preserved."""
    if not regions:
        return []
    if len(regions) > _MAX_REGIONS:
        raise ValueError(f"Use at most {_MAX_REGIONS} detail regions per observation.")
    bounds = [validate_rect(rect, obs.image_size) for rect in regions]
    if sum((r - l) * (b - t) for l, t, r, b in bounds) > _MAX_PIXELS:
        raise ValueError("Detail regions exceed the total 2,000,000-pixel budget.")
    images = []
    with _frame(obs) as frame:
        for box in bounds:
            with frame.crop(box) as crop, io.BytesIO() as output:
                crop.save(output, "PNG", compress_level=1)
                images.append((box, output.getvalue()))
    return images


def _fingerprint(obs: Observation, box: Rect) -> bytes:
    box = validate_rect(box, obs.image_size)
    with _frame(obs) as frame, frame.crop(box) as crop:
        return hashlib.sha256(crop.tobytes()).digest()


def _surface(obs: Observation) -> tuple:
    window = obs.foreground
    if not window or not window.hwnd:
        raise ValueError("A visual completion gate requires an identifiable task window.")
    return window.hwnd, window.process.casefold(), window.class_name, obs.capture, obs.image_size, obs.private


def _distinct(request: ComparisonRequest, size: tuple[int, int]) -> None:
    a = validate_rect(request.reference, size)
    b = validate_rect(request.target, size)
    if min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1]):
        raise ValueError("Reference and target must be disjoint for a visual completion gate.")


@dataclass(frozen=True)
class VisualGate:
    """Retain an immutable reference digest, never an extra screenshot."""
    request: ComparisonRequest
    surface: tuple
    reference_hash: bytes

    @classmethod
    def register(cls, obs: Observation, request: ComparisonRequest) -> VisualGate:
        _distinct(request, obs.image_size)
        if request.threshold < 0.75 or request.tolerance > 32:
            raise ValueError("Visual completion requires threshold >= 0.75 and RGB tolerance <= 32.")
        return cls(request, _surface(obs), _fingerprint(obs, request.reference))

    def check_request(self, request: ComparisonRequest) -> None:
        if (self.request.reference != request.reference or self.request.target != request.target
                or self.request.threshold != request.threshold or self.request.tolerance != request.tolerance):
            raise ValueError("The registered completion gate cannot be replaced in this session.")

    def evaluate(self, obs: Observation, *, include_heatmap: bool = False, include_details: bool = False):
        if _surface(obs) != self.surface:
            raise TargetUnavailable("Visual verification target or frame geometry changed. Reobserve the original window.")
        result = evaluate_comparison(obs, self.request, include_heatmap=include_heatmap, include_details=include_details,
                                     expected_reference_digest=self.reference_hash)
        result.metrics["reference_digest"] = self.reference_hash.hex()
        return result


def evaluate_comparison(obs: Observation, request: ComparisonRequest, *, include_heatmap: bool | None = None,
                        include_details: bool | None = None,
                        expected_reference_digest: bytes | None = None):
    from .visual_compare import compare_regions

    return compare_regions(obs, request.reference, request.target, threshold=request.threshold,
                           tolerance=request.tolerance,
                           include_heatmap=request.include_heatmap if include_heatmap is None else include_heatmap,
                           include_details=request.include_details if include_details is None else include_details,
                           expected_reference_digest=expected_reference_digest)
