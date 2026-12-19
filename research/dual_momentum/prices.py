"""The raw files joined into long histories of stocks, gold and cash, on the days one could trade."""

from __future__ import annotations

from datetime import date
from functools import cache

import numpy as np
import polars as pl

from research.dual_momentum.fetch import path
from research.dual_momentum.switch import Choice
from research.equities import benchmarks
from research.equities.fetch import EQUITIES

NIFTYBEES_FROM, GOLDBEES_FROM = date(2005, 1, 3), date(2007, 3, 19)
SENSEX_YIELD, NIFTY_YIELD = 1.5, 1.2  # % a year, assumed: before 2005, and until payouts are on file in 2012
PAYOUTS_FROM = date(2012, 1, 1)
YEAR = 250  # trading days, to spread a yearly rate over


@cache
def yahoo() -> pl.DataFrame:
    return pl.read_parquet(path("yahoo", "closes", "1d"))


def series(frame: pl.DataFrame, value: str = "close") -> tuple[np.ndarray, np.ndarray]:
    frame = frame.sort("date")
    return frame["date"].to_numpy().astype("datetime64[D]"), frame[value].to_numpy()


def latest(days: np.ndarray, at: np.ndarray, value: np.ndarray, side: str = "right") -> np.ndarray:
    """The last [value] known by each of [days]; with side "left", by the day before."""
    found = np.searchsorted(at, days, side) - 1
    return np.where(found >= 0, value[found], np.nan)


def growth(returns: np.ndarray) -> np.ndarray:
    return np.cumprod(1 + np.nan_to_num(returns))


def change(value: np.ndarray) -> np.ndarray:
    return np.concatenate([[0], value[1:] / value[:-1] - 1])


@cache
def etf(key: str) -> pl.DataFrame:
    """An Indian ETF's closes, adjusted for splits: NSE's files, then Nubra where they end."""
    nse = (pl.scan_parquet(EQUITIES / "1d" / "candles.parquet").filter(pl.col("key") == key)
           .select("date", close=pl.col("close") / pl.col("adj_factor")).collect())
    nubra = pl.read_parquet(path("nse", "etfs", "1d")).filter(pl.col("key") == key, pl.col("date") > nse["date"].max())
    return pl.concat([nse, nubra.select("date", "close")]).sort("date")


def payouts(key: str, days: np.ndarray, close: np.ndarray) -> np.ndarray:
    """Dividends paid on each of [days] as a fraction of the close before. NIFTYBEES has kept its dividends inside its
    price since 2015."""
    actions = pl.read_parquet(EQUITIES / "1d" / "actions.parquet").filter(pl.col("key") == key, pl.col("type") == "DIVIDEND")
    split = pl.read_parquet(EQUITIES / "1d" / "candles.parquet", columns=["key", "date", "adj_factor"]).filter(pl.col("key") == key)
    paid = actions.select(pl.col("ex_date").cast(pl.Date).alias("date"), "amount").join(split, on="date")
    out = np.zeros(len(days))
    at = np.searchsorted(days, paid["date"].to_numpy().astype("datetime64[D]"))
    out[at] = (paid["amount"] / paid["adj_factor"]).to_numpy() / close[at - 1]
    return out


def rupee_gold(days: np.ndarray) -> np.ndarray:
    """World gold in rupees as of New York's last close before each of [days], without India's import duty."""
    gold = latest(days, *series(yahoo().filter(pl.col("key") == "GC=F")), "left")
    return gold * latest(days, *series(pl.read_parquet(path("fred", "rupee", "1d")), "rupees"), "left")


@cache
def india(stocks: str = "NIFTYBEES") -> Choice:
    """Since September 2000: the two ETFs once they trade, before that the Sensex and world gold in rupees."""
    fund = etf(stocks)
    sensex = yahoo().filter(pl.col("key") == "^BSESN", pl.col("date") >= date(2000, 9, 1), pl.col("date") <= fund["date"].min())
    (old, index), (new, close) = series(sensex), series(fund)
    days = np.concatenate([old[:-1], new])
    assumed = np.where(new < np.datetime64(PAYOUTS_FROM), NIFTY_YIELD / 100 / YEAR, 0)
    of_fund = change(close) + payouts(stocks, new, close) + assumed
    equity = np.concatenate([change(index) + SENSEX_YIELD / 100 / YEAR, of_fund[1:]])
    at, bees = series(etf("GOLDBEES"))
    gold = np.where(days > at[0], change(latest(days, at, bees)), change(rupee_gold(days)))
    return Choice(days, growth(benchmarks.factors(days)["cash"]), growth(equity), growth(gold))


def country(fund: str) -> Choice:
    """A country's stocks as an American would hold them, against gold and treasury bills, all in dollars."""
    days, stocks = series(yahoo().filter(pl.col("key") == fund, pl.col("date") >= date(2000, 9, 1)), "adjusted")
    gold = latest(days, *series(yahoo().filter(pl.col("key") == "GC=F")))
    at, bills = series(pl.read_parquet(path("french", "market", "1d")), "cash")
    return Choice(days, growth(latest(days, at, bills)), stocks / stocks[0], gold / gold[0])


def monthly(stocks: str) -> Choice:
    """Monthly averages, because the old gold prices are averages: "US" since 1971, "India" since 1997."""
    if stocks == "US":
        days, returns = series(pl.read_parquet(path("french", "market", "1d")), "stocks")
        cash, rupees = series(pl.read_parquet(path("french", "market", "1d")), "cash")[1], None
    else:
        days, index = series(yahoo().filter(pl.col("key") == "^BSESN"))
        returns, cash = change(index) + SENSEX_YIELD / 100 / YEAR, benchmarks.factors(days)["cash"]
        rupees = latest(days, *series(pl.read_parquet(path("fred", "rupee", "1d")), "rupees"))
    month = days.astype("datetime64[M]")
    each, start = np.unique(month, return_index=True)
    average = lambda x: np.add.reduceat(x, start) / np.diff(np.append(start, len(x)))  # noqa: E731
    gold = pl.read_parquet(path("worldbank", "gold", "1mo"))
    known = dict(zip(gold["month"], gold["dollars"]))
    dollars = np.array([known.get(str(m), np.nan) for m in each])
    used = np.isfinite(dollars) & (each >= np.datetime64("1971-01"))
    own = dollars * (average(rupees) if rupees is not None else 1)
    return Choice(each[used].astype("datetime64[D]"), average(growth(cash))[used], average(growth(returns))[used], own[used])
