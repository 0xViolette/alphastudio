"""What there is to have: the exchanges' files as one daily table, and from it every contract that ever traded, with
its name and its first and last day."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

import polars as pl
from polars import col as c

from marketdata import official, shares
from marketdata.contracts import Contract, symbol
from marketdata.files import CONTRACT

EXCHANGES = ("nse", "bse")
SEGMENTS = ("cash", "fo")
GAP = 45  # days at most from an expiry's last trade to the first of the date it was moved to
SHIFT = 6  # days at most between the two dates; weekly expiries are 7 apart


def daily_path(root: Path, exchange: str, segment: str, month: str) -> Path:
    return root / exchange / "official" / "daily" / segment / f"{month}.parquet"


def build_daily(root: Path) -> int:
    """Bring the daily tables up to the files downloaded; how many months were built. They can always be built again."""
    jobs = []
    for exchange in EXCHANGES:
        for segment in SEGMENTS:
            months = defaultdict(list)
            for path in sorted((root / exchange / "official" / segment).glob("*/*.zip")):
                months[path.stem[:7]].append(path)
            for month, paths in months.items():
                if days_in(target := daily_path(root, exchange, segment, month)) != {path.stem for path in paths}:
                    jobs.append((exchange, segment, paths, target))
    if len(jobs) < 4:
        return sum(map(build_month, jobs))
    with ProcessPoolExecutor(2) as pool:  # of the 4 cores
        return sum(pool.map(build_month, jobs))


def days_in(path: Path) -> set[str]:
    """The days a month's table was built from: a day on which nothing traded is one too."""
    if not path.exists():
        return set()
    return set(pl.read_parquet_metadata(path).get("days", "").split())


def build_month(job: tuple[str, str, list[Path], Path]) -> int:
    exchange, segment, paths, target = job
    days = [official.parse(exchange, segment, date.fromisoformat(path.stem), path.read_bytes()) for path in paths]
    rows = pl.concat(day.filter(c("volume") > 0) for day in days)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    rows.sort(*CONTRACT, "day").write_parquet(part, metadata={"days": " ".join(path.stem for path in paths)})
    part.replace(target)
    return 1


def daily(root: Path, exchange: str, segment: str) -> pl.LazyFrame:
    """What traded each day, by the exchange's own files; nothing for MCX, which has none."""
    tables = sorted((root / exchange / "official" / "daily" / segment).glob("*.parquet"))
    return pl.scan_parquet(tables) if tables else pl.LazyFrame(schema=official.DAILY)


def days(root: Path, exchange: str, segment: str) -> list[date]:
    """The days there is a file of the exchange for."""
    tables = (root / exchange / "official" / "daily" / segment).glob("*.parquet")
    return sorted(date.fromisoformat(day) for table in tables for day in days_in(table))


def listed(root: Path) -> pl.DataFrame:
    """Every contract that traded on NSE or BSE, by the files there are now. Kept in catalogue/contracts.parquet."""
    path = root / "catalogue" / "contracts.parquet"
    if build_daily(root) or not path.exists():
        found = pl.concat(contracts(exchange, daily(root, exchange, "fo")).select(pl.lit(exchange).alias("exchange"), pl.all())
                          for exchange in EXCHANGES)
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        found.write_parquet(part)
        part.replace(path)
    return pl.read_parquet(path)


def present_shares(root: Path, exchange: str, names: Iterable[str]) -> dict[str, shares.Share]:
    """What the shares [names] are called today."""
    return shares.present(exchange, share_rows(root, exchange), names)


def share_rows(root: Path, exchange: str) -> pl.LazyFrame:
    """The daily rows of shares. BSE's own number for a share takes the place of the ISIN, as it stays through a split;
    BSE's files have the short names since 2024."""
    rows = daily(root, exchange, "cash")
    if exchange == "bse":
        return rows.with_columns(isin=c("code")).filter(c("isin").is_not_null())
    return rows.filter(c("isin").is_not_null(), c("series").is_in(["EQ", "BE", "BZ"]))  # the others are bonds and the like


