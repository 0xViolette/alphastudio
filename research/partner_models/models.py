"""Forecasts of the stock models, refitted each January on everything known by then.

    uv run --with scikit-learn python -m research.partner_models.models"""

from __future__ import annotations

import sys

import numpy as np

from research.partner_models import inputs
from research.partner_models.inputs import FAST, SLOW, WORK, Inputs

FIRST, LAST = 2010, 2026
EMBARGO = 5  # sessions left out between the last label and the first forecast
PENALTY = 0.1  # of the ridge, per row: inputs have a variance of about 1/3
EVERY = {5: 3, 20: 5}  # the trees learn from every n-th day: labels of neighbouring days overlap
# Which families the unfitted score averages, and the sign with which each input counts.
PLAIN = {"reversal": {"r1": -1, "r5": -1, "r21": -1, "stretch": -1}, "momentum": {"m126": 1, "m252": 1, "own": 1, "high": 1},
         "calm": {"risk252": -1, "own risk": -1, "best21": -1, "beta": -1}, "volume": {"volume5": 1, "busy move": 1}}
NAMES = FAST + SLOW


def standard(p: np.ndarray, day: np.ndarray) -> np.ndarray:
    """[p] less the day's mean, over the day's deviation."""
    start = np.flatnonzero(np.r_[True, day[1:] != day[:-1]])
    count = np.diff(np.r_[start, len(day)])
    mean = np.add.reduceat(p, start) / count
    centred = p - np.repeat(mean, count)
    deviation = np.sqrt(np.add.reduceat(centred ** 2, start) / count)
    return (centred / np.repeat(np.maximum(deviation, 1e-12), count)).astype(np.float32)


def ridge(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.linalg.solve((x.T @ x).astype(float) + PENALTY * len(x) * np.eye(x.shape[1]), (x.T @ y).astype(float))


def trees(x: np.ndarray, y: np.ndarray):
    from sklearn.ensemble import HistGradientBoostingRegressor
    return HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, max_leaf_nodes=8, min_samples_leaf=1000,
                                         l2_regularization=10, early_stopping=False, random_state=0).fit(x, y)


def walk(i: Inputs, h: int, kind: str, columns: list[str], state: bool = False, y: np.ndarray | None = None,
         gap: int | None = None) -> np.ndarray:
    """R: the forecast for each row from the model fitted before that row's year; blank before [FIRST]."""
    years = inputs.known().panel.days.astype("datetime64[Y]").astype(int) + 1970
    y = i.y[h] if y is None else y
    gap = h + 1 + EMBARGO if gap is None else gap
    use = [NAMES.index(c) for c in columns]
    x = i.x[:, use]
    if state:
        x = np.hstack([x, i.state])
    out = np.full(len(y), np.nan, np.float32)
    for year in range(FIRST, LAST + 1):
        first = np.searchsorted(years, year)
        rows = years[i.day] == year
        train = (i.day < first - gap) & np.isfinite(y)
        if kind == "trees":
            train &= i.day % EVERY[h] == 0
        if kind == "ridge":
            out[rows] = x[rows] @ ridge(x[train], y[train])
        else:
            out[rows] = trees(x[train], y[train]).predict(x[rows])
    return out


def plain(i: Inputs) -> np.ndarray:
    parts = [standard(sum(sign * i.x[:, NAMES.index(c)] for c, sign in family.items()), i.day) for family in PLAIN.values()]
    return np.mean(parts, axis=0)


# The parts every try is made from: horizon, model, inputs, market states.
PARTS = {"ridge5": (5, "ridge", NAMES, False), "trees5": (5, "trees", NAMES, False), "ridge20": (20, "ridge", NAMES, False),
         "trees20": (20, "trees", NAMES, False), "fast ridge": (5, "ridge", FAST, False), "fast trees": (5, "trees", FAST, False),
         "slow ridge": (20, "ridge", SLOW, False), "slow trees": (20, "trees", SLOW, False),
         "state trees": (5, "trees", NAMES, True)}


def part(name: str) -> np.ndarray:
    file = WORK / f"part {name}.npy"
    if not file.exists():
        i = inputs.load()
        np.save(file, plain(i) if name == "plain" else walk(i, *PARTS[name]))
    return np.load(file)


def main() -> None:
    i = inputs.load()
    for name in sys.argv[1:] or ["plain", *PARTS]:
        p = part(name)
        print(name, "done", np.isfinite(p).sum(), "of", len(i.day), flush=True)


if __name__ == "__main__":
    main()
