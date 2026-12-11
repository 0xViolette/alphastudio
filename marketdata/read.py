"""Bars from the library, in rupees:

    from marketdata.read import bars, incomplete
    bars(Contract("NIFTY", "20261229", 2_540_000, "CE"), date(2026, 12, 1), date(2026, 12, 24), "30m")

Each day comes whole from the one source that has it best, never from two. A day that failed its check is left out,
with a warning that names it. Shares have the prices they traded at on the day: a split shows as a jump."""

from __future__ import annotations

import warnings
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import polars as pl
from polars import col as c

from market import calendar
from market.calendar import NSE, Session, session_bar_end
from marketdata import catalogue, fetch, shares
from marketdata.check import BROKERS, DAY, HIGH, LOW, coverage
from marketdata.contracts import Contract
from marketdata.files import CONTRACT, PRICES, SCALE
from marketdata.wanted import INDICES, quarter
from workspace import MARKET

SIZES = {"1s": 1, "1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600}
BARS = {"time": pl.Int64, **dict.fromkeys(("open", "high", "low", "close"), pl.Float64), "volume": pl.Int64, "oi": pl.Int64,
        "bid": pl.Float64, "ask": pl.Float64, "source": pl.String}
STATUS = pl.Enum(["complete", "unchecked", "differs", "missing"])  # the best first
SESSIONS = {"nse": NSE, "bse": NSE}  # BSE's futures and options closed when NSE's did on the days seen


def bars(contract: Contract, since: date, until: date, size: str = "1m", *, exchange: str = "nse", everything: bool = False,
         root: Path = MARKET) -> pl.DataFrame:
    """The bars of [contract] from [since] to [until], both included, each by its start in epoch seconds. Those above a
    minute are made of the session's minutes, as in a live run. [everything]: also of days that failed their check."""
    names = called(root, exchange, contract)
    days = best(root, exchange, names, since, until, "1s" if size == "1s" else "1m")
    bad = days.filter(c("status").is_in(["differs", "missing"]))
    if bad.height and not everything:
        warnings.warn(f"{contract}: {bad.height} days left out: " + ", ".join(f"{day} {status}" for day, status in
                                                                              bad.select("day", "status").iter_rows()), stacklevel=2)
        days = days.filter(~c("status").is_in(["differs", "missing"]))
    found = [pl.DataFrame(schema=BARS)]
    for (path,), those in days.group_by("path"):
        found.append(of_days(root / path, names, those))
    rows = pl.concat(found).sort("time")
    return rows if SIZES[size] <= 60 else sized(rows, SIZES[size], SESSIONS.get(exchange))


def incomplete(exchange: str, kind: str, bars: str = "1m", *, root: Path = MARKET) -> pl.DataFrame:
    """The contract-days that no source has whole, those with the most volume first."""
    days = coverage(root).filter(c("exchange") == exchange, c("kind") == kind, c("bars") == bars)
    return first(days.collect(), [*CONTRACT, "day"]).filter(c("status").is_in(["differs", "missing"])).sort("traded", descending=True)


def called(root: Path, exchange: str, contract: Contract) -> pl.DataFrame:
    """What [contract] is in the files: a share has had other names, and an expiry may have been moved."""
    names = {contract}
    if contract.expiry:
        listed = catalogue.listed(root).filter(c("exchange") == exchange).join(
            pl.DataFrame([contract], schema=dict(zip(CONTRACT, (pl.String, pl.String, pl.Int32, pl.String))), orient="row"),
            on=CONTRACT, how="semi", nulls_equal=True)
        names |= {contract._replace(expiry=was) for was in listed.explode("was")["was"]}
    elif contract.underlying not in INDICES:
        lives = shares.lives(catalogue.share_rows(root, exchange))
        names |= {Contract(life.name) for life in shares.past(lives, contract.underlying) if life.name}
    return pl.DataFrame(list(names), schema=dict(zip(CONTRACT, (pl.String, pl.String, pl.Int32, pl.String))), orient="row")


def best(root: Path, exchange: str, names: pl.DataFrame, since: date, until: date, size: str) -> pl.DataFrame:
    """Of each day, the source that has it best: its file, its status and its ratio."""
    kind = "options" if names["right"][0] else "futures" if names["expiry"][0] else "index" if names["underlying"][0] in INDICES else "shares"
    paths = [path for broker in BROKERS for path in fetch.recorded(root, broker)
             if path.startswith(f"{exchange}/{kind}/{size}/") and holds(path, names, since, until)]
    kept = [pl.read_parquet(root / "catalogue" / "coverage" / path).join(names, on=CONTRACT, how="semi", nulls_equal=True)
            .filter(c("day").is_between(since, until)).with_columns(path=pl.lit(path)) for path in paths]
    return first(pl.concat(kept), ["day"]) if kept else pl.DataFrame(schema={"day": pl.Date, "status": STATUS, "path": pl.String})


def first(days: pl.DataFrame, of: list[str]) -> pl.DataFrame:
    """The best row for each [of]: by its status, then the source with bid and ask, then the nearest volume."""
    return days.with_columns(c("status").cast(STATUS)).sort("status", c("source") != "nubra", c("volume_off").abs()).unique(
        of, keep="first", maintain_order=True).sort(of)


def holds(path: str, names: pl.DataFrame, since: date, until: date) -> bool:
    """Whether the file at [path] can have any of [names] in the days asked for, by its name."""
    group, name = path.removesuffix(".parquet").split("/")[-2:]
    if group == "by-day":
        return since <= date.fromisoformat(name) <= until
    if group == "by-quarter":
        start, end = quarter(name)
        return start <= until and since < end
    return name in names["expiry"].to_list() and group in (names["underlying"][0], "stocks")


def of_days(path: Path, names: pl.DataFrame, days: pl.DataFrame) -> pl.DataFrame:
    """The bars in the file at [path] of those [days], in rupees as they traded then."""
    rows = (pl.scan_parquet(path).join(names.lazy(), on=CONTRACT, how="semi", nulls_equal=True)
            .with_columns(day=DAY).join(days.lazy().select("day", "ratio", "volume_ratio", "source"), on="day"))
    return rows.with_columns(high=HIGH, low=LOW).with_columns((c(*PRICES) * c("ratio") / SCALE).round(2), volume=c("volume") / c("volume_ratio")).select(
        c(name).round().cast(pl.Int64) if name == "volume" else c(name).cast(kind) for name, kind in BARS.items()).collect()


def sized(rows: pl.DataFrame, seconds: int, session: Session | None) -> pl.DataFrame:
    """Bars of [seconds] made of the minutes [rows] that are inside the session."""
    if session is None:
        rows = rows.with_columns(start=c("time") // seconds * seconds)
    else:
        days = rows.select((c("time") + calendar.IST_OFFSET) // calendar.DAY).to_series().unique()
        bounds = pl.DataFrame([bound for day in days for bound in bounds_of(session, seconds, day)], schema={"start": pl.Int64, "end": pl.Int64}, orient="row")
        rows = rows.join_asof(bounds.sort("start"), left_on="time", right_on="start", coalesce=False).filter(c("time") < c("end"))
    return rows.group_by("start", maintain_order=True).agg(
        c("open").first(), c("high").max(), c("low").min(), c("close").last(), c("volume").sum(),
        *(c(name).drop_nulls().last() for name in ("oi", "bid", "ask")), c("source").first()).rename({"start": "time"})


def bounds_of(session: Session, seconds: int, day: int) -> Iterator[tuple[int, int]]:
    """The start and the end of each bar of a day."""
    start, close = calendar.at(day, session.opens), calendar.at(day, session.close(day))
    while start < close:
        end = session_bar_end(session, seconds, start)
        yield int(start), int(end)
        start = end
