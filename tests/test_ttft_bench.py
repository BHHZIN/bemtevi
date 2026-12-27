"""Unit tests for the TTFT benchmark harness (pure helpers, no network)."""

from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def _bench():
    evals_dir = str(ROOT / "evals")
    if evals_dir not in sys.path:
        sys.path.insert(0, evals_dir)
    import ttft_bench

    return ttft_bench


def test_percentile_linear_interpolation():
    tb = _bench()
    assert tb.percentile([], 50) is None
    assert tb.percentile([None, 42.0, None], 50) == 42.0
    assert tb.percentile([30, 10, 20], 50) == 20.0
    assert tb.percentile([10, 20, 30, 40], 50) == pytest.approx(25.0)
    assert tb.percentile([10, 20, 30, 40], 25) == pytest.approx(17.5)
    assert tb.percentile([10, 20, 30, 40], 100) == 40.0


def test_ms_stats_and_summarize_group():
    tb = _bench()
    assert tb.ms_stats([None, None]) == {"p50": None, "mean": None, "min": None, "max": None, "n": 0}
    assert tb.ms_stats([100, 200, 300]) == {
        "p50": 200.0,
        "mean": 200.0,
        "min": 100.0,
        "max": 300.0,
        "n": 3,
    }
    runs = [
        {
            "ttft_ms": 100.0,
            "first_content_ms": 150.0,
            "total_ms": 200.0,
            "error": None,
            "fallback": None,
        },
        {
            "ttft_ms": 300.0,
            "first_content_ms": None,
            "total_ms": 400.0,
            "error": "falhou",
            "fallback": {"status": 400},
        },
    ]
    grp = tb.summarize_group(runs)
    assert grp["ttft_ms"]["n"] == 2 and grp["ttft_ms"]["mean"] == 200.0
    assert grp["first_content_ms"]["n"] == 1
    assert grp["errors"] == 1 and grp["fallbacks"] == 1


def test_build_report_groups_text_and_payload():
    tb = _bench()
    runs = [
        {
            "kind": "text",
            "model": "m1",
            "variant": "default",
            "reasoning_effort": None,
            "ttft_ms": 100,
            "first_content_ms": 120,
            "total_ms": 200,
            "error": None,
            "fallback": None,
            "payload": {"request_bytes": 100},
        },
        {
            "kind": "payload",
            "model": "m1",
            "variant": "short",
            "reasoning_effort": "low",
            "ttft_ms": 110,
            "first_content_ms": None,
            "total_ms": 210,
            "error": None,
            "fallback": None,
            "payload": {"prompt_chars": 34, "image_bytes": None, "request_bytes": 150},
        },
    ]
    rep = tb.build_report(runs, date="2026-12-22", base_url="https://x/v1")
    assert rep["date"] == "2026-12-22" and rep["base_url"] == "https://x/v1"
    assert set(rep["summary"]) == {"m1__default"}
    assert rep["summary"]["m1__default"]["ttft_ms"]["p50"] == 100.0
    assert set(rep["payload_sensitivity"]) == {"m1__short"}
    ps = rep["payload_sensitivity"]["m1__short"]
    assert ps["payload"] == "short" and ps["prompt_chars"] == 34 and ps["request_bytes"] == 150
    assert ps["ttft_ms"]["p50"] == 110.0 and ps["reasoning_effort"] == "low"


def test_messages_and_request_body():
    tb = _bench()
    msgs = tb.build_text_messages("oi")
    assert msgs == [{"role": "user", "content": "oi"}]
    vision = tb.build_vision_messages("olhe", "data:image/jpeg;base64,AAA")
    assert vision[0]["role"] == "user"
    parts = vision[0]["content"]
    assert parts[0] == {"type": "text", "text": "olhe"}
    assert parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")

    body = tb.build_request_body("m", msgs, reasoning_effort=None)
    assert body["model"] == "m" and body["stream"] is True and body["max_tokens"] == 8
    assert body["messages"] == msgs
    assert "reasoning_effort" not in body and "temperature" not in body
    low = tb.build_request_body("m", msgs, reasoning_effort="low")
    assert low["reasoning_effort"] == "low"


def test_long_prompt_is_deterministic_and_4000_chars():
    tb = _bench()
    p1 = tb.build_long_prompt()
    p2 = tb.build_long_prompt(4000)
    assert p1 == p2 and len(p1) == 4000
    assert p1.endswith(tb.SHORT_PROMPT)
    assert tb.build_long_prompt(20) == tb.SHORT_PROMPT[:20]


def test_render_test_jpeg_and_data_url():
    tb = _bench()
    small = tb.render_test_jpeg(960, 540, quality=85)
    default = tb.render_test_jpeg(1280, 720, quality=72)
    assert small[:3] == b"\xff\xd8\xff" and default[:3] == b"\xff\xd8\xff"
    assert small == tb.render_test_jpeg(960, 540, quality=85)
    assert len(default) >= len(small) and len(small) > 5000
    with Image.open(io.BytesIO(small)) as im:
        assert im.size == (960, 540) and im.format == "JPEG"
    with Image.open(io.BytesIO(default)) as im:
        assert im.size == (1280, 720)
    url = tb.jpeg_data_url(small)
    assert url.startswith("data:image/jpeg;base64,")
    assert base64.b64decode(url.split(",", 1)[1]) == small


