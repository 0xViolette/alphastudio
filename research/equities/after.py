"""Questions that came up after the sealed years were opened. Nothing here chose a rule; it explains the results.

NSE sells indices on the same factors, which funds follow. How do my portfolios compare, and where does the difference
come from? And does momentum still lead with prices from another source?"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import polars as pl

from research.equities import accounts, benchmarks, facts, signals, stats
from research.equities.evaluation import FAMILIES, family_score, setting
from research.equities.facts import Facts
from research.equities.panel import EQUITIES
from research.equities.trading import Rules, simulate

FROM = "2021-01-01"
INDICES = {"Momentum": "Momentum index", "Value": "Value index", "Quality": "Quality index",
           "low volatility": "Low volatility index"}
MOST = 0.05  # of an NSE factor index in one share
APART = 0.05  # two sources further apart on a day differ over a demerger, a rights issue or a split, not over a price


def window() -> slice:
    """From [FROM] to the last day on which NSE's own report gave its factor indices."""
    days, index = setting().days, benchmarks.index("Momentum index", setting().days)
    return slice(int(np.searchsorted(days, np.datetime64(FROM))), int(np.flatnonzero(np.isfinite(index))[-1]) + 1)


def measured(returns: np.ndarray) -> dict[str, float]:
    s, w = setting(), window()
    return stats.performance(np.nan_to_num(returns[w]), s.cash[w], s.days[w])


def index_and_mine(net: dict[str, np.ndarray]) -> dict[str, dict]:
    """Each of my portfolios after costs beside NSE's index of the same factor, dividends included, no fund costs."""
    s = setting()
    return {name: {"mine": measured(net[name]), "index": measured(benchmarks.index(index, s.days))}
            for name, index in INDICES.items()}


def held(member: np.ndarray, score: np.ndarray, every: int, starts: int, size: np.ndarray | None) -> np.ndarray:
    """D: daily return before costs of the 30 best, in equal parts or by [size] x score with at most [MOST] in one."""
    s, w = setting(), window()
    total = np.zeros(len(s.days))
    for k in range(starts):
        for t in range(w.start - 1 - k * every // starts, w.stop, every):
            names = np.flatnonzero(member[t] & np.isfinite(score[t]))
            best = names[np.argsort(-score[t, names])[:30]]
            weight = np.ones(len(best)) if size is None else size[t, best] * (1 + score[t, best])
            weight = weight / weight.sum()
            while size is not None and weight.max() > MOST + 1e-9:
                over = weight >= MOST - 1e-9
                weight = np.where(over, MOST, weight * (1 - MOST * over.sum()) / weight[~over].sum())
            path = np.cumprod(1 + s.facts.returns[t + 2:t + 2 + every, best], axis=0) @ weight
            total[t + 2:t + 2 + len(path)] += path / np.concatenate([[1.0], path[:-1]]) - 1
    return total / starts


def steps() -> dict[str, dict]:
    """From NSE's momentum index to my portfolio, one difference at a time."""
    s = setting()
    size = np.nan_to_num(accounts.load(s.facts)["market value"])
    ranked = np.argsort(np.argsort(-np.where(s.facts.rank > 0, size, -1), axis=1), axis=1)
    largest = (ranked < 200) & (s.facts.rank > 0) & (size > 0)

    def theirs(member: np.ndarray) -> np.ndarray:
        return sum(signals.percentile(signals.change(s.facts, n, 21) / s.facts.volatility, member) for n in (147, 252)) / 2

    traded = {n: s.facts.members(n) for n in (200, 300)}
    rows = {
        "NSE's Momentum 30 index": benchmarks.index("Momentum index", s.days),
        "my copy: 200 largest companies, its two signals, weights by size, changed twice a year": held(
            largest, theirs(largest), 126, 6, size),
        "in equal parts": held(largest, theirs(largest), 126, 6, None),
        "changed every month": held(largest, theirs(largest), 21, 4, None),
        "the 200 most traded, not the 200 largest": held(traded[200], theirs(traded[200]), 21, 4, None),
        "the 300 most traded": held(traded[300], theirs(traded[300]), 21, 4, None),
        "all six signals: my portfolio before costs": held(traded[300], family_score("Momentum"), 21, 4, None)}
    return {name: measured(x) for name, x in rows.items()}


def nubra_returns() -> np.ndarray:
    """D x N: from close to close by Nubra's prices, without dividends; blank where it has none."""
    s = setting()
    rows = pl.read_parquet(EQUITIES / "1d" / "nubra.parquet")
    dates = rows["date"].to_numpy().astype("datetime64[D]")
    day = np.minimum(np.searchsorted(s.days, dates), len(s.days) - 1)
    share, known = np.searchsorted(s.facts.panel.keys, rows["key"].to_numpy().astype(str)), s.days[day] == dates
    close = np.full(s.facts.returns.shape, np.nan)
    close[day[known], share[known]] = rows["close"].to_numpy()[known]
    return np.vstack([np.full(close.shape[1], np.nan), close[1:] / close[:-1] - 1])


def with_returns(known: Facts, returns: np.ndarray) -> Facts:
    """[known] had the shares earned [returns] instead, where they are given."""
    panel = known.panel
    after = np.where(np.isfinite(returns), (1 + returns) / (1 + panel.to_trade) - 1, panel.after).astype(np.float32)
    panel = replace(panel, after=after)
    return replace(known, panel=panel, **facts.derived(panel))


def second_source() -> dict[str, dict]:
    """How far apart the two sources are, and momentum since [FROM] when ranked and paid by either."""
    s, theirs = setting(), nubra_returns()
    member, w = s.facts.members(), s.window("sealed")
    apart = np.abs(theirs - s.facts.returns)
    both = member & np.isfinite(theirs)
    out = {"agreement": {"returns": int(both.sum()), "within 0.1 point": float((apart[both] < 0.001).mean()),
                         "further apart than 5 points": int((apart[both] > APART).sum())}}
    for name, known in {"the study's prices": s.facts,
                        "Nubra's closes": with_returns(s.facts, np.where(apart <= APART, theirs, np.nan))}.items():
        score = {"momentum": (signals.family(known, member, FAMILIES["Momentum"]), Rules()),
                 "all shares": (np.ones(member.shape, np.float32), Rules(hold=300, keep=300))}
        out[name] = {k: stats.performance(simulate(known, member, x, rules, begin=w.start - 1).net.mean(0)[w], s.cash[w], s.days[w])
                     for k, (x, rules) in score.items()}
    return out
