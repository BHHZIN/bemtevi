"""Tests for the bemtevi vs Freefall comparison harness (no GUI, no network, no model)."""

from __future__ import annotations

import json
import socket
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _compare():
    evals_dir = str(ROOT / "evals")
    if evals_dir not in sys.path:
        sys.path.insert(0, evals_dir)
    import compare_agents

    return compare_agents


def _boom(*_args, **_kwargs):
    raise AssertionError("this path must not be touched in the fake/no-GUI test")


def test_fake_mode_end_to_end_no_gui_no_network(tmp_path, monkeypatch):
    ca = _compare()
    # Fake mode must not import reflex_bench (browser/window code) nor open any socket.
    monkeypatch.setattr(ca, "_reflex", _boom)
    monkeypatch.setattr(socket, "socket", _boom)
    out = tmp_path / "fake.json"
    md = tmp_path / "fake.md"

    rc = ca.main(["--fake", "--tasks", "seq,form", "--trials", "2", "--out", str(out), "--md", str(md)])

    assert rc == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["benchmark"] == "bemtevi-vs-freefall"
    assert payload["schema_version"] == ca.SCHEMA_VERSION
    assert payload["fake"] is True
    assert payload["refused"] is None
    assert payload["trials"] == 2
    assert payload["model"]["requested"] == ca.FAKE_MODEL
    assert payload["model"]["match"] is True
    for key in ("os", "platform", "python", "model", "date", "commit"):
        assert key in payload["environment"]
    assert set(payload["tasks"]) == {"seq", "form"}

    assert len(payload["results"]) == 2 * 2 * 2  # trials x tasks x adapters
    for r in payload["results"]:
        assert set(ca.RESULT_KEYS) <= set(r)
        assert r["adapter"] in ca.ADAPTER_NAMES
        assert r["task"] in ("seq", "form")
        assert r["success"] is True and r["error"] == ""
        assert r["action_response_ms"] and all(isinstance(v, float) for v in r["action_response_ms"])
        assert r["model_calls"] > 0 and r["tool_calls"] > 0
        assert isinstance(r["transcript"], list) and r["transcript"]
        assert 0 <= r["trial"] < 2

    for name in ca.ADAPTER_NAMES:
        s = payload["summary"][name]
        assert s["runs"] == 4 and s["skipped"] == 0 and s["successes"] == 4
        assert s["success_rate"] == 1.0
        assert s["action_response_ms"]["n"] == 10  # 2 seq + 2 form trials
        assert s["time_s"]["n"] == 4 and s["time_s"]["p50"] is not None

    assert payload["honesty"]["measured"] is False
    assert payload["honesty"]["fake_mode"] is True
    text = md.read_text(encoding="utf-8")
    assert "FAKE MODE" in text and "NOT measurements" in text


def test_adapter_result_shape_and_failure_summary():
    ca = _compare()
    adapter = ca.FakeAdapter("bemtevi", fail_tasks=("pick",))

    failed = adapter.run("pick", model="fake/model", workdir=Path("."))
    assert failed["adapter"] == "bemtevi" and failed["task"] == "pick"
    assert failed["success"] is False and "fake failure" in failed["error"]
    assert failed["action_response_ms"] and failed["time_s"] is not None

    ok = adapter.run("seq", model="fake/model", workdir=Path("."))
    assert ok["success"] is True and ok["error"] == ""

    payload = ca.compare(
        adapters=[adapter], task_ids=["seq", "pick"], model="fake/model", trials=1, fake=True,
    )
    s = payload["summary"]["bemtevi"]
    assert s["runs"] == 2 and s["successes"] == 1 and s["success_rate"] == 0.5
    assert s["errors"] == ["fake failure for testing"]


