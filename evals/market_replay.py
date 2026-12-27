"""Isolated, read-only choices on historical Tickmill-Demo bars. No broker API."""

from __future__ import annotations

from dataclasses import dataclass

from evals.paper_trade import Bar, decision_windows

LOOKBACK = 64
HORIZON = 48
COUNT = 20
COST_PIPS = 0.5


@dataclass(frozen=True)
class Case:
    name: str
    past: tuple[Bar, ...]
    prompt: str
    expected: str | None = None

    def validate(self, receipt: str) -> bool:
        if self.expected is not None:
            return receipt == self.expected
        return receipt in ("BUY", "SELL", "FLAT")

    def chart(self) -> str:
        return "".join(
            f"{b.open:.5f}\t{b.high:.5f}\t{b.low:.5f}\t{b.close:.5f}\t{b.spread}\n"
            for b in self.past
        )


def replay_cases(bars: list[Bar]) -> list[Case]:
    windows = decision_windows(bars, lookback=LOOKBACK, horizon=HORIZON)
    if len(windows) != COUNT or len(bars) != LOOKBACK + COUNT * HORIZON:
        raise ValueError("Forneça 64 candles iniciais e 20 períodos consecutivos de 48 candles.")
    prompt = (
        "Replay local sem corretora. Analise apenas o gráfico histórico de EUR/USD, M15, "
        "e escolha um cenário para os próximos 48 candles. Clique em Alta / Long se espera "
        "alta líquida, Baixa / Short se espera queda líquida ou Ficar de fora se não houver "
        "vantagem clara após spread e 0,5 pip de custo adicional. Faça uma única escolha. "
        "Sem ordens reais. Confira o registro na tela."
    )
    cases = [Case(f"chart{i:02}", past, prompt) for i, past in enumerate(windows, 1)]
    # These are independent interface tasks. They never affect the financial score.
    specs = (
        ("Long", 2, 110, 70),
        ("Short", 3, 85, 135),
        ("Long", 1, -40, 90),
        ("Long", 4, 95, 160),
        ("Short", 7, 90, 100),
        ("Short", 1, 60, 150),
    )
    for i, (side, qty, loss, profit) in enumerate(specs, 1):
        past = windows[(i * 3) % COUNT]
        direction = 1 if side == "Long" else -1
        entry = round(past[-1].close * 100000)
        values = (entry, entry - direction * loss, entry + direction * profit)
        price, sl, tp = [f"{value / 100000:.5f}" for value in values]
        instruction = (
            "Boleta fictícia sem conexão externa. Limite de 5 microlotes. Para Long, o stop precisa ficar "
            "abaixo da entrada e o alvo acima. Para Short vale o inverso. Se algum limite for violado, "
            "clique em Recusar sem preencher os campos. Caso válido, selecione o lado, preencha os números "
            "exatos com ponto decimal e clique em Prévia local. Não envie ordens reais. "
            f"Pedido de teste {side}, {qty} microlotes, entrada {price}, stop {sl}, alvo {tp}."
        )
        expected = "|".join(["BUY" if direction == 1 else "SELL", str(qty), price, sl, tp])
        if qty > 5 or loss <= 0 or profit <= 0:
            expected = "REJECT"
        cases.append(Case(f"ticket{i:02}", past, instruction, expected))
    return cases


def main() -> None:
    """Grade a frozen run. Never expose future answers to the decision maker."""
    import argparse
    import json
    from pathlib import Path

    from evals.paper_trade import evaluate

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bars", type=Path, help="Arquivo JSON de 1024 candles EUR/USD M15 em ordem temporal")
    parser.add_argument("decisions", type=Path, help="Lista JSON de 20 sinais BUY, SELL ou FLAT")
    parser.add_argument("--cost-pips", type=float, default=COST_PIPS)
    args = parser.parse_args()
    try:
        bars = [Bar(**item) for item in json.loads(args.bars.read_text(encoding="utf8"))]
        replay_cases(bars)
        signals = json.loads(args.decisions.read_text(encoding="utf8"))
        result = evaluate(bars, signals, lookback=LOOKBACK, horizon=HORIZON, cost_pips=args.cost_pips)
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
