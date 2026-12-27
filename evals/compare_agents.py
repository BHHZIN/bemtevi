#!/usr/bin/env python
"""Compare bemtevi and Freefall on the same deterministic computer-use tasks.

This is a comparison harness, not a leaderboard. It reuses the local HTML task suite
from ``evals/reflex_bench.py`` (seq/form/pick, graded by the local app server), runs
each agent through an adapter, and writes the raw JSON plus a short Markdown summary.

Adapters:
  bemtevi         the real OpenCode engine with the isolated bemtevi plugin config used by
                  reflex_bench's ``after`` profile, driven through ``opencode run --format json``.
  freefall        the Freefall CLI detected in PATH or ``FREEFALL_BIN``. It never invents
                  Freefall flags: the exact command comes from a documented JSON config file
                  (see docs/benchmark-compare-freefall.md). When the CLI is missing the run is
                  recorded as ``{"skipped": "freefall not installed"}``.
  bemtevi-guide   (--plan-only) ``python -m bemtevi run --mode guide --json``; the plan lines
                  come from the run journal (no action is ever executed).
  freefall-guide  (--plan-only) the installed Windows preview client
                  ``freefall-windows --text ... --mode guide --seconds N --yes`` against an
                  already-running brain; its say/command lines are captured with timestamps.

``--plan-only`` compares PLANS, not task success: each agent sees the same bench page, but
nothing is clicked or typed for grading, so ``success`` stays false and the JSON says
``measured: false`` for execution. The plan is graded by which expected on-screen targets and
final action it names, plus line count, time to plan and model calls when available.

Honesty rules:
  - the same --model reaches both adapters; if their resolved models differ (or one is
    unknown) the comparison is refused and the models are recorded in the JSON;
  - --fake runs deterministic synthetic adapters for tests/CI (marked fake: true), with
    no GUI, no network and no model, so the pipeline is testable without measuring anything;
  - skipped agents are recorded as skipped, never as failures or successes;
  - no number is claimed for an agent that did not run.

Usage:
  .venv\\Scripts\\python.exe evals/compare_agents.py --fake --out out.json --md out.md
  .venv\\Scripts\\python.exe evals/compare_agents.py --model ollama:qwen3-vl:4b \\
      --tasks seq,form,pick --trials 1 --out out.json --md out.md
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unicodedata
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
EVALS_DIR = Path(__file__).resolve().parent

BENCHMARK = "bemtevi-vs-freefall"
SCHEMA_VERSION = "0.2.0"
FAKE_MODEL = "fake/model"
TASK_IDS = ("seq", "form", "pick")
ADAPTER_NAMES = ("bemtevi", "freefall")
GUIDE_ADAPTER_NAMES = ("bemtevi-guide", "freefall-guide")
ALL_ADAPTER_NAMES = ADAPTER_NAMES + GUIDE_ADAPTER_NAMES
GUIDE_ALIAS = {
    "bemtevi": "bemtevi-guide", "freefall": "freefall-guide",
    "bemtevi-guide": "bemtevi-guide", "freefall-guide": "freefall-guide",
}
RESULT_KEYS = (
    "adapter", "task", "trial", "model", "success", "time_s", "action_response_ms",
    "model_calls", "tool_calls", "cost_usd", "transcript", "error",
)
FREEFALL_CONFIG_ENV = "FREEFALL_CONFIG"
DEFAULT_FREEFALL_CONFIG = Path("freefall.config.json")
FREEFALL_BRAIN_HOST = "127.0.0.1"
FREEFALL_BRAIN_PORT = 8765

# Plan-only rubric per task: the on-screen targets a correct plan should name and the final
# action button. Text is folded (lowercase, no accents) before matching whole words.
PLAN_EXPECTATIONS: dict[str, dict[str, Any]] = {
    "seq": {
        "targets": ["3", "7", "11", "15", "19", "28", "35", "42"],
        "action": "concluir",
    },
    "form": {
        "targets": ["nome", "codigo", "cidade", "bemtevi", "4821", "curitiba"],
        "action": "enviar",
    },
    "pick": {
        "targets": ["maca", "uva", "banana", "laranja", "abacaxi", "manga", "pera"],
        "action": "confirmar",
    },
}

# Only used for --fake and for task prompts when reflex_bench is not importable; the real
# goals/values/grading live in evals/reflex_bench.py, which is imported read-only.
FALLBACK_TASKS: dict[str, dict[str, str]] = {
    "seq": {"title": "Ordem crescente"},
    "form": {"title": "Formulário"},
    "pick": {"title": "Marque as frutas"},
}

# Deterministic synthetic metrics for --fake. They are made up on purpose and every
# payload says fake: true; they must never be reported as measurements.
FAKE_METRICS: dict[str, dict[str, Any]] = {
    "seq": {"time_s": 42.0, "action_response_ms": [1200.0, 980.0, 1105.0],
            "model_calls": 7, "tool_calls": 6, "cost_usd": 0.0123},
    "form": {"time_s": 38.5, "action_response_ms": [1310.0, 1175.0],
             "model_calls": 6, "tool_calls": 5, "cost_usd": 0.0098},
    "pick": {"time_s": 51.2, "action_response_ms": [1450.0, 1290.0, 1602.0, 1388.0],
             "model_calls": 9, "tool_calls": 8, "cost_usd": 0.0151},
}


# ---------------------------------------------------------------------------
# Small shared helpers
# ---------------------------------------------------------------------------

def _reflex() -> Any:
    """Import evals/reflex_bench.py read-only, or None when it is unavailable."""
    try:
        evals_dir = str(EVALS_DIR)
        if evals_dir not in sys.path:
            sys.path.insert(0, evals_dir)
        import reflex_bench

        return reflex_bench
    except Exception:
        return None


def normalize_model(spec: str) -> str:
    """Canonical model id for comparison: lowercase, ``provider:model`` -> ``provider/model``."""
    s = " ".join(str(spec or "").split()).lower().replace("\\", "/")
    if "/" not in s and ":" in s:
        s = s.replace(":", "/", 1)
    return s


def fold_text(text: Any) -> str:
    """Lowercase, strip accents and collapse whitespace (for plan grading)."""
    s = unicodedata.normalize("NFKD", str(text or "").lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return " ".join(s.split())


def _names_word(folded_text: str, word: str) -> bool:
    needle = fold_text(word)
    if not needle:
        return False
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", folded_text) is not None


def build_plan(
    task: str, lines: list[dict[str, Any]], *,
    time_to_plan_s: float | None = None, total_s: float | None = None,
    model_calls: int | None = None, denied_actions: int = 0,
) -> dict[str, Any]:
    """Grade one agent's plan for a task: named targets, final action, size and timing.

    This grades PLANNING only. It never implies the task was executed or solved.
    """
    spec = PLAN_EXPECTATIONS.get(task, {"targets": [], "action": ""})
    texts = [str(ln.get("text") or "") for ln in lines if isinstance(ln, dict)]
    joined = fold_text("\n".join(texts))
    expected = [str(t) for t in spec.get("targets") or []]
    named = [t for t in expected if _names_word(joined, t)]
    missing = [t for t in expected if t not in named]
    action = str(spec.get("action") or "")
    action_named = _names_word(joined, action) if action else None
    target_ratio = round(len(named) / len(expected), 3) if expected else None
    parts = [v for v in (target_ratio, 1.0 if action_named else 0.0) if v is not None]
    return {
        "lines": lines,
        "text": "\n".join(texts),
        "line_count": len(lines),
        "targets_expected": expected,
        "targets_named": named,
        "targets_missing": missing,
        "target_ratio": target_ratio,
        "action_expected": action,
        "action_named": action_named,
        "score": round(statistics.fmean(parts), 3) if parts else None,
        "time_to_plan_s": round(float(time_to_plan_s), 2) if time_to_plan_s is not None else None,
        "total_s": round(float(total_s), 2) if total_s is not None else None,
        "model_calls": model_calls,
        "denied_actions": int(denied_actions or 0),
    }


def load_task_defs(task_ids: list[str], *, use_reflex: bool = True) -> dict[str, dict[str, str]]:
    rb = _reflex() if use_reflex else None
    if rb is not None:
        return {
            t: {"title": str(rb.TASKS[t]["title"]), "goal": str(rb.TASKS[t]["goal"])}
            for t in task_ids
            if t in rb.TASKS
        }
    return {t: dict(FALLBACK_TASKS.get(t, {"title": t})) for t in task_ids}


def task_prompt(task_id: str) -> str:
    rb = _reflex()
    if rb is not None and task_id in rb.TASKS:
        return str(rb.TASKS[task_id]["goal"])
    return FALLBACK_TASKS.get(task_id, {}).get("title", task_id)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _git_commit() -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=5,
        )
        return (proc.stdout or "").strip() if proc.returncode == 0 else ""
    except Exception:
        return ""


def git_state() -> dict[str, Any]:
    """Fingerprint local source changes without publishing paths, patches or user files."""
    try:
        def git(*args: str) -> bytes:
            return subprocess.check_output(["git", *args], cwd=ROOT, timeout=10,
                                           stderr=subprocess.DEVNULL)

        status = git("status", "--porcelain", "-z", "--untracked-files=all")
        scope = ("src", "native", "evals", "tests", "skills", "pyproject.toml", "uv.lock")
        changed = git("diff", "--name-only", "-z", "HEAD", "--", *scope)
        new = git("ls-files", "-zo", "--exclude-standard", "--", *scope)
        paths = sorted(set((changed + new).split(b"\0")) - {b""})
        digest = hashlib.sha256()
        for name in paths:
            path = ROOT / os.fsdecode(name)
            digest.update(name + b"\0")
            if path.is_file():
                with path.open("rb") as stream:
                    digest.update(hashlib.file_digest(stream, "sha256").digest())
            else:
                digest.update(b"deleted")
        return {"dirty": bool(status), "source_changes": len(paths),
                "source_delta_sha256": digest.hexdigest()}
    except (OSError, subprocess.SubprocessError):
        return {"dirty": None, "source_changes": None, "source_delta_sha256": None}


def environment_info(model: str) -> dict[str, Any]:
    return {
        "os": f"{platform.system()} {platform.release()}".strip(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "model": model,
        "date": _now_iso(),
        "commit": _git_commit(),
        "git": git_state(),
        "version": tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"],
    }


def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except Exception:
        return 0


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
        return number if math.isfinite(number) and number >= 0 else None
    except Exception:
        return None


def _pct(values: list[float], q: float) -> float | None:
    vals = sorted(float(v) for v in values if v is not None)
    if not vals:
        return None
    if len(vals) == 1:
        return round(vals[0], 1)
    pos = (len(vals) - 1) * q
    lo = int(pos)
    hi = min(len(vals) - 1, lo + 1)
    frac = pos - lo
    return round(vals[lo] * (1 - frac) + vals[hi] * frac, 1)


def _stat_block(values: list[Any]) -> dict[str, Any]:
    vals = [float(v) for v in values if v is not None]
    if not vals:
        return {"n": 0, "p50": None, "p95": None, "mean": None, "min": None, "max": None}
    return {
        "n": len(vals),
        "p50": _pct(vals, 0.5),
        "p95": _pct(vals, 0.95),
        "mean": round(statistics.fmean(vals), 1),
        "min": round(min(vals), 1),
        "max": round(max(vals), 1),
    }


def _tail(text: Any, limit: int) -> str:
    s = str(text or "")
    return s if len(s) <= limit else "…" + s[-limit:]


def _parse_json_output(stdout: str) -> dict[str, Any]:
    """Whole stdout as JSON, else the last JSON object line (CLIs often log around it)."""
    text = (stdout or "").strip()
    if not text:
        return {}
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj, dict):
            return obj
    return {}


def _dotted(obj: Any, path: str) -> Any:
    cur = obj
    for part in str(path or "").split("."):
        if not part:
            continue
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _field(data: dict[str, Any], fields: dict[str, Any], key: str) -> Any:
    path = fields.get(key)
    return _dotted(data, str(path)) if path else None


# ---------------------------------------------------------------------------
# Result records
# ---------------------------------------------------------------------------

def make_result(adapter: str, task: str, *, model: str = "", **fields: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "adapter": adapter,
        "task": task,
        "trial": 0,
        "model": model,
        "success": False,
        "time_s": None,
        "action_response_ms": [],
        "model_calls": None,
        "tool_calls": None,
        "cost_usd": None,
        "transcript": [],
        "error": "",
    }
    out.update(fields)
    return out


def normalize_result(raw: dict[str, Any]) -> dict[str, Any]:
    out = make_result(str(raw.get("adapter") or "?"), str(raw.get("task") or "?"))
    out.update(raw)
    out["adapter"] = str(out.get("adapter") or "?")
    out["task"] = str(out.get("task") or "?")
    out["trial"] = _as_int(out.get("trial"))
    out["model"] = str(out.get("model") or "")
    out["success"] = out.get("success") is True
    out["time_s"] = _as_float(out.get("time_s"))
    out["action_response_ms"] = [
        round(float(v), 2) for v in (out.get("action_response_ms") or []) if _as_float(v) is not None
    ]
    for key in ("model_calls", "tool_calls"):
        count = _as_float(out.get(key))
        out[key] = int(count) if count is not None and count.is_integer() else None
    out["cost_usd"] = _as_float(out.get("cost_usd"))
    out["transcript"] = out.get("transcript") if isinstance(out.get("transcript"), list) else []
    out["error"] = str(out.get("error") or "")
    verifier = out.get("graded_by")
    if out.get("skipped"):
        status = "skipped"
    elif out.get("plan_only") or verifier == "plan":
        status = "plan" if (out.get("plan") or {}).get("line_count") and not out["error"] else "error"
    elif out.get("fake"):
        status = "simulated"
    elif (out.get("timed_out") or out.get("exit_code") or out.get("execution_error")
          or out.get("engine_errors") or out.get("unexpected_tool_calls")):
        status = "error"
    elif verifier in ("bench_server", "pilot_state") and out.get("executed", True):
        status = "success" if out["success"] and not out["error"] else "failed"
    elif out["error"]:
        status = "error"
    else:
        status = "unverified"
    out["status"] = status
    out["verified"] = status in ("success", "failed")
    out["success"] = status == "success" or (status == "simulated" and out["success"])
    return out


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    results = [normalize_result(r) for r in results]
    names: list[str] = []
    for r in results:
        if r["adapter"] not in names:
            names.append(r["adapter"])
    out: dict[str, Any] = {}
    for name in names:
        rows = [r for r in results if r["adapter"] == name]
        ran = [r for r in rows if not r.get("skipped")]
        skipped = [r for r in rows if r.get("skipped")]
        attempts = [r for r in ran if not r.get("plan_only") and r.get("graded_by") != "plan"]
        ok = [r for r in attempts if r.get("success")]
        def total(key: str, ran=ran) -> int | None:
            if not ran or any(r.get(key) is None for r in ran):
                return None
            return sum(r[key] for r in ran)
        samples = [float(v) for r in ran for v in (r.get("action_response_ms") or [])]
        costs = [float(r["cost_usd"]) for r in ran if r.get("cost_usd") is not None]
        plans = [r["plan"] for r in ran if r.get("status") == "plan"]
        plan_block: dict[str, Any] | None = None
        if plans:
            scores = [float(p["score"]) for p in plans if p.get("score") is not None]
            ratios = [float(p["target_ratio"]) for p in plans if p.get("target_ratio") is not None]
            calls = [int(p["model_calls"]) for p in plans if p.get("model_calls") is not None]
            plan_block = {
                "runs": len(plans),
                "avg_score": round(statistics.fmean(scores), 3) if scores else None,
                "avg_target_ratio": round(statistics.fmean(ratios), 3) if ratios else None,
                "actions_named": sum(1 for p in plans if p.get("action_named")),
                "plan_lines": sum(int(p.get("line_count") or 0) for p in plans),
                "time_to_plan_s": _stat_block([p.get("time_to_plan_s") for p in plans]),
                "model_calls": sum(calls) if calls else None,
                "denied_actions": sum(int(p.get("denied_actions") or 0) for p in plans),
            }
        out[name] = {
            "runs": len(ran),
            "skipped": len(skipped),
            "successes": len(ok),
            "attempts": len(attempts),
            "verified": sum(bool(r.get("verified")) for r in ran),
            "failed": sum(r["status"] == "failed" for r in ran),
            "unverified": sum(r["status"] == "unverified" for r in ran),
            "error_count": sum(r["status"] == "error" for r in ran),
            "simulated": sum(r["status"] == "simulated" for r in ran),
            "success_rate": round(len(ok) / len(attempts), 3) if attempts else None,
            "time_s": _stat_block([r.get("time_s") for r in ran]),
            "action_response_ms": _stat_block(samples),
            "model_calls": total("model_calls"),
            "tool_calls": total("tool_calls"),
            "cost_usd": round(sum(costs), 8) if costs and len(costs) == len(ran) else None,
            "cost_per_success_usd": (
                round(sum(costs) / len(ok), 8) if ok and len(costs) == len(ran) else None
            ),
            "skip_reasons": sorted({str(r.get("skipped")) for r in skipped}),
            "errors": sorted({str(r.get("error")) for r in ran if r.get("error")}),
            "plan": plan_block,
        }
    return out


# ---------------------------------------------------------------------------
# Adapter interface and adapters
# ---------------------------------------------------------------------------

class AgentAdapter:
    """Common interface: run one task with one model and return a result record."""

    name = "agent"

    def available(self) -> tuple[bool, str]:
        return True, ""

    def resolved_model(self, requested: str) -> str:
        return normalize_model(requested)

    def model_note(self) -> str:
        return "requested --model"

    def run(self, task: str, *, model: str, workdir: Path) -> dict[str, Any]:
        raise NotImplementedError


class FakeAdapter(AgentAdapter):
    """Deterministic synthetic adapter for --fake and tests: no GUI, no network, no model."""

    def __init__(
        self, name: str = "fake", *, fail_tasks: tuple[str, ...] = (), model_override: str | None = None,
        plan_only: bool = False,
    ) -> None:
        self.name = name
        self.fail_tasks = set(fail_tasks)
        self.model_override = model_override
        self.plan_only = bool(plan_only)

    def resolved_model(self, requested: str) -> str:
        return normalize_model(self.model_override or requested)

    def model_note(self) -> str:
        return "fake"

    def run(self, task: str, *, model: str, workdir: Path) -> dict[str, Any]:
        base = FAKE_METRICS.get(task, {
            "time_s": 10.0, "action_response_ms": [1000.0],
            "model_calls": 1, "tool_calls": 1, "cost_usd": 0.0,
        })
        failed = task in self.fail_tasks
        out = make_result(
            self.name, task, model=model,
            success=not failed,
            time_s=base["time_s"],
            action_response_ms=list(base["action_response_ms"]),
            model_calls=base["model_calls"],
            tool_calls=base["tool_calls"],
            cost_usd=base["cost_usd"],
            transcript=[
                {"turn": 1, "action": "observe", "ok": True},
                {"turn": 2, "action": "act", "ok": True},
                {"turn": 3, "action": "done", "ok": not failed},
            ],
            error="fake failure for testing" if failed else "",
        )
        if self.plan_only:
            spec = PLAN_EXPECTATIONS.get(task, {})
            text = "fake plan: " + " ".join([*(spec.get("targets") or []), str(spec.get("action") or "")])
            out.update({
                "success": False,
                "executed": False,
                "graded_by": "plan",
                "error": "",
                "plan": build_plan(
                    task,
                    [{"kind": "say", "text": text, "at_s": 0.5},
                     {"kind": "callout", "text": "fake callout on target #1", "at_s": 1.0}],
                    time_to_plan_s=0.5, total_s=base["time_s"], model_calls=base["model_calls"],
                ),
            })
        return out


class BemteviAdapter(AgentAdapter):
    """Real bemtevi run through reflex_bench's isolated OpenCode profile and browser task."""

    name = "bemtevi"

    def __init__(self, *, timeout_s: float = 180.0) -> None:
        self.timeout_s = float(timeout_s)
        self._opencode_exe: str | None = None
        self._browser: str | None = None

    def available(self) -> tuple[bool, str]:
        if _reflex() is None:
            return False, "evals/reflex_bench.py not importable"
        try:
            from bemtevi.engines import find_exe
        except Exception as exc:
            return False, f"bemtevi import failed: {type(exc).__name__}: {exc}"
        self._opencode_exe = find_exe("opencode")
        self._browser = _reflex().find_browser()
        if not self._opencode_exe:
            return False, "opencode CLI not found in PATH"
        if not self._browser:
            return False, "browser (Brave/Chrome/Edge) not found"
        return True, ""

    def model_note(self) -> str:
        return "requested --model (written into the isolated OpenCode profile)"

    def run(self, task: str, *, model: str, workdir: Path) -> dict[str, Any]:
        ok, detail = self.available()
        if not ok:
            return make_result(self.name, task, model=model, error=f"bemtevi adapter unavailable: {detail}")
        rb = _reflex()
        root = Path(workdir) / "bemtevi"
        root.mkdir(parents=True, exist_ok=True)
        server = rb.BenchServer()
        profile: dict[str, Any] = {}
        try:
            profile = rb.prepare_profile("after", root, model)
            r = rb.run_one(
                server=server, task_id=task, profile="after", trial=0,
                browser=self._browser or "", monitor=rb.pick_bench_monitor(), root=root,
                opencode_exe=self._opencode_exe or "", planner_spec=model,
                profiles={"after": profile}, db_path=rb.find_opencode_db(),
                timeout_s=self.timeout_s,
            )
        except Exception as exc:
            return make_result(
                self.name, task, model=model, error=f"{type(exc).__name__}: {exc}",
            )
        finally:
            server.close()
        return make_result(
            self.name, task,
            model=str(profile.get("model") or model),
            success=r.get("success") is True,
            graded_by="bench_server" if r.get("engine_s") is not None else "none",
            timed_out=bool(r.get("timed_out")),
            exit_code=r.get("returncode"),
            time_s=r.get("task_time_s") if r.get("task_time_s") is not None else r.get("engine_s"),
            action_response_ms=r.get("action_response_ms") or [],
            # reflex_bench counts assistant steps with tool calls; each step is one model turn.
            model_calls=int(r.get("steps") or 0),
            tool_calls=int(r.get("tool_calls") or 0),
            cost_usd=None,
            transcript=r.get("step_rows") or [],
            error=("timeout" if r.get("timed_out") else "engine failed" if r.get("returncode")
                   else "task not completed" if r.get("error") else ""),
            metrics_source=str(r.get("metrics_source") or ""),
            session_id=str(r.get("session_id") or ""),
        )


