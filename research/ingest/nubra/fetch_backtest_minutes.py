"""Extend the backtest's NIFTY minutes from Nubra's history, now Dhan is gone: nse/nifty/1m (index candles) and
nse/nifty-atm-options/1m (the ATM call and put of month 1, the front monthly expiry, and month 2, the next). A
day's rows are fetched whole; from SINCE on Nubra's rows replace whatever was there, and both files are copied to
data/raw/dhan-backup/ the first time. Each minute's strike is the multiple of 50 nearest the index close, as in
the Dhan rows. Read-only history calls on the PROD login, run after the close with the live run stopped.

Usage: uv run python research/ingest/nubra/fetch_backtest_minutes.py [--since 2026-11-05] [--to 2026-12-18]"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from market import calendar as cal  # noqa: E402
from market import store  # noqa: E402
from market.instrument import Instrument, atm  # noqa: E402

STRIKE_STEP = 50
SYMBOLS_PER_REQUEST = 10
OHLC = ("open", "high", "low", "close")
FROM, TO = cal.hm(9, 15), cal.hm(15, 46)  # a day's window: F&O trades to 15:45 from 7 Dec 2026
INDEX = ROOT / "data/market/nse/nifty/1m/candles.parquet"
OPTIONS = ROOT / "data/market/nse/nifty-atm-options/1m/candles.parquet"
BACKUP = ROOT / "data/raw/dhan-backup"

type Candles = Sequence[tuple[float, float, float, float, float]]  # (minute start, open, high, low, close)
type Fetch = Callable[[str, list[str], float, float], Mapping[str, Candles]]  # kind, symbols, since, until


def months_held(day: int) -> tuple[str, str]:
    """(month 1, month 2) on [day]: the first monthly expiry on or after it, and the one after that. The last
    Tuesday stands for the expiry: it moves back only past holidays, which have no rows, and the symbols name
    only the month."""
    year, month = int(cal.date_of_day(day)[:4]), int(cal.date_of_day(day)[4:6])
    expiries = []
    while len(expiries) < 2:
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        expiry = cal.previous_monthly(f"{year}{month:02d}01")  # the last Tuesday of the month before
        if cal.day_of_date(expiry) >= day:
            expiries.append(expiry)
    return expiries[0], expiries[1]


def option_rows(index: Candles, legs: Mapping[str, Candles], months: tuple[str, str]) -> list[dict]:
    """A row for each minute, month and right whose ATM leg has a candle, as in nifty-atm-options/1m."""
    candles = {symbol: {int(t): ohlc for t, *ohlc in rows} for symbol, rows in legs.items()}
    rows = []
    for t, *_, close in index:
        strike = atm(close, STRIKE_STEP)
        for month, expiry in enumerate(months, start=1):
            for right, side in (("call", "CE"), ("put", "PE")):
                ohlc = candles.get(Instrument(expiry, strike, side).symbol, {}).get(int(t))
                if ohlc:
                    rows.append({"time": int(t), "month": month, "right": right, "strike": float(strike),
                                 "spot": close, **dict(zip(OHLC, ohlc))})
    return rows


def symbols_needed(index: Candles, months: tuple[str, str]) -> list[str]:
    strikes = {atm(close, STRIKE_STEP) for *_, close in index}
    return sorted(Instrument(expiry, strike, side).symbol
                  for expiry in months for strike in strikes for side in ("CE", "PE"))


def fetch_day(fetch: Fetch, day: int) -> tuple[list[dict], list[dict]]:
    """[day]'s index candles and ATM option rows; none when the market was shut."""
    since, until = cal.at(day, FROM), cal.at(day, TO)
    index = sorted(fetch("INDEX", ["NIFTY"], since, until).get("NIFTY", ()))
    if not index:
        return [], []
    months = months_held(day)
    symbols = symbols_needed(index, months)
    legs = {}
    for first in range(0, len(symbols), SYMBOLS_PER_REQUEST):
        legs |= fetch("OPT", symbols[first:first + SYMBOLS_PER_REQUEST], since, until)
    index_rows = [{"time": int(t), **dict(zip(OHLC, ohlc)), "volume": 0.0} for t, *ohlc in index]
    return index_rows, option_rows(index, legs, months)


def splice(old: pl.DataFrame, new: list[dict], since: float) -> pl.DataFrame:
    """[old] before [since], then [new], in time order."""
    added = pl.DataFrame(new, schema=old.schema, orient="row") if new else old.clear()
    return pl.concat([old.filter(pl.col("time") < since), added]).sort("time", maintain_order=True)


def nubra_fetch() -> Fetch:
    from live.nubra.history import MinuteHistory
    from live.nubra.sdk import Nubra
    history = MinuteHistory(Nubra.login(ROOT / "nubra", "prod"))
    return lambda kind, symbols, since, until: history.series(kind, symbols, OHLC, since, until)


def weekdays(since: date, to: date) -> list[int]:
    days = range(cal.day_of_date(f"{since:%Y%m%d}"), cal.day_of_date(f"{to:%Y%m%d}") + 1)
    return [day for day in days if cal.weekday(day) < 5]


def note_source(path: Path, since: date) -> None:
    described = path.parent / "source.json"
    source = json.loads(described.read_text())
    source["from"] = (f"Dhan to {since - timedelta(days=1)}, Nubra PROD history from {since} "
                      "(research/ingest/nubra/fetch_backtest_minutes.py)")
    described.write_text(json.dumps(source, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since", type=date.fromisoformat, default=date(2026, 11, 5))
    parser.add_argument("--to", type=date.fromisoformat, default=date(2026, 12, 18))
    args = parser.parse_args()

    days = weekdays(args.since, args.to)
    fetch = nubra_fetch()
    index_rows, option_rows_ = [], []
    sessions = []
    for day in days:
        index, options = fetch_day(fetch, day)
        if index:
            sessions.append(day)
        index_rows += index
        option_rows_ += options
        print(f"{cal.date_of_day(day)}: {len(index)} index minutes, {len(options)} option rows", flush=True)

    shut = [cal.date_of_day(day) for day in days if day not in sessions]
    print(f"{len(sessions)} sessions; no index data on {', '.join(shut) or 'none'}")
    if not sessions:
        sys.exit("nothing fetched; nothing written")

    since = cal.at(cal.day_of_date(f"{args.since:%Y%m%d}"), 0)
    BACKUP.mkdir(parents=True, exist_ok=True)
    for path, rows in ((INDEX, index_rows), (OPTIONS, option_rows_)):
        backup = BACKUP / f"{path.parent.parent.name}-1m-candles.parquet"
        if not backup.exists():
            shutil.copy2(path, backup)
        spliced = splice(pl.read_parquet(path), rows, since)
        store.write(spliced, path)
        note_source(path, args.since)
        print(f"{path.relative_to(ROOT)}: {spliced.height} rows, to {cal.show(spliced['time'].max())}")


if __name__ == "__main__":
    main()
