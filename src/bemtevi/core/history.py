"""Run history for the Console: summaries, searchable text, human-readable steps and preview data.

Read-only: nothing here executes desktop actions or modifies run files.
"""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from typing import Any

from ..config import runs_dir
from .annotations import _pretty_keys
from .journal import list_runs, load_events, summarize_events

STATE_ICONS = {"ok": "✓", "dry-run": "◇", "negado": "⊘", "falhou": "✗", "info": "•", "stopped": "■"}
STATUS_LABELS = {"done": "concluído", "failed": "falhou", "stopped": "parado", "running": "rodando", "pending": "pendente"}


def _fold(text: str) -> str:
    s = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower().strip()


def _short(text: str, n: int = 46) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def _fmt_dur(ms: Any) -> str:
    try:
        v = int(ms or 0)
    except Exception:
        return "—"
    if v >= 60000:
        return f"{v // 60000}m{(v % 60000) // 1000:02d}s"
    if v >= 1000:
        return f"{v / 1000:.1f}s"
    return f"{v}ms"


def _scroll_text(args: dict[str, Any]) -> str:
    bits = []
    dy, dx = int(args.get("dy", 0) or 0), int(args.get("dx", 0) or 0)
    if dy:
        bits.append(("↓ " if dy > 0 else "↑ ") + str(abs(dy)))
    if dx:
        bits.append(("→ " if dx > 0 else "← ") + str(abs(dx)))
    return " ".join(bits) or "rolagem"


def human_step(kind: str, args: dict[str, Any] | None, action: dict[str, Any] | None, decision: dict[str, Any] | None = None) -> str:
    """One friendly Portuguese sentence describing a command step (for the Console timeline)."""
    a = args or {}
    act = action or {}
    tgt = act.get("target") if isinstance(act.get("target"), dict) else {}
    label = _short(str(tgt.get("label") or ""), 34)

    def where() -> str:
        if label:
            return f' em "{label}"'
        if "x" in tgt and "y" in tgt:
            return f" em ({tgt.get('x')}, {tgt.get('y')})"
        return ""

    if kind in ("click", "double", "right"):
        verb = {"click": "Clicou", "double": "Clicou duas vezes", "right": "Clicou com botão direito"}[kind]
        loc = where()
        if not loc and "x" in a and "y" in a:
            loc = f" em ({a.get('x')}, {a.get('y')})"
        return verb + loc
    if kind == "type":
        if "text" not in a:
            return "Digitação (texto omitido)" + where()
        txt = _short(str(a.get("text", "")), 40)
        return f'Digitou "{txt}"' + where()
    if kind == "press":
        return f'Pressionou {_pretty_keys(str(a.get("keys", "")))}'
    if kind == "drag":
        if tgt:
            return f"Arrastou de ({tgt.get('x')}, {tgt.get('y')}) até ({tgt.get('x2')}, {tgt.get('y2')})"
        return "Arrastou o mouse"
    if kind == "scroll":
        return f"Rolou a tela ({_scroll_text(a)})" + where()
    if kind == "move":
        return f"Moveu o cursor para ({tgt.get('x', a.get('x'))}, {tgt.get('y', a.get('y'))})"
    if kind == "open":
        return f'Abriu "{_short(str(a.get("target", "")), 44)}"'
    if kind == "focus":
        return f'Focou "{_short(str(a.get("title") or label), 44)}"'
    if kind == "wait":
        return f"Aguardou {int(a.get('ms', 0) or 0)} ms"
    if kind == "say":
        return f'Falou: "{_short(str(a.get("text", "")), 60)}"'
    if kind == "callout":
        return f'Escreveu na tela: "{_short(str(a.get("text", "")), 60)}"'
    if kind == "point":
        lab = _short(str(a.get("label") or tgt.get("label") or a.get("text") or ""), 40)
        return "Apontou" + (f': "{lab}"' if lab else where())
    if kind == "circle":
        return "Circulou" + where()
    if kind == "highlight":
        return "Destacou uma área" + where()
    if kind == "clear":
        return "Limpou as anotações da tela"
    if kind == "done":
        return f'Concluiu: "{_short(str(a.get("text", "")), 60)}"'
    if kind == "fail":
        return f'Falhou: "{_short(str(a.get("text", "")), 60)}"'
    return str(act.get("detail") or kind)


