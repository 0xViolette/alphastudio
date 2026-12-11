"""What a share is called now. Brokers keep a share's whole past under its present name, while the exchange's files
have the name of the day. The ISIN stays when a name changes, and the name when a split changes the ISIN."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta
from typing import NamedTuple

import polars as pl
from polars import col as c

INDICES = {"nse": {"NIFTY": "NIFTY50", "BANKNIFTY": "NIFTYBANK", "FINNIFTY": "FINNIFTY", "MIDCPNIFTY": "MIDCPNIFTY",
                   "NIFTYNXT50": "NIFTYNXT50", "NIFTYIT": "NIFTYIT", "NIFTYFPI": "NIFTYFPI150", "NIFTYMID50": "NIFTYMIDCAP50",
                   "NIFTYCPSE": "NIFTYCPSE", "INDIAVIX": "INDIAVIX"},
           "bse": {"SENSEX": "SENSEX", "BANKEX": "BANKEX", "SENSEX50": "SNSX50", "FOCIT": "FOCIT"}}  # to Fyers' names
APART = timedelta(days=60)  # a name that is absent for longer may be another share when it comes back


class Share(NamedTuple):
    name: str
    symbol: str  # Fyers' name
    first: date  # the first day it traded, under any name


class Life(NamedTuple):
    """The days a share had one name and one ISIN."""
    name: str | None  # BSE's files have none before 2024
    isin: str
    first: date
    last: date
    series: str


def indices(exchange: str, since: date) -> list[Share]:
    return [Share(name, f"{exchange.upper()}:{fyers}-INDEX", since) for name, fyers in INDICES[exchange].items()]


def present(exchange: str, cash: pl.DataFrame | pl.LazyFrame, names: Iterable[str]) -> dict[str, Share]:
    """The share that each of [names] is today, by the exchange's daily rows [cash]. One no longer traded is left out."""
    every = lives(cash)
    end = max(life.last for life in every)
    found = {}
    for name in names:
        chain = past(every, name)
        if chain and chain[-1].last == end:
            now = chain[-1]
            found[name] = Share(now.name, f"{exchange.upper()}:{now.name}-{now.series}", chain[0].first)
    return found


def lives(cash: pl.DataFrame | pl.LazyFrame) -> list[Life]:
    return [Life(*row) for row in cash.lazy().group_by("underlying", "isin").agg(
        first=c("day").min(), last=c("day").max(), series=c("series").sort_by("day").last()).sort("first").collect().iter_rows()]


def past(lives: list[Life], name: str) -> list[Life]:
    """All the lives, in order, of the share that was last to be called [name]."""
    chain = sorted((life for life in lives if life.name == name), key=lambda life: life.last)[-1:]
    if not chain:
        return []
    while before := [one for one in lives if joined(one, chain[0])]:
        chain.insert(0, max(before, key=lambda one: one.last))
    while after := [one for one in lives if joined(chain[-1], one)]:
        chain.append(min(after, key=lambda one: one.first))
    return chain


def joined(one: Life, following: Life) -> bool:
    """Whether a share went on from [one] to [following]."""
    numbered = one.isin == following.isin  # never given to another share, as a name can be
    named = one.name == following.name and one.name is not None and following.first - one.last <= APART
    return numbered != named and one.first < following.first and one.last < following.last
