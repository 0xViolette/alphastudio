"""One portfolio against everything the brief compares it with: cash, a random picker, the indices, known factors.

The study sees nothing after [until], December 2020 unless the sealed years were opened on purpose."""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache, lru_cache

import numpy as np

from analytics import cache as disk
from research.equities import accounts, benchmarks, facts, factors, signals, stats
from research.equities.panel import on_disk
from research.equities.trading import Result, Rules, simulate

SWITCH = "EQUITIES_UNTIL"  # an environment variable, so that worker processes see it too
PERIODS = {"design": ("2006-02-01", "2015-12-31"), "check": ("2016-01-01", "2020-12-31"),
           "before": ("2006-02-01", "2020-12-31"), "accounts": ("2015-07-01", "2020-12-31"),
           "sealed": ("2021-01-01", "2026-12-31"), "whole": ("2006-02-01", "2026-12-31")}
WITH_ACCOUNTS = ["accounts", "sealed"]  # the periods in which signals from company accounts can be tested
FUTURES_ROLL = 0.00125  # of the hedge, each month: 0.05% STT on the sale, and 3.75 basis points of fees and spread a side
MARGIN = 0.1  # of the money kept in cash for the hedge
LEARNING = 756  # sessions before a family's record says anything about its weight
BY_RECORD = ", by record"

FAMILIES: dict[str, dict[str, Callable]] = {
    "Momentum": signals.MOMENTUM, "Reversal": signals.REVERSAL, "Quality": accounts.QUALITY, "Value": accounts.VALUE,
    "Earnings": accounts.EARNINGS}
FROM_ACCOUNTS = {"Quality", "Value", "Earnings"}
SINGLES = {name: (family, signal) for family, own in (FAMILIES | {"Control": signals.CONTROLS}).items()
           for name, signal in own.items()}


def until() -> str:
    return os.environ.get(SWITCH, "2020-12-31")


@dataclass(frozen=True, slots=True)
class Setting:
    """What was known, and what other investments earned each day."""
    facts: facts.Facts
    days: np.ndarray
    cash: np.ndarray
    nifty: np.ndarray  # NIFTY 50 with dividends
    market: np.ndarray  # NIFTY 500 with dividends; before February 2012 IIMA's market of all shares
    factors: np.ndarray  # D x 4: IIMA's market above cash, size, value, momentum

    def window(self, period: str) -> slice:
        a, b = (np.datetime64(day) for day in PERIODS[period])
        return slice(int(np.searchsorted(self.days, a)), int(np.searchsorted(self.days, b, side="right")))

    def periods(self, wanted: list[str] | None = None) -> list[str]:
        """The [wanted] periods, or all, that have started and are not cut short."""
        done = {name for name, (start, end) in PERIODS.items() if np.datetime64(start) <= self.days[-1]
                and (np.datetime64(end) <= np.datetime64(until()))}
        return [name for name in PERIODS if name in done and (wanted is None or name in wanted)]


@cache
def setting() -> Setting:
    known = facts.load(until())
    days = known.panel.days
    iima = benchmarks.factors(days)
    nifty, market = (benchmarks.index(name, days) for name in ("NIFTY 50", "NIFTY 500"))
    market = np.where(np.isfinite(market), market, iima["market"] + iima["cash"])
    published = np.stack([iima[name] for name in ("market", "size", "value", "momentum")], axis=1)
    return Setting(known, days, iima["cash"], np.nan_to_num(nifty), np.nan_to_num(market), published)


def equal_parts(member: np.ndarray, size: int) -> Result:
    """All of the members in equal parts: what a random picker can expect, after its own small costs."""
    return simulate(setting().facts, member, np.ones(member.shape, np.float32), Rules(hold=size, keep=size))


def covered(size: int = 300) -> np.ndarray:
    """D x N: members whose accounts were known, from the first day of that test. Nubra lacks the accounts of some
    dead companies, so what is made from accounts is compared with these members and not with all."""
    s = setting()
    known = np.isfinite(accounts.load(s.facts)["return on equity"])
    return s.facts.members(size) & known & (s.days >= np.datetime64(PERIODS["accounts"][0]))[:, None]


@cache
def universe(with_accounts: bool = False) -> Result:
    return equal_parts(covered() if with_accounts else setting().facts.members(), 300)


def family_score(family: str, size: int = 300) -> np.ndarray:
    """D x N: the average percentile over the family's signals among the [size] most traded, kept on disk."""
    known, sources = setting().facts, [signals.__file__, facts.__file__]
    if family in FROM_ACCOUNTS:
        sources += [accounts.__file__, accounts.STATEMENTS]
    mark = disk.key(facts.stamp(), *map(disk.file_signature, sources))
    build = lambda: {"score": signals.family(known, known.members(size), FAMILIES[family])}  # noqa: E731
    return on_disk(f"score-{until()}-{size}-{family}", mark, build)["score"]


def parts(name: str) -> list[str]:
    return name.removesuffix(BY_RECORD).split(" + ")


def needs_accounts(name: str) -> bool:
    return any((SINGLES[p][0] if p in SINGLES else p) in FROM_ACCOUNTS for p in parts(name))


