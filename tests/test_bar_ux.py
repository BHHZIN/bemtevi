from __future__ import annotations

import numpy as np
import pytest

from bemtevi.brain.prompts import PLANNER_SYSTEM
from bemtevi.config import Config
from bemtevi.core.executor import Executor
from bemtevi.core.fake import FakeDesktop
from bemtevi.core.grammar import parse_line
from bemtevi.core.hooks import NullMonitor
from bemtevi.core.overlay import NullHUD
from bemtevi.core.policy import PolicyContext, PolicyEngine
from bemtevi.core.types import CommandParseError, Mode, Verdict, format_command
from bemtevi.runtime import Runtime
from bemtevi.voice.continuous import (
    DEFAULT_WAKE_WORDS,
    ContinuousListener,
    SegmenterConfig,
    SpeechSegmenter,
    fold,
    is_stop,
    split_wake,
)

# ---------------------------------------------------------------------------
# callout command (anchored on-screen bubbles)
# ---------------------------------------------------------------------------

def test_parse_callout_and_format():
    c = parse_line('callout #3 "Clique aqui para salvar"')
    assert c.kind == "callout" and c.args == {"ref": 3, "text": "Clique aqui para salvar"}
    c = parse_line('callout 100 200 "Este é o menu"')
    assert c.args == {"x": 100, "y": 200, "text": "Este é o menu"}
    assert format_command(c) == 'callout 100 200 "Este é o menu"'
    with pytest.raises(CommandParseError):
        parse_line('callout #3')
    with pytest.raises(CommandParseError):
        parse_line('callout 10 20')


def test_callout_policy_allowed_in_guide_and_dry_run():
    cfg = Config()
    pol = PolicyEngine(cfg)
    desk = FakeDesktop()
    obs = desk.observe(include_image=False)
    cmd = parse_line('callout #4 "botão de enviar"')
    for mode in (Mode.REVIEW, Mode.GUIDE, Mode.DRY_RUN, Mode.AUTO):
        d = pol.evaluate(cmd, PolicyContext(mode=mode, observation=obs))
        assert d.verdict == Verdict.ALLOW, mode


def test_executor_emits_callout_item_with_long_ttl():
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
    res = ex.execute(parse_line('callout #3 "Aqui você salva"'), obs, Mode.GUIDE)[1]
    assert res.ok
    items, ttl = hud.calls[-1]
    assert ttl == 14.0
    assert items == [{"kind": "callout", "tx": 1040, "ty": 637, "text": "Aqui você salva"}]
    # coordinate variant maps image → screen
    res = ex.execute(parse_line('callout 100 50 "olha aqui"'), obs, Mode.REVIEW)[1]
    assert res.ok
    items, ttl = hud.calls[-1]
    assert items[0]["kind"] == "callout" and items[0]["tx"] == 100 and items[0]["ty"] == 50 and items[0]["text"] == "olha aqui"
    assert ttl == 14.0
    # clear empties the layer (ttl 0, empty list)
    assert ex.execute(parse_line("clear"), obs, Mode.REVIEW)[1].ok
    assert hud.calls[-1] == ([], 0)


def test_planner_prompt_mentions_callout():
    assert "callout" in PLANNER_SYSTEM
    assert "callout #N" in PLANNER_SYSTEM


def test_fake_callout_flow_emits_annotations(tmp_path):
    cfg = Config()
    desk = FakeDesktop()

    class RecHUD(NullHUD):
        def __init__(self):
            super().__init__()
            self.items = []

        def annotate(self, items, ttl_s=2.5):
            self.items.append((items, ttl_s))

    hud = RecHUD()
    rt = Runtime(cfg, desktop=desk, hud=hud, headless=True, no_hooks=True, fake=True)
    events: list[dict] = []
    res = rt.run_goal("mostra", planner="fake:callout", mode="guide", interactive=False, on_event=events.append)
    assert res["status"] == "done"
    assert desk.calls == []  # guide never acts
    callouts = [it for items, _ttl in hud.items for it in items if it.get("kind") == "callout"]
    assert [c["text"] for c in callouts] == ["Este é o editor de texto.", "Aqui você salva o arquivo."]
    assert (callouts[0]["tx"], callouts[0]["ty"]) == (640, 355)
    assert (callouts[1]["tx"], callouts[1]["ty"]) == (1040, 637)
    # action chips for annotations are NOT emitted (only say/done), keeps the chat clean
    assert not [e for e in events if e["type"] == "action" and e["kind"] == "callout"]


