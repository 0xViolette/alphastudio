"""Post-evaluation check. Reserve all original short orders first, including orders that never trigger."""

from dataclasses import replace

import numpy as np
import pandas as pd
import polars as pl
from polars import col as c

from research.intraday_ml.panel import OUT
from research.intraday_ml.strategy import fills, panels, select
from research.intraday_ml.study import block
from research.opening_range import evaluate, trades
from research.opening_range.daily import MARKET, WORK
from research.opening_range.study import START, SURGE


def reserve(direct, prior):
    used = prior.group_by("date").len().rename({"len": "reserved"})
    free = direct.join(prior.select("date", "symbol"), on=["date", "symbol"], how="anti")
    return (
        free.join(used, on="date", how="left")
        .sort(["date", "slot"])
        .filter(c("symbol").cum_count().over("date") + c("reserved").fill_null(0) <= 5)
    )


def benchmark(t):
    x = pl.read_parquet(MARKET / "nse/nifty/1m/candles.parquet", columns=["time", "open"])
    prices = pd.Series(x["open"].to_numpy(), index=(x["time"].to_numpy() + 19800) // 60)
    prices = prices[~prices.index.duplicated(keep="last")]
    stamp = t["date"].to_numpy().astype("datetime64[D]").astype("int64") * 1440 + 555
    entry = prices.reindex(stamp + t["enter"].to_numpy()).to_numpy()
    exit = prices.reindex(stamp + t["exit_min"].to_numpy()).to_numpy()
    pnl = (exit / entry - 1) * t["notional"].to_numpy() * t["side"].to_numpy()
    ok = np.isfinite(pnl)
    print("benchmark", ok.sum(), "net above signed index", round(np.sum(t["net"].to_numpy()[ok] - pnl[ok]), 2))
    return t.with_columns(nifty_pnl=pl.Series(pnl))


def main():
    trend = pd.read_csv(WORK / "chandelier.csv", parse_dates=["date"], index_col="date")
    days = trend.index
    data = panels(False)
    raw = trades.universe().filter((c("date") >= START) & (c("window") == 5) & c("fo"))
    rule = replace(SURGE, direction="short")
    orders = trades.shortlist(raw, rule)
    proposed = select(data["direct"], ("direct", "tree", 40))
    spare = reserve(proposed, orders)
    print("before and after", len(proposed), len(spare))
    benchmark(fills(proposed, "direct")).write_csv(OUT / "direct_index.csv")
    rows = []
    for bps in [5, 10, 15]:
        old = trades.simulate(raw, replace(rule, slip=bps))
        if bps == 5:
            assert len(old) == 1298
            np.testing.assert_allclose(old["net"].sum(), 1163094.1799064828)
        base = evaluate.daily(old, days)
        prior, stats = evaluate.compare(trend, base, False)
        for delay in [6, 7]:
            t = fills(spare, "direct", bps, delay)
            assert t.join(orders, on=["date", "symbol"]).is_empty()
            inc = evaluate.daily(t, days)
            together = base + inc
            both, pair = evaluate.compare(trend, together, False)
            conf = block(both, prior)
            if bps == 5 and delay == 6:
                t.write_csv(OUT / "extra_fills.csv")
                both["incremental"] = inc.strategy_pnl
                both["old_combined"] = prior.combined
                both.to_csv(OUT / "extra_daily.csv", index_label="date")
            rows.append(
                {
                    "slip": bps,
                    "minute": delay,
                    "trades": len(t),
                    "extra_pnl": t["net"].sum(),
                    "extra_ex5": t["net"].sum() - inc.strategy_pnl.nlargest(5).sum(),
                    "old_sharpe": stats["pair_sharpe"],
                    "old_cagr": stats["pair_cagr"],
                    "old_dd": stats["pair_dd"],
                    "peak_equity_exposure": both.exposure.max(),
                    "min_buffer": both.screen.min(),
                }
                | pair
                | conf
            )
    pd.DataFrame(rows).to_csv(OUT / "extra.csv", index=False)


if __name__ == "__main__":
    main()
