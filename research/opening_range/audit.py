"""Distinguish tradeable returns from close/open marks, market drift and cohort bias."""

import json

import numpy as np
import pandas as pd
import polars as pl
from polars import col as c

from research.opening_range.daily import MARKET, OUT, WORK
from research.opening_range.fetch import DIRECTORY
from research.opening_range.study import END, REPORT, START


def daily_proxy():
    """Untradeable diagnostic. Apply the approximate signal at the daily close in the broader history."""
    a = pl.read_parquet(WORK / "history.parquet").sort("key", "ord")
    symbols = [f.stem for f in DIRECTORY.glob("*.parquet")]
    a = a.with_columns(
        prior_vol=c("vol").shift().over("key"),
        prior_adv=c("adv").shift().over("key"),
        prior_span=c("span").shift().over("key"),
        rv=c("volume") / c("roll").shift().over("key"),
        gap=(c("open") / c("adj_factor")).shift(-1).over("key") / (c("close") / c("adj_factor")) - 1,
        valid=c("ord").shift(-1).over("key") == c("ord") + 1,
        adjacent=c("ord").shift().over("key") == c("ord") - 1,
        archived=c("symbol").is_in(symbols),
    )
    m = c("ret")
    a = a.filter(
        c("date").is_between(START, END, closed="left")
        & (c("open") >= 100)
        & (c("prior_adv") >= 1e8)
        & (c("prior_span") <= 22)
        & c("adjacent")
        & (m >= 2 * c("prior_vol"))
        & (m < 0.19)
        & ((m - 0.05).abs() > 0.0015)
        & ((m - 0.10).abs() > 0.0015)
        & (c("high") > c("low"))
    )
    rows = []
    for name, mask in [("4x or more", c("rv") >= 4), ("1-2x", c("rv").is_between(1, 2, closed="left"))]:
        for archived in [True, False]:
            b = a.filter(mask & (c("archived") == archived))
            gap = b.filter(c("valid"))["gap"]
            rows.append(
                {
                    "volume": name,
                    "archived": archived,
                    "events": len(b),
                    "missing": len(b) - len(gap),
                    "gross_gap_bp": gap.mean() * 1e4,
                    "median_bp": gap.median() * 1e4,
                    "win": (gap > 0).mean(),
                }
            )
    return pd.DataFrame(rows)


def nifty(dates):
    """Same clock as the stock marks. Require all ten index minutes and the exact next exchange date."""
    x = pd.DataFrame(
        pl.read_parquet(MARKET / "nse/nifty/1m/candles.parquet", columns=["time", "close"]).to_dict(as_series=False)
    )
    local = pd.to_datetime(x.time, unit="s") + pd.Timedelta(minutes=330)
    x["date"] = local.dt.normalize()
    x["minute"] = local.dt.hour * 60 + local.dt.minute
    x = x.drop_duplicates(subset=["date", "minute"], keep="last")

    def window(start):
        y = x[x.minute.between(start, start + 4)].groupby("date").close.agg(["count", "mean"])
        return y.loc[y["count"] == 5, "mean"].reindex(dates)

    return window(560).shift(-1) / window(905) - 1


def audits():
    dates = pd.DatetimeIndex(pl.read_parquet(WORK / "calendar.parquet")["date"].to_numpy())
    rows = []
    for case in sorted(REPORT):
        case = case.replace(" ", "_")
        t = pd.read_csv(OUT / (case + "_fills.csv"), parse_dates=["date"])
        x = pd.read_csv(OUT / (case + "_daily.csv"), index_col="date", parse_dates=["date"])
        np.testing.assert_allclose(t.net.sum(), x.strategy_pnl.sum(), atol=0.001)
        np.testing.assert_allclose(t.net, t.gross - t.fees - t.slippage - t.get("extra", 0), atol=0.001)
        assert not t.duplicated(["date", "symbol"]).any()
        assert t.date.between(pd.Timestamp(START), pd.Timestamp(END)).all()
        assert x.index.equals(dates[(dates >= pd.Timestamp(START)) & (dates <= pd.Timestamp(END))])
        if case != "overnight":
            assert (pd.to_datetime(t.stamp) < t.date).all() and (pd.to_datetime(t.expiry) >= t.date).all()
            assert (t.enter >= 6).all()
        by_symbol = t.groupby("symbol").net.sum()
        by_day = t.groupby("date").net.sum()
        clean = t.matched & t.volume_check.between(0.9, 1.1)
        row = {
            "case": case,
            "names": t.symbol.nunique(),
            "orders": len(t),
            "days": t.date.nunique(),
            "total_pnl": t.net.sum(),
            "unmatched": (~clean).sum(),
            "clean_pnl": t.net[clean].sum(),
            "worst_trade": t.net.min(),
            "best_trade": t.net.max(),
            "worst_cohort": by_day.min(),
            "ex_best_5_dates": t.net.sum() - by_day.nlargest(5).sum(),
            "ex_best_5_names": t.net.sum() - by_symbol.nlargest(5).sum(),
            "median_trade_bp": (t.net / t.notional).median() * 1e4,
            "worst_cash_buffer": x.screen.min(),
            "peak_exposure": x.exposure.max(),
        }
        if case == "overnight":
            idx = t.date.map(nifty(dates))
            ok = idx.notna()
            fx = t.notional[ok].sum()
            row.update(
                nifty_matches=ok.sum(),
                nifty_bp=(t.notional * idx).sum() / fx * 1e4,
                excess_bp=(t.net[ok] - t.notional[ok] * idx[ok]).sum() / fx * 1e4,
            )
            stages = [("buy_or_sell", "close"), ("close", "nextopen"), ("nextopen", "cover_or_sell")]
            good = t.nextopen.notna() & ~t.bad_exit
            for start, end in stages:
                row[start + "_to_" + end + "_bp"] = (
                    ((t[end] - t[start]) * t.qty)[good].sum() / t.notional[good].sum() * 1e4
                )
            row["complete"] = good.sum()
            row["invalid_exit_low"] = (t.cover_or_sell < t.price_check * 0.997).sum()
        rows.append(row)
    return pd.DataFrame(rows)


def coverage():
    tree = json.loads((DIRECTORY / "tree.json").read_bytes())["tree"]
    archive = {x["path"][:-8] for x in tree if x["path"].endswith(".parquet") and "INDEX" not in x["path"]}
    have = {f.stem for f in DIRECTORY.glob("*.parquet")}
    print("Archive", len(archive), "missing", sorted(archive - have))
    names = pl.read_parquet(WORK / "contracts.parquet")
    names = names.filter(c("month").dt.offset_by("1mo") > START)
    counts = (
        names.group_by("month")
        .agg(pl.len().alias("listed"), c("symbol").is_in(sorted(have)).sum().alias("covered_by_name"))
        .sort("month")
    )
    return counts


if __name__ == "__main__":
    coverage().write_csv(OUT / "coverage.csv")
    audits().to_csv(OUT / "audit.csv", index=False)
    daily_proxy().to_csv(OUT / "broad.csv", index=False)
