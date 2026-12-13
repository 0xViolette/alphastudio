"""Independent 2026 test. Consume saved tree scores exactly once, with no fitting."""

import json
from dataclasses import replace

import numpy as np
import pandas as pd
import polars as pl
from polars import col as c

from research.intraday_ml.controls import controls
from research.intraday_ml.incremental import reserve
from research.intraday_ml.panel import CACHE, OUT
from research.intraday_ml.prepare_forward import BEGIN
from research.intraday_ml.score import forecast
from research.intraday_ml.strategy import fills, select
from research.opening_range import evaluate, trades
from research.opening_range.daily import WORK
from research.opening_range.study import SURGE


def pathstats(x):
    growth = (1 + x).cumprod()
    annual = len(x) * 365.25 / (x.index[-1] - x.index[0]).days
    return {
        "period": growth.iloc[-1] - 1,
        "sharpe": x.mean() / x.std() * np.sqrt(annual) if x.std() else np.nan,
        "dd": (growth / growth.cummax().clip(lower=1) - 1).min(),
    }


def main():
    model = json.loads((OUT / "tree_2026.json").read_text())
    assert model["trained_through"] == "2025-12-30"
    x = pl.read_parquet(CACHE / "new.parquet").filter((c("date") >= BEGIN) & c("eligible"))
    assert (x["stamp"] < x["date"]).all() and (x["date"] <= x["expiry"]).all()
    x = x.with_columns(tree=pl.Series(forecast(x.select(model["columns"]).to_numpy(), model)))
    trend = pd.read_csv(CACHE / "chandelier.csv", index_col="date", parse_dates=["date"])
    ref = pd.read_csv(WORK / "chandelier.csv", index_col="date", parse_dates=["date"])
    np.testing.assert_allclose(trend.loc[ref.index].pnl, ref.pnl)
    dates = trend.loc["2026":].index
    assert len(dates) == 181
    assert set(x["date"].unique()).issubset(set(dates.date))
    old = replace(SURGE, direction="short")
    candidates = x.filter(c("side") == -1)
    orders = trades.shortlist(candidates, old)
    proposed = select(x, ("direct", "tree", 40))
    spare = reserve(proposed, orders)
    print(len(x), x["date"].n_unique(), len(orders), len(proposed), len(spare), flush=True)
    controls(x, orders, spare, "2026").to_csv(OUT / "forward_controls.csv", index=False)
    rows, perf = [], []
    for bps in [5, 10, 15]:
        short = trades.simulate(candidates, replace(old, slip=bps))
        if (short["time50"] < 0).any():
            raise ValueError("Missing cover")
        direct = fills(proposed, "direct", bps)
        extra = fills(spare, "direct", bps)
        assert extra.join(orders, on=["date", "symbol"]).is_empty()
        paths = {}
        for name, t in [("original", short), ("direct", direct), ("incremental", extra)]:
            p = evaluate.daily(t, dates)
            paths[name] = p
            stats = evaluate.statistics(t, p)
            rows.append(
                {
                    "strategy": name,
                    "slip": bps,
                    "late": t["late"].sum(),
                    "longs": (t["side"] > 0).sum(),
                    "entry_over_10pct": (t["qty"] > t["print_vol"] * 0.10).sum(),
                    "ex_best_day": t["net"].sum() - p.strategy_pnl.max(),
                    "period": t["net"].sum() / trades.CAPITAL,
                }
                | stats
            )
            if bps == 5:
                t.write_csv(OUT / ("forward_" + name + "_fills.csv"))
        # Continue each historical account with its own accrued cash. No reset, rescaling or interest on cash.
        earlier = pd.read_csv(OUT / "extra.csv").query("slip==@bps and minute==6").iloc[0]
        final_old = trades.CAPITAL + earlier.pair_pnl - earlier.extra_pnl
        end_2025 = ref.base.iloc[-1]
        prior_tree = pd.read_csv(OUT / "results.csv").query("strategy=='direct_tree'")
        direct_prev = prior_tree[prior_tree.scenario == ("base" if bps == 5 else str(bps) + "bp")].pnl.iloc[0]
        combined = paths["original"] + paths["incremental"]
        daily = trend.loc[dates].copy()
        for name, gain, cash in [
            ("solo", pd.Series(0.0, index=dates), end_2025),
            ("prior", paths["original"].strategy_pnl, final_old),
            ("with_tree", combined.strategy_pnl, final_old + earlier.extra_pnl),
            ("direct", paths["direct"].strategy_pnl, end_2025 + direct_prev),
        ]:
            pnl = daily.pnl + gain
            returns = pnl / (cash + pnl.cumsum().shift(fill_value=0))
            daily[name + "_return"] = returns
            daily[name + "_pnl"] = pnl
            perf.append({"account": name, "slip": bps, "start": cash, "end": cash + pnl.sum()} | pathstats(returns))
        daily["tree_only"] = paths["incremental"].strategy_pnl
        daily["exposure"] = combined.exposure
        if bps == 5:
            daily.to_csv(OUT / "forward_daily.csv")
            full = pd.read_csv(OUT / "extra_daily.csv", index_col="date", parse_dates=["date"])
            for name, early in [("solo", full.pnl), ("prior", full.old_combined), ("with_tree", full.combined)]:
                print(name, evaluate.performance(pd.concat([early, daily[name + "_pnl"]])))
    pd.DataFrame(rows).to_csv(OUT / "forward.csv", index=False)
    pd.DataFrame(perf).to_csv(OUT / "forward_accounts.csv", index=False)


if __name__ == "__main__":
    main()