def test_model_mismatch_refuses_to_compare(tmp_path, monkeypatch):
    ca = _compare()
    a = ca.FakeAdapter("bemtevi")
    b = ca.FakeAdapter("freefall", model_override="opencode-go/other-model")

    payload = ca.compare(
        adapters=[a, b], task_ids=["seq"], model="opencode-go/deepseek-v4.1-flash",
        trials=1, fake=True,
    )
    assert payload["refused"] is not None
    assert "different models" in payload["refused"]["reason"]
    assert payload["model"]["match"] is False
    assert payload["results"] == [] and payload["summary"] == {}
    assert payload["model"]["adapters"]["bemtevi"]["normalized"] == "opencode-go/deepseek-v4.1-flash"

    # The CLI writes the refusal to JSON and exits non-zero instead of running anything.
    monkeypatch.setattr(ca, "build_adapters", lambda _args: [a, b])
    out = tmp_path / "refused.json"
    rc = ca.main(["--fake", "--tasks", "seq", "--out", str(out)])
    assert rc == 2
    refused = json.loads(out.read_text(encoding="utf-8"))
    assert refused["refused"] is not None and refused["results"] == []


def test_freefall_missing_is_recorded_as_skipped(tmp_path, monkeypatch):
    ca = _compare()
    monkeypatch.setattr(ca, "find_freefall", lambda: None)

    adapter = ca.FreefallAdapter(config_path=tmp_path / "missing.json")
    res = adapter.run("seq", model="fake/model", workdir=tmp_path)
    assert res["skipped"] == "freefall not installed"
    assert res["success"] is False and res["error"] == ""

    payload = ca.compare(
        adapters=[ca.FakeAdapter("bemtevi"), adapter], task_ids=["seq"], model="fake/model",
        trials=1, fake=True,
    )
    assert payload["refused"] is None
    assert payload["adapters"]["freefall"]["available"] is False
    assert payload["adapters"]["freefall"]["detail"] == "freefall not installed"
    rows = [r for r in payload["results"] if r["adapter"] == "freefall"]
    assert len(rows) == 1 and rows[0]["skipped"] == "freefall not installed"
    assert payload["summary"]["freefall"]["runs"] == 0
    assert payload["summary"]["freefall"]["skipped"] == 1
    assert payload["summary"]["freefall"]["skip_reasons"] == ["freefall not installed"]
    assert payload["honesty"]["freefall_available"] is False
    assert payload["honesty"]["measured"] is False
    assert payload["honesty"]["comparable"] is False
    assert any("Freefall is not installed" in n for n in payload["honesty"]["notes"])


def test_model_normalization():
    ca = _compare()
    assert ca.normalize_model("opencode-go:deepseek-v4.1-flash") == ca.normalize_model(
        "  OpenCode-Go/deepseek-v4.1-flash "
    )
    assert ca.normalize_model("ollama:qwen3-vl:4b") == "ollama/qwen3-vl:4b"
    assert ca.normalize_model("ollama/qwen3-vl:4b") == "ollama/qwen3-vl:4b"
    assert ca.normalize_model("opencode-go:deepseek-v4.1-flash") != ca.normalize_model("ollama:qwen3-vl")
    assert ca.normalize_model("") == ""