# ---------------------------------------------------------------------------
# continuous listening helpers
# ---------------------------------------------------------------------------

def test_split_wake_variants():
    assert split_wake("Oi bemtevi, rolar para baixo") == (True, "rolar para baixo")
    assert split_wake("bem te vi abra a calculadora") == (True, "abra a calculadora")
    assert split_wake("BEMTEVI, Digite Olá Mundo!") == (True, "Digite Olá Mundo!")
    assert split_wake("hey bemtevi") == (True, "")
    assert split_wake("rolar para baixo") == (False, "rolar para baixo")
    assert split_wake("Oi bemtevi, abre aí", ["bemtevi"])[0] is True
    # wake word in the middle of a sentence is not a wake; "bemtevi" inside a word is not a wake either
    assert split_wake("eu gosto do bemtevi")[0] is False
    assert split_wake("bemtevis sao passaros")[0] is False


def test_is_stop_and_fold():
    assert fold("Próxima Ação ÇÃÉ") == "proxima acao cae"
    for t in ("parar", "Pare!", "stop", "cancela", "Para tudo", "stop it"):
        assert is_stop(t), t
    for t in ("parar de rolar", "não pare", "continue"):
        assert not is_stop(t), t


def test_segmenter_emits_utterance_on_speech_then_silence():
    sr = 16000
    blk = int(sr * 0.03)  # 30 ms
    seg = SpeechSegmenter(SegmenterConfig(sample_rate=sr, speech_rms=0.02, start_ms=90, silence_ms=300, preroll_ms=150))
    quiet = np.zeros(blk, dtype="float32")
    loud = np.full(blk, 0.1, dtype="float32")
    events = []
    # 0.3 s of silence, 0.6 s of speech, 0.6 s of silence
    for _ in range(10):
        events += seg.feed(quiet)
    for _ in range(20):
        events += seg.feed(loud)
    for _ in range(20):
        events += seg.feed(quiet)
    utts = [a for k, a in events if k == "utterance"]
    assert len(utts) == 1
    dur = len(utts[0]) / sr
    assert 0.55 <= dur <= 1.2  # speech + preroll + short trailing silence, not the whole silence
    assert np.max(utts[0]) >= 0.09


def test_segmenter_no_utterance_on_noise_only():
    sr = 16000
    blk = int(sr * 0.03)
    seg = SpeechSegmenter(SegmenterConfig(sample_rate=sr, speech_rms=0.05, silence_ms=150))
    events = []
    rng = np.random.default_rng(1)
    for _ in range(60):
        events += seg.feed((rng.standard_normal(blk) * 0.01).astype("float32"))
    assert events == []
    assert seg._active is False


def test_segmenter_partial_events_and_max_length():
    sr = 16000
    blk = int(sr * 0.03)
    seg = SpeechSegmenter(SegmenterConfig(sample_rate=sr, speech_rms=0.02, silence_ms=600, max_utterance_s=2.0, partial_interval_s=0.5))
    loud = np.full(blk, 0.1, dtype="float32")
    events = []
    for _ in range(120):  # 3.6 s of continuous speech → partials then max-length utterance
        events += seg.feed(loud)
        if any(k == "utterance" for k, _ in events):
            break
    kinds = [k for k, _ in events]
    assert kinds.count("partial") >= 1
    assert kinds.count("utterance") == 1
    utt = [a for k, a in events if k == "utterance"][0]
    assert len(utt) / sr == pytest.approx(2.0, abs=0.1)


def test_segmenter_flush():
    sr = 16000
    blk = int(sr * 0.03)
    seg = SpeechSegmenter(SegmenterConfig(sample_rate=sr, speech_rms=0.02, silence_ms=700))
    loud = np.full(blk, 0.1, dtype="float32")
    for _ in range(10):
        seg.feed(loud)
    assert seg._active is True
    out = seg.flush()
    assert [k for k, _ in out] == ["utterance"] and seg._active is False
    assert seg.flush() == []


def test_continuous_listener_requires_sounddevice(monkeypatch):
    # Simulate an environment without the [voice] extra → clean RuntimeError, no crash.
    import sys

    monkeypatch.setitem(sys.modules, "sounddevice", None)
    listener = ContinuousListener()
    with pytest.raises(RuntimeError):
        listener.start()
    assert "bemtevi" in DEFAULT_WAKE_WORDS
