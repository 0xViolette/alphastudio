"""The questions that get what the exchanges list. They follow from the list alone, so every run asks the same ones and
knows by their names which are answered."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from datetime import date, datetime, timedelta

import polars as pl
from polars import col as c

from market.calendar import IST
from marketdata.contracts import Contract
from marketdata.fetch import Ask, Batch
from marketdata.shares import Share

INDICES = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "NIFTYIT", "NIFTYFPI", "NIFTYMID50",
           "NIFTYCPSE", "SENSEX", "BANKEX", "SENSEX50", "FOCIT")
NUBRA = {"futures": "FUT", "options": "OPT", "index": "INDEX", "shares": "STOCK"}  # its words for the kinds
TOGETHER = 10  # contracts to a question for Nubra
OPENS, CLOSES = 8, 16  # hours around a session of NSE and BSE
NEAREST, NEAR = 2, 0.02  # expiries of options, and how far a strike may be from the day's range, to get seconds of
KINDS = ("shares and indices", "index options", "futures", "options on shares")  # the most wanted first
WINDOW = timedelta(days=95)  # Fyers gives minutes of up to 100 days at a time


def expired(listed: pl.DataFrame, today: date) -> Iterator[Batch]:
    """Fyers' minutes of the contracts [listed] that have expired: a file for each expiry of an index or a commodity, and
    one for each of all shares together. The most wanted kinds of every exchange come first, and of a kind the latest expiry.
    One file at a time, as the questions of all take 2 GB. In a file the contracts keep the order they are listed in."""
    of_shares = ~c("underlying").is_in(INDICES) & (c("exchange") != "mcx")
    wanted = pl.when(c("kind") == "futures").then(2).when(of_shares).then(3).otherwise(1)
    rows = (listed.filter(c("expiry") < f"{today:%Y%m%d}")
            .with_columns(rank=wanted, file=pl.when(of_shares).then(pl.lit("stocks")).otherwise("underlying"))
            .sort("rank", "exchange", "expiry", "file", descending=[False, True, True, False], maintain_order=True))
    for (_, exchange, kind, file, expiry), group in rows.group_by("rank", "exchange", "kind", "file", "expiry", maintain_order=True):
        asks = tuple(ask for row in group.iter_rows(named=True) for ask in windows(exchange, row))
        yield Batch(f"{exchange}/{kind}/1m/fyers/by-expiry/{file}/{expiry}.parquet", asks,
                    {"exchange": exchange, "kind": kind, "bars": "1m"})


def rank(batch: Batch) -> int:
    """The batch's place among [KINDS]."""
    if "/by-quarter/" in batch.path:
        return 0
    return 2 if "/futures/" in batch.path else 3 if "/stocks/" in batch.path else 1


def cash(exchange: str, kind: str, shares: Iterable[Share], since: date, today: date) -> list[Batch]:
    """Fyers' minutes of the [shares], or indices as the [kind] says: a file for each quarter that is over. The oldest
    comes first, as Fyers keeps nine years."""
    batches, shares, start = [], sorted(set(shares)), date(since.year, 3 * ((since.month - 1) // 3) + 1, 1)
    while (end := (start + timedelta(days=95)).replace(day=1)) <= today:
        asks = tuple(Ask(share.symbol, (Contract(share.name),), midnight(max(start, since)), midnight(end), (share.symbol,))
                     for share in shares if share.first < end)
        quarter = f"{start.year}Q{start.month // 3 + 1}"
        if asks:
            batches.append(Batch(f"{exchange}/{kind}/1m/fyers/by-quarter/{quarter}.parquet", asks,
                                 {"exchange": exchange, "kind": kind, "bars": "1m"}))
        start = end
    return batches


def quarter(name: str) -> tuple[date, date]:
    """The first day of a quarter such as 2023Q2, and of the next."""
    start = date(int(name[:4]), 3 * int(name[-1]) - 2, 1)
    return start, (start + timedelta(days=95)).replace(day=1)


def windows(exchange: str, row: dict) -> list[Ask]:
    """The questions for the days from the first to the last that a contract traded."""
    contract, symbol = Contract(row["underlying"], row["expiry"], row["strike"], row["right"]), f"{exchange.upper()}:{row['symbol']}"
    asks, start, end = [], row["first"], row["last"] + timedelta(days=1)
    while start < end:
        until = min(start + WINDOW, end)
        asks.append(Ask(f"{symbol} {start}", (contract,), midnight(start), midnight(until), (symbol,)))
        start = until
    return asks


def midnight(day: date) -> float:
    return at(day, 0)


def at(day: date, hour: int) -> float:
    return datetime(day.year, day.month, day.day, hour, tzinfo=IST).timestamp()


# After a session, from Nubra ------------------------------------------------------

def minutes(exchange: str, day: date, rows: pl.DataFrame) -> list[Batch]:
    """The minutes of [day] of every contract in the exchange's [rows] for it, and of their shares and indices."""
    underlyings = rows["underlying"].unique().sort().to_list()
    named = {"futures": contracts(rows, "futures"), "options": contracts(rows, "options"),
             "index": [(Contract(name), name) for name in underlyings if name in INDICES],
             "shares": [(Contract(name), name) for name in underlyings if name not in INDICES]}
    return [evening(exchange, kind, day, 60, those) for kind, those in named.items() if those]


def seconds(day: date, rows: pl.DataFrame) -> list[Batch]:
    """The seconds of [day] of NIFTY's futures, and of its options near the money in the nearest expiries."""
    nifty = rows.filter(c("underlying") == "NIFTY")
    front = nifty.filter(c("kind") == "futures").sort("expiry").row(0, named=True)
    options = nifty.filter(c("kind") == "options")
    nearest = options["expiry"].unique().sort()[:NEAREST].to_list()
    near = options.filter(c("expiry").is_in(nearest),
                          c("strike").is_between(front["low"] * (1 - NEAR), front["high"] * (1 + NEAR)))
    return [evening("nse", kind, day, 1, contracts(those, kind)) for kind, those in (("futures", nifty), ("options", near))]


def contracts(rows: pl.DataFrame, kind: str) -> list[tuple[Contract, str]]:
    found = rows.filter(c("kind") == kind).sort(*Contract._fields)
    return [(Contract(*contract), name) for *contract, name in found.select(*Contract._fields, "name").iter_rows()]


def evening(exchange: str, kind: str, day: date, bar: int, named: list[tuple[Contract, str]], until: float | None = None) -> Batch:
    """The file of one [kind] for one [day], several contracts to a question; [until]: when not until NSE's close."""
    word, bars = NUBRA[kind], f"{bar}s" if bar < 60 else f"{bar // 60}m"
    asks = []
    for first in range(0, len(named), TOGETHER):
        those = named[first:first + TOGETHER]
        asks.append(Ask(f"{those[0][1]} +{len(those) - 1}", tuple(contract for contract, _ in those), at(day, OPENS), until or at(day, CLOSES),
                        tuple(f"{exchange.upper()}:{word}:{name}" for _, name in those), bar))
    return Batch(f"{exchange}/{kind}/{bars}/nubra/by-day/{day}.parquet", tuple(asks),
                 {"exchange": exchange, "kind": kind, "bars": bars})
