"""Compare independent agent processes and same-window handoff without UI input."""

from __future__ import annotations

import argparse
import json
import multiprocessing
import statistics
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from agent_hub_bench import baseline_hub

from bemtevi import __version__
from bemtevi.agent_hub import AgentHub
from bemtevi.core.journal import percentile


def worker(pipe, database, baseline):
    session = None
    try:
        cls = baseline_hub(baseline) if baseline else AgentHub
        session = cls(database).register("Codex")
        pipe.send(("ready", session.id))
        while True:
            command = pipe.recv()
            if command[0] == "stop":
                return
            if command[0] == "observe":
                pipe.send(("generation", session.observe(*command[1:])))
            elif command[0] == "batch":
                _, hwnd, pid, generation, not_before, work_s = command
                if not_before:
                    time.sleep(max(0, not_before - time.perf_counter()))
                with session.batch(hwnd, pid, generation, 1) as batch:
                    acquired_at = time.perf_counter()
                    started = batch.mark_started()
                    work_started_at = time.perf_counter()
                    if started:
                        time.sleep(work_s)
                        batch.progress("click")
                    work_finished_at = time.perf_counter()
                    result = {
                        "stale": batch.stale, "cancelled": batch.cancelled, "started": started,
                        "acquired_at": acquired_at, "work_started_at": work_started_at,
                        "work_finished_at": work_finished_at,
                    }
                pipe.send(("batch", result))
    except BaseException as exc:
        pipe.send(("error", repr(exc)))
    finally:
        if session:
            session.close()
        pipe.close()


def receive(pipe, expected):
    if not pipe.poll(10):
        raise TimeoutError(f"Worker did not return {expected}")
    kind, value = pipe.recv()
    if kind == "error":
        raise RuntimeError(value)
    assert kind == expected, (kind, expected)
    return value


@contextmanager
def clients(database, baseline, count):
    context = multiprocessing.get_context("spawn")
    workers = []
    try:
        for _ in range(count):
            parent, child = context.Pipe()
            process = context.Process(target=worker, args=(child, database, baseline))
            process.start()
            child.close()
            workers.append((process, parent))
        yield [(pipe, receive(pipe, "ready")) for _, pipe in workers]
    finally:
        for process, pipe in workers:
            if process.is_alive():
                try:
                    pipe.send(("stop",))
                except (OSError, EOFError):
                    pass
            process.join(2)
            if process.is_alive():
                process.terminate()
                process.join(2)
            pipe.close()


def independent(clients_, trials, work_s):
    samples = []
    for _ in range(trials):
        generations = []
        for hwnd, (pipe, _) in enumerate(clients_, 1):
            pipe.send(("observe", hwnd, 10))
        for pipe, _ in clients_:
            generations.append(receive(pipe, "generation"))
        ready_at = time.perf_counter() + 0.08
        for hwnd, ((pipe, _), gen) in enumerate(zip(clients_, generations, strict=True), 1):
            pipe.send(("batch", hwnd, 10, gen, ready_at, work_s))
        rows = [receive(pipe, "batch") for pipe, _ in clients_]
        assert all(row["started"] and not row["stale"] and not row["cancelled"] for row in rows)
        starts = [row["work_started_at"] for row in rows]
        ends = [row["work_finished_at"] for row in rows]
        samples.append({
            "overlap_all": max(starts) < min(ends),
            "wall_ms": (max(ends) - ready_at) * 1000,
            "acquire_ms": [(row["acquired_at"] - ready_at) * 1000 for row in rows],
        })
    return samples


def wait_queued(hub, agent_id):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if any(row["id"] == agent_id and row["state"] == "waiting" for row in hub.list_agents()):
            return
        time.sleep(0.002)
    raise TimeoutError("Same-window worker did not join the queue")


def same_target(hub, holder, clients_, trials):
    samples = []
    for i in range(trials):
        mutate = i % 2 == 0
        for pipe, _ in clients_:
            pipe.send(("observe", 999, 10))
        generations = [receive(pipe, "generation") for pipe, _ in clients_]
        gen = holder.observe(999, 10)
        with holder.batch(999, 10, gen) as batch:
            for (pipe, agent_id), observed in zip(clients_, generations, strict=True):
                pipe.send(("batch", 999, 10, observed, 0.0, 0.001))
                wait_queued(hub, agent_id)
            if mutate:
                assert batch.mark_started()
            # Vary the holding period to avoid aliasing with periodic queue polling.
            time.sleep(0.005 + (i % 7) * 0.004)
            release_at = time.perf_counter()
        results = [receive(pipe, "batch") for pipe, _ in clients_]
        assert all(not row["cancelled"] for row in results)
        assert [row["started"] for row in results] == [not mutate] + [False] * (len(results) - 1)
        assert [row["stale"] for row in results] == [mutate] + [True] * (len(results) - 1)
        acquire = [row["acquired_at"] for row in results]
        assert acquire == sorted(acquire), "The queue violated FIFO"
        samples.append({
            "holder_mutated": mutate, "valid_followers": sum(row["started"] for row in results),
            "first_handoff_ms": (acquire[0] - release_at) * 1000,
            "drain_ms": (acquire[-1] - release_at) * 1000,
        })
    return samples


def summary(values):
    return {"median_ms": statistics.median(values), "p95_ms": percentile(values, .95)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--directory", type=Path, default=Path("dist"))
    parser.add_argument("--trials", type=int, default=8)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--work-ms", type=float, default=50)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if min(args.rounds, args.trials, args.work_ms) <= 0 or not 2 <= args.workers <= 8:
        parser.error("Positive sizes and 2–8 workers required")
    variants = [("current", None)]
    if args.baseline:
        variants.insert(0, ("baseline", args.baseline.resolve(strict=True)))
    data = {name: {"independent": [], "same_target": []} for name, _ in variants}
    args.directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="agent-sync-", dir=args.directory) as scratch:
        for i in range(args.rounds):
            order = variants if i % 2 == 0 else list(reversed(variants))
            for name, baseline in order:
                database = Path(scratch) / f"{name}-{i}.sqlite"
                hub = (baseline_hub(baseline) if baseline else AgentHub)(database)
                holder = hub.register("Bemtevi")
                try:
                    with clients(database, baseline, args.workers) as agents:
                        data[name]["independent"].extend(independent(agents, args.trials, args.work_ms / 1000))
                        data[name]["same_target"].extend(same_target(hub, holder, agents[:-1], args.trials))
                finally:
                    holder.close()
    result = {"version": __version__, "platform": sys.platform, "synthetic": True, "workers": args.workers,
              "work_ms": args.work_ms, "rounds": args.rounds, "trials_per_round": args.trials, "results": {}}
    for name, rows in data.items():
        result["results"][name] = {
            "independent": {
                "all_overlapped": sum(row["overlap_all"] for row in rows["independent"]),
                "acquire": summary([value for row in rows["independent"] for value in row["acquire_ms"]]),
                "wall": summary([row["wall_ms"] for row in rows["independent"]]),
                "samples": rows["independent"],
            },
            "same_target": {
                "first_handoff": summary([row["first_handoff_ms"] for row in rows["same_target"]]),
                "drain": summary([row["drain_ms"] for row in rows["same_target"]]),
                "samples": rows["same_target"],
            },
        }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({name: {key: {k: v for k, v in row.items() if k != "samples"} for key, row in fields.items()}
                      for name, fields in result["results"].items()}, indent=2))


if __name__ == "__main__":
    main()
