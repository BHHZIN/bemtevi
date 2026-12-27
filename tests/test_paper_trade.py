"""Provas sintéticas, sem conexão com o modelo ou a corretora."""

import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from evals.paper_trade import Bar, decision_windows, evaluate
finally:
    sys.path.pop(0)


def bar(t, close=1.1, spread=5, opening=1.1):
    return Bar(t, opening, max(opening, close), min(opening, close), close, spread)


def test_visible_history_excludes_execution_and_incomplete_tail():
    bars = [bar(t) for t in range(7)]
    windows = decision_windows(bars, lookback=2, horizon=2)
    assert windows == [tuple(bars[:2]), tuple(bars[2:4])]
    bars[2] = bar(2, 1.123)
    assert decision_windows(bars, lookback=2, horizon=2)[0] == windows[0]


def test_bid_ask_different_spreads_and_gap():
    bars = [
        bar(0),
        bar(1, 1.12),
        bar(2, 1.13, 12, 1.11),
        bar(50, 1.1104, 35),
        bar(51, 1.12, 9, 1.09),
        bar(52, 1.0899, 15),
    ]
    report = evaluate(bars, ["BUY", "SELL"], lookback=2, horizon=2)
    assert json.loads(json.dumps(report, allow_nan=False)) == report
    first, second = report["rows"]
    assert (first["decision_time"], first["entry_time"], first["exit_bar_time"]) == (1, 2, 50)
    assert first["strategies"]["terra"] == {"decision": "BUY", "net_pips": 2.3, "spread_pips": 1.2}
    assert second["strategies"]["terra"] == {"decision": "SELL", "net_pips": -1, "spread_pips": 1.5}
    assert report["strategies"]["always_buy"]["net_pips"] == -0.1
    assert report["strategies"]["always_flat"]["net_pips"] == 0
    assert report["strategies"]["always_flat"]["win_rate"] is None


def test_drawdown_from_initial_zero_and_peak_and_exact_ties():
    closes = [1.1, 1.1, 1.0999, 1.1006, 1.1, 1.0998, 1.1001, 1.11, 1.09]
    bars = [bar(i, p) for i, p in enumerate(closes)]
    report = evaluate(bars, ["BUY"] * 5 + ["NO_TRADE", "FLAT"], lookback=2, horizon=1)
    assert report["strategies"]["terra"] == {
        "trades": 5,
        "flat": 2,
        "wins": 1,
        "losses": 3,
        "ties": 1,
        "win_rate": 0.2,
        "net_pips": -1,
        "max_drawdown_pips": 4,
    }
    assert report["rows"][-2]["strategies"]["terra"]["decision"] == "FLAT"
    loss = evaluate(bars[:3], ["BUY"], lookback=2, horizon=1, point=0.0001, cost_pips=0)
    assert loss["strategies"]["terra"]["max_drawdown_pips"] == 6


def test_momentum_looks_back_three_intervals():
    bars = [bar(i, p) for i, p in enumerate([1.15, 1.11, 1.13, 1.1, 1.12, 1.1, 1.1, 1.14])]
    result = evaluate(bars, ["FLAT"] * 3, lookback=5, horizon=1)
    assert [row["strategies"]["momentum"]["decision"] for row in result["rows"]] == ["BUY", "SELL", "FLAT"]


@pytest.mark.parametrize(
    "change",
    [
        {"low": 1.2},
        {"high": 1.09},
        {"open": 0},
        {"close": float("nan")},
        {"open": float("inf")},
        {"spread": -1},
        {"spread": 1.2},
        {"time": 0},
        {"time": -2},
        {"time": True},
        {"low": False},
    ],
)
def test_invalid_bars(change):
    with pytest.raises(ValueError):
        decision_windows([bar(0), replace(bar(1), **change), bar(2)], lookback=2, horizon=1)


@pytest.mark.parametrize("signals", [[], ["BUY", "BUY"], ["buy"], [" BUY"], ["HOLD"], [None], "BUY", None])
def test_invalid_output(signals):
    with pytest.raises(ValueError):
        evaluate([bar(0), bar(1), bar(2)], signals, lookback=2, horizon=1)


@pytest.mark.parametrize(
    "options",
    [
        {"lookback": 1},
        {"horizon": 0},
        {"horizon": True},
        {"horizon": 2},
        {"point": 0},
        {"point": float("inf")},
        {"cost_pips": -1},
        {"cost_pips": float("nan")},
    ],
)
def test_invalid_options(options):
    with pytest.raises(ValueError):
        evaluate([bar(0), bar(1), bar(2)], ["FLAT"], **({"lookback": 2, "horizon": 1} | options))


def test_reject_overflow_before_export():
    with pytest.raises(ValueError, match="pips"):
        evaluate([bar(0), bar(1), bar(2, 1e308)], ["BUY"], lookback=2, horizon=1)
