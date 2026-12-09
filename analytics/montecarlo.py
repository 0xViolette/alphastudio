"""Block-bootstrap Monte Carlo for path-dependent strategies.

The primary simulation resamples whole sessions of bar-level mark-to-market
account returns. Whole sessions preserve intraday stop sequences and keep each
session's overnight gap attached to its bars. Multi-day holds and expiry
rollovers are retained only within selected blocks; block joins do not replay
strategy state or sizing feedback. Max drawdown is measured on the full bar
path; return ratios use session-end equity, matching the analytics report.
"""

from __future__ import annotations

import math
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date

import numpy as np

from .metrics import geometric_growth, trade_returns

CHUNK_TARGET_BYTES = 96 * 1024 * 1024
MAX_CHUNK = 256
METRICS = (  # what path_metrics returns for every simulated path
    "terminal",
    "total_return",
    "cagr",
    "ann_return",
    "vol",
    "sharpe",
    "sortino",
    "calmar",
    "max_dd_pct",
    "max_dd_amount",
    "daily_max_dd_pct",
    "min_equity",
)


@dataclass(frozen=True, slots=True)
class MonteCarloConfig:
    paths: int = 10_000
    block: int = 10
    method: str = "circular"
    seed: int = 20261119
    rf: float = 0.0
    mar: float = 0.0
    sensitivity: bool = True
    sensitivity_paths: int = 2_000
    daily_paths: int = 10_000
    trade_paths: int = 10_000
    trade_block: int = 10
    stationary_paths: int = 2_000


@dataclass(slots=True)
class MonteCarloAnalysis:
    config: MonteCarloConfig
    initial: float
    ppy: float
    years: float
    n_sessions: int
    n_trades: int
    session_dates: list[date]
    base: dict
    performance_metrics: dict
    samples: dict[str, np.ndarray]
    fan: dict
    scatter: dict
    distributions: dict
    summaries: dict
    probabilities: list[dict]
    horizons: list[dict]
    bar_sensitivity: list[dict]
    daily_sensitivity: list[dict]
    trade: dict
    validation: dict
    timings: dict


# ---------------------------------------------------------------------------
# Session and block preparation


def session_bounds(bars) -> tuple[np.ndarray, np.ndarray, list[date]]:
    """Return first/last bar index for each session and the session dates."""
    starts: list[int] = []
    ends: list[int] = []
    days: list[date] = []
    for index, bar in enumerate(bars):
        day = bar.dt.date()
        if not days or day != days[-1]:
            days.append(day)
            starts.append(index)
            ends.append(index)
        else:
            ends[-1] = index
    return (
        np.asarray(starts, dtype=np.int64),
        np.asarray(ends, dtype=np.int64),
        days,
    )


def bar_return_series(equity: np.ndarray, initial: float) -> np.ndarray:
    values = np.asarray(equity, dtype=np.float64)
    returns = np.empty_like(values)
    returns[0] = values[0] / initial - 1.0
    returns[1:] = values[1:] / values[:-1] - 1.0
    return returns


def prepare_bar_blocks(
    returns: np.ndarray,
    starts: np.ndarray,
    ends: np.ndarray,
    block: int,
) -> tuple[np.ndarray, np.ndarray, int, int]:
    """Padded circular blocks of whole sessions.

    Returns ``(blocks, block_ends, block_sessions, max_len)`` where
    ``blocks[s]`` is the return stream for a block beginning at session ``s``
    and ``block_ends[s, j]`` is the last bar offset of the ``j``-th session.
    """
    n_sessions = len(starts)
    if n_sessions < 2:
        raise ValueError("Monte Carlo needs at least two sessions")
    block_sessions = max(1, min(int(block), n_sessions))
    n_blocks = math.ceil(n_sessions / block_sessions)

    lengths = ends - starts + 1
    doubled = np.tile(lengths, 2)
    cumulative = np.concatenate(([0], np.cumsum(doubled)))
    block_lengths = (
        cumulative[block_sessions : block_sessions + n_sessions] - cumulative[:n_sessions]
    )
    max_len = int(block_lengths.max())

    blocks = np.zeros((n_sessions, max_len), dtype=np.float64)
    block_ends = np.zeros((n_sessions, block_sessions), dtype=np.int32)
    for start_session in range(n_sessions):
        offset = 0
        for j in range(block_sessions):
            session = (start_session + j) % n_sessions
            piece = returns[starts[session] : ends[session] + 1]
            blocks[start_session, offset : offset + len(piece)] = piece
            offset += len(piece)
            block_ends[start_session, j] = offset - 1
    return blocks, block_ends, block_sessions, n_blocks


