"""Compare 2026 accounts on identical opening equity and audit actual candidate minute prints."""

from pathlib import Path

import numpy as np
import pandas as pd
import polars as pl
from polars import col as c

from research.intraday_ml.forward import pathstats
from research.intraday_ml.panel import CACHE, OUT
from research.intraday_ml.prepare_forward import DEST
from research.opening_range import evaluate, trades


def inspect(t):
    qty = []
    for d, group in t.partition_by("date", as_dict=True).items():
        day = pl.read_parquet(DEST / (str(d[0]) + ".parquet"))
        for r in group.iter_rows(named=True):
            stock = day.filter(c("symbol") == r["symbol"])
            scale = r["price"] / stock["Open"][0]
            if abs(scale - 1) < 0.003:
                scale = 1.0
            end = r["exit_min"]
            assert end <= (355 if d[0].isoformat() >= "2026-08-03" else 360)
            for tick, price in [(r["enter"], r["entry"]), (end, r["cover"])]:
                x = stock.filter(c("minute") == tick).row(0, named=True)
                if not x["Low"] * scale - 1e-6 <= price <= x["High"] * scale + 1e-6:
                    raise ValueError((d, r["symbol"], tick, price, x))
            qty.append({"date": d[0], "symbol": r["symbol"], "audit_volume": x["Volume"] / scale})
    return t.join(pl.DataFrame(qty), on=["date", "symbol"], how="left")


def price(t, slip):
    x = trades.ledger(
        t, t["buy_or_sell"].to_numpy(), t["cover_or_sell"].to_numpy(), t["qty"].to_numpy(), t["side"].to_numpy(), slip
    )
    if slip == 5:
        np.testing.assert_allclose(t["net"].to_numpy(), x["net"].to_numpy(), atol=0.001)
    return x


def main():
    trend = pd.read_csv(CACHE / "chandelier.csv", parse_dates=["date"], index_col="date")
    held = trend.loc["2026":]
    start = trend.loc[:"2025"].base.iloc[-1]

    def returns(pnl):
        return pnl / (start + pnl.cumsum().shift(fill_value=0))

    data = {}
    for case in ["simple", "primary", "break_ensemble", "break_tree", "direct_tree", "direct_ensemble", "original"]:
        validation = OUT / (case + "_validation.csv")
        past = OUT / (case + "_fills.csv")
        if case == "original":
            validation = OUT / "forward_original_fills.csv"
            past = Path("reports/opening_range/surge_short_fills.csv")
        new = pl.read_csv(validation, try_parse_dates=True)
        if case == "original":
            new = new.with_columns(exit_min=c("time50"), cover=c("exit50"))
        data[case] = (pl.read_csv(past, try_parse_dates=True), new)
    # Replay minute highs, lows and quantity for signals of interest.
    for name in ["break_ensemble", "primary", "original", "direct_tree"]:
        a, b = data[name]
        data[name] = (a, inspect(b))
    results = []
    for fee in [5, 10, 15]:
        ref = {}
        for name, (a, b) in data.items():
            first = evaluate.daily(price(a, fee), trend.loc[:"2025"].index)
            last = evaluate.daily(price(b, fee), held.index)
            all_days = pd.concat([first, last])
            _, metrics = evaluate.compare(trend, all_days, False)
            ref[name] = last.strategy_pnl
            share = returns(held.pnl + ref[name])
            same = pathstats(share)
            difference = ref[name] - ref["simple"]
            interval = evaluate.confidence(
                pd.DataFrame(
                    {"strategy_pnl": difference, "solo_return": returns(held.pnl + ref["simple"]), "return": share}
                ),
                21,
            )
            extra = {}
            if "audit_volume" in b.columns:
                thin = (b["qty"] > b["print_vol"] * 0.1) | (b["qty"] > b["audit_volume"] * 0.1)
                charge = (
                    b["qty"]
                    * (
                        (b["qty"] > b["print_vol"] * 0.1).cast(pl.Float64) * b["entry"]
                        + (b["qty"] > b["audit_volume"] * 0.1).cast(pl.Float64) * b["cover"]
                    )
                    * 0.002
                ).sum()
                extra = {"thin": thin.sum(), "thin_net": ref[name].sum() - charge}
            results.append(
                {
                    "strategy": name,
                    "slip": fee,
                    "net_2026": ref[name].sum(),
                    "net_all": all_days.strategy_pnl.sum(),
                    "corr_2026": ref[name].corr(returns(held.pnl)),
                    "vs_simple": difference.sum(),
                    "same_cap_return": same["period"],
                    "same_cap_sharpe": same["sharpe"],
                    "same_cap_dd": same["dd"],
                }
                | interval
                | metrics
                | extra
            )
    pd.DataFrame(results).to_csv(OUT / "review.csv", index=False)


if __name__ == "__main__":
    main()
