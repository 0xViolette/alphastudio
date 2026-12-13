"""Pre-trade ranking and eligibility, execution, fixed design grid and choice."""

import json
from datetime import date
from itertools import product

import numpy as np
import pandas as pd
import polars as pl
from polars import col as c

from research.intraday_ml.panel import CACHE, OUT
from research.opening_range import evaluate, trades
from research.opening_range.daily import WORK
from research.opening_range.study import START

RULES = list(product(["direct", "break", "filter"], ["ridge", "tree", "blend"], [15, 25, 40]))


def panels(design):
    suffix = "_early" if design else ""
    tables = {}
    for kind in ["direct", "break"]:
        a = pl.read_parquet(CACHE / (kind + suffix + ".parquet"))
        tables[kind] = a if design else a.filter(c("date") >= START)
    tables["filter"] = tables["break"]
    return tables


def select(data, rule):
    kind, model, cut = rule
    direct = kind == "direct"
    a = data.filter(c("eligible") & c(model).is_finite())
    if kind == "filter":
        a = a.filter(c("rvol") >= 5)
    a = a.with_columns(
        score=c(model).abs() if direct else c(model),
        side=c(model).sign().cast(pl.Int8) if direct else pl.lit(-1),
        reference=c("last") if direct else c("trigger"),
    )
    ordering = "rvol" if kind == "filter" else "score"
    a = a.sort(["date", ordering, "symbol"], descending=[False, True, False])
    a = a.with_columns(slot=c("symbol").cum_count().over("date")).filter((c("slot") <= 5) & (c("score") >= cut))
    return a.with_columns(
        units=pl.min_horizontal(600000 / c("reference"), 12000 / c("atr"), 0.005 * c("openvol")).floor().cast(pl.Int64)
    ).filter(c("units") > 0)


def fills(a, kind, slip=5, delay=6, impact=0):
    if kind == "direct":
        t = a.filter(c("t" + str(delay)) >= 0).with_columns(
            enter=c("t" + str(delay)),
            entry=c("p" + str(delay)),
            print_vol=c("v" + str(delay)),
            exit_vol=c("v360"),
            cover=pl.when(c("t360") >= 0).then(c("p360")).otherwise(c("fallback") * (1 - 0.05 * c("side"))),
            exit_min=c("t360"),
            late=c("t360") != pl.when(c("date") >= date(2026, 8, 3)).then(355).otherwise(360),
        )
    else:
        t = a.filter(c("enter") >= 0).with_columns(cover=c("exit50"), exit_min=c("time50"))
        if "exit_vol" not in t.columns:
            t = t.with_columns(exit_vol=pl.when(c("time50") == 360).then(c("v360")).otherwise(None))
    out = trades.ledger(
        t, t["entry"].to_numpy(), t["cover"].to_numpy(), t["units"].to_numpy(), t["side"].to_numpy(), slip
    )
    thin_buy = c("qty") > c("print_vol") * 0.1
    thin_exit = (c("qty") > c("exit_vol") * 0.1).fill_null(False)
    out = out.with_columns(
        thin_entry=thin_buy,
        thin_exit=thin_exit,
        extra=impact
        * 0.0001
        * c("qty")
        * (thin_buy.cast(pl.Float64) * c("entry") + thin_exit.cast(pl.Float64) * c("cover")),
    )
    return out.with_columns(net=c("net") - c("extra"))


def grid(data, days):
    rows = []
    for rule in RULES:
        kind, model, cut = rule
        a = select(data[kind], rule)
        t = fills(a, kind)
        path = evaluate.daily(t, days)
        ann = len(days) * 365.25 / (days[-1] - days[0]).days
        sr = (
            path.strategy_pnl.mean() / path.strategy_pnl.std() * np.sqrt(ann) if path.strategy_pnl.std() > 0 else np.nan
        )
        rows.append(
            {"kind": kind, "model": model, "cut": cut, "orders": len(a), "fixed_sharpe": sr}
            | evaluate.statistics(t, path)
        )
    return pd.DataFrame(rows)


def design():
    days = pl.read_parquet(WORK / "calendar.parquet").filter(
        c("date").is_between(date(2020, 5, 1), START, closed="left")
    )
    results = grid(panels(True), pd.DatetimeIndex(days["date"].to_numpy()))
    results.to_csv(OUT / "design.csv", index=False)
    ok = results[(results.trades >= 100) & (results.pnl > 0)]
    top = (ok if len(ok) else results).sort_values("fixed_sharpe", ascending=False, kind="stable").iloc[0]
    choice = {"kind": top.kind, "model": top.model, "cut": int(top.cut), "passes": bool(len(ok))}
    print(choice, flush=True)
    (OUT / "selection.json").write_text(json.dumps(choice, indent=2))


if __name__ == "__main__":
    design()
