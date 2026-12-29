"""Independent piano-note and recorded-rhythm verifier tests."""

import json
import sys
import threading
import urllib.error
import urllib.request
import wave
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))
import piano_bench as bench  # noqa: E402


def test_verified_original_take_requires_notes_diversity_rhythm_and_finish(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(bench.time, "monotonic", lambda: clock[0])
    state = bench.PianoState()
    for note, advance in [(67, 0), (64, .3), (69, .3), (72, .3), (69, 1), (65, .3), (64, .3), (67, .5)]:
        clock[0] += advance
        view = state.play(note)
    assert view["ready"] and not view["done"]
    assert view["notes"] == 8 and view["pitches"] == 5
    assert view["short_gaps"] == 6 and view["long_gaps"] == 1
    assert state.finish()["done"]
    assert state.completed_at == clock[0]
    assert state.play(60)["notes"] == 8


def test_fast_key_mashing_cannot_pass_rhythm_requirement(monkeypatch):
    clock = [10.0]
    monkeypatch.setattr(bench.time, "monotonic", lambda: clock[0])
    state = bench.PianoState()
    for i in range(8):
        clock[0] += .02
        state.play(60 + i)
    result = state.finish()
    assert result["notes"] == result["pitches"] == 8
    assert not result["ready"] and not result["done"] and result["finish_attempts"] == 1


def test_note_bounds_and_recording_limit():
    state = bench.PianoState()
    for value in [59, 85, 60.0, True]:
        assert state.play(value)["notes"] == 0
    for _ in range(bench.MAX_NOTES):
        state.play(64)
    assert state.play(64)["notes"] == bench.MAX_NOTES
    assert state.snapshot()["rejected"] == 5


def test_server_accepts_only_actual_piano_keys_and_finish_request():
    state = bench.PianoState()
    server = bench.PianoServer(state, "Piano verification fixture")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with urllib.request.urlopen(base) as response:
            page = response.read().decode()
        assert "Piano verification fixture" in page and "Finish take" in page

        def send(path, value):
            request = urllib.request.Request(base + path, data=json.dumps(value).encode(),
                                             headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(request) as response:
                return json.load(response)

        assert send("/note", {"midi": 67})["notes"] == 1
        assert not send("/finish", {})["done"]
        with pytest.raises(urllib.error.HTTPError) as rejected:
            send("/note", {"midi": 58})
        assert rejected.value.code == 400
        assert state.snapshot()["notes"] == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_wave_uses_actual_recorded_onsets_and_pitches(tmp_path):
    path = tmp_path / "notes.wav"
    assert bench.render_recording([{"midi": 60, "elapsed_s": 0}, {"midi": 65, "elapsed_s": .4}], path)
    with wave.open(str(path), "rb") as sound:
        assert sound.getnchannels() == 1
        assert sound.getsampwidth() == 2
        assert sound.getframerate() == 22050
        assert sound.getnframes() / sound.getframerate() == pytest.approx(1.32, abs=.001)
        assert any(sound.readframes(2205))
    assert not bench.render_recording([], tmp_path / "empty.wav")