def test_freefall_config_drives_command_and_metrics_without_gui(tmp_path, monkeypatch):
    ca = _compare()
    cfg_path = tmp_path / "freefall.config.json"
    cfg_path.write_text(json.dumps({
        "model": "ollama:qwen3-vl:4b",
        "command": ["{exe}", "run", "--text", "{prompt}", "--provider", "{model}"],
        "use_bench_window": False,
        "json_fields": {"success": "ok", "cost_usd": "cost", "action_response_ms": "action_ms"},
    }), encoding="utf-8")
    monkeypatch.setattr(ca, "find_freefall", lambda: "freefall")
    adapter = ca.FreefallAdapter(config_path=cfg_path)
    assert adapter.available() == (True, "freefall")
    assert adapter.resolved_model("other:model") == "ollama/qwen3-vl:4b"

    seen: dict = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = list(cmd)
        seen["cwd"] = kwargs.get("cwd")
        return types.SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"ok": True, "cost": 0.25, "action_ms": [12.5, 9.0]}),
            stderr="",
        )

    monkeypatch.setattr(ca.subprocess, "run", fake_run)
    res = adapter.run("seq", model="ollama:qwen3-vl:4b", workdir=tmp_path)

    assert seen["cmd"] == ["freefall", "run", "--text", ca.task_prompt("seq"), "--provider", "ollama:qwen3-vl:4b"]
    assert seen["cwd"] == str(tmp_path)
    assert res["success"] is False and res["reported_success"] is True
    assert res["cost_usd"] == 0.25
    assert res["action_response_ms"] == [12.5, 9.0]
    assert res["graded_by"] == "none"
    assert res["time_s"] is not None
    assert not res["transcript"]
    assert ca.normalize_result(res)["status"] == "unverified"


def test_real_mode_requires_model_and_valid_tasks(tmp_path):
    ca = _compare()
    out = tmp_path / "nothing.json"
    assert ca.main(["--out", str(out)]) == 2
    assert not out.exists()
    assert ca.main(["--model", "fake:model", "--tasks", "bogus", "--out", str(out)]) == 2
    assert not out.exists()


# ---------------------------------------------------------------------------
# Plan-only (guide) mode: plans are compared, never task success
# ---------------------------------------------------------------------------

class _FakeProc:
    """Minimal Popen stand-in: yields stdout lines, empty stderr, exits cleanly."""

    def __init__(self, lines, returncode=0):
        self._lines = list(lines)
        self.returncode = returncode
        self.stdout = iter([ln + "\n" for ln in self._lines])
        self.stderr = []

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self.returncode = -9


def test_plan_only_fake_mode_json_shape(tmp_path):
    ca = _compare()
    out = tmp_path / "plan-fake.json"
    md = tmp_path / "plan-fake.md"

    rc = ca.main(["--fake", "--plan-only", "--tasks", "seq,pick", "--out", str(out), "--md", str(md)])

    assert rc == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["plan_only"] is True
    assert payload["fake"] is True
    assert payload["refused"] is None
    assert payload["honesty"]["plan_only"] is True
    assert payload["honesty"]["measured"] is False
    assert payload["honesty"]["plan_measured"] is False  # fake plans are not measurements
    for r in payload["results"]:
        assert r["success"] is False and r["executed"] is False
        assert r["graded_by"] == "plan"
        plan = r["plan"]
        assert plan["line_count"] == 2 and plan["lines"]
        assert plan["targets_expected"] and plan["targets_missing"] == []
        assert plan["target_ratio"] == 1.0 and plan["action_named"] is True
        assert plan["score"] == 1.0
        assert plan["time_to_plan_s"] is not None
        assert plan["model_calls"] > 0
    for name in ca.ADAPTER_NAMES:
        s = payload["summary"][name]
        assert s["successes"] == 0 and s["plan"]["runs"] == 2
        assert s["plan"]["avg_score"] == 1.0
        assert s["plan"]["model_calls"] > 0
    text = md.read_text(encoding="utf-8")
    assert "PLAN-ONLY" in text and "NOT task success" in text
    assert "| Adapter | Task | Plan lines |" in text


def test_build_plan_grades_targets_and_action():
    ca = _compare()
    good = ca.build_plan(
        "form",
        [{"kind": "say", "text": "Preencha Nome com Bemtevi, Código 4821, Cidade Curitiba e clique em ENVIAR"}],
        time_to_plan_s=1.25, total_s=4.0, model_calls=2,
    )
    assert good["targets_missing"] == []
    assert good["target_ratio"] == 1.0
    assert good["action_named"] is True
    assert good["score"] == 1.0
    assert good["time_to_plan_s"] == 1.25

    weak = ca.build_plan("form", [{"kind": "say", "text": "preencha os campos"}])
    assert weak["target_ratio"] == 0.0 and weak["action_named"] is False and weak["score"] == 0.0

    # Whole-word matching: "13" must not count as target "3".
    seq = ca.build_plan("seq", [{"kind": "say", "text": "clique em 13"}])
    assert "3" not in seq["targets_named"]


