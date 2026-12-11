"""MCX's futures. Its site refuses scripts, so nothing here is held against the exchange: which contracts there are comes
from Fyers, its list of each day and one of those that had expired before. Options are left out: of the 18,000 listed few
trade, and nothing says which."""

from __future__ import annotations

import csv
import io
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

import polars as pl

from market.calendar import IST
from marketdata.contracts import Contract, symbol
from marketdata.fetch import Batch, Failed
from marketdata.official import from_web
from marketdata.wanted import evening, midnight

LIST = "https://public.fyers.in/sym_details/MCX_COM.csv"
SINCE = date(2018, 10, 10)  # Fyers' minutes of expired futures begin then
YEAR, DAY = timedelta(days=365), timedelta(days=1)
NAMES = {Contract("GOLDM", "20241031"): "GOLDM2431OCTFUT"}  # the only second contract of a month so far
EXPIRES, SYMBOL, UNDERLYING, RIGHT = 8, 9, 13, 16  # its columns; it has no names for them


def parse(text: str) -> list[Contract]:
    """The futures in a list. Raises Failed when it isn't one."""
    try:
        rows = [row for row in csv.reader(io.StringIO(text)) if row[SYMBOL].startswith("MCX:") and row[RIGHT] == "XX"]
        found = sorted(Contract(row[UNDERLYING], f"{datetime.fromtimestamp(int(row[EXPIRES]), IST):%Y%m%d}") for row in rows)
    except (IndexError, ValueError) as error:
        raise Failed(f"not a list of contracts: {error}") from error
    if not found:
        raise Failed("a list of contracts without a future of MCX")
    return found


def update(root: Path, today: date, get: Callable[[str], bytes | str | None] = from_web) -> None:
    """Keep the list of [today]: tomorrow's no longer has what expires today."""
    path = root / "mcx" / "listed" / f"{today}.parquet"
    if not path.exists():
        text = get(LIST) or ""
        keep(parse(text if isinstance(text, str) else text.decode()), path)


def update_past(root: Path, today: date, expiries: Callable[[str, date, date], list[date]]) -> None:
    """Keep, once, what had expired before the daily lists began. [expiries]: the days in at most a year that futures on
    the underlying of a contract expired."""
    path, found = root / "mcx" / "listed" / "expired.parquet", []
    if path.exists():
        return
    for underlying, one in {contract.underlying: contract for contract in futures(root, SINCE)}.items():
        since = SINCE
        while since < today:
            until = min(since + YEAR, today - DAY)
            found += [Contract(underlying, f"{day:%Y%m%d}") for day in expiries(f"MCX:{symbol(one, True)}", since, until)]
            since = until + DAY
    keep(found, path)


def keep(found: list[Contract], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    pl.DataFrame({"underlying": [one.underlying for one in found], "expiry": [one.expiry for one in found]}).write_parquet(part)
    part.replace(path)


def past(root: Path, today: date) -> pl.DataFrame:
    """The futures that have expired, in the columns of the catalogue's, each with the year before its expiry. Two of one
    name are one contract whose expiry was moved forward. Until June 2021 some of Fyers' dates are a day late, which only shows for sure on the 1st: it names those by the
    month before."""
    rows = []
    for contract in futures(root, SINCE):
        last = datetime.strptime(contract.expiry, "%Y%m%d").date()
        named = NAMES.get(contract) or symbol(contract._replace(expiry=f"{last - DAY if last.day == 1 else last:%Y%m%d}"), True)
        rows.append(("mcx", "futures", *contract, named, max(SINCE, last - YEAR), last))
    return pl.DataFrame(rows, orient="row", schema={
        "exchange": pl.String, "kind": pl.String, "underlying": pl.String, "expiry": pl.String, "strike": pl.Int32,
        "right": pl.String, "symbol": pl.String, "first": pl.Date, "last": pl.Date}).filter(pl.col("last") < today).unique("symbol", keep="first", maintain_order=True)


def futures(root: Path, day: date) -> list[Contract]:
    """The futures of any list so far that had not expired by [day]."""
    lists = pl.scan_parquet(sorted((root / "mcx" / "listed").glob("*.parquet")))
    return [Contract(*row) for row in lists.unique().sort("underlying", "expiry").collect().iter_rows() if row[1] >= f"{day:%Y%m%d}"]


def evenings(root: Path, since: date, today: date) -> list[Batch]:
    """The minutes of each weekday that is over, to midnight; those of a holiday are an empty file."""
    days = [since + timedelta(days=n) for n in range((today - since).days)]
    return [evening("mcx", "futures", day, 60, [(contract, f"FUT_{contract.underlying}_{contract.expiry}") for contract in futures(root, day)],
                    until=midnight(day + timedelta(days=1)))
            for day in days if day.weekday() < 5]
