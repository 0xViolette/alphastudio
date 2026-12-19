"""Daily total returns of the NSE indices and the IIMA factors, on the study's days."""

from __future__ import annotations

import numpy as np
import polars as pl

from research.equities.fetch import FACTORS, INDEX

NAMES = {"NIFTY 50": ["S&P CNX Nifty", "CNX Nifty", "Nifty 50"], "NIFTY 500": ["S&P CNX 500", "CNX 500", "Nifty 500"],
         "Momentum index": ["Nifty200 Momentum 30"], "Quality index": ["NIFTY200 Quality 30"],
         "Value index": ["NIFTY500 Value 50"], "Low volatility index": ["Nifty100 Low Volatility 30"]}
OLDER_YIELD = 1.2  # % a year: the exchange's reports, and with them the dividend yields, start in February 2012


def index(name: str, days: np.ndarray) -> np.ndarray:
    """Daily return with dividends of an index in [NAMES] on [days]; blank before and after its closes."""
    reports = pl.read_parquet(INDEX / "candles.parquet", columns=["date", "index", "close", "div_yield"])
    later = [pl.read_parquet(f).with_columns(div_yield=pl.lit(None, pl.Float64)) for f in INDEX.glob("recent.parquet")]
    older = pl.read_parquet(INDEX / "older.parquet").with_columns(div_yield=pl.lit(OLDER_YIELD))
    own = pl.concat([reports, *later, older], how="diagonal_relaxed")  # the first source to have a day gives it
    out = returns(own.filter(pl.col("index").is_in(NAMES[name])), days)
    if name == "NIFTY 50":  # its closes start in September 2007, the NIFTY 100's in December 2005
        start = np.isfinite(out).argmax()
        out[:start] = returns(older.filter(pl.col("index") == "Nifty 100"), days)[:start]
    return out


def returns(closes: pl.DataFrame, days: np.ndarray) -> np.ndarray:
    """From one close to the next, plus a day's share of the yearly dividend yield. A day without a close is nil,
    and the next one covers it."""
    closes = closes.unique("date", keep="first", maintain_order=True).sort("date").with_columns(
        pl.col("div_yield").forward_fill())
    dates = closes["date"].to_numpy().astype("datetime64[D]")
    known = np.isin(dates, days)
    at = np.searchsorted(days, dates[known])
    close, out = closes["close"].to_numpy()[known], np.full(len(days), np.nan)
    out[at[0] + 1:at[-1] + 1] = 0
    out[at[1:]] = close[1:] / close[:-1] - 1
    out[at[0] + 1:at[-1] + 1] += np.interp(np.arange(at[0] + 1, at[-1] + 1), at, closes["div_yield"].to_numpy()[known]) / 25200
    return out


def carried(values: np.ndarray) -> np.ndarray:
    """[values] with each blank replaced by the last known one."""
    at = np.maximum.accumulate(np.where(np.isfinite(values), np.arange(len(values)), 0))
    return values[at]


def factors(days: np.ndarray) -> dict[str, np.ndarray]:
    """IIMA's daily market excess return, size, value and momentum factors and risk-free rate, on [days]."""
    table = pl.read_parquet(FACTORS / "1d" / "FourFactors_and_Market_Returns_Daily.parquet")
    dates = table["Date"].cast(pl.String).str.to_date().to_numpy().astype("datetime64[D]")
    at = np.searchsorted(dates, days)
    found = at < len(dates)
    found[found] &= dates[at[found]] == days[found]
    out = {}
    for ours, theirs in {"market": "MF", "size": "SMB", "value": "HML", "momentum": "WML", "cash": "RF"}.items():
        column = np.full(len(days), np.nan)
        column[found] = table[theirs].to_numpy().astype(float)[at[found]] / 100
        out[ours] = column
    out["cash"] = carried(out["cash"])
    return out


def chandelier(days: np.ndarray, kind: str) -> np.ndarray:
    """Daily return of the user's trend strategy in its own backtest, on NIFTY futures (from 2010) or on option prices
    with 0.5% slippage (from October 2021); blank outside it."""
    from analytics.settings import Backtest, backtest  # builds and runs the OCaml strategy

    capital = 1e7
    knobs = {"opt_slip_ticks": 0.0, "opt_slip_pct": 0.5} if kind == "synthetic" else {}
    run = backtest(Backtest(kind=kind, strategy="chandelier", initial_balance=capital, knobs=knobs))
    at_close = {bar.dt.date(): equity for bar, equity in zip(run.bars, run.account.equity)}
    dates, equity = np.array(list(at_close), "datetime64[D]"), np.array(list(at_close.values()))
    known = np.isin(dates, days)
    out, at = np.full(len(days), np.nan), np.searchsorted(days, dates[known])
    if not len(at):
        return out
    out[at[0]:at[-1] + 1] = 0
    out[at] = np.diff(equity[known], prepend=capital) / np.concatenate([[capital], equity[known][:-1]])
    return out
