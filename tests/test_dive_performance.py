"""Deterministic offline workload. Run pytest -s to display capture counters."""

import pytest

from bemtevi.brain.loop import DiveRunner
from bemtevi.config import Config
from bemtevi.core.executor import Executor
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.hooks import NullMonitor
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.types import ActionResult, Mode, PolicyDecision, Verdict


class CountingDesktop(FakeDesktop):
    def __init__(self):
        super().__init__()
        self.frames = []

    def observe(self, **kwargs):
        obs = super().observe(**kwargs)
        self.frames.append((len(obs.image or b""), len(obs.elements)))
        return obs


class Script:
    def __init__(self, *plans):
        self.plans = plans
        self.calls = 0

    def stream_chat(self, messages, **kwargs):
        self.calls += 1
        yield self.plans[self.calls - 1]


def make_runner(*plans, instant=(), answers=None, **kwargs):
    cfg = Config()
    cfg.set("desktop.own_cursor", False)
    desk = CountingDesktop()
    executor = Executor(desk, PolicyEngine(cfg), cfg, NullHUD(answers=answers), NullMonitor())
    return DiveRunner(
        "teste", desktop=desk, executor=executor, config=cfg, provider=Script(*plans),
        instant_commands=[parse_line(line) for line in instant], max_turns=3, **kwargs,
    )


def test_workload():
    instant = make_runner(instant=["press ctrl+tab"])
    batch = make_runner("click #3\n", 'done "salvo"')
    denied = make_runner("click #4\npress ctrl+s", 'done "enganoso"')
    for case, runner in (("instant", instant), ("batch", batch), ("denied", denied)):
        runner.run()
        print(case, runner.desktop.frames, runner.provider.calls, runner.status)
    assert ("press", "ctrl+tab") in instant.desktop.calls
    assert ("saved", "") in batch.desktop.calls
    assert not denied.desktop.calls
    assert instant.desktop.frames[0][0] == 0 and instant.desktop.frames[0][1] > 0
    assert len(batch.desktop.frames) == 2
    assert denied.provider.calls == 1 and denied.status == "failed"


@pytest.mark.parametrize("instant", [True, False])
@pytest.mark.parametrize("reactive", [True, False])
@pytest.mark.parametrize("failure", [dict(ok=False), dict(ok=True, denied=True), dict(ok=False, dry_run=True)])
def test_unsuccessful_result_ends_task(monkeypatch, instant, reactive, failure):
    lines = ["click #3", "press ctrl+s", 'done "enganoso"']
    runner = make_runner("\n".join(lines), "press ctrl+s", instant=lines if instant else (), reactive=reactive)
    calls = []

    def execute(cmd, *_args, **_kwargs):
        calls.append(cmd.kind)
        return PolicyDecision(Verdict.ALLOW), ActionResult(kind=cmd.kind, **failure)

    monkeypatch.setattr(runner.executor, "execute", execute)
    assert runner.run()["status"] == "failed"
    assert calls == ["click"] and runner.provider.calls == int(not instant)


@pytest.mark.parametrize("mode", [Mode.AUTO, Mode.REVIEW])
def test_sensitive_action_cannot_be_replayed_by_coordinates(mode):
    runner = make_runner("click #4", 'click 1145 637\ndone "ok"', answers=[True, True], mode=mode)
    assert runner.run()["status"] == "failed"
    assert runner.desktop.calls.count(("sent", "")) == 1
    assert "sensível" in runner.summary


@pytest.mark.parametrize("instant", [False, True])
def test_takeover_drops_rest_even_if_immediately_resumed(instant):
    lines = ["click #3", "press ctrl+s"]
    runner = make_runner("\n".join(lines), 'done "novo"', instant=lines if instant else ())

    def on_event(event):
        if event["type"] == "action":
            runner.pause()
            runner.resume()

    runner.on_event = on_event
    assert runner.run()["status"] == ("stopped" if instant else "done")
    assert ("press", "ctrl+s") not in runner.desktop.calls
    assert len(runner.desktop.frames) == (1 if instant else 2)
    assert runner.provider.calls == (0 if instant else 2)


def test_probe_failure_reobserves_without_executing_rest(monkeypatch):
    runner = make_runner("click #3\npress ctrl+s", 'done "novo"')
    monkeypatch.setattr(runner, "_quick_observe", lambda: None)
    assert runner.run()["summary"] == "novo"
    assert ("press", "ctrl+s") not in runner.desktop.calls
    assert len(runner.desktop.frames) == 2


def test_configured_decider_uses_after_frame_without_duplicate_probe():
    class Decider:
        name = "test"

        def verify_done(self, goal, summary, obs):
            self.after = obs.image
            return True, ""

    decider = Decider()
    runner = make_runner('click #3\ndone "salvo"', decider=decider)
    runner.on_event = lambda event: setattr(runner.desktop, "_img", b"after")
    assert runner.run()["status"] == "done"
    assert decider.after == b"after" and len(runner.desktop.frames) == 2


