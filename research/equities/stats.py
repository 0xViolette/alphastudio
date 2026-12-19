"""What a series of returns amounts to, and how sure one can be of it. Series are aligned arrays of simple returns."""

from __future__ import annotations

import numpy as np

from analytics.metrics import expected_max_sharpe, probabilistic_sharpe

YEAR = 252


def sharpe(excess: np.ndarray) -> float:
    return float(excess.mean() / excess.std() * np.sqrt(YEAR))


def drawdown(returns: np.ndarray) -> np.ndarray:
    growth = np.concatenate([[1.0], np.cumprod(1 + returns)])
    return (growth / np.maximum.accumulate(growth) - 1)[1:]


def performance(returns: np.ndarray, cash: np.ndarray, days: np.ndarray) -> dict[str, float]:
    """Sharpe and Sortino are above cash: a share portfolio ties up its money, unlike a futures strategy."""
    excess, by_month = returns - cash, periods(returns, days, "M")[1]
    cagr = float(np.prod(1 + returns) ** (YEAR / len(returns)) - 1)
    worst = float(drawdown(returns).min())
    return {"cagr": cagr, "volatility": float(returns.std() * np.sqrt(YEAR)), "sharpe": sharpe(excess),
            "sortino": float(excess.mean() * np.sqrt(YEAR) / np.sqrt((np.minimum(excess, 0) ** 2).mean())),
            "drawdown": worst, "calmar": cagr / -worst if worst else np.nan,
            "months_won": float((by_month > 0).mean()), "worst_month": float(by_month.min())}


def against(returns: np.ndarray, other: np.ndarray, cash: np.ndarray) -> dict[str, float]:
    """Against another investment: yearly return above it, how steady that is, and beta to it."""
    known = np.isfinite(other)
    r, o, c = returns[known], other[known], cash[known]
    ahead, growth = r - o, lambda x: np.prod(1 + x) ** (YEAR / len(x)) - 1
    return {"ahead": float(growth(r) - growth(o)), "information_ratio": sharpe(ahead),
            "beta": float(np.cov(r - c, o - c)[0, 1] / np.var(o - c, ddof=1)),
            "correlation": float(np.corrcoef(r, o)[0, 1])}


def periods(returns: np.ndarray, days: np.ndarray, unit: str) -> tuple[np.ndarray, np.ndarray]:
    """The months ("M") or years ("Y") of [days] and the compound return in each."""
    each, start = np.unique(days.astype(f"datetime64[{unit}]"), return_index=True)
    return each, np.expm1(np.add.reduceat(np.log1p(np.maximum(returns, -0.999999)), start))


def regression(y: np.ndarray, x: np.ndarray | None = None, lags: int = 3) -> tuple[np.ndarray, np.ndarray]:
    """Coefficients of y on a constant and the columns of [x], and their t-statistics, which allow for
    autocorrelation over [lags] periods (Newey-West)."""
    ones = np.ones((len(y), 1))
    x = ones if x is None else np.hstack([ones, x.reshape(len(y), -1)])
    inverse = np.linalg.inv(x.T @ x)
    coefficients = inverse @ x.T @ y
    scores = x * (y - x @ coefficients)[:, None]
    middle = scores.T @ scores
    for lag in range(1, lags + 1):
        cross = scores[lag:].T @ scores[:-lag]
        middle += (1 - lag / (lags + 1)) * (cross + cross.T)
    return coefficients, coefficients / np.sqrt(np.diag(inverse @ middle @ inverse))


def resampled(returns: np.ndarray, times: int = 2000, block: int = 63, seed: int = 0) -> np.ndarray:
    """[times] histories of the same length made of random blocks of about [block] days (stationary bootstrap);
    the columns of [returns] stay together."""
    rng, n = np.random.default_rng(seed), len(returns)
    fresh = rng.random((times, n)) < 1 / block
    fresh[:, 0] = True
    start = np.where(fresh, rng.integers(0, n, (times, n)), 0)
    since = np.arange(n) - np.maximum.accumulate(np.where(fresh, np.arange(n), 0), axis=1)
    at = np.take_along_axis(start, np.arange(n) - since, axis=1) + since
    return returns[at % n]


def chance_of_skill(excess: np.ndarray, trials: int) -> float:
    """Probability that the true Sharpe is above the best that [trials] independent and worthless series of the same
    length would show by luck (deflated Sharpe ratio)."""
    z = (excess - excess.mean()) / excess.std()
    luck = expected_max_sharpe(trials, YEAR / len(excess)) / np.sqrt(YEAR)
    return float(probabilistic_sharpe(len(excess), excess.mean() / excess.std(), (z ** 3).mean(), (z ** 4).mean(), luck))


def market_states(nifty: np.ndarray, days: np.ndarray) -> dict[str, np.ndarray]:
    """Quarters by what the NIFTY 50 did in them: true for the quarters of each kind."""
    quarter = days.astype("datetime64[M]").astype(int) // 3
    _, start = np.unique(quarter, return_index=True)
    move = np.expm1(np.add.reduceat(np.log1p(nifty), start))
    count = np.diff(np.append(start, len(nifty)))
    swing = np.sqrt(np.add.reduceat(nifty ** 2, start) / count * YEAR)
    return {"up over 5%": move > 0.05, "within 5%": np.abs(move) <= 0.05, "down over 5%": move < -0.05,
            "most volatile quarter of them": swing >= np.quantile(swing, 0.75)}


def by_quarter(returns: np.ndarray, days: np.ndarray) -> np.ndarray:
    _, start = np.unique(days.astype("datetime64[M]").astype(int) // 3, return_index=True)
    return np.expm1(np.add.reduceat(np.log1p(np.maximum(returns, -0.999999)), start))


def falls(nifty: np.ndarray, depth: float = 0.15) -> list[tuple[int, int]]:
    """The first and last day of each fall of the index by [depth] or more, from its peak to its lowest close before
    the next peak."""
    growth = np.cumprod(1 + nifty)
    peak = np.maximum.accumulate(growth)
    out, i = [], 0
    while i < len(growth):
        if growth[i] >= peak[i]:
            i += 1
            continue
        end = i
        while end < len(growth) and growth[end] < peak[end]:
            end += 1
        low = i + int(np.argmin(growth[i:end]))
        if growth[low] / peak[i] - 1 <= -depth:
            out.append((i, low))
        i = end
    return out


def after_tax(returns: np.ndarray, days: np.ndarray, rate: float = 0.2) -> float:
    """Yearly return when each tax year's gain (April to March) is taxed at [rate], losses carried forward."""
    year = (days.astype("datetime64[M]").astype(int) - 3) // 12
    money, carried = 1.0, 0.0
    for y in np.unique(year):
        gain = money * (np.prod(1 + returns[year == y]) - 1)
        taxable = gain + carried
        money, carried = money + gain - rate * max(taxable, 0.0), min(taxable, 0.0)
    return float(money ** (YEAR / len(returns)) - 1)
