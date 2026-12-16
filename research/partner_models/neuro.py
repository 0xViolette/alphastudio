"""Twelve ideas from neurotrader's videos on NIFTY's 30-minute bars, as listed in PLAN.md, and his shuffled-price test.

    uv run --with "numba<0.63" --with scikit-learn python -m research.partner_models.neuro [--second | --shuffle] [names]"""

from __future__ import annotations

import json
import sys
from functools import cache

import numpy as np
import polars as pl
from numba import njit

from research.equities import benchmarks
from research.partner_models import bar
from research.partner_models.inputs import WORK
from research.partner_models.nifty import MOST, RISK, SIDE
from workspace import MARKET

SECOND = ("2021-10-25", "2026-11-04")
WEEK, LINE, SLOTS = 168, 72, 13  # his windows, in bars; and the bars of a session
SIZES = (6, 12, 24, 48)
O, H, L, C = range(4)


@cache
def bars() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """T x 4 log prices, volume, session number and place in the session. Evening sessions are left out."""
    t = pl.read_parquet(MARKET / "nse/nifty-futures/30m/candles.parquet").sort("time").with_columns(
        at=pl.from_epoch(pl.col("time") + 19800)).filter(pl.col("at").dt.time().is_between(pl.time(9, 30), pl.time(15, 30)))
    minute = t["at"].dt.hour().cast(pl.Int64).to_numpy() * 60 + t["at"].dt.minute().cast(pl.Int64).to_numpy()
    day = np.searchsorted(bar.days(), t["at"].dt.date().to_numpy().astype("datetime64[D]"))
    return np.log(t.select("open", "high", "low", "close").to_numpy()), t["volume"].to_numpy().astype(float), day, (minute - 570) // 30


# ---- his measures: each knows bars up to and including t ----

@njit(cache=True)
def mean(x, n):
    out, total = np.full(len(x), np.nan), 0.0
    for t in range(len(x)):
        total += x[t] - (x[t - n] if t >= n else 0.0)
        if t >= n - 1:
            out[t] = total / n
    return out


@njit(cache=True)
def true_range(p):
    out = p[:, H] - p[:, L]
    for t in range(1, len(p)):
        out[t] = max(p[t, H], p[t - 1, C]) - min(p[t, L], p[t - 1, C])
    return out


@njit(cache=True)
def usual(x, slot, n=60):
    """The average of the last [n] values at the same time of day, this one left out."""
    out, kept, count = np.full(len(x), np.nan), np.zeros((SLOTS, n)), np.zeros(SLOTS, np.int64)
    for t in range(len(x)):
        s = slot[t]
        if count[s] >= n:
            out[t] = kept[s].mean()
        kept[s, count[s] % n] = x[t]
        count[s] += 1
    return out


@njit(cache=True)
def feeding(x, decay=0.1):
    out, keep = np.full(len(x), np.nan), np.exp(-decay)
    for t in range(1, len(x)):
        out[t] = x[t] if np.isnan(out[t - 1]) else out[t - 1] * keep + x[t]
    return out * decay


@njit(cache=True)
def line(y, side):
    """Slope and last fitted value of the closest straight line that no point passes, above for [side] 1, below for -1."""
    n = len(y)
    x = np.arange(n) - (n - 1) / 2
    slope = (x * y).sum() / (x * x).sum()
    p = int(np.argmax(side * (y - slope * x)))
    best, low, high = 0.0, -np.inf, np.inf
    square = 0.0
    for i in range(n):
        if i != p:
            d = i - p
            s = side * (y[i] - y[p]) / d
            best, square = best + side * (y[i] - y[p]) * d, square + d * d
            if d > 0:
                low = max(low, s)
            else:
                high = min(high, s)
    s = side * min(max(best / square, low), high)
    return s, y[p] + s * (n - 1 - p)


