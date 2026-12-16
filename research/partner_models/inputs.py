"""What the stock models see: one row a day for each F&O share, every input known at that day's close and ranked among
the day's shares from -1 to 1, and the return each row is asked to forecast."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache

import numpy as np
import polars as pl

from research.equities import benchmarks, facts, panel, signals
from research.equities.facts import MONTH, YEAR, rolling
from research.equities.fetch import EQUITIES
from research.opening_range.contracts import symbols
from workspace import ROOT

UNTIL = "2026-12-23"
WORK = ROOT / ".scratch" / "partner-models" / "cache"
MOST_TRADED = 200  # stands in for the F&O list until the first one on disk, of April 2020
FAST = ["r1", "r3", "r5", "r10", "r21", "late1", "late5", "volume1", "volume5", "r1 x volume", "r5 x volume",
        "sector5", "sector21", "stretch", "best21", "worst21"]
SLOW = ["m63", "m126", "m252", "m252 / risk", "own", "sector126", "high", "risk21", "risk252", "risk change", "own risk",
        "beta", "illiquid", "size", "volume trend", "busy move", "busy age"]
STATE = ["market21", "market risk", "market trend", "spread of returns"]


@dataclass(frozen=True, slots=True)
class Inputs:
    member: np.ndarray  # D x N: in the F&O list, or its stand-in, and trading
    day: np.ndarray  # R: the day of each row
    share: np.ndarray  # R: and its share
    x: np.ndarray  # R x inputs, -1 to 1
    state: np.ndarray  # R x market states
    y: dict[int, np.ndarray]  # by horizon, R: forward return with market and sector removed, in units of its risk


@cache
def known() -> facts.Facts:
    return facts.load(UNTIL)


def listed(f: facts.Facts) -> np.ndarray:
    """D x N: in the F&O list of the month before; the last list, of November 2025, is carried on."""
    candles = pl.read_parquet(EQUITIES / "1d" / "candles.parquet", columns=["date", "key", "symbol", "close", "prev_close"])
    latest = panel.renames(candles)
    names = {s: latest.get(k, k) for s, k in candles.select(pl.col("symbol").cast(pl.String), "key").unique().iter_rows()}
    place = {k: i for i, k in enumerate(f.panel.keys)}
    months: dict[np.datetime64, list[int]] = {}
    missing = set()
    for stamp, symbol, _ in symbols():
        key = names.get(symbol, symbol)
        if key in place:
            months.setdefault(np.datetime64(stamp, "M"), []).append(place[key])
        else:
            missing.add(symbol)
    print(f"F&O names without prices: {sorted(missing)}")
    out = (f.rank > 0) & (f.rank <= MOST_TRADED)
    month = f.panel.days.astype("datetime64[M]")
    lists = sorted(months)
    for m in np.unique(month[month > lists[0]]):
        latest_list = months[max(x for x in lists if x < m)]
        rows = month == m
        out[rows] = False
        out[np.ix_(rows, latest_list)] = f.rank[np.ix_(rows, latest_list)] > 0
    return out & (f.panel.value > 0)


def residuals(f: facts.Facts, member: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Daily return less beta times the NIFTY's, split into the sector's average and the share's own."""
    nifty = np.nan_to_num(benchmarks.index("NIFTY 50", f.panel.days)).astype(np.float32)[:, None]
    beta = np.nan_to_num(signals.before(f.beta, 1), nan=1.0)
    left = f.returns - beta * nifty
    before = signals.before(member.astype(np.float32), 1) == 1
    sector = np.nan_to_num(signals.by_sector(f, left, before)).astype(np.float32)
    return sector, left - sector


def busiest(own: np.ndarray, busy: np.ndarray, n: int = 63) -> tuple[np.ndarray, np.ndarray]:
    """The share's own move on its busiest day of the last [n], and how many sessions ago that was."""
    windows = np.lib.stride_tricks.sliding_window_view(np.nan_to_num(busy, nan=-9), n, axis=0)
    move, age = np.full(own.shape, np.nan, np.float32), np.full(own.shape, np.nan, np.float32)
    for i in range(len(windows)):
        at = windows[i].argmax(1)
        move[i + n - 1] = own[i + at, np.arange(own.shape[1])]
        age[i + n - 1] = n - 1 - at
    return move, age


