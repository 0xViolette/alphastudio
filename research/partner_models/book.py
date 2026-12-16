"""A long and short book of stock futures: what it holds each day, what it earns and what trading it costs, in rupees on a
fixed capital, so that a day's result over the capital is its return."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from research.equities import benchmarks
from research.partner_models import inputs

CAPITAL = 1e7
CONTRACT = CAPITAL / 15  # rupees a name, about one contract
SPREAD = (2.904, -0.285, 0.481)  # half the spread of stock futures in bp, as in facts.SPREAD, from 378 contract-days
STT, NSE, SEBI, STAMP, GST, BROKERAGE = 5e-4, 1.83e-5, 1e-6, 2e-5, 0.18, 20.0
IMPACT = 0.6
INDEX_SLIP = 1e-4  # NIFTY futures, a side
HEDGE_STEP = 0.05 * CAPITAL  # the hedge is moved once it is this far off


@dataclass(frozen=True, slots=True)
class Rules:
    longs: int = 15
    shorts: int = 15
    keep: int = 45
    sector: int = 4
    every: int = 1
    delay: int = 1
    size: float = CONTRACT
    costs: float = 1.0
    hedge: bool = True


@dataclass(frozen=True, slots=True)
class Book:
    gross: np.ndarray  # D: rupees before costs
    cost: np.ndarray  # D
    traded: np.ndarray  # D: rupees bought and sold in stock futures
    long: np.ndarray  # D: rupees held long at the close
    short: np.ndarray
    hedge: np.ndarray  # D: NIFTY futures held
    earned: np.ndarray  # N: before costs, by share

    @property
    def net(self) -> np.ndarray:
        return (self.gross - self.cost) / CAPITAL


def fees(sold: np.ndarray, rupees: np.ndarray) -> np.ndarray:
    """Taxes and fees of futures orders, as a fraction of each order."""
    return np.where(sold, STT, STAMP) + (NSE + SEBI + BROKERAGE / np.maximum(rupees, 1)) * (1 + GST)


def slippage(f, t: int, names: np.ndarray, rupees: np.ndarray) -> np.ndarray:
    level, by_value, by_risk = SPREAD
    size, risk = np.log(f.traded[t, names] / 1e7), np.log(np.maximum(f.volatility[t, names], 0.005) / 0.02)
    half = np.exp(level + by_value * size + by_risk * risk) / 1e4
    return half + IMPACT * f.volatility[t, names] * np.sqrt(rupees / f.traded[t, names])


def rolls(days: np.ndarray) -> np.ndarray:
    """D: true on the fourth session from the end of each month, about when positions move to the next contract."""
    month = days.astype("datetime64[M]")
    ends = np.flatnonzero(month[1:] != month[:-1])
    out = np.zeros(len(days), bool)
    out[ends - 3] = True
    return out


def side(order: np.ndarray, held: np.ndarray, want: int, keep: int, sector: np.ndarray, most: int) -> np.ndarray:
    """The names to hold: those held that are still among the best [keep], then the best others, [most] from a sector."""
    kept = [n for n in order[:keep] if held[n]][:want]
    used = np.bincount(sector[kept], minlength=sector.max() + 1) if kept else np.zeros(sector.max() + 1, int)
    for n in order:
        if len(kept) >= want:
            break
        if not held[n] and used[sector[n]] < most:
            kept.append(n)
            used[sector[n]] += 1
    return np.array(kept, int)


def run(score: np.ndarray, rules: Rules = Rules(), first: str = "2010-01-01") -> Book:
    """[score] is R, one a row of the inputs, higher for shares expected to do better."""
    i, f = inputs.load(), inputs.known()
    p = f.panel
    days, count = p.value.shape
    nifty = np.nan_to_num(benchmarks.index("NIFTY 50", p.days))
    cash = np.nan_to_num(benchmarks.factors(p.days)["cash"])
    roll = rolls(p.days)
    start = np.searchsorted(i.day, np.arange(days + 1))
    begin = int(np.searchsorted(p.days, np.datetime64(first)))
    gross, cost, traded, long, short, hedged = np.zeros((6, days))
    earned, hold, hedge = np.zeros(count), np.zeros(count), 0.0
    for d in range(begin, days):
        t = d - rules.delay
        rows = slice(start[t], start[t + 1])
        names, s = i.share[rows], score[rows]
        move = hold * p.to_trade[d]
        earned += move
        carry = (hold.sum() + hedge) * cash[d]  # a future earns the share's return less interest
        hold = hold + move
        hold[p.to_trade[d] == -1] = 0
        if len(names) and (d - begin) % rules.every == 0 and np.isfinite(s).all():
            fine = p.can_trade[d, names] & (p.last[names] >= d)
            order = names[np.argsort(-s, kind="stable")]
            ready = np.zeros(count, bool)
            ready[names[fine]] = True
            order = order[ready[order] | (hold[order] != 0)]
            up = side(order, hold > 0, rules.longs, rules.keep, f.sector, rules.sector)
            down = side(order[::-1], hold < 0, rules.shorts, rules.keep, f.sector, rules.sector)
            want = np.zeros(count)
            want[up] = np.where(hold[up] > 0, hold[up], rules.size)
            want[down] = np.where(hold[down] < 0, hold[down], -rules.size)
            stuck = ~p.can_trade[d] & (p.last >= d)
            want[stuck] = hold[stuck]
        else:
            want = hold
        change = want - hold
        moved = np.flatnonzero(np.abs(change) > 1)
        size = np.abs(change[moved])
        if len(moved):
            cost[d] += size @ (fees(change[moved] < 0, size) + slippage(f, t, moved, size))
            traded[d] = size.sum()
        if roll[d]:
            on = np.flatnonzero(want)
            size = np.abs(want[on])
            cost[d] += size @ (fees(True, size) + fees(False, size) + 2 * slippage(f, t, on, size))
        after = want * p.after[d]
        earned += after
        hold = want + after
        gross[d] = move.sum() + after.sum() + hedge * nifty[d] - carry
        hedge *= 1 + nifty[d]
        target = -(hold @ np.nan_to_num(f.beta[d], nan=1.0)) if rules.hedge else 0.0
        if abs(target - hedge) > HEDGE_STEP or (roll[d] and hedge):
            size = abs(target - hedge) + 2 * abs(hedge) * roll[d]
            cost[d] += size * (INDEX_SLIP + (STT + STAMP) / 2 + (NSE + SEBI) * (1 + GST))
            hedge = target
        long[d], short[d], hedged[d] = hold[hold > 0].sum(), hold[hold < 0].sum(), hedge
    return Book(gross, cost * rules.costs, traded, long, short, hedged, earned)