def _session_offsets(
    starts_index: np.ndarray,
    block_ends: np.ndarray,
    *,
    block_sessions: int,
    n_sessions: int,
    max_len: int,
) -> np.ndarray:
    count, n_blocks = starts_index.shape
    ends = block_ends[starts_index]
    offsets = np.empty((count, n_sessions), dtype=np.int64)
    for j in range(n_blocks):
        low = j * block_sessions
        high = min(low + block_sessions, n_sessions)
        if low >= n_sessions:
            break
        offsets[:, low:high] = j * max_len + ends[:, j, : high - low]
    return offsets


# ---------------------------------------------------------------------------
# Metrics


def path_metrics(
    daily: np.ndarray,
    *,
    initial: float,
    ppy: float,
    years: float,
    rf: float = 0.0,
    mar: float = 0.0,
    max_dd_pct: np.ndarray | None = None,
    max_dd_amount: np.ndarray | None = None,
    min_equity: np.ndarray | None = None,
) -> dict[str, np.ndarray]:
    """Vectorized session-return metrics matching ``metrics.analyze``."""
    daily = np.asarray(daily, dtype=np.float64)
    if daily.ndim == 1:
        daily = daily[None, :]
    terminal = daily[:, -1]
    growth = terminal / initial
    cagr = np.power(growth, 1.0 / years) - 1.0

    returns = np.empty_like(daily)
    returns[:, 0] = daily[:, 0] / initial - 1.0
    returns[:, 1:] = daily[:, 1:] / daily[:, :-1] - 1.0
    mean = returns.mean(axis=1)
    stdev = returns.std(axis=1, ddof=1)
    vol = stdev * math.sqrt(ppy)

    rf_period, mar_period = rf / ppy, mar / ppy
    with np.errstate(divide="ignore", invalid="ignore"):
        sharpe = np.where(stdev > 0, (mean - rf_period) / stdev * math.sqrt(ppy), np.nan)
    downside = np.sqrt(np.mean(np.minimum(returns - mar_period, 0.0) ** 2, axis=1))
    with np.errstate(divide="ignore", invalid="ignore"):
        sortino = np.where(
            downside > 0, (mean - mar_period) / downside * math.sqrt(ppy), np.nan
        )

    peaks = np.maximum(np.maximum.accumulate(daily, axis=1), initial)
    drawdown_pct = daily / peaks - 1.0
    daily_max_dd = drawdown_pct.min(axis=1)
    if max_dd_pct is None or max_dd_amount is None:
        worst = np.argmin(drawdown_pct, axis=1)
        rows = np.arange(daily.shape[0])
        max_dd_pct = drawdown_pct[rows, worst]
        max_dd_amount = (daily - peaks)[rows, worst]
    else:
        max_dd_pct = np.asarray(max_dd_pct, dtype=np.float64)
        max_dd_amount = np.asarray(max_dd_amount, dtype=np.float64)

    with np.errstate(divide="ignore", invalid="ignore"):
        calmar = np.where(max_dd_pct < 0, cagr / np.abs(max_dd_pct), np.nan)
    if min_equity is None:
        min_equity = daily.min(axis=1)

    return {
        "terminal": terminal,
        "total_return": terminal / initial - 1.0,
        "cagr": cagr,
        "ann_return": mean * ppy,
        "vol": vol,
        "sharpe": sharpe,
        "sortino": sortino,
        "calmar": calmar,
        "max_dd_pct": max_dd_pct,
        "max_dd_amount": max_dd_amount,
        "daily_max_dd_pct": daily_max_dd,
        "min_equity": np.asarray(min_equity, dtype=np.float64),
    }


def longest_underwater(daily: np.ndarray) -> np.ndarray:
    """Longest run of sessions below a prior session-end high."""
    values = np.asarray(daily, dtype=np.float64)
    if values.ndim == 1:
        values = values[None, :]
    paths, n_sessions = values.shape
    peak = values[:, 0].copy()
    run = np.zeros(paths, dtype=np.int32)
    best = np.zeros(paths, dtype=np.int32)
    for index in range(1, n_sessions):
        price = values[:, index]
        np.maximum(peak, price, out=peak)
        under = price < peak
        run = np.where(under, run + 1, 0)
        np.maximum(best, run, out=best)
    return best.astype(np.float64)


# ---------------------------------------------------------------------------
# Bar-level circular bootstrap


