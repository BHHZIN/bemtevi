"""Bounded continuation of an explicitly verified visual task."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

_DETAIL_METRICS = ("foreground_coverage", "foreground_precision", "foreground_color_match", "edge_coverage", "edge_precision")


@dataclass
class RefinementBudget:
    max_attempts: int = 4
    max_seconds: float = 600.0
    min_improvement: float = 0.005
    attempts: int = 0
    best: float = 0.0
    stagnant: int = 0
    reference_digest: str | None = None
    best_details: dict[str, float] = field(default_factory=dict)

    def _progress(self, score: float, metrics: dict) -> bool:
        details = {key: float(value) for key in _DETAIL_METRICS if isinstance(value := metrics.get(key), (int, float))
                   and not isinstance(value, bool) and math.isfinite(value) and 0 <= value <= 1}
        if score > self.best + self.min_improvement:
            self.best, self.best_details = score, details
            return True
        if not self.best_details:
            self.best_details = details
            return False
        changes = [details[key] - baseline for key, baseline in self.best_details.items() if key in details]
        # Allow bounded, measurable contour or color progress while the global
        # score is temporarily flat. A degraded score, a disappeared measurement,
        # or a material regression elsewhere cannot reset the stall budget.
        if (score >= self.best - self.min_improvement and len(changes) == len(self.best_details)
                and any(change > self.min_improvement for change in changes)
                and all(change >= -self.min_improvement for change in changes)):
            self.best_details = details
            return True
        return False

    def next(self, metrics: dict, *, elapsed: float, safe: bool) -> str:
        """Decide only from a verified comparison, never from model completion text."""
        self.attempts += 1
        score = metrics.get("similarity")
        passed = metrics.get("passed")
        digest = metrics.get("reference_digest")
        if (not safe or not isinstance(score, (int, float)) or isinstance(score, bool)
                or not math.isfinite(score) or not 0 <= score <= 1 or type(passed) is not bool
                or not isinstance(digest, str) or not digest
                or isinstance(elapsed, bool) or not isinstance(elapsed, (int, float))
                or not math.isfinite(elapsed) or elapsed < 0):
            return "unverified"
        if self.reference_digest is not None and digest != self.reference_digest:
            return "reference_changed"
        self.reference_digest = digest
        if passed:
            return "passed"
        if self._progress(score, metrics):
            self.stagnant = 0
        else:
            self.stagnant += 1
        if self.attempts >= self.max_attempts or elapsed >= self.max_seconds:
            return "budget_exhausted"
        if self.stagnant >= 2:
            return "stalled"
        return "continue"


def refinement_prompt(goal: str) -> str:
    """Retain the original goal and require a fresh, independent decision."""
    return ("Continue the original task from the current approved window. "
            "Visual verification remains incomplete. Inspect the latest state and relevant discrepancies, refine the result, "
            "and verify again. Do not replay uncertain or denied actions. Original task: " + goal)


class VisualReceipt:
    """Keep only the latest gate proof and whether the tool delivered a safe result."""

    def __init__(self):
        self.metrics: dict = {}
        self.safe = False

    def record(self, result) -> None:
        self.metrics = {}
        self.safe = False
        if not isinstance(result, dict) or result.get("isError") or result.get("is_error"):
            return
        for item in result.get("content", []):
            if not isinstance(item, dict) or item.get("type") != "text":
                continue
            for line in str(item.get("text", "")).splitlines():
                if ("DENIED" in line or "FAILED" in line) and "VISUAL VERIFICATION PENDING" not in line:
                    return
                if line.startswith("VISUAL COMPARISON: "):
                    try:
                        candidate = json.loads(line.removeprefix("VISUAL COMPARISON: "))
                    except ValueError:
                        return
                    if isinstance(candidate, dict) and candidate.get("reference_digest"):
                        self.metrics = candidate
        self.safe = bool(self.metrics)
