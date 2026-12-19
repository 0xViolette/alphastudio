"""Is the engine itself right? It must find a published factor again, reward only peeking, and pay nothing for luck."""

from __future__ import annotations

import numpy as np

from research.equities import benchmarks, factors, signals, stats
from research.equities.evaluation import equal_parts, setting, universe
from research.equities.trading import Result, simulate


def yearly(returns: np.ndarray) -> float:
    return stats.performance(returns, np.zeros(len(returns)), np.arange(len(returns)))["cagr"]


def published() -> dict[str, float]:
    """My momentum winners less losers beside IIM Ahmedabad's own series, by month."""
    s = setting()
    theirs = benchmarks.factors(s.days)["momentum"]
    tenths = factors.fifths(s.facts, s.facts.members(500), signals.change(s.facts, 252, 21), count=10)
    mine = tenths[:, 7:].mean(1) - tenths[:, :3].mean(1)
    on = np.isfinite(theirs) & (s.days >= np.datetime64("2006-02-01"))
    months = [stats.periods(x[on], s.days[on], "M")[1] for x in (mine, theirs)]
    return {"correlation": float(np.corrcoef(*months)[0, 1]), "mine": float(months[0].mean()), "theirs": float(months[1].mean())}


def peeking() -> dict[str, float]:
    """A score that is next month's return: it must look impossibly good."""
    s = setting()
    ahead = np.full_like(s.facts.growth, np.nan)
    ahead[:-22] = s.facts.growth[22:] / s.facts.growth[1:-21] - 1
    return paid(simulate(s.facts, s.facts.members(), ahead))


def luck(seed: int) -> dict[str, float]:
    """Thirty new random shares every month: they must earn the universe's return less their costs."""
    s = setting()
    score = np.random.default_rng(seed).random(s.facts.rank.shape, np.float32)
    return paid(simulate(s.facts, s.facts.members(), score))


def paid(result: Result) -> dict[str, float]:
    used = slice(result.first, None)
    return {"gross": yearly(result.gross.mean(0)[used]), "net": yearly(result.net.mean(0)[used]),
            "cost": float(result.cost[:, used].mean() * stats.YEAR), "turnover": float(result.traded[:, used].mean() / 2 * stats.YEAR)}


def survivors() -> dict[str, float]:
    """What the usual shortcuts would have shown for the same universe, before costs."""
    s = setting()
    panel, member = s.facts.panel, s.facts.members()
    alive = panel.last == len(s.days) - 1
    versions = {"as it was": member, "only shares still listed": member & alive, "today's list, held backwards": member[-1] & (panel.value > 0)}
    return {name: yearly(equal_parts(m, m.shape[1]).gross.mean(0)[universe().first:]) for name, m in versions.items()}


CHECKS = {"published factor": published, "peeking a month ahead": peeking, "survivors": survivors,
          "whole universe": lambda: paid(universe())} | {f"random {n}": lambda n=n: luck(n) for n in range(1, 7)}


def one(name: str) -> tuple[str, dict[str, float]]:
    return name, CHECKS[name]()
