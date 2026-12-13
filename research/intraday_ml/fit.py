"""Expanding-window forecasts. Uses only the explicit feature block and prior settled labels."""

import argparse
import json
from datetime import date

import numpy as np
import polars as pl
from polars import col as c
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge

from research.intraday_ml.panel import CACHE, OUT
from research.opening_range import trades
from research.opening_range.daily import WORK
from research.opening_range.study import END, START

FIRST = date(2020, 5, 1)
FEATURES = [
    "gap",
    "opening",
    "change",
    "first_move",
    "late_move",
    "range5",
    "loc",
    "vwdev",
    "volume1",
    "volume_last",
    "logrv",
    "share",
    "trend1",
    "day1",
    "pos1",
    "range1",
    "abvol1",
    "trend5",
    "trend20",
    "daytrend",
    "atrpct",
    "vol20",
    "logadv",
    "above_high",
    "below_low",
    "gap_fraction",
    "signedvol",
    "rel_move",
    "rel_open",
    "rel_gap",
    "rel_vol",
    "rank_move",
    "rank_volume",
    "active_gap",
    "active_open",
    "active_trend",
]
COLS = ["x_" + k for k in FEATURES]
KEY = ["date", "symbol"]


def sample(end):
    a = pl.read_parquet(CACHE / "panel.parquet").filter(c("date") <= end)
    a = a.with_columns(
        x_active_gap=c("x_rel_gap") * c("x_rel_vol"),
        x_active_open=c("x_rel_open") * c("x_rel_vol"),
        x_active_trend=c("x_trend5") * c("x_rel_vol"),
        ret=(c("p360") / c("p6") - 1) * 10000,
    )
    a = a.with_columns(
        label=(c("ret") - pl.when(c("ret").is_finite()).then(c("ret")).median().over("date")).clip(-500, 500)
    )
    b = trades.universe(end.isoformat()).filter((c("window") == 5) & (c("side") == -1))
    b = b.select(*KEY, "trigger", "enter", "entry", "exit50", "time50", "print_vol", "late")
    b = a.drop("label").join(b, on=KEY).with_columns(label=((1 - c("exit50") / c("entry")) * 10000).clip(-500, 500))
    return a.sort(KEY), b.sort(KEY)


def normalize(train, test, export=None):
    # All clipping, imputation and centering are fitted on training observations only.
    train = np.where(np.isfinite(train), train, np.nan)
    lo, med, hi = np.nanpercentile(train, [0.5, 50, 99.5], axis=0)

    def clean(x):
        return np.clip(np.where(np.isfinite(x), x, med), lo, hi)

    a = clean(train)
    mu, sd = a.mean(0), np.maximum(a.std(0), 1e-7)
    if export is not None:
        export.update(columns=COLS, low=lo.tolist(), high=hi.tolist(), med=med.tolist(), mu=mu.tolist(), sd=sd.tolist())
    return (a - mu) / sd, (clean(test) - mu) / sd


def predict(train, y, test, export=None):
    a, b = normalize(train, test, export)
    ridge = Ridge(alpha=0.03 * len(a))
    tree = HistGradientBoostingRegressor(
        learning_rate=0.06,
        max_iter=80,
        max_leaf_nodes=8,
        max_depth=3,
        min_samples_leaf=max(100, len(a) // 800),
        l2_regularization=100,
        max_bins=64,
        early_stopping=False,
        random_state=2026,
    )
    linear = ridge.fit(a, y).predict(b)
    nonlinear = tree.fit(a, y).predict(b)
    if export is not None:
        # Numerical splits only. Leaf values already include the shrinkage factor.
        export.update(coef=ridge.coef_.tolist(), intercept=float(ridge.intercept_))
        export.update(
            offset=float(tree._baseline_prediction.item()),
            trees=[
                [
                    [float(n["value"])]
                    if n["is_leaf"]
                    else [int(n["feature_idx"]), float(n["num_threshold"]), int(n["left"]), int(n["right"])]
                    for n in stage[0].nodes
                ]
                for stage in tree._predictors
            ],
        )
    return {"ridge": linear, "tree": nonlinear, "blend": 0.5 * (linear + nonlinear)}


def folds(a, kind, design):
    calendar = pl.read_parquet(WORK / "calendar.parquet")["date"].to_list()
    metadata = []
    result = []
    for year in range(2020, 2022 if design else 2026):
        begin = next(d for d in calendar if d.year == year)
        embargo = calendar[calendar.index(begin) - 1]
        train = a.filter((c("date") < embargo) & c("label").is_finite())
        test = a.filter((c("date").dt.year() == year) & (c("date") >= FIRST) & c("eligible"))
        out = predict(train.select(COLS).to_numpy(), train["label"].to_numpy(), test.select(COLS).to_numpy())
        meta = {
            "kind": kind,
            "year": year,
            "last_train": str(train["date"].max()),
            "embargo": str(embargo),
            "first_test": str(test["date"].min()),
            "train_n": len(train),
            "test_n": len(test),
        }
        print(meta, flush=True)
        metadata.append(meta)
        result.append(test.drop(COLS).with_columns([pl.Series(name, values) for name, values in out.items()]))
    return pl.concat(result), metadata


def main(design):
    OUT.mkdir(exist_ok=True, parents=True)
    if not design and not (OUT / "selection.json").exists():
        raise RuntimeError("Run the development study before the evaluation.")
    log = []
    for kind, a in zip(("direct", "break"), sample(date(2021, 10, 22) if design else END)):
        pred, stats = folds(a, kind, design)
        path = CACHE / (kind + "_early.parquet")
        if not design:
            earlier = pl.read_parquet(path)
            check = pred.filter(c("date") < START)
            assert check.select(KEY).equals(earlier.select(KEY))
            for model in ["tree", "ridge", "blend"]:
                np.testing.assert_allclose(check[model].to_numpy(), earlier[model].to_numpy(), atol=1e-6)
            path = CACHE / (kind + ".parquet")
        pred.write_parquet(path)
        log.extend(stats)
    (OUT / ("early_folds.json" if design else "folds.json")).write_text(json.dumps(log, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--design", action="store_true")
    main(p.parse_args().design)
