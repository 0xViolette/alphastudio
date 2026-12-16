"""uv run --with "numba<0.63" --with scikit-learn --with pytest python -m pytest research/partner_models/test_neuro.py"""

import numpy as np
import pytest

from research.partner_models import neuro


def walk(days: int = 400, seed: int = 0, drift: float = 0.0):
    rng = np.random.default_rng(seed)
    n = days * neuro.SLOTS
    close = np.cumsum(rng.normal(drift, 0.003, n))
    open_ = np.r_[0, close[:-1]] + rng.normal(0, 0.0005, n)
    high, low = np.maximum(open_, close) + rng.exponential(0.001, n), np.minimum(open_, close) - rng.exponential(0.001, n)
    return np.stack([open_, high, low, close], 1), np.repeat(np.arange(1000, 1000 + days), neuro.SLOTS), np.tile(np.arange(neuro.SLOTS), days)


@pytest.mark.parametrize("name", neuro.FIXED)
def test_a_position_does_not_depend_on_later_bars(name):
    p, _, slot = walk()
    cut = 4000
    other = p.copy()
    other[cut:] = walk(seed=1)[0][cut:]
    a, b = neuro.FIXED[name](p, slot), neuro.FIXED[name](other, slot)
    np.testing.assert_array_equal(a[:cut], b[:cut])
    assert np.abs(a).max() <= 1 and np.abs(a).max() > 0


def test_measures_do_not_depend_on_later_bars(monkeypatch):
    p, day, slot = walk()
    volume = np.random.default_rng(3).lognormal(12, 0.5, len(p))
    cut, made = 4000, []
    for change in (False, True):
        q, v = p.copy(), volume.copy()
        if change:
            q[cut:], v[cut:] = walk(seed=1)[0][cut:], v[cut:] * 3
        monkeypatch.setattr(neuro, "bars", lambda q=q, v=v: (q, v, day, slot))
        neuro.measures.cache_clear()
        made.append(neuro.measures())
    neuro.measures.cache_clear()
    for name in made[0]:
        np.testing.assert_allclose(made[0][name][:cut], made[1][name][:cut], rtol=1e-6, atol=1e-9, err_msg=name)


def test_the_line_touches_and_never_crosses():
    y = np.random.default_rng(2).normal(size=72).cumsum()
    for side in (1, -1):
        slope, end = neuro.line(y, side)
        room = side * (end + slope * (np.arange(72) - 71) - y)
        assert room.min() > -1e-9 and room.min() < 1e-9


def test_shuffling_keeps_the_bars_and_the_total_move():
    p, _, slot = walk()
    q = neuro.shuffled(p, slot, 0)
    np.testing.assert_allclose(np.sort(q[:, 3] - q[:, 0]), np.sort(p[:, 3] - p[:, 0]), atol=1e-9)
    assert abs(q[-1, 3] - p[-1, 3]) < 1e-9  # the same gaps and bodies add up to the same last close
    assert not np.allclose(p, q)


def test_returns_follow_the_signal_from_the_next_open():
    p, day, _ = walk(drift=0.0003)
    long = np.where(np.arange(len(p)) < 500, 0.0, 1.0)  # the first 21 sessions have no volatility to size by
    up = neuro.returns(long, p, day, 0.0)
    assert up.sum() > 0 and abs(up + neuro.returns(-long, p, day, 0.0)).max() < 1e-12
    want = np.zeros(len(p))
    want[2000:] = 1  # known at the close of bar 2000, so bar 2001 is the first to earn
    r = neuro.returns(want, p, day, 0.0)
    assert (r[:2001] == 0).all() and r[2001] != 0
    assert neuro.returns(want, p, day, 1.0).sum() < r.sum()