def test_plan_from_journal_extracts_guide_lines_and_timing():
    ca = _compare()
    events = [
        {"type": "run_start", "ts": 100.0},
        {"type": "planner_turn", "turn": 1, "ttft_ms": 800, "total_ms": 1500, "lines": 2},
        {"type": "command", "ts": 101.2, "raw": 'callout #3 "clique no 3"', "kind": "callout",
         "args": {}, "decision": {"verdict": "allow"}, "action": {"ok": True}},
        {"type": "command", "ts": 102.0, "raw": 'say "depois o 7"', "kind": "say",
         "args": {}, "decision": {"verdict": "allow"}, "action": {"ok": True}},
        {"type": "command", "ts": 103.0, "raw": "click #2", "kind": "click",
         "args": {}, "decision": {"verdict": "deny"}, "action": {"denied": True}},
        {"type": "run_end", "status": "done", "summary": "planejado", "duration_ms": 3500},
    ]
    info = ca.plan_from_journal(events)
    assert [ln["text"] for ln in info["lines"]] == ['callout #3 "clique no 3"', 'say "depois o 7"', "click #2"]
    assert info["time_to_plan_s"] == 1.2
    assert info["model_calls"] == 1
    assert info["total_s"] == 3.5
    assert info["denied_actions"] == 1
    assert info["status"] == "done" and info["summary"] == "planejado"


def test_freefall_guide_missing_client_or_brain_is_skipped(tmp_path, monkeypatch):
    ca = _compare()
    adapter = ca.FreefallGuideAdapter(config_path=tmp_path / "missing.json")

    monkeypatch.setattr(ca, "find_freefall_client", lambda: None)
    assert adapter.available() == (False, "freefall-windows client not found")
    res = adapter.run("seq", model="fake/model", workdir=tmp_path)
    assert res["skipped"] == "freefall-windows client not found"
    assert res["success"] is False and res["error"] == ""

    monkeypatch.setattr(ca, "find_freefall_client", lambda: "freefall-windows.exe")
    monkeypatch.setattr(ca, "freefall_brain_running", lambda: False)
    ok, detail = adapter.available()
    assert ok is False and "brain not running" in detail
    res = adapter.run("seq", model="fake/model", workdir=tmp_path)
    assert "brain not running" in res["skipped"]


def test_freefall_guide_parses_plan_lines_without_gui(tmp_path, monkeypatch):
    ca = _compare()
    cfg = tmp_path / "freefall.config.json"
    cfg.write_text(json.dumps({
        "model": "opencode-go/deepseek-v4.1-flash-fast",
        "use_bench_window": False,
    }), encoding="utf-8")
    adapter = ca.FreefallGuideAdapter(config_path=cfg, seconds=10)
    monkeypatch.setattr(ca, "find_freefall_client", lambda: "freefall-windows.exe")
    monkeypatch.setattr(ca, "freefall_brain_running", lambda: True)
    seen = {}

    def fake_popen(cmd, **kwargs):
        seen["cmd"] = list(cmd)
        return _FakeProc([
            "session s_1 with freefall/0.2",
            "c_000000000001 ok=true",
            "say: Marque Maçã, Uva, Banana, Laranja, Abacaxi, Manga e Pera e clique em CONFIRMAR.",
            "EXIT=0",
        ])

    monkeypatch.setattr(ca.subprocess, "Popen", fake_popen)
    assert adapter.available() == (True, "freefall-windows.exe")
    res = adapter.run("pick", model="opencode-go/deepseek-v4.1-flash-fast", workdir=tmp_path)

    assert seen["cmd"] == [
        "freefall-windows.exe", "--text", ca.task_prompt("pick"),
        "--mode", "guide", "--seconds", "10", "--yes",
    ]
    assert res["success"] is False and res["executed"] is False
    assert res["graded_by"] == "plan"
    plan = res["plan"]
    assert plan["line_count"] == 2
    assert plan["targets_missing"] == [] and plan["action_named"] is True
    assert plan["model_calls"] is None
    assert plan["time_to_plan_s"] is not None
    assert res["error"] == ""


