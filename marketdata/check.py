"""How far each contract-day can be trusted: every saved file against the exchange's own daily rows.

A day is *complete* when the bars make the exchange's high, low and volume; *differs* when they don't; *missing* when the
exchange saw trades and the broker has none; *unchecked* when there is nothing of the exchange to hold it against. The
result for a file is kept in catalogue/coverage/ under the file's own path."""

from __future__ import annotations

from datetime import date, timedelta
from functools import cached_property
from pathlib import Path

import polars as pl
from polars import col as c

from marketdata import catalogue, fetch, files, shares
from marketdata.contracts import parse
from marketdata.files import CONTRACT
from marketdata.wanted import quarter

RULES = "1"  # raise it when what follows changes, and every file is checked again
PRICE, TICKS = 0.0025, 10  # how far a high or a low may be off: a part of the price, or paise if that is more
SHORT = {"options": 0.02, "shares": 0.10, "futures": 1.0}  # the part of the volume that may be absent: auctions, blocks and,
#   of futures, orders for a spread, which the exchange counts and brokers don't have
OVER, UNIT = 0.01, 1  # the volume that may be too much: Fyers' old files have 1 more a day
BUSY, HOLE = 20, 5  # with this many trades or lots a minute, more than this many minutes without any are a hole
USUAL, SLOW, LONG = 0.9, 0.2, 15  # a gap is an outage when the contract trades in this part of its other minutes, and the
#   bar after it has this part of what usually trades in as long, or it is more than so many minutes
CHANGE, FEW = 0.01, 5  # of a share's ratio, that is a split and not an error; a smaller one shows only on so many days
UNUSUAL = [date(2020, 3, 13), date(2020, 3, 23), date(2021, 2, 24),  # trading was halted
           date(2019, 10, 25), date(2021, 11, 4)]  # Fyers' index has minutes from outside the session