def find_freefall() -> str | None:
    override = os.environ.get("FREEFALL_BIN", "").strip()
    if override:
        return override
    # The Windows MSI installs freefall-brain and freefall-windows; the Python CLI is freefall.
    for name in ("freefall", "freefall-windows"):
        found = shutil.which(name)
        if found:
            return found
    return None


def find_freefall_client() -> str | None:
    """The Windows client used for the guide adapter, never the Python CLI."""
    override = os.environ.get("FREEFALL_BIN", "").strip()
    if override:
        return override
    found = shutil.which("freefall-windows")
    if found:
        return found
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", "").strip()
        if local:
            cand = Path(local) / "Programs" / "Freefall" / "bin" / "freefall-windows.exe"
            if cand.is_file():
                return str(cand)
    return None


def freefall_brain_running(host: str = FREEFALL_BRAIN_HOST, port: int = FREEFALL_BRAIN_PORT,
                           timeout: float = 0.25) -> bool:
    """True when something accepts TCP on the brain's loopback port (the client needs it)."""
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _open_bench_browser(window: Any) -> bool:
    """``window.open()`` with Chromium's native-occlusion heuristic disabled.

    On this desktop Chromium can consider a freshly launched, visible window occluded and
    never paint it (the content area stays blank gray, while the page is loaded and even
    answers its ready handshake). The extra ``--disable-features`` entry fixes it. The patch
    is scoped to this browser launch and this process's main thread; reflex_bench is untouched.
    """
    real_popen = subprocess.Popen

    def _popen(args, *a, **k):
        if isinstance(args, (list, tuple)) and any(str(x).startswith("--app=") for x in args):
            args = [
                f"{x},CalculateNativeWinOcclusion" if str(x).startswith("--disable-features=") else x
                for x in args
            ]
        return real_popen(args, *a, **k)

    subprocess.Popen = _popen  # type: ignore[assignment]
    try:
        return bool(window.open())
    finally:
        subprocess.Popen = real_popen  # type: ignore[assignment]


