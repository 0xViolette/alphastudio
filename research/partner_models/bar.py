"""How a try is judged: alone in the choosing period, and beside chandelier in the second look. See PLAN.md for the bar."""

from __future__ import annotations

from functools import cache

import numpy as np

from research.equities import stats
from research.partner_models import inputs
from research.partner_models.inputs import WORK

YEAR = 252
CHOOSE, SECOND = ("2010-01-01", "2020-12-31"), ("2021-10-25", "2026-12-23")
PERIODS = {"2010-12": ("2010-01-01", "2012-12-31"), "2013-15": ("2013-01-01", "2015-12-31"),
           "2016-18": ("2016-01-01", "2018-12-31"), "2019-20": ("2019-01-01", "2020-12-31"),
           **{str(y): (f"{y}-01-01", f"{y}-12-31") for y in range(2022, 2027)}}
PARTS = (2, 1)  # of risk: chandelier, partner
WINDOW = 126


def days() -> np.ndarray:
    return inputs.known().panel.days


def window(period: tuple[str, str]) -> slice:
    a, b = (np.datetime64(d) for d in period)
    return slice(int(np.searchsorted(days(), a)), int(np.searchsorted(days(), b, side="right")))


@cache
def chandelier(slip: float = 0.5) -> np.ndarray:
    """D: its daily return, on futures until October 2021 and on synthetics after; blank before 2010."""
    file = WORK / f"chandelier {slip}.npy"
    if not file.exists():
        from analytics.settings import Backtest, backtest
        parts = []
        for kind, knobs in (("futures", {}), ("synthetic", {"opt_slip_ticks": 0.0, "opt_slip_pct": slip})):
            run = backtest(Backtest(kind=kind, strategy="chandelier", initial_balance=1e7, knobs=knobs))
            at = {bar.dt.date(): equity for bar, equity in zip(run.bars, run.account.equity)}
            dates, equity = np.array(list(at), "datetime64[D]"), np.array(list(at.values()))
            change = np.diff(equity, prepend=1e7) / np.r_[1e7, equity[:-1]]
            out, place = np.zeros(len(days())), np.searchsorted(days(), dates)
            np.add.at(out, np.minimum(place, len(out) - 1), change)
            parts.append(out)
        start = window(SECOND).start
        np.save(file, np.r_[parts[0][:start], parts[1][start:]])
    return np.load(file)


def sharpe(r: np.ndarray) -> float:
    r = np.nan_to_num(r)
    return float(r.mean() / r.std() * np.sqrt(YEAR)) if r.std() > 0 else 0.0


def fall(r: np.ndarray) -> float:
    return float(stats.drawdown(np.nan_to_num(r)).min())


def risk(r: np.ndarray) -> np.ndarray:
    """D: yearly volatility over the [WINDOW] sessions before each day; blank until there are half as many."""
    r = np.nan_to_num(r)
    total, square = (np.r_[0, np.cumsum(a)] for a in (r, r ** 2))
    at = np.arange(len(r))
    back = np.maximum(at - WINDOW, 0)
    n = np.maximum(at - back, 1)
    mean = (total[at] - total[back]) / n
    out = np.sqrt(np.maximum((square[at] - square[back]) / n - mean ** 2, 0) * YEAR)
    out[(out < 1e-4)] = np.nan
    return out


def pair(partner: np.ndarray, period: tuple[str, str], base: np.ndarray | None = None, parts=PARTS) -> dict:
    """Chandelier alone against the two by [parts] of risk, the mix scaled to chandelier's volatility."""
    w = window(period)
    c, p = chandelier() if base is None else base, np.nan_to_num(partner)
    size_c, size_p = parts[0] / risk(c), parts[1] / risk(p)
    use = np.isfinite(size_c) & np.isfinite(size_p)
    mix = np.where(use, np.nan_to_num(c * size_c) + np.nan_to_num(p * size_p), np.nan_to_num(c * size_c))
    c, mix = c[w], mix[w]
    mix = mix * c.std() / mix.std()
    return {"solo": sharpe(c), "pair": sharpe(mix), "gain": sharpe(mix) - sharpe(c), "solo fall": fall(c), "pair fall": fall(mix),
            "corr": float(np.corrcoef(c, p[w])[0, 1])}


def alone(net: np.ndarray, period: tuple[str, str]) -> dict:
    r = np.nan_to_num(net[window(period)])
    return {"sharpe": sharpe(r), "return": float(r.mean() * YEAR), "risk": float(r.std() * np.sqrt(YEAR)), "fall": fall(r)}
