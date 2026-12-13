"""Post-test calibration of the direct tree, with no adjustment to the chosen threshold."""

import pandas as pd
import polars as pl
from polars import col as c

from research.intraday_ml.panel import OUT
from research.intraday_ml.strategy import fills, panels, select
from research.opening_range import evaluate
from research.opening_range.daily import WORK


def main():
    a = panels(False)["direct"]
    valid = a.filter(c("label").is_finite())
    daily = valid.group_by("date").agg(pl.corr("tree", "label", method="spearman").alias("ic"), pl.len()).sort("date")
    daily.write_csv(OUT / "rank_ic.csv")
    print(len(a), len(daily), daily["ic"].mean())
    scores = valid.with_columns(bucket=(c("tree").abs() / 5).floor().clip(0, 10) * 5)
    scores.group_by("bucket").agg(
        pl.len(),
        c("tree").abs().mean().alias("forecast_bp"),
        (c("tree").sign() * c("label")).mean().alias("realized_relative_bp"),
    ).sort("bucket").write_csv(OUT / "calibration.csv")
    trend = pd.read_csv(WORK / "chandelier.csv", parse_dates=["date"], index_col="date")
    rows = []
    for cut in [25, 30, 35, 37.5, 40, 42.5, 45, 50]:
        t = fills(select(a, ("direct", "tree", cut)), "direct")
        path = evaluate.daily(t, trend.index)
        _, perf = evaluate.compare(trend, path, False)
        rows.append(
            {"cut": cut, "ex_best_5_dates": t["net"].sum() - path.strategy_pnl.nlargest(5).sum()}
            | evaluate.statistics(t, path)
            | perf
        )
    out = pd.DataFrame(rows)
    out.to_csv(OUT / "threshold.csv", index=False)
    print(out[["cut", "trades", "net_bp", "pnl", "ex_best_5_dates", "pair_sharpe"]].round(3))


if __name__ == "__main__":
    main()