def paths(c: np.ndarray, n: int = 12) -> np.ndarray:
    """T: average number of steps between two points of the visibility graph of the last [n] closes."""
    y = np.lib.stride_tricks.sliding_window_view(c, n)
    far = np.full((n, n, len(y)), 99, np.int16)
    for a in range(n):
        far[a, a], steep = 0, np.full(len(y), -np.inf)
        for b in range(a + 1, n):
            slope = (y[:, b] - y[:, a]) / (b - a)
            far[a, b][slope > steep] = far[b, a][slope > steep] = 1
            steep = np.maximum(steep, slope)
    for k in range(n):
        far = np.minimum(far, far[:, [k]] + far[[k]])
    return np.r_[np.full(n - 1, np.nan), far.sum((0, 1)) / (n * (n - 1))]


@njit(cache=True)
def turns(x, order):
    """Indices, confirmation bars and signs of closes that are the most extreme of [order] on both sides."""
    at, sign = [], []
    for t in range(2 * order, len(x)):
        k, part = t - order, x[t - 2 * order:t + 1]
        if x[k] >= part.max():
            at.append(k)
            sign.append(1)
        elif x[k] <= part.min():
            at.append(k)
            sign.append(-1)
    return np.array(at), np.array(sign)


# ---- the fixed rules: position wanted at each close, -1 to 1 ----

@njit(cache=True)
def channel(c, n=LINE):
    out, now = np.zeros(len(c)), 0.0
    for t in range(n, len(c)):
        before = c[t - n + 1:t]
        now = 1.0 if c[t] > before.max() else -1.0 if c[t] < before.min() else now
        out[t] = now
    return out


@njit(cache=True)
def after_loser(s, c):
    out, start, take = np.zeros(len(s)), 0, False
    for t in range(1, len(s)):
        if s[t] != s[t - 1]:
            take, start = s[t - 1] != 0 and (c[t] - c[start]) * s[t - 1] < 0, t
        out[t] = s[t] if take else 0
    return out


@njit(cache=True)
def quiet_to_loud(level, c, n=WEEK):
    out, now, quiet = np.zeros(len(c)), 0.0, -1
    for t in range(1, len(c)):
        if t < n or np.isnan(level[t - n + 1]):
            continue
        part = np.sort(level[t - n + 1:t + 1])
        low, high = part[int(0.05 * (n - 1))], part[int(0.95 * (n - 1))]
        if level[t] < low or (level[t] == low):
            now, quiet = 0.0, t
        elif level[t] > high or level[t] == part[-1]:
            if now == 0 and quiet >= 0 and level[t - 1] < level[t]:
                now = np.sign(c[t] - c[quiet])
        out[t] = now
    return out


@njit(cache=True)
def beyond_line(c, n=LINE):
    out, now = np.zeros(len(c)), 0.0
    for t in range(n, len(c)):
        part = c[t - n:t]
        s, end = line(part, 1)
        r, floor = line(part, -1)
        now = 1.0 if c[t] > end + s else -1.0 if c[t] < floor + r else now
        out[t] = now
    return out