@lru_cache(maxsize=1)
def scored(name: str, size: int = 300) -> tuple[np.ndarray, np.ndarray, Rules]:
    """Members, scores and base rules for one signal, one family, or families joined by " + ", which have an equal
    say unless the name ends in ", by record"."""
    known, member = setting().facts, covered(size) if needs_accounts(name) else setting().facts.members(size)
    score = [SINGLES[p][1](known, member) if p in SINGLES else family_score(p, size) for p in parts(name)]
    if len(score) == 1:
        fast = parts(name) == ["Reversal"] or parts(name)[0] in signals.REVERSAL
        return member, score[0], Rules(every=5, starts=5) if fast else Rules()
    places = np.stack([signals.percentile(x, member) for x in score])
    say = np.ones((len(places), len(member)))
    if name.endswith(BY_RECORD):
        fifth = [factors.fifths(known, member, place) for place in places]
        say = by_record(np.stack([x[:, -1] - x[:, 0] for x in fifth]))
    say = np.where(np.isfinite(places), say[:, :, None], 0)
    total = say.sum(0)
    return member, np.where(total > 0, (np.nan_to_num(places) * say).sum(0) / np.where(total > 0, total, 1), np.nan), Rules()


def by_record(earned: np.ndarray) -> np.ndarray:
    """F x D: how much each family counts, given what its best fifth [earned] above its worst each day. Half is equal;
    half follows the average until the day before, per unit of risk. All equal for the first [LEARNING] sessions."""
    count = np.maximum(np.arange(earned.shape[1]) - (earned != 0).any(0).argmax() + 1, 1)
    mean, square = np.cumsum(earned, axis=1) / count, np.cumsum(earned ** 2, axis=1) / count
    record = np.maximum(mean / np.sqrt(np.maximum(square - mean ** 2, 1e-12)), 0)
    total = record.sum(0)
    equal = 1 / len(earned)
    lean = np.where((count > LEARNING) & (total > 0), record / np.where(total > 0, total, 1), equal)
    return np.column_stack([np.full(len(earned), equal), (equal + lean[:, :-1]) / 2])


def hedged(result: Result) -> np.ndarray:
    """S x D: with NIFTY futures sold against the portfolio's beta, and [MARGIN] of the money in cash for them."""
    s = setting()
    short = result.beta * (s.nifty - s.cash + FUTURES_ROLL / 21)
    return (1 - MARGIN) * (result.net - short) + MARGIN * s.cash


def alpha(returns: np.ndarray, window: slice) -> dict[str, float]:
    """Yearly return above cash that market, size, value and momentum do not explain, from monthly returns."""
    s = setting()
    window = slice(window.start, min(window.stop, int(np.flatnonzero(np.isfinite(s.factors[:, 0]))[-1]) + 1))
    series = np.nan_to_num(np.column_stack([returns - s.cash, s.factors])[window])
    months = np.stack([stats.periods(x, s.days[window], "M")[1] for x in series.T], axis=1)
    coefficients, t = stats.regression(months[:, 0], months[:, 1:])
    return {"alpha": float(coefficients[0] * 12), "alpha_t": float(t[0])} | {
        f"to_{name}": float(c) for name, c in zip(("market", "size", "value", "momentum"), coefficients[1:])}


def measured(net: np.ndarray, compared: np.ndarray, periods: list[str] | None = None) -> dict[str, dict]:
    """A series of daily net returns, by period, on its own and against the alternatives."""
    s, out = setting(), {}
    for period in s.periods(periods):
        w = s.window(period)
        out[period] = stats.performance(net[w], s.cash[w], s.days[w]) | {
            "against_universe": stats.against(net[w], compared[w], s.cash[w]),
            "against_market": stats.against(net[w], s.market[w], s.cash[w]),
            "against_nifty": stats.against(net[w], s.nifty[w], s.cash[w]), "alpha": alpha(net, w)}
    return out


def evaluate(result: Result, compared: Result, periods: list[str] | None = None) -> dict[str, dict]:
    """Every measure of the brief, by period, for the average over the start days."""
    s, hedge = setting(), hedged(result)
    out = measured(result.net.mean(0), compared.net.mean(0), periods)
    for period, found in out.items():
        w = s.window(period)
        years = (w.stop - w.start) / stats.YEAR
        turnover = float(result.traded[:, w].sum(1).mean() / 2 / years)
        each = [stats.performance(r[w], s.cash[w], s.days[w]) for r in result.net]
        found |= {"gross_cagr": stats.performance(result.gross.mean(0)[w], s.cash[w], s.days[w])["cagr"],
                  "cost": float(result.cost[:, w].sum(1).mean() / years), "turnover": turnover,
                  "held_sessions": stats.YEAR / turnover if turnover else None,
                  "shares": float(result.count[:, w].mean()),
                  "by_start_day": [e["cagr"] for e in each], "sharpe_of_one": float(np.mean([e["sharpe"] for e in each])),
                  "hedged": stats.performance(hedge.mean(0)[w], s.cash[w], s.days[w]) | alpha(hedge.mean(0), w),
                  "sectors": result.sector[:, w].mean((0, 1)).tolist()}
    return out


def spread(fifth: np.ndarray, periods: list[str] | None = None) -> dict[str, dict]:
    """What the best fifth earns above the worst and above the average, by period, before costs."""
    s, out = setting(), {}
    for period in s.periods(periods):
        w = s.window(period)
        found = {"fifths": [stats.performance(x[w], s.cash[w], s.days[w])["cagr"] for x in fifth.T]}
        for name, x in {"spread": fifth[:, -1] - fifth[:, 0], "above": fifth[:, -1] - fifth.mean(1)}.items():
            month = stats.periods(x[w], s.days[w], "M")[1]
            found |= {name: float(month.mean() * 12), f"{name}_t": float(stats.regression(month)[1][0])}
        out[period] = found
    return out
