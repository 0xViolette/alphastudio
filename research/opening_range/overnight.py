"""High-volume afternoon continuation. Buy NSE cash shares after the signal, sell next morning."""

from dataclasses import dataclass

import numpy as np
import polars as pl
from polars import col as c

from research.opening_range.trades import CAPITAL, ledger


@dataclass(frozen=True)
class Overnight:
    volume: float = 4.0
    shock: float = 2.0
    slots: int = 3
    slip: float = 5.0
    entry: str = "entry"
    exit: str = "exit"
    max_volume: float = np.inf
    max_shock: float = np.inf
    fraction: float = 0.30
    participation: float = 0.01
    child_orders: int = 1


def select(a, rule):
    """Information visible through 14:59. No reranking for orders that later cannot fill."""
    shock = c("move") / c("vol")
    ok = (
        (c("price") >= 100)
        & c("busy")
        & c("vol").is_finite()
        & c("relative").is_finite()
        & (c("relative") >= rule.volume)
        & (c("relative") < rule.max_volume)
        & (shock >= rule.shock)
        & (shock < rule.max_shock)
        & (c("move") < 0.19)
        & ((c("move") - 0.05).abs() > 0.0015)
        & ((c("move") - 0.10).abs() > 0.0015)
    )
    return (
        a.filter(ok)
        .sort(["date", "relative", "symbol"], descending=[False, True, False])
        .with_columns(rank=c("symbol").cum_count().over("date"))
        .filter(c("rank") <= rule.slots)
    )


def simulate(a, rule=Overnight()):
    orders = select(a, rule)
    cap = "latecap" if rule.entry == "later" else "cap"
    # No price range or any empty minute in the entry window means no fill.
    t = orders.filter((c(cap) > 0) & c(rule.entry).is_finite() & (c(rule.entry) > 0))
    entry = t[rule.entry].to_numpy()
    units = np.floor(
        np.minimum(
            CAPITAL * rule.fraction / rule.slots / t["signal"].to_numpy(), t[cap].to_numpy() * rule.participation
        )
    )
    # Once bought, never drop the trade for missing exit information. Apply a 5% adverse
    # mark to an alternate observable price, or a 20% loss with no next-session marks.
    exit = t[rule.exit].to_numpy()
    bad = ~np.isfinite(exit) | (exit <= 0) | (t["exit_cap"].to_numpy() <= 0)
    fallback = np.fmin(t["nextopen"].to_numpy(), t["nextclose"].to_numpy())
    exit = np.where(bad, np.where(np.isfinite(fallback), fallback * 0.95, entry * 0.8), exit)
    # Charge for additional orders and apply a 50 bp haircut if the exit exceeds 1% of prints.
    thin = units > t["exit_cap"].to_numpy() * rule.participation
    result = ledger(t, entry, exit, units, np.ones(len(t)), rule.slip, True)
    extra = (rule.child_orders - 1) * 40 * 1.18 + thin * 0.005 * units * exit
    return (
        result.with_columns(
            thin=pl.Series(thin), bad_exit=pl.Series(bad), extra=pl.Series(extra), net=c("net") - pl.Series(extra)
        ).filter(c("qty") > 0)
    ), orders.height