def simulate_bar_paths(
    returns: np.ndarray,
    starts: np.ndarray,
    ends: np.ndarray,
    *,
    config: MonteCarloConfig,
    initial: float,
    ppy: float,
    years: float,
    paths: int | None = None,
    seed: int | None = None,
    keep_paths: bool = True,
) -> tuple[dict[str, np.ndarray], np.ndarray | None, np.ndarray | None]:
    paths = config.paths if paths is None else int(paths)
    seed = config.seed if seed is None else int(seed)
    blocks, block_ends, block_sessions, n_blocks = prepare_bar_blocks(
        returns, starts, ends, config.block
    )
    n_possible, max_len = blocks.shape
    n_sessions = len(starts)
    total_len = n_blocks * max_len
    per_path_bytes = total_len * 8 * 4
    chunk = max(1, min(MAX_CHUNK, CHUNK_TARGET_BYTES // max(per_path_bytes, 1)))

    samples = {key: np.empty(paths, dtype=np.float64) for key in METRICS}
    daily_out = np.empty((paths, n_sessions), dtype=np.float32) if keep_paths else None
    underwater_out = (
        np.empty((paths, n_sessions), dtype=np.float32) if keep_paths else None
    )

    rng = np.random.default_rng(seed)
    session_axis = np.arange(total_len, dtype=np.int64)

    for start in range(0, paths, chunk):
        count = min(chunk, paths - start)
        starts_index = rng.integers(0, n_possible, size=(count, n_blocks), dtype=np.int64)
        stack = blocks[starts_index]
        stream = stack.reshape(count, -1)
        offsets = _session_offsets(
            starts_index,
            block_ends,
            block_sessions=block_sessions,
            n_sessions=n_sessions,
            max_len=max_len,
        )
        last = offsets[:, -1]
        stream *= (session_axis[None, :] <= last[:, None])

        equity = np.cumprod(1.0 + stream, axis=1)
        equity *= initial
        daily = np.take_along_axis(equity, offsets, axis=1)
        min_equity = equity.min(axis=1)

        peaks = np.maximum.accumulate(equity, axis=1)
        np.maximum(peaks, initial, out=peaks)
        amounts = equity - peaks
        equity /= peaks
        equity -= 1.0
        worst = np.argmin(equity, axis=1)
        rows = np.arange(count)
        max_dd_pct = equity[rows, worst]
        max_dd_amount = amounts[rows, worst]
        del amounts
        underwater = np.take_along_axis(equity, offsets, axis=1)

        metrics = path_metrics(
            daily,
            initial=initial,
            ppy=ppy,
            years=years,
            rf=config.rf,
            mar=config.mar,
            max_dd_pct=max_dd_pct,
            max_dd_amount=max_dd_amount,
            min_equity=min_equity,
        )
        for key in METRICS:
            samples[key][start : start + count] = metrics[key]
        if keep_paths:
            daily_out[start : start + count] = daily.astype(np.float32)
            underwater_out[start : start + count] = underwater.astype(np.float32)

    samples["longest_underwater"] = (
        longest_underwater(daily_out) if keep_paths else np.full(paths, np.nan)
    )
    return samples, daily_out, underwater_out


# ---------------------------------------------------------------------------
# Daily and trade-level bootstraps


def _fixed_blocks(returns: np.ndarray, block: int) -> tuple[np.ndarray, int]:
    """Every circular block of `block` consecutive returns, and blocks per path."""
    values = np.asarray(returns, dtype=np.float64)
    n = len(values)
    block = max(1, min(int(block), n))
    matrix = np.empty((n, block), dtype=np.float64)
    index = np.arange(n)
    for j in range(block):
        matrix[:, j] = values[(index + j) % n]
    return matrix, math.ceil(n / block)


def simulate_daily_paths(
    returns: np.ndarray,
    *,
    block: int,
    paths: int,
    seed: int,
    initial: float,
    ppy: float,
    years: float,
    rf: float = 0.0,
    mar: float = 0.0,
    include_longest: bool = False,
) -> dict[str, np.ndarray]:
    values = np.asarray(returns, dtype=np.float64)
    n = len(values)
    matrix, n_blocks = _fixed_blocks(values, block)
    rng = np.random.default_rng(seed)
    samples = {key: np.empty(paths, dtype=np.float64) for key in METRICS}
    samples["longest_underwater"] = np.full(
        paths, np.nan if not include_longest else 0.0, dtype=np.float64
    )
    chunk = 1024
    for start in range(0, paths, chunk):
        count = min(chunk, paths - start)
        starts_index = rng.integers(0, n, size=(count, n_blocks), dtype=np.int64)
        stream = matrix[starts_index].reshape(count, -1)[:, :n]
        equity = initial * np.cumprod(1.0 + stream, axis=1)
        metrics = path_metrics(
            equity, initial=initial, ppy=ppy, years=years, rf=rf, mar=mar
        )
        for key in METRICS:
            samples[key][start : start + count] = metrics[key]
        if include_longest:
            samples["longest_underwater"][start : start + count] = longest_underwater(
                equity
            )
    return samples


def simulate_stationary_daily(
    returns: np.ndarray,
    *,
    mean_block: int,
    paths: int,
    seed: int,
    initial: float,
    ppy: float,
    years: float,
    rf: float = 0.0,
    mar: float = 0.0,
) -> dict[str, np.ndarray]:
    """Stationary bootstrap with geometric block lengths, vectorized by chunk."""
    values = np.asarray(returns, dtype=np.float64)
    n = len(values)
    probability = 1.0 / max(1, mean_block)
    rng = np.random.default_rng(seed)
    samples = {key: np.empty(paths, dtype=np.float64) for key in METRICS}
    samples["longest_underwater"] = np.empty(paths, dtype=np.float64)

    expected = max(1, n * probability)
    spread = math.sqrt(max(expected * (1.0 - probability), 1.0))
    max_blocks = int(expected + 12.0 * spread + 64)
    chunk = 256
    for start in range(0, paths, chunk):
        count = min(chunk, paths - start)
        # Regenerate in the astronomically unlikely event that 12 standard
        # deviations of block count is insufficient to reach the horizon.
        while True:
            lengths = rng.geometric(probability, size=(count, max_blocks))
            starts_index = rng.integers(0, n, size=(count, max_blocks), dtype=np.int64)
            cumulative = np.cumsum(lengths, axis=1)
            if cumulative[:, -1].min() >= n:
                break
            max_blocks *= 2
        index_matrix = np.empty((count, n), dtype=np.int64)
        for row in range(count):
            cumulative_row = cumulative[row]
            active = int(np.searchsorted(cumulative_row, n, side="left")) + 1
            lengths_row = lengths[row, :active]
            starts_row = starts_index[row, :active]
            offsets = np.cumsum(lengths_row) - lengths_row
            total = int(lengths_row.sum())
            index_matrix[row] = (
                np.repeat(starts_row, lengths_row)
                + np.arange(total)
                - np.repeat(offsets, lengths_row)
            )[:n] % n
        stream = values[index_matrix]
        equity = initial * np.cumprod(1.0 + stream, axis=1)
        metrics = path_metrics(
            equity, initial=initial, ppy=ppy, years=years, rf=rf, mar=mar
        )
        for key in METRICS:
            samples[key][start : start + count] = metrics[key]
        samples["longest_underwater"][start : start + count] = longest_underwater(equity)
    return samples


def simulate_trade_paths(
    trade_returns: np.ndarray,
    *,
    block: int,
    paths: int,
    seed: int,
    initial: float,
    years: float,
) -> dict[str, np.ndarray]:
    values = np.asarray(trade_returns, dtype=np.float64)
    n = len(values)
    if n < 2:
        raise ValueError("trade bootstrap needs at least two closed trades")
    matrix, n_blocks = _fixed_blocks(values, block)
    rng = np.random.default_rng(seed)
    terminal = np.empty(paths, dtype=np.float64)
    max_dd_pct = np.empty(paths, dtype=np.float64)
    max_dd_amount = np.empty(paths, dtype=np.float64)
    longest = np.empty(paths, dtype=np.float64)
    chunk = 1024
    for start in range(0, paths, chunk):
        count = min(chunk, paths - start)
        starts_index = rng.integers(0, n, size=(count, n_blocks), dtype=np.int64)
        stream = matrix[starts_index].reshape(count, -1)[:, :n]
        equity = initial * np.cumprod(1.0 + stream, axis=1)
        peaks = np.maximum.accumulate(equity, axis=1)
        np.maximum(peaks, initial, out=peaks)
        terminal[start : start + count] = equity[:, -1]
        longest[start : start + count] = longest_underwater(equity)
        amounts = equity - peaks
        equity /= peaks
        equity -= 1.0
        worst = np.argmin(equity, axis=1)
        rows = np.arange(count)
        max_dd_pct[start : start + count] = equity[rows, worst]
        max_dd_amount[start : start + count] = amounts[rows, worst]
    return {
        "terminal": terminal,
        "total_return": terminal / initial - 1.0,
        "cagr": np.power(terminal / initial, 1.0 / years) - 1.0,
        "growth": np.power(terminal / initial, 1.0 / n) - 1.0,
        "max_dd_pct": max_dd_pct,
        "max_dd_amount": max_dd_amount,
        "longest_underwater": longest,
    }


# ---------------------------------------------------------------------------
# Summaries


def summarize(values) -> dict[str, float]:
    array = np.asarray(values, dtype=np.float64)
    array = array[np.isfinite(array)]
    if not array.size:
        return {key: float("nan") for key in (
            "n", "mean", "std", "skew", "excess_kurtosis",
            "p1", "p5", "p25", "p50", "p75", "p95", "p99",
            "cvar95", "min", "max",
        )}
    mean = float(array.mean())
    centered = array - mean
    m2 = float(np.mean(centered**2))
    m3 = float(np.mean(centered**3))
    m4 = float(np.mean(centered**4))
    quantiles = np.percentile(array, [1, 5, 25, 50, 75, 95, 99])
    tail = array[array <= quantiles[1]]
    return {
        "n": int(array.size),
        "mean": mean,
        "std": float(array.std(ddof=1)) if array.size > 1 else 0.0,
        "skew": m3 / m2**1.5 if m2 else 0.0,
        "excess_kurtosis": m4 / m2**2 - 3.0 if m2 else 0.0,
        "p1": float(quantiles[0]),
        "p5": float(quantiles[1]),
        "p25": float(quantiles[2]),
        "p50": float(quantiles[3]),
        "p75": float(quantiles[4]),
        "p95": float(quantiles[5]),
        "p99": float(quantiles[6]),
        "cvar95": float(tail.mean()) if tail.size else float(quantiles[1]),
        "min": float(array.min()),
        "max": float(array.max()),
    }


def percentile_rank(values, actual: float) -> float:
    array = np.asarray(values, dtype=np.float64)
    array = array[np.isfinite(array)]
    if not array.size or not math.isfinite(actual):
        return float("nan")
    return float((array <= actual).mean())


def _probability(mask, valid=None) -> dict[str, float]:
    array = np.asarray(mask, dtype=bool)
    valid = np.ones(array.shape, dtype=bool) if valid is None else np.asarray(valid, dtype=bool)
    n = int(valid.sum())
    probability = float(array[valid].mean()) if n else float("nan")
    return {
        "p": probability,
        "se": math.sqrt(probability * (1.0 - probability) / n) if n else float("nan"),
        "n": n,
    }


def histogram(values, bins: int = 64) -> dict[str, list[float]]:
    array = np.asarray(values, dtype=np.float64)
    array = array[np.isfinite(array)]
    if not array.size:
        return {"edges": [], "centers": [], "pmf": [], "kde": []}
    low, high = np.percentile(array, [0.5, 99.5])
    if not math.isfinite(low) or high <= low:
        low, high = float(array.min()), float(array.max())
    if high <= low:
        high = low + 1e-9
    counts, edges = np.histogram(array, bins=bins, range=(low, high))
    total = max(int(counts.sum()), 1)
    pmf = counts / total
    centers = (edges[:-1] + edges[1:]) / 2.0

    stdev = float(array.std(ddof=1)) if array.size > 1 else 0.0
    bandwidth = 1.06 * stdev * array.size ** (-1.0 / 5.0) if stdev > 0 else 0.0
    if bandwidth <= 0:
        kde = np.zeros_like(centers)
    else:
        grid = np.linspace(edges[0], edges[-1], max(160, bins * 3))
        scaled = (grid[:, None] - array[None, :]) / bandwidth
        density = np.exp(-0.5 * scaled**2).sum(axis=1)
        density /= array.size * bandwidth * math.sqrt(2.0 * math.pi)
        width = (edges[-1] - edges[0]) / bins
        kde = np.interp(centers, grid, density * width)
    return {
        "edges": edges.tolist(),
        "centers": centers.tolist(),
        "pmf": pmf.tolist(),
        "kde": kde.tolist(),
    }


def _sample_indices(n: int, count: int, seed: int) -> np.ndarray:
    if n <= count:
        return np.arange(n)
    rng = np.random.default_rng(seed)
    return np.sort(rng.choice(n, size=count, replace=False))


def _horizon_rows(
    daily: np.ndarray,
    underwater: np.ndarray,
    *,
    initial: float,
    horizon: int,
    label: str,
    base_return: float,
    base_dd: float,
) -> dict:
    if daily.shape[1] < horizon:
        return {
            "label": label,
            "available": False,
        }
    returns = (daily[:, horizon - 1] / initial - 1.0) * 100.0
    drawdowns = underwater[:, :horizon].min(axis=1) * 100.0
    summary = summarize(returns)
    dd_summary = summarize(drawdowns)
    return {
        "label": label,
        "available": True,
        "horizon": horizon,
        "p_profit": float((returns > 0).mean()),
        "return": summary,
        "drawdown": dd_summary,
        "base_return": base_return,
        "base_drawdown": base_dd,
    }


def _combined(name: str, sample: dict, base_value: float) -> dict:
    summary = summarize(sample)
    summary["actual"] = float(base_value)
    summary["rank"] = percentile_rank(sample, base_value)
    summary["name"] = name
    return summary


# ---------------------------------------------------------------------------
# Orchestration

RATE_METRICS = ("total_return", "cagr", "vol", "max_dd_pct")  # reported in percent
RATIO_METRICS = ("sharpe", "sortino", "calmar")
BLOCK_SIZES = (1, 5, 10, 21, 42)
FAN_PERCENTILES = (5, 25, 50, 75, 95)
FAN_PATHS = 5000  # simulated paths the percentile bands are drawn from
FAN_SAMPLE_PATHS = 16  # individual paths drawn over the bands
FAN_POINTS = 420  # most points a sample path keeps, so plots stay light
SCATTER_POINTS = 1500  # CAGR/drawdown pairs drawn in the scatter plot
# Each stage seeds its own generator at the run's seed plus an offset, so no two
# stages share random numbers and any one stage can be re-run alone.
SEED_FAN, SEED_SCATTER = 11, 23
SEED_BAR_BLOCKS, SEED_DAILY_BLOCKS, SEED_STATIONARY, SEED_TRADES = 100, 200, 400, 500


@contextmanager
def _timed(timings: dict[str, float], stage: str):
    started = time.perf_counter()
    yield
    timings[stage] = time.perf_counter() - started


def _scale(key: str) -> float:
    return 100.0 if key in RATE_METRICS else 1.0


def _bands(paths: np.ndarray, history: np.ndarray, scale: float = 1.0) -> dict:
    """Percentile bands across simulated paths, next to the actual history."""
    bands = {f"p{q}": (np.percentile(paths, q, axis=0) * scale).tolist() for q in FAN_PERCENTILES}
    bands["history"] = (history * scale).tolist()
    return bands


def _fan(daily, underwater, base_daily, base_underwater, session_dates, seed) -> dict:
    """Equity and underwater bands, plus a few sample paths thinned for plotting."""
    n_sessions = len(session_dates)
    dates = [day.isoformat() for day in session_dates]
    stride = max(1, n_sessions // FAN_POINTS)
    keeps_last = (n_sessions - 1) % stride == 0
    samples = []
    for index in _sample_indices(len(daily), FAN_SAMPLE_PATHS, seed + SEED_FAN):
        series = daily[index][::stride]
        samples.append((series if keeps_last else np.append(series, daily[index, -1])).tolist())
    return {
        "dates": dates,
        "equity": _bands(daily[:FAN_PATHS], base_daily),
        "underwater": _bands(underwater[:FAN_PATHS], base_underwater, 100.0),
        "sample_dates": dates[::stride] + ([] if keeps_last else [dates[-1]]),
        "samples": samples,
    }


def _scatter(samples, base, seed) -> dict:
    indices = _sample_indices(len(samples["cagr"]), SCATTER_POINTS, seed + SEED_SCATTER)
    return {
        "cagr": (samples["cagr"][indices] * 100.0).tolist(),
        "drawdown": (samples["max_dd_pct"][indices] * 100.0).tolist(),
        "actual": [float(base["cagr"][0] * 100.0), float(base["max_dd_pct"][0] * 100.0)],
    }


def _distributions(samples, base) -> dict:
    distributions = {}
    for key in RATE_METRICS + RATIO_METRICS:
        scaled = samples[key] * _scale(key)
        actual = float(base[key][0] * _scale(key))
        entry = histogram(scaled)
        entry["actual"] = actual
        entry["summary"] = summarize(scaled)
        entry["summary"]["actual"] = actual
        entry["summary"]["rank"] = percentile_rank(scaled, actual)
        entry["name"] = key
        distributions[key] = entry
    return distributions


def _summaries(samples, base, base_daily) -> dict:
    summaries = {
        key: _combined(key, samples[key] * _scale(key), float(base[key][0] * _scale(key)))
        for key in RATE_METRICS + RATIO_METRICS
    }
    for key in ("terminal", "max_dd_amount"):
        summaries[key] = _combined(key, samples[key], float(base[key][0]))
    summaries["longest_underwater"] = _combined(
        "longest_underwater",
        samples["longest_underwater"],
        float(longest_underwater(base_daily[None, :])[0]),
    )
    return summaries


def _probabilities(samples, initial) -> list[dict]:
    total, cagr, sharpe = samples["total_return"], samples["cagr"], samples["sharpe"]
    max_dd, lowest = samples["max_dd_pct"], samples["min_equity"]
    drawdown_levels = ((10, "warn"), (15, "warn"), (20, "warn"), (25, "negative"),
                       (30, "negative"), (40, "negative"), (50, "negative"))
    definitions = [
        ("Total return > 0", total, total > 0, "positive"),
        ("Total return < 0", total, total < 0, "negative"),
        ("CAGR < 0", cagr, cagr < 0, "negative"),
        ("Sharpe < 0", sharpe, sharpe < 0, "negative"),
        *[(f"Max drawdown > {level}%", max_dd, max_dd < -level / 100, tone)
          for level, tone in drawdown_levels],
        *[(f"Equity below {level}% of initial", lowest, lowest <= level / 100 * initial, "negative")
          for level in (50, 25, 10)],
    ]
    rows = []
    for label, values, mask, tone in definitions:
        rows.append({**_probability(mask, np.isfinite(values)), "label": label, "tone": tone})
    return rows


def _horizons(daily, underwater, base, base_daily, base_underwater, initial, ppy) -> list[dict]:
    n_sessions = daily.shape[1]
    rows = []
    for label, horizon in (
        ("1 year", max(1, round(ppy))),
        ("3 years", max(1, round(3 * ppy))),
        ("Full sample", n_sessions),
    ):
        if horizon > n_sessions:
            rows.append({"label": label, "available": False})
            continue
        if horizon == n_sessions:
            base_return = float(base["total_return"][0])
            base_dd = float(base["max_dd_pct"][0])
        else:
            base_return = float(base_daily[horizon - 1] / initial - 1.0)
            base_dd = float(base_underwater[:horizon].min())
        rows.append(
            _horizon_rows(
                daily,
                underwater,
                initial=initial,
                horizon=horizon,
                label=label,
                base_return=base_return,
                base_dd=base_dd,
            )
        )
    return rows


def _cagr_drawdown(samples) -> dict:
    return {
        "cagr": summarize(samples["cagr"] * 100.0),
        "drawdown": summarize(samples["max_dd_pct"] * 100.0),
    }


def _sensitivity(samples, performance, returns, starts, ends, config, initial, ppy, years):
    """The primary result's block length checked against other block lengths and
    bootstraps: (bar-level rows, daily-level rows)."""
    if not config.sensitivity:
        return [], []
    primary = {
        "label": f"{config.block} (primary)",
        "block": config.block,
        "primary": True,
        "paths": config.paths,
        **_cagr_drawdown(samples),
        "vol": summarize(samples["vol"] * 100.0),
    }
    bar_rows = [primary]
    for block in sorted(set(BLOCK_SIZES) - {config.block}):
        variant, _, _ = simulate_bar_paths(
            returns,
            starts,
            ends,
            config=config,
            initial=initial,
            ppy=ppy,
            years=years,
            paths=config.sensitivity_paths,
            seed=config.seed + SEED_BAR_BLOCKS + block,
            keep_paths=False,
        )
        bar_rows.append({
            "label": str(block),
            "block": block,
            "primary": False,
            "paths": config.sensitivity_paths,
            **_cagr_drawdown(variant),
            "vol": summarize(variant["vol"] * 100.0),
        })
    bar_rows.sort(key=lambda row: row["block"])

    daily_args = dict(initial=initial, ppy=ppy, years=years, rf=config.rf, mar=config.mar)
    daily_rows = []
    for block in BLOCK_SIZES:
        variant = simulate_daily_paths(
            performance.returns,
            block=block,
            paths=config.daily_paths,
            seed=config.seed + SEED_DAILY_BLOCKS + block,
            **daily_args,
        )
        daily_rows.append({
            "label": str(block),
            "block": block,
            "method": "circular",
            "paths": config.daily_paths,
            **_cagr_drawdown(variant),
        })
    if config.stationary_paths:
        variant = simulate_stationary_daily(
            performance.returns,
            mean_block=config.block,
            paths=config.stationary_paths,
            seed=config.seed + SEED_STATIONARY,
            **daily_args,
        )
        daily_rows.append({
            "label": "stationary",
            "block": config.block,
            "method": "stationary",
            "paths": config.stationary_paths,
            **_cagr_drawdown(variant),
        })
    return bar_rows, daily_rows


def _trade_analysis(trades, equity, config, initial, years) -> dict:
    """Bootstrap of closed-trade returns, next to the trades as they happened."""
    fractions = trade_returns(trades, equity, initial)
    returns = np.asarray(fractions, dtype=np.float64)
    available = len(trades) >= 2
    analysis = {
        "available": available,
        "n": len(trades),
        "block": config.trade_block,
        "paths": config.trade_paths if available else 0,
        "total_return": summarize([]),
        "growth": summarize([]),
        "max_dd_pct": summarize([]),
        "p_profit": float("nan"),
        "actual_total_return": float("nan"),
        "actual_max_dd": float("nan"),
        "actual_growth": float("nan"),
        "win_rate": float((returns > 0).mean()) if trades else 0.0,
        "mean": float(returns.mean()) if trades else float("nan"),
        "std": float(returns.std(ddof=1)) if len(trades) > 1 else 0.0,
        "top5_share": _top5_share(trades),
    }
    if trades:
        actual = initial * np.cumprod(1.0 + returns)
        peaks = np.maximum(np.maximum.accumulate(actual), initial)
        analysis["actual_total_return"] = float(actual[-1] / initial - 1.0) * 100.0
        analysis["actual_max_dd"] = float((actual / peaks - 1.0).min()) * 100.0
        analysis["actual_growth"] = geometric_growth(fractions) * 100.0
    if available:
        simulated = simulate_trade_paths(
            returns,
            block=config.trade_block,
            paths=config.trade_paths,
            seed=config.seed + SEED_TRADES,
            initial=initial,
            years=years,
        )
        analysis.update({
            "total_return": summarize(simulated["total_return"] * 100.0),
            "growth": summarize(simulated["growth"] * 100.0),
            "max_dd_pct": summarize(simulated["max_dd_pct"] * 100.0),
            "p_profit": float((simulated["total_return"] > 0).mean()),
        })
    return analysis


def _top5_share(trades) -> float:
    pnls = np.asarray([trade.pnl for trade in trades], dtype=np.float64)
    winners = pnls[pnls > 0]
    gross_win = winners.sum()
    if gross_win <= 0:
        return 0.0
    return float(np.sort(winners)[-5:].sum() / gross_win)


# metrics.analyze names for the figures path_metrics must reproduce
VALIDATED = {
    "cagr": "cagr",
    "vol": "ann_vol",
    "sharpe": "sharpe",
    "sortino": "sortino",
    "calmar": "calmar",
    "max_dd_pct": "maxdd_pct",
    "max_dd_amount": "maxdd",
    "total_return": "total",
}


def run_montecarlo(
    result,
    *,
    config: MonteCarloConfig,
    timings: dict[str, float] | None = None,
) -> MonteCarloAnalysis:
    """Run every Monte Carlo stage from one completed backtest."""
    timings = {} if timings is None else dict(timings)
    performance = result.performance
    metrics = performance.metrics
    initial = float(metrics["initial"])
    ppy = float(metrics["ppy"])
    years = float(metrics["years"])
    equity = np.asarray(result.account.equity, dtype=np.float64)
    starts, ends, session_dates = session_bounds(result.bars)
    n_sessions = len(starts)
    if len(performance.day_equity) != n_sessions:
        raise ValueError("bar sessions and daily equity are not aligned")
    base_daily = np.asarray(performance.day_equity, dtype=np.float64)
    returns = bar_return_series(equity, initial)
    bar_peaks = np.maximum(np.maximum.accumulate(equity), initial)
    bar_drawdown = equity / bar_peaks - 1.0
    worst_bar = int(np.argmin(bar_drawdown))

    base = path_metrics(
        base_daily[None, :],
        initial=initial,
        ppy=ppy,
        years=years,
        rf=config.rf,
        mar=config.mar,
        max_dd_pct=np.asarray([bar_drawdown[worst_bar]]),
        max_dd_amount=np.asarray([(equity - bar_peaks)[worst_bar]]),
        min_equity=np.asarray([equity.min()]),
    )
    validation = {key: float(base[key][0] - metrics[name]) for key, name in VALIDATED.items()}

    with _timed(timings, "primary"):
        samples, daily, underwater = simulate_bar_paths(
            returns, starts, ends, config=config, initial=initial, ppy=ppy, years=years
        )

    base_peaks = np.maximum(np.maximum.accumulate(base_daily), initial)
    base_underwater = base_daily / base_peaks - 1.0
    with _timed(timings, "fan"):
        fan = _fan(daily, underwater, base_daily, base_underwater, session_dates, config.seed)

    with _timed(timings, "distributions"):
        scatter = _scatter(samples, base, config.seed)
        distributions = _distributions(samples, base)
        summaries = _summaries(samples, base, base_daily)

    with _timed(timings, "sensitivity"):
        bar_sensitivity, daily_sensitivity = _sensitivity(
            samples, performance, returns, starts, ends, config, initial, ppy, years
        )

    trades = result.account.trades
    with _timed(timings, "trades"):
        trade = _trade_analysis(trades, equity, config, initial, years)

    return MonteCarloAnalysis(
        config=config,
        initial=initial,
        ppy=ppy,
        years=years,
        n_sessions=n_sessions,
        n_trades=len(trades),
        session_dates=session_dates,
        base=base,
        performance_metrics=metrics,
        samples=samples,
        fan=fan,
        scatter=scatter,
        distributions=distributions,
        summaries=summaries,
        probabilities=_probabilities(samples, initial),
        horizons=_horizons(daily, underwater, base, base_daily, base_underwater, initial, ppy),
        bar_sensitivity=bar_sensitivity,
        daily_sensitivity=daily_sensitivity,
        trade=trade,
        validation=validation,
        timings=timings,
    )


__all__ = [
    "MonteCarloAnalysis",
    "MonteCarloConfig",
    "bar_return_series",
    "histogram",
    "longest_underwater",
    "path_metrics",
    "prepare_bar_blocks",
    "run_montecarlo",
    "session_bounds",
    "simulate_bar_paths",
    "simulate_daily_paths",
    "simulate_stationary_daily",
    "simulate_trade_paths",
    "summarize",
]
