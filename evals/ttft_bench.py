#!/usr/bin/env python
"""TTFT Bench — mede o Time-To-First-Token real dos modelos do OpenCode Go.

Para cada modelo (e variante de reasoning_effort, quando suportada) envia pedidos
streaming minimos (`max_tokens=8`) e mede, a partir de logo antes do envio:

- `ttft_ms`: primeiro delta nao vazio de content, reasoning/reasoning_content ou tool_calls;
- `first_content_ms`: primeiro delta de content visivel;
- `total_ms`: fim do stream.

Tambem mede sensibilidade a payload em `deepseek-v4.1-flash` e `deepseek-v4.1-flash-fast`:
prompt curto (~34 chars), prompt longo (4000 chars), imagem 960x540 e imagem 1280x720 q72.

Uso:
  python evals/ttft_bench.py [--runs 3] [--out docs/benchmarks/2026-12-22-ttft-models.json] \
      [--models id1,id2] [--skip-payload]
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import math
import os
import re
import sys
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date as date_cls
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_BASE_URL = "https://opencode.ai/inference/go/openai/v1"
DEFAULT_OUT = "docs/benchmarks/2026-12-22-ttft-models.json"
DEFAULT_RUNS = 3

SHORT_PROMPT = "Responda apenas com a palavra: ok"
LONG_PROMPT_CHARS = 4000
LONG_PROMPT_TAIL = "\n\nResponda apenas com a palavra: ok"
LONG_FILLER = "Bloco de contexto de teste, sem ação: leia apenas e aguarde a pergunta final. "
TEST_IMAGE_TEXT = "RELEX TEST 123"
MAX_TOKENS = 8

CONNECT_TIMEOUT_S = 10.0
READ_TIMEOUT_S = 30.0
WRITE_TIMEOUT_S = 10.0
POOL_TIMEOUT_S = 10.0
TOTAL_DEADLINE_S = 45.0

DEFAULT_MODELS = [
    "deepseek-v4.1-flash",
    "deepseek-v4.1-flash-fast",
    "glm-5.3-flash",
    "qwen3.8-flash",
    "minimax-m3.1-flash",
    "hy4-flash",
    "gpt-6-luna",
    "mimo-v2.6-flash",
    "claude-haiku-5-5",
]
# Modelos medidos com default e reasoning_effort="low" (quando o catalogo lista "low").
LOW_VARIANT_MODELS = [
    "deepseek-v4.1-flash",
    "deepseek-v4.1-flash-fast",
    "glm-5.3-flash",
    "qwen3.8-flash",
    "minimax-m3.1-flash",
]
PAYLOAD_MODELS = ["deepseek-v4.1-flash", "deepseek-v4.1-flash-fast"]


# ---------------------------------------------------------------------------
# Prompts, imagens e payloads
# ---------------------------------------------------------------------------


def build_long_prompt(target_chars: int = LONG_PROMPT_CHARS) -> str:
    """Prompt de contexto longo e deterministico, terminando com o pedido curto."""
    if target_chars <= len(LONG_PROMPT_TAIL):
        return SHORT_PROMPT[:target_chars]
    prefix_len = target_chars - len(LONG_PROMPT_TAIL)
    filler = (LONG_FILLER * (prefix_len // len(LONG_FILLER) + 1))[:prefix_len]
    return filler + LONG_PROMPT_TAIL


def build_text_messages(prompt: str) -> list[dict[str, Any]]:
    return [{"role": "user", "content": prompt}]


def build_vision_messages(text: str, data_url: str) -> list[dict[str, Any]]:
    return [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        }
    ]


def _load_font(size: int) -> Any:
    for name in ("arialbd.ttf", "DejaVuSans-Bold.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def render_test_jpeg(
    width: int,
    height: int,
    *,
    quality: int = 85,
    text: str = TEST_IMAGE_TEXT,
) -> bytes:
    """Screenshot sintetico limpo: fundo branco + texto escuro grande e centralizado."""
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    size = max(12, int(height * 0.28))
    while True:
        font = _load_font(size)
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        text_w, text_h = right - left, bottom - top
        if text_w <= width * 0.86 or size <= 12:
            break
        size -= 4
    x = (width - text_w) // 2 - left
    y = (height - text_h) // 2 - top
    draw.text((x, y), text, fill=(20, 20, 20), font=font)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def jpeg_data_url(jpeg: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")


def build_payload_cases() -> list[dict[str, Any]]:
    small = render_test_jpeg(960, 540, quality=85)
    default = render_test_jpeg(1280, 720, quality=72)
    long_prompt = build_long_prompt(LONG_PROMPT_CHARS)
    return [
        {
            "variant": "short",
            "messages": build_text_messages(SHORT_PROMPT),
            "meta": {"prompt_chars": len(SHORT_PROMPT), "image_bytes": None},
        },
        {
            "variant": "long",
            "messages": build_text_messages(long_prompt),
            "meta": {"prompt_chars": len(long_prompt), "image_bytes": None},
        },
        {
            "variant": "vision-small",
            "messages": build_vision_messages(SHORT_PROMPT, jpeg_data_url(small)),
            "meta": {
                "prompt_chars": len(SHORT_PROMPT),
                "image_bytes": len(small),
                "image_width": 960,
                "image_height": 540,
                "image_quality": 85,
            },
        },
        {
            "variant": "vision-default",
            "messages": build_vision_messages(SHORT_PROMPT, jpeg_data_url(default)),
            "meta": {
                "prompt_chars": len(SHORT_PROMPT),
                "image_bytes": len(default),
                "image_width": 1280,
                "image_height": 720,
                "image_quality": 72,
            },
        },
    ]


def build_request_body(
    model: str,
    messages: list[dict[str, Any]],
    *,
    reasoning_effort: str | None = None,
    max_tokens: int = MAX_TOKENS,
    stream: bool = True,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": int(max_tokens),
        "stream": stream,
    }
    if reasoning_effort:
        body["reasoning_effort"] = str(reasoning_effort)
    return body


# ---------------------------------------------------------------------------
# HTTP / SSE
# ---------------------------------------------------------------------------


class BenchError(Exception):
    pass


class HTTPStatusError(BenchError):
    def __init__(self, status: int, body: str):
        self.status = status
        self.body = body
        super().__init__(f"HTTP {status}: {body[:300]}")


class StreamError(BenchError):
    pass


_BEARER_RE = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+")
_TOKEN_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}")


def scrub(text: str, api_key: str | None = None) -> str:
    """Remove chave de API e tokens de qualquer texto que va para log/JSON."""
    out = str(text)
    if api_key:
        out = out.replace(api_key, "[REDACTED]")
    out = _BEARER_RE.sub(r"\1[REDACTED]", out)
    out = _TOKEN_RE.sub("[REDACTED]", out)
    return out


def parse_sse_json(line: str) -> dict[str, Any] | None:
    text = line.strip()
    if not text or text.startswith(":"):
        return None
    if text.startswith("data:"):
        text = text[5:].strip()
    if not text or text == "[DONE]":
        return None
    try:
        obj = json.loads(text)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def sse_is_done(line: str) -> bool:
    text = line.strip()
    if text.startswith("data:"):
        text = text[5:].strip()
    return text == "[DONE]"


def _text_of(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if isinstance(item.get("text"), str):
                    parts.append(item["text"])
                elif isinstance(item.get("content"), str):
                    parts.append(item["content"])
        return "".join(parts)
    return ""


def extract_delta(obj: dict[str, Any]) -> dict[str, Any]:
    """Extrai do chunk SSE os campos que contam para TTFT/conteudo/fim."""
    out: dict[str, Any] = {
        "content": "",
        "reasoning": "",
        "tool_calls": False,
        "error": "",
        "finish_reason": None,
        "usage": None,
    }
    err = obj.get("error")
    if err:
        if isinstance(err, dict):
            out["error"] = str(err.get("message") or err.get("type") or json.dumps(err, ensure_ascii=False))
        else:
            out["error"] = str(err)
    usage = obj.get("usage")
    if isinstance(usage, dict):
        out["usage"] = usage
    choices = obj.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        choice = choices[0]
        delta = choice.get("delta")
        if not isinstance(delta, dict):
            msg = choice.get("message")
            delta = msg if isinstance(msg, dict) else {}
        out["content"] = _text_of(delta.get("content"))
        reasoning = delta.get("reasoning_content")
        if not reasoning:
            reasoning = delta.get("reasoning")
        out["reasoning"] = _text_of(reasoning)
        out["tool_calls"] = bool(delta.get("tool_calls"))
        if choice.get("finish_reason") is not None:
            out["finish_reason"] = choice.get("finish_reason")
    return out


@dataclass
class StreamMeter:
    """Acumula tempos de um stream SSE a partir de chunks ja parseados."""

    t0: float
    ttft_ms: float | None = None
    first_content_ms: float | None = None
    first_delta_kind: str | None = None
    finish_reason: str | None = None
    usage: dict[str, Any] | None = None

    def feed(self, obj: dict[str, Any], now: float) -> str:
        delta = extract_delta(obj)
        elapsed_ms = (now - self.t0) * 1000.0
        if self.ttft_ms is None:
            kind = None
            if delta["content"]:
                kind = "content"
            elif delta["reasoning"]:
                kind = "reasoning"
            elif delta["tool_calls"]:
                kind = "tool_calls"
            if kind:
                self.ttft_ms = elapsed_ms
                self.first_delta_kind = kind
        if self.first_content_ms is None and delta["content"]:
            self.first_content_ms = elapsed_ms
        if delta["finish_reason"] is not None:
            self.finish_reason = delta["finish_reason"]
        if delta["usage"] is not None:
            self.usage = delta["usage"]
        return delta["error"]

    def total_ms(self, now: float) -> float:
        return (now - self.t0) * 1000.0


def measure_request(
    *,
    base_url: str,
    api_key: str,
    body: dict[str, Any],
    deadline_s: float = TOTAL_DEADLINE_S,
) -> dict[str, Any]:
    """Executa um POST streaming e devolve os tempos medidos (ou levanta erro)."""
    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
        "User-Agent": "bemtevi-ttft-bench",
        "x-opencode-session": "ses_bench_" + uuid.uuid4().hex[:16],
    }
    timeout = httpx.Timeout(
        connect=CONNECT_TIMEOUT_S,
        read=READ_TIMEOUT_S,
        write=WRITE_TIMEOUT_S,
        pool=POOL_TIMEOUT_S,
    )
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        t0 = time.perf_counter()
        with client.stream("POST", url, headers=headers, json=body) as resp:
            if resp.status_code >= 400:
                raw = resp.read().decode("utf-8", "replace")
                raise HTTPStatusError(resp.status_code, scrub(raw[:600], api_key))
            meter = StreamMeter(t0)
            for line in resp.iter_lines():
                if sse_is_done(line):
                    break
                obj = parse_sse_json(line)
                if obj is None:
                    continue
                now = time.perf_counter()
                err = meter.feed(obj, now)
                if err:
                    raise StreamError("erro no stream: " + scrub(err[:400], api_key))
                if now - t0 > deadline_s:
                    raise StreamError(f"tempo total excedeu {deadline_s:.0f}s durante o stream")
            now = time.perf_counter()
            usage = meter.usage or {}
            return {
                "ttft_ms": None if meter.ttft_ms is None else round(meter.ttft_ms, 2),
                "first_content_ms": None
                if meter.first_content_ms is None
                else round(meter.first_content_ms, 2),
                "total_ms": round(meter.total_ms(now), 2),
                "first_delta_kind": meter.first_delta_kind,
                "finish_reason": meter.finish_reason,
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
            }


# ---------------------------------------------------------------------------
# Trials, planejamento e relatorio
# ---------------------------------------------------------------------------


def _base_run(
    kind: str,
    model: str,
    variant: str,
    trial: int,
    reasoning_effort: str | None,
    payload_meta: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "model": model,
        "variant": variant,
        "reasoning_effort": reasoning_effort,
        "trial": trial,
        "ok": False,
        "error": None,
        "fallback": None,
        "ttft_ms": None,
        "first_content_ms": None,
        "total_ms": None,
        "first_delta_kind": None,
        "finish_reason": None,
        "prompt_tokens": None,
        "completion_tokens": None,
        "payload": dict(payload_meta) if payload_meta else {},
    }


def run_trial(
    *,
    api_key: str,
    base_url: str,
    kind: str,
    model: str,
    variant: str,
    trial: int,
    messages: list[dict[str, Any]],
    reasoning_effort: str | None,
    payload_meta: dict[str, Any] | None = None,
    measure=measure_request,
) -> dict[str, Any]:
    """Roda uma tentativa; se reasoning_effort for rejeitado com 400, repete sem ele."""
    rec = _base_run(kind, model, variant, trial, reasoning_effort, payload_meta)
    body = build_request_body(model, messages, reasoning_effort=reasoning_effort)
    request_json = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    rec["payload"]["request_bytes"] = len(request_json.encode("utf-8"))
    fallback_info: dict[str, Any] | None = None
    try:
        try:
            res = measure(base_url=base_url, api_key=api_key, body=body)
        except HTTPStatusError as exc:
            if reasoning_effort and exc.status in (400, 422):
                fallback_info = {
                    "reasoning_effort": reasoning_effort,
                    "status": exc.status,
                    "detail": scrub(exc.body, api_key)[:240],
                }
                body = build_request_body(model, messages, reasoning_effort=None)
                res = measure(base_url=base_url, api_key=api_key, body=body)
            else:
                raise
        rec.update(res)
        rec["fallback"] = fallback_info
        if res.get("ttft_ms") is None:
            rec["error"] = "stream sem deltas (TTFT nao observado)"
        else:
            rec["ok"] = True
        return rec
    except HTTPStatusError as exc:
        rec["fallback"] = fallback_info
        rec["error"] = scrub(f"HTTP {exc.status}: {exc.body}", api_key)[:400]
    except (BenchError, httpx.HTTPError) as exc:
        rec["fallback"] = fallback_info
        rec["error"] = scrub(f"{type(exc).__name__}: {exc}", api_key)[:400]
    except Exception as exc:  # um modelo problematico nao pode derrubar a bateria inteira
        rec["fallback"] = fallback_info
        rec["error"] = scrub(f"{type(exc).__name__}: {exc}", api_key)[:400]
    return rec


def default_models_cache() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    return base / "bemtevi" / "cache" / "models.json"


def load_model_meta(path: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    providers = data.get("providers")
    entry = providers.get("opencode-go") if isinstance(providers, dict) else None
    models = entry.get("models") if isinstance(entry, dict) else None
    out: dict[str, dict[str, Any]] = {}
    if isinstance(models, list):
        for model in models:
            if isinstance(model, dict) and model.get("id"):
                out[str(model["id"])] = model
    return out


def model_efforts(meta: dict[str, Any] | None) -> list[str] | None:
    """Lista de efforts do cache; None quando o modelo nem existe no cache."""
    if not meta:
        return None
    extra = meta.get("extra")
    if not isinstance(extra, dict):
        return []
    efforts = extra.get("efforts")
    if not isinstance(efforts, list):
        return []
    return [str(e) for e in efforts]


def plan_text_variants(model: str, meta: dict[str, Any] | None) -> list[tuple[str, str | None]]:
    variants: list[tuple[str, str | None]] = [("default", None)]
    if model in LOW_VARIANT_MODELS:
        efforts = model_efforts(meta)
        if efforts is None or "low" in efforts:
            variants.append(("low", "low"))
    return variants


def payload_effort(model: str, meta: dict[str, Any] | None) -> str | None:
    if model not in PAYLOAD_MODELS:
        return None
    efforts = model_efforts(meta)
    if efforts is None or "low" in efforts:
        return "low"
    return None


def percentile(values: Iterable[float | None], p: float) -> float | None:
    vals = sorted(float(v) for v in values if v is not None)
    if not vals:
        return None
    if len(vals) == 1:
        return vals[0]
    k = (len(vals) - 1) * (p / 100.0)
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return vals[lo]
    return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)


def ms_stats(values: Iterable[float | None]) -> dict[str, float | int | None]:
    vals = [float(v) for v in values if v is not None]
    if not vals:
        return {"p50": None, "mean": None, "min": None, "max": None, "n": 0}
    p50 = percentile(vals, 50)
    return {
        "p50": None if p50 is None else round(p50, 2),
        "mean": round(sum(vals) / len(vals), 2),
        "min": round(min(vals), 2),
        "max": round(max(vals), 2),
        "n": len(vals),
    }


def summarize_group(runs: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "ttft_ms": ms_stats([r.get("ttft_ms") for r in runs]),
        "first_content_ms": ms_stats([r.get("first_content_ms") for r in runs]),
        "total_ms": ms_stats([r.get("total_ms") for r in runs]),
        "errors": sum(1 for r in runs if r.get("error")),
        "fallbacks": sum(1 for r in runs if r.get("fallback")),
    }


def build_report(runs: list[dict[str, Any]], *, date: str, base_url: str) -> dict[str, Any]:
    text_groups: dict[str, list[dict[str, Any]]] = {}
    payload_groups: dict[str, list[dict[str, Any]]] = {}
    for run in runs:
        key = f"{run['model']}__{run['variant']}"
        groups = payload_groups if run.get("kind") == "payload" else text_groups
        groups.setdefault(key, []).append(run)
    summary = {key: summarize_group(group) for key, group in text_groups.items()}
    payload_sensitivity: dict[str, Any] = {}
    for key, group in payload_groups.items():
        entry = summarize_group(group)
        entry["model"] = group[0]["model"]
        entry["payload"] = group[0]["variant"]
        entry["reasoning_effort"] = group[0].get("reasoning_effort")
        payload_meta = group[0].get("payload") or {}
        entry.update(payload_meta)
        payload_sensitivity[key] = entry
    return {
        "date": date,
        "base_url": base_url,
        "runs": runs,
        "summary": summary,
        "payload_sensitivity": payload_sensitivity,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _fmt_ms(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}"


def format_summary_table(summary: dict[str, Any]) -> str:
    lines = [f"{'modelo':26} {'variante':13} {'TTFT p50':>9} {'TTFT mean':>10} {'n':>2} {'err':>3}"]
    for key, entry in summary.items():
        model, _, variant = key.partition("__")
        ttft = entry["ttft_ms"]
        lines.append(
            f"{model:26} {variant:13} {_fmt_ms(ttft['p50']):>9} {_fmt_ms(ttft['mean']):>10} "
            f"{ttft['n']:>2} {entry['errors']:>3}"
        )
    return "\n".join(lines)


def format_payload_table(payload: dict[str, Any]) -> str:
    lines = [
        f"{'modelo':26} {'payload':14} {'bytes':>7} {'TTFT p50':>9} {'TTFT mean':>10} {'n':>2} {'err':>3}"
    ]
    for entry in payload.values():
        ttft = entry["ttft_ms"]
        req_bytes = entry.get("request_bytes")
        bytes_txt = "-" if req_bytes is None else str(req_bytes)
        lines.append(
            f"{entry['model']:26} {entry['payload']:14} {bytes_txt:>7} {_fmt_ms(ttft['p50']):>9} "
            f"{_fmt_ms(ttft['mean']):>10} {ttft['n']:>2} {entry['errors']:>3}"
        )
    return "\n".join(lines)


def format_progress(run: dict[str, Any]) -> str:
    prefix = f"{run['kind']}/{run['model']}/{run['variant']} #{run['trial'] + 1}"
    if run.get("error"):
        return f"{prefix}: ERRO {str(run['error'])[:160]}"
    note = " (fallback sem reasoning_effort)" if run.get("fallback") else ""
    return (
        f"{prefix}: ttft={_fmt_ms(run.get('ttft_ms'))}ms "
        f"first_content={_fmt_ms(run.get('first_content_ms'))}ms "
        f"total={_fmt_ms(run.get('total_ms'))}ms{note}"
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Mede TTFT real dos modelos do OpenCode Go (streaming, texto e visao)."
    )
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS, help="tentativas por modelo/variante")
    parser.add_argument("--out", default=DEFAULT_OUT, help="arquivo JSON de saida")
    parser.add_argument(
        "--models",
        default="",
        help="lista de modelos separada por virgula (default: todos os candidatos)",
    )
    parser.add_argument("--skip-payload", action="store_true", help="pula a sensibilidade a payload")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="URL base OpenAI-compatible")
    parser.add_argument("--models-cache", default="", help="caminho do models.json em cache")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    runs_per = max(1, int(args.runs))
    api_key = os.environ.get("OPENCODE_API_KEY", "").strip()
    if not api_key:
        print("ERRO: defina OPENCODE_API_KEY no ambiente.", file=sys.stderr)
        return 2
    base_url = str(args.base_url).rstrip("/")
    cache_path = Path(args.models_cache) if args.models_cache else default_models_cache()
    meta_by_id = load_model_meta(cache_path)
    if args.models.strip():
        models = [m.strip() for m in args.models.split(",") if m.strip()]
    else:
        models = list(DEFAULT_MODELS)
    payload_models = [m for m in PAYLOAD_MODELS if m in models] if not args.skip_payload else []
    payload_cases = build_payload_cases() if payload_models else []

    text_plan = [(model, variant, effort) for model in models
                 for variant, effort in plan_text_variants(model, meta_by_id.get(model))]
    total_requests = len(text_plan) * runs_per + len(payload_models) * len(payload_cases) * runs_per
    found = sum(1 for m in models if m in meta_by_id)
    print(
        f"TTFT bench: {len(models)} modelos ({found} no cache), {len(text_plan)} combinacoes de texto, "
        f"{len(payload_models)} modelos de payload, {runs_per} runs, {total_requests} pedidos"
    )

    runs_out: list[dict[str, Any]] = []
    counter = 0

    def do_trial(**kwargs: Any) -> None:
        nonlocal counter
        counter += 1
        rec = run_trial(api_key=api_key, base_url=base_url, **kwargs)
        runs_out.append(rec)
        print(f"[{counter:02d}/{total_requests:02d}] {format_progress(rec)}", flush=True)

    short_messages = build_text_messages(SHORT_PROMPT)
    for model, variant, effort in text_plan:
        for trial in range(runs_per):
            do_trial(
                kind="text",
                model=model,
                variant=variant,
                trial=trial,
                messages=short_messages,
                reasoning_effort=effort,
            )

    for model in payload_models:
        effort = payload_effort(model, meta_by_id.get(model))
        for case in payload_cases:
            for trial in range(runs_per):
                do_trial(
                    kind="payload",
                    model=model,
                    variant=case["variant"],
                    trial=trial,
                    messages=case["messages"],
                    reasoning_effort=effort,
                    payload_meta=case["meta"],
                )

    report = build_report(runs_out, date=date_cls.today().isoformat(), base_url=base_url)
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if api_key and api_key in text:  # defesa extra: a chave nunca vai para o artefato
        text = text.replace(api_key, "[REDACTED]")
    out_path.write_text(text, encoding="utf-8")

    print()
    print(format_summary_table(report["summary"]))
    if report["payload_sensitivity"]:
        print()
        print("Sensibilidade a payload (TTFT em ms):")
        print(format_payload_table(report["payload_sensitivity"]))
    print()
    print(f"JSON: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