def test_decider_without_consent_does_not_send_or_repeat(monkeypatch):
    from bemtevi.brain import decider

    monkeypatch.setattr(decider, "ensure_consent", lambda *args, **kwargs: False)
    monkeypatch.setattr(decider, "create_provider", lambda *args, **kwargs: pytest.fail("no consent"))
    verifier = decider.ChatDecider("fake:demo", Config())
    runner = make_runner('done "salvo"', decider=verifier)
    assert runner.run()["status"] == "failed" and runner.provider.calls == 1
    assert "consentimento" in runner.summary


@pytest.mark.parametrize("instant", [True, False])
@pytest.mark.parametrize("reactive", [True, False])
@pytest.mark.parametrize("target", [None, {"window_verified": False, "hwnd": 101}, {"hwnd": 101}])
def test_unverified_open_cancels_followup(monkeypatch, instant, reactive, target):
    lines = ["open notepad", "wait 1", "press ctrl+s", 'done "salvo"']
    runner = make_runner("\n".join(lines), "open notepad", instant=lines if instant else (), reactive=reactive)
    seen = []

    def execute(cmd, *_args, **_kwargs):
        seen.append(cmd.kind)
        return PolicyDecision(Verdict.ALLOW), ActionResult(True, cmd.kind, target=target)

    monkeypatch.setattr(runner.executor, "execute", execute)
    assert runner.run()["status"] == "failed"
    assert "não verificada após open" in runner.summary
    assert seen == ["open", "wait"] and runner.provider.calls == int(not instant)


@pytest.mark.parametrize("instant", [True, False])
@pytest.mark.parametrize("kind", ["open", "focus"])
@pytest.mark.parametrize("hwnd", [101, 999])
def test_destination_must_match_fresh_observation(monkeypatch, instant, kind, hwnd):
    lines = [f"{kind} notepad", "press ctrl+s", 'done "salvo"']
    runner = make_runner("\n".join(lines), instant=lines if instant else (), reactive=False)
    seen = []

    def execute(cmd, obs, *_args, **_kwargs):
        seen.append((cmd.kind, obs))
        target = {"hwnd": hwnd}
        if cmd.kind == "open":
            target["window_verified"] = True
        return PolicyDecision(Verdict.ALLOW), ActionResult(True, cmd.kind, target=target)

    monkeypatch.setattr(runner.executor, "execute", execute)
    assert runner.run()["status"] == ("done" if hwnd == 101 else "failed")
    assert len(runner.desktop.frames) == 2
    if hwnd == 101:
        assert seen[1][0] == "press" and seen[1][1] is not seen[0][1]
    else:
        assert len(seen) == 1


def test_unverified_launch_cannot_repeat_across_turns(monkeypatch):
    runner = make_runner("open notepad", "open notepad", reactive=False)
    seen = []

    def execute(cmd, *_args, **_kwargs):
        seen.append(cmd.kind)
        return PolicyDecision(Verdict.ALLOW), ActionResult(True, cmd.kind)

    monkeypatch.setattr(runner.executor, "execute", execute)
    assert runner.run()["status"] == "failed" and seen == ["open"]


def test_launch_in_dry_run_needs_no_window():
    runner = make_runner('open notepad\npress ctrl+s\ndone "simulado"', mode=Mode.DRY_RUN)
    assert runner.run()["status"] == "done" and not runner.desktop.calls
    assert runner.command_count == 3 and len(runner.desktop.frames) == 1


def test_executor_launch_without_new_window_stops_input():
    runner = make_runner('open notepad\ntype "destino incerto"\ndone "salvo"')
    assert runner.run()["status"] == "failed" and runner.provider.calls == 1
    assert "não verificada" in runner.summary
    assert runner.desktop.calls == [("open", "notepad")]


def test_executor_focus_rechecks_password_after_window_change(monkeypatch):
    runner = make_runner('focus "Bloco de Notas"\ntype "exemplo"\ndone "salvo"', reactive=False)
    focus = runner.desktop.focus_hwnd

    def focus_password(hwnd):
        runner.desktop.focused_id = 5
        return focus(hwnd)

    monkeypatch.setattr(runner.desktop, "focus_hwnd", focus_password)
    assert runner.run()["status"] == "failed"
    assert "senha" in runner.summary and not runner.desktop.text


def test_dry_run_never_invokes_chat_verifier(monkeypatch):
    from bemtevi.brain.decider import ChatDecider

    verifier = ChatDecider("fake:demo", Config())
    monkeypatch.setattr(verifier, "_ask", lambda *args, **kwargs: pytest.fail("unexpected chat"))
    runner = make_runner('open notepad\ndone "simulado"', mode=Mode.DRY_RUN, decider=verifier)
    assert runner.run()["status"] == "done"


def test_no_retry_after_invalid_verification(monkeypatch):
    from bemtevi.brain.decider import ChatDecider

    verifier = ChatDecider("fake:demo", Config())
    monkeypatch.setattr(verifier, "_ask", lambda *args, **kwargs: {"answer": "unknown"})
    runner = make_runner('done "salvo"', "click #4", decider=verifier)
    assert runner.run()["status"] == "failed"
    assert runner.provider.calls == 1 and not runner.desktop.calls