def test_bemtevi_guide_reads_run_journal_without_gui(tmp_path, monkeypatch):
    ca = _compare()
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    events = [
        {"type": "run_start", "ts": 10.0},
        {"type": "planner_turn", "turn": 1, "ttft_ms": 600, "total_ms": 900, "lines": 1},
        {"type": "command", "ts": 11.0, "raw": 'callout #2 "clique no botão 3"', "kind": "callout",
         "args": {}, "decision": {"verdict": "allow"}, "action": {"ok": True}},
        {"type": "run_end", "status": "done", "summary": "guia curto", "duration_ms": 1800},
    ]
    (run_dir / "events.jsonl").write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8",
    )
    monkeypatch.setattr(ca, "_run_capture", lambda *a, **k: {
        "returncode": 0, "stdout": json.dumps({"run_dir": str(run_dir), "status": "done"}),
        "stderr": "", "lines": [], "elapsed_s": 1.8, "timed_out": False,
    })
    adapter = ca.BemteviGuideAdapter(use_bench_window=False, max_turns=4)
    ok, detail = adapter.available()
    assert ok is True, detail
    res = adapter.run("seq", model="fake/model", workdir=tmp_path)

    assert res["success"] is False and res["executed"] is False
    assert res["run_dir"] == str(run_dir)
    plan = res["plan"]
    assert plan["line_count"] == 1 and plan["model_calls"] == 1
    assert plan["time_to_plan_s"] == 1.0
    assert plan["targets_named"] == ["3"]
    assert res["error"] == ""


def test_guide_adapter_names_require_plan_only(tmp_path):
    ca = _compare()
    out = tmp_path / "guide.json"
    rc = ca.main(["--adapters", "freefall-guide", "--model", "opencode-go/deepseek-v4.1-flash",
                  "--out", str(out)])
    assert rc == 2
    assert not out.exists()


def test_exit_zero_and_stdout_never_verify_execution(tmp_path, monkeypatch):
    ca = _compare()
    adapter = ca.FreefallAdapter()
    monkeypatch.setattr(ca, "find_freefall", lambda: "freefall")
    monkeypatch.setattr(adapter, "load_config", lambda: {
        "command": ["{exe}"], "use_bench_window": False, "json_fields": {"success": "success"},
    })
    process = types.SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(ca.subprocess, "run", lambda *a, **kw: process)
    for text in ("", "bad JSON", '{"success":true}', '{"success":"false"}'):
        process.stdout = text
        row = adapter.run("seq", model="test", workdir=tmp_path)
        assert row["status"] == "unverified"
        assert not row["success"] and not row["verified"]
    process.returncode = 4
    assert adapter.run("seq", model="test", workdir=tmp_path)["status"] == "error"