def test_build_payload_cases():
    tb = _bench()
    cases = tb.build_payload_cases()
    assert [c["variant"] for c in cases] == ["short", "long", "vision-small", "vision-default"]
    by_name = {c["variant"]: c for c in cases}
    assert by_name["short"]["meta"]["prompt_chars"] == len(tb.SHORT_PROMPT)
    assert by_name["long"]["meta"]["prompt_chars"] == 4000
    assert by_name["short"]["messages"][0]["content"] == tb.SHORT_PROMPT
    vis_small = by_name["vision-small"]["messages"][0]["content"]
    vis_default = by_name["vision-default"]["messages"][0]["content"]
    assert vis_small[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert by_name["vision-small"]["meta"]["image_bytes"] < by_name["vision-default"]["meta"]["image_bytes"]
    assert by_name["vision-default"]["meta"]["image_width"] == 1280
    assert vis_default[0] == {"type": "text", "text": tb.SHORT_PROMPT}


def test_parse_sse_json_and_done():
    tb = _bench()
    assert tb.parse_sse_json("") is None
    assert tb.parse_sse_json(": keep-alive") is None
    assert tb.parse_sse_json("data: [DONE]") is None
    assert tb.parse_sse_json("data: {nao json") is None
    assert tb.parse_sse_json("data: [1, 2]") is None
    assert tb.parse_sse_json('data: {"choices": []}') == {"choices": []}
    assert tb.parse_sse_json('{"choices": []}') == {"choices": []}
    assert tb.parse_sse_json("data:{'not': json}") is None
    assert tb.sse_is_done("data: [DONE]") is True
    assert tb.sse_is_done("data: [DONE] ") is True
    assert tb.sse_is_done('data: {"choices": []}') is False


def test_extract_delta_variants():
    tb = _bench()
    role = tb.extract_delta({"choices": [{"delta": {"role": "assistant"}}]})
    assert role["content"] == "" and role["reasoning"] == "" and role["tool_calls"] is False
    assert role["error"] == ""
    content = tb.extract_delta(
        {
            "choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 1},
        }
    )
    assert content["content"] == "ok" and content["finish_reason"] == "stop"
    assert content["usage"]["completion_tokens"] == 1
    parts = tb.extract_delta(
        {"choices": [{"delta": {"content": [{"type": "text", "text": "o"}, {"text": "k"}]}}]}
    )
    assert parts["content"] == "ok"
    rc = tb.extract_delta({"choices": [{"delta": {"reasoning_content": "penso"}}]})
    assert rc["reasoning"] == "penso" and rc["content"] == ""
    r = tb.extract_delta({"choices": [{"delta": {"reasoning": "hm"}}]})
    assert r["reasoning"] == "hm"
    tc = tb.extract_delta({"choices": [{"delta": {"tool_calls": [{"index": 0}]}}]})
    assert tc["tool_calls"] is True
    assert tb.extract_delta({"error": {"message": "sem cota", "type": "quota"}})["error"] == "sem cota"
    assert tb.extract_delta({"error": "falhou"})["error"] == "falhou"


def test_stream_meter_ttft_reasoning_then_content():
    tb = _bench()
    meter = tb.StreamMeter(t0=10.0)
    assert meter.feed({"choices": [{"delta": {"role": "assistant"}}]}, now=10.05) == ""
    assert meter.ttft_ms is None and meter.first_content_ms is None
    meter.feed({"choices": [{"delta": {"reasoning_content": "pensando"}}]}, now=10.20)
    assert meter.ttft_ms == pytest.approx(200.0) and meter.first_delta_kind == "reasoning"
    assert meter.first_content_ms is None
    meter.feed({"choices": [{"delta": {"content": "o"}}]}, now=10.30)
    assert meter.ttft_ms == pytest.approx(200.0)
    assert meter.first_content_ms == pytest.approx(300.0)
    meter.feed({"choices": [{"delta": {"content": "k"}, "finish_reason": "stop"}]}, now=10.40)
    assert meter.first_content_ms == pytest.approx(300.0)
    assert meter.finish_reason == "stop" and meter.total_ms(10.50) == pytest.approx(500.0)


def test_stream_meter_tool_calls_and_content_first():
    tb = _bench()
    meter = tb.StreamMeter(t0=0.0)
    meter.feed(
        {"choices": [{"delta": {"tool_calls": [{"id": "t", "function": {"name": "x"}}]}}]},
        now=0.25,
    )
    assert meter.ttft_ms == pytest.approx(250.0)
    assert meter.first_delta_kind == "tool_calls" and meter.first_content_ms is None
    meter2 = tb.StreamMeter(t0=0.0)
    meter2.feed({"choices": [{"delta": {"content": "ok"}}]}, now=0.1)
    assert meter2.ttft_ms == pytest.approx(100.0)
    assert meter2.first_delta_kind == "content" and meter2.first_content_ms == pytest.approx(100.0)


def test_scrub_redacts_key_and_tokens():
    tb = _bench()
    key = "ocgo_super_secret_123456"
    msg = tb.scrub(f"falha Authorization: Bearer {key} / sk-abcdef1234567890 / ok", key)
    assert key not in msg
    assert "sk-abcdef1234567890" not in msg
    assert "Bearer [REDACTED]" in msg
    assert msg.endswith("/ ok")


def test_plan_text_variants_and_payload_effort():
    tb = _bench()
    assert tb.plan_text_variants("deepseek-v4.1-flash", {"extra": {"efforts": ["low", "high"]}}) == [
        ("default", None),
        ("low", "low"),
    ]
    assert tb.plan_text_variants("deepseek-v4.1-flash", {"extra": {"efforts": ["high"]}}) == [
        ("default", None)
    ]
    assert tb.plan_text_variants("hy4-flash", {"extra": {"efforts": ["none", "high"]}}) == [
        ("default", None)
    ]
    assert tb.plan_text_variants("qwen3.8-flash", None) == [("default", None), ("low", "low")]
    assert tb.plan_text_variants("hy4-flash", None) == [("default", None)]
    assert tb.payload_effort("deepseek-v4.1-flash", {"extra": {"efforts": ["low"]}}) == "low"
    assert tb.payload_effort("deepseek-v4.1-flash", {"extra": {"efforts": []}}) is None
    assert tb.payload_effort("hy4-flash", {"extra": {"efforts": ["low"]}}) is None


def test_load_model_meta_reads_cache(tmp_path):
    tb = _bench()
    path = tmp_path / "models.json"
    path.write_text(
        '{"providers": {"opencode-go": {"models": ['
        '{"id": "m1", "extra": {"efforts": ["low"]}}, {"id": "m2"}]}}}',
        encoding="utf-8",
    )
    meta = tb.load_model_meta(path)
    assert set(meta) == {"m1", "m2"}
    assert meta["m1"]["extra"]["efforts"] == ["low"]
    assert tb.load_model_meta(tmp_path / "missing.json") == {}
    path.write_text("nao json", encoding="utf-8")
    assert tb.load_model_meta(path) == {}


def test_run_trial_falls_back_on_rejected_effort():
    tb = _bench()
    calls = []

    def fake_measure(*, base_url, api_key, body):
        calls.append(body)
        if "reasoning_effort" in body:
            raise tb.HTTPStatusError(400, '{"error": "reasoning_effort nao suportado"}')
        return {
            "ttft_ms": 123.4,
            "first_content_ms": 200.0,
            "total_ms": 250.0,
            "first_delta_kind": "content",
            "finish_reason": "stop",
            "prompt_tokens": 5,
            "completion_tokens": 2,
        }

    rec = tb.run_trial(
        api_key="k",
        base_url="https://x/v1",
        kind="text",
        model="m",
        variant="low",
        trial=0,
        messages=tb.build_text_messages("oi"),
        reasoning_effort="low",
        measure=fake_measure,
    )
    assert len(calls) == 2 and calls[0]["reasoning_effort"] == "low"
    assert "reasoning_effort" not in calls[1]
    assert rec["ok"] is True and rec["ttft_ms"] == 123.4
    assert rec["reasoning_effort"] == "low"
    assert rec["fallback"]["status"] == 400 and rec["fallback"]["reasoning_effort"] == "low"
    assert rec["payload"]["request_bytes"] > 0


def test_run_trial_records_errors_and_empty_stream():
    tb = _bench()

    def fake_401(*, base_url, api_key, body):
        raise tb.HTTPStatusError(401, "negado Bearer sekret")

    rec = tb.run_trial(
        api_key="sekret",
        base_url="https://x/v1",
        kind="text",
        model="m",
        variant="default",
        trial=0,
        messages=tb.build_text_messages("oi"),
        reasoning_effort=None,
        measure=fake_401,
    )
    assert rec["ok"] is False and "HTTP 401" in rec["error"] and "sekret" not in rec["error"]

    def fake_empty(*, base_url, api_key, body):
        return {
            "ttft_ms": None,
            "first_content_ms": None,
            "total_ms": 50.0,
            "first_delta_kind": None,
            "finish_reason": None,
            "prompt_tokens": None,
            "completion_tokens": None,
        }

    rec2 = tb.run_trial(
        api_key="k",
        base_url="https://x/v1",
        kind="text",
        model="m",
        variant="default",
        trial=0,
        messages=tb.build_text_messages("oi"),
        reasoning_effort=None,
        measure=fake_empty,
    )
    assert rec2["ok"] is False and rec2["error"] and rec2["total_ms"] == 50.0
