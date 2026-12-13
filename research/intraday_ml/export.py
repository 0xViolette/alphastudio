"""Verify portable tree inference against the saved evaluation. Export a separate future fit."""

import json

import numpy as np
import pandas as pd
import polars as pl
from polars import col as c

from research.intraday_ml.fit import COLS, KEY, predict, sample
from research.intraday_ml.panel import CACHE, OUT
from research.intraday_ml.score import forecast, orders
from research.opening_range.study import END, START, WORK


def main():
    a, _ = sample(END)
    old = pl.read_parquet(CACHE / "direct.parquet").filter(c("date") >= START)
    diag = []
    for year in range(2021, 2027):
        cutoff = pl.read_parquet(WORK / "calendar.parquet").filter(c("date").dt.year() < year)["date"].max()
        train = a.filter((c("date") < cutoff) & c("label").is_finite())
        test = a.filter((c("date").dt.year() == min(2025, year)) & c("eligible") & (c("date") >= START))
        if year == 2026:
            test = test.tail(200)
        x = test.select(COLS).to_numpy()
        info = {"year": year, "trained_through": str(train["date"].max()), "rows": len(train)}
        pred = predict(train.select(COLS).to_numpy(), train["label"].to_numpy(), x, info)["tree"]
        path = OUT / f"tree_{year}.json"
        path.write_text(json.dumps(info, allow_nan=False))
        np.testing.assert_allclose(pred, forecast(x, json.loads(path.read_text())), atol=1e-9)
        if year == 2026:
            continue
        ref = old.filter(c("date").dt.year() == year)
        assert ref.select(KEY).equals(test.select(KEY))
        np.testing.assert_allclose(ref["tree"].to_numpy(), pred, atol=1e-8)
        if year == 2025:
            snapshot = a.filter(c("date") == pl.date(2025, 12, 29)).select(
                *KEY, "eligible", "last", "atr", "openvol", *COLS
            )
            snapshot.write_parquet(OUT / "snapshot.parquet")
            print(orders(snapshot, path))
        extreme = np.abs(pred) >= 40
        for j, col in enumerate(COLS):
            changed = x[extreme].copy()
            changed[:, j] = info["med"][j]
            delta = np.abs(pred[extreme] - forecast(changed, info))
            diag.append({"year": year, "feature": col, "changes": delta.sum(), "observations": len(delta)})
        print(year, len(pred), extreme.sum(), flush=True)
    d = pd.DataFrame(diag).groupby("feature").sum()
    d["mean_abs_bp"] = d.changes / d.observations
    d.sort_values("mean_abs_bp", ascending=False).drop(columns="year").to_csv(OUT / "sensitivity.csv")


if __name__ == "__main__":
    main()