def test_verifier_takes_precedence_over_stdout(tmp_path, monkeypatch):
    ca = _compare()
    adapter = ca.FreefallAdapter()
    monkeypatch.setattr(ca, "find_freefall", lambda: "freefall")
    monkeypatch.setattr(adapter, "load_config", lambda: {
        "command": ["{exe}"], "json_fields": {"success": "success"},
    })
    snapshot = {}
    state = types.SimpleNamespace(snapshot=lambda rid: snapshot)
    server = types.SimpleNamespace(state=state, close=lambda: None)
    monkeypatch.setattr(ca, "open_bench_window", lambda *a: (
        dict(server=server, rid="1", window=server, launch_wall=0, url=""), ""))
    proc = types.SimpleNamespace(returncode=0, stdout='{"success":true}', stderr="")
    monkeypatch.setattr(ca.subprocess, "run", lambda *a, **kw: proc)
    def run():
        return adapter.run("seq", model="test", workdir=tmp_path)
    assert run()["status"] == "unverified"
    snapshot.update(done=False, success=False)
    assert run()["status"] == "failed"
    proc.stdout = '{"success":false}'
    snapshot.update(done=True, success=True, done_at=1500)
    assert run()["status"] == "success" and run()["time_s"] == 1.5
    proc.returncode = 1
    assert run()["status"] == "error" and not run()["success"]


def test_complete_pair_and_plan_required_for_comparison(monkeypatch):
    ca = _compare()
    a, b = ca.FakeAdapter("a"), ca.FakeAdapter("b")
    monkeypatch.setattr(ca, "environment_info", lambda model: {})
    monkeypatch.setattr(ca, "load_task_defs", lambda *a, **kw: {})
    monkeypatch.setattr(a, "run", lambda *a, **kw: dict(graded_by="bench_server", success=True))
    monkeypatch.setattr(b, "run", lambda *a, **kw: dict(graded_by="json", success=True, time_s=1))
    def report(plan_only=False):
        return ca.compare(adapters=[a,b], model="test", task_ids=["seq"], plan_only=plan_only)
    assert report()["honesty"]["measured"] and not report()["honesty"]["comparable"]
    monkeypatch.setattr(b, "run", lambda *a, **kw: dict(graded_by="bench_server", success=False))
    assert report()["honesty"]["comparable"]
    monkeypatch.setattr(a, "run", lambda *a, **kw: dict(graded_by="plan", plan={"line_count":1}))
    partial = report(True)
    assert partial["honesty"]["plan_measured"] and not partial["honesty"]["measured"]
    assert not partial["honesty"]["comparable"]
    assert partial["summary"]["a"]["success_rate"] is None
    monkeypatch.setattr(b, "run", a.run)
    assert report(True)["honesty"]["comparable"]


def test_summary_counts_cost_of_failures_and_keeps_unknowns():
    ca = _compare()
    rows = [ca.make_result("a", "seq", graded_by="bench_server", success=True, cost_usd=0.1, time_s=1),
            ca.make_result("a", "seq", graded_by="bench_server", success=False, cost_usd=0.2, time_s=3),
            ca.make_result("a", "seq", skipped="missing")]
    stats = ca.summarize(rows)["a"]
    assert stats["cost_per_success_usd"] == 0.3
    assert stats["time_s"]["p95"] == 2.9
    assert stats["skipped"] == stats["failed"] == stats["successes"] == 1
    rows.append(ca.make_result("a","seq",error="timeout"))
    rows.append(ca.make_result("a","seq",success="true"))
    stats = ca.summarize(rows)["a"]
    assert stats["cost_per_success_usd"] is None and stats["cost_usd"] is None
    assert stats["error_count"] == stats["unverified"] == 1
    assert stats["success_rate"] == 0.25


def test_dirty_fingerprint_changes_without_leaking_new_source(tmp_path, monkeypatch):
    ca = _compare()
    monkeypatch.setattr(ca, "ROOT", tmp_path)
    monkeypatch.setattr(ca.subprocess,"check_output",lambda args,**kw: b"src/new.py\0" if args[1] != "diff" else b"")
    (tmp_path/"src").mkdir()
    path = tmp_path/"src/new.py"
    path.write_text("first")
    before = ca.git_state()
    path.write_text("second")
    after = ca.git_state()
    assert before["dirty"] and after["source_changes"] == 1
    assert before["source_delta_sha256"] != after["source_delta_sha256"]
    assert "new.py" not in str(after) and "second" not in str(after)
