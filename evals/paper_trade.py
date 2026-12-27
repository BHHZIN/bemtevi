"""Simulação offline em EURUSD com OHLC de bid, em ordem cronológica.

Os tempos identificam o início das barras. O horizonte conta barras observadas,
sem preencher lacunas de calendário. Saltos de preço durante a posição afetam
o resultado. A entrada é na abertura seguinte ao sinal e a saída no fechamento
da última barra do horizonte. O spread da barra é uma aproximação do custo no
lado ask, somado a uma reserva fixa por operação completa. Cada estratégia
reabre a posição a cada sinal ativo, inclusive a referência sempre comprada.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from math import isfinite

PIP = Decimal("0.0001")


@dataclass(frozen=True)
class Bar:
    time: int
    open: float
    high: float
    low: float
    close: float
    spread: int  # pontos


def _number(value: object) -> bool:
    try:
        return type(value) in (float, int) and isfinite(value)
    except OverflowError:
        return False


def _pips(value: Decimal) -> float:
    result = float(value)
    if not isfinite(result):
        raise ValueError("Resultado em pips fora da faixa numérica.")
    return round(result, 8)


def decision_windows(bars: Sequence[Bar], *, lookback: int, horizon: int) -> list[tuple[Bar, ...]]:
    """Retorna somente o histórico visível em cada decisão com saída verificável."""
    if type(lookback) is not int or lookback < 2 or type(horizon) is not int or horizon < 1:
        raise ValueError("Use lookback inteiro >= 2 e horizon inteiro >= 1.")
    if not isinstance(bars, Sequence) or len(bars) < lookback + horizon:
        raise ValueError("Histórico insuficiente para uma posição completa.")
    previous = -1
    for i, bar in enumerate(bars):
        if not isinstance(bar, Bar) or type(bar.time) is not int or bar.time <= previous:
            raise ValueError(f"Barra ou ordem temporal inválida em {i}.")
        previous = bar.time
        if type(bar.spread) is not int or bar.spread < 0:
            raise ValueError(f"Spread inválido em {i}.")
        if not all(_number(p) and p > 0 for p in (bar.low, bar.high, bar.open, bar.close)) or not (
            bar.low <= bar.open <= bar.high and bar.low <= bar.close <= bar.high
        ):
            raise ValueError(f"OHLC inválido em {i}.")
    return [tuple(bars[end - lookback : end]) for end in range(lookback, len(bars) - horizon + 1, horizon)]


def _momentum(history: tuple[Bar, ...]) -> str:
    before = history[-4:][0].close
    now = history[-1].close
    if now == before:
        return "FLAT"
    return "BUY" if now > before else "SELL"


@dataclass
class _Score:
    wins: int = 0
    losses: int = 0
    ties: int = 0
    flat: int = 0
    total: Decimal = Decimal(0)
    peak: Decimal = Decimal(0)
    drawdown: Decimal = Decimal(0)

    def record(self, action: str, net: Decimal) -> None:
        if action == "FLAT":
            self.flat += 1
            return
        self.wins += net > 0
        self.losses += net < 0
        self.ties += net == 0
        self.total += net
        self.peak = max(self.peak, self.total)
        self.drawdown = max(self.drawdown, self.peak - self.total)

    def summary(self) -> dict:
        trades = self.wins + self.losses + self.ties
        return {
            "trades": trades,
            "flat": self.flat,
            "wins": self.wins,
            "losses": self.losses,
            "ties": self.ties,
            "win_rate": self.wins / trades if trades else None,
            "net_pips": _pips(self.total),
            "max_drawdown_pips": _pips(self.drawdown),
        }


def evaluate(
    bars: Sequence[Bar],
    decisions: Sequence[str],
    *,
    lookback: int,
    horizon: int,
    cost_pips: float = 0.5,
    point: float = 0.00001,
) -> dict:
    """Compara decisões alinhadas às janelas. NO_TRADE equivale a FLAT.

    A taxa de acerto inclui empates no denominador e exclui abstenções.
    O drawdown usa resultados realizados, partindo de zero, sem marcação intrabar.
    """
    windows = decision_windows(bars, lookback=lookback, horizon=horizon)
    if not _number(cost_pips) or cost_pips < 0 or not _number(point) or point <= 0:
        raise ValueError("Custo ou tamanho do ponto inválido.")
    if not isinstance(decisions, Sequence) or isinstance(decisions, str) or len(decisions) != len(windows):
        raise ValueError("Forneça exatamente uma decisão por janela.")
    cost = Decimal(str(cost_pips))
    point_pips = Decimal(str(point)) / PIP
    scores = {name: _Score() for name in ("terra", "always_buy", "always_flat", "momentum")}
    rows = []
    for i, (history, signal) in enumerate(zip(windows, decisions, strict=True)):
        if not isinstance(signal, str) or signal not in ("BUY", "SELL", "FLAT", "NO_TRADE"):
            raise ValueError(f"Decisão inválida em {i}.")
        actions = {
            "terra": "FLAT" if signal == "NO_TRADE" else signal,
            "always_buy": "BUY",
            "always_flat": "FLAT",
            "momentum": _momentum(history),
        }
        start = lookback + i * horizon
        entry, last = bars[start], bars[start + horizon - 1]
        delta = (Decimal(str(last.close)) - Decimal(str(entry.open))) / PIP
        results = {}
        for name, action in actions.items():
            spread = net = Decimal(0)
            if action != "FLAT":
                spread = (entry.spread if action == "BUY" else last.spread) * point_pips
                net = (delta if action == "BUY" else -delta) - spread - cost
            scores[name].record(action, net)
            results[name] = {"decision": action, "spread_pips": _pips(spread), "net_pips": _pips(net)}
        rows.append(
            {
                "decision_time": history[-1].time,
                "entry_time": entry.time,
                "exit_bar_time": last.time,
                "entry_open": entry.open,
                "exit_close": last.close,
                "strategies": results,
            }
        )
    return {
        "lookback": lookback,
        "horizon": horizon,
        "cost_pips": cost_pips,
        "point": point,
        "strategies": {name: score.summary() for name, score in scores.items()},
        "rows": rows,
    }
