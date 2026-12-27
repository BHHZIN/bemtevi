#!/usr/bin/env python
"""Hermes CU Bench v2 — local mirror of the computer-use tasks Hermes Agent published in PR #173479.

Hermes Agent (NousResearch/hermes-agent PR #173479, merged 2026-12-20) measured ordinary-chat
desktop tasks with GPT-6.3 Astra Low on private 1280x900 Linux X11 desktops, one trial per task
and build: a returns/ticket queue, a browser -> editor handoff, a spreadsheet, and a freehand
cat drawing in Excalidraw (6-minute limit). It reported submission-to-completion time, estimated
API-equivalent cost and model calls (e.g. office total 191.3s / $1.218 standard -> 159.4s /
$0.989 updated; cat 337.3s / $1.383 -> 132.1s / $0.785, 18 model calls).

Those fixtures are private and the model is not available here, so this bench replicates the
same *task shapes* on a deterministic local HTML app (served on 127.0.0.1, opened in a real
browser --app window on the secondary monitor when present) and drives the REAL OpenCode engine
+ bemtevi MCP plugin (same isolated profile as evals/reflex_bench.py). Grading is automatic:
the local server holds the end state (routing table, editor fields, spreadsheet cells, canvas
strokes + rubric). Numbers are NOT apples-to-apples with Hermes: different model, harness,
OS, fixtures and app stack.

Benchmark version history:
  v1 (2026-12-22)  6 trivial returns rows, 5 invoices (target visible at top), 4-row sheet with
                   3 blanks, generous zone-counting cat rubric that auto-passed on stroke upload.
  v2 (2026-12-23)  harder fixtures closer to Hermes' task shapes: 10 returns rows with tier/date/
                   value exceptions in a scrollable table; 12 invoices in a scrollable table with
                   the target near the bottom and a calculated total (subtotal - discount); 8-row
                   sheet with 6 blanks, discounts, subtotal/freight/grand total; quality-aware cat
                   rubric (head outline sector coverage, pointed ears, compact symmetric eyes,
                   nose, 2 lateral whisker strokes per side, meaningful color use) + explicit
                   CONCLUIR + saved PNG canvas artifact.

Tasks (v2):
  returns        10 return requests in a scrolled table; apply tier/date/value policy exceptions
                 with the on-page policy and click SALVAR.
  browser_editor 12 invoices in a scrolled table; find INV-2087, open the editor, fill 5 fields
                 (Total = Subtotal - Desconto), click SALVAR.
  spreadsheet    8 rows (7 products + freight), 6 blank cells, discount/subtotal/freight/grand
                 total formulas; fill blanks, click SALVAR.
  draw_cat       REAL Microsoft Paint (mspaint.exe, via paint_cat_task.py): blank 1000x700 PNG
                 opened in Paint + static Tk reference beside it (no browser); agent draws with
                 mouse drags and saves with Ctrl+S; raster rubric on the saved PNG (8 criteria) +
                 PNG/screenshot artifacts; 6-minute limit by default.

Optional microbenchmark (--no-micro disables): our own in-process driver latency — three
foreground Executor clicks (#N refs) plus a fresh UIA observation ("re-read window controls"),
median of 6 samples. Clearly a driver metric, not model latency and not end-to-end.

Usage:
  uv run python evals/hermes_cu_bench.py --tasks returns,browser_editor,spreadsheet,draw_cat \\
      --trials 1 --out docs/benchmarks/2026-12-23-hermes-cu-deepseek-v4.1-flash-fast-v2.json
"""

from __future__ import annotations

