"""JSONL run journal, six-clocks timing helpers and replay/statistics."""

from __future__ import annotations

import json
import re
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO


def _slug(text: str, n: int = 28) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:n].strip("-") or "run"


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    vals = sorted(values)
    if len(vals) == 1:
        return float(vals[0])
    k = (len(vals) - 1) * p
    f = int(k)
    c = min(f + 1, len(vals) - 1)
    return float(vals[f] + (vals[c] - vals[f]) * (k - f))


@dataclass
class RunJournal:
    run_dir: Path
    meta: dict[str, Any] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)
    _stream: TextIO | None = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self.run_dir = Path(self.run_dir)
        if not self.run_dir.is_dir():
            self.run_dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.run_dir / "events.jsonl"
        self.meta_path = self.run_dir / "run.json"

    def keep_open(self, stack: ExitStack) -> None:
        """Use a single file handle for one synchronous, bounded MCP batch."""
        if self._stream is not None:
            raise RuntimeError("Journal already open")
        self._stream = self.events_path.open("a", encoding="utf-8")
        stack.callback(self._close_events)

    def _close_events(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            stream.close()

    def add(self, event_type: str, **fields: Any) -> dict[str, Any]:
        if event_type == "command" and fields.get("kind") == "type":
            # Text can also be nested in the review excerpt and visual target.
            # Construct the public record from known-safe fields instead of mutating the action.
            args = fields.get("args") or {}
            decision = fields.get("decision") or {}
            action = fields.get("action") or {}
            target = action.get("target") or {}
            fields["raw"] = "type [texto omitido]"
            fields["args"] = {k: args[k] for k in ("ref",) if k in args}
            fields["decision"] = {k: decision[k] for k in ("verdict", "risk") if k in decision}
            fields["action"] = {
                k: action[k] for k in ("ok", "denied", "dry_run", "ms", "simulated") if k in action
            }
            fields["action"]["target"] = {k: target[k] for k in ("kind", "x", "y", "rect") if k in target}
            if action.get("denied"):
                reason = str(action.get("detail", "")).casefold()
                password = any(word in reason for word in ("senha", "password", "contraseña"))
                fields["action"]["detail"] = "campo de senha protegido" if password else "digitação bloqueada"
        if event_type == "replan" and str(fields.get("after", "")).lower().startswith("type "):
            fields["after"] = "type [texto omitido]"
        ev = {"ts": round(time.time(), 3), "wall": datetime.now().isoformat(timespec="milliseconds"), "type": event_type}
        ev.update(fields)
        self.events.append(ev)
        line = json.dumps(ev, ensure_ascii=False, default=str) + "\n"
        if self._stream is not None:
            self._stream.write(line)
            # Preserve immediate visibility and fail before any next action
            # if the audit trail can no longer be written.
            self._stream.flush()
        else:
            with self.events_path.open("a", encoding="utf-8") as f:
                f.write(line)
        return ev

    def finish(self, status: str, **fields: Any) -> None:
        try:
            self.add("run_end", status=status, **fields)
        finally:
            self._close_events()
        meta = dict(self.meta)
        meta.update({"status": status, "finished_at": datetime.now().isoformat(timespec="seconds")})
        meta.update(fields)
        self.meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def new_run(base_dir: Path, label: str, meta: dict[str, Any] | None = None, *,
            event_scope: ExitStack | None = None) -> RunJournal:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    n = 1
    while True:
        suffix = f"-{n}" if n > 1 else ""
        run_dir = Path(base_dir) / f"{stamp}-{_slug(label)}{suffix}"
        try:
            run_dir.mkdir(parents=True, exist_ok=False)
            break
        except FileExistsError:
            n += 1
    meta = dict(meta or {})
    meta.setdefault("label", label)
    meta.setdefault("started_at", datetime.now().isoformat(timespec="seconds"))
    j = RunJournal(run_dir, meta)
    if event_scope is not None:
        j.keep_open(event_scope)
    j.add("run_start", **{k: v for k, v in meta.items() if k != "started_at"})
    return j


def load_events(run_dir: Path) -> list[dict[str, Any]]:
    p = Path(run_dir) / "events.jsonl"
    out: list[dict[str, Any]] = []
    if not p.exists():
        return out
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def list_runs(base_dir: Path) -> list[Path]:
    base = Path(base_dir)
    if not base.exists():
        return []
    runs = [d for d in base.iterdir() if d.is_dir() and (d / "events.jsonl").exists()]
    runs.sort(key=lambda d: d.stat().st_mtime, reverse=True)
    return runs


def summarize_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    commands = [e for e in events if e.get("type") == "command"]
    turns = [e for e in events if e.get("type") == "planner_turn"]
    obs = [e for e in events if e.get("type") == "observation"]
    run_end = next((e for e in reversed(events) if e.get("type") == "run_end"), None)
    ok_cmds = [c for c in commands if (c.get("action") or {}).get("ok")]
    denied = [c for c in commands if (c.get("action") or {}).get("denied")]
    dry = [c for c in commands if (c.get("action") or {}).get("dry_run")]
    confirms = [c for c in commands if (c.get("decision") or {}).get("verdict") == "confirm"]
    first_action = [t.get("first_action_ms") for t in turns if t.get("first_action_ms") is not None]
    ttft = [t.get("ttft_ms") for t in turns if t.get("ttft_ms") is not None]
    total = [t.get("total_ms") for t in turns if t.get("total_ms") is not None]
    capture = [o.get("capture_ms") for o in obs if o.get("capture_ms") is not None]
    uia = [o.get("uia_ms") for o in obs if o.get("uia_ms") is not None]
    app = [(c.get("action") or {}).get("ms") for c in commands if (c.get("action") or {}).get("ms") is not None]
    return {
        "status": (run_end or {}).get("status", "running"),
        "summary": (run_end or {}).get("summary", ""),
        "turns": len(turns),
        "commands": len(commands),
        "commands_ok": len(ok_cmds),
        "denied": len(denied),
        "dry_run": len(dry),
        "confirmations": len(confirms),
        "duration_ms": (run_end or {}).get("duration_ms"),
        "planner_first_action_ms": {"n": len(first_action), "p50": round(percentile(first_action, 0.5)), "p95": round(percentile(first_action, 0.95))},
        "planner_ttft_ms": {"n": len(ttft), "p50": round(percentile(ttft, 0.5)), "p95": round(percentile(ttft, 0.95))},
        "planner_total_ms": {"n": len(total), "p50": round(percentile(total, 0.5)), "p95": round(percentile(total, 0.95))},
        "capture_ms": {"n": len(capture), "p50": round(percentile(capture, 0.5)), "p95": round(percentile(capture, 0.95))},
        "uia_ms": {"n": len(uia), "p50": round(percentile(uia, 0.5)), "p95": round(percentile(uia, 0.95))},
        "app_ms": {"n": len(app), "p50": round(percentile(app, 0.5)), "p95": round(percentile(app, 0.95))},
        "usage": (run_end or {}).get("usage", {}),
    }


def format_replay(events: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    run_start = next((e for e in events if e.get("type") == "run_start"), {})
    if run_start:
        lines.append(
            f"RUN {run_start.get('label', '?')} | planner={run_start.get('planner', '?')} decider={run_start.get('decider', '?')} mode={run_start.get('mode', '?')}"
        )
    for e in events:
        t = e.get("type")
        if t == "observation":
            lines.append(f"  obs[turn {e.get('turn')}] capture={e.get('capture_ms')}ms uia={e.get('uia_ms')}ms fg={e.get('foreground', '?')}")
        elif t == "planner_turn":
            lines.append(
                f"  turn {e.get('turn')}: ttft={e.get('ttft_ms')}ms total={e.get('total_ms')}ms 1a_acao={e.get('first_action_ms')}ms linhas={e.get('lines')} usage={e.get('usage')}"
            )
        elif t == "command":
            act = e.get("action") or {}
            dec = e.get("decision") or {}
            state = "dry-run" if act.get("dry_run") else ("ok" if act.get("ok") else ("negado" if act.get("denied") else "falhou"))
            why = f" ({act.get('detail')})" if act.get("detail") else ""
            lines.append(f"    {e.get('raw', e.get('kind'))!r} -> {state} [{dec.get('verdict')}] {act.get('ms', '?')}ms{why}")
        elif t == "say":
            lines.append(f"  say: {e.get('text')}")
        elif t in ("run_end",):
            lines.append(f"  END status={e.get('status')} summary={e.get('summary', '')!r} duration={e.get('duration_ms')}ms")
    s = summarize_events(events)
    lines.append(
        "  metrics: "
        f"turns={s['turns']} cmds={s['commands']} ok={s['commands_ok']} denied={s['denied']} dry={s['dry_run']} confirms={s['confirmations']} "
        f"first_action(p50/p95)={s['planner_first_action_ms']['p50']}/{s['planner_first_action_ms']['p95']}ms"
    )
    return "\n".join(lines)
