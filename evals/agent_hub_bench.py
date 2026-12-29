"""Measure a synthetic MCP queue plus journal, without a desktop or model."""

from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

from bemtevi import __version__
from bemtevi.agent_hub import AgentHub
from bemtevi.core.journal import new_run, percentile


def baseline_hub(path: Path):
    """Load agent_hub.py from the comparison checkout, keeping other code constant."""
    spec = importlib.util.spec_from_file_location("bemtevi.agent_hub_baseline", path.resolve(strict=True))
    if spec is None or spec.loader is None:
        raise ValueError("Invalid baseline module")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.AgentHub


def measure(hub_class, directory: Path, trials: int, *, startup: list[dict] | None = None) -> list[float]:
    started = time.perf_counter()
    hub = hub_class(directory / "hub.sqlite")
    created = time.perf_counter()
    session = hub.register("Codex")
    registered = time.perf_counter()
    durations = []
    try:
        if startup is not None:
            generation = session.observe(1, 2)
            ready = time.perf_counter()
            assert generation is not None and session.generation(1, 2) == generation
            startup.append({
                "construct_ms": (created - started) * 1000,
                "register_ms": (registered - created) * 1000,
                "first_observe_ms": (ready - registered) * 1000,
                "total_ms": (ready - started) * 1000,
            })
        for _ in range(trials):
            started = time.perf_counter()
            generation = session.observe(1, 2)
            assert session.generation(1, 2) == generation
            with session.batch(1, 2, generation, 3) as batch:
                journal = new_run(directory / "runs", "MCP", {})
                for kind in ("click", "drag", "wait"):
                    assert batch.mark_started()
                    batch.progress(kind)
                    journal.add("command", kind=kind, action={"ok": True, "ms": 100})
                journal.finish("done", duration_ms=100)
                assert session.observe(1, 2) == batch.generation
                assert session.generation(1, 2) == batch.generation
            durations.append((time.perf_counter() - started) * 1000)
    finally:
        session.close()
    return durations


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, help="agent_hub.py from a comparison checkout")
    parser.add_argument("--directory", type=Path, default=Path("dist"), help="Filesystem to measure")
    parser.add_argument("--trials", type=int, default=10)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.trials < 1 or args.rounds < 1:
        parser.error("Positive trial and round counts required")
    variants = [("current", AgentHub)]
    if args.baseline:
        variants.insert(0, ("baseline", baseline_hub(args.baseline)))
    args.directory.mkdir(parents=True, exist_ok=True)
    samples = {name: [] for name, _ in variants}
    startup = {name: [] for name, _ in variants}
    with tempfile.TemporaryDirectory(prefix="agent-hub-bench-", dir=args.directory) as scratch:
        for i in range(args.rounds):
            order = variants if i % 2 == 0 else list(reversed(variants))
            for name, hub_class in order:
                samples[name].extend(measure(hub_class, Path(scratch) / f"{name}-{i}", args.trials,
                                             startup=startup[name]))
    result = {
        "version": __version__, "platform": sys.platform, "synthetic": True,
        "actions_per_batch": 3, "rounds": args.rounds, "trials_per_round": args.trials,
        "results": {
            name: {"samples_ms": values, "median_ms": statistics.median(values),
                   "p95_ms": percentile(values, 0.95), "startup": startup[name],
                   "median_startup_ms": statistics.median(row["total_ms"] for row in startup[name])}
            for name, values in samples.items()
        },
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
