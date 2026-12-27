from __future__ import annotations

import io
from collections.abc import Iterator
from typing import Any

from bemtevi.brain.loop import DiveRunner
from bemtevi.brain.prompts import build_turn_user_text
from bemtevi.config import Config
from bemtevi.core.executor import Executor, progress_text
from bemtevi.core.fake import FakeDesktop, _demo_jpeg
from bemtevi.core.grammar import parse_line
from bemtevi.core.hooks import NullMonitor
from bemtevi.core.journal import load_events
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import PolicyEngine
from bemtevi.core.screen import image_diff_score
from bemtevi.core.types import Mode
from bemtevi.popup import _looks_like_request
from bemtevi.runtime import Runtime
from bemtevi.voice import tts as tts_mod
from bemtevi.voice.continuous import ContinuousListener


class ScriptProvider:
    """Provider that yields a scripted list of lines per planner call."""

    spec, model, session_id = "test:script", "script", "ses_script"

    def __init__(self, scripts: list[list[str]]):
        self.scripts = scripts
        self.calls = 0
        self.messages_log: list[list[dict[str, Any]]] = []
        self.last_stats: dict[str, Any] = {}

    def stream_chat(self, messages, **_: Any) -> Iterator[str]:
        self.messages_log.append(messages)
        script = self.scripts[min(self.calls, len(self.scripts) - 1)]
        self.calls += 1
        for line in script:
            yield line + "\n"


def _alt_jpeg() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1280, 720), (220, 40, 40)).save(buf, format="JPEG", quality=70)
    return buf.getvalue()


class ChangingDesktop(FakeDesktop):
    """FakeDesktop whose screen visibly changes (and stays changed) after clicking Salvar."""

    def click(self, x, y, button="left", count=1, duration_ms=140, abort_check=None) -> bool:
        ok = super().click(x, y, button, count, duration_ms, abort_check)
        if ("saved", self.text) in self.calls:
            self._img = _alt_jpeg()
        return ok


# ---------------------------------------------------------------------------
# image diff
# ---------------------------------------------------------------------------

def test_image_diff_score():
    base = _demo_jpeg()
    assert image_diff_score(base, base) == 0.0
    assert image_diff_score(None, base) == 1.0
    alt = _alt_jpeg()
    score = image_diff_score(base, alt)
    assert score > 0.3  # completely different frame
    # cursor-sized / tiny change: paint a small dot on the base frame
    from PIL import Image, ImageDraw

    im = Image.open(io.BytesIO(base)).convert("RGB")
    ImageDraw.Draw(im).ellipse((600, 300, 624, 324), fill=(255, 255, 255))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=70)
    small = image_diff_score(base, buf.getvalue())
    assert small < 0.03  # below the reactive threshold (0.03)


# ---------------------------------------------------------------------------
# reactive replanning
# ---------------------------------------------------------------------------

def _runner(cfg, desk, scripts, *, reactive=True, context=None, hud=None, on_event=None, mode=Mode.REVIEW):
    from bemtevi.config import runs_dir
    from bemtevi.core.journal import new_run

    cfg.set("desktop.own_cursor", False)  # reactivity tests assert classic click calls
    rt = Runtime(cfg, desktop=desk, hud=hud or NullHUD(), headless=True, no_hooks=True, fake=True)
    prov = ScriptProvider(scripts)
    journal = new_run(runs_dir(), "test-reactive", {"goal": "faça a tarefa", "mode": mode.value, "planner": "test:script"})
    runner = DiveRunner(
        "faça a tarefa", desktop=desk, executor=rt.executor, config=cfg, mode=mode, provider=prov,
        hud=rt.hud, max_turns=6, reactive=reactive, context=context, on_event=on_event, journal=journal,
    )
    return runner, prov


def test_reactive_replan_cancels_rest_of_plan_when_screen_changes(tmp_path):
    cfg = Config()
    desk = ChangingDesktop()
    runner, prov = _runner(cfg, desk, [["click #3", "click 300 300", "done \"antigo\""], ["done \"replanejado\""]])
    res = runner.run()
    assert prov.calls == 2
    assert res["status"] == "done" and res["summary"] == "replanejado"
    # After Salvar changed the screen, the blind follow-up `click 300 300` and the stale `done` were skipped.
    assert ("click", 300, 300, "left", 1) not in desk.calls
    ev = load_events(runner.journal.run_dir)
    replans = [e for e in ev if e["type"] == "replan"]
    assert len(replans) == 1 and replans[0]["after"] == "click #3" and replans[0]["score"] >= 0.03
    done_cmds = [e for e in ev if e["type"] == "command" and e["kind"] == "done"]
    assert len(done_cmds) == 1 and "replanejado" in done_cmds[0]["raw"]