def _state_of(action: dict[str, Any]) -> str:
    if action.get("dry_run"):
        return "dry-run"
    if action.get("denied"):
        return "negado"
    return "ok" if action.get("ok") else "falhou"


def build_steps(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Turn raw journal events into readable steps with the observation (capture/monitor) active at the time."""
    steps: list[dict[str, Any]] = []
    capture: list[int] | None = None
    monitor: list[int] | None = None
    frame_rel = ""
    fg_title = ""
    for idx, ev in enumerate(events):
        t = ev.get("type")
        if t == "observation":
            c, m = ev.get("capture"), ev.get("monitor")
            if isinstance(c, (list, tuple)) and len(c) == 4:
                capture = [int(v) for v in c]
            if isinstance(m, (list, tuple)) and len(m) == 4:
                monitor = [int(v) for v in m]
            # Never pair a new target with a stale screenshot after the frame limit.
            frame_rel = str(ev.get("frame") or "")
            fg_title = str(ev.get("foreground_title") or ev.get("foreground") or fg_title)
            continue
        if t == "command":
            kind = str(ev.get("kind") or "?")
            args = ev.get("args") if isinstance(ev.get("args"), dict) else {}
            action = ev.get("action") if isinstance(ev.get("action"), dict) else {}
            decision = ev.get("decision") if isinstance(ev.get("decision"), dict) else {}
            target = action.get("target") if isinstance(action.get("target"), dict) else {}
            steps.append({
                "i": len(steps) + 1,
                "event_index": idx,
                "type": "command",
                "turn": ev.get("turn"),
                "kind": kind,
                "raw": str(ev.get("raw") or ""),
                "title": human_step(kind, args, action, decision),
                "state": _state_of(action),
                "ms": action.get("ms", 0),
                "detail": str(action.get("detail") or ""),
                "verdict": str(decision.get("verdict") or ""),
                "reason": str(decision.get("reason") or ""),
                "risk": str(decision.get("risk") or ""),
                "args": args,
                "target": target,
                "capture": capture,
                "monitor": monitor,
                "foreground": fg_title,
                "frame": frame_rel,
                "ts": ev.get("ts"),
            })
        elif t == "replan":
            after = str(ev.get("after") or "")
            score = float(ev.get("score") or 0.0)
            steps.append({
                "i": len(steps) + 1, "event_index": idx, "type": "replan", "turn": ev.get("turn"),
                "kind": "replan", "raw": after,
                "title": f'Replanejou: a tela mudou depois de "{_short(after, 34)}" (Δ={score:.2f})',
                "state": "info", "ms": 0, "detail": "", "verdict": "", "reason": "", "risk": "",
                "args": {}, "target": {}, "capture": capture, "monitor": monitor, "foreground": fg_title,
                "frame": frame_rel,
                "ts": ev.get("ts"),
            })
        elif t == "error":
            msg = str(ev.get("message") or "erro")
            steps.append({
                "i": len(steps) + 1, "event_index": idx, "type": "error", "turn": ev.get("turn"),
                "kind": "error", "raw": msg, "title": f"Erro: {_short(msg, 80)}", "state": "falhou", "ms": 0,
                "detail": msg, "verdict": "", "reason": "", "risk": "", "args": {}, "target": {},
                "capture": capture, "monitor": monitor, "foreground": fg_title,
                "frame": frame_rel, "ts": ev.get("ts"),
            })
        elif t == "run_end":
            status = str(ev.get("status") or "")
            summary = str(ev.get("summary") or "")
            state = {"done": "ok", "failed": "falhou", "stopped": "info"}.get(status, "info")
            icon = {"done": "✓", "failed": "✗", "stopped": "■"}.get(status, "•")
            label = STATUS_LABELS.get(status, status or "fim")
            steps.append({
                "i": len(steps) + 1, "event_index": idx, "type": "run_end", "turn": None,
                "kind": "done" if status == "done" else "fail" if status == "failed" else "stop",
                "raw": "",
                "title": f"{icon} Fim ({label})" + (f': "{_short(summary, 70)}"' if summary else ""),
                "state": state, "ms": ev.get("duration_ms") or 0, "detail": summary, "verdict": "",
                "reason": "", "risk": "", "args": {"text": summary}, "target": {},
                "capture": capture, "monitor": monitor, "foreground": fg_title,
                "frame": frame_rel, "ts": ev.get("ts"),
            })
    return steps


def format_step_line(step: dict[str, Any], *, width: int = 68) -> str:
    icon = STATE_ICONS.get(str(step.get("state")), "•")
    title = _short(str(step.get("title") or ""), width)
    ms = int(step.get("ms") or 0)
    tail = f"  · {_fmt_dur(ms)}" if ms > 0 and step.get("type") == "command" else ""
    return f"{int(step.get('i') or 0):>2} {icon} {title}{tail}"


def load_run(run_dir: Path | str) -> dict[str, Any]:
    """Load one run directory into a Console-friendly dict (meta + metrics + readable steps)."""
    d = Path(run_dir)
    events = load_events(d)
    meta: dict[str, Any] = {}
    try:
        meta = json.loads((d / "run.json").read_text(encoding="utf-8"))
    except Exception:
        meta = {}
    start = next((e for e in events if e.get("type") == "run_start"), {})
    end = next((e for e in reversed(events) if e.get("type") == "run_end"), {})
    metrics = summarize_events(events)
    status = str(meta.get("status") or end.get("status") or "running")
    summary = str(meta.get("summary") or end.get("summary") or "")
    label = str(meta.get("label") or start.get("label") or d.name)
    goal = str(meta.get("goal") or start.get("goal") or label)
    steps = build_steps(events)
    return {
        "id": d.name,
        "dir": str(d),
        "label": label,
        "goal": goal,
        "mode": str(meta.get("mode") or start.get("mode") or ""),
        "planner": str(meta.get("planner") or start.get("planner") or ""),
        "decider": str(meta.get("decider") or start.get("decider") or ""),
        "status": status,
        "summary": summary,
        "started_at": str(meta.get("started_at") or start.get("started_at") or start.get("wall") or ""),
        "finished_at": str(meta.get("finished_at") or end.get("wall") or ""),
        "duration_ms": meta.get("duration_ms") if meta.get("duration_ms") is not None else metrics.get("duration_ms"),
        "turns": meta.get("turns") if meta.get("turns") is not None else metrics.get("turns"),
        "commands": meta.get("commands") if meta.get("commands") is not None else metrics.get("commands"),
        "denied": metrics.get("denied", 0),
        "metrics": metrics,
        "steps": steps,
        "events": events,
        "mtime": d.stat().st_mtime if d.exists() else 0.0,
    }


def list_run_history(base_dir: Path | str | None = None, *, limit: int = 200) -> list[dict[str, Any]]:
    """All saved runs (newest first), each with readable steps. Read-only."""
    base = Path(base_dir) if base_dir is not None else runs_dir()
    out: list[dict[str, Any]] = []
    for d in list_runs(base)[:limit]:
        try:
            out.append(load_run(d))
        except Exception:
            continue
    return out


def can_resume(run: dict[str, Any] | None) -> bool:
    """Only finalized, interrupted tasks with an explicit goal can yield a draft."""
    if not run or run.get("status") not in ("stopped", "failed"):
        return False
    events = run.get("events") or []
    start = next((e for e in events if e.get("type") == "run_start"), {})
    end = next((e for e in reversed(events) if e.get("type") == "run_end"), {})
    return bool(
        end.get("status") == run["status"]
        and str(start.get("goal") or "").strip()
        and not start.get("private")
        and start.get("mode") in ("review", "auto")
        and not str(run.get("planner") or "").startswith("fake:")
    )


def resume_draft(run: dict[str, Any]) -> str:
    """No raw commands, arguments, screen content or provider messages leave the journal."""
    if not can_resume(run):
        return ""
    start = next(e for e in run["events"] if e.get("type") == "run_start")
    steps = [s for s in run["steps"] if s["type"] == "command"]
    ok = sum(s["state"] == "ok" for s in steps)
    denied = sum(s["state"] == "negado" for s in steps)
    context = f"Tentativa anterior · comandos com sucesso ({ok}) e comandos negados ({denied})."
    last = next((s for s in reversed(steps) if s["state"] == "ok"), None)
    if last:
        label = {
            "click": "clique", "double": "clique duplo", "right": "clique direito",
            "type": "digitação", "press": "atalho de teclado", "drag": "arrasto",
            "scroll": "rolagem", "open": "abertura", "focus": "troca de foco",
        }.get(last["kind"])
        if label:
            context += f" O último comando com sucesso foi de {label}."
    return (
        "Antes de agir, observe novamente a tela e confira o aplicativo e o monitor. "
        "Verifique o que já foi feito. Não repita ações concluídas ou negadas. "
        "Em caso de dúvida, pergunte.\n"
        f"{context} O resultado ainda precisa ser verificado.\n"
        f"Objetivo a retomar\n{str(start['goal']).strip()}"
    )


def run_matches(run: dict[str, Any], query: str) -> bool:
    q = _fold(query)
    if not q:
        return True
    parts = [
        run.get("id", ""), run.get("label", ""), run.get("goal", ""), run.get("summary", ""),
        run.get("planner", ""), run.get("mode", ""), run.get("status", ""),
    ]
    for s in run.get("steps") or []:
        parts.extend([s.get("title", ""), s.get("raw", ""), s.get("detail", "")])
    return q in _fold(" ".join(str(p) for p in parts))


def filter_steps(run: dict[str, Any], query: str) -> list[dict[str, Any]]:
    steps = list(run.get("steps") or [])
    q = _fold(query)
    if not q:
        return steps
    matched = [
        s for s in steps
        if q in _fold(" ".join(str(s.get(k, "")) for k in ("title", "raw", "detail", "kind", "state")))
    ]
    return matched or steps


def search_runs(runs: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    return [r for r in runs if run_matches(r, query)]


def find_run_history(runs: list[dict[str, Any]], ref: str | None) -> dict[str, Any] | None:
    """Find a run by directory path, full id or id prefix (None/empty → newest run)."""
    if not ref:
        return runs[0] if runs else None
    p = Path(str(ref)).expanduser()
    if p.exists() and p.is_dir():
        if not (p / "events.jsonl").exists():
            return None
        try:
            return load_run(p)
        except Exception:
            return None
    for r in runs:
        if r.get("id") == ref or str(r.get("id", "")).startswith(str(ref)):
            return r
    return None


def run_title(run: dict[str, Any]) -> str:
    icon = {"done": "✓", "failed": "✗", "stopped": "■"}.get(str(run.get("status")), "…")
    stamp = ""
    started = str(run.get("started_at") or "")
    if "T" in started:
        stamp = f"{started[8:10]}/{started[5:7]} {started.split('T', 1)[1][:5]}"
    elif started:
        stamp = started[-5:]
    goal = _short(str(run.get("goal") or run.get("label") or ""), 38)
    dur = _fmt_dur(run.get("duration_ms"))
    return f"{icon} {stamp or '--:--'}  {goal}  · {dur}"


def format_run_text(run: dict[str, Any]) -> str:
    """Plain-text transcript of one run (used by `bemtevi console --print`)."""
    lines = [
        f"bemtevi · {run.get('label', '')}",
        f"pedido: {run.get('goal', '')}",
        f"status: {run.get('status', '')} ({STATUS_LABELS.get(str(run.get('status')), run.get('status'))}) — {_fmt_dur(run.get('duration_ms'))}",
        f"modelo: {run.get('planner', '?')} · modo: {run.get('mode', '?')} · turnos: {run.get('turns', 0)} · comandos: {run.get('commands', 0)}",
    ]
    if run.get("summary"):
        lines.append(f"resumo: {run.get('summary')}")
    lines.append("")
    for s in run.get("steps") or []:
        lines.append(format_step_line(s))
        if s.get("raw") and s.get("type") == "command" and s.get("raw") not in s.get("title", ""):
            lines.append(f"      comando: {s.get('raw')}")
        if s.get("detail") and s.get("state") not in ("ok",) and s.get("detail") not in s.get("title", ""):
            lines.append(f"      detalhe: {_short(str(s.get('detail')), 90)}")
    return "\n".join(lines)


def map_to_canvas(
    x: float, y: float, capture: list[int] | tuple[int, int, int, int], box: tuple[float, float, float, float]
) -> tuple[float, float]:
    """Map screen pixel (x, y) into a canvas box `(bx, by, bw, bh)` representing capture `(left, top, w, h)`."""
    cl, ct, cw, ch = capture
    bx, by, bw, bh = box
    sx = bx + ((float(x) - cl) / max(1, cw)) * bw
    sy = by + ((float(y) - ct) / max(1, ch)) * bh
    return sx, sy


def step_capture(step: dict[str, Any]) -> list[int]:
    cap = step.get("capture")
    if isinstance(cap, (list, tuple)) and len(cap) == 4:
        return [int(v) for v in cap]
    mon = step.get("monitor")
    if isinstance(mon, (list, tuple)) and len(mon) == 4:
        return [int(v) for v in mon]
    return [0, 0, 1920, 1080]
