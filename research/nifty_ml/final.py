"""Frozen primary policy. Run once development is complete."""

from dataclasses import asdict

import numpy as np
import pandas as pd
from check import trend_score
from develop import execute, performance
from engine import CAP, OUT
from model import Market, Spec, fit

from research.opening_range.evaluate import confidence

SPEC = Spec(3, 52, 12)
HURDLE = 0
TEST = "2025-01-01"


def returns(p):
    return p / (CAP + p.cumsum().shift(fill_value=0))


def final():
    markets = {k: Market(k).candidates(SPEC) for k in ("futures", "extrema", "close")}
    scores = fit(markets["futures"], markets, 2015, 2026)["trees"]
    rows = []
    for k, m in markets.items():
        orders = m.orders(scores[k], HURDLE)
        orders.assign(
            long_atr=scores[k][:, 0], short_atr=scores[k][:, 1], hurdle_atr=0.00058 * m.raw.close / m.atr + 0.04
        ).loc["2015":].to_csv(OUT / f"{k}_signals.csv", index_label="datetime")
        end = str(m.ix[-1].date())
        for period, start in [("test", TEST), ("all", "2015-01-01" if k == "futures" else "2021-10-25")]:
            if k == "close" and period == "all":
                continue
            prefix = f"{k}_{period}"
            daily = {}

            def collect(label, signal, slip=1, *, k=k, start=start, end=end, daily=daily, prefix=prefix, period=period):
                l, p = execute(k, signal, start, end, slip)
                daily[label] = p
                trades = pd.DataFrame([asdict(t) for t in l.trades])
                if signal is not None:
                    np.testing.assert_allclose(p.sum(), trades.pnl.sum(), atol=0.01)
                closed = trades.exit_tag != "ROLLOVER_SQUAREOFF"
                chains = trades.assign(chain=closed.cumsum().shift(fill_value=0)).groupby("chain").pnl.sum()
                trades.to_csv(OUT / f"{prefix}_{label}_trades.csv", index=False)
                stats = dict(
                    instrument=k,
                    period=period,
                    strategy=label,
                    start=p.index[0].date(),
                    end=p.index[-1].date(),
                    trades=int(closed.sum()),
                    rolls=int((~closed).sum()),
                    fees=l.fees,
                    hit=(chains > 0).mean(),
                    top5=chains.nlargest(5).sum(),
                    **performance(p),
                )
                rows.append(stats)
                print(
                    prefix,
                    label,
                    stats["trades"],
                    *(round(stats[a], 4) for a in ("sharpe", "cagr", "dd", "hit", "fees", "pnl")),
                    flush=True,
                )
                pd.DataFrame(rows).to_csv(OUT / "results.csv", index=False)

            collect("ml", orders)
            if k != "close":
                collect("trend", m.orders(trend_score(m), 0))
                collect("double", orders, 2)
            if k == "extrema":
                collect("chandelier", None)
                x = daily["ml"]
                y = daily["chandelier"]
                assert x.index.equals(y.index)
                daily["half"] = (x + y) / 2
                panel = pd.DataFrame(dict(strategy_pnl=x, solo_return=returns(y), **{"return": returns(daily["half"])}))
                stats = dict(
                    instrument=k,
                    period=period,
                    strategy="half",
                    start=x.index[0].date(),
                    end=x.index[-1].date(),
                    corr=returns(x).corr(returns(y)),
                    **performance(daily["half"]),
                    **confidence(panel),
                )
                print(prefix, stats, flush=True)
                rows.append(stats)
            if period == "test" and k != "close":
                for h in (0.22, 0.45):
                    collect(f"margin{h}", m.orders(scores[k], h))
            pd.DataFrame(daily).to_csv(OUT / f"{prefix}_daily.csv", index_label="day")
            pd.DataFrame(rows).to_csv(OUT / "results.csv", index=False)


if __name__ == "__main__":
    final()