def open_bench_window(
    task: str, workdir: Path, monitor: dict[str, Any] | None = None, settle_s: float = 0.0,
) -> tuple[dict[str, Any] | None, str]:
    """Open the same local HTML task in a browser window and keep the server for grading."""
    rb = _reflex()
    if rb is None:
        return None, "evals/reflex_bench.py not importable"
    browser = rb.find_browser()
    if not browser:
        return None, "browser (Brave/Chrome/Edge) not found"
    server = rb.BenchServer()
    window = None
    try:
        rid = server.state.new_run(task)
        window = rb.BenchWindow(
            browser, server.url(task, rid), Path(workdir) / "browser",
            monitor or rb.pick_bench_monitor(), expected_title=rb.bench_title(task),
        )
        if not _open_bench_browser(window):
            err = str(getattr(window, "error", "") or "bench window did not open")
        elif not server.wait_ready(rid, timeout_s=rb.PAGE_READY_TIMEOUT_S, poll_s=rb.PAGE_READY_POLL_S):
            err = "bench page did not become ready"
        elif not window.ensure_foreground(timeout_s=3.0):
            err = "bench window did not take the foreground"
        else:
            if settle_s:
                time.sleep(float(settle_s))
            return {
                "server": server, "rid": rid, "window": window,
                "url": server.url(task, rid), "launch_wall": time.time() * 1000.0,
            }, ""
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
    if window is not None:
        try:
            window.close()
        except Exception:
            pass
    server.close()
    return None, err


