"""Portable inference on an already constructed, complete 09:20 cross-section. No order routing."""

import json
from pathlib import Path

import numpy as np
import polars as pl

from research.intraday_ml.panel import OUT
from research.intraday_ml.strategy import select


def forecast(x, model):
    x = np.where(np.isfinite(x), x, model["med"])
    z = (np.clip(x, model["low"], model["high"]) - model["mu"]) / model["sd"]
    values = np.full(len(z), model["offset"])
    for tree in model["trees"]:

        def walk(j, idx, tree=tree):
            node = tree[j]
            if len(node) == 1:
                values[idx] += node[0]
            else:
                feature, cut, left, right = node
                mask = z[idx, feature] <= cut
                walk(left, idx[mask])
                walk(right, idx[~mask])

        walk(0, np.arange(len(z)))
    if model.get("strategy") == "break_ensemble":
        return (values + z @ model["coef"] + model["intercept"]) * 0.5
    return values


def orders(snapshot, path):
    model = json.loads(Path(path).read_text())
    if snapshot["date"].n_unique() != 1 or snapshot["symbol"].n_unique() != len(snapshot):
        raise ValueError("Supply one day's snapshot with one row per stock")
    if snapshot["date"][0].year != model["year"]:
        raise ValueError("Model year mismatch")
    y = forecast(snapshot.select(model["columns"]).to_numpy(), model)
    if model.get("strategy") == "break_ensemble":
        a = snapshot.with_columns(blend=pl.Series(y), trigger=pl.col("low5")).filter(
            (pl.col("last") < pl.col("price")) & (pl.col("rvol") >= 1)
        )
        return select(a, ("break", "blend", 25)).select(
            "date", "symbol", "side", "score", "units", "slot", "trigger", (pl.col("atr") * 0.5).alias("stop_distance")
        )
    a = snapshot.with_columns(tree=pl.Series(y))
    return select(a, ("direct", "tree", 40)).select("date", "symbol", "side", "score", "units", "slot")


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("snapshot")
    p.add_argument("--model", default=OUT / "tree_2026.json")
    args = p.parse_args()
    print(orders(pl.read_parquet(args.snapshot), args.model))
