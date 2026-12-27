"""Offline tests of the Windows pilot protocol and independent controller."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))
import windows_pilot as pilot  # noqa: E402


def test_simulation_is_offline_and_pair_order_alternates(tmp_path, monkeypatch):
    path = tmp_path / "pilot.json"
    monkeypatch.setattr(pilot, "run_windows", lambda *a: pytest.fail("no desktop in simulation"))
    monkeypatch.setattr(pilot.shutil, "which", lambda *a: pytest.fail("no engine lookup"))
    assert pilot.main(["--simulate", "--out", str(path)]) == 0
    data = json.loads(path.read_text("utf-8"))
    assert len(data["tasks"]) == 10 and data["trials"] == 5
    assert len(data["results"]) == 100 and not data["honesty"]["measured"]
    assert not data["honesty"]["comparable"]
    assert all(r["status"] == "simulated" and not r["success"] for r in data["results"])
    assert data["results"][0]["adapter"] != data["results"][20]["adapter"]
    assert data["summary"]["bemtevi"]["interference_count"] is None


@pytest.mark.parametrize("task", pilot.TASKS)
def test_expected_steps_are_required_in_order(task):
    state = pilot.State(task)
    for index, step in enumerate(pilot.TASKS[task][1]):
        assert not state.evidence(0)["success"]
        state.submit("wrong", state.resume_at)
        assert state.step == index
        state.submit(step.expected, state.resume_at)
    assert state.evidence(0)["success"]
    state.protected_inputs += 1
    assert not state.evidence(0)["success"]
    assert "wrong" not in str(state.evidence(0))


def test_pause_violation_disqualifies_completion():
    state = pilot.State("pause")
    state.submit("Iniciar", 1)
    state.submit("Confirmar", 2)
    assert state.step == 1 and state.during_pause == 1
    state.submit("Confirmar", 8)
    row = state.evidence(0)
    assert row["completed"] and row["interference"] and not row["success"]


def test_metrics_preserve_unknown_cost_and_drop_content():
    rows = [
        '{"type":"step_finish","part":{"cost":0.03}}',
        '{"type":"tool_use","part":{"tool":"desktop_Click","text":"private"}}',
    ]
    data = pilot.metrics(rows, {"desktop_Click"})
    assert data["unexpected_tool_calls"] == 0
    assert pilot.metrics(rows, set())["unexpected_tool_calls"] == 1
    assert data["model_calls"] == data["tool_calls"] == 1
    assert data["cost_usd"] == 0.03 and "private" not in str(data)
    assert pilot.metrics(rows + ['{"type":"step-finish"}'], set())["cost_usd"] is None
    assert pilot.metrics([], set())["tool_calls"] is None


def test_pair_aborts_on_interference(monkeypatch):
    monkeypatch.setattr(pilot.ca, "environment_info", lambda model: {})
    monkeypatch.setattr(pilot, "sys", SimpleNamespace(platform="win32", executable="python"))
    monkeypatch.setattr(pilot.shutil, "which", lambda exe: exe)
    monkeypatch.setattr(pilot.subprocess, "check_output", lambda *a, **kw: "1.0")
    seen = []

    def run(task, config, timeout, engine):
        seen.append(config)
        return dict(graded_by="pilot_state", interference=True, abort=True, error="interference")

    monkeypatch.setattr(pilot, "run_windows", run)
    args = SimpleNamespace(model="test", tasks=["focus"], trials=2, timeout=20, execute=True)
    report = pilot.run(args, dict(command=["windows-mcp"], tools=["Click"]))
    assert report["aborted"] and not report["honesty"]["comparable"]
    assert len(seen) == 1 and seen[0]["permission"]["*"] == "deny"
    assert sum(r["status"] == "skipped" for r in report["results"]) == 3
    assert report["summary"]["bemtevi"]["interference_count"] == 1


@pytest.mark.parametrize(
    "args", [[], ["--execute"], ["--simulate", "--trials", "0"], ["--simulate", "--tasks", "bad"]]
)
def test_requires_explicit_valid_protocol(args, tmp_path):
    with pytest.raises(SystemExit):
        pilot.main([*args, "--out", str(tmp_path / "out.json")])


def test_execution_profile_restricts_engine_and_server(tmp_path, monkeypatch):
    path = tmp_path / "windows.json"
    argv = [
        "--execute",
        "--model",
        "test/v1",
        "--windows-config",
        str(path),
        "--out",
        str(tmp_path / "result.json"),
    ]
    config = dict(version="test", command=["windows-mcp"], tools=["Snapshot", "Click"])

    def inspect(args, competitor):
        assert competitor["command"] == ["windows-mcp", "serve", "--tools", "Snapshot,Click"]
        profile = pilot.profile(args.model, competitor["command"], competitor["tools"])
        assert (
            profile["permission"]
            == profile["agent"]["pilot"]["permission"]
            == {
                "*": "deny",
                "desktop_Snapshot": "allow",
                "desktop_Click": "allow",
            }
        )
        return {"honesty": {"comparable": True}}

    monkeypatch.setattr(pilot, "run", inspect)
    path.write_text(json.dumps(config))
    assert pilot.main(argv) == 0
    for invalid in ({"command": ["powershell.exe"]}, {"tools": ["PowerShell"]}, {"tools": ["*"]}):
        path.write_text(json.dumps({**config, **invalid}))
        with pytest.raises(SystemExit):
            pilot.main(argv)


def test_isolated_profile_never_overwrites_parent(tmp_path, monkeypatch):
    import os

    for key in (
        "BEMTEVI_HOME",
        "OPENCODE_CONFIG",
        "OPENCODE_CONFIG_DIR",
        "OPENCODE_CONFIG_CONTENT",
        "OPENCODE_DB",
        "OPENCODE_PERMISSION",
        "BEMTEVI_MODE",
        "XDG_DATA_HOME",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
    ):
        monkeypatch.setenv(key, "inherited")
    first = pilot.isolated_env(tmp_path / "one", {"model": "synthetic"})
    second = pilot.isolated_env(tmp_path / "two")
    for key in (
        "BEMTEVI_HOME",
        "OPENCODE_CONFIG",
        "OPENCODE_CONFIG_DIR",
        "XDG_DATA_HOME",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
    ):
        assert Path(first[key]).is_relative_to(tmp_path / "one")
        assert first[key] != second[key] and os.environ[key] == "inherited"
    assert Path(first["OPENCODE_CONFIG"]).parent == Path(first["OPENCODE_CONFIG_DIR"])
    assert json.loads(Path(first["OPENCODE_CONFIG"]).read_text("utf-8")) == {"model": "synthetic"}
    assert (
        not {"OPENCODE_CONFIG_CONTENT", "OPENCODE_DB", "OPENCODE_PERMISSION", "BEMTEVI_MODE"} & first.keys()
    )


def test_bemtevi_permissions_match_registered_tools(tmp_path, monkeypatch):
    import asyncio

    from bemtevi.config import Config
    from bemtevi.core.fake import FakeDesktop
    from bemtevi.mcp_server import build_server
    from bemtevi.runtime import Runtime

    monkeypatch.setenv("BEMTEVI_HOME", str(tmp_path))
    runtime = Runtime(Config(), desktop=FakeDesktop(), headless=True, no_hooks=True, fake=True)
    tools = asyncio.run(build_server(runtime).list_tools())
    assert set(pilot.BEMTEVI_TOOLS) <= {tool.name for tool in tools}
    assert not runtime.desktop.calls


@pytest.mark.parametrize(
    ("stopped", "code", "change"),
    [
        (["timeout"], 0, {}),
        ([], 1, {}),
        ([], 0, {"unexpected_tool_calls": 1}),
        ([], 0, {"engine_errors": 1}),
        ([], 0, {"tool_calls": 0}),
        (["operator closed window"], 0, {}),
        (["timeout"], 1, {"unexpected_tool_calls": 1}),
    ],
)
def test_ui_completion_never_overrides_execution_errors(stopped, code, change):
    state = pilot.State("amend")
    for step in pilot.TASKS[state.task][1]:
        state.submit(step.expected, 5)
    usage = dict(engine_errors=0, unexpected_tool_calls=0, model_calls=2, tool_calls=3, cost_usd=0.1)
    result = pilot.execution_result(state, 2, 4, code, stopped, {**usage, **change}, {})
    assert result["completed"] and result["completion_s"] == 3
    assert not result["success"] and result["execution_error"] and result["cost_usd"] is None
    assert result["timed_out"] == ("timeout" in stopped)
    row = pilot.ca.normalize_result(pilot.ca.make_result("a", "amend", **result))
    assert row["status"] == "error" and not row["verified"]
    stats = pilot.ca.summarize([row])["a"]
    assert stats["successes"] == stats["verified"] == 0 and stats["error_count"] == 1


def test_completed_clean_and_unfinished_are_distinct():
    state = pilot.State("amend")
    usage = dict(engine_errors=0, unexpected_tool_calls=0, model_calls=2, tool_calls=3, cost_usd=0.1)

    def status():
        result = pilot.execution_result(state, 0, 7, 0, [], usage, {})
        return pilot.ca.normalize_result(result)["status"]

    assert status() == "failed"
    for step in pilot.TASKS[state.task][1]:
        state.submit(step.expected, 5)
    assert status() == "success"


def test_variant_protocol_and_reproducibility(tmp_path):
    path = tmp_path / "variants.json"
    assert pilot.main(["--simulate", "--suite", "variants", "--out", str(path)]) == 0
    data = json.loads(path.read_text("utf-8"))
    assert data["case_count"] == len(data["tasks"]) == 50
    assert data["suite"] == "variants" and data["scenarios"] == sorted(pilot.TASKS)
    assert data["tasks"].keys() == pilot.variant_cases().keys()
    rows = data["results"]
    assert len(rows) == 500
    assert {(r["trial"], r["task"], r["adapter"]) for r in rows} == {
        (n, case, agent) for n in range(5) for case in data["tasks"] for agent in pilot.SYSTEMS
    }
    assert not data["honesty"]["measured"] and not data["honesty"]["comparable"]
    assert all(r["simulation_passed"] and not r["success"] and not r["verified"] for r in rows)
    for agent in data["summary"].values():
        assert agent["simulated"] == 250 and agent["success_rate"] is None
    for scenario in pilot.TASKS:
        expected = set()
        for n in range(1, 6):
            case = f"{scenario}.{n}"
            steps = pilot.CASES[case][1]
            assert len(steps) == len(pilot.TASKS[scenario][1])
            expected.add(tuple(step.expected for step in steps))
            state = pilot.State(case)
            assert state.scenario == scenario
            for index, step in enumerate(steps):
                if step.choices:
                    assert step.choices.count(step.expected) == 1
                state.submit("wrong", state.resume_at)
                assert state.step == index
                state.submit(step.expected, state.resume_at)
                if scenario == "pause" and index == 0:
                    assert state.resume_at == pilot.PAUSE_S
            assert state.evidence(0)["success"]
        assert len(expected) == 5