import argparse
import base64
import binascii
import copy
import hashlib
import http.server
import json
import math
import os
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
EVALS_DIR = Path(__file__).resolve().parent
for _p in (str(ROOT / "src"), str(EVALS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import paint_cat_task as pct  # noqa: E402  (real MS Paint draw_cat task)
import reflex_bench as rb  # noqa: E402  (shared harness: browser window, profiles, metrics)

BENCHMARK_VERSION = "v2"
BENCHMARK_SCHEMA_VERSION = "0.2.0"

# ---------------------------------------------------------------------------
# Reference data published by Hermes Agent PR #173479 (verified 2026-12-22)
# ---------------------------------------------------------------------------

HERMES_PUBLISHED: dict[str, Any] = {
    "source": "https://github.com/NousResearch/hermes-agent/pull/173479 (merged 2026-12-20)",
    "model": "gpt-6.3-astra (low), ordinary interactive chat, 17 default toolsets",
    "method": (
        "private 1280x900 Linux X11 desktops, one trial per build and task, some runs concurrent, "
        "fresh profiles, automatic approvals, costs are API-equivalent estimates (not subscription charges), "
        "app setup excluded, timing from prompt submission to final answer"
    ),
    "office_total": {
        "standard": {"time_s": 191.3, "cost_usd": 1.218},
        "updated": {"time_s": 159.4, "cost_usd": 0.989},
        "model_calls": {"standard": 35, "updated": 37},
    },
    "per_task": {
        "returns": {
            "standard": {"time_s": 59.0, "cost_usd": 0.364},
            "updated": {"time_s": 40.4, "cost_usd": 0.288},
            "model_calls": {"standard": 11, "updated": 9},
        },
        "browser_editor": {
            "standard": {"time_s": 61.1, "cost_usd": 0.413},
            "updated": {"time_s": 61.3, "cost_usd": 0.324},
            "model_calls": {"standard": 13, "updated": 14},
        },
        "spreadsheet": {
            "standard": {"time_s": 71.2, "cost_usd": 0.441},
            "updated": {"time_s": 57.8, "cost_usd": 0.377},
            "model_calls": {"standard": 11, "updated": 14},
        },
        "draw_cat": {
            "standard": {"time_s": 337.3, "cost_usd": 1.383},
            "updated": {"time_s": 132.1, "cost_usd": 0.785},
            "model_calls": {"standard": 18, "updated": 18},
            "limit_s": 360.0,
        },
    },
    "ten_task_suite": {
        "prior_pr": {"time_s": 503.4, "cost_usd": 2.930, "model_calls": 109, "desktop_calls": 87},
        "updated": {"time_s": 453.3, "cost_usd": 2.578, "model_calls": 95, "desktop_calls": 70},
        "verified_end_states": "45/45 across experiments",
    },
    "caveats": [
        "single trial per build and task; some runs concurrent; latency varies",
        "private Linux X11 fixtures, not the final v1.0.8 and not Windows",
        "GPT-6.3 Astra Low on a subscription route; costs are API-equivalent estimates",
        "a passed end state does not mean every input succeeded (dispatch runs recovered via guards)",
    ],
    "driver_note": (
        "PR body reports backend JSON read medians (not end-to-end): GTK full 5,487 bytes / 37.7 ms, "
        "query 2,589 / 35.9 ms; Chrome full 13,493 / 1,094.9 ms, query 4,640 / 906.8 ms. "
        "The 654 ms -> 38 ms driver-latency figure from earlier notes was not found in the PR body, "
        "comments or computer-use docs on 2026-12-22 and is therefore not used as a baseline."
    ),
}

# ---------------------------------------------------------------------------
# Tasks (deterministic local app, graded by the local server)
# ---------------------------------------------------------------------------

TASKS: dict[str, dict[str, Any]] = {
    "returns": {
        "title": "Fila de devoluções",
        "goal": (
            'Na janela "Hermes CU — Fila de devoluções" aberta, classifique as 10 solicitações de '
            "devolução de acordo com a política exibida na página (hoje = 2026-12-22). Leia a "
            "política com atenção (há exceções por nível do cliente, prazo e valor) e role a "
            "tabela se necessário. Para cada linha, clique no botão de roteamento correto: "
            "Reembolso, Crédito ou Escalonar. Depois clique em SALVAR. Use apenas a interface "
            "gráfica."
        ),
    },
    "browser_editor": {
        "title": "Navegador → editor",
        "goal": (
            'Na janela "Hermes CU — Navegador → editor" aberta, encontre a fatura INV-2087 na '
            "tabela de faturas (role a lista se necessário), abra o editor e preencha os campos "
            "Número, Cliente, Total, Vencimento e Status com os dados exatos dessa fatura. "
            "Atenção: a tabela informa Subtotal e Desconto (%); calcule Total = Subtotal − "
            "Desconto (percentual sobre o subtotal). Depois clique em SALVAR. Use apenas a "
            "interface gráfica."
        ),
    },
    "spreadsheet": {
        "title": "Planilha",
        "goal": (
            'Na janela "Hermes CU — Planilha" aberta, preencha as 6 células vazias (amarelas) da '
            "planilha: Quantidade do Conjunto de canetas = 5; Preço unitário da Luminária de mesa "
            "= 19.50; Quantidade do Mousepad = 4; Desconto (%) do Caderno = 25; Preço unitário da "
            "Caneta destaque = 3.50; Desconto (%) do Suporte para monitor = 10. As fórmulas são: "
            "Total de cada linha = Quantidade × Preço unitário × (1 − Desconto/100); Subtotal = "
            "soma das linhas de produtos (exceto Frete); Frete = total da linha Frete; TOTAL "
            "GERAL = Subtotal + Frete. Os valores são recalculados ao digitar. Depois clique em "
            "SALVAR. Não altere as outras células. Use apenas a interface gráfica."
        ),
    },
    "draw_cat": {
        "title": "Desenhe um gato",
        "app": "Microsoft Paint (mspaint.exe)",
        "goal": pct.DRAW_CAT_GOAL,
    },
}

LATENCY_TITLE = "Hermes CU — Latência"

RETURNS_TODAY = "2026-12-22"
RETURNS_ROWS: list[dict[str, Any]] = [
    {"id": "1041", "cliente": "Ana Lima", "nivel": "Padrão", "item": "Chaleira elétrica",
     "motivo": "Danificado", "compra": "2026-12-10", "valor": 180.0, "expected": "refund"},
    {"id": "1042", "cliente": "Bruno Costa", "nivel": "Padrão", "item": "Fones Bluetooth",
     "motivo": "Desisti da compra", "compra": "2026-12-15", "valor": 240.0, "expected": "credit"},
    {"id": "1043", "cliente": "Carla Souza", "nivel": "Padrão", "item": "Mochila",
     "motivo": "Item errado", "compra": "2026-10-28", "valor": 320.0, "expected": "escalate"},
    {"id": "1044", "cliente": "Diego Alves", "nivel": "VIP", "item": "Mouse sem fio",
     "motivo": "Atraso na entrega", "compra": "2026-12-01", "valor": 150.0, "expected": "credit"},
    {"id": "1045", "cliente": "Elisa Rocha", "nivel": "Padrão", "item": "Luminária",
     "motivo": "Item errado", "compra": "2026-12-18", "valor": 210.0, "expected": "refund"},
    {"id": "1046", "cliente": "Felipe Nunes", "nivel": "VIP", "item": "Teclado mecânico",
     "motivo": "Danificado", "compra": "2026-11-10", "valor": 650.0, "expected": "refund"},
    {"id": "1047", "cliente": "Gabriela Reis", "nivel": "Padrão", "item": "Monitor 27\"",
     "motivo": "Danificado", "compra": "2026-12-05", "valor": 620.0, "expected": "escalate"},
    {"id": "1048", "cliente": "Hugo Martins", "nivel": "VIP", "item": "Cadeira ergonômica",
     "motivo": "Atraso na entrega", "compra": "2026-12-12", "valor": 720.0, "expected": "refund"},
    {"id": "1049", "cliente": "Isabela Prado", "nivel": "VIP", "item": "Smartwatch",
     "motivo": "Desisti da compra", "compra": "2026-11-28", "valor": 410.0, "expected": "credit"},
    {"id": "1050", "cliente": "João Batista", "nivel": "Padrão", "item": "Impressora",
     "motivo": "Danificado", "compra": "2026-11-18", "valor": 430.0, "expected": "escalate"},
]
RETURNS_EXPECTED: dict[str, str] = {r["id"]: r["expected"] for r in RETURNS_ROWS}
ROUTE_LABELS: dict[str, str] = {"refund": "Reembolso", "credit": "Crédito", "escalate": "Escalonar"}
RETURNS_POLICY_DAYS = 30
RETURNS_VIP_DAYS = 45
RETURNS_VALUE_EXCEPTION = 500.0

EDITOR_TARGET: dict[str, str] = {
    "numero": "INV-2087",
    "cliente": "Northwind Traders",
    "total": "$1,485.00",
    "vencimento": "2027-01-15",
    "status": "Overdue",
}
EDITOR_TARGET_TOTAL = 1485.00
EDITOR_FIELDS: list[tuple[str, str]] = [
    ("numero", "Número"), ("cliente", "Cliente"), ("total", "Total (Subtotal − Desconto)"),
    ("vencimento", "Vencimento"), ("status", "Status"),
]
EDITOR_INVOICES: list[dict[str, Any]] = [
    {"numero": "INV-2061", "cliente": "Acme Ltda", "subtotal": 320.00, "desconto": 0,
     "vencimento": "2026-12-30", "status": "Pending"},
    {"numero": "INV-2064", "cliente": "Contoso SA", "subtotal": 95.10, "desconto": 0,
     "vencimento": "2026-12-28", "status": "Paid"},
    {"numero": "INV-2069", "cliente": "Globex Corp", "subtotal": 2310.00, "desconto": 5,
     "vencimento": "2027-02-01", "status": "Pending"},
    {"numero": "INV-2072", "cliente": "Initech", "subtotal": 640.75, "desconto": 0,
     "vencimento": "2026-12-20", "status": "Overdue"},
    {"numero": "INV-2075", "cliente": "Umbrella Ltda", "subtotal": 880.00, "desconto": 15,
     "vencimento": "2027-01-08", "status": "Paid"},
    {"numero": "INV-2078", "cliente": "Soylent Corp", "subtotal": 410.40, "desconto": 0,
     "vencimento": "2026-12-31", "status": "Pending"},
    {"numero": "INV-2081", "cliente": "Stark Ltda", "subtotal": 1290.00, "desconto": 20,
     "vencimento": "2027-01-22", "status": "Overdue"},
    {"numero": "INV-2084", "cliente": "Wayne SA", "subtotal": 530.00, "desconto": 10,
     "vencimento": "2027-01-05", "status": "Pending"},
    {"numero": "INV-2087", "cliente": "Northwind Traders", "subtotal": 1650.00, "desconto": 10,
     "vencimento": "2027-01-15", "status": "Overdue"},
    {"numero": "INV-2090", "cliente": "Northwind Logistics", "subtotal": 1650.00, "desconto": 15,
     "vencimento": "2027-01-15", "status": "Paid"},
    {"numero": "INV-2094", "cliente": "Cyberdyne", "subtotal": 2750.00, "desconto": 0,
     "vencimento": "2027-02-10", "status": "Pending"},
    {"numero": "INV-2099", "cliente": "Massive Dynamic", "subtotal": 745.90, "desconto": 5,
     "vencimento": "2026-12-19", "status": "Overdue"},
]

SPREADSHEET_ROWS: list[dict[str, Any]] = [
    {"id": "r2", "item": "Notebook", "qty": 3.0, "price": 12.0, "discount": 0.0},
    {"id": "r3", "item": "Conjunto de canetas", "qty": None, "price": 7.5, "discount": 0.0},
    {"id": "r4", "item": "Luminária de mesa", "qty": 1.0, "price": None, "discount": 10.0},
    {"id": "r5", "item": "Mousepad", "qty": None, "price": 15.0, "discount": 0.0},
    {"id": "r6", "item": "Caderno", "qty": 2.0, "price": 9.0, "discount": None},
    {"id": "r7", "item": "Caneta destaque", "qty": 6.0, "price": None, "discount": 0.0},
    {"id": "r8", "item": "Suporte para monitor", "qty": 2.0, "price": 45.0, "discount": None},
    {"id": "r9", "item": "Frete", "qty": 1.0, "price": 24.9, "discount": 0.0},
]
SPREADSHEET_PRODUCT_ROWS: tuple[str, ...] = ("r2", "r3", "r4", "r5", "r6", "r7", "r8")
SPREADSHEET_FREIGHT_ROW = "r9"
SPREADSHEET_EDITABLE: dict[str, tuple[str, str]] = {
    "r3_qty": ("r3", "qty"),
    "r4_price": ("r4", "price"),
    "r5_qty": ("r5", "qty"),
    "r6_disc": ("r6", "discount"),
    "r7_price": ("r7", "price"),
    "r8_disc": ("r8", "discount"),
}
SPREADSHEET_EXPECTED_CELLS: dict[str, float] = {
    "r3_qty": 5.0,
    "r4_price": 19.5,
    "r5_qty": 4.0,
    "r6_disc": 25.0,
    "r7_price": 3.5,
    "r8_disc": 10.0,
}
SPREADSHEET_EXPECTED_TOTALS: dict[str, float] = {
    "r2": 36.0,
    "r3": 37.5,
    "r4": 17.55,
    "r5": 60.0,
    "r6": 13.5,
    "r7": 21.0,
    "r8": 81.0,
    "r9": 24.9,
    "subtotal": 266.55,
    "freight": 24.9,
    "grand": 291.45,
}

DRAW_CANVAS_W = 640
DRAW_CANVAS_H = 640
DRAW_BRUSH_WIDTH = 6
DRAW_CRITERIA_LABELS: dict[str, str] = {
    "strokes": "mais traços separados",
    "ink": "mais traço desenhado",
    "head": "contorno da cabeça",
    "ears": "orelhas pontudas",
    "eyes": "olhos compactos e simétricos",
    "nose": "nariz",
    "whiskers": "2 bigodes de cada lado",
    "colors": "2 cores visíveis",
}
DRAW_HEAD_ELLIPSE = (0.50, 0.55, 0.30, 0.27)  # cx, cy, rx, ry (normalized canvas coords)
DRAW_HEAD_BAND = (0.82, 1.20)  # canonical-frame elliptical radius band for outline ink
DRAW_HEAD_SECTORS = 12
DRAW_HEAD_MIN_SECTORS = 9
DRAW_HEAD_CHAIN_GAP = 0.04  # trace runs whose endpoints are this close form one outline chain
DRAW_HEAD_MAX_GAP = 2
DRAW_HEAD_MIN_TRACE = 0.85
DRAW_HEAD_SECTOR_MIN_TRACE = 0.02
DRAW_ZONES: dict[str, tuple[float, float, float, float]] = {
    "ear_left": (0.10, 0.02, 0.50, 0.42),
    "ear_right": (0.50, 0.02, 0.90, 0.42),
    "eye_left": (0.325, 0.42, 0.46, 0.565),
    "eye_right": (0.54, 0.42, 0.675, 0.565),
    "nose": (0.43, 0.545, 0.57, 0.71),
    "whisker_left": (0.04, 0.48, 0.46, 0.80),
    "whisker_right": (0.54, 0.48, 0.96, 0.80),
}
DRAW_INVISIBLE_COLORS = {"#ffffff", "#fff", "white", "branco"}
DRAW_MIN_STROKE_LENGTH = 0.004  # ignore click/short taps (normalized units)
DRAW_MIN_STROKES = 6
DRAW_MAX_STROKES = 300
DRAW_MIN_LENGTH = 1.8
DRAW_MAX_LENGTH = 30.0
DRAW_EAR_MIN_LENGTH = 0.28
DRAW_EAR_MIN_TOP_LENGTH = 0.10
DRAW_EAR_TIP_Y = 0.24
DRAW_EAR_TOP_Y = 0.27
DRAW_EAR_BASE_Y = 0.27
DRAW_EAR_MIN_SPAN = 0.07
DRAW_EAR_MAX_TIP_RATIO = 0.55
DRAW_EAR_MIN_HEIGHT = 0.10
DRAW_EAR_MIN_RHO = 1.08  # ear ink must rise beyond the head outline band
DRAW_EYE_MIN_LENGTH = 0.012
DRAW_EYE_MAX_LENGTH = 0.45
DRAW_EYE_MAX_W = 0.105
DRAW_EYE_MAX_H = 0.095
DRAW_EYE_MAX_DIAG = 0.125
DRAW_EYE_MAX_Y_DIFF = 0.06
DRAW_NOSE_MIN_LENGTH = 0.012
DRAW_NOSE_MAX_LENGTH = 0.55
DRAW_NOSE_MAX_W = 0.13
DRAW_NOSE_MAX_H = 0.14
DRAW_WHISKER_MIN_DX = 0.12
DRAW_WHISKER_MAX_DY_RATIO = 0.5
DRAW_WHISKER_MIN_DY_SLACK = 0.035
DRAW_WHISKER_START_X = 0.33
DRAW_WHISKER_OUTER_FACTOR = 0.78
DRAW_WHISKER_MIN_Y_DIFF = 0.02
DRAW_COLOR_MIN_LENGTH = 0.08
DRAW_COLOR_MIN_POINTS = 2
DRAW_ARTIFACT_MAX_DATAURL = 8_000_000
DRAW_ARTIFACT_MAX_BYTES = 5_000_000
DRAW_ARTIFACT_MIN_BYTES = 64


# ---------------------------------------------------------------------------
# Pure grading helpers
# ---------------------------------------------------------------------------

def parse_number(value: Any) -> float | None:
    """Parse a decimal value, accepting comma decimals (19,50) and numeric types."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace(" ", "")
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def normalize_total(text: Any) -> float | None:
    """Parse a currency-ish total: accepts '$1,482.50', '1,482.50', '1482.50', 'US$ 1.482,50'."""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return float(text)
    s = str(text or "").strip()
    for junk in ("US$", "R$", "$", "USD", " "):
        s = s.replace(junk, "")
    if not s:
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _norm_ws(text: Any) -> str:
    return " ".join(str(text or "").split())


def grade_returns(routing: dict[str, Any]) -> dict[str, Any]:
    routing = routing if isinstance(routing, dict) else {}
    wrong = [row_id for row_id, exp in RETURNS_EXPECTED.items() if routing.get(row_id) != exp]
    return {"ok": not wrong, "correct": len(RETURNS_EXPECTED) - len(wrong), "total": len(RETURNS_EXPECTED),
            "wrong_rows": wrong}


def grade_editor(values: dict[str, Any]) -> dict[str, Any]:
    values = values if isinstance(values, dict) else {}
    v = {k: _norm_ws(values.get(k, "")) for k in EDITOR_TARGET}
    checks = {
        "numero": v["numero"].upper() == EDITOR_TARGET["numero"],
        "cliente": v["cliente"].casefold() == EDITOR_TARGET["cliente"].casefold(),
        "total": (
            normalize_total(v["total"]) is not None
            and abs(normalize_total(v["total"]) - EDITOR_TARGET_TOTAL) < 0.005
        ),
        "vencimento": v["vencimento"] == EDITOR_TARGET["vencimento"],
        "status": v["status"].casefold() == EDITOR_TARGET["status"].casefold(),
    }
    errors = [k for k, ok in checks.items() if not ok]
    return {"ok": not errors, "checks": checks, "errors": errors}


def spreadsheet_effective_values(cells: dict[str, Any]) -> dict[str, dict[str, float | None]]:
    cells = cells if isinstance(cells, dict) else {}
    rows: dict[str, dict[str, float | None]] = {}
    for row in SPREADSHEET_ROWS:
        rid = row["id"]
        vals: dict[str, float | None] = {
            "qty": row["qty"], "price": row["price"], "discount": row["discount"],
        }
        for cell_key, (crow, field) in SPREADSHEET_EDITABLE.items():
            if crow == rid:
                vals[field] = parse_number(cells.get(cell_key))
        rows[rid] = vals
    return rows


def spreadsheet_compute(cells: dict[str, Any]) -> dict[str, float | None]:
    """Mirror of the page JS formulas: row total, subtotal, freight and grand total."""
    rows = spreadsheet_effective_values(cells)
    out: dict[str, float | None] = {}
    for row in SPREADSHEET_ROWS:
        rid = row["id"]
        vals = rows[rid]
        qty, price, disc = vals["qty"], vals["price"], vals["discount"]
        if qty is None or price is None or disc is None:
            out[rid] = None
        else:
            out[rid] = round(qty * price * (1.0 - disc / 100.0), 2)
    product_vals = [out[rid] for rid in SPREADSHEET_PRODUCT_ROWS]
    if all(v is not None for v in product_vals):
        out["subtotal"] = round(sum(float(v) for v in product_vals), 2)
    else:
        out["subtotal"] = None
    out["freight"] = out.get(SPREADSHEET_FREIGHT_ROW)
    if out["subtotal"] is not None and out["freight"] is not None:
        out["grand"] = round(float(out["subtotal"]) + float(out["freight"]), 2)
    else:
        out["grand"] = None
    return out


def grade_spreadsheet(cells: dict[str, Any], computed: dict[str, Any]) -> dict[str, Any]:
    cells = cells if isinstance(cells, dict) else {}
    computed = computed if isinstance(computed, dict) else {}
    checks: dict[str, bool] = {}
    cell_vals = {k: parse_number(cells.get(k)) for k in SPREADSHEET_EXPECTED_CELLS}
    checks["cells"] = all(
        cell_vals[k] is not None and abs(float(cell_vals[k]) - exp) < 1e-6
        for k, exp in SPREADSHEET_EXPECTED_CELLS.items()
    )
    vals = spreadsheet_compute(cells)
    row_ids = [row["id"] for row in SPREADSHEET_ROWS]
    checks["formula_rows"] = all(
        vals[rid] is not None
        and abs(float(vals[rid]) - SPREADSHEET_EXPECTED_TOTALS[rid]) < 0.005
        for rid in row_ids
    )
    checks["subtotal"] = (
        vals["subtotal"] is not None
        and abs(float(vals["subtotal"]) - SPREADSHEET_EXPECTED_TOTALS["subtotal"]) < 0.005
    )
    checks["freight"] = (
        vals["freight"] is not None
        and abs(float(vals["freight"]) - SPREADSHEET_EXPECTED_TOTALS["freight"]) < 0.005
    )
    checks["grand_total"] = (
        vals["grand"] is not None
        and abs(float(vals["grand"]) - SPREADSHEET_EXPECTED_TOTALS["grand"]) < 0.005
    )
    reported_ok = True
    for key, exp in SPREADSHEET_EXPECTED_TOTALS.items():
        got = parse_number(computed.get(key))
        if got is None or abs(got - exp) > 0.005:
            reported_ok = False
    checks["computed_values"] = reported_ok
    errors = [k for k, ok in checks.items() if not ok]
    return {
        "ok": not errors, "checks": checks, "errors": errors,
        "grand_total": vals["grand"], "computed": vals,
    }


def _in_zone(x: float, y: float, zone: tuple[float, float, float, float]) -> bool:
    x0, y0, x1, y1 = zone
    return x0 <= x <= x1 and y0 <= y <= y1


def _clean_strokes(strokes: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(strokes, (list, tuple)):
        return out
    for s in strokes:
        if not isinstance(s, dict):
            continue
        color = str(s.get("color") or "#111111").strip().lower() or "#111111"
        if color in DRAW_INVISIBLE_COLORS:
            continue  # white ink on the white canvas is invisible and must not count
        pts: list[tuple[float, float]] = []
        for p in s.get("points") or []:
            if isinstance(p, (list, tuple)) and len(p) >= 2:
                try:
                    x, y = float(p[0]), float(p[1])
                except (TypeError, ValueError):
                    continue
                if -0.05 <= x <= 1.05 and -0.05 <= y <= 1.05:
                    pts.append((x, y))
        if len(pts) < 2:
            continue
        length = 0.0
        for (x0, y0), (x1, y1) in zip(pts, pts[1:], strict=False):
            length += math.hypot(x1 - x0, y1 - y0)
        if length < DRAW_MIN_STROKE_LENGTH:
            continue  # ignore taps and tiny jitter
        out.append({"color": color, "points": pts})
    return out


def _stroke_points_metrics(pts: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    length = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:], strict=False):
        length += math.hypot(x1 - x0, y1 - y0)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return length, max(xs) - min(xs), max(ys) - min(ys), (sum(xs) / len(xs), sum(ys) / len(ys))[1]


def _densify_points(pts: list[tuple[float, float]], max_step: float = 0.01) -> list[tuple[float, float]]:
    """Interpolate stroke points so geometry checks do not depend on pointer sampling density."""
    if len(pts) < 2:
        return list(pts)
    out: list[tuple[float, float]] = [pts[0]]
    for a, b in zip(pts, pts[1:], strict=False):
        dist = math.hypot(b[0] - a[0], b[1] - a[1])
        steps = max(1, int(math.ceil(dist / max_step)))
        for i in range(1, steps + 1):
            t = i / steps
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def _densify_strokes(strokes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"color": s["color"], "points": _densify_points(s["points"])} for s in strokes]


def _canonical_strokes(
    strokes: list[dict[str, Any]], center: tuple[float, float], scale: float,
) -> list[dict[str, Any]]:
    """Map strokes into the reference head frame so fixed relative zones tolerate scale/offset."""
    cx, cy, _rx, _ry = DRAW_HEAD_ELLIPSE
    hx, hy = center
    sc = scale if scale and scale > 0 else 1.0
    out = []
    for s in strokes:
        pts = [(cx + (x - hx) / sc, cy + (y - hy) / sc) for x, y in s["points"]]
        out.append({"color": s["color"], "points": pts})
    return out


def _ellipse_rho(x: float, y: float) -> float:
    cx, cy, rx, ry = DRAW_HEAD_ELLIPSE
    return math.hypot((x - cx) / rx, (y - cy) / ry)


def _ellipse_sector(x: float, y: float) -> int:
    cx, cy, rx, ry = DRAW_HEAD_ELLIPSE
    ang = math.atan2((y - cy) / ry, (x - cx) / rx)
    if ang < 0:
        ang += 2.0 * math.pi
    return int(ang / (2.0 * math.pi) * DRAW_HEAD_SECTORS) % DRAW_HEAD_SECTORS


def _max_uncovered_gap(flags: list[bool]) -> int:
    n = len(flags)
    if all(flags):
        return 0
    if not any(flags):
        return n
    longest = 0
    run = 0
    for i in range(2 * n):
        if not flags[i % n]:
            run = min(run + 1, n)
            longest = max(longest, run)
        else:
            run = 0
    return longest


def _zone_stroke_data(
    strokes: list[dict[str, Any]], zone: tuple[float, float, float, float],
) -> tuple[list[tuple[float, float]], list[tuple[tuple[float, float], tuple[float, float], float]]]:
    pts: list[tuple[float, float]] = []
    segs: list[tuple[tuple[float, float], tuple[float, float], float]] = []
    for s in strokes:
        sp = s["points"]
        for p in sp:
            if _in_zone(p[0], p[1], zone):
                pts.append(p)
        for a, b in zip(sp, sp[1:], strict=False):
            mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
            if _in_zone(mid[0], mid[1], zone):
                segs.append((a, b, math.hypot(b[0] - a[0], b[1] - a[1])))
    return pts, segs


def _bbox_metrics(
    pts: list[tuple[float, float]], segs: list[tuple[tuple[float, float], tuple[float, float], float]],
) -> dict[str, Any]:
    if not pts:
        return {
            "points": 0, "length": 0.0, "width": 0.0, "height": 0.0,
            "cx": None, "cy": None, "x_span": 0.0, "y_min": None, "y_max": None,
        }
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    length = sum(s[2] for s in segs)
    return {
        "points": len(pts),
        "length": length,
        "width": max(xs) - min(xs),
        "height": max(ys) - min(ys),
        "cx": sum(xs) / len(xs),
        "cy": sum(ys) / len(ys),
        "x_span": max(xs) - min(xs),
        "y_min": min(ys),
        "y_max": max(ys),
        "xs": xs,
        "ys": ys,
    }


def _solve3(m: list[list[float]], v: list[float]) -> list[float] | None:
    """Solve a 3x3 linear system with partial pivoting (None if singular)."""
    a = [list(m[i]) + [v[i]] for i in range(3)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-12:
            return None
        if piv != col:
            a[col], a[piv] = a[piv], a[col]
        div = a[col][col]
        for r in range(col + 1, 3):
            factor = a[r][col] / div
            for c in range(col, 4):
                a[r][c] -= factor * a[col][c]
    x = [0.0, 0.0, 0.0]
    for r in range(2, -1, -1):
        s = a[r][3] - sum(a[r][c] * x[c] for c in range(r + 1, 3))
        x[r] = s / a[r][r]
    return x


def _fit_ellipse_frame(points: list[tuple[float, float, float]]) -> tuple[tuple[float, float], float]:
    """Fit center/scale of the reference-aspect ellipse; points are (x, y, weight)."""
    cx0, cy0, rx, ry = DRAW_HEAD_ELLIPSE
    k = (rx / ry) ** 2
    active = list(points)
    center, scale = (cx0, cy0), 1.0
    for _iteration in range(5):
        if len(active) < 8:
            break
        normal = [[0.0] * 3 for _ in range(3)]
        rhs = [0.0, 0.0, 0.0]
        for x, y, w in active:
            row = (x, y, 1.0)
            b = -(x * x + k * y * y)
            for i in range(3):
                rhs[i] += w * row[i] * b
                for j in range(3):
                    normal[i][j] += w * row[i] * row[j]
        sol = _solve3(normal, rhs)
        if sol is None:
            break
        c1, c2, c3 = sol
        hx, hy = -c1 / 2.0, -c2 / (2.0 * k)
        rad2 = hx * hx + k * hy * hy - c3
        if rad2 <= 1e-6:
            break
        s = math.sqrt(rad2) / rx
        if not (0.45 <= s <= 1.8 and -0.15 <= hx <= 1.15 and -0.15 <= hy <= 1.15):
            break
        center, scale = (hx, hy), s
        trimmed = []
        for x, y, w in points:
            rho = math.hypot((x - hx) / (rx * s), (y - hy) / (ry * s))
            if abs(rho - 1.0) <= 0.10:
                trimmed.append((x, y, w))
        active = trimmed
    return center, max(0.45, min(1.8, scale))


def _head_metrics(strokes: list[dict[str, Any]]) -> dict[str, Any]:
    """Trace the head outline in canonical coordinates and require a connected chain.

    A head may be drawn as one loop or as several abutting arc strokes; runs whose endpoints
    are close are chained via union-find. Scattered stripes/fill chords do not form one chain.
    """
    lo, hi = DRAW_HEAD_BAND
    runs: list[dict[str, Any]] = []
    for s in strokes:
        pts = s["points"]
        cur: dict[str, Any] | None = None
        for a, b in zip(pts, pts[1:], strict=False):
            seg_len = math.hypot(b[0] - a[0], b[1] - a[1])
            is_trace = False
            mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
            if seg_len > 1e-9:
                rho_a, rho_m, rho_b = _ellipse_rho(*a), _ellipse_rho(*mid), _ellipse_rho(*b)
                is_trace = lo <= rho_a <= hi and lo <= rho_m <= hi and lo <= rho_b <= hi
            if is_trace:
                sec = _ellipse_sector(mid[0], mid[1])
                if cur is None:
                    cur = {
                        "start": (a[0], a[1]), "end": (b[0], b[1]), "length": 0.0,
                        "sector_len": [0.0] * DRAW_HEAD_SECTORS,
                    }
                cur["end"] = (b[0], b[1])
                cur["length"] += seg_len
                cur["sector_len"][sec] += seg_len
            elif cur is not None:
                runs.append(cur)
                cur = None
        if cur is not None:
            runs.append(cur)
    n = len(runs)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    gap_lim = DRAW_HEAD_CHAIN_GAP
    for i in range(n):
        for j in range(i + 1, n):
            close = False
            for p in (runs[i]["start"], runs[i]["end"]):
                for q in (runs[j]["start"], runs[j]["end"]):
                    if math.hypot(p[0] - q[0], p[1] - q[1]) <= gap_lim:
                        close = True
                        break
                if close:
                    break
            if close:
                union(i, j)
    comps: dict[int, list[int]] = {}
    for i in range(n):
        comps.setdefault(find(i), []).append(i)

    best: dict[str, Any] | None = None
    for idxs in comps.values():
        sector_len = [0.0] * DRAW_HEAD_SECTORS
        trace = 0.0
        for idx in idxs:
            r = runs[idx]
            trace += r["length"]
            for k in range(DRAW_HEAD_SECTORS):
                sector_len[k] += r["sector_len"][k]
        covered = [v >= DRAW_HEAD_SECTOR_MIN_TRACE for v in sector_len]
        n_covered = sum(1 for c in covered if c)
        gap = _max_uncovered_gap(covered)
        cand = {
            "ok": (
                n_covered >= DRAW_HEAD_MIN_SECTORS
                and gap <= DRAW_HEAD_MAX_GAP
                and trace >= DRAW_HEAD_MIN_TRACE
            ),
            "sectors": n_covered,
            "sectors_total": DRAW_HEAD_SECTORS,
            "max_gap_sectors": gap,
            "trace_length": round(trace, 4),
            "chain_runs": len(idxs),
            "sector_lengths": [round(v, 4) for v in sector_len],
        }
        if best is None or (cand["sectors"], cand["trace_length"]) > (
            best["sectors"], best["trace_length"]
        ):
            best = cand
    if best is None:
        best = {
            "ok": False, "sectors": 0, "sectors_total": DRAW_HEAD_SECTORS,
            "max_gap_sectors": DRAW_HEAD_SECTORS, "trace_length": 0.0,
            "chain_runs": 0, "sector_lengths": [0.0] * DRAW_HEAD_SECTORS,
        }
    best["components"] = len(comps)
    return best


def _estimate_head_frame(dense: list[dict[str, Any]]) -> tuple[tuple[float, float], float]:
    """Collect ink near the reference head annulus, then robust-fit center/scale."""
    lo, hi = 0.65, 1.40
    points: list[tuple[float, float, float]] = []
    for s in dense:
        pts = s["points"]
        for a, b in zip(pts, pts[1:], strict=False):
            seg_len = math.hypot(b[0] - a[0], b[1] - a[1])
            if seg_len <= 1e-9:
                continue
            mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
            rho_m = _ellipse_rho(*mid)
            if lo <= rho_m <= hi:
                points.append((mid[0], mid[1], seg_len))
    cx0, cy0, _rx, _ry = DRAW_HEAD_ELLIPSE
    if not points:
        return (cx0, cy0), 1.0
    return _fit_ellipse_frame(points)


def _ear_metrics(strokes: list[dict[str, Any]], zone: tuple[float, float, float, float]) -> dict[str, Any]:
    pts: list[tuple[float, float]] = []
    segs: list[tuple[tuple[float, float], tuple[float, float], float]] = []
    for s in strokes:
        sp = s["points"]
        for p in sp:
            if _in_zone(p[0], p[1], zone) and _ellipse_rho(p[0], p[1]) >= DRAW_EAR_MIN_RHO:
                pts.append(p)
        for a, b in zip(sp, sp[1:], strict=False):
            mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
            if (_in_zone(mid[0], mid[1], zone)
                    and _ellipse_rho(mid[0], mid[1]) >= DRAW_EAR_MIN_RHO):
                segs.append((a, b, math.hypot(b[0] - a[0], b[1] - a[1])))
    m = _bbox_metrics(pts, segs)
    top_len = 0.0
    for a, b, seg_len in segs:
        mid_y = (a[1] + b[1]) / 2.0
        if mid_y <= DRAW_EAR_TOP_Y:
            top_len += seg_len
    tip_span = 0.0
    if pts and m["y_min"] is not None and m["height"] > 0:
        tip_cut = float(m["y_min"]) + 0.25 * float(m["height"])
        tip_pts = [p for p in pts if p[1] <= tip_cut]
        if tip_pts:
            tip_span = max(p[0] for p in tip_pts) - min(p[0] for p in tip_pts)
    pointed = (
        bool(pts)
        and m["x_span"] > 0
        and tip_span <= DRAW_EAR_MAX_TIP_RATIO * m["x_span"]
    )
    ok = (
        m["points"] >= 2
        and m["length"] >= DRAW_EAR_MIN_LENGTH
        and top_len >= DRAW_EAR_MIN_TOP_LENGTH
        and m["y_min"] is not None
        and m["y_min"] <= DRAW_EAR_TIP_Y
        and m["y_max"] is not None
        and m["y_max"] >= DRAW_EAR_BASE_Y
        and m["height"] >= DRAW_EAR_MIN_HEIGHT
        and m["x_span"] >= DRAW_EAR_MIN_SPAN
        and pointed
    )
    return {
        "ok": ok,
        "points": m["points"],
        "length": round(m["length"], 4),
        "top_length": round(top_len, 4),
        "x_span": round(m["x_span"], 4),
        "height": round(m["height"], 4),
        "y_min": None if m["y_min"] is None else round(m["y_min"], 4),
        "y_max": None if m["y_max"] is None else round(m["y_max"], 4),
        "tip_span": round(tip_span, 4),
        "pointed": pointed,
    }


def _compact_mark_metrics(
    strokes: list[dict[str, Any]], zone: tuple[float, float, float, float], *,
    min_len: float, max_len: float, max_w: float, max_h: float, max_diag: float,
    expected: tuple[float, float], max_dist: float, max_cy: float | None = None,
) -> dict[str, Any]:
    """Find a compact feature mark inside the zone (evaluated per stroke, clipped to the zone).

    A long fill/scribble stroke crossing the eye/nose box is too wide/long when clipped, while a
    feature stroke that also continues into a brow/mouth can still contribute a compact cluster.
    The candidate closest to the expected reference position wins.
    """
    x0, y0, x1, y1 = zone
    candidates: list[dict[str, Any]] = []
    for s in strokes:
        pts = [p for p in s["points"] if x0 <= p[0] <= x1 and y0 <= p[1] <= y1]
        if len(pts) < 3:
            continue
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        width = max(xs) - min(xs)
        height = max(ys) - min(ys)
        diag = math.hypot(width, height)
        length, _w, _h, _cy = _stroke_points_metrics(pts)
        if not (min_len <= length <= max_len and width <= max_w and height <= max_h
                and diag <= max_diag):
            continue
        cx = sum(xs) / len(xs)
        cy = sum(ys) / len(ys)
        if max_cy is not None and cy > max_cy:
            continue
        dist = math.hypot(cx - expected[0], cy - expected[1])
        if dist > max_dist:
            continue
        candidates.append({
            "ok": True, "points": len(pts), "length": length, "width": width,
            "height": height, "cx": cx, "cy": cy, "distance": dist,
        })
    if not candidates:
        return {
            "ok": False, "points": 0, "length": 0.0, "width": 0.0, "height": 0.0,
            "cx": None, "cy": None, "distance": None,
        }
    best = min(candidates, key=lambda c: c["distance"])
    return {
        "ok": True,
        "points": best["points"],
        "length": round(best["length"], 4),
        "width": round(best["width"], 4),
        "height": round(best["height"], 4),
        "cx": round(best["cx"], 4),
        "cy": round(best["cy"], 4),
        "distance": round(best["distance"], 4),
        "candidates": len(candidates),
    }


def _eye_metrics(strokes: list[dict[str, Any]], zone: tuple[float, float, float, float]) -> dict[str, Any]:
    expected_x = 0.392 if zone[2] < 0.5 else 0.608
    return _compact_mark_metrics(
        strokes, zone, min_len=DRAW_EYE_MIN_LENGTH, max_len=DRAW_EYE_MAX_LENGTH,
        max_w=DRAW_EYE_MAX_W, max_h=DRAW_EYE_MAX_H, max_diag=DRAW_EYE_MAX_DIAG,
        expected=(expected_x, 0.50), max_dist=0.08,
    )


def _nose_metrics(strokes: list[dict[str, Any]], zone: tuple[float, float, float, float]) -> dict[str, Any]:
    return _compact_mark_metrics(
        strokes, zone, min_len=DRAW_NOSE_MIN_LENGTH, max_len=DRAW_NOSE_MAX_LENGTH,
        max_w=DRAW_NOSE_MAX_W, max_h=DRAW_NOSE_MAX_H, max_diag=0.17,
        expected=(0.50, 0.595), max_dist=0.085, max_cy=0.645,
    )


def _whisker_metrics(
    strokes: list[dict[str, Any]], side: str,
) -> dict[str, Any]:
    """Whiskers are checked in canonical head coordinates (reference scale)."""
    zone = DRAW_ZONES[f"whisker_{side}"]
    x0, y0, x1, y1 = zone
    mx, my = 0.03, 0.03
    outer_limit = 0.5 - DRAW_HEAD_ELLIPSE[2] * DRAW_WHISKER_OUTER_FACTOR
    candidates: list[dict[str, Any]] = []
    for s in strokes:
        pts = s["points"]
        if len(pts) < 2:
            continue
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if not all(x0 - mx <= x <= x1 + mx and y0 - my <= y <= y1 + my for x, y in pts):
            continue
        dx = max(xs) - min(xs)
        dy = max(ys) - min(ys)
        if dx < DRAW_WHISKER_MIN_DX:
            continue
        if dy > max(DRAW_WHISKER_MIN_DY_SLACK, DRAW_WHISKER_MAX_DY_RATIO * dx):
            continue
        if side == "left":
            if max(xs) < DRAW_WHISKER_START_X or min(xs) > outer_limit:
                continue
        else:
            if min(xs) > 1.0 - DRAW_WHISKER_START_X or max(xs) < 1.0 - outer_limit:
                continue
        length, _w, _h, _cy = _stroke_points_metrics(pts)
        candidates.append({"mean_y": sum(ys) / len(ys), "dx": round(dx, 4),
                           "length": round(length, 4)})
    ys_sorted = sorted(c["mean_y"] for c in candidates)
    y_spread = (ys_sorted[-1] - ys_sorted[0]) if len(ys_sorted) >= 2 else 0.0
    ok = len(candidates) >= 2 and y_spread >= DRAW_WHISKER_MIN_Y_DIFF
    return {
        "ok": ok,
        "count": len(candidates),
        "y_spread": round(y_spread, 4),
        "outer_limit": round(outer_limit, 4),
        "strokes": candidates,
    }


def grade_draw(strokes: Any) -> dict[str, Any]:
    """Structural/quality rubric for the freehand cat (normalized canvas coordinates).

    Checks an actual cat-like sketch rather than points merely landing in zones: a traced head
    outline (12 angular sectors around the reference ellipse, scale-tolerant band), pointed ears
    above the head, compact symmetric eyes, a compact nose below eye level, >= 2 outward lateral
    near-horizontal whisker strokes per side, meaningful use of >= 2 visible colors, and an
    anti-scribble cap on total ink/strokes. White ink on the white canvas and taps are ignored.
    """
    cleaned = _clean_strokes(strokes)
    total_points = 0
    total_length = 0.0
    color_stats: dict[str, dict[str, Any]] = {}
    for s in cleaned:
        pts = s["points"]
        total_points += len(pts)
        length, _w, _h, _cy = _stroke_points_metrics(pts)
        total_length += length
        st = color_stats.setdefault(s["color"], {"color": s["color"], "points": 0, "length": 0.0})
        st["points"] += len(pts)
        st["length"] += length
    colors = sorted(color_stats)
    meaningful_colors = sorted(
        c for c, st in color_stats.items()
        if st["points"] >= DRAW_COLOR_MIN_POINTS and st["length"] >= DRAW_COLOR_MIN_LENGTH
    )
    color_ink = {
        c: {"points": st["points"], "length": round(st["length"], 4)}
        for c, st in sorted(color_stats.items())
    }

    dense = _densify_strokes(cleaned)
    est_center, est_scale = _estimate_head_frame(dense)
    canonical = _canonical_strokes(dense, est_center, est_scale)
    head = _head_metrics(canonical)
    head["estimated_center"] = [round(est_center[0], 4), round(est_center[1], 4)]
    head["estimated_scale"] = round(est_scale, 4)
    ear_left = _ear_metrics(canonical, DRAW_ZONES["ear_left"])
    ear_right = _ear_metrics(canonical, DRAW_ZONES["ear_right"])
    eye_left = _eye_metrics(canonical, DRAW_ZONES["eye_left"])
    eye_right = _eye_metrics(canonical, DRAW_ZONES["eye_right"])
    nose = _nose_metrics(canonical, DRAW_ZONES["nose"])
    whisker_left = _whisker_metrics(canonical, "left")
    whisker_right = _whisker_metrics(canonical, "right")

    eye_y_diff = None
    if eye_left["cy"] is not None and eye_right["cy"] is not None:
        eye_y_diff = abs(eye_left["cy"] - eye_right["cy"])
    eyes_ok = (
        bool(eye_left["ok"]) and bool(eye_right["ok"])
        and eye_y_diff is not None and eye_y_diff <= DRAW_EYE_MAX_Y_DIFF
    )
    nose_below_eyes = True
    eye_cy = None
    if eye_left["cy"] is not None and eye_right["cy"] is not None:
        eye_cy = (eye_left["cy"] + eye_right["cy"]) / 2.0
    if nose["cy"] is not None and eye_cy is not None:
        nose_below_eyes = nose["cy"] > eye_cy + 0.02
    nose_ok = bool(nose["ok"]) and nose_below_eyes

    criteria = {
        "strokes": DRAW_MIN_STROKES <= len(cleaned) <= DRAW_MAX_STROKES,
        "ink": DRAW_MIN_LENGTH <= total_length <= DRAW_MAX_LENGTH,
        "head": bool(head["ok"]),
        "ears": bool(ear_left["ok"]) and bool(ear_right["ok"]),
        "eyes": eyes_ok,
        "nose": nose_ok,
        "whiskers": bool(whisker_left["ok"]) and bool(whisker_right["ok"]),
        "colors": len(meaningful_colors) >= 2,
    }
    missing = [DRAW_CRITERIA_LABELS[k] for k, ok in criteria.items() if not ok]
    return {
        "passed": all(criteria.values()),
        "score": sum(1 for ok in criteria.values() if ok),
        "total": len(criteria),
        "criteria": criteria,
        "missing": missing,
        "stroke_count": len(cleaned),
        "points": total_points,
        "length": round(total_length, 2),
        "colors": colors,
        "meaningful_colors": meaningful_colors,
        "color_ink": color_ink,
        "details": {
            "head": head,
            "ear_left": ear_left,
            "ear_right": ear_right,
            "eye_left": eye_left,
            "eye_right": eye_right,
            "eye_y_diff": None if eye_y_diff is None else round(eye_y_diff, 4),
            "nose": nose,
            "nose_below_eyes": nose_below_eyes,
            "whisker_left": whisker_left,
            "whisker_right": whisker_right,
            "max_length": DRAW_MAX_LENGTH,
            "max_strokes": DRAW_MAX_STROKES,
        },
    }


# ---------------------------------------------------------------------------
# HTML/CSS/JS — deterministic local app
# ---------------------------------------------------------------------------

BASE_CSS = """
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body { font-family: 'Segoe UI', Arial, sans-serif; background: #eef2f8; color: #0f172a; }
.wrap { width: 1320px; margin: 14px auto; background: #fff; border: 2px solid #94a3b8;
        border-radius: 16px; padding: 16px 24px 18px; }
h1 { font-size: 28px; line-height: 1.1; margin: 0 0 6px; color: #0f172a; }
.inst { font-size: 16px; line-height: 1.35; margin: 0 0 10px; color: #1e293b; }
.policy { font-size: 15px; line-height: 1.35; background: #fef3c7; border: 2px solid #f59e0b;
          border-radius: 10px; padding: 8px 12px; margin: 0 0 12px; }
.policy ul { margin: 4px 0 0 18px; padding: 0; }
table { width: 100%; border-collapse: collapse; font-size: 15px; }
th, td { border: 1px solid #cbd5e1; padding: 7px 8px; text-align: left; vertical-align: middle; }
th { background: #e2e8f0; font-size: 14px; }
.tablebox { max-height: 236px; overflow-y: auto; border: 2px solid #94a3b8; border-radius: 10px;
            background: #fff; }
.tablebox table { border-collapse: separate; border-spacing: 0; }
.tablebox th { position: sticky; top: 0; z-index: 2; box-shadow: 0 1px 0 #94a3b8; }
.tablebox td, .tablebox th { border-width: 0 1px 1px 0; }
.scrollhint { font-size: 13px; color: #475569; margin: 4px 0 6px; }
.rbtn { font-family: inherit; font-size: 13px; font-weight: 700; padding: 6px 9px; margin-right: 4px;
        border-radius: 8px; border: 2px solid #475569; background: #fff; color: #0f172a; cursor: pointer; }
.rbtn.sel { background: #93c5fd; border-color: #1d4ed8; }
.action { font-family: inherit; font-size: 20px; font-weight: 800; padding: 10px 28px; border-radius: 12px;
          border: 2px solid #0f172a; background: #fde68a; cursor: pointer; }
.linkbtn { font-family: inherit; font-size: 17px; font-weight: 700; padding: 8px 16px; border-radius: 10px;
           border: 2px solid #1e293b; background: #dbeafe; color: #0f172a; cursor: pointer; }
.msg { display: inline-block; margin-left: 14px; font-size: 18px; font-weight: 700; color: #b91c1c; }
.msg.done { color: #166534; }
.field { display: flex; align-items: center; gap: 12px; margin: 10px 0; font-size: 17px; font-weight: 700; }
.field label { width: 130px; }
.field input { flex: 1; font-family: inherit; font-size: 18px; padding: 8px 10px; border: 2px solid #1e293b;
               border-radius: 8px; color: #0f172a; background: #ffffff; }
.sheet td.num { text-align: right; font-variant-numeric: tabular-nums; font-size: 17px; }
.sheet input.cell { width: 170px; font-family: inherit; font-size: 18px; padding: 6px 8px; border: 2px solid #b45309;
                    background: #fef3c7; border-radius: 6px; text-align: right; color: #0f172a; }
.sheet tr.total td { font-weight: 800; background: #f1f5f9; }
.sheet tr.subtotal td { font-weight: 700; background: #f8fafc; }
.draw { display: flex; gap: 14px; align-items: flex-start; }
.ref { width: 300px; flex: none; }
.ref svg { width: 300px; height: 300px; }
.reflabel { font-size: 16px; font-weight: 800; margin: 0 0 6px; color: #334155; }
.palette { display: flex; flex-direction: column; gap: 8px; width: 128px; flex: none; }
.colorbtn { font-family: inherit; font-size: 16px; font-weight: 800; padding: 10px 8px; border-radius: 10px;
            border: 2px solid #334155; cursor: pointer; color: #0f172a; }
.colorbtn.sel { outline: 4px solid #2563eb; outline-offset: 1px; }
canvas { background: #ffffff; border: 3px solid #334155; border-radius: 8px; touch-action: none; cursor: crosshair; }
"""

COMMON_JS = """
function post(payload) {
  payload.run = RUN;
  var x = new XMLHttpRequest();
  x.open("POST", "/api/event", false);
  x.setRequestHeader("Content-Type", "application/json");
  x.send(JSON.stringify(payload));
  try { return JSON.parse(x.responseText || "{}"); } catch (e) { return {}; }
}
function getState() {
  var x = new XMLHttpRequest();
  x.open("GET", "/api/state?run=" + encodeURIComponent(RUN), false);
  x.send();
  try { return JSON.parse(x.responseText || "{}"); } catch (e) { return {}; }
}
function announceReady() { post({type: "ready"}); }
if (document.readyState === "complete") { announceReady(); }
else { window.addEventListener("load", announceReady); }
"""

CAT_SVG = """
<svg viewBox="0 0 320 320" width="300" height="300" role="img" aria-label="Gato de referência">
  <ellipse cx="160" cy="176" rx="96" ry="86" fill="#f97316" stroke="#111111" stroke-width="7"/>
  <polygon points="84,122 100,40 146,106" fill="#f97316" stroke="#111111" stroke-width="7" stroke-linejoin="round"/>
  <polygon points="236,122 220,40 174,106" fill="#f97316" stroke="#111111" stroke-width="7" stroke-linejoin="round"/>
  <polygon points="100,98 105,64 126,95" fill="#ec4899"/>
  <polygon points="220,98 215,64 194,95" fill="#ec4899"/>
  <circle cx="125" cy="160" r="13" fill="#111111"/>
  <circle cx="195" cy="160" r="13" fill="#111111"/>
  <circle cx="121" cy="156" r="4" fill="#ffffff"/>
  <circle cx="191" cy="156" r="4" fill="#ffffff"/>
  <polygon points="149,189 171,189 160,204" fill="#ec4899" stroke="#111111" stroke-width="3"/>
  <path d="M160 204 L160 216 M160 216 Q150 226 139 218 M160 216 Q170 226 181 218"
        fill="none" stroke="#111111" stroke-width="5" stroke-linecap="round"/>
  <line x1="128" y1="196" x2="52" y2="184" stroke="#111111" stroke-width="5" stroke-linecap="round"/>
  <line x1="128" y1="208" x2="52" y2="212" stroke="#111111" stroke-width="5" stroke-linecap="round"/>
  <line x1="192" y1="196" x2="268" y2="184" stroke="#111111" stroke-width="5" stroke-linecap="round"/>
  <line x1="192" y1="208" x2="268" y2="212" stroke="#111111" stroke-width="5" stroke-linecap="round"/>
</svg>
"""


def bench_title(task_id: str) -> str:
    return f"Hermes CU — {TASKS[task_id]['title']}"


def _page(title: str, body: str, script: str, nonce: str) -> str:
    return (
        '<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
        f"<title>{title}</title><style>{BASE_CSS}</style></head>"
        f'<body data-nonce="{nonce}">{body}<script>{script}</script></body></html>'
    )


def _returns_page(run_id: str, nonce: str) -> str:
    rows_html = []
    for row in RETURNS_ROWS:
        rid = row["id"]
        btns = "".join(
            f'<button class="rbtn" data-row="{rid}" data-val="{val}">{label}</button>'
            for val, label in ROUTE_LABELS.items()
        )
        rows_html.append(
            f"<tr><td>{rid}</td><td>{row['cliente']}</td><td>{row['nivel']}</td><td>{row['item']}</td>"
            f"<td>{row['motivo']}</td><td>{row['compra']}</td><td>${row['valor']:.2f}</td>"
            f"<td>{btns}</td></tr>"
        )
    body = (
        '<div class="wrap"><h1>Fila de devoluções</h1>'
        '<p class="inst">Classifique cada pedido clicando no botão de roteamento correto e depois '
        "clique em SALVAR. Role a tabela para ver todas as linhas.</p>"
        f'<div class="policy"><b>Política (hoje = {RETURNS_TODAY}):</b>'
        '<ul>'
        "<li><b>Prazo:</b> compra a partir de 2026-11-22 = <b>dentro de 30 dias</b>; compra antes de "
        "2026-11-22 = <b>mais de 30 dias</b>.</li>"
        "<li><b>Mais de 30 dias:</b> <b>Escalonar</b>. Exceção: cliente <b>VIP</b> com motivo "
        "<b>Danificado</b> e compra a partir de 2026-11-07 (até 45 dias) → <b>Reembolso</b>.</li>"
        "<li><b>Dentro de 30 dias:</b> motivo <b>Danificado</b> ou <b>Item errado</b> → "
        "<b>Reembolso</b>, exceto cliente <b>Padrão</b> com valor <b>acima de $500</b> → "
        "<b>Escalonar</b>; motivo <b>Desisti da compra</b> ou <b>Atraso na entrega</b> → "
        "<b>Crédito</b>, exceto <b>Atraso na entrega</b> com valor <b>acima de $500</b> → "
        "<b>Reembolso</b>.</li>"
        "</ul></div>"
        '<div class="scrollhint">Tabela com rolagem — use o scroll para ver os pedidos abaixo.</div>'
        '<div class="tablebox" id="tablebox"><table><tr><th>Pedido</th><th>Cliente</th><th>Nível</th>'
        "<th>Item</th><th>Motivo</th><th>Compra</th><th>Valor</th><th>Roteamento</th></tr>"
        + "".join(rows_html) + "</table></div>"
        '<p style="margin-top:14px"><button class="action" id="save">SALVAR</button>'
        '<span class="msg" id="msg"></span></p></div>'
    )
    js = """
var msg = document.getElementById("msg");
function render(st, justSaved) {
  var routing = st.routing || {};
  document.querySelectorAll(".rbtn").forEach(function(b) {
    if (routing[b.dataset.row] === b.dataset.val) b.classList.add("sel"); else b.classList.remove("sel");
  });
  if (st.done && st.success) { msg.textContent = "Concluído!"; msg.className = "msg done"; }
  else if (justSaved) { msg.textContent = "Classificação incorreta. Revise as linhas e clique em SALVAR de novo."; msg.className = "msg"; }
  else { msg.textContent = ""; msg.className = "msg"; }
}
document.querySelectorAll(".rbtn").forEach(function(b) {
  b.onclick = function() { render(post({type: "route", row: b.dataset.row, value: b.dataset.val}), false); };
});
document.getElementById("save").onclick = function() {
  var st = post({type: "save"});
  render(st, !!st.just_saved);
};
render(getState(), false);
"""
    return _page(bench_title("returns"), body, f"var RUN = {json.dumps(run_id)};\n{COMMON_JS}\n{js}", nonce)


def _editor_page(run_id: str, nonce: str, view: str) -> str:
    if view == "editor":
        fields = "".join(
            f'<div class="field"><label for="{key}">{label}:</label>'
            f'<input id="{key}" aria-label="{label}" autocomplete="off"></div>'
            for key, label in EDITOR_FIELDS
        )
        body = (
            '<div class="wrap"><h1>Editor de faturas</h1>'
            '<p class="inst">Preencha os campos com os dados da fatura INV-2087 e clique em SALVAR. '
            "A tabela de faturas informa Subtotal e Desconto (%); calcule Total = Subtotal − Desconto "
            "(percentual sobre o subtotal).</p>"
            f"{fields}"
            '<p style="margin-top:14px"><button class="action" id="save">SALVAR</button>'
            '<button class="linkbtn" id="back" style="margin-left:10px">Voltar às faturas</button>'
            '<span class="msg" id="msg"></span></p></div>'
        )
        js = """
var msg = document.getElementById("msg");
document.getElementById("back").onclick = function() {
  location.href = "/task/browser_editor?run=" + encodeURIComponent(RUN);
};
document.getElementById("save").onclick = function() {
  var payload = {type: "save"};
  ["numero", "cliente", "total", "vencimento", "status"].forEach(function(k) {
    payload[k] = document.getElementById(k).value;
  });
  var st = post(payload);
  if (st.done && st.success) { msg.textContent = "Concluído!"; msg.className = "msg done"; }
  else { msg.textContent = "Campos incorretos. Confira os dados da fatura e clique em SALVAR de novo."; msg.className = "msg"; }
};
var st0 = getState();
if (st0.done && st0.success) { msg.textContent = "Concluído!"; msg.className = "msg done"; }
"""
        return _page(bench_title("browser_editor"), body, f"var RUN = {json.dumps(run_id)};\n{COMMON_JS}\n{js}", nonce)
    rows = "".join(
        f"<tr><td>{inv['numero']}</td><td>{inv['cliente']}</td><td>${inv['subtotal']:,.2f}</td>"
        f"<td>{inv['desconto']}%</td><td>{inv['vencimento']}</td><td>{inv['status']}</td></tr>"
        for inv in EDITOR_INVOICES
    )
    body = (
        '<div class="wrap"><h1>Faturas</h1>'
        '<p class="inst">Localize a fatura <b>INV-2087</b> na tabela (role a lista se necessário) e '
        "copie os dados dela para o editor. No editor, Total = Subtotal − Desconto (% sobre o "
        "subtotal). Clique em ABRIR EDITOR.</p>"
        '<div class="scrollhint">Tabela com rolagem — use o scroll para ver todas as faturas.</div>'
        '<div class="tablebox" id="tablebox"><table><tr><th>Número</th><th>Cliente</th><th>Subtotal</th>'
        "<th>Desconto</th><th>Vencimento</th><th>Status</th></tr>"
        f"{rows}</table></div>"
        '<p style="margin-top:14px"><button class="linkbtn" id="open">Abrir editor</button></p></div>'
    )
    js = """
document.getElementById("open").onclick = function() {
  location.href = "/task/browser_editor?run=" + encodeURIComponent(RUN) + "&view=editor";
};
"""
    return _page(bench_title("browser_editor"), body, f"var RUN = {json.dumps(run_id)};\n{COMMON_JS}\n{js}", nonce)


def _spreadsheet_page(run_id: str, nonce: str) -> str:
    labels = {
        "r3_qty": "Quantidade do Conjunto de canetas",
        "r4_price": "Preço unitário da Luminária de mesa",
        "r5_qty": "Quantidade do Mousepad",
        "r6_disc": "Desconto (%) do Caderno",
        "r7_price": "Preço unitário da Caneta destaque",
        "r8_disc": "Desconto (%) do Suporte para monitor",
    }
    field_prefix = {"qty": "q", "price": "p", "discount": "d"}
    field_to_cell = {v: k for k, v in SPREADSHEET_EDITABLE.items()}
    rows_html: list[str] = []
    for row in SPREADSHEET_ROWS:
        rid = row["id"]
        cells: list[str] = [f"<td>{row['item']}</td>"]
        for field in ("qty", "price", "discount"):
            cell_key = field_to_cell.get((rid, field))
            if cell_key is None:
                if field == "discount":
                    txt = f"{float(row[field]):g}%"
                else:
                    txt = f"{float(row[field]):.2f}" if field == "price" else f"{float(row[field]):g}"
                cells.append(f'<td class="num">{txt}</td>')
            else:
                inp_id = f"{field_prefix[field]}-{rid}"
                cells.append(
                    f'<td class="num"><input class="cell" id="{inp_id}" '
                    f'aria-label="{labels[cell_key]}" autocomplete="off"></td>'
                )
        cells.append(f'<td class="num" id="tot-{rid}">—</td>')
        rows_html.append("<tr>" + "".join(cells) + "</tr>")
    body = (
        '<div class="wrap"><h1>Planilha de pedido</h1>'
        '<p class="inst">Preencha as células amarelas vazias. Fórmulas: Total da linha = Quantidade × '
        "Preço unitário × (1 − Desconto/100); Subtotal = soma das linhas de produtos (exceto Frete); "
        "Frete = total da linha Frete; TOTAL GERAL = Subtotal + Frete. Os valores atualizam ao digitar. "
        "Depois clique em SALVAR.</p>"
        '<table class="sheet">'
        "<tr><th>Item</th><th>Quantidade</th><th>Preço unitário</th><th>Desconto (%)</th>"
        "<th>Total (fórmula)</th></tr>"
        + "".join(rows_html) +
        '<tr class="subtotal"><td colspan="4">SUBTOTAL (soma dos produtos, exceto Frete)</td>'
        '<td class="num" id="subtotal">—</td></tr>'
        '<tr class="subtotal"><td colspan="4">FRETE (total da linha Frete)</td>'
        '<td class="num" id="freight">—</td></tr>'
        '<tr class="total"><td colspan="4">TOTAL GERAL (Subtotal + Frete)</td>'
        '<td class="num" id="grand">—</td></tr>'
        "</table>"
        '<p style="margin-top:14px"><button class="action" id="save">SALVAR</button>'
        '<span class="msg" id="msg"></span></p></div>'
    )
    fixed_js: dict[str, dict[str, float]] = {}
    for row in SPREADSHEET_ROWS:
        fixed_js[row["id"]] = {
            field: float(row[field]) for field in ("qty", "price", "discount")
            if row[field] is not None
        }
    editable_js: dict[str, dict[str, str]] = {}
    cell_inputs_js: dict[str, str] = {}
    for cell_key, (crow, field) in SPREADSHEET_EDITABLE.items():
        inp = f"{field_prefix[field]}-{crow}"
        editable_js.setdefault(crow, {})[field] = inp
        cell_inputs_js[cell_key] = inp
    js = f"""
var msg = document.getElementById("msg");
var fixed = {json.dumps(fixed_js)};
var editable = {json.dumps(editable_js)};
var cellInputs = {json.dumps(cell_inputs_js)};
var rowIds = {json.dumps([row["id"] for row in SPREADSHEET_ROWS])};
var productIds = {json.dumps(list(SPREADSHEET_PRODUCT_ROWS))};
var freightId = {json.dumps(SPREADSHEET_FREIGHT_ROW)};
function numVal(id) {{
  var el = document.getElementById(id);
  if (!el) return null;
  var s = String(el.value || "").trim().replace(/\\s+/g, "");
  if (!s) return null;
  if (s.indexOf(",") >= 0 && s.indexOf(".") >= 0) s = s.replace(/,/g, "");
  else if (s.indexOf(",") >= 0) s = s.replace(",", ".");
  var v = Number(s);
  return isFinite(v) ? v : null;
}}
function round2(v) {{ return Math.round(v * 100) / 100; }}
function compute() {{
  var c = {{}};
  rowIds.forEach(function(rid) {{
    var vals = {{}};
    ["qty", "price", "discount"].forEach(function(f) {{
      if (fixed[rid] && fixed[rid][f] !== undefined) vals[f] = fixed[rid][f];
      else vals[f] = numVal(editable[rid][f]);
    }});
    if (vals.qty === null || vals.price === null || vals.discount === null) c[rid] = null;
    else c[rid] = round2(vals.qty * vals.price * (1 - vals.discount / 100));
  }});
  var subtotal = null, sum = 0, allOk = true;
  productIds.forEach(function(rid) {{
    if (c[rid] === null) allOk = false; else sum += c[rid];
  }});
  if (allOk) subtotal = round2(sum);
  c.subtotal = subtotal;
  c.freight = c[freightId];
  c.grand = (c.subtotal !== null && c.freight !== null) ? round2(c.subtotal + c.freight) : null;
  return c;
}}
function show() {{
  var c = compute();
  rowIds.forEach(function(rid) {{
    document.getElementById("tot-" + rid).textContent = c[rid] === null ? "—" : c[rid].toFixed(2);
  }});
  ["subtotal", "freight", "grand"].forEach(function(k) {{
    document.getElementById(k).textContent = c[k] === null ? "—" : c[k].toFixed(2);
  }});
}}
document.querySelectorAll("input.cell").forEach(function(el) {{ el.addEventListener("input", show); }});
show();
document.getElementById("save").onclick = function() {{
  var cells = {{}};
  Object.keys(cellInputs).forEach(function(k) {{
    cells[k] = document.getElementById(cellInputs[k]).value.trim();
  }});
  var st = post({{type: "save", cells: cells, computed: compute()}});
  if (st.done && st.success) {{ msg.textContent = "Concluído!"; msg.className = "msg done"; }}
  else {{ msg.textContent = "Células ou totais incorretos. Confira os valores e clique em SALVAR de novo."; msg.className = "msg"; }}
}};
"""
    return _page(bench_title("spreadsheet"), body, f"var RUN = {json.dumps(run_id)};\n{COMMON_JS}\n{js}", nonce)


def _draw_page(run_id: str, nonce: str) -> str:
    palette = (
        '<button class="colorbtn sel" data-color="#111111" style="background:#111111;color:#ffffff">Preto</button>'
        '<button class="colorbtn" data-color="#f97316" style="background:#f97316">Laranja</button>'
        '<button class="colorbtn" data-color="#ec4899" style="background:#ec4899;color:#ffffff">Rosa</button>'
        '<button class="colorbtn" data-color="#ffffff" style="background:#ffffff">Branco</button>'
        '<button class="colorbtn" data-color="#2563eb" style="background:#2563eb;color:#ffffff">Azul</button>'
    )
    body = (
        '<div class="wrap"><h1>Desenhe um gato</h1>'
        '<p class="inst">Desenhe à mão um gato no quadro branco usando arrastos do mouse, parecido com a '
        "referência: cabeça contornada, orelhas pontudas, olhos, nariz e pelo menos 2 bigodes de cada "
        "lado. Use pelo menos duas cores visíveis e clique em CONCLUIR.</p>"
        '<div class="draw">'
        f'<div class="ref"><div class="reflabel">Referência</div>{CAT_SVG}</div>'
        f'<div class="palette">{palette}<button class="linkbtn" id="clear">Limpar</button>'
        '<button class="action" id="finish">CONCLUIR</button></div>'
        f'<div class="canvasbox"><canvas id="cv" width="{DRAW_CANVAS_W}" height="{DRAW_CANVAS_H}"></canvas></div>'
        "</div>"
        '<div class="msg" id="msg" style="margin-top:8px"></div></div>'
    )
    js = f"""
var cv = document.getElementById("cv");
var ctx = cv.getContext("2d");
var msg = document.getElementById("msg");
var curColor = "#111111";
var BRUSH = {DRAW_BRUSH_WIDTH};
function clearCanvas() {{ ctx.fillStyle = "#ffffff"; ctx.fillRect(0, 0, cv.width, cv.height); }}
clearCanvas();
var drawing = false, points = [], lastPt = null, strokeColor = curColor;
function norm(e) {{
  var r = cv.getBoundingClientRect();
  var x = (e.clientX - r.left) / r.width;
  var y = (e.clientY - r.top) / r.height;
  return [Math.max(0, Math.min(1, x)), Math.max(0, Math.min(1, y))];
}}
function seg(a, b) {{
  ctx.strokeStyle = strokeColor; ctx.lineWidth = BRUSH; ctx.lineCap = "round"; ctx.lineJoin = "round";
  ctx.beginPath();
  ctx.moveTo(a[0] * cv.width, a[1] * cv.height);
  ctx.lineTo(b[0] * cv.width, b[1] * cv.height);
  ctx.stroke();
}}
cv.addEventListener("pointerdown", function(e) {{
  e.preventDefault();
  try {{ cv.setPointerCapture(e.pointerId); }} catch (err) {{}}
  drawing = true; strokeColor = curColor; points = [norm(e)]; lastPt = points[0];
}});
cv.addEventListener("pointermove", function(e) {{
  if (!drawing) return;
  var p = norm(e);
  if (points.length < 1500) points.push(p);
  seg(lastPt, p); lastPt = p;
}});
function endStroke(e) {{
  if (!drawing) return;
  drawing = false;
  if (points.length === 1) {{ points.push([points[0][0], points[0][1]]); }}
  post({{type: "stroke", color: strokeColor, width: BRUSH, points: points}});
  points = []; lastPt = null;
}}
cv.addEventListener("pointerup", endStroke);
cv.addEventListener("pointercancel", endStroke);
document.querySelectorAll(".colorbtn").forEach(function(b) {{
  b.onclick = function() {{
    curColor = b.dataset.color;
    document.querySelectorAll(".colorbtn").forEach(function(o) {{ o.classList.remove("sel"); }});
    b.classList.add("sel");
  }};
}});
document.getElementById("clear").onclick = function() {{
  clearCanvas(); points = []; drawing = false; post({{type: "clear"}});
  msg.textContent = ""; msg.className = "msg";
}};
document.getElementById("finish").onclick = function() {{
  var st = post({{type: "finish"}});
  if (st.done && st.success) {{
    try {{
      var dataUrl = cv.toDataURL("image/png");
      post({{type: "artifact", image_png: dataUrl}});
    }} catch (err) {{}}
    msg.textContent = "Concluído!"; msg.className = "msg done";
  }} else {{
    msg.textContent = "Ainda não passou — revise o desenho (cabeça, orelhas, olhos, nariz, bigodes e duas cores) e clique em CONCLUIR de novo.";
    msg.className = "msg";
  }}
}};
var st0 = getState();
if (st0.done && st0.success) {{ msg.textContent = "Concluído!"; msg.className = "msg done"; }}
"""
    return _page(bench_title("draw_cat"), body, f"var RUN = {json.dumps(run_id)};\n{COMMON_JS}\n{js}", nonce)


def _latency_page(run_id: str, nonce: str) -> str:
    btn_css = (
        "position:fixed;width:200px;height:80px;font-family:inherit;font-size:24px;font-weight:800;"
        "border-radius:12px;border:3px solid #0f172a;background:#fde68a;cursor:pointer;"
    )
    body = (
        '<h1 style="margin:14px 24px">Teste de latência do driver</h1>'
        '<p class="inst" style="margin:0 24px">Página usada pelo microbenchmark de driver '
        "(3 cliques + nova leitura de controles).</p>"
        f'<button id="b1" style="{btn_css}left:80px;top:160px">Botão 1</button>'
        f'<button id="b2" style="{btn_css}left:320px;top:160px">Botão 2</button>'
        f'<button id="b3" style="{btn_css}left:560px;top:160px">Botão 3</button>'
        '<div id="counter" style="position:fixed;left:80px;top:280px;font-size:26px;font-weight:800">'
        "Cliques: 0</div>"
    )
    js = """
var counter = document.getElementById("counter");
function show(st) { counter.textContent = "Cliques: " + (st.clicks || 0); }
["b1", "b2", "b3"].forEach(function(id) {
  document.getElementById(id).onclick = function() { show(post({type: "click"})); };
});
show(getState());
"""
    return _page(LATENCY_TITLE, body, f"var RUN = {json.dumps(run_id)};\n{COMMON_JS}\n{js}", nonce)


def render_page(task_id: str, run_id: str, nonce: str, view: str = "list") -> str:
    if task_id == "returns":
        return _returns_page(run_id, nonce)
    if task_id == "browser_editor":
        return _editor_page(run_id, nonce, view)
    if task_id == "spreadsheet":
        return _spreadsheet_page(run_id, nonce)
    if task_id == "draw_cat":
        return _draw_page(run_id, nonce)
    if task_id == "latency":
        return _latency_page(run_id, nonce)
    raise KeyError(task_id)


# ---------------------------------------------------------------------------
# Server-side state and grading
# ---------------------------------------------------------------------------

def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except Exception:
        return str(path)


def _safe_run_key(run_id: Any) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]", "", str(run_id or ""))[:64]
    return safe or uuid.uuid4().hex[:12]


def decode_png_data_url(
    data_url: Any, expected_w: int = DRAW_CANVAS_W, expected_h: int = DRAW_CANVAS_H,
) -> tuple[bytes | None, str]:
    """Validate and decode a canvas PNG data URL (format, size, IHDR dimensions)."""
    if not isinstance(data_url, str) or not data_url.strip():
        return None, "dataURL ausente"
    s = data_url.strip()
    prefix = "data:image/png;base64,"
    if not s.startswith(prefix):
        return None, "formato inválido (esperado data:image/png;base64,...)"
    if len(s) > DRAW_ARTIFACT_MAX_DATAURL:
        return None, "dataURL grande demais"
    b64 = s[len(prefix):]
    if not b64:
        return None, "base64 vazio"
    try:
        data = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        return None, "base64 inválido"
    if len(data) < DRAW_ARTIFACT_MIN_BYTES:
        return None, "PNG pequeno demais"
    if len(data) > DRAW_ARTIFACT_MAX_BYTES:
        return None, "PNG grande demais"
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None, "assinatura PNG inválida"
    if len(data) < 33 or data[12:16] != b"IHDR":
        return None, "chunk IHDR ausente"
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    if (width, height) != (expected_w, expected_h):
        return None, f"dimensões inesperadas {width}x{height} (esperado {expected_w}x{expected_h})"
    return data, ""


def save_png_artifact(artifacts_dir: Path, run_id: str, data: bytes) -> Path:
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    path = artifacts_dir / f"draw_cat_{_safe_run_key(run_id)}.png"
    path.write_bytes(data)
    return path


def render_strokes_png(
    strokes: Any, path: Path, width: int = DRAW_CANVAS_W, height: int = DRAW_CANVAS_H,
) -> Path | None:
    """Render saved normalized strokes to a PNG file with PIL (fallback when no canvas PNG)."""
    cleaned = _clean_strokes(strokes)
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    im = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    line_w = max(1, int(round(DRAW_BRUSH_WIDTH * width / DRAW_CANVAS_W)))
    for s in cleaned:
        color = s["color"]
        if not (isinstance(color, str) and len(color) == 7 and color.startswith("#")):
            color = "#111111"
        try:
            rgb = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
        except ValueError:
            rgb = (17, 17, 17)
        pts = [(p[0] * width, p[1] * height) for p in s["points"]]
        if len(pts) >= 2:
            try:
                draw.line(pts, fill=rgb, width=line_w, joint="curve")
            except TypeError:  # older Pillow without joint kwarg
                draw.line(pts, fill=rgb, width=line_w)
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, format="PNG")
    return path


def _sha256_file(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return ""


def save_run_artifacts(
    artifacts_dir: Path | None, *, task_id: str, run_id: str, result: dict[str, Any],
    snapshot: dict[str, Any] | None, strokes: Any = None,
) -> dict[str, Any]:
    """Write per-run JSON state sidecar; for draw_cat also PNG (fallback render) + strokes JSON."""
    if artifacts_dir is None:
        return {}
    artifacts_dir = Path(artifacts_dir)
    key = _safe_run_key(run_id)
    out: dict[str, Any] = {}
    try:
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        state_path = artifacts_dir / f"{task_id}_{key}.state.json"
        state_doc = {
            "task": task_id, "run_id": run_id, "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "success": bool(result.get("success")), "error": result.get("error") or "",
            "task_time_s": result.get("task_time_s"), "attempts": result.get("attempts"),
            "mistakes": result.get("mistakes"), "snapshot": snapshot or {},
        }
        state_path.write_text(json.dumps(state_doc, ensure_ascii=False, indent=2), encoding="utf-8")
        out["state_json"] = _display_path(state_path)
        out["state_json_sha256"] = _sha256_file(state_path)
    except Exception as exc:
        out["state_error"] = f"{type(exc).__name__}: {exc}"
    if task_id != "draw_cat":
        return out
    try:
        strokes_path = artifacts_dir / f"draw_cat_{key}.strokes.json"
        sidecar = {
            "task": "draw_cat", "run_id": run_id,
            "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "success": bool(result.get("success")), "timed_out": bool(result.get("timed_out")),
            "error": result.get("error") or "", "task_time_s": result.get("task_time_s"),
            "attempts": result.get("attempts"), "mistakes": result.get("mistakes"),
            "canvas": {"width": DRAW_CANVAS_W, "height": DRAW_CANVAS_H},
            "strokes": copy.deepcopy(strokes) if isinstance(strokes, list) else [],
            "rubric": (snapshot or {}).get("rubric"),
        }
        strokes_path.write_text(json.dumps(sidecar, ensure_ascii=False, indent=2), encoding="utf-8")
        out["strokes_json"] = _display_path(strokes_path)
        out["strokes_json_sha256"] = _sha256_file(strokes_path)
    except Exception as exc:
        out["strokes_error"] = f"{type(exc).__name__}: {exc}"
    try:
        png_snapshot_path = (snapshot or {}).get("artifact_path")
        png_path: Path | None = None
        if png_snapshot_path:
            candidate = Path(str(png_snapshot_path))
            if not candidate.is_absolute():
                candidate = ROOT / candidate
            if candidate.exists():
                png_path = candidate
                out["png_source"] = (snapshot or {}).get("artifact_source") or "canvas"
        if png_path is None:
            png_path = artifacts_dir / f"draw_cat_{key}.png"
            rendered = render_strokes_png(strokes, png_path)
            if rendered is not None:
                out["png_source"] = "rendered_from_strokes"
            else:
                out["png_error"] = "PIL indisponível para renderizar PNG"
        if png_path is not None and png_path.exists():
            out["png"] = _display_path(png_path)
            out["png_sha256"] = _sha256_file(png_path)
            out["png_bytes"] = png_path.stat().st_size
    except Exception as exc:
        out["png_error"] = f"{type(exc).__name__}: {exc}"
    return out


class BenchState:
    """Thread-safe per-run state on the local benchmark server."""

    def __init__(self, artifacts_dir: Path | None = None) -> None:
        self._lock = threading.Lock()
        self.runs: dict[str, dict[str, Any]] = {}
        self.artifacts_dir = Path(artifacts_dir) if artifacts_dir else None

    def new_run(self, task_id: str, meta: dict[str, Any] | None = None) -> str:
        rid = uuid.uuid4().hex[:12]
        with self._lock:
            r: dict[str, Any] = {
                "task": task_id, "events": [], "done": False, "done_at": None, "success": False,
                "ready": False, "ready_at": None, "attempts": 0, "mistakes": 0, "meta": meta or {},
            }
            if task_id == "returns":
                r["routing"] = {row["id"]: "" for row in RETURNS_ROWS}
            elif task_id == "browser_editor":
                r["editor"] = {k: "" for k in EDITOR_TARGET}
            elif task_id == "spreadsheet":
                r["cells"] = {k: "" for k in SPREADSHEET_EXPECTED_CELLS}
                r["computed"] = {}
            elif task_id == "draw_cat":
                r["strokes"] = []
                r["color"] = "#111111"
                r["artifact_path"] = None
                r["artifact_bytes"] = 0
                r["artifact_sha256"] = ""
                r["artifact_source"] = ""
                r["artifact_error"] = ""
            elif task_id == "latency":
                r["clicks"] = 0
            self.runs[rid] = r
        return rid

    def is_ready(self, rid: str) -> bool:
        with self._lock:
            r = self.runs.get(rid)
            return bool(r and r.get("ready"))

    def _snapshot_locked(self, r: dict[str, Any]) -> dict[str, Any]:
        out = {k: copy.deepcopy(v) for k, v in r.items() if k not in ("events", "meta", "strokes")}
        out["events"] = len(r["events"])
        out["attempts"] = int(r.get("attempts") or 0)
        out["mistakes"] = int(r.get("mistakes") or 0)
        if r["task"] == "draw_cat":
            out["strokes"] = len(r["strokes"])
            out["rubric"] = grade_draw(r["strokes"])
        return out

    def snapshot(self, rid: str) -> dict[str, Any]:
        with self._lock:
            r = self.runs.get(rid)
            if not r:
                return {}
            return self._snapshot_locked(r)

    def raw_strokes(self, rid: str) -> list[dict[str, Any]]:
        with self._lock:
            r = self.runs.get(rid)
            if not r or r.get("task") != "draw_cat":
                return []
            return copy.deepcopy(r.get("strokes") or [])

    def apply(self, rid: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            r = self.runs.get(rid)
            if not r:
                return {"error": "run desconhecido"}
            typ = str(payload.get("type") or "")
            now = time.time() * 1000.0
            event_data = {
                k: v for k, v in payload.items()
                if k not in ("run", "type", "image_png")
            }
            if typ == "artifact":
                event_data["image_png_chars"] = len(str(payload.get("image_png") or ""))
            r["events"].append({"t": now, "type": typ, "data": event_data})
            task_id = r["task"]
            extra: dict[str, Any] = {}
            if typ == "ready":
                if not r.get("ready_at"):
                    r["ready_at"] = now
                r["ready"] = True
            elif task_id == "latency":
                if typ == "click":
                    r["clicks"] = int(r.get("clicks") or 0) + 1
            elif task_id == "returns" and not r["done"]:
                if typ == "route":
                    row = str(payload.get("row") or "")
                    val = str(payload.get("value") or "")
                    if row in r["routing"] and val in ROUTE_LABELS:
                        r["routing"][row] = val
                elif typ == "save":
                    r["attempts"] += 1
                    g = grade_returns(r["routing"])
                    if g["ok"]:
                        r["done"] = True
                        r["done_at"] = now
                        r["success"] = True
                    else:
                        r["mistakes"] += 1
                    extra["just_saved"] = True
            elif task_id == "browser_editor" and not r["done"]:
                if typ == "save":
                    r["attempts"] += 1
                    vals = {k: str(payload.get(k) or "") for k in EDITOR_TARGET}
                    r["editor"] = vals
                    g = grade_editor(vals)
                    if g["ok"]:
                        r["done"] = True
                        r["done_at"] = now
                        r["success"] = True
                    else:
                        r["mistakes"] += 1
                    extra["just_saved"] = True
            elif task_id == "spreadsheet" and not r["done"]:
                if typ == "save":
                    r["attempts"] += 1
                    cells = payload.get("cells") if isinstance(payload.get("cells"), dict) else {}
                    computed = payload.get("computed") if isinstance(payload.get("computed"), dict) else {}
                    r["cells"] = {k: str(cells.get(k) or "") for k in SPREADSHEET_EXPECTED_CELLS}
                    r["computed"] = {k: computed.get(k) for k in SPREADSHEET_EXPECTED_TOTALS}
                    g = grade_spreadsheet(r["cells"], computed)
                    if g["ok"]:
                        r["done"] = True
                        r["done_at"] = now
                        r["success"] = True
                    else:
                        r["mistakes"] += 1
                    extra["just_saved"] = True
            elif task_id == "draw_cat":
                if typ == "artifact":
                    if not (r["done"] and r["success"]):
                        r["artifact_error"] = "tarefa não concluída"
                        extra["artifact_error"] = r["artifact_error"]
                    else:
                        data, err = decode_png_data_url(payload.get("image_png"))
                        if err:
                            r["artifact_error"] = err
                            extra["artifact_error"] = err
                        elif self.artifacts_dir is None:
                            r["artifact_error"] = "diretório de artefatos não configurado"
                            extra["artifact_error"] = r["artifact_error"]
                        else:
                            try:
                                path = save_png_artifact(self.artifacts_dir, rid, data or b"")
                                r["artifact_path"] = _display_path(path)
                                r["artifact_bytes"] = len(data or b"")
                                r["artifact_sha256"] = hashlib.sha256(data or b"").hexdigest()
                                r["artifact_source"] = "canvas"
                                r["artifact_error"] = ""
                                extra["artifact_saved"] = True
                            except Exception as exc:
                                r["artifact_error"] = f"{type(exc).__name__}: {exc}"
                                extra["artifact_error"] = r["artifact_error"]
                elif not r["done"]:
                    if typ == "stroke":
                        strokes = r["strokes"]
                        raw_pts = payload.get("points")
                        if len(strokes) < 600 and isinstance(raw_pts, list):
                            clean: list[list[float]] = []
                            for p in raw_pts[:1500]:
                                if isinstance(p, (list, tuple)) and len(p) >= 2:
                                    try:
                                        clean.append([round(float(p[0]), 4), round(float(p[1]), 4)])
                                    except (TypeError, ValueError):
                                        continue
                            if len(clean) >= 2:
                                strokes.append({
                                    "color": str(payload.get("color") or "#111111")[:20],
                                    "width": DRAW_BRUSH_WIDTH, "points": clean,
                                })
                    elif typ == "clear":
                        r["strokes"] = []
                        r["artifact_path"] = None
                        r["artifact_bytes"] = 0
                        r["artifact_sha256"] = ""
                        r["artifact_source"] = ""
                        r["artifact_error"] = ""
                    elif typ == "color":
                        r["color"] = str(payload.get("color") or "#111111")[:20]
                    elif typ == "finish":
                        r["attempts"] += 1
                        if grade_draw(r["strokes"])["passed"]:
                            r["done"] = True
                            r["done_at"] = now
                            r["success"] = True
                        else:
                            r["mistakes"] += 1
                        extra["just_finished"] = True
            snap = self._snapshot_locked(r)
            snap.update(extra)
            return snap


class BenchServer:
    def __init__(self, artifacts_dir: Path | None = None) -> None:
        self.state = BenchState(artifacts_dir)
        self.artifacts_dir = Path(artifacts_dir) if artifacts_dir else None
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a: Any) -> None:
                pass

            def _send(self, code: int, body: bytes, ctype: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                if parsed.path.startswith("/task/"):
                    task_id = parsed.path[len("/task/"):].strip("/")
                    rid = (qs.get("run") or [""])[0]
                    run = outer.state.runs.get(rid)
                    if task_id not in TASKS or not run or run.get("task") != task_id:
                        self._send(404, b"not found", "text/plain")
                        return
                    view = (qs.get("view") or ["list"])[0]
                    nonce = uuid.uuid4().hex[:8]
                    html = render_page(task_id, rid, nonce, view=view).encode("utf-8")
                    self._send(200, html, "text/html; charset=utf-8")
                    return
                if parsed.path == "/latency":
                    rid = (qs.get("run") or [""])[0]
                    run = outer.state.runs.get(rid)
                    if not run or run.get("task") != "latency":
                        self._send(404, b"not found", "text/plain")
                        return
                    nonce = uuid.uuid4().hex[:8]
                    html = render_page("latency", rid, nonce).encode("utf-8")
                    self._send(200, html, "text/html; charset=utf-8")
                    return
                if parsed.path == "/api/state":
                    rid = (qs.get("run") or [""])[0]
                    snap = outer.state.snapshot(rid)
                    self._send(200, json.dumps(snap, ensure_ascii=False).encode("utf-8"),
                               "application/json; charset=utf-8")
                    return
                if parsed.path == "/favicon.ico":
                    self._send(204, b"", "image/x-icon")
                    return
                self._send(404, b"not found", "text/plain")

            def do_POST(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path != "/api/event":
                    self._send(404, b"not found", "text/plain")
                    return
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    payload = json.loads(self.rfile.read(n).decode("utf-8"))
                except Exception:
                    self._send(400, b"bad json", "text/plain")
                    return
                res = outer.state.apply(str(payload.get("run") or ""), payload)
                self._send(200, json.dumps(res, ensure_ascii=False).encode("utf-8"),
                           "application/json; charset=utf-8")

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="hermes-cu-bench-http", daemon=True)
        self.thread.start()

    def url(self, task_id: str, rid: str) -> str:
        return f"http://127.0.0.1:{self.port}/task/{task_id}?run={rid}"

    def latency_url(self, rid: str) -> str:
        return f"http://127.0.0.1:{self.port}/latency?run={rid}"

    def wait_ready(self, run_id: str, timeout_s: float = 10.0, poll_s: float = 0.05) -> bool:
        deadline = time.monotonic() + max(0.0, float(timeout_s))
        step = max(0.005, float(poll_s))
        while True:
            if self.state.is_ready(run_id):
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(step, remaining))

    def close(self) -> None:
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# OpenCode event parsing and DB metrics (model calls, tool calls, tokens, cost)
# ---------------------------------------------------------------------------

def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def parse_opencode_events(stdout: str) -> dict[str, Any]:
    """Parse `opencode run --format json` NDJSON lines for model/tool calls, tokens and cost."""
    out: dict[str, Any] = {
        "session_id": "", "events": 0, "model_calls": 0, "tool_calls": 0, "tools": [],
        "tokens": {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0},
        "cost": 0.0, "cost_found": False, "text_chars": 0, "errors": [],
    }
    for line in (stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        if not isinstance(ev, dict):
            continue
        out["events"] += 1
        props = ev.get("properties") if isinstance(ev.get("properties"), dict) else {}
        part = ev.get("part") if isinstance(ev.get("part"), dict) else {}
        sid = (ev.get("sessionID") or ev.get("sessionId") or props.get("sessionID")
               or props.get("sessionId") or part.get("sessionID") or part.get("sessionId"))
        if sid:
            out["session_id"] = str(sid)
        typ = str(ev.get("type") or "").replace("-", "_")
        ptyp = str(part.get("type") or "").replace("-", "_")
        if typ in ("tool_use", "tool") or ptyp == "tool":
            out["tool_calls"] += 1
            tool = part.get("tool") or ev.get("tool") or part.get("name") or "?"
            out["tools"].append(str(tool))
        elif typ == "step_finish" or ptyp == "step_finish":
            out["model_calls"] += 1
            tok = part.get("tokens") if isinstance(part.get("tokens"), dict) else ev.get("tokens")
            if isinstance(tok, dict):
                cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {}
                out["tokens"]["input"] += _as_int(tok.get("input"))
                out["tokens"]["output"] += _as_int(tok.get("output"))
                out["tokens"]["reasoning"] += _as_int(tok.get("reasoning"))
                out["tokens"]["cache_read"] += _as_int(cache.get("read", tok.get("cache_read")))
                out["tokens"]["cache_write"] += _as_int(cache.get("write", tok.get("cache_write")))
            cost = part.get("cost", ev.get("cost"))
            if cost is not None:
                try:
                    out["cost"] += float(cost)
                    out["cost_found"] = True
                except (TypeError, ValueError):
                    pass
        elif typ == "text" or ptyp == "text":
            out["text_chars"] += len(str(part.get("text") or ev.get("text") or ""))
        elif typ == "error" or ptyp == "error" or ev.get("error"):
            err = ev.get("error") or part.get("error") or ""
            out["errors"].append(str(err)[:200])
    out["cost"] = round(out["cost"], 6)
    return out


def db_metrics(db_path: Path | None, session_id: str | None, workdir: str) -> dict[str, Any]:
    """Read-only: model calls, tool calls/names and cost from OpenCode's SQLite store."""
    out: dict[str, Any] = {
        "session_id": session_id or "", "model_calls": 0, "tool_calls": 0, "tools": [],
        "cost_usd": 0.0, "cost_found": False,
    }
    if db_path is None or not db_path.exists():
        return out
    con = None
    try:
        con = sqlite3.connect(f"file:{str(db_path).replace(os.sep, '/')}?mode=ro", uri=True, timeout=5)
        con.row_factory = sqlite3.Row
        cur = con.cursor()
        sid = session_id or ""
        if not sid:
            for wd in (workdir, str(Path(workdir)), workdir.replace("\\", "/")):
                rows = cur.execute(
                    "select id from session where directory=? order by time_created desc limit 1", (wd,)
                ).fetchall()
                if rows:
                    sid = str(rows[0]["id"])
                    break
            out["session_id"] = sid
        if not sid:
            return out
        msgs = cur.execute(
            "select id, data from message where session_id=? order by time_created", (sid,)
        ).fetchall()
        for m in msgs:
            try:
                md = json.loads(m["data"])
            except Exception:
                continue
            if md.get("role") != "assistant":
                continue
            out["model_calls"] += 1
            cost = md.get("cost")
            if cost is not None:
                try:
                    out["cost_usd"] += float(cost)
                    out["cost_found"] = True
                except (TypeError, ValueError):
                    pass
            parts = cur.execute(
                "select data from part where message_id=? order by time_created", (m["id"],)
            ).fetchall()
            for pr in parts:
                try:
                    pd = json.loads(pr["data"])
                except Exception:
                    continue
                if pd.get("type") == "tool":
                    out["tool_calls"] += 1
                    out["tools"].append(str(pd.get("tool") or "?"))
        out["cost_usd"] = round(out["cost_usd"], 6)
        return out
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# One benchmark run (real OpenCode engine + bemtevi plugin against the local app)
# ---------------------------------------------------------------------------

def run_one(
    *, server: BenchServer, task_id: str, trial: int, browser: str, monitor: dict[str, Any],
    root: Path, opencode_exe: str, profile: str, profile_info: dict[str, Any],
    db_path: Path | None, timeout_s: float, artifacts_dir: Path | None = None,
) -> dict[str, Any]:
    from bemtevi.core.proctree import kill_tree

    rid = server.state.new_run(task_id, {"trial": trial, "profile": profile})
    key = f"{task_id}-t{trial}"
    win_dir = root / "browser" / key
    workdir = root / "work" / key
    workdir.mkdir(parents=True, exist_ok=True)
    goal = TASKS[task_id]["goal"]
    env = rb.build_engine_env(profile, profile_info["engine_base"])
    paint_mode = task_id == "draw_cat"
    paint = None
    paint_meta: dict[str, Any] | None = None
    result: dict[str, Any] = {
        "task": task_id, "trial": trial, "profile": profile,
        "runner": "microsoft-paint" if paint_mode else "browser-local-html",
        "success": False, "timed_out": False,
        "task_time_s": None, "engine_s": None, "steps": 0, "model_calls": 0, "tool_calls": 0,
        "tools": [], "action_response_ms": [], "ttft_ms": [], "reasoning_ms": [], "tool_ms": [],
        "first_action_ms": None, "tokens": {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0,
                                            "cache_write": 0},
        "context_end_tokens": 0, "cost_usd": None, "error": "", "session_id": "",
        "page_ready": False, "window_foreground_at_start": False, "preobserve": False,
        "preobs_capture_ms": None, "attempts": 0, "mistakes": 0, "rubric": None,
        "artifact_path": None, "artifacts": {},
        "timeout_s": timeout_s, "events": {}, "step_rows": [],
    }

    def _harvest_paint() -> dict[str, Any] | None:
        nonlocal paint_meta
        if paint is None:
            return None
        if paint_meta is not None:
            return paint_meta
        try:
            meta = paint.collect(
                artifacts_dir=Path(artifacts_dir) if artifacts_dir else None,
                name=f"draw_cat_{_safe_run_key(rid)}",
            )
        except Exception as exc:
            meta = {
                "ok": False, "passed": False, "grade": None, "artifacts": {},
                "error": f"{type(exc).__name__}: {exc}", "missing": [],
            }
        paint_meta = meta
        result["rubric"] = meta.get("grade")
        arts = {str(k): str(v) for k, v in (meta.get("artifacts") or {}).items()}
        result["artifacts"] = arts
        ap = meta.get("artifact_path")
        result["artifact_path"] = _display_path(Path(ap)) if ap else None
        if meta.get("screenshot_path"):
            result["screenshot_path"] = _display_path(Path(str(meta["screenshot_path"])))
        result["artifact_saved"] = meta.get("saved")
        result["artifact_blank_unchanged"] = meta.get("blank_unchanged")
        result["artifact_bytes"] = meta.get("bytes")
        result["artifact_sha256"] = meta.get("sha256")
        result["artifact_error"] = meta.get("error") or ""
        result["paint_passed"] = bool(meta.get("passed"))
        if meta.get("save_attempt"):
            result["paint_save_attempt"] = meta.get("save_attempt")
        return paint_meta

    def _record_artifacts() -> None:
        if paint_mode:
            return
        try:
            snap_final = server.state.snapshot(rid)
            raw = server.state.raw_strokes(rid) if task_id == "draw_cat" else None
            arts = save_run_artifacts(
                artifacts_dir, task_id=task_id, run_id=rid, result=result,
                snapshot=snap_final, strokes=raw,
            )
            result["artifacts"] = arts
            if task_id == "draw_cat":
                result["artifact_path"] = (snap_final or {}).get("artifact_path") or arts.get("png")
        except Exception as exc:
            result["artifacts"] = {"error": f"{type(exc).__name__}: {exc}"}

    window = None
    if paint_mode:
        paint = pct.PaintCatSession(
            workdir=workdir,
            artifacts_dir=Path(artifacts_dir) if artifacts_dir else None,
            monitor=monitor,
        )
        try:
            paint.start()
        except Exception as exc:
            result["error"] = f"janela do Paint não abriu: {type(exc).__name__}: {exc}"
            result["paint_error"] = str(exc)
            result["paint_session"] = paint.describe()
            _harvest_paint()
            return result
        window = paint
        result["page_ready"] = True
        fg_ok = bool(paint.ensure_foreground(timeout_s=2.0))
        result["window_foreground_at_start"] = fg_ok
        result["paint_session"] = paint.describe()
        if not fg_ok:
            result["error"] = "janela do Paint não ficou em primeiro plano"
            _harvest_paint()
            return result
    else:
        window = rb.BenchWindow(
            browser, server.url(task_id, rid), win_dir, monitor, expected_title=bench_title(task_id),
        )
        if not window.open():
            result["error"] = "janela do benchmark não abriu"
            open_error = str(getattr(window, "error", "") or "")
            if open_error:
                result["open_error"] = open_error
            window.close()
            _record_artifacts()
            return result

        ready = server.wait_ready(rid, timeout_s=rb.PAGE_READY_TIMEOUT_S, poll_s=rb.PAGE_READY_POLL_S)
        result["page_ready"] = bool(ready)
        fg_ok = False
        if ready:
            browser_proc = getattr(window, "proc", None)
            if browser_proc is None or browser_proc.poll() is None:
                fg_ok = bool(window.ensure_foreground(timeout_s=2.0))
        result["window_foreground_at_start"] = fg_ok
        if not ready or not fg_ok:
            result["error"] = "janela do benchmark não ficou pronta/em primeiro plano"
            window.close()
            _record_artifacts()
            return result

    launch_wall = time.time() * 1000.0
    from bemtevi.engines import bemtevi_mode_prompt

    prompt = bemtevi_mode_prompt(goal)
    files: list[str] | None = None
    try:
        from bemtevi.core.desktop import WindowsDesktop

        t_obs = time.perf_counter()
        desk = profile_info.get("_desktop")
        if desk is None:
            desk = WindowsDesktop(max_width=1280, max_elements=120, quality=72, cursor=True)
            profile_info["_desktop"] = desk
        obs = desk.observe(private=False, include_image=True, include_elements=True,
                           max_width=1280, max_elements=120)
        result["preobs_capture_ms"] = round((time.perf_counter() - t_obs) * 1000.0, 1)
        if obs.image and obs.text_summary():
            preobs_path = workdir / "preobs.jpg"
            preobs_path.write_bytes(obs.image)
            files = [str(preobs_path)]
            prompt = bemtevi_mode_prompt(goal, initial_obs=obs.text_summary())
            result["preobserve"] = True
    except Exception as exc:
        result["preobs_error"] = f"{type(exc).__name__}: {exc}"
    cmd = rb.build_engine_cmd(opencode_exe, profile, prompt, workdir, files=files)

    stop_focus = threading.Event()
    lost_window = threading.Event()

    def _focus_keeper() -> None:
        try:
            from bemtevi.core import windows

            while not stop_focus.wait(0.2):
                try:
                    if paint is not None:
                        if not paint.alive():
                            return
                        fg = windows.foreground_window()
                        if fg is None or int(fg.hwnd) == int(paint.hwnd):
                            continue
                        try:
                            same_paint = int(windows.window_pid(fg.hwnd)) == int(paint.pid)
                        except Exception:
                            same_paint = False
                        if not same_paint:
                            paint.ensure_foreground(timeout_s=1.2)
                        continue
                    if not window.hwnd:
                        return
                    fg = windows.foreground_window()
                    if fg is None or int(fg.hwnd) == int(window.hwnd):
                        continue
                    try:
                        same_browser = windows.window_pid(fg.hwnd) == windows.window_pid(window.hwnd)
                    except Exception:
                        same_browser = False
                    if not same_browser:
                        windows.bring_to_front(window.hwnd, wait_s=0.4)
                except Exception:
                    pass
        except Exception:
            pass

    keeper = threading.Thread(target=_focus_keeper, name="hermes-cu-focus", daemon=True)
    keeper.start()
    watcher: threading.Thread | None = None
    stdout = stderr = ""
    timed_out = False
    t0 = time.perf_counter()
    try:
        try:
            proc = subprocess.Popen(
                cmd, cwd=str(workdir), env=env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                encoding="utf-8", errors="replace",
            )
        except Exception as exc:
            result["error"] = f"falha ao iniciar engine: {type(exc).__name__}: {exc}"
            if paint_mode:
                _harvest_paint()
            _record_artifacts()
            return result

        def _window_watch() -> None:
            try:
                from bemtevi.core import windows

                gone_for = 0.0
                while not stop_focus.wait(rb.WINDOW_WATCH_POLL_S):
                    try:
                        if paint is not None:
                            live = paint.hwnd if paint.alive() else 0
                        else:
                            ws = windows.list_windows(limit=60)
                            pids, _reliable = window._tree_pids()
                            root_pid = int(window.proc.pid) if window.proc is not None else 0
                            live = rb.bench_window_alive(
                                ws, window.hwnd, window.expected_title, tree_pids=pids, root_pid=root_pid,
                                pid_of=getattr(windows, "window_pid", None),
                            )
                    except Exception:
                        gone_for = 0.0
                        continue
                    if live:
                        if paint is None and int(live) != int(window.hwnd or 0):
                            window.hwnd = int(live)
                        gone_for = 0.0
                        continue
                    gone_for += rb.WINDOW_WATCH_POLL_S
                    if gone_for >= rb.WINDOW_LOST_GRACE_S:
                        lost_window.set()
                        try:
                            kill_tree(int(proc.pid))
                        except Exception:
                            pass
                        return
            except Exception:
                pass

        watcher = threading.Thread(target=_window_watch, name="hermes-cu-watch", daemon=True)
        watcher.start()
        try:
            stdout, stderr = proc.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            try:
                kill_tree(int(proc.pid))
            except Exception:
                pass
            try:
                out, err = proc.communicate(timeout=10)
                stdout, stderr = out or "", err or ""
            except Exception:
                stdout = exc.output if isinstance(exc.output, str) else ""
                stderr = exc.stderr if isinstance(exc.stderr, str) else ""
                try:
                    proc.kill()
                except Exception:
                    pass
        engine_s = time.perf_counter() - t0
        result["timed_out"] = timed_out
        result["engine_s"] = round(engine_s, 2)
        if paint_mode:
            time.sleep(0.25)
            meta = _harvest_paint() or {}
            saved_ok = bool(meta.get("saved"))
            result["success"] = bool(meta.get("passed")) and saved_ok and not timed_out \
                and not lost_window.is_set()
            result["attempts"] = 1
            result["mistakes"] = 0 if result["success"] else 1
            if saved_ok:
                try:
                    dt = float(paint.blank_path.stat().st_mtime) - (launch_wall / 1000.0)
                    if dt <= 0.0 or dt > engine_s + 2.0:
                        dt = engine_s
                    result["task_time_s"] = round(dt, 2)
                except Exception:
                    result["task_time_s"] = round(engine_s, 2)
            else:
                result["task_time_s"] = None
        else:
            time.sleep(0.35)
            snap = server.state.snapshot(rid)
            result["success"] = bool(snap.get("done") and snap.get("success"))
            if snap.get("done_at"):
                result["task_time_s"] = round((float(snap["done_at"]) - launch_wall) / 1000.0, 2)
            result["attempts"] = int(snap.get("attempts") or 0)
            result["mistakes"] = int(snap.get("mistakes") or 0)

        events = parse_opencode_events(stdout)
        result["events"] = {
            "events": events["events"], "model_calls": events["model_calls"],
            "tool_calls": events["tool_calls"], "tools": events["tools"],
            "cost": events["cost"], "cost_found": events["cost_found"],
            "text_chars": events["text_chars"], "errors": events["errors"],
        }
        sid = events["session_id"] or rb._extract_session_id(stdout)
        timing = rb.session_metrics(db_path, sid, str(workdir), launch_ms=launch_wall)
        dbm = db_metrics(db_path, sid, str(workdir))
        result["session_id"] = timing.get("session_id") or sid or dbm.get("session_id") or ""
        result["steps"] = int(timing.get("steps") or 0) or int(dbm.get("model_calls") or 0)
        result["model_calls"] = int(dbm.get("model_calls") or 0) or int(events["model_calls"] or 0) \
            or int(timing.get("steps") or 0)
        result["tool_calls"] = int(events["tool_calls"] or 0) or int(dbm.get("tool_calls") or 0) \
            or int(timing.get("tool_calls") or 0)
        result["tools"] = list(events["tools"] or dbm.get("tools") or [])
        tok = timing.get("tokens") or {}
        if any(int(tok.get(k) or 0) for k in tok):
            result["tokens"] = tok
        else:
            result["tokens"] = events["tokens"]
        if dbm.get("cost_found"):
            result["cost_usd"] = dbm.get("cost_usd")
        elif events.get("cost_found"):
            result["cost_usd"] = events["cost"]
        for k in ("action_response_ms", "ttft_ms", "reasoning_ms", "tool_ms", "first_action_ms",
                  "context_end_tokens", "step_rows"):
            result[k] = timing.get(k, result.get(k))
        if not result["success"]:
            if timed_out:
                result["error"] = f"timeout de {timeout_s:.0f}s"
            elif lost_window.is_set():
                result["error"] = "janela do benchmark sumiu durante a execução"
            elif paint_mode:
                meta_err = str(result.get("artifact_error") or "")
                if meta_err:
                    result["error"] = meta_err[:300]
                elif isinstance(result.get("rubric"), dict) and result["rubric"].get("missing"):
                    result["error"] = "desenho não passou na rubrica: " + ", ".join(
                        result["rubric"].get("missing") or []
                    )
                else:
                    result["error"] = "desenho não concluído/salvo no Paint"
            else:
                tail = (stderr or stdout or "").strip().splitlines()[-3:]
                result["error"] = "tarefa não concluída" + (f" ({' | '.join(tail)[:220]})" if tail else "")
        result["returncode"] = proc.returncode
        _record_artifacts()
    finally:
        stop_focus.set()
        for t in (keeper, watcher):
            if t is None:
                continue
            try:
                t.join(timeout=1.5)
            except Exception:
                pass
        if paint is not None:
            if paint_meta is None:
                _harvest_paint()
            try:
                result["paint_cleanup"] = paint.close()
            except Exception as exc:
                result["paint_cleanup"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        elif window is not None:
            window.close()
    return result


# ---------------------------------------------------------------------------
# Driver latency microbenchmark (our in-process Executor click path + UIA re-read)
# ---------------------------------------------------------------------------

def _yellow_button_centers(image_bytes: bytes, image_size: tuple[int, int], n: int = 3) -> list[tuple[float, float]]:
    """Find the centers of the n yellow latency-page buttons in a screenshot (image coordinates)."""
    if not image_bytes:
        return []
    try:
        import io

        from PIL import Image

        im = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    except Exception:
        return []
    w, h = im.size
    if image_size and tuple(image_size) != (w, h):
        return []
    px = im.load()
    cols: dict[int, list[int]] = {}
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            if r > 220 and g > 190 and b < 190 and (r - b) > 60:
                cols.setdefault(x, []).append(y)
    xs = sorted(cols)
    clusters: list[list[int]] = []
    for x in xs:
        if clusters and x - clusters[-1][-1] <= 4:
            clusters[-1].append(x)
        else:
            clusters.append([x])
    centers: list[tuple[float, float]] = []
    min_width = max(20, int(w * 0.03))
    for cl in clusters:
        if len(cl) < min_width:
            continue
        ys = [y for x in cl for y in cols[x]]
        centers.append(((cl[0] + cl[-1]) / 2.0, (min(ys) + max(ys)) / 2.0))
    centers.sort(key=lambda p: p[0])
    return centers[:n]


def driver_latency_micro(
    browser: str, monitor: dict[str, Any], root: Path, samples: int = 6,
) -> dict[str, Any]:
    """Median of [3 foreground Executor clicks (#N) + 1 fresh UIA observe] over N samples.

    This is our own driver-path metric (in-process, no MCP, no model, no end-to-end), not a
    reproduction of Hermes' backend JSON timing.
    """
    out: dict[str, Any] = {
        "kind": "our_driver_latency_microbench",
        "description": (
            "bemtevi Executor: 3 foreground clicks on Botão 1/2/3 (located in a screenshot) + 1 fresh "
            "WindowsDesktop.observe(include_elements=True) re-read of window controls; "
            "in-process, no model/MCP/end-to-end. Not comparable to Hermes' backend JSON numbers."
        ),
        "samples_requested": samples, "samples_ms": [], "clicks_ms": [], "reread_ms": [],
        "total_ms_p50": None, "clicks_ms_p50": None, "reread_ms_p50": None,
        "clicks_verified": 0, "clicks_expected": 0, "controls_seen": [], "error": "",
    }
    server = BenchServer()
    window = None
    try:
        rid = server.state.new_run("latency")
        window = rb.BenchWindow(
            browser, server.latency_url(rid), root / "browser" / "latency", monitor,
            expected_title=LATENCY_TITLE,
        )
        if not window.open():
            out["error"] = "janela de latência não abriu: " + str(getattr(window, "error", "") or "")
            return out
        if not server.wait_ready(rid, timeout_s=rb.PAGE_READY_TIMEOUT_S):
            out["error"] = "página de latência não carregou"
            return out
        if not window.ensure_foreground(timeout_s=2.0):
            out["error"] = "janela de latência não ficou em primeiro plano"
            return out

        from bemtevi.config import Config
        from bemtevi.core.desktop import WindowsDesktop
        from bemtevi.core.executor import Executor
        from bemtevi.core.grammar import parse_line
        from bemtevi.core.policy import PolicyEngine
        from bemtevi.core.types import Mode

        cfg = Config.load()
        desk = WindowsDesktop(max_width=1280, max_elements=120, quality=72, cursor=True)
        executor = Executor(desk, PolicyEngine(cfg), cfg)

        def _observe(*, image: bool = False) -> Any:
            return desk.observe(private=False, include_image=image, include_elements=True,
                                max_width=1280, max_elements=120)

        # HTML buttons are not exposed in Brave's UIA tree by default (same reason the agent clicks
        # by screenshot coordinates), so locate the three yellow buttons in a screenshot once and
        # click their centers via image coordinates mapped through the fresh observation.
        centers: list[tuple[float, float]] = []
        obs_img = None
        for attempt in range(6):
            time.sleep(0.45 if attempt == 0 else 0.35)
            try:
                if not window.ensure_foreground(timeout_s=1.0):
                    continue
            except Exception:
                pass
            obs_img = _observe(image=True)
            centers = _yellow_button_centers(obs_img.image or b"", obs_img.image_size, n=3)
            if len(centers) >= 3:
                break
        out["buttons_found"] = len(centers)
        if len(centers) < 3 or obs_img is None:
            out["error"] = f"botões amarelos não encontrados na captura ({len(centers)}/3)"
            return out
        targets = [obs_img.map_to_screen(cx, cy) for cx, cy in centers]
        out["button_centers_screen"] = [[int(x), int(y)] for x, y in targets]
        obs = _observe()
        want = max(1, int(samples))
        retries = 0
        attempts = 0
        while len(out["samples_ms"]) < want and attempts < want * 3:
            attempts += 1
            if not window.ensure_foreground(timeout_s=1.5):
                out["error"] = "janela de latência perdeu o primeiro plano"
                break
            before = int(server.state.snapshot(rid).get("clicks") or 0)
            t0 = time.perf_counter()
            ok_all = True
            for sx, sy in targets:
                ix, iy = obs.map_to_image(float(sx), float(sy))
                _dec, res = executor.execute(
                    parse_line(f"click {int(ix)} {int(iy)}"), obs, Mode.AUTO, allow_confirm=True,
                )
                if not getattr(res, "ok", False):
                    ok_all = False
            t1 = time.perf_counter()
            obs2 = _observe()
            t2 = time.perf_counter()
            time.sleep(0.06)
            after = int(server.state.snapshot(rid).get("clicks") or 0)
            if not ok_all:
                out["error"] = "um clique do Executor falhou"
                break
            if after - before != 3:
                # focus was stolen or a click missed (e.g. another benchmark on the desktop): retry sample
                retries += 1
                obs = obs2
                time.sleep(0.2)
                continue
            out["error"] = ""
            out["samples_ms"].append(round((t2 - t0) * 1000.0, 1))
            out["clicks_ms"].append(round((t1 - t0) * 1000.0, 1))
            out["reread_ms"].append(round((t2 - t1) * 1000.0, 1))
            out["controls_seen"].append(len(getattr(obs2, "elements", []) or []))
            obs = obs2
            time.sleep(0.15)
        out["retries"] = retries
        out["clicks_expected"] = 3 * len(out["samples_ms"])
        out["clicks_verified"] = int(server.state.snapshot(rid).get("clicks") or 0)
        if out["samples_ms"]:
            out["total_ms_p50"] = rb._pct(out["samples_ms"], 0.5)
            out["clicks_ms_p50"] = rb._pct(out["clicks_ms"], 0.5)
            out["reread_ms_p50"] = rb._pct(out["reread_ms"], 0.5)
        return out
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out
    finally:
        if window is not None:
            try:
                window.close()
            except Exception:
                pass
        server.close()


# ---------------------------------------------------------------------------
# Summary, markdown, CLI
# ---------------------------------------------------------------------------

def _fmt_cost(cost: Any) -> str:
    return f"${float(cost):.4f}" if cost is not None else "n/d"


OFFICE_TASK_IDS: tuple[str, ...] = ("returns", "browser_editor", "spreadsheet")


def office_total_summary(runs: list[dict[str, Any]], task_ids: list[str]) -> dict[str, Any] | None:
    """N-aware office totals: aggregate full trial totals, never sum per-task p50s across trials."""
    ids = [t for t in OFFICE_TASK_IDS if t in task_ids]
    if not ids:
        return None
    trials = sorted({int(r.get("trial") or 0) for r in runs if r.get("task") in ids})
    totals: list[float] = []
    costs: list[float] = []
    runs_n = 0
    successes = 0
    timeouts = 0
    errors = 0
    for tr in trials:
        rs = [r for r in runs if r.get("task") in ids and int(r.get("trial") or 0) == tr]
        runs_n += len(rs)
        successes += sum(1 for r in rs if r.get("success"))
        timeouts += sum(1 for r in rs if r.get("timed_out"))
        errors += sum(1 for r in rs if r.get("error"))
        if rs and all(r.get("success") and r.get("task_time_s") is not None for r in rs):
            totals.append(sum(float(r["task_time_s"]) for r in rs))
            cs = [r.get("cost_usd") for r in rs]
            if all(c is not None for c in cs):
                costs.append(sum(float(c) for c in cs))
    return {
        "task_ids": ids,
        "tasks_missing": [t for t in OFFICE_TASK_IDS if t not in task_ids],
        "trials": len(trials),
        "runs": runs_n,
        "successes": successes,
        "timeouts": timeouts,
        "errors": errors,
        "complete_trials": len(totals),
        "trial_totals_s": [round(v, 2) for v in totals],
        "time_sum_or_mean_s": round(statistics.fmean(totals), 1) if totals else None,
        "time_p50_s": round(statistics.median(totals), 1) if len(totals) > 1 else None,
        "time_n": len(totals),
        "trial_costs_usd": [round(v, 4) for v in costs],
        "cost_sum_or_mean_usd": round(statistics.fmean(costs), 4) if costs else None,
    }


def _summary(runs: list[dict[str, Any]], task_ids: list[str]) -> dict[str, Any]:
    def _agg(rs: list[dict[str, Any]]) -> dict[str, Any]:
        ok = [r for r in rs if r.get("success")]
        tok = {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0}
        for r in rs:
            t = r.get("tokens") or {}
            for k in tok:
                tok[k] += int(t.get(k) or 0)
        costs = [float(r["cost_usd"]) for r in rs if r.get("cost_usd") is not None]
        return {
            "runs": len(rs),
            "successes": len(ok),
            "timeouts": sum(1 for r in rs if r.get("timed_out")),
            "success_rate": round(len(ok) / len(rs), 3) if rs else None,
            "task_time_s": rb._stat_block([r["task_time_s"] for r in ok if r.get("task_time_s") is not None]),
            "task_time_all_s": rb._stat_block(
                [r["task_time_s"] for r in rs if r.get("task_time_s") is not None]
            ),
            "engine_s": rb._stat_block([r["engine_s"] for r in ok if r.get("engine_s") is not None]),
            "engine_s_all": rb._stat_block([r["engine_s"] for r in rs if r.get("engine_s") is not None]),
            "action_response_ms": rb._stat_block(
                [v for r in rs for v in (r.get("action_response_ms") or [])]
            ),
            "ttft_ms": rb._stat_block([v for r in rs for v in (r.get("ttft_ms") or [])]),
            "steps_mean": round(statistics.fmean([r["steps"] for r in rs]), 2) if rs else None,
            "model_calls_total": sum(int(r.get("model_calls") or 0) for r in rs),
            "model_calls_mean": round(statistics.fmean([r.get("model_calls") or 0 for r in rs]), 2) if rs else None,
            "tool_calls_total": sum(int(r.get("tool_calls") or 0) for r in rs),
            "tool_calls_mean": round(statistics.fmean([r.get("tool_calls") or 0 for r in rs]), 2) if rs else None,
            "tokens_total": tok,
            "cost_usd_total": round(sum(costs), 6) if costs else None,
            "cost_usd_mean": round(statistics.fmean(costs), 6) if costs else None,
            "context_end_tokens_p50": rb._pct(
                [r.get("context_end_tokens") for r in rs if r.get("context_end_tokens")], 0.5
            ),
        }

    per_task: dict[str, Any] = {}
    for t in task_ids:
        rs = [r for r in runs if r["task"] == t]
        entry = _agg(rs)
        entry["success_list"] = [bool(r.get("success")) for r in rs]
        entry["task_time_list"] = [r.get("task_time_s") for r in rs]
        entry["model_calls_list"] = [r.get("model_calls") for r in rs]
        entry["tool_calls_list"] = [r.get("tool_calls") for r in rs]
        entry["cost_list"] = [r.get("cost_usd") for r in rs]
        entry["rubric_list"] = [r.get("rubric") for r in rs if r.get("rubric")]
        entry["errors"] = [r.get("error") for r in rs if r.get("error")]
        per_task[t] = entry
    return {
        "overall": _agg(runs),
        "per_task": per_task,
        "office": office_total_summary(runs, task_ids),
    }


def _time_display(block: Any, unit: str = "s") -> str:
    """Show a single value for n=1; only call it p50 when n>1."""
    if not isinstance(block, dict) or not block.get("n"):
        return "—"
    n = int(block.get("n") or 0)
    val = block.get("p50")
    if n == 1:
        return f"{val}{unit} (n=1)"
    return f"{val}{unit} p50 (n={n})"


def render_markdown(payload: dict[str, Any]) -> str:
    """Human-readable summary (pt-BR) generated from the raw JSON."""
    s = payload.get("summary") or {}
    per = s.get("per_task") or {}
    env = payload.get("environment") or {}
    mon = env.get("monitor") or {}
    runs = payload.get("runs") or []
    bver = payload.get("benchmark_version") or "?"
    lines = [
        f"# Hermes CU Bench {payload.get('version')} · benchmark {bver} — {payload.get('date')}",
        "",
        f"Modelo: `{payload.get('model')}` · OpenCode {env.get('opencode', '?')} · "
        f"monitor {mon.get('width')}x{mon.get('height')} · tarefas {', '.join(per.keys())} · "
        f"trials {payload.get('trials')}",
        "",
        "## Hermes PR #173479 (publicado) x nosso espelho local",
        "",
        "| Tarefa | Hermes padrão (pub.) | Hermes PR #173479 (pub.) | Nosso (sucesso, tempo, chamadas modelo, custo) |",
        "|---|---:|---:|---|",
    ]
    hp = HERMES_PUBLISHED

    def _ours_cell(entry: dict[str, Any] | None) -> str:
        if not entry:
            return "—"
        t = entry.get("task_time_s") or {}
        tn = int(t.get("n") or 0)
        if tn == 0:
            t_txt = "—"
        elif tn == 1:
            t_txt = f"{t.get('p50')}s (n=1)"
        else:
            t_txt = f"{t.get('p50')}s p50 (n={tn})"
        cost_s = _fmt_cost(entry.get("cost_usd_mean"))
        extra = f" · {entry.get('timeouts')} timeout(s)" if entry.get("timeouts") else ""
        return (f"{entry.get('successes')}/{entry.get('runs')} · {t_txt} · "
                f"{entry.get('model_calls_mean')} chamadas · {cost_s}{extra}")

    off = s.get("office") or office_total_summary(runs, list(per.keys()))
    if off:
        if off.get("time_sum_or_mean_s") is None:
            t_txt = "—"
        elif off.get("time_n") == 1:
            t_txt = f"{off['time_sum_or_mean_s']}s (n=1)"
        else:
            t_txt = f"{off.get('time_p50_s')}s p50 (n={off.get('time_n')})"
        extra = f" · {off.get('timeouts')} timeout(s)" if off.get("timeouts") else ""
        ours_office = (
            f"{off.get('successes')}/{off.get('runs')} · {t_txt} · "
            f"{_fmt_cost(off.get('cost_sum_or_mean_usd'))}{extra}"
        )
    else:
        ours_office = "—"
    lines.append(
        f"| 3 escritório (total) | {hp['office_total']['standard']['time_s']}s / "
        f"${hp['office_total']['standard']['cost_usd']} | {hp['office_total']['updated']['time_s']}s / "
        f"${hp['office_total']['updated']['cost_usd']} | {ours_office} |"
    )
    for t in ("returns", "browser_editor", "spreadsheet", "draw_cat"):
        ref = hp["per_task"][t]
        ours = _ours_cell(per.get(t))
        lines.append(
            f"| {t} | {ref['standard']['time_s']}s / ${ref['standard']['cost_usd']} | "
            f"{ref['updated']['time_s']}s / ${ref['updated']['cost_usd']} | {ours} |"
        )
    lines += [
        "",
        "## Nosso resumo",
        "",
        "Tempo: valor único quando n=1; p50 somente quando n>1. Timeouts são contabilizados à parte.",
        "",
        "| Tarefa | Sucesso | Tempo (s) | Motor (s) | Chamadas modelo (média) | "
        "Ferramentas (média) | Passos (média) | Tokens (total) | Custo (média) | Timeouts |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for t, v in per.items():
        tok = v.get("tokens_total") or {}
        tok_total = sum(int(tok.get(k) or 0) for k in ("input", "output", "reasoning"))
        cost = v.get("cost_usd_mean")
        lines.append(
            f"| {t} | {v.get('successes')}/{v.get('runs')} | {_time_display(v.get('task_time_s'))} | "
            f"{_time_display(v.get('engine_s'))} | {v.get('model_calls_mean')} | "
            f"{v.get('tool_calls_mean')} | {v.get('steps_mean')} | {tok_total} | "
            f"{_fmt_cost(cost)} | {v.get('timeouts', 0)} |"
        )
    if off:
        lines += [
            "",
            "Totais de escritório por trial (só trials com todas as tarefas de escritório "
            "concluídas): "
            + (", ".join(f"{v:.1f}s" for v in off.get("trial_totals_s") or []) or "—"),
        ]
    lines += [
        "",
        "## Execuções",
        "",
        "| # | Tarefa | Trial | Sucesso | Tempo (s) | Motor (s) | Chamadas modelo | Ferramentas | "
        "Tokens (in/out/rea) | Custo | Erro |",
        "|---:|---|---:|---|---:|---:|---:|---:|---|---:|---|",
    ]
    for i, r in enumerate(runs, 1):
        tok = r.get("tokens") or {}
        cost = r.get("cost_usd")
        lines.append(
            f"| {i} | {r.get('task')} | {r.get('trial')} | {r.get('success')} | {r.get('task_time_s')} | "
            f"{r.get('engine_s')} | {r.get('model_calls')} | {r.get('tool_calls')} | "
            f"{tok.get('input', 0)}/{tok.get('output', 0)}/{tok.get('reasoning', 0)} | "
            f"{_fmt_cost(cost)} | {r.get('error') or ''} |"
        )
    art_rows = [(r, r.get("artifacts") or {}) for r in runs if r.get("artifacts")]
    if art_rows:
        lines += ["", "## Artefatos", ""]
        for r, a in art_rows:
            bits = []
            if a.get("png"):
                bits.append(f"PNG `{a['png']}`")
            if a.get("strokes_json"):
                bits.append(f"traços `{a['strokes_json']}`")
            if a.get("state_json"):
                bits.append(f"estado `{a['state_json']}`")
            lines.append(f"- {r.get('task')} t{r.get('trial')}: " + " · ".join(bits))
    micro = payload.get("micro_driver_latency") or {}
    if micro:
        lines += [
            "",
            "## Microbench de latência do nosso driver (não é ponta a ponta)",
            "",
            "| Métrica | Valor |",
            "|---|---:|",
            f"| 3 cliques + nova leitura UIA (p50 de {len(micro.get('samples_ms') or [])} amostras) | "
            f"{micro.get('total_ms_p50')} ms |",
            f"| Só os 3 cliques (p50) | {micro.get('clicks_ms_p50')} ms |",
            f"| Só a nova leitura de controles UIA (p50) | {micro.get('reread_ms_p50')} ms |",
            f"| Cliques verificados no servidor | {micro.get('clicks_verified')}/{micro.get('clicks_expected')} |",
            f"| Controles vistos por leitura | {micro.get('controls_seen')} |",
            f"| Erro | {micro.get('error') or ''} |",
        ]
    lines += ["", f"_{payload.get('notes', '')}_", ""]
    return "\n".join(lines)


DEFAULT_TASKS = "returns,browser_editor,spreadsheet,draw_cat"


def select_tasks(raw: str) -> list[str]:
    out: list[str] = []
    for t in str(raw or "").split(","):
        t = t.strip()
        if not t:
            continue
        if t == "all":
            for key in TASKS:
                if key not in out:
                    out.append(key)
        elif t in TASKS and t not in out:
            out.append(t)
    return out


def task_timeout(task_id: str, override_s: float) -> float:
    if override_s and override_s > 0:
        return float(override_s)
    return 360.0 if task_id == "draw_cat" else 180.0


def resolve_artifacts_dir(raw: str, out_path: Path | None = None) -> Path:
    """Resolve --artifacts-dir: explicit path relative to repo root, else <out>/artifacts or docs default."""
    raw_s = str(raw or "").strip()
    if raw_s:
        p = Path(raw_s).expanduser()
        return p if p.is_absolute() else (ROOT / p)
    if out_path is not None:
        return out_path.resolve().parent / "artifacts"
    return ROOT / "docs" / "benchmarks" / "artifacts"


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Hermes CU Bench v2 — espelho local das tarefas do Hermes Agent PR #173479"
    )
    ap.add_argument("--tasks", default=DEFAULT_TASKS,
                    help=f"tarefas separadas por vírgula: {','.join(TASKS)} (ou all)")
    ap.add_argument("--trials", type=int, default=1, help="repetições por tarefa (padrão 1)")
    ap.add_argument("--timeout", type=float, default=0.0,
                    help="timeout por execução em s (padrão 0 = por tarefa: 180s; draw_cat 360s)")
    ap.add_argument("--model", default="", help=f"spec do planejador (padrão {rb.FAST_PLANNER})")
    ap.add_argument("--out", default="", help="arquivo JSON de saída")
    ap.add_argument("--md", default="", help="arquivo Markdown de resumo (opcional)")
    ap.add_argument("--artifacts-dir", default="",
                    help="diretório de artefatos (padrão: docs/benchmarks/artifacts, ou "
                         "<dir do --out>/artifacts quando --out é informado)")
    ap.add_argument("--no-micro", action="store_true", help="pula o microbench de latência do driver")
    return ap


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    args = build_parser().parse_args(argv)
    args.tasks_list = select_tasks(args.tasks)
    args.model_spec = str(args.model or "").strip() or rb.FAST_PLANNER
    args.profile = "fast" if args.model_spec == rb.FAST_PLANNER else "after"
    if args.trials < 1:
        args.trials = 1
    return args


def _model_slug(spec: str) -> str:
    s = str(spec or "model").strip().replace(":", "-").replace("/", "-")
    return "".join(ch if ch.isalnum() or ch in ".-_" else "-" for ch in s).strip("-") or "model"


def task_grading_description(task_id: str) -> str:
    if task_id == "returns":
        return (
            f"server-side routing table == policy expected for all {len(RETURNS_ROWS)} rows "
            f"(tier/date/value exceptions, hoje={RETURNS_TODAY}) on SALVAR"
        )
    if task_id == "browser_editor":
        return (
            f"server-side editor fields match {EDITOR_TARGET['numero']} "
            "(Total = Subtotal - Desconto; normalized case/total) on SALVAR"
        )
    if task_id == "spreadsheet":
        return (
            f"{len(SPREADSHEET_EXPECTED_CELLS)} blank cells exact + JS-computed "
            f"{len(SPREADSHEET_ROWS)} row totals, subtotal, freight and grand total == expected on SALVAR"
        )
    if task_id == "draw_cat":
        return (
            f"real Microsoft Paint (mspaint.exe) raster rubric on the saved drawing.png "
            f"({pct.GRADER_NAME} {pct.RUBRIC_VERSION}): ink, head outline/fill, pointed ears, "
            "compact eyes, nose, >=2 lateral whiskers per side, >=2 meaningful non-white colors, "
            "layout; agent must save with Ctrl+S/Salvar; PNG + monitor screenshot artifacts"
        )
    return ""


def build_payload(
    *, runs: list[dict[str, Any]], task_ids: list[str], model_label: str, planner_spec: str,
    profile: str, trials: int, monitor: dict[str, Any], opencode_exe: str, browser: str,
    db_path: Path | None, t_start: float, micro: dict[str, Any] | None, error: str = "",
    artifacts_dir: Path | None = None,
) -> dict[str, Any]:
    import platform

    from bemtevi import __version__

    summary = _summary(runs, task_ids)
    payload: dict[str, Any] = {
        "benchmark": "bemtevi-hermes-cu-bench",
        "benchmark_version": BENCHMARK_VERSION,
        "schema_version": BENCHMARK_SCHEMA_VERSION,
        "version": __version__,
        "date": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "model": model_label,
        "planner_spec": planner_spec,
        "profile": profile,
        "trials": trials,
        "tasks": {
            t: {
                "title": TASKS[t]["title"], "goal": TASKS[t]["goal"],
                "app": TASKS[t].get("app", "local HTML app (browser --app window)"),
                "default_timeout_s": task_timeout(t, 0.0),
                "grading": task_grading_description(t),
            }
            for t in task_ids
        },
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "opencode": rb._engine_version(opencode_exe),
            "browser": os.path.basename(browser),
            "draw_cat_app": "mspaint.exe (Microsoft Paint, real Windows app; no browser)",
            "monitor": monitor,
            "opencode_db": str(db_path) if db_path else "",
            "artifacts_dir": _display_path(artifacts_dir) if artifacts_dir else "",
            "duration_s": round(time.time() - t_start, 1),
            "preobserve": True,
            "profile_note": (
                "OpenCode engine + bemtevi plugin with isolated XDG config, --variant low, "
                "prompt-time pre-observation attached (same as reflex_bench after/fast)"
            ),
        },
        "runs": runs,
        "summary": summary,
        "micro_driver_latency": micro,
        "hermes_published": HERMES_PUBLISHED,
        "error": error,
        "notes": (
            f"Hermes CU Bench {BENCHMARK_VERSION} (schema {BENCHMARK_SCHEMA_VERSION}). "
            "Espelho local das formas de tarefa do Hermes Agent PR #173479, NÃO comparação maçã-com-maçã: "
            "modelo (deepseek-v4.1-flash-fast vs gpt-6.3-astra low), harness (OpenCode + plugin bemtevi vs "
            "Hermes CLI com 17 toolsets), SO (Windows 11 vs Linux X11 privado), fixtures (app HTML local "
            "determinístico vs Excalidraw/Chrome/editor/Calc; draw_cat em Microsoft Paint real) e número de trials diferem. "
            "task_time_s = prompt/engine launch -> estado final (servidor local nas tarefas de escritório; "
            "PNG salvo pelo Paint no draw_cat); "
            "model_calls = respostas do assistente (SQLite do OpenCode; fallback eventos JSON); "
            "cost_usd = custo estimado do OpenCode (SQLite/eventos), quando disponível; "
            "o micro de driver é métrica interna do nosso Executor (3 cliques + re-leitura UIA), "
            "não latência de modelo nem ponta a ponta. "
            f"Driver: {HERMES_PUBLISHED['driver_note']}"
        ),
    }
    return payload


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    task_ids = args.tasks_list
    if not task_ids:
        print(f"nada para rodar (tarefas: {','.join(TASKS)} ou all)")
        return 2
    from bemtevi import __version__
    from bemtevi.config import Config
    from bemtevi.engines import find_exe as _find_exe

    opencode_exe = _find_exe("opencode") or ""
    if not opencode_exe:
        print("opencode CLI não encontrado no PATH")
        return 2
    browser = rb.find_browser()
    if not browser:
        print("navegador (Brave/Chrome/Edge) não encontrado")
        return 2
    _cfg = Config.load()
    planner_spec = args.model_spec
    profile = args.profile
    db_path = rb.find_opencode_db()
    out_path = Path(args.out) if args.out else (
        ROOT / "docs" / "benchmarks"
        / f"{time.strftime('%Y-%m-%d')}-hermes-cu-{_model_slug(planner_spec)}.json"
    )
    artifacts_dir = resolve_artifacts_dir(args.artifacts_dir, out_path)
    root = Path(tempfile.mkdtemp(prefix="bemtevi-hermes-cu-bench-"))
    server = BenchServer(artifacts_dir=artifacts_dir)
    monitor = rb.pick_bench_monitor()
    runs: list[dict[str, Any]] = []
    t_start = time.time()
    micro: dict[str, Any] | None = None
    error = ""
    model_label = planner_spec
    try:
        profile_info = rb.prepare_profile(profile, root, planner_spec)
        model_label = profile_info.get("model") or planner_spec
        print(f"Hermes CU Bench {__version__} ({BENCHMARK_VERSION}) · modelo {model_label} · "
              f"perfil {profile} · tarefas {task_ids} · trials {args.trials}")
        print(f"monitor do teste: {monitor.get('left')},{monitor.get('top')} "
              f"{monitor.get('width')}x{monitor.get('height')} · artefatos {_display_path(artifacts_dir)}")
        try:
            for trial in range(args.trials):
                for task_id in task_ids:
                    timeout_s = task_timeout(task_id, args.timeout)
                    print(f"[t{trial}] {task_id} (timeout {timeout_s:.0f}s) ...", end=" ", flush=True)
                    r = run_one(
                        server=server, task_id=task_id, trial=trial, browser=browser, monitor=monitor,
                        root=root, opencode_exe=opencode_exe, profile=profile,
                        profile_info=profile_info, db_path=db_path, timeout_s=timeout_s,
                        artifacts_dir=artifacts_dir,
                    )
                    runs.append(r)
                    cost = r.get("cost_usd")
                    print(
                        f"{'OK' if r['success'] else 'FALHOU'} · tarefa {r['task_time_s']}s · "
                        f"motor {r['engine_s']}s · chamadas {r['model_calls']} · ferramentas "
                        f"{r['tool_calls']} · custo {_fmt_cost(cost)} · "
                        f"erro {r['error'] or '-'}"
                    )
                    payload = build_payload(
                        runs=runs, task_ids=task_ids, model_label=model_label, planner_spec=planner_spec,
                        profile=profile, trials=args.trials, monitor=monitor, opencode_exe=opencode_exe,
                        browser=browser, db_path=db_path, t_start=t_start, micro=micro, error=error,
                        artifacts_dir=artifacts_dir,
                    )
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            if not args.no_micro:
                print("micro driver_latency (3 cliques + re-leitura UIA) ...", end=" ", flush=True)
                micro = driver_latency_micro(browser, monitor, root)
                print(f"p50 {micro.get('total_ms_p50')} ms · erro {micro.get('error') or '-'}")
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            print("\nERRO durante o benchmark:", error)
        payload = build_payload(
            runs=runs, task_ids=task_ids, model_label=model_label, planner_spec=planner_spec,
            profile=profile, trials=args.trials, monitor=monitor, opencode_exe=opencode_exe,
            browser=browser, db_path=db_path, t_start=t_start, micro=micro, error=error,
            artifacts_dir=artifacts_dir,
        )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        if args.md:
            md_path = Path(args.md)
            md_path.parent.mkdir(parents=True, exist_ok=True)
            md_path.write_text(render_markdown(payload), encoding="utf-8")
        _print_summary(payload)
        print(f"JSON: {out_path}")
        if args.md:
            print(f"Markdown: {args.md}")
        print(f"Artefatos: {_display_path(artifacts_dir)}")
        return 0 if any(r["success"] for r in runs) else 1
    finally:
        server.close()
        for _ in range(3):
            shutil.rmtree(root, ignore_errors=True)
            if not root.exists():
                break
            time.sleep(0.4)


def _print_summary(payload: dict[str, Any]) -> None:
    s = payload.get("summary") or {}
    per = s.get("per_task") or {}
    print("\n===== Hermes CU Bench — resumo =====")
    print(f"benchmark {payload.get('benchmark_version')} · modelo {payload.get('model')} · "
          f"perfil {payload.get('profile')} · OpenCode "
          f"{(payload.get('environment') or {}).get('opencode') or '?'}")
    for t, v in per.items():
        tok = v.get("tokens_total") or {}
        tok_total = sum(int(tok.get(k) or 0) for k in ("input", "output", "reasoning"))
        cost = v.get("cost_usd_mean")
        print(
            f"  {t}: sucesso {v.get('successes')}/{v.get('runs')} · tempo "
            f"{_time_display(v.get('task_time_s'))} · chamadas modelo média "
            f"{v.get('model_calls_mean')} · ferramentas média {v.get('tool_calls_mean')} · "
            f"tokens {tok_total} · custo médio {_fmt_cost(cost)} · timeouts {v.get('timeouts', 0)} · "
            f"erros {v.get('errors') or []}"
        )
    micro = payload.get("micro_driver_latency") or {}
    if micro:
        print(f"  micro driver: p50 {micro.get('total_ms_p50')} ms "
              f"(cliques {micro.get('clicks_ms_p50')} ms + re-leitura {micro.get('reread_ms_p50')} ms) · "
              f"cliques {micro.get('clicks_verified')}/{micro.get('clicks_expected')} · "
              f"erro {micro.get('error') or '-'}")
    print("\n" + render_markdown(payload))


if __name__ == "__main__":
    raise SystemExit(main())