OPENS, CLOSES = 9 * 3600 + 15 * 60, 15 * 3600 + 29 * 60  # the first and the last minute of a usual day of NSE and BSE
HIGH, LOW = pl.max_horizontal("high", "open"), pl.min_horizontal("low", "open")  # of a bar: Fyers' first minute of a day
#   opens at the price of the auction before it, which its high and low leave out
IST = 19800
DAY = pl.from_epoch((c("time") + IST) // 86400, time_unit="d")  # the date in India of a bar
BROKERS = ("fyers", "nubra")
SCHEMA = {"exchange": pl.String, "kind": pl.String, "bars": pl.String, "source": pl.String, "underlying": pl.String,
          "expiry": pl.String, "strike": pl.Int32, "right": pl.String, "day": pl.Date, "status": pl.String,
          "high_off": pl.Float32, "low_off": pl.Float32, "volume_off": pl.Float32,  # as parts of the exchange's
          "ratio": pl.Float32,  # the exchange's prices to the broker's, not 1 when a share was adjusted for a split
          "volume_ratio": pl.Float32,  # the broker's volume to the exchange's: a demerger changes the prices alone
          "hole": pl.Int32,  # the most minutes on end without a trade
          "traded": pl.Int64}  # the exchange's volume


def check(root: Path) -> int:
    """Check the files that are new, or whose content is; how many they were."""
    done, exchanges = 0, {name: Exchange(root, name) for name in (*catalogue.EXCHANGES, "mcx")}
    for broker in BROKERS:
        for path, record in fetch.recorded(root, broker).items():
            target, of = root / "catalogue" / "coverage" / path, f"{RULES} {record['sha256']}"
            if target.exists() and pl.read_parquet_metadata(target).get("of") == of:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_suffix(".part")
            judged(root, path, record["empty"], exchanges[path[:3]]).write_parquet(part, metadata={"of": of})
            part.replace(target)
            done += 1
    return done


def coverage(root: Path) -> pl.LazyFrame:
    """Every contract-day of every checked file."""
    return pl.scan_parquet(sorted((root / "catalogue" / "coverage").rglob("*.parquet")), schema=SCHEMA)


def summary(days: pl.LazyFrame) -> pl.DataFrame:
    """Of each kind of file and year, how many contract-days have each status, and the part of the exchange's volume in
    those that are complete."""
    of = ("exchange", "kind", "bars", "source")
    return days.group_by(*of, c("day").dt.year().alias("year")).agg(
        *((c("status") == status).sum().alias(status) for status in ("complete", "differs", "missing", "unchecked")),
        volume=c("traded").filter(c("status") == "complete").sum() / c("traded").sum()).sort(*of, "year").collect()


def damaged(root: Path) -> list[str]:
    """The saved files that are absent, or not what was written."""
    return [path for broker in BROKERS for path, record in fetch.recorded(root, broker).items()
            if not files.intact(root / path, record["sha256"])]


def judged(root: Path, path: str, empty: list[str], exchange: Exchange) -> pl.DataFrame:
    """The contract-days of the file at [path], and those of the contracts that the broker had nothing of."""
    market, kind, bars, source, *_ = path.split("/")
    given = by_day(root / path, 1 if bars == "1s" else 60, exchange.sessions, traded=kind != "index")
    none = pl.DataFrame([parse(name) for name in empty], schema={name: SCHEMA[name] for name in CONTRACT}, orient="row")
    rows = exchange.rows(path, pl.concat([given.select(*CONTRACT), none]).unique())
    days = rows.join(given, on=[*CONTRACT, "day"], how="full", coalesce=True, nulls_equal=True)
    days = (adjusted(days) if kind == "shares" else days.with_columns(ratio=pl.lit(1.0), volume_ratio=pl.lit(1.0))).with_columns(
        high_off=c("got_high") * c("ratio") - c("high"), low_off=c("got_low") * c("ratio") - c("low"),
        volume_off=c("got") / c("volume_ratio") - c("volume"))
    lots = c("got") / c("volume_ratio") / pl.coalesce("lot", c("volume") / c("trades"))
    busy = lots / c("minutes") >= BUSY
    whole = c("volume_off").abs() <= pl.max_horizontal(OVER * c("volume"), UNIT)
    good = [~c("odd"),
            c("high_off").abs() <= pl.max_horizontal(PRICE * c("high"), TICKS),
            c("low_off").abs() <= pl.max_horizontal(PRICE * c("low"), TICKS),
            c("volume_off") <= pl.max_horizontal(OVER * c("volume"), UNIT),
            -c("volume_off") <= pl.max_horizontal(SHORT.get(kind, 0) * c("volume"), UNIT),
            ~(c("outage") | (busy & (c("hole") > HOLE) & ~whole)) | c("day").is_in(UNUSUAL)]
    status = (pl.when(c("got_high").is_null()).then(pl.lit("missing"))
              .when(c("volume").is_null() & ~c("day").is_in(exchange.days(kind))).then(pl.lit("unchecked"))
              .when(pl.all_horizontal(good)).then(pl.lit("complete")).otherwise(pl.lit("differs")))
    return days.with_columns(
        exchange=pl.lit(market), kind=pl.lit(kind), bars=pl.lit(bars), source=pl.lit(source), status=status, traded=c("volume"),
        high_off=c("high_off") / c("high"), low_off=c("low_off") / c("low"), volume_off=c("volume_off") / c("volume"),
    ).select(*SCHEMA).cast(SCHEMA).sort(*CONTRACT, "day")


def adjusted(days: pl.DataFrame) -> pl.DataFrame:
    """[days] with the ratio of the exchange's prices to the broker's, which adjusts a share's past for its splits, and
    that of the volumes: the median of the days between two changes, so that one day's error doesn't pass for a split."""
    def far(one: pl.Expr, other: pl.Expr) -> pl.Expr:
        return ((one / other - 1).abs() > CHANGE).fill_null(False)

    ratio, before, after = c("ratio"), c("ratio").shift().over("underlying"), c("ratio").shift(-1).over("underlying")
    days = days.sort("underlying", "day").with_columns(ratio=(c("high") + c("low")) / (c("got_high") + c("got_low")))
    days = days.with_columns(ratio=ratio.forward_fill().over("underlying"))
    days = days.with_columns(ratio=pl.when(far(ratio, before) & ~far(before, after)).then(before).otherwise(ratio))  # one day alone
    days = days.with_columns(since=far(ratio, before).cum_sum().over("underlying"))
    median, several = ratio.median().over("underlying", "since"), pl.len().over("underlying", "since") >= FEW
    days = days.with_columns(ratio=pl.when(several | far(median, pl.lit(1.0))).then(median).otherwise(1.0))
    volume = (c("got") / c("volume")).median().over("underlying", "since")
    return days.with_columns(volume_ratio=pl.when(c("ratio") == 1).then(1.0).otherwise(volume).fill_null(1.0))


def by_day(path: Path, bar: int, sessions: pl.DataFrame, *, traded: bool) -> pl.DataFrame:
    """What the bars of a file make of each contract's day, only of those with a trade when they say so: all of them for
    the prices and the volume, and for the hole those inside the session, as an auction stands apart from it. After an
    *outage* the next bar has the volume of all that was missed, as brokers take it from a count of the day's."""
    bars = pl.scan_parquet(path)
    if traded:
        bars = bars.filter(c("volume") > 0)
    second = (c("time") + IST) % 86400
    in_session = second.is_between("opens", "closes")
    inside, volume = second.filter(in_session), c("volume").filter(in_session)
    odd = (c("low") <= 0) | (c("close") < c("low")) | (c("close") > c("high"))
    opens, closes = c("opens").first(), c("closes").first()
    quiet = (inside.diff() - bar) / bar  # bars without a trade before this one
    others = (closes + 60 - opens) / bar - quiet
    swallowed = volume > SLOW * quiet * volume.mean()
    outage = (inside.len() > USUAL * others) & ((quiet * bar > LONG * 60) | (quiet * bar > HOLE * 60) & swallowed)
    return (bars.with_columns(day=DAY).join(sessions.lazy(), on="day", how="left")
            .with_columns(c("opens").fill_null(OPENS), c("closes").fill_null(CLOSES))
            .sort(*CONTRACT, "time").group_by(*CONTRACT, "day").agg(
                got_high=HIGH.max(), got_low=LOW.min(), got=c("volume").sum(), odd=odd.any(), outage=outage.any(),
                hole=pl.max_horizontal(inside.min() - opens, inside.diff().max() - bar, closes - inside.max(), 0) // 60,
                minutes=(closes - opens) // 60 + 1)
            .collect())


class Exchange:
    """One exchange's own rows, by the names that the library's files have."""

    def __init__(self, root: Path, name: str):
        self.root, self.name, self.past = root, name, {}

    def rows(self, path: str, asked: pl.DataFrame) -> pl.DataFrame:
        """The rows of the contracts [asked] on the days that the file at [path] is of."""
        kind, by, name = path.split("/")[1], path.split("/")[4], Path(path).stem
        if kind == "index":
            table = pl.LazyFrame(schema=catalogue.official.DAILY)
        elif by == "by-expiry":
            table = self.expiring(kind, name)
        elif by == "by-quarter":
            table = self.quarter(name, asked["underlying"].to_list())
        else:
            day = date.fromisoformat(name)
            table = self.table(kind, day, day)
        return (table.filter(c("high").is_not_null()).join(asked.lazy(), on=CONTRACT, how="semi", nulls_equal=True)
                .sort("volume", descending=True).unique([*CONTRACT, "day"], keep="first")
                .select(*CONTRACT, "day", "high", "low", "volume", "lot", "trades").collect())

    def table(self, kind: str, since: date, until: date) -> pl.LazyFrame:
        table = catalogue.share_rows(self.root, self.name) if kind == "shares" else catalogue.daily(self.root, self.name, "fo").filter(c("kind") == kind)
        return table.filter(c("day").is_between(since, until))

    def expiring(self, kind: str, expiry: str) -> pl.LazyFrame:
        """The rows of what finally expired on [expiry], also from before it was moved there."""
        those = self.listed.filter(c("kind") == kind, c("expiry") == expiry)
        if those.is_empty():
            return self.table(kind, date.max, date.max)
        names = those.explode("was").select("underlying", "strike", "right", expiry="was").unique()
        return (self.table(kind, those["first"].min(), those["last"].max())
                .join(names.lazy(), on=CONTRACT, how="semi", nulls_equal=True).with_columns(expiry=pl.lit(expiry)))

    def quarter(self, name: str, names: list[str]) -> pl.LazyFrame:
        """The rows of a quarter of the shares that are called [names] now."""
        since, end = quarter(name)
        for share in set(names) - set(self.past):
            self.past[share] = shares.past(self.lives, share)
        was = pl.LazyFrame([(life.name, life.isin, share) for share in names for life in self.past[share]], orient="row",
                           schema={"underlying": pl.String, "isin": pl.String, "now": pl.String})
        return (self.table("shares", since, end - timedelta(days=1))
                .join(was, on=["underlying", "isin"], nulls_equal=True).with_columns(underlying=c("now")))

    def days(self, kind: str) -> list[date]:
        """The days there is a file of the exchange for."""
        return {"index": [], "shares": self.cash_days}.get(kind, self.fo_days)

    @cached_property
    def cash_days(self) -> list[date]:
        return catalogue.days(self.root, self.name, "cash")

    @cached_property
    def fo_days(self) -> list[date]:
        return catalogue.days(self.root, self.name, "fo")

    @cached_property
    def listed(self) -> pl.DataFrame:
        return catalogue.listed(self.root).filter(c("exchange") == self.name)

    @cached_property
    def lives(self) -> list[shares.Life]:
        return shares.lives(catalogue.share_rows(self.root, self.name))

    @cached_property
    def sessions(self) -> pl.DataFrame:
        """The first and the last minute of each day, by the exchange's main index."""
        paths = [self.root / path for broker in BROKERS for path in fetch.recorded(self.root, broker) if path.startswith(f"{self.name}/index/1m/")]
        if not paths:
            return pl.DataFrame(schema={"day": pl.Date, "opens": pl.Int64, "closes": pl.Int64})
        second = (c("time") + IST) % 86400
        index = pl.scan_parquet(paths).filter(c("underlying") == {"nse": "NIFTY", "bse": "SENSEX"}[self.name], second >= OPENS)
        return index.group_by(day=DAY).agg(
            opens=second.min(), closes=pl.when(second.min() < CLOSES).then(second.max().clip(upper_bound=CLOSES))
            .otherwise(second.max())).collect()  # an evening session, at Diwali
