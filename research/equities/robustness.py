"""Is a result more than luck, one sector or a few shares? Checks on a finished portfolio, all through the same engine."""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from multiprocessing import Pool

import numpy as np

from research.equities import evaluation, sectors, stats
from research.equities.evaluation import measured, needs_accounts, scored, setting, universe
from research.equities.trading import Costs, Result, simulate

DRAWS = 200
NO_TAX, NO_FEES = {"tax": 0, "stamp": 0}, {"exchange": 0, "gst": 0, "brokerage": 0, "depository": 0}
PARTS = {"taxes": NO_FEES | {"spread": 0, "impact": 0}, "fees": NO_TAX | {"spread": 0, "impact": 0},
         "spread": NO_TAX | NO_FEES | {"impact": 0}, "impact": NO_TAX | NO_FEES | {"spread": 0}}


def drifting(shape: tuple[int, int], memory: float, every: int, seed: int) -> np.ndarray:
    """D x N: worthless scores that keep [memory] of themselves over each [every] sessions."""
    rng = np.random.default_rng(seed)
    days, shares = shape
    steps = days // every + 2
    x = rng.standard_normal((steps, shares))
    for i in range(1, steps):
        x[i] = memory * x[i - 1] + np.sqrt(1 - memory ** 2) * x[i]
    return np.repeat(x, every, axis=0)[:days].astype(np.float32)


def turnover(result: Result) -> float:
    return float(result.traded[:, result.first:].sum(1).mean())


def varied(name: str, change: tuple[str, object]) -> tuple[np.ndarray, np.ndarray]:
    """Net return and cost by day of the base portfolio of [name] when one thing is different."""
    kind, value = change
    facts, costs, begin = setting().facts, Costs(), None  # each process opens the shared files itself
    member, score, rules = scored(name)
    if kind == "without sector":
        member = member & (facts.sector != value)
    elif kind == "without shares":
        member = member & ~np.isin(np.arange(member.shape[1]), value)
    elif kind == "costs":
        costs = Costs(**value)
    elif kind == "written off":
        panel = facts.panel.all_written_off()
        facts = replace(facts, panel=panel, growth=panel.total.astype(np.float32))
    elif kind == "random":
        memory, seed, begin = value
        score = drifting(member.shape, memory, rules.every, seed)
    result = simulate(facts, member, score, rules, costs, begin)
    return result.net.mean(0), result.cost.mean(0)


def stickiness(name: str, result: Result) -> float:
    """How much of itself a random score must keep for its portfolio to trade as much as [result]."""
    member, _, rules = scored(name)
    low, high = 0.0, 0.9999
    for _ in range(9):
        middle = (low + high) / 2
        trial = simulate(setting().facts, member, drifting(member.shape, middle, rules.every, 0), replace(rules, starts=1),
                         begin=result.first - rules.delay)
        low, high = (middle, high) if turnover(trial) > turnover(result) else (low, middle)
    return middle


def beaten(net: np.ndarray, random: np.ndarray, cash: np.ndarray, window: slice) -> dict[str, float]:
    """The share of [random] portfolios with a lower return, and with a lower Sharpe, than [net]."""
    cagr = lambda x: np.prod(1 + x[..., window], axis=-1)  # noqa: E731
    sharpe = lambda x: stats.sharpe(x[window] - cash[window])  # noqa: E731
    return {"by_return": float((cagr(random) < cagr(net)).mean()),
            "by_sharpe": float((np.array([sharpe(r) for r in random]) < sharpe(net)).mean())}


def confidence(net: np.ndarray, other: np.ndarray, cash: np.ndarray, window: slice) -> dict[str, list[float]]:
    """5th, 50th and 95th percentiles over histories remade from random three-month blocks."""
    again = stats.resampled(np.stack([net[window], other[window], cash[window]], axis=1))
    years = again.shape[1] / stats.YEAR
    cagr = lambda x: np.prod(1 + x, axis=1) ** (1 / years) - 1  # noqa: E731
    ours, theirs, idle = again[..., 0], again[..., 1], again[..., 2]
    excess = ours - idle
    measures = {"cagr": cagr(ours), "ahead": cagr(ours) - cagr(theirs),
                "sharpe": excess.mean(1) / excess.std(1) * np.sqrt(stats.YEAR),
                "drawdown": np.array([stats.drawdown(r).min() for r in ours])}
    return {name: np.quantile(x, [0.05, 0.5, 0.95]).tolist() for name, x in measures.items()} | {
        "chance_ahead": float((measures["ahead"] > 0).mean())}


