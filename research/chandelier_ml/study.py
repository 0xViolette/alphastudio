"""Forecast the move after a hypothetical Chandelier stop is touched."""

import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from analytics.backtest import read_result
from analytics.costs import CostConfig
from analytics.ledger import replay
from analytics.scenarios import backtest_args
from research.opening_range.evaluate import performance

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research/nifty_ml"))
from engine import CAP, inputs, read
from engine import TMP as DATA
from model import Market, Spec

TMP = ROOT / ".scratch/chandelier_ml"
OUT = ROOT / "reports/chandelier_ml"
for p in [TMP, OUT]:
    p.mkdir(exist_ok=True, parents=True)
BINARY = ROOT / "_build/default/research/chandelier_ml/chandelier_ml.exe"
BASE = ROOT / "_build/default/strategies/chandelier.exe"


def market(k):
    if not (DATA / f"{k}.pkl").exists():
        read(k)
    m = Market(k).candidates(Spec(10, 13, 0))
    h, l, c = m.f.high, m.f.low, m.f.close
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    a = tr.rolling(20).mean().ewm(span=20, adjust=False).mean()
    m.unit = a
    m.trails = np.stack([h.rolling(22).max() - 2 * a, l.rolling(22).min() + 2 * a], axis=1)
    side = np.tile([1.0, -1.0], len(c))
    distance = (np.repeat(c.to_numpy(), 2) - m.trails.ravel()) * side / np.repeat(a.to_numpy(), 2)
    strength = (c - c.ewm(span=65, adjust=False).mean()) / a
    m.features = np.nan_to_num(
        np.column_stack(
            [
                m.X,
                distance,
                distance**2,
                strength.to_numpy().repeat(2) * side,
                (tr.rolling(3).mean() / a).to_numpy().repeat(2),
                (m.atr / a).to_numpy().repeat(2),
            ]
        ).clip(-6, 6)
    )
    return m


def labels(m):
    # A touch is part of the outcome only. At decision time all rows are scored.
    f = m.f
    y = np.full((len(f), 2), np.nan)
    q = np.arange(150, len(f) - 13)
    switches = m.breaks.to_numpy().cumsum()
    q = q[switches[q] == switches[q + 13]]
    for j, side in enumerate([1, -1]):
        stop = side * m.trails[:, j]
        low = side * (f.low if j == 0 else f.high).to_numpy()
        close = side * f.close.to_numpy()
        op = side * f.open.to_numpy()
        i = q[(stop[q] < close[q]) & (low[q + 1] <= stop[q])]
        fill = np.minimum(stop[i], op[i + 1])
        forward = (close[i + 2] + close[i + 6] + close[i + 13]) / 3
        y[i, j] = np.clip((forward - fill) / m.unit.to_numpy()[i], -4, 4)
    return y.ravel()