def primary_monitor() -> dict[str, Any]:
    """The primary display: the one Freefall's Windows client shares, so both agents see it."""
    try:
        from bemtevi.core.screen import list_monitors

        for m in list_monitors() or []:
            if m.get("is_primary"):
                return m
    except Exception:
        pass
    return {"left": 0, "top": 0, "width": 1920, "height": 1080, "is_primary": True}


class FreefallAdapter(AgentAdapter):
    """Freefall CLI adapter driven by a documented config file, never by guessed flags.

    TODO: Freefall is not installed in this checkout, so its CLI flags were never inspected
    here. Fill ``freefall.config.json`` with the exact invocation from ``freefall --help`` /
    ``freefall-windows --help`` on your install (see docs/benchmark-compare-freefall.md).
    """

    name = "freefall"

    def __init__(self, *, config_path: str | Path | None = None, timeout_s: float = 180.0) -> None:
        chosen = config_path or os.environ.get(FREEFALL_CONFIG_ENV, "").strip() or DEFAULT_FREEFALL_CONFIG
        self.config_path = Path(chosen)
        self.timeout_s = float(timeout_s)
        self._config: dict[str, Any] | None = None

    def available(self) -> tuple[bool, str]:
        exe = find_freefall()
        if not exe:
            return False, "freefall not installed"
        return True, exe

    def load_config(self) -> dict[str, Any]:
        if self._config is not None:
            return self._config
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                data = {"_error": "config must be a JSON object"}
        except FileNotFoundError:
            data = {}
        except Exception as exc:
            data = {"_error": f"{type(exc).__name__}: {exc}"}
        self._config = data
        return data

    def resolved_model(self, requested: str) -> str:
        cfg = self.load_config()
        if cfg.get("model"):
            return normalize_model(str(cfg["model"]))
        template = cfg.get("command") or []
        if any("{model}" in str(part) for part in template):
            return normalize_model(requested)
        return ""

    def model_note(self) -> str:
        cfg = self.load_config()
        if cfg.get("model"):
            return f"freefall config model ({self.config_path})"
        if any("{model}" in str(part) for part in (cfg.get("command") or [])):
            return "requested --model (passed through the command template)"
        return f"unknown (no model in {self.config_path} and no {{model}} in the command)"

    def run(self, task: str, *, model: str, workdir: Path) -> dict[str, Any]:
        exe = find_freefall()
        if not exe:
            return make_result(self.name, task, model=model, skipped="freefall not installed")
        cfg = self.load_config()
        if cfg.get("_error"):
            return make_result(self.name, task, model=model, error=f"freefall config error: {cfg['_error']}")
        template = cfg.get("command")
        if not isinstance(template, list) or not template or not all(isinstance(p, str) for p in template):
            return make_result(
                self.name, task, model=model,
                error=(
                    "Freefall adapter TODO: configure a command template in "
                    f"{self.config_path}; see docs/benchmark-compare-freefall.md"
                ),
            )
        session: dict[str, Any] | None = None
        timeout_s = self.timeout_s
        try:
            if bool(cfg.get("use_bench_window", True)):
                session, err = open_bench_window(task, workdir)
                if err:
                    return make_result(self.name, task, model=model, error=err)
            values = {
                "exe": exe,
                "prompt": task_prompt(task),
                "model": model,
                "url": session["url"] if session else "",
                "workdir": str(workdir),
            }
            cmd = [part.format(**values) for part in template]
            env = dict(os.environ)
            for key, value in (cfg.get("env") or {}).items():
                env[str(key)] = str(value)
            timeout_s = float(cfg.get("timeout_s") or self.timeout_s)
            started = time.perf_counter()
            proc = subprocess.run(
                cmd, cwd=str(workdir), env=env, stdin=subprocess.DEVNULL,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=timeout_s,
            )
            elapsed = round(time.perf_counter() - started, 2)
            data = _parse_json_output(proc.stdout)
            fields = cfg.get("json_fields") if isinstance(cfg.get("json_fields"), dict) else {}

            if session is not None:
                snap = session["server"].state.snapshot(session["rid"])
                success = snap.get("done") is True and snap.get("success") is True
                done_at = snap.get("done_at")
                time_s = (
                    round((float(done_at) - session["launch_wall"]) / 1000.0, 2)
                    if done_at else None
                )
                graded_by = (
                    "bench_server" if type(snap.get("done")) is bool
                    and type(snap.get("success")) is bool else "none"
                )
            else:
                success = False
                time_s = elapsed
                graded_by = "none"
            if time_s is None:
                time_s = elapsed

            raw_action = _field(data, fields, "action_response_ms")
            if isinstance(raw_action, list):
                action = raw_action
            elif isinstance(raw_action, (int, float)):
                action = [raw_action]
            else:
                action = []
            error = ""
            if proc.returncode:
                error = f"process exited with code {proc.returncode}"
                success = False
            elif graded_by == "bench_server" and not success:
                error = "task not completed"
            claim = _field(data, fields, "success")
            return normalize_result(make_result(
                self.name, task,
                model=str(cfg.get("model") or model),
                success=success,
                time_s=time_s,
                action_response_ms=action,
                model_calls=_field(data, fields, "model_calls"),
                tool_calls=_field(data, fields, "tool_calls"),
                cost_usd=_as_float(_field(data, fields, "cost_usd")),
                reported_success=claim if type(claim) is bool else None,
                exit_code=proc.returncode,
                error=error,
                graded_by=graded_by,
            ))
        except subprocess.TimeoutExpired:
            return make_result(self.name, task, model=model, error=f"timeout after {timeout_s:.0f}s")
        except Exception as exc:
            return make_result(self.name, task, model=model, error=f"{type(exc).__name__}: {exc}")
        finally:
            if session is not None:
                try:
                    session["window"].close()
                finally:
                    session["server"].close()


