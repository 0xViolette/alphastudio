"""NIFTY futures candles from Nubra's history, for comparing a run with plain futures: each session's front and
next month, 1 s with the best bid and ask and 1 m, in the market store (ADR 0019) as
nse/nifty-futures/{1s,1m}/<day>.parquet. Read-only calls, made after the close with no live run on the account."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path

import polars as pl

from live.facts import Rolled, Stepped
from live.nubra.history import utc_text
from live.nubra.sdk import PAISE, Nubra, seconds
from live.runs import Line, Run
from market import calendar as cal
from market import store

MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
PRICES = ("open", "high", "low", "close")
KINDS = {"1s": (*PRICES, "l1bid", "l1ask"), "1m": PRICES}
FROM, TO = cal.hm(9, 0), cal.hm(15, 50)  # what is asked for of a day: F&O trades to 15:45 from 7 Dec 2026
SOURCE = {"what": "NIFTY futures candles of the contract expiring on `expiry`, a file a day; 1 s ones with the best "
                  "bid and ask", "from": "Nubra PROD history (uv run live fetch-futures)", "time": "start of the candle"}


def symbol(expiry: str) -> str:
    return f"NIFTY{expiry[2:4]}{MONTHS[int(expiry[4:6]) - 1]}FUT"


def file(day: int, kind: str) -> Path:
    date = cal.date_of_day(day)
    return store.ROOT / "nse" / "nifty-futures" / kind / f"{date[:4]}-{date[4:6]}-{date[6:]}.parquet"


def sessions(lines: Iterable[Line], now: float) -> list[int]:
    """The days the run traded on, or was stepped through afterwards, whose candles are all there by [now]."""
    days = {cal.day_of(line.value.record.bar.timestamp) for line in lines
            if isinstance(line.value, Stepped) and line.value.kind != "warmup"}
    return sorted(day for day in days if cal.at(day, TO) <= now)


KEPT = 7 * 86400  # seconds of history Nubra serves, back from now


def missing(days: Iterable[int], now: float) -> list[int]:
    """The days not stored, and those stored only to 15:40 before F&O's close moved to 15:45 while Nubra still
    has them."""
    return [day for day in days if not all(file(day, kind).exists() for kind in KINDS)
            or (cal.at(day, FROM) >= now - KEPT and not all(_whole(day, kind) for kind in KINDS))]


def _whole(day: int, kind: str) -> bool:
    if not file(day, kind).exists():
        return False
    last = pl.scan_parquet(file(day, kind)).select(pl.col("time").max()).collect().item()
    return last is not None and last >= cal.at(day, cal.NSE.close(day)) - 60


def contracts(run: Run, lines: Iterable[Line], day: int, expiries: Sequence[str]) -> tuple[str, ...]:
    """The month the run was on as [day] began, and the next, which is the one it rolled to if it rolled then."""
    rolls = [(cal.day_of(line.at), line.value.expiry) for line in lines if isinstance(line.value, Rolled)]
    front = next((expiry for rolled, expiry in reversed(rolls) if rolled < day), run.header.front)
    later = [expiry for expiry in cal.monthly([*expiries, run.header.next]) if expiry[:6] > front[:6]]
    return front, *later[:1]


def candles(nubra: Nubra, expiry: str, day: int, kind: str) -> list[dict]:
    """The contract's candles on [day], oldest first."""
    response = nubra.market_data.historical_data({
        "exchange": "NSE", "type": "FUT", "values": [symbol(expiry)], "fields": list(KINDS[kind]),
        "startDate": utc_text(cal.at(day, FROM)), "endDate": utc_text(cal.at(day, TO)),
        "interval": kind, "intraDay": False, "realTime": False})
    rows: dict[int, dict] = defaultdict(dict)
    for group in response.result or []:
        for item in group.values or []:
            for chart in item.values():
                for name in KINDS[kind]:
                    for point in getattr(chart, name, None) or []:
                        rows[int(seconds(point.timestamp))][name] = point.value / PAISE
    return [{"time": at, "expiry": expiry, **prices} for at, prices in sorted(rows.items())]


def fetch(nubra: Nubra, expiries: Sequence[str], day: int) -> dict[str, int]:
    """Store [day]'s candles of each contract: how many rows of each kind. A front month Nubra gives nothing
    for leaves no file, so the day is asked for again next time; a next month may have none."""
    counts = {}
    for kind, fields in KINDS.items():
        front, *later = [candles(nubra, expiry, day, kind) for expiry in expiries]
        counts[kind] = len(front)
        if not front:
            continue
        store.folder("nse", "nifty-futures", kind, SOURCE)
        rows = [row for contract in (front, *later) for row in contract]
        store.write(pl.DataFrame(rows, schema={"time": pl.Int64, "expiry": pl.String,
                                               **dict.fromkeys(fields, pl.Float64)}), file(day, kind))
    return counts