def contracts(exchange: str, days: pl.DataFrame | pl.LazyFrame) -> pl.DataFrame:
    """Every future and option in the daily rows [days] that traded, by the date it finally expired on, with its name.
    One whose expiry was moved may have had two names, and then has a row for each, with the days it was called that and
    the expiries it was listed under."""
    traded = (days.lazy().filter(c("volume") > 0).group_by("kind", *CONTRACT, "code")
              .agg(first=c("day").min(), last=c("day").max(), days=c("day").n_unique(), lot=c("lot").last(), name=c("name").last())
              .collect())
    became = moved(traded)
    listed = (traded.sort("first").group_by("kind", *CONTRACT)
              .agg(c("first").min(), c("last").max(), c("days").sum(), c("lot").last(), c("name").drop_nulls().last()))
    final = [became.get(key, key[1]) for key in listed.select("underlying", "expiry").iter_rows()]
    months = monthly(zip(listed["kind"], listed["underlying"], final))
    names = [name or symbol(Contract(*contract), (contract[0], to) in months and to[:6] == contract[1][:6])
             for (*contract, name), to in zip(listed.select(*CONTRACT, "name").iter_rows(), final)]
    return (listed.with_columns(symbol=pl.Series(names, dtype=pl.String), was=c("expiry"), expiry=pl.Series(final, dtype=pl.String))
            .sort("first").group_by("kind", *CONTRACT, "symbol")
            .agg(c("first").min(), c("last").max(), c("days").sum(), c("lot").last(), c("was").unique())
            .sort("kind", *CONTRACT, "first"))


def moved(traded: pl.DataFrame) -> dict[tuple[str, str], str]:
    """The (underlying, expiry) that were moved, and the date each ended up on.

    Since 2024 the files have the exchange's number for a contract, which stays the same. Before that, an expiry
    after which trading stops too early became the nearest one that starts right then."""
    ends = c("expiry").str.to_date("%Y%m%d")
    coded = traded.filter(c("code").is_not_null()).with_columns(ends=ends)
    same = coded.filter(c("last") < c("ends")).join(
        coded, on=["code", "underlying", "strike", "right"], suffix="_to", nulls_equal=True).filter(
        c("expiry") != c("expiry_to"), c("first_to") > c("last"), (c("ends_to") - c("ends")).dt.total_days().abs() <= SHIFT)
    numbered = same.group_by("underlying", "expiry").agg(c("expiry_to").sort_by("first_to").first())
    lives = traded.group_by("underlying", "expiry").agg(c("first").min(), c("last").max(), coded=c("code").is_not_null().any())
    near = lives.filter(c("last") < ends, ~c("coded")).join(lives, on="underlying", suffix="_to").with_columns(
        gap=(c("first_to") - c("last")).dt.total_days(), shift=(c("expiry_to").str.to_date("%Y%m%d") - ends).dt.total_days())
    near = near.filter(c("gap").is_between(1, GAP), c("shift") != 0, c("shift").abs() < SHIFT).sort(c("shift").abs(), "expiry_to")
    dated = near.group_by("underlying", "expiry", maintain_order=True).agg(c("expiry_to").first())
    became = {(underlying, expiry): to for underlying, expiry, to in [*dated.iter_rows(), *numbered.iter_rows()]}
    for (underlying, expiry), to in became.items():
        while (underlying, to) in became:
            to = became[underlying, to]
        became[underlying, expiry] = to
    return became


def monthly(expiries: Iterable[tuple[str, str, str]]) -> set[tuple[str, str]]:
    """Which (underlying, expiry) of the (kind, underlying, expiry) are named by their month alone: the month's last
    with a future, as BANKNIFTY had weekly options after it, or its last when it is too far away for futures."""
    of_month, with_future = defaultdict(set), defaultdict(set)
    for kind, underlying, expiry in expiries:
        of_month[underlying, expiry[:6]].add(expiry)
        if kind == "futures":
            with_future[underlying, expiry[:6]].add(expiry)
    return {(underlying, max(with_future.get((underlying, month), those))) for (underlying, month), those in of_month.items()}
