"""Hold event dates and slot counts fixed. Change only trade direction or the stock selection."""

from dataclasses import replace

import pandas as pd
import polars as pl
from polars import col as c

from research.intraday_ml.incremental import reserve
from research.intraday_ml.panel import OUT
from research.intraday_ml.strategy import fills, panels, select
from research.opening_range import trades
from research.opening_range.study import START, SURGE


def controls(data, orders, free, part):
    follow = pl.when(c("last") >= c("price")).then(1).otherwise(-1)
    counts = free.group_by("date").len()
    # For the activity control reserve exactly as many positions as the tree did that morning.
    universe = data.join(orders.select("date", "symbol"), on=["date", "symbol"], how="anti")
    top = (
        select(universe.with_columns(dummy=c("rvol")), ("direct", "dummy", 0))
        .join(counts, on="date")
        .filter(c("slot") <= c("len"))
    )
    rows = []
    for name, a, side in [
        ("tree", free, c("side")),
        ("same stocks follow", free, follow),
        ("same stocks fade", free, -follow),
        ("same stocks sell", free, pl.lit(-1)),
        ("highest volume follow", top, follow),
        ("highest volume fade", top, -follow),
        ("highest volume sell", top, pl.lit(-1)),
    ]:
        t = fills(a.with_columns(side=side), "direct")
        rows.append(
            {
                "sample": part,
                "control": name,
                "n": len(t),
                "net": t["net"].sum(),
                "net_bp": t["net"].sum() / t["notional"].sum() * 1e4 if len(t) else None,
                "win": (t["net"] > 0).mean(),
            }
        )
    return pd.DataFrame(rows)


def main():
    raw = trades.universe().filter((c("date") >= START) & (c("window") == 5) & c("fo"))
    orders = trades.shortlist(raw, replace(SURGE, direction="short"))
    data = panels(False)["direct"]
    free = reserve(select(data, ("direct", "tree", 40)), orders)
    table = controls(data, orders, free, "2021-25")
    print(table)
    table.to_csv(OUT / "controls.csv", index=False)


if __name__ == "__main__":
    main()
