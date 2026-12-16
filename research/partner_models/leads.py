"""The twelve changes to today's leads in PLAN.md: the opening-range short, and momentum shares with gold.

    uv run python -m research.partner_models.leads [--second] [names]"""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from functools import cache

import numpy as np
import polars as pl

from research.dual_momentum import prices
from research.equities import benchmarks, facts, signals, trading
from research.opening_range import trades
from research.opening_range.trades import Setup
from research.partner_models import bar, book, inputs
from research.partner_models.book import CAPITAL, IMPACT
from research.partner_models.inputs import WORK

OPENING = {"choose": ("2020-05-01", "2021-10-22"), "second": ("2021-10-25", "2025-12-31")}
MONEY = 0.35  # of the capital in shares and gold
SURGE = Setup(picks=5, liquidity=True, minrv=5.0, stop=50, direction="short")
SHORTS = {"1 as found": (SURGE, 0.0), "2 Rs 100 crore a day": (SURGE, 1e9), "3 no stop": (replace(SURGE, stop=0), 0.0),
          "4 after a gap down": (replace(SURGE, min_gap=0.0), 0.0), "5 15 minutes": (replace(SURGE, minutes=15), 0.0),
          "6 ten slots": (replace(SURGE, picks=10), 0.0)}
SIGNALS = ("12 months less the last", "6 months less the last", "3 months less the last", "12 months per unit of risk")
ETF_COST = 0.0015


@cache
def candidates() -> pl.DataFrame:
    return trades.universe()


def worth(t: pl.DataFrame, rule: Setup, capital: float = CAPITAL) -> tuple[np.ndarray, np.ndarray]:
    """Rupees each trade of [t] makes before costs, and what it costs."""
    column = lambda c: t[c].to_numpy().astype(float)  # noqa: E731
    price, end = column("entry"), column(f"exit{rule.stop}" if rule.stop else "flat")
    slot = capital / rule.picks
    units = np.minimum(slot / column("trigger"), slot * 0.01 / (0.5 * column("atr")))
    units = np.floor(np.minimum(units, column("openvol") * 0.005))
    size = units * price
    half = facts.half_spread(np.maximum(column("adv"), 1.0), column("vol"), price)
    slip = half + IMPACT * column("vol") * np.sqrt(size / column("adv"))
    return units * (price - end), trades.costs(units * end, size) + slip * units * (price + end)


def taken(name: str, table: pl.DataFrame | None = None) -> pl.DataFrame:
    """The trades of [name]: the day's list, less the shares that never broke their opening range."""
    rule, least = SHORTS[name]
    t = trades.shortlist((candidates() if table is None else table).filter(pl.col("adv") >= least), rule)
    return t.filter(pl.col("enter") >= 0, pl.col("entry").is_finite())


def by_day(t: pl.DataFrame, rupees: np.ndarray) -> np.ndarray:
    return np.bincount(np.searchsorted(bar.days(), t["date"].to_numpy().astype("datetime64[D]")), rupees, len(bar.days()))


def opening(name: str, costs: float = 1.0, table: pl.DataFrame | None = None, capital: float = CAPITAL) -> tuple[np.ndarray, np.ndarray, int]:
    """D: the day's result over the capital, after and before costs; and the number of trades."""
    t = taken(name, table)
    gross, charge = worth(t, SHORTS[name][0], capital)
    return by_day(t, gross - costs * charge) / capital, by_day(t, gross) / capital, len(t)


@cache
def shares(costs: float, capital: float = CAPITAL) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """D: net return, gross return and beta of 20 momentum shares of low beta, bought with half of [MONEY]."""
    f = inputs.known()
    member = f.members()
    with np.errstate(invalid="ignore", divide="ignore"):
        score = signals.family(f, member, {k: signals.MOMENTUM[k] for k in SIGNALS})
    r = trading.simulate(f, member, score, trading.Rules(hold=20, keep=40, beta_cap=1.0),
                         trading.Costs(capital=capital * MONEY / 2, times=costs))
    return r.net.mean(0), r.gross.mean(0), r.beta.mean(0)