# ---------------------------------------------------------------------------
# Plan-only (guide) adapters: compare plans, never task success
# ---------------------------------------------------------------------------

_C_LINE_RE = re.compile(r"^c_[0-9a-fA-F]+(?:\s+(.*))?$")


def _run_capture(
    cmd: list[str], *, cwd: Path | str, env: dict[str, str], timeout_s: float,
) -> dict[str, Any]:
    """Run a CLI while timestamping each stdout line (for time-to-plan)."""
    started = time.perf_counter()
    proc = subprocess.Popen(
        cmd, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        encoding="utf-8", errors="replace", bufsize=1,
    )
    timed: list[tuple[float, str]] = []
    err_chunks: list[str] = []
    timed_out = False

    def _drain_err() -> None:
        try:
            for line in proc.stderr:
                err_chunks.append(line)
        except Exception:
            pass

    err_thread = threading.Thread(target=_drain_err, name="compare-stderr", daemon=True)
    err_thread.start()
    try:
        for line in proc.stdout:
            timed.append((round(time.perf_counter() - started, 2), line.rstrip("\r\n")))
            if time.perf_counter() - started > timeout_s:
                timed_out = True
                break
    finally:
        if timed_out or proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
    try:
        proc.wait(timeout=5 if timed_out else max(1.0, timeout_s - (time.perf_counter() - started)))
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            proc.kill()
            proc.wait(timeout=5)
        except Exception:
            pass
    err_thread.join(timeout=2)
    return {
        "returncode": proc.returncode,
        "stdout": "\n".join(text for _, text in timed),
        "stderr": "".join(err_chunks),
        "lines": timed,
        "elapsed_s": round(time.perf_counter() - started, 2),
        "timed_out": timed_out,
    }


def parse_freefall_plan_lines(timed_lines: list[tuple[float, str]]) -> list[dict[str, Any]]:
    """Freefall's client prints plan lines as ``say: ...`` and ``c_<id> ok=...``; keep those."""
    lines: list[dict[str, Any]] = []
    for ts, raw in timed_lines or []:
        s = str(raw or "").strip()
        if not s:
            continue
        if s.lower().startswith("say:"):
            lines.append({"kind": "say", "text": s[4:].strip(), "at_s": ts})
        elif _C_LINE_RE.match(s):
            lines.append({"kind": "command", "text": s, "at_s": ts})
    return lines


