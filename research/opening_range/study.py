"""Replay the pre-specified tests and export dated trades, account paths and comparisons."""

from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import polars as pl
from polars import col as c

from research.opening_range import contracts, evaluate, overnight, trades
from research.opening_range.daily import OUT, WORK
from research.opening_range.trades import Setup

START = date(2021, 10, 25)
END = date(2025, 12, 31)
PAPER = Setup()
SURGE = Setup(picks=5, liquidity=True, minrv=5.0, stop=50)
LATE = overnight.Overnight()
PRIMARY = {"paper", "surge", "overnight"}
REPORT = PRIMARY | {"surge short"}


def listings():
    table = pl.DataFrame(contracts.symbols(), schema=["stamp", "symbol", "expiry"], orient="row")
    table = table.with_columns(month=c("stamp").dt.truncate("1mo").dt.offset_by("1mo"))
    if table.select("month", "symbol").n_unique() != table.height:
        raise ValueError("Duplicate listings")
    table.write_parquet(WORK / "contracts.parquet")
    return table


def cases():
    return {
        "paper": PAPER,
        "immediate": replace(PAPER, immediate=True),
        "optimistic": replace(PAPER, optimistic=True),
        "size cap": replace(PAPER, cap_open=0.005),
        "fees only": replace(PAPER, slip=0),
        "four times cap": replace(PAPER, leverage=4),
        "15 min": replace(PAPER, minutes=15),
        "30 min": replace(PAPER, minutes=30),
        "60 min": replace(PAPER, minutes=60),
        "long all": replace(PAPER, direction="long", eligible="all"),
        "paper all diagnostic": replace(PAPER, eligible="all"),
        "surge": SURGE,
        "surge optimistic": replace(SURGE, optimistic=True),
        "surge size cap": replace(SURGE, cap_open=0.005),
        "surge 10bp": replace(SURGE, slip=10),
        "surge 15bp": replace(SURGE, slip=15),
        "surge 4x volume": replace(SURGE, minrv=4),
        "surge 6x volume": replace(SURGE, minrv=6),
        "surge 25% ATR": replace(SURGE, stop=25),
        "surge 15 min": replace(SURGE, minutes=15),
        "surge short": replace(SURGE, direction="short"),
        "surge long": replace(SURGE, direction="long"),
        "surge long all": replace(SURGE, direction="long", eligible="all"),
        "overnight": LATE,
        "10bp": replace(LATE, slip=10),
        "15bp": replace(LATE, slip=15),
        "half participation": replace(LATE, participation=0.005),
        "later buy": replace(LATE, entry="later"),
        "later exit": replace(LATE, exit="slow"),
        "five child orders": replace(LATE, child_orders=5),
        "5 children and 10bp": replace(LATE, child_orders=5, slip=10),
        "close marks": replace(LATE, entry="markbuy", exit="marksell"),
        "extremes": replace(LATE, entry="worstbuy", exit="worstsell"),
        "3x volume": replace(LATE, volume=3),
        "5x volume": replace(LATE, volume=5),
        "1.5 sigma": replace(LATE, shock=1.5),
        "2.5 sigma": replace(LATE, shock=2.5),
        "ordinary volume rally": replace(LATE, volume=1, max_volume=2),
        "volume no rally": replace(LATE, shock=0, max_shock=1),
        "one slot": replace(LATE, slots=1, fraction=0.1),
    }


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    trend = pd.read_csv(WORK / "chandelier.csv", parse_dates=["date"], index_col="date")
    calendar = pl.read_parquet(WORK / "calendar.parquet")["date"].to_numpy()
    prior = listings()
    if prior["month"].n_unique() != 68:
        raise ValueError("Incomplete monthly F&O archive")
    print("Solo", evaluate.performance(trend.pnl), flush=True)
    full, late = trades.universe(), trades.universe(overnight=True)
    print("symbols", full["symbol"].n_unique(), late["symbol"].n_unique(), flush=True)
    rows, checks, years = [], [], []
    for part, start, stop in [("design", date(2020, 5, 1), date(2021, 10, 22)), ("test", START, END)]:
        sessions = calendar[(calendar >= np.datetime64(start)) & (calendar <= np.datetime64(stop))]
        intraday = full.filter(c("date").is_between(start, stop))
        evening = late.filter(c("date").is_between(start, stop, closed="left"))
        for name, rule in cases().items():
            night = isinstance(rule, overnight.Overnight)
            if night:
                t, orders = overnight.simulate(evening, rule)
                detail = {"missed": orders - t.height, "thin": t["thin"].sum(), "bad_exit": t["bad_exit"].sum()}
            else:
                t = trades.simulate(intraday, rule)
                suffix = "_now" if rule.immediate else ""
                detail = {
                    "entry_stops": int((t["enter" + suffix] == t["time" + str(rule.stop) + suffix]).sum()),
                    "late_exit": t["late"].sum(),
                    "large": int((t["qty"] > t["print_vol" + suffix] * 0.10).sum()),
                }
            path = evaluate.daily(t, sessions, night)
            row = {"part": part, "name": name} | evaluate.statistics(t, path) | detail
            if part == "test":
                combo, perf = evaluate.compare(trend, path, night)
                row.update(perf)
                if name in REPORT:
                    slug = name.replace(" ", "_")
                    t.write_csv(OUT / (slug + "_fills.csv"))
                    combo.to_csv(OUT / (slug + "_daily.csv"), index_label="date")
                    for year, g in combo.groupby(combo.index.year):
                        single = (1 + g.solo_return).prod() - 1
                        together = (1 + g["return"]).prod() - 1
                        years.append(
                            {
                                "name": name,
                                "year": year,
                                "solo": single,
                                "combined": together,
                                "rupees": g.strategy_pnl.sum(),
                            }
                        )
                    for block in (5, 21, 63):
                        checks.append({"name": name, "block": block} | evaluate.confidence(combo, block))
            if name in PRIMARY:
                print(row, flush=True)
            rows.append(row)
    for file, values in [("comparison", rows), ("bootstrap", checks), ("yearly", years)]:
        pd.DataFrame(values).to_csv(OUT / (file + ".csv"), index=False)


if __name__ == "__main__":
    main()