@cache
def gold() -> np.ndarray:
    days = bar.days()
    at, close = prices.series(prices.etf("GOLDBEES"))
    return prices.change(prices.latest(days, at, close))


def mixed(name: str, costs: float = 1.0, capital: float = CAPITAL) -> tuple[np.ndarray, np.ndarray, int]:
    days = bar.days()
    cash = np.nan_to_num(benchmarks.factors(days)["cash"])
    nifty = np.nan_to_num(benchmarks.index("NIFTY 50", days))
    net, gross, beta = shares(costs, capital)
    both = [np.nan_to_num(x) - cash for x in (net, gross)]
    metal = np.nan_to_num(gold()) - cash
    half = np.full(len(days), 0.5)
    share, own = half, half
    extra = np.zeros(len(days))
    if name.startswith("8"):
        a, b = 1 / bar.risk(both[0]), 1 / bar.risk(metal)
        share = np.nan_to_num(monthly(a / (a + b)), nan=0.5)
        own = 1 - share
    if name.startswith("9"):
        share = 0.5 * np.nan_to_num(np.minimum(monthly(0.15 / bar.risk(both[0])), 1), nan=1)
    if name.startswith("10"):
        extra = -0.5 * np.r_[0, beta[:-1]] * (nifty - cash + costs * 0.00075 / 21)
    if name.startswith("12"):
        level = np.cumprod(1 + nifty)
        above = np.r_[0, (level > np.convolve(level, np.ones(200) / 200)[:len(level)])[:-1]]
        share = 0.5 * monthly(above)
    moved = np.abs(np.diff(share, prepend=share[0])) * 0.003 + np.abs(np.diff(own, prepend=own[0])) * ETF_COST
    out = [MONEY * (share * stock + own * metal + extra - costs * moved) for stock in both]
    if name.startswith("11"):
        i, f = inputs.load(), inputs.known()
        with np.errstate(invalid="ignore", divide="ignore"):
            score = signals.family(f, i.member, {k: signals.MOMENTUM[k] for k in SIGNALS})[i.day, i.share]
        b = book.run(np.nan_to_num(score, nan=0.5), book.Rules(every=21, size=MONEY / 2 * CAPITAL / 15, costs=costs))
        out = [x + MONEY * 0.5 * metal for x in (b.net, b.gross / CAPITAL)]
    return out[0], out[1], 0


def monthly(x: np.ndarray) -> np.ndarray:
    """[x] held at its value at the start of each month."""
    month = bar.days().astype("datetime64[M]")
    first = np.maximum.accumulate(np.where(np.r_[True, month[1:] != month[:-1]], np.arange(len(x)), 0))
    return np.asarray(x, float)[first]


MIXES = ["7 as found", "8 equal risk", "9 steady risk", "10 beta hedged", "11 long and short", "12 above 200 days"]


def series(name: str, costs: float = 1.0) -> tuple[np.ndarray, np.ndarray, int]:
    return opening(name, costs) if name in SHORTS else mixed(name, costs)


def main() -> None:
    look = "second" if "--second" in sys.argv else "choose"
    names = [n for n in sys.argv[1:] if not n.startswith("--")] or [*SHORTS, *MIXES]
    folder = WORK / f"leads {look}"
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        period = OPENING[look] if name in SHORTS else bar.SECOND if look == "second" else bar.CHOOSE
        (net, gross, _), w = series(name), bar.window(period)
        a = bar.alone(net, period)
        found = json.dumps({"try": name, "gross sharpe": round(bar.sharpe(gross[w]), 2), "sharpe": round(a["sharpe"], 2),
                            "return %": round(100 * a["return"], 1), "fall %": round(100 * a["fall"], 1),
                            "double": round(bar.sharpe(series(name, 2.0)[0][w]), 2)})
        (folder / f"{name}.json").write_text(found)
        print(found, flush=True)


if __name__ == "__main__":
    main()