def test_reactive_disabled_keeps_original_batch(tmp_path):
    cfg = Config()
    desk = ChangingDesktop()
    runner, prov = _runner(
        cfg, desk, [["click #3", "click 300 300", "done \"fim\""], ["done \"outro\""]], reactive=False
    )
    res = runner.run()
    assert prov.calls == 1 and res["summary"] == "fim"
    assert ("click", 300, 300, "left", 1) in desk.calls


def test_reactive_stops_after_denied_command(tmp_path):
    cfg = Config()
    desk = FakeDesktop()
    runner, prov = _runner(cfg, desk, [["click #4", "click 300 300", "done \"enviado\""], ["done \"ok, cancelei\""]])
    res = runner.run()
    assert prov.calls == 1 and res["status"] == "failed"
    assert ("click", 300, 300, "left", 1) not in desk.calls
    assert ("sent", "") not in desk.calls


def test_context_is_passed_to_planner(tmp_path):
    cfg = Config()
    desk = FakeDesktop()
    ctx = ['- Usuário pediu: "abra o notepad" → done: aberto']
    runner, prov = _runner(cfg, desk, [["done \"ok\""]], context=ctx)
    runner.run()
    user_text = prov.messages_log[0][1]["content"][0]["text"]
    assert "CONVERSA RECENTE" in user_text and "abra o notepad" in user_text


def test_build_turn_user_text_without_context_has_no_section():
    desk = FakeDesktop()
    obs = desk.observe(include_image=False)
    txt = build_turn_user_text("g", 1, 5, "review", obs, [])
    assert "CONVERSA RECENTE" not in txt
    txt2 = build_turn_user_text("g", 1, 5, "review", obs, [], context=["- linha"])
    assert "CONVERSA RECENTE" in txt2 and "- linha" in txt2


# ---------------------------------------------------------------------------
# progress text, cursor-only feedback, prompt helpers
# ---------------------------------------------------------------------------

def test_progress_text_phrases():
    desk = FakeDesktop()
    obs = desk.observe(include_image=False)
    assert progress_text(parse_line("click #3"), obs) == 'clicando em "Salvar"'
    assert progress_text(parse_line("type #2 \"olá mundo\""), obs) == 'digitando "olá mundo" em "Editor de texto"'
    assert progress_text(parse_line("open notepad"), obs) == "abrindo notepad"
    assert progress_text(parse_line("press ctrl+s"), obs) == "teclando ctrl+s"
    assert progress_text(parse_line("drag 1 2 3 4"), obs) == "arrastando"


def test_click_emits_only_cursor_no_automatic_feedback():
    class RecHUD(NullHUD):
        def __init__(self):
            super().__init__()
            self.calls = []

        def annotate(self, items, ttl_s=2.5):
            self.calls.append((items, ttl_s))

    cfg = Config()
    desk = FakeDesktop()
    hud = RecHUD()
    ex = Executor(desk, PolicyEngine(cfg), cfg, hud, NullMonitor())
    obs = desk.observe(include_image=False)
    res = ex.execute(parse_line("click #3"), obs, Mode.REVIEW, background=True)[1]
    assert res.ok
    kinds = [it.get("kind") for items, _ttl in hud.calls for it in items]
    assert kinds == ["cursor"]  # no automatic ring/halo/ripple/waves
    cursor = next(it for items, _ttl in hud.calls for it in items if it.get("kind") == "cursor")
    assert (cursor["x"], cursor["y"]) == (1040, 637) and cursor["press"] is True
    assert "label" not in cursor
    # denied clicks emit no annotation at all
    hud.calls.clear()
    res = ex.execute(parse_line("click #4"), obs, Mode.REVIEW, background=True)[1]
    assert res.denied and not hud.calls


def test_looks_like_request_heuristics():
    assert _looks_like_request("abra o bloco de notas") is True
    assert _looks_like_request("abra o bloco de notas e") is False  # dangling connector → wait for more speech
    assert _looks_like_request("clique no botão azul") is True
    assert _looks_like_request("olá, tudo bem por aí") is False
    assert _looks_like_request("digite olá mundo") is False  # 3 words < 4
    assert _looks_like_request("role a página para baixo") is True


def test_tts_helpers():
    assert tts_mod.estimate_duration("oi") >= 1.2
    assert tts_mod.estimate_duration("x" * 500) <= 9.0
    assert "http" not in tts_mod.clean_text("veja https://example.com agora")
    assert tts_mod.clean_text("**oi** `mundo`") == "oi mundo"
    tts_mod.stop_speaking()  # must never raise


def test_continuous_listener_set_threshold():
    listener = ContinuousListener()
    listener.set_threshold(0.05)
    assert listener.segmenter.cfg.speech_rms == 0.05
    listener.set_threshold(0.0)
    assert listener.segmenter.cfg.speech_rms >= 0.003
