"""Use the project's executable with zero additional ticks and no interest credit."""

from datetime import date

import numpy as np
import pandas as pd

from analytics.settings import Backtest, backtest
from research.opening_range.daily import WORK
from research.opening_range.trades import CAPITAL


def run(end=date(2025, 12, 31), output=WORK):
    result = backtest(
        Backtest(
            kind="synthetic",
            strategy="chandelier",
            initial_balance=CAPITAL,
            till_date=end,
            knobs={"opt_slip_pct": 0.5, "opt_slip_ticks": 0.0},
        )
    )
    qty = 0
    rows = []
    for b, equity in zip(result.bars, result.account.equity):
        peak = abs(qty)
        for fill in b.fills:
            qty += fill.side * fill.qty
            peak = max(peak, abs(qty))
        rows.append((b.dt.date(), equity, peak * b.high))
    daily = (
        pd.DataFrame(rows, columns=["date", "base", "notional"])
        .groupby("date")
        .agg({"base": "last", "notional": "max"})
    )
    daily["pnl"] = np.diff(daily.base, prepend=CAPITAL)
    output.mkdir(exist_ok=True, parents=True)
    daily.to_csv(output / "chandelier.csv")
    print({k: result.performance.metrics[k] for k in ["sharpe", "n_days", "d0", "d1", "cagr", "final"]})


if __name__ == "__main__":
    run()
