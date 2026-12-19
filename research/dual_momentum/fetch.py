"""Fetch the study's free public data into the market store, raw. A part whose file is there is skipped.

    uv run python -m research.dual_momentum.fetch

Run it only while no live run uses the Nubra account. NSE's own files come from research/equities/fetch.py."""

from __future__ import annotations

import io
import json
import time
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import polars as pl

from market import store

SHEET = ("https://docs.google.com/spreadsheets/d/1nklAgPjhQZZananGkLF0kegfHTKxnER1T1_iDh-vE6k/"
         "export?format=csv&gid=2108082934")
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{}?period1=0&period2={}&interval=1d&events=div"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DEXINUS"
FRENCH = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_daily_CSV.zip"
GOLD = "https://raw.githubusercontent.com/datasets/gold-prices/main/data/monthly.csv"
COUNTRIES = {"SPY": "United States", "EWA": "Australia", "EWC": "Canada", "EWD": "Sweden", "EWG": "Germany", "EWH": "Hong Kong",
             "EWI": "Italy", "EWJ": "Japan", "EWK": "Belgium", "EWL": "Switzerland", "EWM": "Malaysia",
             "EWN": "Netherlands", "EWO": "Austria", "EWP": "Spain", "EWQ": "France", "EWS": "Singapore",
             "EWT": "Taiwan", "EWU": "United Kingdom", "EWW": "Mexico", "EWY": "South Korea", "EWZ": "Brazil"}
SMALLER = ["NIFTYMIDCAP150.NS", "NIFTYSMLCAP250.NS"]  # NSE's collected reports end in October 2026
ETFS = ["NIFTYBEES", "GOLDBEES", "JUNIORBEES", "MON100", "HNGSNGBEES"]
ETFS_SINCE = 2015  # Nubra's daily history starts here


def download(url: str, **headers: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as reply:
        return reply.read()


def yahoo(symbol: str) -> pl.DataFrame:
    """Daily closes, and the same with dividends put back in."""
    address = YAHOO.format(urllib.parse.quote(symbol), int(time.time()))
    answer = json.loads(download(address, **{"User-Agent": "research-client/1.0"}))["chart"]["result"][0]
    prices = answer["indicators"]
    local = pl.from_epoch(pl.col("time") + answer["meta"]["gmtoffset"]).dt.date()
    return (pl.DataFrame({"time": answer["timestamp"], "close": prices["quote"][0]["close"],
                          "adjusted": prices["adjclose"][0]["adjclose"]}, strict=False)
            .select(key=pl.lit(symbol), date=local, close=pl.col("close").cast(pl.Float64), adjusted=pl.col("adjusted").cast(pl.Float64))
            .drop_nulls().unique("date", keep="last").sort("date"))


def sheet() -> pl.DataFrame:
    """The weekly closes in the author's own spreadsheet, tab "BackTest - Dual Momentum"."""
    rows = [line.split(",") for line in download(SHEET).decode().splitlines()[4:]]
    rows = [(row[0], float(row[1]), float(row[5])) for row in rows if row[0] and row[1] and row[5]]
    return pl.DataFrame(rows, schema=["date", "nifty", "gold"], orient="row").with_columns(pl.col("date").str.to_date("%d/%m/%Y"))


def french() -> pl.DataFrame:
    """The whole US stock market with dividends and one-month treasury bills, daily returns."""
    packed = zipfile.ZipFile(io.BytesIO(download(FRENCH)))
    lines = [line.split(",") for line in packed.read(packed.namelist()[0]).decode("latin-1").splitlines()]
    rows = [(line[0], float(line[1]) / 100, float(line[4]) / 100) for line in lines if len(line) == 5 and line[0].strip().isdigit()]
    days, excess, cash = zip(*rows)
    return pl.DataFrame({"date": days, "excess": excess, "cash": cash}).select(
        pl.col("date").str.to_date("%Y%m%d"), stocks=pl.col("excess") + pl.col("cash"), cash="cash")


def etfs() -> pl.DataFrame:
    """Indian ETF closes from Nubra: the last weeks, which NSE's collected files lack, and a check on the rest."""
    from live.nubra.sdk import PAISE, Nubra
    from research.equities.nubra import HISTORY_RATE, IST, Paced, day_of, history

    market = Nubra.login(store.ROOT.parents[1] / "nubra", "prod").market_data
    paced, today = Paced(HISTORY_RATE), datetime.now(IST).strftime("%Y-%m-%d")
    parts = [history(market, paced, ETFS, {"close": "close"}, f"{year}-01-01", min(f"{year}-12-31", today), "1d")
             for year in range(ETFS_SINCE, int(today[:4]) + 1)]
    return pl.concat(parts).select("key", date=day_of("time"), close=pl.col("close") / PAISE).sort("key", "date")


PARTS = {
    ("factorlab", "dual-momentum", "1w"): (sheet, SHEET, "the video author's spreadsheet"),
    ("yahoo", "closes", "1d"): (
        lambda: pl.concat(ThreadPoolExecutor(4).map(yahoo, ["^BSESN", "GC=F", *SMALLER, *COUNTRIES])), YAHOO,
        "Sensex, New York gold futures, two NSE indices, and one fund a country; adjusted includes dividends"),
    ("fred", "rupee", "1d"): (
        lambda: pl.read_csv(download(FRED), try_parse_dates=True).drop_nulls().rename(
            {"observation_date": "date", "DEXINUS": "rupees"}), FRED, "rupees a dollar"),
    ("french", "market", "1d"): (french, FRENCH, "US stocks with dividends, and treasury bills"),
    ("worldbank", "gold", "1mo"): (
        lambda: pl.read_csv(download(GOLD)).rename({"Date": "month", "Price": "dollars"}), GOLD,
        "the average of each month, not its last price"),
    ("nse", "etfs", "1d"): (etfs, "Nubra history", "rupees, adjusted for splits as of the download"),
}


def path(*part: str):
    return store.ROOT.joinpath(*part) / "closes.parquet"


def main() -> None:
    for part, (load, source, note) in PARTS.items():
        if path(*part).exists():
            continue
        frame = load()
        store.folder(*part, {"from": source, "note": note})
        store.write(frame, path(*part))
        print(*part, frame.height, "rows", flush=True)


if __name__ == "__main__":
    main()
