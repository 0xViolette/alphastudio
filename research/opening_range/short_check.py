"""Exploratory execution stresses after comparing the two sides. No further rule selection."""

from dataclasses import replace

import numpy as np
import pandas as pd
import polars as pl
from polars import col as c

from research.opening_range import evaluate, tape, trades
from research.opening_range.daily import MARKET, OUT, WORK
from research.opening_range.fetch import DIRECTORY
from research.opening_range.study import END, START, SURGE

SHORT = replace(SURGE, direction="short")


def replay(t):
    """Rescan the trigger bars independently. Wait one more minute to enter and reset the hard stop."""
    rows = []
    for symbol, group in t.partition_by("symbol", as_dict=True).items():
        days = group["date"].to_numpy().astype("datetime64[D]").astype("int64")
        o, h, l, _, v = tape.grid(DIRECTORY / (symbol[0] + ".parquet"), days)
        for i, row in enumerate(group.iter_rows(named=True)):
            scale = row["scale"]
            trigger = l[i, :5][v[i, :5] > 0].min() * scale
            assert np.isclose(trigger, row["trigger"])
            crosses = np.flatnonzero((v[i] > 0) & (l[i] * scale <= trigger) & (np.arange(tape.MINUTES) >= 6))
            first = crosses[0]
            assert first == row["enter"]
            risk = row["atr"] / 2
            result = {"date": row["date"], "symbol": row["symbol"]}
            for delay in (0, 1):
                candidates = np.flatnonzero(v[i, first + delay : tape.EXIT] > 0)
                if not len(candidates):
                    continue
                start = first + delay + candidates[0]
                entry = o[i, start] * scale
                if not delay:
                    entry = min(entry, trigger)
                stop = entry + risk
                hits = np.flatnonzero(h[i, start : tape.EXIT] * scale >= stop)
                if len(hits):
                    finish = start + hits[0]
                    cover = stop if finish == start else max(stop, o[i, finish] * scale)
                else:
                    finish = tape.EXIT
                    cover = o[i, finish] * scale
                if not delay:
                    np.testing.assert_allclose([entry, cover, finish], [row["entry"], row["exit50"], row["time50"]])
                    result["cover_vol"] = v[i, finish] / scale
                    result["through"] = l[i, first] * scale < trigger
                    result["stop"] = bool(len(hits))
                else:
                    result.update(later_price=entry, later_cover=cover, later_minute=start)
            rows.append(result)
    return t.join(pl.DataFrame(rows), on=["symbol", "date"], how="left").sort("date", "rank")


def benchmark(t):
    """Return on shorting the Nifty spot index during each equity's holding interval as a beta-one control."""
    a = pl.read_parquet(MARKET / "nse/nifty/1m/candles.parquet", columns=["time", "open"])
    when = (a["time"].to_numpy() + 19800) // 60
    ix = pd.Series(a["open"].to_numpy(), index=when)
    ix = ix[~ix.index.duplicated(keep="last")]
    base = t["date"].to_numpy().astype("datetime64[D]").astype("int64") * 1440 + 555
    market = (
        1 - ix.reindex(base + t["time50"].to_numpy()).to_numpy() / ix.reindex(base + t["enter"].to_numpy()).to_numpy()
    )
    good = np.isfinite(market) & (t["time50"].to_numpy() > t["enter"].to_numpy())
    notional = t["notional"].to_numpy()[good]
    pnl = t["net"].to_numpy()[good]
    print(
        "Nifty matches",
        good.sum(),
        "market bp",
        1e4 * np.average(market[good], weights=notional),
        "excess bp",
        1e4 * (pnl - notional * market[good]).sum() / notional.sum(),
    )
    return t.with_columns(nifty_short=pl.Series(np.where(good, market, np.nan)))


def main():
    trend = pd.read_csv(WORK / "chandelier.csv", parse_dates=["date"], index_col="date")
    dates = trend.index.to_numpy()
    frame = trades.universe().filter(c("date").is_between(START, END) & c("fo"))
    t = trades.simulate(frame, SHORT)
    t = benchmark(replay(t))
    print(
        "Cover participation > 10%",
        (t["qty"] > t["cover_vol"] * 0.1).sum(),
        "stop rate",
        t["stop"].mean(),
        "trades through",
        t["through"].mean(),
        "median hold",
        (t["time50"] - t["enter"]).median(),
        flush=True,
    )
    t.write_csv(OUT / "short_replay.csv")
    stats = []

    def measure(name, a):
        p = evaluate.daily(a, dates)
        combo, details = evaluate.compare(trend, p, False)
        stats.append({"case": name} | evaluate.statistics(a, p) | details | evaluate.confidence(combo, 21))

    measure("base", t)
    # Use actual print volume only to debit extra impact, never to omit a bad trade.
    impact = (
        0.002
        * t["qty"]
        * (
            t["entry"] * (t["qty"] > 0.10 * t["print_vol"]).cast(pl.Float64)
            + t["exit50"] * (t["qty"] > 0.10 * t["cover_vol"]).cast(pl.Float64)
        )
    )
    for slip in [5, 10]:
        stressed = trades.ledger(
            t, t["entry"].to_numpy(), t["exit50"].to_numpy(), t["qty"].to_numpy(), t["side"].to_numpy(), slip
        )
        measure(f"{slip}bp plus 20bp on thin fills", stressed.with_columns(net=c("net") - impact))
    for label, rule in [
        ("10bp", replace(SHORT, slip=10)),
        ("15bp", replace(SHORT, slip=15)),
        ("4x volume", replace(SHORT, minrv=4)),
        ("6x volume", replace(SHORT, minrv=6)),
        ("15min", replace(SHORT, minutes=15)),
        ("25% ATR", replace(SHORT, stop=25)),
        ("0.5% open volume", replace(SHORT, cap_open=0.005)),
        ("0.5% open volume and 10bp", replace(SHORT, cap_open=0.005, slip=10)),
        ("average volume >= 1M", replace(SHORT, liquidity=False)),
        ("ordinary volume", replace(SHORT, minrv=1)),
    ]:
        a = frame.filter(c("rvol") < 2) if label == "ordinary volume" else frame
        measure(label, trades.simulate(a, rule))
    measure("rank both first", trades.simulate(frame, SURGE).filter(c("side") == -1))
    missed = t.filter(c("later_price").is_not_null())
    for slip in [5, 10]:
        measure(
            "next minute " + str(slip) + "bp",
            trades.ledger(
                missed,
                missed["later_price"].to_numpy(),
                missed["later_cover"].to_numpy(),
                missed["qty"].to_numpy(),
                missed["side"].to_numpy(),
                slip,
            ),
        )
    best = t.group_by("date").agg(c("net").sum()).sort("net", descending=True).head(5)
    measure("omit best five dates", t.join(best.select("date"), on="date", how="anti"))
    pd.DataFrame(stats).to_csv(OUT / "short_stress.csv", index=False)


if __name__ == "__main__":
    main()
