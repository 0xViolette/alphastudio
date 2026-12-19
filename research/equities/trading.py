"""Turn scores into portfolios and keep their accounts.

A score at one day's close is traded at the average price [delay] sessions later. Every order pays today's charges,
half the bid-ask spread, and an impact that grows with its size against what the share trades in a day."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from research.equities.facts import Facts

BASE_CAPITAL = 5e7  # rupees


@dataclass(frozen=True, slots=True)
class Rules:
    hold: int = 30  # shares held
    keep: int = 60  # a held share is sold once it ranks below this
    every: int = 21  # sessions between rebalances
    starts: int = 4  # portfolios on evenly spaced days, to average out the luck of the day
    delay: int = 1  # sessions from the score to the trade
    calm_more: bool = False  # weight by the inverse of volatility rather than equally
    share_cap: float = 1.0  # most of the portfolio in one share
    sector_cap: float = 1.0  # and most of its shares in one sector
    beta_cap: float = np.inf  # no share that moves more than this with the NIFTY 50


@dataclass(frozen=True, slots=True)
class Costs:
    capital: float = BASE_CAPITAL
    tax: float = 0.001  # STT, each side
    exchange: float = 308e-7  # NSE and SEBI fees
    stamp: float = 0.00015  # on buys
    gst: float = 0.18  # on brokerage and fees
    brokerage: float = 20.0  # rupees an order
    depository: float = 15.34  # rupees a share sold, GST included
    spread: float = 1.0  # of the half-spread
    impact: float = 0.6  # of a day's volatility, for an order as large as a day's trading
    times: float = 1.0  # everything multiplied, as a stress test

    def rate(self, buying: np.ndarray, rupees: np.ndarray, half_spread: np.ndarray, volatility: np.ndarray,
             traded: np.ndarray) -> np.ndarray:
        """Cost of each order as a fraction of its value."""
        fees = (self.exchange * rupees + self.brokerage) * (1 + self.gst)
        fees = fees + np.where(buying, self.stamp * rupees, self.depository) + self.tax * rupees
        return self.times * (fees / rupees + self.spread * half_spread + self.impact * volatility * np.sqrt(rupees / traded))


@dataclass(frozen=True, slots=True)
class Result:
    """S start days by D days, or by N shares."""
    gross: np.ndarray  # S x D: daily return before costs
    cost: np.ndarray  # S x D: paid that day, as a fraction of the portfolio
    traded: np.ndarray  # S x D: bought and sold, as a fraction of the portfolio
    beta: np.ndarray  # S x D: to the NIFTY 50, as known at the last rebalance
    count: np.ndarray  # S x D: shares held
    earned: np.ndarray  # S x N: what each share added, as a fraction of the portfolio, summed
    sector: np.ndarray  # S x D x sectors: weights at the last rebalance
    first: int  # the first trading day

    @property
    def net(self) -> np.ndarray:
        return (1 + self.gross) * (1 - self.cost) - 1


def simulate(facts: Facts, member: np.ndarray, score: np.ndarray, rules: Rules = Rules(), costs: Costs = Costs(),
             begin: int | None = None) -> Result:
    """Portfolios of the best [score]s among [member]s, D x N each; a blank score cannot be bought."""
    begin = int(member.any(1).argmax()) if begin is None else begin
    parts = [one(facts, member, score, rules, costs, begin, k * rules.every // rules.starts) for k in range(rules.starts)]
    return Result(*(np.stack(part) for part in zip(*parts)), begin + rules.delay)


def one(facts: Facts, member, score, rules: Rules, costs: Costs, begin: int, offset: int) -> tuple[np.ndarray, ...]:
    panel = facts.panel
    days, shares = panel.value.shape
    gross, cost, traded, beta, count = np.zeros((5, days), np.float32)
    earned, sector = np.zeros(shares), np.zeros((days, int(facts.sector.max()) + 1), np.float32)
    weight = np.zeros(shares)  # at the last close, as a fraction of the portfolio; the rest is cash
    turns = sorted({begin, *range(begin + offset, days - rules.delay, rules.every)})
    for t, following in zip(turns, [*turns[1:], days - rules.delay]):
        d, until = t + rules.delay, following + rules.delay
        # the old portfolio earns the way to the average price, then the trades are made there
        before = 1 + weight @ panel.to_trade[d]
        now = weight * (1 + panel.to_trade[d]) / before
        want = target(facts, member[t], score[t], now, rules, t, d)
        moved = np.flatnonzero((np.abs(want - now) > 1e-9) & (panel.last >= d))
        move = (want - now)[moved]
        if len(moved):
            rate = costs.rate(move > 0, np.abs(move) * costs.capital, facts.half_spread[t, moved],
                              facts.volatility[t, moved], facts.traded[t, moved])
            cost[d], traded[d] = np.abs(move) @ rate, np.abs(move).sum()
        # the new one earns the rest of the day, and every day until the next trade
        names = np.flatnonzero(want)
        held = want[names]
        path = held * (1 + panel.after[d, names]) * facts.growth[d:until, names] / facts.growth[d, names]
        value = 1 - held.sum() + path.sum(1)
        gross[d] = before * value[0] - 1
        gross[d + 1:until] = value[1:] / value[:-1] - 1
        earned += weight * panel.to_trade[d]
        earned[names] += path[-1] - held
        weight = np.zeros(shares)
        weight[names] = path[-1] / value[-1]
        beta[d:until], count[d:until] = held @ facts.beta[t, names], len(names)
        sector[d:until] = np.bincount(facts.sector[names], held, sector.shape[1])
    return gross, cost, traded, beta, count, earned, sector


def target(facts: Facts, member, score, now, rules: Rules, t: int, d: int) -> np.ndarray:
    """Weights wanted after trading on day [d]. An order that cannot be filled leaves its share as it is."""
    allowed = member & (facts.beta[t] <= rules.beta_cap)
    names = pick(np.where(allowed, score, np.nan), now > 0, rules, facts.sector)
    size = 1 / facts.volatility[t, names] if rules.calm_more else np.ones(len(names))
    want = np.zeros(len(now))
    want[names] = capped(size / size.sum(), rules.share_cap) if len(names) else 0
    gone = facts.panel.last < d
    stuck = ~facts.panel.can_trade[d] & (want != now) & ~(gone & (want == 0))
    want[stuck] = now[stuck]
    free, asked = 1 - want[stuck].sum(), want[~stuck].sum()
    if asked > free:
        want[~stuck] *= max(free, 0) / asked
    return want


def pick(score: np.ndarray, held: np.ndarray, rules: Rules, sector: np.ndarray) -> np.ndarray:
    """The shares to hold: those held that still rank within [keep], then the best of the rest."""
    names = np.flatnonzero(np.isfinite(score))
    order = names[np.argsort(-score[names], kind="stable")]
    kept = held[order] & (np.arange(len(order)) < rules.keep)
    order = np.concatenate([order[kept], order[~kept]])
    if rules.sector_cap < 1:
        most, used, allowed = int(rules.sector_cap * rules.hold), np.zeros(sector.max() + 1, int), []
        for share in order:
            if used[sector[share]] < most:
                used[sector[share]] += 1
                allowed.append(share)
                if len(allowed) == rules.hold:
                    break
        order = np.array(allowed, int)
    return order[:rules.hold]


def capped(weight: np.ndarray, most: float) -> np.ndarray:
    """No weight above [most]; the excess goes to the others, or to cash when all are at it."""
    for _ in range(20):
        over = weight > most
        if not over.any() or over.all():
            break
        spare = weight[~over].sum()
        weight = np.where(over, most, weight * (1 - most * over.sum()) / spare)
    return np.minimum(weight, most)
