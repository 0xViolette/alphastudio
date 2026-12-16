"""Two days of bids and asks of stock futures from Nubra, to measure what trading them costs. Run it only while no live
run uses the account.

    uv run python -m research.partner_models.quotes"""

from __future__ import annotations

import polars as pl

from live.nubra.sdk import PAISE, Nubra
from market import store
from research.equities.nubra import HISTORY_RATE, Paced, history
from research.opening_range.contracts import symbols

DAYS = ["2026-12-09", "2026-12-22"]
MONTH = "26DEC"  # the front contract on both days, expiring on 29 December
FIELDS = {"close": "close", "l1bid": "bid", "l1ask": "ask", "cumulative_volume": "volume"}


def main() -> None:
    folder = store.folder("nse", "stock-futures", "1m", {"from": "Nubra history", "note": f"minutes of {DAYS}, rupees"})
    listed = symbols()
    latest = max(stamp for stamp, _, _ in listed)
    names = sorted(f"{symbol}{MONTH}FUT" for stamp, symbol, _ in listed if stamp == latest)
    market = Nubra.login(store.ROOT.parents[1] / "nubra", "prod").market_data
    paced = Paced(HISTORY_RATE)
    frame = pl.concat([history(market, paced, names, FIELDS, day, day, "1m", "FUT") for day in DAYS])
    store.write(frame.with_columns(pl.col("close", "bid", "ask") / PAISE).sort("key", "time"), folder / "quotes.parquet")
    print(f"{frame['key'].n_unique()} of {len(names)} contracts, {frame.height} rows")


if __name__ == "__main__":
    main()