def train(markets, last_year, first_year=2015):
    m = markets["futures"]
    y = labels(m)
    pred = {k: {alg: np.zeros((len(x.ix), 2)) for alg in ["ridge", "tree"]} for k, x in markets.items()}
    folds = []
    for year in range(first_year, last_year + 1):
        cutoff = m.ix.searchsorted(pd.Timestamp(year, 1, 1)) - 13
        t = np.flatnonzero(np.isfinite(y[: 2 * cutoff]))
        last = m.ix[t[-1] // 2 + 13]
        assert last.year < year
        folds.append({"year": year, "samples": len(t), "last_label": last})
        estimators = {
            "ridge": make_pipeline(StandardScaler(), Ridge(alpha=0.18 * len(t))),
            "tree": HistGradientBoostingRegressor(
                max_iter=65,
                learning_rate=0.06,
                max_leaf_nodes=6,
                min_samples_leaf=120,
                l2_regularization=40,
                early_stopping=False,
                random_state=137,
            ),
        }
        for name, model in estimators.items():
            model.fit(m.features[t], y[t])
            for k, x in markets.items():
                mask = x.ix.year == year
                if mask.any():
                    pred[k][name][mask] = model.predict(x.features[mask.repeat(2)]).reshape(-1, 2)
    pd.DataFrame(folds).to_csv(OUT / f"training_to_{last_year}.csv", index=False)
    return pred


CONTROLS = ["original", "early", "tight", "wide"]
POLICIES = ["activation", "narrow", "loose", "adaptive", "smooth"]
CANDIDATES = [a + "_" + p for p in POLICIES for a in ["ridge", "tree"]]


def settings(k, m, pred, name):
    n = len(m.ix)
    start = np.full((n, 2), 1.25)
    width = np.full((n, 2), 2.0)
    if name == "original":
        start[:] = 0.0
    elif name == "tight":
        width[:] = 1.5
    elif name == "wide":
        width[:] = 2.5
    elif name != "early":
        alg, action = name.split("_")
        score = pred[alg]
        if action == "activation":
            start = np.where(score < 0, 1.25, 0.0)
        elif action == "narrow":
            width = np.where(score < -0.15, 1.5, 2.0)
        elif action == "loose":
            width = np.where(score > 0.15, 2.5, 2.0)
        elif action == "adaptive":
            width = np.where(score < -0.15, 1.5, np.where(score > 0.15, 2.5, 2.0))
        elif action == "smooth":
            width = 2 + np.clip(score, -0.5, 0.5)
        else:
            raise ValueError(name)
        start[:150] = 0
        width[:150] = 2
    force = m.force if k == "futures" else np.zeros(n)
    return pd.DataFrame(
        np.column_stack([start, width, force]),
        index=m.ix,
        columns=["start_l", "start_s", "width_l", "width_s", "expiry"],
    )


def run(k, params, left, right, slip=1, minute=None):
    s, payload = inputs(k)
    preset, values = (
        ("futures", {"slip_ticks": slip, "slip_range_pct": slip})
        if k == "futures"
        else ("synthetic_futures", {"opt_slip_pct": 0.5 * slip, "opt_slip_ticks": 0})
    )
    args = backtest_args(s, CostConfig(preset, values, 65, CAP, left, right))
    env = os.environ.copy()
    exe = BASE
    if params is not None:
        table = params.loc[left:right]
        path = TMP / f"trail-{os.getpid()}.txt"
        np.savetxt(path, table, fmt="%.12g")
        env["CHANDELIER_TRAIL"] = str(path)
        exe = BINARY
    p = subprocess.run(
        ["nice", "-n", "10", str(exe), "backtest", "--binary", *args],
        env=env,
        input=payload if minute is None else minute,
        capture_output=True,
        check=False,
    )
    if p.returncode:
        raise RuntimeError(p.stderr.decode()[-900:])
    result = read_result(p.stdout)
    ix = pd.DatetimeIndex(b.dt for b in result.bars)
    ledger = replay(result.bars, CAP)
    if params is not None:
        assert ix.equals(table.index)
        for key in table.columns[:4]:
            np.testing.assert_allclose(result.observations[key], table[key], atol=1e-9)
        if k == "futures":
            flat = table.expiry.shift(fill_value=0).eq(1)
            assert not np.any(np.array(ledger.net_qty)[flat])
    equity = pd.Series(ledger.equity, index=ix.normalize()).groupby(level=0).last()
    pnl = equity.diff().fillna(equity.iloc[0] - CAP)
    assert abs(CAP + pnl.sum() - ledger.equity[-1]) < 0.01
    return ledger, pnl


def stats(ledger, pnl):
    return dict(
        trades=sum(t.exit_tag != "ROLLOVER_SQUAREOFF" for t in ledger.trades), fees=ledger.fees, **performance(pnl)
    )


def develop():
    markets = {k: market(k) for k in ["futures", "extrema"]}
    scores = train(markets, 2024)
    rows = []
    for k, m in markets.items():
        start = "2015-01-01" if k == "futures" else "2021-10-25"
        daily = {}
        for name in CONTROLS + CANDIDATES:
            settings_df = settings(k, m, scores[k], name)
            ledger, pnl = run(k, settings_df, start, "2024-12-31")
            if name == "original" and k == "extrema":
                base, _p = run(k, None, start, "2024-12-31")
                np.testing.assert_allclose(ledger.equity, base.equity, atol=1e-6, rtol=0)
                assert ledger.trades == base.trades
            daily[name] = pnl
            row = dict(market=k, policy=name, **stats(ledger, pnl))
            rows.append(row)
            print(k, name, *(round(row[t], 3) for t in ["sharpe", "cagr", "dd", "trades"]), flush=True)
            pd.DataFrame(rows).to_csv(OUT / "development.csv", index=False)
        pd.DataFrame(daily).to_csv(OUT / f"dev_{k}.csv")
    # Equal importance to performance relative to the fixed early trail
    # in each venue. Ties prefer the smaller drawdown.
    d = pd.DataFrame(rows)
    by_policy = d.groupby("policy")[["sharpe", "dd"]].mean().loc[CANDIDATES]
    chosen = by_policy.sort_values(["sharpe", "dd"], ascending=False).index[0]
    (OUT / "choice.txt").write_text(chosen + "\n")
    print("chosen", chosen, flush=True)


if __name__ == "__main__":
    develop()
