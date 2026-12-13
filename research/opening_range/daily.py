"""Lagged liquidity, volatility and raw close marks, including firms missing from the minute archive."""

import hashlib
import subprocess
import zipfile
from datetime import date

import polars as pl
from polars import col as c

from workspace import MARKET, ROOT

OUT = ROOT / "reports" / "opening_range"
WORK = ROOT / ".scratch" / "tradealpha" / "cache"
CANDLES = MARKET / "nse/equities/1d/candles.parquet"


def recover_may(a):
    """Primary archive has a one-session hole. No split factor changes across this date."""
    missing = date(2022, 5, 11)
    if missing in a["date"]:
        return a
    path = MARKET / "nse/equity-backfill/cm11MAY2022bhav.csv.zip"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        url = "https://archives.nseindia.com/content/historical/EQUITIES/2022/MAY/" + path.name
        subprocess.run(["curl", "-L", "--http1.1", "-fsS", "--retry", "3", url, "-o", str(path)], check=True)
    if (
        hashlib.sha256(path.read_bytes()).hexdigest()
        != "836f70fed22fc84dc43c5e1a576ccc771ab4b420c4af1f06b541d70fe05cda30"
    ):
        raise ValueError("Unexpected NSE bhavcopy")
    with zipfile.ZipFile(path) as z:
        b = pl.read_csv(z.read(z.namelist()[0]), infer_schema_length=None)
    ref = a.filter(c("date") == date(2022, 5, 10)).select("symbol", "key", "adj_factor")
    b = (
        b.filter((c("SERIES") == "EQ") & (c("TIMESTAMP") == "11-MAY-2022") & (c("TOTTRDQTY") > 0))
        .select(
            date=pl.lit(missing),
            symbol="SYMBOL",
            open="OPEN",
            high="HIGH",
            low="LOW",
            close="CLOSE",
            turnover="TOTTRDVAL",
            volume="TOTTRDQTY",
        )
        .join(ref, on="symbol")
    )
    return pl.concat([a, b.select(a.columns).cast(a.schema)])


def daily_rows(start=2017, end=2025):
    a = (
        pl.scan_parquet(CANDLES)
        .filter(
            (c("date").dt.year().is_between(start, end))
            & (c("series") == "EQ")
            & (c("turnover") > 0)
            & (c("volume") > 0)
        )
        .select(
            "date",
            "key",
            c("symbol").cast(pl.String),
            "open",
            "high",
            "low",
            "close",
            "turnover",
            "volume",
            "adj_factor",
        )
        .collect()
    )
    return a


def features(a):
    calendar = a.group_by("date").len().filter(c("len") >= 500).sort("date").with_row_index("ord")
    a = a.join(calendar, on="date").sort("key", "date")
    k, v, m, t = c("close"), c("volume"), c("adj_factor"), c("turnover")
    px = k / m
    prev = px.shift().over("key")
    tr = pl.max_horizontal(c("high") / m, prev) - pl.min_horizontal(c("low") / m, prev)
    a = a.with_columns(tr=tr, ret=px / prev - 1).with_columns(
        atr=c("tr").rolling_mean(14).over("key") * m,
        av=v.rolling_mean(14).over("key"),
        adv=t.rolling_mean(14).over("key"),
        vol=c("ret").rolling_std(20).over("key"),
        span=c("ord") - c("ord").shift(20).over("key"),
        roll=v.rolling_mean(20).over("key"),
    )
    return calendar, a.filter(c("adv").max().over("symbol") >= 1e8)


def build():
    calendar, a = features(recover_may(daily_rows()))
    WORK.mkdir(exist_ok=True, parents=True)
    calendar.write_parquet(WORK / "calendar.parquet")
    a.write_parquet(WORK / "history.parquet")


if __name__ == "__main__":
    build()