def built(f: facts.Facts, member: np.ndarray) -> dict[str, np.ndarray]:
    sector, own = residuals(f, member)
    between = lambda x, start, end=0: signals.before(rolling(x, start - end), end)  # noqa: E731
    value = f.panel.value
    month_value = np.maximum(rolling(value, 63) / 63, 1)
    volume1, volume5 = np.log(np.maximum(value, 1) / month_value), np.log(np.maximum(rolling(value, 5) / 5, 1) / month_value)
    deviation = lambda x, n: np.sqrt(np.maximum(rolling(x ** 2, n) / n - (rolling(x, n) / n) ** 2, 1e-10))  # noqa: E731
    slide = lambda x, n: np.concatenate([np.full((n - 1, x.shape[1]), np.nan, np.float32),  # noqa: E731
                                         np.lib.stride_tricks.sliding_window_view(x, n, axis=0).max(-1)])
    r1, r5, risk21 = own, rolling(own, 5), deviation(f.returns, 21)
    m252 = between(own, YEAR, MONTH)
    busy_move, busy_age = busiest(own, volume1)
    return {
        "r1": r1, "r3": rolling(own, 3), "r5": r5, "r10": rolling(own, 10), "r21": rolling(own, MONTH),
        "late1": f.panel.after, "late5": rolling(f.panel.after, 5), "volume1": volume1, "volume5": volume5,
        "r1 x volume": r1 / f.volatility * volume1, "r5 x volume": r5 / f.volatility * volume5,
        "sector5": rolling(sector, 5), "sector21": rolling(sector, MONTH), "stretch": signals.stretch(f, member),
        "best21": slide(f.returns, MONTH), "worst21": -slide(-f.returns, MONTH),
        "m63": between(own, 63, MONTH), "m126": between(own, 126, MONTH), "m252": m252, "m252 / risk": m252 / f.volatility,
        "own": signals.own_momentum(f, member), "sector126": between(sector, 126, MONTH),
        "high": f.growth / slide(np.nan_to_num(f.growth), YEAR), "risk21": risk21, "risk252": f.volatility,
        "risk change": risk21 / f.volatility, "own risk": deviation(own, 63), "beta": f.beta,
        "illiquid": rolling(np.abs(f.returns) / np.maximum(value, 1), 63), "size": np.log(f.traded),
        "volume trend": np.log(month_value / np.maximum(rolling(value, YEAR) / YEAR, 1)), "busy move": busy_move,
        "busy age": busy_age}


def states(f: facts.Facts, member: np.ndarray) -> np.ndarray:
    """D x states of the market as a whole, the same for every share."""
    nifty = np.nan_to_num(benchmarks.index("NIFTY 50", f.panel.days)).astype(np.float32)[:, None]
    level = np.cumprod(1 + nifty, axis=0)
    month = np.where(member, rolling(f.returns, MONTH), np.nan)
    columns = [rolling(nifty, MONTH), np.sqrt(rolling(nifty ** 2, MONTH) / MONTH), level / (rolling(level, 200) / 200) - 1,
               np.nanstd(month, axis=1, keepdims=True)]
    return np.hstack(columns).astype(np.float32)


def forward(f: facts.Facts, member: np.ndarray, h: int) -> np.ndarray:
    """D x N: return from the next day's average price to the one [h] sessions later, less beta times the average share's
    and less the sector's, over the share's risk; at most 3 either way."""
    d = len(f.panel.days)
    after = 1 + f.panel.after
    move = np.full(member.shape, np.nan, np.float32)
    start, end = np.arange(1, d - h), np.arange(1 + h, d)
    # growth at an average price is the growth at that day's close without the way from there to the close
    average = np.nan_to_num(f.growth) / after
    with np.errstate(divide="ignore", invalid="ignore"):
        move[:d - h - 1] = average[end] / average[start] - 1
    move[~member] = np.nan
    mean = np.nanmean(move, axis=1, keepdims=True)
    left = move - f.beta * mean / np.nanmean(np.where(member, f.beta, np.nan), axis=1, keepdims=True)
    left -= signals.by_sector(f, left, member & np.isfinite(left))
    return np.clip(left / (f.volatility * np.sqrt(h)), -3, 3)


def ranked(x: np.ndarray, member: np.ndarray) -> np.ndarray:
    """-1 for the lowest of the day's members to 1 for the highest; 0 for a blank."""
    return np.nan_to_num(signals.percentile(x, member) * 2 - 1, nan=0.0)


@cache
def load() -> Inputs:
    file = WORK / "inputs.npz"
    if file.exists():
        a = np.load(file)
        return Inputs(a["member"], a["day"], a["share"], a["x"], a["state"], {h: a[f"y{h}"] for h in (5, 20)})
    f = known()
    with np.errstate(invalid="ignore", divide="ignore"):
        member = listed(f)
        day, share = np.nonzero(member)
        raw = built(f, member)
        x = np.stack([ranked(raw.pop(name), member)[day, share] for name in FAST + SLOW], axis=1)
        y = {h: forward(f, member, h)[day, share] for h in (5, 20)}
    out = Inputs(member, day.astype(np.int32), share.astype(np.int32), x, states(f, member)[day], y)
    WORK.mkdir(parents=True, exist_ok=True)
    np.savez(file, member=member, day=out.day, share=out.share, x=x, state=out.state, y5=y[5], y20=y[20])
    return out


if __name__ == "__main__":
    i = load()
    days = known().panel.days
    print(i.x.shape, days[0], days[-1], known().panel.value.shape)
    for year in range(2006, 2027):
        rows = days[i.day].astype("datetime64[Y]").astype(int) + 1970 == year
        if rows.any():
            print(year, round(rows.sum() / len(np.unique(i.day[rows])), 1), "shares a day")