def examined(name: str) -> tuple[dict, dict[str, np.ndarray]]:
    """Every check of the plan on the base portfolio of [name]."""
    s = setting()
    member, score, rules = scored(name)
    compared = universe(needs_accounts(name)).net.mean(0)
    periods = s.periods(evaluation.WITH_ACCOUNTS if needs_accounts(name) else None)
    result = simulate(s.facts, member, score, rules)
    net, memory, earned = result.net.mean(0), stickiness(name, result), result.earned.mean(0)
    best = np.argsort(-earned)

    capitals = {str(c): {"capital": c * 1e7} for c in (0.25, 1, 5, 25, 50, 100, 250, 500)}
    changes = {("without sector", n): ("without sector", i) for i, n in enumerate(sectors.NAMES)}
    changes |= {("without best", str(n)): ("without shares", best[:n]) for n in (1, 5, 10, 20)}
    changes |= {("capacity", c): ("costs", capital) for c, capital in capitals.items()}
    changes |= {("cost", c, part): ("costs", capitals[c] | off) for c in ("0.25", "5", "50") for part, off in PARTS.items()}
    changes |= {("written off",): ("written off", None)}
    changes |= {("random", seed): ("random", (memory, seed, result.first - rules.delay)) for seed in range(1, DRAWS + 1)}
    with Pool(3) as pool:
        done = dict(zip(changes, pool.map(partial(varied, name), changes.values(), chunksize=4)))

    def brief(series: np.ndarray) -> dict:
        found = measured(series, compared, periods)
        return {p: {"cagr": x["cagr"], "sharpe": x["sharpe"], "ahead": x["against_universe"]["ahead"]} for p, x in found.items()}

    def group(kind: str) -> dict:
        return {k[1]: brief(series) for k, (series, _) in done.items() if k[0] == kind}

    random = np.stack([series for k, (series, _) in done.items() if k[0] == "random"])
    used = slice(result.first, len(s.days))
    kinds, falls = stats.market_states(s.nifty[used], s.days[used]), stats.falls(s.nifty[used])
    sides = {"portfolio": net, "hedged": evaluation.hedged(result).mean(0), "universe": compared, "NIFTY 50": s.nifty}
    quarters = {side: stats.by_quarter(x[used], s.days[used]) for side, x in sides.items()}
    move = lambda x, a, b: float(np.prod(1 + x[used][a:b + 1]) - 1)  # noqa: E731
    table = {
        "random": {p: beaten(net, random, s.cash, s.window(p)) for p in periods},
        "luck": {p: confidence(net, compared, s.cash, s.window(p)) for p in periods},
        "without sector": group("without sector"), "without best": group("without best"),
        "best shares": {s.facts.panel.keys[i]: float(earned[i]) for i in best[:10]},
        "capacity, Rs crore": group("capacity"),
        "cost a year": {c: {part: {p: float(done["cost", c, part][1][s.window(p)].mean() * stats.YEAR) for p in periods}
                            for part in PARTS} for c in ("0.25", "5", "50")},
        "all vanished shares worthless": brief(done["written off",][0]),
        "quarters": {kind: {"count": int(on.sum())} | {side: float(x[on].mean()) for side, x in quarters.items()}
                     for kind, on in kinds.items()},
        "falls": [{"from": str(s.days[used][a]), "to": str(s.days[used][b])} | {side: move(x, a, b) for side, x in sides.items()}
                  for a, b in falls],
        "after tax at 20%": {p: stats.after_tax(net[s.window(p)], s.days[s.window(p)]) for p in periods}}
    cagr = lambda x, p: np.prod(1 + x[..., s.window(p)], axis=-1) ** (stats.YEAR / (s.window(p).stop - s.window(p).start)) - 1  # noqa: E731
    return table, {f"random cagr {p}": cagr(random, p) for p in periods}
