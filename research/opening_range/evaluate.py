"""Daily mark-to-market, common-capital comparisons and paired uncertainty."""

import numpy as np
import pandas as pd

from research.opening_range.trades import CAPITAL


def daily(fills, calendar, overnight=False):
    """Keep the close-to-open leg on its true date and reconcile to the fill ledger."""
    days = pd.DatetimeIndex(calendar)
    pnl = np.zeros(len(days))
    notional = pnl.copy()
    numbers = days.get_indexer(pd.to_datetime(fills["date"].to_numpy()))
    if np.any(numbers < 0):
        raise ValueError("Unknown session")
    profit = fills["net"].to_numpy()
    if overnight:
        if np.any(numbers + 1 >= len(days)):
            raise ValueError("Missing final exit date")
        # Split round-trip charges evenly for daily marking, all-in P&L is unchanged.
        mark = (fills["close"] - fills["buy_or_sell"]) * fills["qty"]
        first = mark.to_numpy() - 0.5 * (fills["gross"].to_numpy() - profit)
        np.add.at(pnl, numbers, first)
        np.add.at(pnl, numbers + 1, profit - first)
    else:
        np.add.at(pnl, numbers, profit)
    np.add.at(notional, numbers, fills["notional"].to_numpy())
    np.testing.assert_allclose(pnl.sum(), profit.sum(), atol=0.001)
    if overnight:
        notional = np.maximum(notional, np.r_[0, notional[:-1]])
    return pd.DataFrame({"strategy_pnl": pnl, "exposure": notional}, index=days)


def performance(pnl):
    equity = CAPITAL + pnl.cumsum()
    years = (pnl.index[-1] - pnl.index[0]).days / 365.25
    sessions = len(pnl) / years
    returns = pnl / equity.shift(fill_value=CAPITAL)
    if equity.min() <= 0:
        return {"pnl": pnl.sum(), "cagr": np.nan, "sharpe": np.nan, "dd": -1.0, "worst": np.nan}
    return {
        "pnl": pnl.sum(),
        "cagr": (equity.iloc[-1] / CAPITAL) ** (1 / years) - 1,
        "sharpe": returns.mean() / returns.std() * np.sqrt(sessions) if returns.std() > 0 else np.nan,
        "dd": (equity / equity.cummax().clip(lower=CAPITAL) - 1).min(),
        "worst": returns.min(),
    }


def statistics(t, path):
    capital = t["notional"].sum()

    def bp(value):
        return value * 10000 / capital if capital else np.nan

    return dict(
        trades=len(t),
        active=int((path.exposure > 0).sum()),
        gross_bp=bp(t["gross"].sum()),
        costs_bp=bp(t["gross"].sum() - t["net"].sum()),
        net_bp=bp(t["net"].sum()),
        hit=(t["net"] > 0).mean(),
        matched=t["matched"].mean(),
        **performance(path.strategy_pnl),
    )


def compare(trend, path, overnight):
    x = trend.join(path, how="outer").fillna(0)
    x["combined"] = x.pnl + x.strategy_pnl
    x["solo_return"] = x.pnl / (CAPITAL + x.pnl.cumsum().shift(fill_value=0))
    x["return"] = x.combined / (CAPITAL + x.combined.cumsum().shift(fill_value=0))
    x["available"] = CAPITAL + x.combined.cumsum().shift(fill_value=0) + np.minimum(x.combined, 0)
    x["screen"] = x.available - 0.2 * x.notional - x.exposure * (1 if overnight else 0.2)
    return x, {
        "corr": x.solo_return.corr(x.strategy_pnl),
        "shortfalls": int((x.screen < 0).sum()),
        **{"pair_" + k: v for k, v in performance(x.combined).items()},
    }


def confidence(x, block=21, paths=5000):
    """Paired circular block resampling. Retain serial dependence within each block."""
    rng = np.random.default_rng(4729284)
    ann = 365.25 * len(x) / (x.index[-1] - x.index[0]).days
    series = x[["strategy_pnl", "solo_return", "return"]].to_numpy().T

    def sr(x):
        return x.mean(1) / x.std(1, ddof=1) * np.sqrt(ann)

    deltas = []
    n = len(x)
    for step in range(0, paths, 100):
        samples = min(paths - step, 100)
        starts = rng.integers(n, size=(samples, (n + block - 1) // block))
        ids = (starts[:, :, None] + np.arange(block)).reshape(samples, -1)[:, :n] % n
        p, solo, combo = series[:, ids]
        deltas.append(np.column_stack([p.mean(1) * ann / CAPITAL, sr(combo) - sr(solo)]))
    bounds = np.quantile(np.vstack(deltas), [0.025, 0.975], axis=0)
    return {
        "annual_pnl_low": bounds[0, 0],
        "annual_pnl_high": bounds[1, 0],
        "delta_sharpe_low": bounds[0, 1],
        "delta_sharpe_high": bounds[1, 1],
    }
