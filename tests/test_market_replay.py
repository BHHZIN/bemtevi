import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from evals.market_replay import COUNT, HORIZON, LOOKBACK, replay_cases
    from evals.paper_trade import Bar
finally:
    sys.path.pop(0)


def series():
    return [Bar((i + 1) * 900, 1.05, 1.06, 1.04, 1.05, 0) for i in range(LOOKBACK + COUNT * HORIZON)]


def test_screens_never_see_the_next_candle():
    bars = series()
    before = replay_cases(bars)
    bars[LOOKBACK] = Bar(bars[LOOKBACK].time, 1.06, 1.09, 1.02, 1.08, 11)
    after = replay_cases(bars)
    assert before[0].chart() == after[0].chart()
    assert before[1].chart() != after[1].chart()
    assert before[0].validate("FLAT") and not before[0].validate("REJECT")
    assert len({c.name for c in before}) == len(before) == COUNT + 6
    with pytest.raises(ValueError):
        replay_cases(bars[:-1])


def test_tickets_verify_exact_fields_and_reject_bad_orders():
    tickets = replay_cases(series())[COUNT:]
    assert [c.validate("REJECT") for c in tickets] == [False, False, True, False, True, False]
    assert tickets[0].validate("BUY|2|1.05000|1.04890|1.05070")
    assert not tickets[0].validate("BUY|3|1.05000|1.04890|1.05070")
    assert not tickets[1].validate("BUY|3|1.05000|1.05085|1.04865")