def plan_from_journal(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Extract plan lines and timings from a bemtevi run journal (events.jsonl)."""
    evs = [e for e in (events or []) if isinstance(e, dict)]
    start = next((e for e in evs if e.get("type") == "run_start"), {})
    turns = [e for e in evs if e.get("type") == "planner_turn"]
    commands = [e for e in evs if e.get("type") == "command"]
    end = next((e for e in reversed(evs) if e.get("type") == "run_end"), {})
    t0 = _as_float(start.get("ts"))
    lines: list[dict[str, Any]] = []
    denied = 0
    for c in commands:
        raw = str(c.get("raw") or "").strip()
        kind = str(c.get("kind") or "")
        args = c.get("args") if isinstance(c.get("args"), dict) else {}
        action = c.get("action") if isinstance(c.get("action"), dict) else {}
        decision = c.get("decision") if isinstance(c.get("decision"), dict) else {}
        if not raw and args:
            raw = " ".join(f"{k}={v}" for k, v in args.items())
        ts = _as_float(c.get("ts"))
        at_s = round(ts - t0, 2) if ts is not None and t0 is not None else None
        lines.append({"kind": kind or "command", "text": raw or f"({kind})", "at_s": at_s})
        if bool(action.get("denied")) or str(decision.get("verdict") or "") == "deny":
            denied += 1
    first_at = next((ln["at_s"] for ln in lines if ln.get("at_s") is not None), None)
    ttft_ms = next((v for v in (_as_float(t.get("ttft_ms")) for t in turns) if v is not None), None)
    duration_ms = _as_float(end.get("duration_ms"))
    time_to_plan = first_at if first_at is not None else (ttft_ms / 1000.0 if ttft_ms is not None else None)
    return {
        "lines": lines,
        "model_calls": len(turns),
        "time_to_plan_s": time_to_plan,
        "total_s": duration_ms / 1000.0 if duration_ms is not None else None,
        "denied_actions": denied,
        "status": str(end.get("status") or ""),
        "summary": str(end.get("summary") or ""),
    }


class BemteviGuideAdapter(AgentAdapter):
    """bemtevi's own guide mode (``python -m bemtevi run --mode guide --json``), plan only."""

    name = "bemtevi-guide"

    def __init__(self, *, timeout_s: float = 180.0, max_turns: int = 12,
                 use_bench_window: bool = True) -> None:
        self.timeout_s = float(timeout_s)
        self.max_turns = int(max_turns)
        self.use_bench_window = bool(use_bench_window)

    def available(self) -> tuple[bool, str]:
        try:
            import bemtevi  # noqa: F401
        except Exception as exc:
            return False, f"bemtevi import failed: {type(exc).__name__}: {exc}"
        if self.use_bench_window:
            rb = _reflex()
            if rb is None:
                return False, "evals/reflex_bench.py not importable"
            if not rb.find_browser():
                return False, "browser (Brave/Chrome/Edge) not found"
        return True, ""

    def model_note(self) -> str:
        return "requested --model (passed to bemtevi run --model)"

    def run(self, task: str, *, model: str, workdir: Path) -> dict[str, Any]:
        ok, detail = self.available()
        if not ok:
            return make_result(self.name, task, model=model, error=f"bemtevi-guide unavailable: {detail}")
        session: dict[str, Any] | None = None
        try:
            if self.use_bench_window:
                session, err = open_bench_window(task, workdir, monitor=primary_monitor(), settle_s=2.0)
                if err:
                    return make_result(self.name, task, model=model, error=err)
            cmd = [
                sys.executable, "-m", "bemtevi", "run", task_prompt(task),
                "--mode", "guide", "--max-turns", str(self.max_turns),
                "--decider", "local", "--no-instant", "--json",
                "--no-hud", "--no-hooks", "--yes",
            ]
            if str(model or "").strip():
                cmd += ["--model", str(model)]
            env = dict(os.environ)
            src = str(ROOT / "src")
            parts = [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]
            if src not in parts:
                parts.insert(0, src)
            env["PYTHONPATH"] = os.pathsep.join(parts)
            env.update({
                "BEMTEVI_NO_AUTOSTART": "1", "BEMTEVI_NO_POPUP": "1",
                "BEMTEVI_NO_VOICE": "1", "BEMTEVI_REMOTE_HUD": "0",
            })
            cap = _run_capture(cmd, cwd=workdir, env=env, timeout_s=self.timeout_s)
            parsed = _parse_json_output(cap["stdout"])
            run_dir = str(parsed.get("run_dir") or "")
            events: list[dict[str, Any]] = []
            if run_dir:
                try:
                    from bemtevi.core.journal import load_events

                    events = load_events(Path(run_dir))
                except Exception:
                    events = []
            info = plan_from_journal(events)
            if not info["lines"]:
                summary = str(parsed.get("summary") or "").strip()
                if summary:
                    info["lines"] = [{"kind": "summary", "text": summary, "at_s": None}]
            time_to_plan = info["time_to_plan_s"]
            if time_to_plan is None:
                time_to_plan = cap["elapsed_s"]
            plan = build_plan(
                task, info["lines"], time_to_plan_s=time_to_plan, total_s=cap["elapsed_s"],
                model_calls=info["model_calls"], denied_actions=info["denied_actions"],
            )
            transcript = []
            if cap["stdout"]:
                transcript.append({"stream": "stdout", "text": _tail(cap["stdout"], 4000)})
            if cap["stderr"]:
                transcript.append({"stream": "stderr", "text": _tail(cap["stderr"], 2000)})
            return make_result(
                self.name, task, model=model, success=False, executed=False, graded_by="plan",
                time_s=cap["elapsed_s"], model_calls=info["model_calls"],
                tool_calls=len(info["lines"]), transcript=transcript, plan=plan,
                run_dir=run_dir, dive_status=info["status"], dive_summary=info["summary"],
                timed_out=cap["timed_out"], exit_code=cap["returncode"],
                error="guide failed" if cap["timed_out"] or cap["returncode"] else "" if info["lines"] else "no plan lines captured from the bemtevi run",
            )
        except Exception as exc:
            return make_result(self.name, task, model=model, error=f"{type(exc).__name__}: {exc}")
        finally:
            if session is not None:
                try:
                    session["window"].close()
                finally:
                    session["server"].close()


class FreefallGuideAdapter(FreefallAdapter):
    """Drive the installed Windows preview client in guide mode; capture its plan lines.

    The client needs an already-running brain (see docs/freefall-windows-run.md); this adapter
    never starts the brain or the relay. The brain's model is declared in the Freefall config
    file so the same-model check stays honest.
    """

    name = "freefall-guide"

    def __init__(self, *, config_path: str | Path | None = None, timeout_s: float = 180.0,
                 seconds: int = 30) -> None:
        super().__init__(config_path=config_path, timeout_s=timeout_s)
        self.seconds = int(seconds)

    def available(self) -> tuple[bool, str]:
        exe = find_freefall_client()
        if not exe:
            return False, "freefall-windows client not found"
        if not freefall_brain_running():
            return False, (
                f"freefall brain not running on ws://{FREEFALL_BRAIN_HOST}:{FREEFALL_BRAIN_PORT}"
            )
        return True, exe

    def run(self, task: str, *, model: str, workdir: Path) -> dict[str, Any]:
        exe = find_freefall_client()
        if not exe:
            return make_result(self.name, task, model=model, skipped="freefall-windows client not found")
        if not freefall_brain_running():
            return make_result(
                self.name, task, model=model,
                skipped=f"freefall brain not running on ws://{FREEFALL_BRAIN_HOST}:{FREEFALL_BRAIN_PORT}",
            )
        cfg = self.load_config()
        if cfg.get("_error"):
            return make_result(self.name, task, model=model, error=f"freefall config error: {cfg['_error']}")
        session: dict[str, Any] | None = None
        try:
            if bool(cfg.get("use_bench_window", True)):
                session, err = open_bench_window(task, workdir, monitor=primary_monitor(), settle_s=2.0)
                if err:
                    return make_result(self.name, task, model=model, error=err)
            seconds = int(cfg.get("seconds") or self.seconds)
            cmd = [
                exe, "--text", task_prompt(task), "--mode", "guide",
                "--seconds", str(seconds), "--yes",
            ]
            env = dict(os.environ)
            for key, value in (cfg.get("env") or {}).items():
                env[str(key)] = str(value)
            timeout_s = float(cfg.get("timeout_s") or self.timeout_s)
            cap = _run_capture(cmd, cwd=workdir, env=env, timeout_s=timeout_s)
            lines = parse_freefall_plan_lines(cap["lines"])
            first_at = next((ln["at_s"] for ln in lines if ln.get("at_s") is not None), None)
            plan = build_plan(
                task, lines, time_to_plan_s=first_at, total_s=cap["elapsed_s"], model_calls=None,
            )
            transcript = []
            if cap["stdout"]:
                transcript.append({"stream": "stdout", "text": _tail(cap["stdout"], 4000)})
            if cap["stderr"]:
                transcript.append({"stream": "stderr", "text": _tail(cap["stderr"], 2000)})
            return make_result(
                self.name, task, model=str(cfg.get("model") or model),
                success=False, executed=False, graded_by="plan", time_s=cap["elapsed_s"],
                model_calls=None, tool_calls=len(lines), transcript=transcript, plan=plan,
                timed_out=cap["timed_out"], exit_code=cap["returncode"],
                error="guide failed" if cap["timed_out"] or cap["returncode"] else "" if lines else "no plan lines captured from the Freefall client",
            )
        except Exception as exc:
            return make_result(self.name, task, model=model, error=f"{type(exc).__name__}: {exc}")
        finally:
            if session is not None:
                try:
                    session["window"].close()
                finally:
                    session["server"].close()


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------

def compare(
    *, adapters: list[AgentAdapter], task_ids: list[str], model: str,
    trials: int = 1, fake: bool = False, plan_only: bool = False,
) -> dict[str, Any]:
    task_ids = [t for t in task_ids if t in TASK_IDS]
    trials = max(1, int(trials))
    defs = load_task_defs(task_ids, use_reflex=not fake)

    environment = environment_info(model)
    statuses: dict[str, dict[str, Any]] = {}
    for adapter in adapters:
        try:
            ok, detail = adapter.available()
        except Exception as exc:
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        statuses[adapter.name] = {"available": bool(ok), "detail": str(detail)}

    model_plan: dict[str, dict[str, Any]] = {}
    for adapter in adapters:
        resolved = adapter.resolved_model(model)
        model_plan[adapter.name] = {
            "requested": model,
            "resolved": resolved,
            "normalized": normalize_model(resolved),
            "source": adapter.model_note(),
        }

    active = [a for a in adapters if statuses[a.name]["available"]]
    norms = sorted({model_plan[a.name]["normalized"] for a in active if model_plan[a.name]["normalized"]})
    unknown = [a.name for a in active if not model_plan[a.name]["normalized"]]
    refused: dict[str, Any] | None = None
    if len(norms) > 1:
        refused = {
            "reason": "adapters would use different models: " + ", ".join(
                f"{a.name}={model_plan[a.name]['resolved']}" for a in active
            ),
            "models": {a.name: model_plan[a.name] for a in active},
        }
    elif unknown:
        refused = {
            "reason": (
                "model unknown for adapter(s): " + ", ".join(unknown)
                + " (set --model and/or the Freefall config model)"
            ),
            "models": {a.name: model_plan[a.name] for a in active},
        }

    results: list[dict[str, Any]] = []
    if refused is None:
        root = Path(tempfile.mkdtemp(prefix="bemtevi-compare-"))
        try:
            for trial in range(trials):
                for task in task_ids:
                    for adapter in adapters:
                        workdir = root / f"{adapter.name}-{task}-t{trial}"
                        workdir.mkdir(parents=True, exist_ok=True)
                        try:
                            if statuses[adapter.name]["available"]:
                                raw = adapter.run(task, model=model, workdir=workdir)
                            else:
                                raw = make_result(adapter.name, task, skipped=statuses[adapter.name]["detail"] or "unavailable")
                        except Exception as exc:
                            raw = make_result(
                                adapter.name, task, model=model,
                                error=f"{type(exc).__name__}: {exc}",
                            )
                        raw = dict(raw or {})
                        raw["adapter"] = adapter.name
                        raw["task"] = task
                        raw["trial"] = trial
                        raw["fake"] = fake
                        raw["plan_only"] = plan_only
                        raw.setdefault("model", model)
                        results.append(normalize_result(raw))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    honesty_notes = [
        "Results are only comparable when both adapters ran the same task with the same resolved model.",
        "action_response_ms is kept as samples per run; the summary reports n/p50/p95/mean/min/max.",
        "Only external app verification counts as execution evidence.",
        "Rates include errors and unverified attempts. Skips and guidance are excluded.",
        "Costs require complete reporting. Cost per success includes failed attempts.",
        "Not comparable to vendor-published benchmarks (different models, tasks, harnesses and machines).",
    ]
    if fake:
        honesty_notes.insert(0, "FAKE MODE: deterministic synthetic adapters; these numbers are not measurements.")
    freefall_status = statuses.get("freefall") or statuses.get("freefall-guide") or {}
    plan_measured = not fake and plan_only and any(r["status"] == "plan" for r in results)
    complete = bool(results) and all(
        (r["status"] == "plan" if plan_only else r["verified"])
        and normalize_model(r["model"]) == model_plan[r["adapter"]]["normalized"]
        for r in results
    )
    if plan_only:
        honesty_notes.insert(
            0,
            "PLAN-ONLY: each agent only planned; nothing was clicked or typed for grading, so "
            "success stays false and no task-success number exists.",
        )
        honesty_notes.append(
            "Planning is not task success: a plan can name the right targets and still fail if executed."
        )
        honesty_notes.append(
            "Freefall's Windows preview never acts; bemtevi plans in guide mode, which also never acts."
        )
        honesty_notes.append(
            "Model calls for Freefall are unavailable from the client (recorded as null); bemtevi count "
            "comes from its run journal."
        )
    if not freefall_status.get("available"):
        if plan_only:
            honesty_notes.append("Freefall is not available here, so no Freefall plan was measured.")
        else:
            honesty_notes.append("Freefall is not installed here, so no Freefall result was measured.")
    if refused is not None:
        honesty_notes.append("Comparison refused: " + str(refused["reason"]))

    return {
        "benchmark": BENCHMARK,
        "schema_version": SCHEMA_VERSION,
        "fake": bool(fake),
        "plan_only": bool(plan_only),
        "date": _now_iso(),
        "environment": environment,
        "model": {
            "requested": model,
            "adapters": model_plan,
            "match": refused is None,
        },
        "tasks": {t: defs.get(t, {}) for t in task_ids},
        "adapters": statuses,
        "refused": refused,
        "trials": trials,
        "results": results,
        "summary": summarize(results),
        "honesty": {
            "measured": (not fake) and (not plan_only) and any(
                r["verified"] for r in results
            ),
            "plan_measured": plan_measured,
            "plan_only": bool(plan_only),
            "comparable": (not fake) and len(statuses) >= 2 and complete,
            "fake_mode": bool(fake),
            "model_match": refused is None,
            "freefall_available": bool(freefall_status.get("available")),
            "notes": honesty_notes,
        },
    }


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def render_markdown(payload: dict[str, Any]) -> str:
    env = payload.get("environment") or {}
    model = (payload.get("model") or {}).get("requested", "")
    lines = [
        f"# bemtevi vs Freefall — {payload.get('date', '')}",
        "",
        f"Model: `{model}` · {env.get('os', '?')} · Python {env.get('python', '?')} · "
        f"version {env.get('version')} · commit `{env.get('commit') or 'n/a'}` · "
        f"dirty {(env.get('git') or {}).get('dirty')} · comparable {payload['honesty']['comparable']}",
        "",
    ]
    if payload.get("fake"):
        lines += [
            "> **FAKE MODE**: deterministic synthetic adapters. These numbers are NOT measurements.",
            "",
        ]
    if payload.get("plan_only"):
        lines += [
            "> **PLAN-ONLY**: each agent only produced a plan. Nothing was clicked or typed for "
            "grading, so `success` is always false: this is NOT task success.",
            "",
        ]
    refused = payload.get("refused")
    if refused:
        lines += [f"**Comparison refused:** {refused.get('reason', '')}", ""]
    else:
        lines += [
            "| Adapter | Runs | Skipped | Success | Failed | Errors | Unverified | Time p50/p95 (s) | "
            "Action p50 (ms) | Model calls | Tool calls | Cost (USD) | USD/success |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for name, s in (payload.get("summary") or {}).items():
            rate = f"{s['successes']}/{s['attempts']}" if s["attempts"] else "—"
            lines.append(
                f"| {name} | {s['runs']} | {s['skipped']} | {rate} | {s['failed']} | "
                f"{s['error_count']} | {s['unverified']} | {s['time_s']['p50']}/{s['time_s']['p95']} | "
                f"{s['action_response_ms']['p50']} | {s['model_calls']} | "
                f"{s['tool_calls']} | {s['cost_usd']} | {s['cost_per_success_usd']} |"
            )
        if payload.get("plan_only"):
            lines += [
                "",
                "| Adapter | Task | Plan lines | Targets named | Target ratio | Action named | "
                "Score | Time to plan (s) | Model calls |",
                "|---|---|---:|---:|---:|---|---:|---:|---:|",
            ]
            for r in payload.get("results") or []:
                p = r.get("plan") if r.get("status") == "plan" else None
                if not p:
                    continue
                named = f"{len(p.get('targets_named') or [])}/{len(p.get('targets_expected') or [])}"
                lines.append(
                    f"| {r['adapter']} | {r['task']} | {p.get('line_count')} | {named} | "
                    f"{p.get('target_ratio')} | {p.get('action_named')} | {p.get('score')} | "
                    f"{p.get('time_to_plan_s')} | {p.get('model_calls')} |"
                )
        lines += [
            "",
            "| Adapter | Task | Trial | Status | Time (s) | Action p50 (ms) | Error / skip |",
            "|---|---|---:|---|---:|---:|---|",
        ]
        for r in payload.get("results") or []:
            note = r.get("skipped") or r.get("error") or ""
            lines.append(
                f"| {r['adapter']} | {r['task']} | {r['trial']} | {r['status']} | "
                f"{r['time_s']} | {_pct(r.get('action_response_ms') or [], 0.5)} | {note} |"
            )
    notes = (payload.get("honesty") or {}).get("notes") or []
    if notes:
        lines += ["", "## Notes", ""] + [f"- {n}" for n in notes]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_adapters(args: argparse.Namespace) -> list[AgentAdapter]:
    names = [n.strip() for n in str(args.adapters or "").split(",") if n.strip()]
    plan_only = bool(getattr(args, "plan_only", False))
    max_turns = int(getattr(args, "max_turns", 12) or 12)
    guide_seconds = int(getattr(args, "guide_seconds", 30) or 30)
    adapters: list[AgentAdapter] = []
    for name in names:
        if name not in ALL_ADAPTER_NAMES:
            continue
        if args.fake:
            base = "bemtevi" if name.startswith("bemtevi") else "freefall"
            adapters.append(FakeAdapter(base, plan_only=plan_only))
            continue
        if plan_only:
            name = GUIDE_ALIAS.get(name, name)
        if name == "bemtevi":
            adapters.append(BemteviAdapter(timeout_s=args.timeout))
        elif name == "freefall":
            adapters.append(FreefallAdapter(config_path=args.freefall_config or None, timeout_s=args.timeout))
        elif name == "bemtevi-guide":
            adapters.append(BemteviGuideAdapter(timeout_s=args.timeout, max_turns=max_turns))
        elif name == "freefall-guide":
            adapters.append(FreefallGuideAdapter(
                config_path=args.freefall_config or None, timeout_s=args.timeout,
                seconds=guide_seconds,
            ))
    return adapters


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Compare bemtevi and Freefall on the same deterministic tasks")
    ap.add_argument("--model", default="", help="model spec used by both adapters (required unless --fake)")
    ap.add_argument("--tasks", default="seq,form,pick", help="tasks: seq,form,pick")
    ap.add_argument("--trials", type=int, default=1, help="repetitions per task and adapter")
    ap.add_argument(
        "--adapters", default="bemtevi,freefall",
        help="adapters: bemtevi,freefall,bemtevi-guide,freefall-guide",
    )
    ap.add_argument("--timeout", type=float, default=180.0, help="timeout per run (s)")
    ap.add_argument("--out", default="", help="raw JSON output file")
    ap.add_argument("--md", default="", help="short Markdown summary file (optional)")
    ap.add_argument("--fake", action="store_true", help="deterministic synthetic adapters (no GUI/network/model)")
    ap.add_argument(
        "--plan-only", action="store_true",
        help="compare plans in guide mode only (no clicks/typing, success is never claimed)",
    )
    ap.add_argument("--guide-seconds", type=int, default=30, help="plan-only: Freefall client time bound (s)")
    ap.add_argument("--max-turns", type=int, default=12, help="plan-only: bemtevi guide turn limit")
    ap.add_argument(
        "--freefall-config", default="",
        help=f"Freefall adapter config JSON (default: ${FREEFALL_CONFIG_ENV} or {DEFAULT_FREEFALL_CONFIG})",
    )
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    task_ids = [t.strip() for t in str(args.tasks or "").split(",") if t.strip() in TASK_IDS]
    if not task_ids:
        print("nothing to run (tasks: seq,form,pick)")
        return 2
    requested = [n.strip() for n in str(args.adapters or "").split(",") if n.strip()]
    if not args.plan_only and any(n.endswith("-guide") for n in requested):
        print("guide adapters require --plan-only (they never execute actions)")
        return 2
    if not args.fake and not str(args.model or "").strip():
        print("--model is required for a real comparison (the same model must reach both adapters)")
        return 2
    model = str(args.model or "").strip() or FAKE_MODEL
    adapters = build_adapters(args)
    if not adapters:
        print("no adapter selected (adapters: bemtevi,freefall,bemtevi-guide,freefall-guide)")
        return 2

    payload = compare(
        adapters=adapters, task_ids=task_ids, model=model, trials=args.trials,
        fake=bool(args.fake), plan_only=bool(args.plan_only),
    )
    out_path = Path(args.out) if args.out else (
        ROOT / "docs" / "benchmarks" / f"{time.strftime('%Y-%m-%d')}-compare-bemtevi-freefall.json"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.md:
        md_path = Path(args.md)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(render_markdown(payload), encoding="utf-8")

    print(
        f"compare_agents · model {model} · tasks {','.join(task_ids)} · trials {payload['trials']} · "
        f"fake={payload['fake']} · plan-only={payload['plan_only']}"
    )
    if payload["refused"]:
        print(f"REFUSED: {payload['refused']['reason']}")
    for name, s in payload["summary"].items():
        rate = f"{s['successes']}/{s['attempts']}" if s["attempts"] else "n/a"
        print(
            f"[{name}] runs {s['runs']} (skipped {s['skipped']}) · success {rate} · "
            f"time p50 {s['time_s']['p50']}s · action p50 {s['action_response_ms']['p50']} ms · "
            f"model calls {s['model_calls']} · tool calls {s['tool_calls']} · cost {s['cost_usd']}"
        )
        p = s.get("plan")
        if p:
            print(
                f"[{name}] plan: {p['runs']} plans · avg score {p['avg_score']} · "
                f"targets {p['avg_target_ratio']} · actions named {p['actions_named']} · "
                f"lines {p['plan_lines']} · time-to-plan p50 {p['time_to_plan_s']['p50']}s · "
                f"model calls {p['model_calls']}"
            )
    print(f"JSON: {out_path}")
    if payload["refused"]:
        return 2
    if args.fake:
        return 0
    if args.plan_only:
        planned = payload["honesty"]["plan_measured"]
        return 0 if planned else 1
    return 0 if any(r.get("success") for r in payload["results"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