@njit(cache=True)
def flags(c, order):
    out, left, now = np.zeros(len(c)), 0, 0.0
    last, tip, base, side = np.array([-1, -1]), -1, -1, 0
    for t in range(2 * order, len(c)):
        k, part = t - order, c[t - 2 * order:t + 1]
        if c[k] >= part.max():
            last[1] = k
            if last[0] >= 0:
                base, tip, side = last[0], k, 1
        elif c[k] <= part.min():
            last[0] = k
            if last[1] >= 0:
                base, tip, side = last[1], k, -1
        if side and tip > base:
            y = c[tip:t] * side
            pole, width = (c[tip] - c[base]) * side, t - tip
            if y.max() > c[tip] * side or width >= 0.5 * (tip - base):
                side = 0
            elif width >= max(5, order // 2) and pole > 0 and c[tip] * side - y.min() < 0.75 * pole:
                s, end = line(y, 1)
                if c[t] * side > end + s:
                    now, left, side = float(side), width, 0
        out[t] = now if left > 0 else 0
        left -= 1
    return out


@njit(cache=True)
def shoulders(c, order):
    """Long after an inverse head and shoulders, taken when price is half-way up from the right shoulder."""
    at, sign = turns(c, order)
    out, left, done = np.zeros(len(c)), 0, -1
    n = 0
    for t in range(2 * order, len(c)):
        while n < len(at) and at[n] + order <= t:
            n += 1
        if n >= 4 and sign[n - 1] == 1 and sign[n - 2] == -1 and sign[n - 3] == 1 and sign[n - 4] == -1 and at[n - 1] != done:
            one, arm, head, other = at[n - 4], at[n - 3], at[n - 2], at[n - 1]
            if t > other + 1:
                two = other + 1 + int(np.argmin(c[other + 1:t + 1]))
                a, b = head - one, two - head
                fair = c[one] < (c[two] + c[other]) / 2 and c[two] < (c[one] + c[arm]) / 2
                if (c[head] < min(c[one], c[two]) and fair and max(a, b) <= 2.5 * min(a, b)
                        and c[t] > (c[two] + c[other]) / 2 and c[t - 1] <= (c[two] + c[other]) / 2):
                    left, done = other - arm, other
        out[t] = 1.0 if left > 0 else 0.0
        left -= 1
    return out


def loudness(p: np.ndarray, slot: np.ndarray) -> np.ndarray:
    spread = p[:, H] - p[:, L]
    return feeding(spread / usual(spread, slot))


def many(rule, c: np.ndarray) -> np.ndarray:
    return np.mean([rule(c, n) for n in SIZES], axis=0)


def visible(c: np.ndarray) -> np.ndarray:
    return np.nan_to_num(np.sign(paths(c) - paths(-c)))


FIXED = {"1 channel": lambda p, slot: channel(p[:, C]), "2 after a loser": lambda p, slot: after_loser(channel(p[:, C]), p[:, C]),
         "3 loud markets": lambda p, slot: quiet_to_loud(loudness(p, slot), p[:, C]), "4 trend line": lambda p, slot: beyond_line(p[:, C]),
         "6 flags": lambda p, slot: many(flags, p[:, C]), "7 shoulders": lambda p, slot: many(shoulders, p[:, C]),
         "9 visibility": lambda p, slot: visible(p[:, C])}


# ---- from positions to returns ----

@njit(cache=True)
def steady(want, size):
    """Units held over each bar: a position is sized when its sign or share changes, and then left alone."""
    out, now = np.zeros(len(want)), 0.0
    for t in range(1, len(want)):
        if want[t - 1] != (want[t - 2] if t > 1 else 0.0):
            now = want[t - 1] * size[t]
        out[t] = now
    return out


def scale(p: np.ndarray, day: np.ndarray) -> np.ndarray:
    """T: NIFTY held for a full position, from the volatility of the 21 sessions before."""
    last = np.flatnonzero(np.r_[day[1:] != day[:-1], True])
    r = np.diff(p[last, C], prepend=p[0, O])
    risk = np.sqrt(mean(r ** 2, 21) * bar.YEAR)
    each = np.minimum(RISK / np.r_[np.nan, risk[:-1]], MOST)
    return np.nan_to_num(np.repeat(each, np.diff(np.r_[-1, last])))


def returns(want: np.ndarray, p: np.ndarray, day: np.ndarray, costs: float = 1.0) -> np.ndarray:
    """T: of the capital, filled at the open after the signal; a monthly roll costs two sides."""
    held = steady(want, scale(p, day))
    before = np.r_[0, held[:-1]]
    close = np.r_[p[0, O], p[:-1, C]]
    gross = before * (np.exp(p[:, O] - close) - 1) + held * (np.exp(p[:, C] - p[:, O]) - 1)
    month = bar.days()[day].astype("datetime64[M]")
    return gross - costs * SIDE * (np.abs(held - before) + 2 * np.abs(before) * np.r_[False, month[1:] != month[:-1]])


def daily(r: np.ndarray, day: np.ndarray) -> np.ndarray:
    return np.bincount(day, r, len(bar.days()))


# ---- the shuffled-price test ----

def shuffled(p: np.ndarray, slot: np.ndarray, seed: int) -> np.ndarray:
    """The same bars and gaps in another order: each is moved among the days within its time of day."""
    rng = np.random.default_rng(seed)
    body = p - p[:, [O]]
    gap = np.r_[0, p[1:, O] - p[:-1, C]]
    for s in range(SLOTS):
        own = np.flatnonzero(slot == s)
        body[own], gap[own] = body[rng.permutation(own)], gap[rng.permutation(own)]
    move = np.cumsum(gap + np.r_[0, body[:-1, C]]) + p[0, O]
    return body + move[:, None]


def luck(name: str, period: tuple[str, str], times: int = 1000) -> dict:
    """How often [name] does as well on shuffled prices, before costs."""
    p, _, day, slot = bars()
    w = bar.window(period)
    use = (day >= w.start) & (day < w.stop)
    p, day, slot = p[use], day[use], slot[use]
    score = lambda q: bar.sharpe(daily(returns(FIXED[name](q, slot), q, day, 0.0), day)[w])  # noqa: E731
    real, noise = score(p), np.array([score(shuffled(p, slot, i)) for i in range(times)])
    return {"try": name, "gross sharpe": round(real, 2), "shuffled": round(float(noise.mean()), 2),
            "95% of shuffled": round(float(np.quantile(noise, 0.95)), 2), "luck %": round(100 * float((noise >= real).mean()), 1)}


# ---- the fitted ones ----

def entropy_and_order(c: np.ndarray, n: int = WEEK) -> tuple[np.ndarray, np.ndarray]:
    """Of the orders of three closes in a row: how evenly the six occur, and how unlike they are read backwards."""
    a, b, d = c[:-2], c[1:-1], c[2:]
    kind = np.r_[-1, -1, (a < b) * 4 + (b < d) * 2 + (a < d) * 1]
    back = {k: ((k >> 1 & 1) ^ 1) * 4 + ((k >> 2 & 1) ^ 1) * 2 + ((k & 1) ^ 1) for k in range(8)}
    share = {k: mean((kind == k).astype(float), n) + 1e-4 for k in range(8)}
    alive = [k for k in range(8) if (kind == k).any()]
    even = -sum(share[k] * np.log(share[k]) for k in alive) / np.log(6)
    return even, sum(share[k] * np.log(share[k] / share[back[k]]) for k in alive)


@njit(cache=True)
def against_volume(spread, volume, n=WEEK):
    out = np.full(len(spread), np.nan)
    for t in range(n, len(spread)):
        x, y = volume[t - n:t], spread[t - n:t]
        if np.isnan(x[0]) or np.isnan(y[0]):
            continue
        dx, dy = x - x.mean(), y - y.mean()
        slope = (dx * dy).sum() / max((dx * dx).sum(), 1e-12)
        fit = (dx * dy).sum() ** 2 / max((dx * dx).sum() * (dy * dy).sum(), 1e-12)
        out[t] = spread[t] - y.mean() - slope * (volume[t] - x.mean()) if slope > 0 and fit > 0.2 else 0.0
    return out


@njit(cache=True)
def slopes(c, n=LINE):
    out = np.full((len(c), 4), np.nan)
    for t in range(n, len(c)):
        part = c[t - n:t]
        s, end = line(part, 1)
        r, floor = line(part, -1)
        out[t] = s, r, c[t] - end - s, c[t] - floor - r
    return out


def adx(p: np.ndarray, n: int = LINE) -> np.ndarray:
    up, down = np.diff(p[:, H], prepend=p[0, H]), -np.diff(p[:, L], prepend=p[0, L])
    plus, minus = (mean(np.where((a > b) & (a > 0), a, 0.0), n) for a, b in ((up, down), (down, up)))
    return mean(np.nan_to_num(np.abs(plus - minus) / np.maximum(plus + minus, 1e-12)), n)


@cache
def measures() -> dict[str, np.ndarray]:
    p, volume, _, slot = bars()
    c, atr = p[:, C], mean(true_range(p), WEEK)
    spread = p[:, H] - p[:, L]
    loud, (even, one_way) = loudness(p, slot), entropy_and_order(c)
    fits = slopes(c) / atr[:, None]
    away = lambda n: (c - mean(c, n)) / (atr * np.sqrt(n))  # noqa: E731
    return {"loud": loud / mean(np.nan_to_num(loud, nan=1.0), WEEK), "even": even, "one way": one_way, "path": paths(c) - paths(-c),
            "thin": against_volume(spread / usual(spread, slot), volume / np.maximum(usual(volume, slot), 1.0)),
            "away 24": away(24), "away 72": away(72), "away 168": away(WEEK), "top": fits[:, 0], "floor": fits[:, 1],
            "past top": fits[:, 2], "past floor": fits[:, 3], "adx": adx(p)}


def years_of(day: np.ndarray) -> np.ndarray:
    return bar.days()[day].astype("datetime64[Y]").astype(int) + 1970


def model() -> np.ndarray:
    """Once a session, at its last bar but one: ridge and trees on all measures, for the session after."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    p, _, day, slot = bars()
    at = np.flatnonzero(slot == SLOTS - 2)
    x = np.stack(list(measures().values()), 1)[at]
    size = scale(p, day)[at]
    enter = p[np.minimum(at + 1, len(p) - 1), O]
    y = np.clip(np.r_[enter[1:] - enter[:-1], np.nan] * size, -0.03, 0.03)
    ready, year = np.isfinite(x).all(1), years_of(day[at])
    out = np.zeros(len(at))
    for now in range(2012, 2027):
        first = int(np.searchsorted(year, now))
        train = ready & np.isfinite(y) & (np.arange(len(at)) < first - 5)
        rows = ready & (year == now)
        middle, spread = x[train].mean(0), x[train].std(0)
        z = np.clip((x - middle) / spread, -4, 4)
        made, goal = z[train], y[train] - y[train].mean()
        fit = np.linalg.solve(made.T @ made + 0.5 * len(made) * np.eye(x.shape[1]), made.T @ goal)
        trees = HistGradientBoostingRegressor(max_iter=100, learning_rate=0.03, max_leaf_nodes=4, min_samples_leaf=100,
                                              l2_regularization=10, early_stopping=False, random_state=0).fit(made, goal)
        for part, seen_ in ((z @ fit, made @ fit), (trees.predict(z), trees.predict(made))):
            out[rows] += part[rows] / seen_.std() / 2
    want = np.full(len(p), np.nan)
    want[at] = np.clip(out / 1.5, -1, 1).round(1)
    return pl.Series(want).fill_nan(None).forward_fill().fill_null(0.0).to_numpy()


def breaks() -> np.ndarray:
    """Trend-line breaks either way, kept when a forest trained on the two years before gives over half."""
    from sklearn.ensemble import RandomForestClassifier
    p, volume, day, slot = bars()
    c, atr = p[:, C], mean(true_range(p), WEEK)
    fits, strength, busy = slopes(c), adx(p), volume / np.maximum(usual(volume, slot), 1.0)
    trades, inputs, until = [], [], 0
    for t in range(WEEK + LINE, len(c)):
        side = 1 if fits[t, 2] > 0 else -1 if fits[t, 3] < 0 else 0
        if not side or t < until or not np.isfinite(busy[t] + strength[t]):
            continue
        ahead = (c[t + 1:t + 13] - c[t]) * side
        hit = np.flatnonzero(np.abs(ahead) >= 3 * atr[t])
        until = t + 1 + (int(hit[0]) if len(hit) else len(ahead) - 1)
        slope, end = fits[t, 0 if side > 0 else 1], c[t] - fits[t, 2 if side > 0 else 3]
        off = np.abs(end - slope * np.arange(LINE, 0, -1) - c[t - LINE:t]) / atr[t]
        trades.append((t, until, side, (c[min(until, len(c) - 1)] - c[t]) * side > 0))
        inputs.append((side * slope / atr[t], off.mean(), off.max(), busy[t], strength[t]))
    t, x = np.array(trades), np.array(inputs)
    want, year = np.zeros(len(c)), years_of(day)
    for now in range(2012, 2027):
        first, start = np.searchsorted(year, now), np.searchsorted(year, now - 2)
        train, rows = (t[:, 0] >= start) & (t[:, 1] < first), year[t[:, 0]] == now
        forest = RandomForestClassifier(1000, max_depth=3, random_state=0, n_jobs=4).fit(x[train], t[train, 3])
        for (a, b, side, _), chance in zip(t[rows], forest.predict_proba(x[rows])[:, 1]):
            if chance > 0.5:
                want[a:b] = side
    return want


@njit(cache=True)
def shapes(c, n=24, points=5):
    """The [n] closes to each bar as five points, in units of their own spread, and which ones they are."""
    out, where = np.full((len(c), points), np.nan), np.zeros((len(c), points), np.int64)
    for t in range(n - 1, len(c)):
        y, at = c[t - n + 1:t + 1], [0, n - 1]
        while len(at) < points:
            best, pick, place = -1.0, 0, 0
            for k in range(len(at) - 1):
                a, b = at[k], at[k + 1]
                for i in range(a + 1, b):
                    d = abs(y[a] + (y[b] - y[a]) * (i - a) / (b - a) - y[i])
                    if d > best:
                        best, pick, place = d, i, k + 1
            at.insert(place, pick)
        for k in range(points):
            out[t, k], where[t, k] = y[at[k]], t - n + 1 + at[k]
        out[t] = (out[t] - out[t].mean()) / max(out[t].std(), 1e-12)
    return out, where


def martin(r: np.ndarray) -> float:
    total = r.sum()
    path = np.exp(np.cumsum(r * (1 if total >= 0 else -1)))
    pain = np.sqrt(np.mean((path / np.maximum.accumulate(path) - 1) ** 2))
    return total / max(pain, 1e-9)


def patterns() -> np.ndarray:
    from sklearn.cluster import KMeans
    from sklearn.metrics import silhouette_score
    p, _, day, _ = bars()
    x, where = shapes(p[:, C])
    fresh = np.isfinite(x[:, 0]) & np.r_[False, (where[1:, 1:-1] != where[:-1, 1:-1]).any(1)]
    after, year = np.r_[np.diff(p[:, C]), 0], years_of(day)
    want = np.zeros(len(x))

    def held(marks: np.ndarray) -> np.ndarray:
        return np.convolve(marks, np.ones(6))[:len(marks)] > 0

    for now in range(2012, 2027):
        train, rows = fresh & (year >= now - 2) & (year < now), np.isfinite(x[:, 0]) & (year == now)
        span = (year >= now - 2) & (year < now)
        for seed in range(5):
            fits = [KMeans(k, n_init=1, random_state=seed).fit(x[train]) for k in range(5, 41, 5)]
            fit = max(fits, key=lambda f: silhouette_score(x[train], f.labels_, sample_size=1000, random_state=0))
            group = np.full(len(x), -1)
            group[train] = fit.labels_
            worth = [martin((held(group == k) * after)[span]) for k in range(fit.n_clusters)]
            group[rows] = fit.predict(x[rows])
            live = rows & fresh
            want += (1.0 * held(live & (group == np.argmax(worth))) - held(live & (group == np.argmin(worth)))) / 5
    return want


def day_ends(day: np.ndarray, each: np.ndarray) -> np.ndarray:
    """A daily position as one at every bar, known from the session's last."""
    last = np.flatnonzero(np.r_[day[1:] != day[:-1], True])
    want = np.full(len(day), np.nan)
    want[last] = each
    return pl.Series(want).fill_nan(None).forward_fill().fill_null(0.0).to_numpy()


def levels(n: int = 252) -> np.ndarray:
    from scipy.signal import find_peaks
    p, _, day, _ = bars()
    last = np.flatnonzero(np.r_[day[1:] != day[:-1], True])
    c = p[last, C]
    high, low = (f.reduceat(p[:, k], np.r_[0, last[:-1] + 1]) for f, k in ((np.maximum, H), (np.minimum, L)))
    atr = mean(np.r_[high[0] - low[0], np.maximum(high[1:], c[:-1]) - np.minimum(low[1:], c[:-1])], n)
    each, now = np.zeros(len(c)), 0.0
    for t in range(n, len(c)):
        part = c[t - n + 1:t + 1]
        grid = np.linspace(part.min(), part.max(), 200)
        crowd = np.exp(-0.5 * ((grid[:, None] - part) / (3 * atr[t])) ** 2).sum(1)
        for price in grid[find_peaks(crowd, prominence=0.25 * crowd.max())[0]]:
            now = 1.0 if c[t - 1] <= price < c[t] else -1.0 if c[t - 1] >= price > c[t] else now
        each[t] = now
    return day_ends(day, each)


def against_banks() -> np.ndarray:
    _, _, day, _ = bars()
    t = pl.read_parquet(MARKET / "nse/indices/1d/candles.parquet")
    away = []
    for names in (["Nifty 50", "CNX Nifty"], ["Nifty Bank", "CNX Bank"]):
        own = t.filter(pl.col("index").is_in(names)).unique("date").sort("date")
        p = np.log(own.select("open", "high", "low", "close").to_numpy().astype(float))
        value = (p[:, C] - mean(p[:, C], 24)) / (mean(true_range(p), WEEK) * np.sqrt(24))
        out = np.full(len(bar.days()), np.nan)
        out[np.searchsorted(bar.days(), own["date"].to_numpy().astype("datetime64[D]"))] = value
        away.append(benchmarks.carried(out))
    gap, now = np.nan_to_num(away[0] - away[1])[np.unique(day)], 0.0
    each = np.zeros(len(gap))
    for i, g in enumerate(gap):
        now = 1.0 if g > 0.25 else -1.0 if g < -0.25 else 0.0 if now * g <= 0 else now
        each[i] = now
    return day_ends(day, each)


FITTED = {"5 breaks, forest": breaks, "8 levels": levels, "10 shapes": patterns, "11 against banks": against_banks, "12 model": model}
TRIES = sorted([*FIXED, *FITTED], key=lambda n: int(n.split()[0]))


@cache
def position(name: str) -> np.ndarray:
    file = WORK / f"neuro {name}.npy"
    if not file.exists():
        p, _, _, slot = bars()
        np.save(file, FIXED[name](p, slot) if name in FIXED else FITTED[name]())
    return np.load(file)


def series(name: str, costs: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """D: return after and before costs."""
    p, _, day, _ = bars()
    return tuple(daily(returns(position(name), p, day, k), day) for k in (costs, 0.0))


def main() -> None:
    look = next((n for n in ("second", "shuffle") if f"--{n}" in sys.argv), "choose")
    folder = WORK / f"neuro {look}"
    folder.mkdir(parents=True, exist_ok=True)
    for name in [n for n in sys.argv[1:] if not n.startswith("--")] or TRIES:
        period = SECOND if look == "second" else bar.CHOOSE
        if look == "shuffle":
            if name not in FIXED:
                continue
            found = luck(name, period)
        else:
            (net, gross), w = series(name), bar.window(period)
            a, held = bar.alone(net, period), np.abs(np.diff(steady(position(name), np.ones(len(position(name))))))
            found = {"try": name, "gross sharpe": round(bar.sharpe(gross[w]), 2), "sharpe": round(a["sharpe"], 2),
                     "return %": round(100 * a["return"], 1), "fall %": round(100 * a["fall"], 1),
                     "double": round(bar.sharpe(series(name, 2.0)[0][w]), 2),
                     "turns a year": round(held.sum() / 16.8), "with chandelier": round(float(np.corrcoef(net[w], bar.chandelier()[w])[0, 1]), 2)}
        (folder / f"{name}.json").write_text(json.dumps(found))
        print(json.dumps(found), flush=True)


if __name__ == "__main__":
    main()
