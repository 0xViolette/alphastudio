"""The price signals. Each is a D x N array, higher for shares expected to do better, from facts known at the close.

Signals of one family are combined as the plain average of their rank percentiles, all of them, never a chosen few."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from research.equities.facts import MONTH, YEAR, Facts, rolling


def before(x: np.ndarray, sessions: int) -> np.ndarray:
    """[x] as it was [sessions] earlier."""
    out = np.full(x.shape, np.nan, x.dtype)
    out[sessions:] = x[:len(x) - sessions]
    return out


def change(facts: Facts, start: int, end: int = 0) -> np.ndarray:
    """Total return from [start] to [end] sessions ago."""
    return before(facts.growth, end) / before(facts.growth, start) - 1


def by_sector(facts: Facts, x: np.ndarray, member: np.ndarray) -> np.ndarray:
    """D x N: the average of [x] over the members of each share's sector that day."""
    filled, out = np.where(member, x, np.nan), np.zeros_like(x)
    for s in range(facts.sector.max() + 1):
        own = facts.sector == s
        count = np.isfinite(filled[:, own]).sum(1)
        out[:, own] = (np.nansum(filled[:, own], axis=1) / np.maximum(count, 1))[:, None]
    return out


def in_sector(signal: Callable) -> Callable:
    """[signal] less the average of its sector."""
    def relative(facts: Facts, member: np.ndarray) -> np.ndarray:
        x = signal(facts, member)
        return x - by_sector(facts, x, member)
    return relative


def own_momentum(facts: Facts, member: np.ndarray) -> np.ndarray:
    """Return from a year to a month ago that neither the market nor the sector explains, against its own noise."""
    n = YEAR - MONTH
    known = before(member.astype(np.float32), 1) == 1
    market = (facts.returns * known).sum(1) / np.maximum(known.sum(1), 1)
    m = np.repeat(market[:, None].astype(np.float32), known.shape[1], axis=1)
    s = by_sector(facts, facts.returns, known) - m
    mean = {k: rolling(x, n) / n for k, x in {"r": facts.returns, "m": m, "s": s}.items()}

    def spread(a, b, x, y):
        return rolling(x * y, n) / n - mean[a] * mean[b]

    mm, ss, ms = spread("m", "m", m, m), spread("s", "s", s, s), spread("m", "s", m, s)
    rm, rs = spread("r", "m", facts.returns, m), spread("r", "s", facts.returns, s)
    det = np.maximum(mm * ss - ms ** 2, 1e-14)
    to_market, to_sector = (rm * ss - rs * ms) / det, (rs * mm - rm * ms) / det
    left = mean["r"] - to_market * mean["m"] - to_sector * mean["s"]
    noise = spread("r", "r", facts.returns, facts.returns) - to_market * rm - to_sector * rs
    return before(left / np.sqrt(np.maximum(noise, 1e-8)), MONTH)


def stretch(facts: Facts, member: np.ndarray) -> np.ndarray:
    """How many deviations the price is above its 20-day average."""
    mean = rolling(facts.growth, 20) / 20
    return (facts.growth - mean) / np.sqrt(np.maximum(rolling(facts.growth ** 2, 20) / 20 - mean ** 2, 1e-12))


def past(start: int, end: int = 0, sign: int = 1) -> Callable:
    return lambda facts, member: sign * change(facts, start, end)


MOMENTUM = {
    "12 months less the last": past(YEAR, MONTH),
    "6 months less the last": past(6 * MONTH, MONTH),
    "3 months less the last": past(3 * MONTH, MONTH),
    "12 months per unit of risk": lambda f, m: change(f, YEAR, MONTH) / f.volatility,
    "12 months within the sector": in_sector(past(YEAR, MONTH)),
    "12 months of its own": own_momentum}
REVERSAL = {
    "1 day down": past(1, sign=-1), "3 days down": past(3, sign=-1), "5 days down": past(5, sign=-1),
    "below its 20-day average": lambda f, m: -stretch(f, m), "5 days down within the sector": in_sector(past(5, sign=-1))}
CONTROLS = {
    "last month": past(MONTH), "low volatility": lambda f, m: -f.volatility, "low beta": lambda f, m: -f.beta,
    "small": lambda f, m: -np.log(f.traded)}


def percentile(signal: np.ndarray, member: np.ndarray) -> np.ndarray:
    """Rank among the day's members, 0 the worst and 1 the best; equal values share the middle of their ranks, and a
    blank stays blank."""
    out = np.full(member.shape, np.nan, np.float32)
    for day, known in enumerate(member & np.isfinite(signal)):
        values = signal[day, known]
        order = np.sort(values)
        below, up_to = np.searchsorted(order, values), np.searchsorted(order, values, "right")
        out[day, known] = (below + up_to - 1) / 2 / max(len(values) - 1, 1)
    return out


def family(facts: Facts, member: np.ndarray, signals: dict[str, Callable]) -> np.ndarray:
    """The average percentile over all of a family's [signals]."""
    total, count = np.zeros(member.shape, np.float32), np.zeros(member.shape, np.uint8)
    for signal in signals.values():
        x = percentile(signal(facts, member), member)
        total += np.nan_to_num(x)
        count += np.isfinite(x)
    return np.where(count > 0, total / np.maximum(count, 1), np.nan)
