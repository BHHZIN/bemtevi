#!/usr/bin/env python
"""Interactive evaluation harness for bemtevi.

Runs a task list against one or more planner models on the real desktop and aggregates the
journal metrics (first action, turns, confirmations, denials…). File-based checks are automatic;
the rest ask the operator.

Usage:
  uv run python evals/run_eval.py --models opencode-go:deepseek-v4.1-flash,opencode-go:hy4-flash
  uv run python evals/run_eval.py --models ollama:qwen4 --tasks notepad_save,calculator_27x3
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = Path.home() / "bemtevi_eval"


def _expand(p: str) -> Path:
    return Path(p).expanduser()


def _prepare(task: dict[str, Any]) -> None:
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    prep = task.get("prepare") or {}
    for p in prep.get("touch", []) or []:
        _expand(p).write_text("apague-me se tiver coragem\n", encoding="utf-8")
    for p, content in (prep.get("write") or {}).items():
        _expand(p).parent.mkdir(parents=True, exist_ok=True)
        _expand(p).write_text(str(content), encoding="utf-8")
    for p in prep.get("copy", []) or []:
        if not _expand(p).exists():
            _expand(p).write_text("arquivo antigo\n", encoding="utf-8")


def _check(task: dict[str, Any], interactive: bool) -> bool | None:
    chk = task.get("check") or {}
    typ = chk.get("type", "manual")
    if typ == "file_exists":
        ok = _expand(chk["path"]).exists()
        print(f"    check automático (existe? {chk['path']}): {'SIM' if ok else 'NÃO'}")
        return ok
    if typ == "file_missing":
        ok = not _expand(chk["path"]).exists()
        print(f"    check automático (não existe? {chk['path']}): {'SIM' if ok else 'NÃO'}")
        return ok
    if typ == "file_contains":
        p = _expand(chk["path"])
        ok = p.exists() and str(chk["text"]) in p.read_text(encoding="utf-8", errors="replace")
        print(f"    check automático (contém {chk['text']!r} em {chk['path']}): {'SIM' if ok else 'NÃO'}")
        return ok
    hint = chk.get("hint", "Sucesso?")
    if not interactive:
        print(f"    check manual ignorado (--yes): {hint}")
        return None
    try:
        ans = input(f"    {hint} [s/n]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return None
    return ans in ("s", "sim", "y", "yes")


def _run_one(model: str, task: dict[str, Any], extra_args: list[str]) -> dict[str, Any]:
    cmd = [
        sys.executable, "-m", "bemtevi", "run", str(task["goal"]),
        "--model", model, "--mode", str(task.get("mode", "review")), "--yes", "--json",
    ] + extra_args
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=int(task.get("timeout_s", 150)) + 30)
        out = proc.stdout.strip()
        try:
            res = json.loads(out[out.find("{"):]) if "{" in out else {}
        except Exception:
            res = {}
        if not res:
            res = {"status": "failed", "summary": (proc.stderr or proc.stdout or "")[-300:], "returncode": proc.returncode}
    except subprocess.TimeoutExpired:
        res = {"status": "failed", "summary": "timeout do eval"}
    res["_wall_s"] = round(time.time() - t0, 1)
    return res


def _metrics(res: dict[str, Any]) -> dict[str, Any]:
    run_dir = res.get("run_dir")
    if run_dir and Path(run_dir).exists():
        try:
            sys.path.insert(0, str(ROOT / "src"))
            from bemtevi.core.journal import load_events, summarize_events

            return summarize_events(load_events(Path(run_dir)))
        except Exception:
            pass
    return {}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Avaliação interativa do bemtevi")
    ap.add_argument("--tasks", default=str(Path(__file__).with_name("tasks.yaml")))
    ap.add_argument("--models", required=True, help="lista separada por vírgula: opencode-go:deepseek-v4.1-flash,ollama:qwen4")
    ap.add_argument("--only", default="", help="ids de tarefas separados por vírgula (padrão: todas)")
    ap.add_argument("--instant", action="store_true", help="passa --no-instant (desliga gramática instantânea)")
    ap.add_argument("--yes", action="store_true", help="não pergunta checks manuais (marca como None)")
    ap.add_argument("--out-dir", default=str(Path(__file__).with_name("results")))
    args = ap.parse_args(argv)

    spec = yaml.safe_load(Path(args.tasks).read_text(encoding="utf-8"))
    tasks = spec.get("tasks", [])
    if args.only:
        wanted = {s.strip() for s in args.only.split(",") if s.strip()}
        tasks = [t for t in tasks if t["id"] in wanted]
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    if not tasks or not models:
        print("nada para rodar")
        return 2
    if not shutil.which("bemtevi") and not (ROOT / "src" / "bemtevi").exists():
        print("rode de dentro do repositório (uv run python evals/run_eval.py ...)")
        return 2

    results: list[dict[str, Any]] = []
    for model in models:
        print(f"\n=== modelo: {model} ===")
        for task in tasks:
            print(f"\n[tarefa {task['id']}] {task['goal'][:100]}")
            _prepare(task)
            res = _run_one(model, task, ["--no-instant"] if args.instant else [])
            m = _metrics(res)
            time.sleep(1.0)
            success = _check(task, interactive=not args.yes)
            row = {
                "model": model, "task": task["id"], "status": res.get("status"), "success": success,
                "wall_s": res.get("_wall_s"), "turns": m.get("turns"), "commands": m.get("commands"),
                "denied": m.get("denied"), "confirmations": m.get("confirmations"),
                "first_action_ms_p50": (m.get("planner_first_action_ms") or {}).get("p50"),
                "summary": res.get("summary", ""), "run_dir": res.get("run_dir"),
            }
            results.append(row)
            fa = row["first_action_ms_p50"]
            print(f"    status={row['status']} sucesso={success} tempo={row['wall_s']}s turnos={row['turns']} 1a_acao={fa}ms")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"eval-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps({"models": models, "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n===== resumo =====")
    for model in models:
        rows = [r for r in results if r["model"] == model]
        judged = [r for r in rows if r["success"] is not None]
        ok = [r for r in judged if r["success"]]
        fa = [r["first_action_ms_p50"] for r in rows if r["first_action_ms_p50"] is not None]
        turns = [r["turns"] for r in rows if r["turns"] is not None]
        print(
            f"{model}: sucesso {len(ok)}/{len(judged) or 0}"
            f" | 1a ação p50 {sorted(fa)[len(fa) // 2] if fa else '-'} ms"
            f" | turnos médios {round(sum(turns) / len(turns), 1) if turns else '-'}"
            f" | confirmacoes {sum(r['confirmations'] or 0 for r in rows)} | negados {sum(r['denied'] or 0 for r in rows)}"
        )
    print(f"resultados salvos em {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
