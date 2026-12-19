"""The review video's paid strategy, as far as its rules are public: each month the best two of large caps, mid and
small caps, gold and debt get half the money each, and a chosen kind of shares is held through its 15 leaders.

The review it is taken from does not say how far back it looks or when a share is dropped, so those are a [Reading]."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache

import numpy as np

from research.dual_momentum import prices
from research.dual_momentum.prices import change, growth, latest
from research.dual_momentum.switch import COST
from research.equities import benchmarks, facts
from research.equities.facts import Facts
from research.equities.trading import Costs, Rules, pick

UNTIL = "2026-12-31"
LARGE, SMALLER, GOLD, DEBT = range(4)
CLASSES = ["Large caps", "Mid and small caps", "Gold", "Debt"]
SEGMENTS = {LARGE: (1, 100), SMALLER: (101, 500)}  # places by traded value
BEST = 2  # classes held
MONTH, STARTS = 21, 4  # sessions between rebalances, and portfolios on evenly spaced days
BEGIN = np.datetime64("2007-03-19")  # GOLDBEES starts trading, and both kinds of shares have a year behind them
COSTS = Costs(capital=2.5e6)


@dataclass(frozen=True, slots=True)
class Reading:
    classes: tuple[int, ...] = (12,)  # months looked back to rank the four classes, averaged
    shares: tuple[int, ...] = (12,)  # and to rank the shares
    skip: int = 0  # of those months, the latest left out for shares
    keep: int = 15  # a held share is sold once it ranks below this
    hold: int = 15
    always: tuple[int, ...] | None = None  # these classes all the time, instead of the best [BEST]
    chance: int | None = None  # seed: shares are drawn at random instead of ranked, as a test of luck


@dataclass(frozen=True, slots=True)
class World:
    facts: Facts
    days: np.ndarray
    classes: np.ndarray  # 4 x D: what one rupee became in each class
    members: dict[int, np.ndarray]  # D x N, by kind of shares


@dataclass(frozen=True, slots=True)
class Run:
    """S start days by D days."""
    net: np.ndarray  # daily return after costs
    cost: np.ndarray  # as a fraction of the portfolio
    traded: np.ndarray  # bought and sold, as a fraction of the portfolio
    weight: np.ndarray  # S x 4 x D: in each class, as of the last rebalance
    closed: np.ndarray  # finished share positions: gain, calendar days held, day sold


def segment(known: Facts, member: np.ndarray) -> np.ndarray:
    """Daily return of the [member]s in proportion to what each trades, as known the day before."""
    size = np.where(member, known.traded, 0)[:-1]
    earned = (size * known.returns[1:]).sum(1) / np.maximum(size.sum(1), 1)
    return np.concatenate([[0], earned])


@cache
def world() -> World:
    known = facts.load(UNTIL)
    days = known.panel.days
    members = {kind: (known.rank >= a) & (known.rank <= b) & (known.panel.value > 0) for kind, (a, b) in SEGMENTS.items()}
    india = prices.india()
    gold = change(latest(days, india.days, india.gold))
    nifty = benchmarks.index("NIFTY 50", days)
    classes = [nifty, segment(known, members[SMALLER]), gold, benchmarks.factors(days)["cash"]]
    return World(known, days, np.stack([growth(x) for x in classes]), members)


def gain(value: np.ndarray, t: int, months: tuple[int, ...], skip: int = 0) -> np.ndarray:
    """What each column of [value] gained by day [t], averaged over the [months] looked back, without the latest [skip]."""
    return np.mean([value[t - skip * MONTH] / value[t - m * MONTH] for m in months], axis=0) - 1


def simulate(reading: Reading, w: World | None = None) -> Run:
    w = w or world()
    begin = int(np.searchsorted(w.days, BEGIN))
    *series, closed = zip(*(one(w, reading, begin + k * MONTH // STARTS) for k in range(STARTS)))
    return Run(*map(np.stack, series), np.concatenate(closed))


def one(w: World, reading: Reading, begin: int) -> tuple[np.ndarray, ...]:
    """The accounts of one portfolio. A ranking at one close is traded the next day: shares at their average price,
    gold and debt at the close. What is bought then runs to the close before the next trades."""
    known, panel, rests = w.facts, w.facts.panel, w.classes[GOLD:].T
    days, shares = panel.value.shape
    net, cost, traded, weight = np.zeros(days), np.zeros(days), np.zeros(days), np.zeros((len(CLASSES), days))
    own, other = np.zeros(shares), np.zeros(2)  # at the last close, as fractions of the portfolio
    entry, since, closed = np.zeros(shares), np.zeros(shares, int), []
    rng, turns = np.random.default_rng(reading.chance), range(begin, days - 1, MONTH)
    for t, following in zip(turns, [*turns[1:], days - 1]):
        d, until = t + 1, following + 1
        grown = 1 + panel.to_trade[d], rests[d] / rests[t]
        before = 1 + own @ (grown[0] - 1) + other @ (grown[1] - 1)
        now, had = own * grown[0] / before, other * grown[1] / before
        chosen = reading.always or np.argsort(-gain(w.classes.T, t, reading.classes), kind="stable")[:BEST].tolist()
        want = targets(w, reading, chosen, now, t, d, rng)
        other = np.isin([GOLD, DEBT], chosen).astype(float)
        other *= (1 - want.sum()) / max(other.sum(), 1)  # with what could not be spent on shares

        moved = np.flatnonzero((np.abs(want - now) > 1e-9) & (panel.last >= d))
        size = np.abs(want - now)[moved]
        rate = COSTS.rate(want[moved] > now[moved], size * COSTS.capital, known.half_spread[t, moved],
                          known.volatility[t, moved], known.traded[t, moved])
        cost[d] = size @ rate + np.abs(other - had).sum() * COST
        traded[d] = size.sum() + np.abs(other - had).sum()

        price = known.growth[t] * grown[0]
        sold, bought = np.flatnonzero((now > 0) & (want == 0)), (now == 0) & (want > 0)
        closed += [(price[i] / entry[i] - 1, (w.days[d] - w.days[since[i]]).astype(int), d) for i in sold]
        entry[bought], since[bought] = price[bought], d

        names = np.flatnonzero(want)
        path = want[names] * (1 + panel.after[d, names]) * known.growth[d:until, names] / known.growth[d, names]
        beside = other * rests[d:until] / rests[d]
        value = 1 - want.sum() - other.sum() + path.sum(1) + beside.sum(1)
        net[d] = before * value[0] * (1 - cost[d]) - 1
        net[d + 1:until] = value[1:] / value[:-1] - 1
        weight[:, d:until] = np.array([*(want[w.members[kind][t]].sum() for kind in SEGMENTS), *other])[:, None]
        own = np.zeros(shares)
        own[names], other = path[-1] / value[-1], beside[-1] / value[-1]
    return net, cost, traded, weight, np.array(closed).reshape(-1, 3)


def targets(w: World, reading: Reading, chosen: list[int], now: np.ndarray, t: int, d: int, rng) -> np.ndarray:
    """Share weights wanted after trading on day [d]. An order that cannot be filled leaves its share as it is."""
    want, panel = np.zeros(len(now)), w.facts.panel
    for kind in set(SEGMENTS) & set(chosen):
        score = gain(w.facts.growth, t, reading.shares, reading.skip) if reading.chance is None else rng.random(len(now))
        score = np.where(w.members[kind][t], score, np.nan)
        names = pick(score, now > 0, Rules(hold=reading.hold, keep=reading.keep), w.facts.sector)
        want[names] = 1 / len(chosen) / reading.hold
    gone = panel.last < d
    stuck = ~panel.can_trade[d] & (want != now) & ~(gone & (want == 0))
    want[stuck] = now[stuck]
    free, asked = max(1 - want[stuck].sum(), 0), want[~stuck].sum()
    if asked > free:
        want[~stuck] *= free / asked
    return want
