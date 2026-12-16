"""Estimate the signed payoff of a one-bar trading opportunity."""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from engine import TMP
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from research.emitters.synthetic_events_emitter import expiry_calendar


@dataclass(frozen=True)
class Spec:
    window: int  # 0 next open, -1 half ATR stop, positive for high/low breakout
    horizon: int
    trail: int


class Market:
    def __init__(self, kind):
        d = pd.read_pickle(TMP / f"{kind}.pkl")
        self.ix = ix = d.index
        dates = ix.normalize()
        mins = ix.hour * 60 + ix.minute
        expiry = expiry_calendar(sorted(set(ix.date)))
        exp = dates.isin(pd.to_datetime(expiry))
        self.force = exp & (mins >= 870)
        self.valid = (~self.force) & (mins >= 570) & (mins <= 930)
        # Contract changes are known at the open. Remove the entire switch
        # gap from the feature history on futures. Never hold over the switch.
        switch = pd.Series(exp, index=ix).shift(1, fill_value=False) & ~exp
        correction = (d.open - d.close.shift()).where(switch, 0) if kind == "futures" else d.gap
        self.adj = correction.cumsum()
        f = d[["open", "high", "low", "close"]].sub(self.adj, axis=0)
        c, h, l, o = f.close, f.high, f.low, f.open
        self.f = f
        self.raw = d
        self.breaks = switch if kind == "futures" else d.gap.ne(0)
        tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
        self.atr = a = tr.ewm(span=32, adjust=False).mean().clip(lower=0.1)
        morning = o.groupby(dates).transform("first")
        gap = (o - c.shift()).where(~dates.duplicated()).ffill()
        z = {
            "clock": (mins - 750) / 180,
            "early": (mins <= 600) * 1.0,
            "late": (mins >= 900) * 1.0,
            "overnight": (mins == 930) * 1.0,
            "expiry": exp * 1.0,
            "mon": (ix.weekday == 0) * 1.0,
            "fri": (ix.weekday == 4) * 1.0,
            "span": (h - l) / a,
            "vol": np.log(a / d.close * 400),
            "compression": tr.rolling(6).mean() / a,
            "regime": a / tr.rolling(130).mean(),
            "shock": tr.rolling(13).max() / a,
        }
        signed = {
            "body": (c - o) / a,
            "gap": gap / a,
            "day": (c - morning) / a,
            "clv": (2 * c - h - l) / (h - l + 0.05),
        }
        for w in (2, 6, 13, 39, 130):
            hi = h.rolling(w).max()
            lo = l.rolling(w).min()
            z[f"range{w}"] = (hi - lo) / (a * np.sqrt(w))
            signed[f"pos{w}"] = (2 * c - hi - lo) / (hi - lo + 0.05)
            signed[f"ret{w}"] = c.diff(w) / (a * np.sqrt(w))
        self.signed = pd.DataFrame(signed, index=ix)
        self.common = pd.DataFrame(z, index=ix)
        self.valid[:150] = False

    def candidates(self, spec):
        f, a = self.f, self.atr
        w = spec.window
        if w > 0:
            buy = f.high.rolling(w).max() + 0.05
            sell = f.low.rolling(w).min() - 0.05
        else:
            buy = f.close - w * 0.5 * a
            sell = f.close + w * 0.5 * a
        self.level = np.stack([buy + self.adj, sell + self.adj], axis=1)
        self.distance = (self.level - self.raw.close.to_numpy()[:, None]) * np.array([1, -1]) / a.to_numpy()[:, None]
        # Only completed prior bars form the trailing channel.
        self.ll = f.low.rolling(spec.trail).min() + self.adj - 0.05 if spec.trail > 0 else f.close * 0 + 1
        self.hh = f.high.rolling(spec.trail).max() + self.adj + 0.05 if spec.trail > 0 else f.close * 0 + 1e6
        if spec.trail < 0:
            self.ll = f.high.rolling(-spec.trail).max() + self.adj - 2 * a
            self.hh = f.low.rolling(-spec.trail).min() + self.adj + 2 * a
        side = np.tile([1.0, -1.0], len(f))
        z = np.repeat(self.common.to_numpy(), 2, axis=0)
        x = np.repeat(self.signed.to_numpy(), 2, axis=0) * side[:, None]
        k = len(self.common.columns)
        self.X = np.nan_to_num(
            np.column_stack(
                [
                    z,
                    x,
                    side,
                    self.distance.ravel(),
                    side[:, None] * z[:, :7],
                    x[:, [1, 2, 9, 13]] * z[:, 1:2],
                    x[:, [1, 2, 9, 13]] * z[:, 2:3],
                    x[:, [0, 3, 7, 11]] * z[:, k - 2 : k - 1],
                ]
            ).clip(-6, 6)
        )
        self.spec = spec
        return self

    def targets(self):
        """Labels for filled orders only. Stops first activate after entry bar."""
        n = len(self.ix)
        out = np.full((n, 2), np.nan)
        h = self.spec.horizon
        clean = np.cumsum(self.force | self.breaks.to_numpy())
        q = np.arange(n - h - 1)
        q = q[(clean[q + h + 1] == clean[q]) & self.valid[q]]
        for j, s in enumerate([1, -1]):
            op = s * self.raw.open.to_numpy()
            hi = s * (self.raw.high if s == 1 else self.raw.low).to_numpy()
            lo = s * (self.raw.low if s == 1 else self.raw.high).to_numpy()
            close = s * self.raw.close.to_numpy()
            trail = s * (self.ll if s == 1 else self.hh).to_numpy()
            level = s * self.level[:, j]
            i = q if self.spec.window == 0 else q[hi[q + 1] >= level[q]]
            entry = op[i + 1] if self.spec.window == 0 else np.maximum(op[i + 1], level[i])
            a = self.atr.to_numpy()[i]
            exit_price = op[i + h + 1].copy()
            for t in range(h - 1, 0, -1):
                stop = np.maximum(entry - 2 * a, trail[i + t])
                exit_price = np.where(
                    close[i + t] <= stop,
                    op[i + t + 1],
                    np.where(lo[i + t + 1] <= stop, np.minimum(stop, op[i + t + 1]), exit_price),
                )
            out[i, j] = np.clip((exit_price - entry) / a, -5, 9)
        return out.ravel()

    def orders(self, score, threshold):
        j = np.argmax(score, axis=1)
        top = score.max(axis=1)
        # Per-round-trip point estimate at decision time, before actual fills.
        hurdle = 0.00058 * self.raw.close.to_numpy() / self.atr.to_numpy() + 0.04
        side = np.where(self.valid & (top > threshold + hurdle), 1 - 2 * j, 0)
        level = self.level[np.arange(len(j)), j]
        o = pd.DataFrame(
            {
                "side": side * (2 if self.spec.window == 0 else 1),
                "level": level,
                "atr": self.atr,
                "force": self.force.astype(int),
                "horizon": self.spec.horizon,
                "floor_l": self.ll,
                "ceil_s": self.hh,
            },
            index=self.ix,
        )
        return o.fillna(1)


def fit(m, markets, begin, end):
    y = m.targets()
    years = m.ix.year.to_numpy().repeat(2)
    predictions = {name: {k: np.full((len(x.ix), 2), -99.0) for k, x in markets.items()} for name in ("ridge", "trees")}
    for year in range(begin, end + 1):
        cut = np.searchsorted(years, year) - 2 * (m.spec.horizon + 1)
        train = np.flatnonzero(np.isfinite(y[:cut]))
        assert m.ix[train[-1] // 2 + m.spec.horizon + 1].year < year
        models = {
            "ridge": make_pipeline(StandardScaler(), Ridge(alpha=len(train) * 0.12)),
            "trees": HistGradientBoostingRegressor(
                max_iter=65,
                learning_rate=0.06,
                max_leaf_nodes=6,
                min_samples_leaf=120,
                l2_regularization=40,
                early_stopping=False,
                random_state=137,
            ),
        }
        for name, model in models.items():
            model.fit(m.X[train], y[train])
            for k, x in markets.items():
                mask = x.ix.year == year
                if mask.any():
                    predictions[name][k][mask] = model.predict(x.X[mask.repeat(2)]).reshape(-1, 2)
    return predictions
