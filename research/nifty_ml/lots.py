"""Two independently sized accounts with whole lots and equal starting capital."""

import pandas as pd
from develop import execute, performance
from engine import CAP, OUT
from final import returns

from research.opening_range.evaluate import confidence


def check_lots():
    orders = pd.read_csv(OUT / "extrema_signals.csv", index_col=0, parse_dates=True).iloc[:, :7]
    rows = []
    for phase, start in [("test", "2025-01-01"), ("all", "2021-10-25")]:
        base = pd.read_csv(OUT / f"extrema_{phase}_daily.csv", index_col=0, parse_dates=True)
        d = {}
        for name, signal in [("ml", orders), ("chandelier", None)]:
            ledger, p = execute("extrema", signal, start, "2026-12-21", capital=CAP / 2)
            assert all(t.quantity % 65 == 0 for t in ledger.trades)
            d[name] = p
        d = pd.DataFrame(d)
        d["combined"] = d.ml + d.chandelier
        d.to_csv(OUT / f"lots_{phase}_daily.csv", index_label="day")
        panel = pd.DataFrame(
            {"strategy_pnl": d.ml, "solo_return": returns(base.chandelier), "return": returns(d.combined)}
        )
        row = dict(period=phase, **performance(d.combined), **confidence(panel))
        print(row, flush=True)
        rows.append(row)
        pd.DataFrame(rows).to_csv(OUT / "lots_results.csv", index=False)


if __name__ == "__main__":
    check_lots()
