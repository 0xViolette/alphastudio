"""What was known about every share at each day's close. Every decision reads only this; what happened afterwards is
for the accounts in trading.py."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from functools import lru_cache

import numpy as np

from analytics import cache
from research.equities import benchmarks, sectors
from research.equities.panel import FLOOR, Panel, on_disk, stamp
from research.equities.panel import load as whole_panel

YEAR, QUARTER, MONTH = 252, 63, 21  # sessions
WIDEST = 500  # the largest universe studied
WINDOW, TRADED = 126, 120  # sessions looked at for the universe, and how many of them a share must have traded on
CHEAPEST = 10.0  # rupees: below this one tick is a large part of the price
TICK = 0.05  # rupees
# Log of half the spread in basis points for a share that trades Rs 1 crore a day with 2% daily volatility, and how it
# moves with the logs of both; fitted on 2,426 share-days of Nubra quotes from December 2026 (R2 0.77).
SPREAD = (2.37, -0.38, 0.55)


def ranks(panel: Panel) -> np.ndarray:
    """D x N: a share's place by median traded value as of the latest month end, 1 the most traded; 0 if it could
    not be bought: too new, too thin, too cheap, or outside the ordinary series."""
    out = np.zeros(panel.value.shape, np.uint16)
    month = panel.days.astype("datetime64[M]")
    ends = np.flatnonzero(month[1:] != month[:-1])
    for end, until in zip(ends, [*ends[1:], len(panel.days)]):
        if end < YEAR:
            continue
        window = panel.value[end - WINDOW + 1:end + 1]
        middle = np.median(window, axis=0)
        fit = ((window > 0).sum(0) >= TRADED) & (middle >= FLOOR) & (panel.first <= end - YEAR)
        fit &= (panel.value[end] > 0) & panel.normal[end] & (panel.price[end] >= CHEAPEST)
        order = np.argsort(-np.where(fit, middle, 0), kind="stable")[:fit.sum()]
        out[end:until, order] = np.arange(1, len(order) + 1)
    return out


def rolling(x: np.ndarray, n: int) -> np.ndarray:
    """Sum of the last [n] rows at each row; blank until there are n."""
    total = np.cumsum(x, axis=0, dtype=np.float64)
    out = np.full(x.shape, np.nan, np.float32)
    out[n - 1] = total[n - 1]
    out[n:] = total[n:] - total[:-n]
    return out


@dataclass(frozen=True, slots=True)
class Facts:
    """D days by N shares, or N shares."""
    panel: Panel
    rank: np.ndarray  # D x N: see [ranks]
    sector: np.ndarray  # N: place in sectors.NAMES
    returns: np.ndarray  # D x N: the day's total return
    growth: np.ndarray  # D x N: total return index
    volatility: np.ndarray  # D x N: standard deviation of daily returns over a year
    beta: np.ndarray  # D x N: to the NIFTY 50 over a year, moved a third of the way to 1
    traded: np.ndarray  # D x N: rupees a day, average of a quarter
    half_spread: np.ndarray  # D x N: half the usual bid-ask spread, as a fraction of the price

    def members(self, size: int = 300) -> np.ndarray:
        """D x N: among the [size] most traded, and trading that day."""
        return (self.rank > 0) & (self.rank <= size) & (self.panel.value > 0)


@lru_cache(maxsize=1)
def load(until: str) -> Facts:
    """Everything known by the close of [until], for the companies that had been among the [WIDEST] most traded."""
    def build() -> dict[str, np.ndarray]:
        panel = whole_panel().until(until)
        rank = ranks(panel)
        # sectors are guessed among all companies, so that the guesses do not change with [until]
        sector = sectors.filled(panel.label, returns(panel), panel.value > 0, panel.first, panel.last)
        used = ((rank > 0) & (rank <= WIDEST)).any(0)
        panel = panel.only(used)
        kept = {f"panel.{name}": a for name, a in asdict(panel).items()}
        return kept | derived(panel) | {"rank": rank[:, used], "sector": sector[used]}

    mark = cache.key(stamp(), cache.file_signature(__file__), cache.file_signature(sectors.__file__))
    arrays = on_disk(f"facts-{until}", mark, build)
    panel = {name.removeprefix("panel."): a for name, a in arrays.items() if name.startswith("panel.")}
    return Facts(Panel(**panel), **{name: a for name, a in arrays.items() if not name.startswith("panel.")})


def returns(panel: Panel) -> np.ndarray:
    return (1 + panel.to_trade) * (1 + panel.after) - 1


def derived(panel: Panel) -> dict[str, np.ndarray]:
    earned = returns(panel)
    index = np.nan_to_num(benchmarks.index("NIFTY 50", panel.days)).astype(np.float32)[:, None]
    mean, index_mean = rolling(earned, YEAR) / YEAR, rolling(index, YEAR) / YEAR
    volatility = np.sqrt(np.maximum(rolling(earned ** 2, YEAR) / YEAR - mean ** 2, 1e-8))
    together = rolling(index * earned, YEAR) / YEAR - index_mean * mean
    beta = together / np.maximum(rolling(index ** 2, YEAR) / YEAR - index_mean ** 2, 1e-10)
    traded = np.maximum(rolling(panel.value, QUARTER) / QUARTER, 1.0)
    return {"returns": earned, "growth": panel.total.astype(np.float32), "volatility": volatility,
            "beta": beta * 2 / 3 + 1 / 3, "traded": traded, "half_spread": half_spread(traded, volatility, panel.price)}


def half_spread(traded: np.ndarray, volatility: np.ndarray, price: np.ndarray) -> np.ndarray:
    """From the value a share trades in a day and its volatility (see [SPREAD]), but never under half a tick."""
    level, by_value, by_risk = SPREAD
    size, risk = np.log(traded / 1e7), np.log(np.maximum(volatility, 0.005) / 0.02)
    return np.maximum(np.exp(level + by_value * size + by_risk * risk) / 1e4, TICK / 2 / price).astype(np.float32)
