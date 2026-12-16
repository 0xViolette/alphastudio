"""Inputs must not change when the future is changed, and labels must hold only the future."""

import unittest
from dataclasses import replace

import numpy as np

from research.equities import facts
from research.partner_models import inputs


def small() -> tuple[facts.Facts, np.ndarray]:
    """The last 700 days of 60 shares, small enough to recompute."""
    whole = inputs.known()
    shares = np.flatnonzero((whole.rank[-700:] > 0).all(0))[:60]
    panel = whole.panel
    cut = {n: getattr(panel, n)[-700:, shares] for n in ("to_trade", "after", "value", "price", "adjust", "can_trade", "normal")}
    p = replace(panel, days=panel.days[-700:], keys=panel.keys[shares], first=np.zeros(60, int), last=np.full(60, 699),
                label=panel.label[shares], **{n: np.array(a) for n, a in cut.items()})
    f = facts.Facts(p, np.array(whole.rank[-700:, shares]), whole.sector[shares], **facts.derived(p))
    return f, f.rank > 0


class Lookahead(unittest.TestCase):
    def setUp(self):
        self.f, self.member = small()

    def test_inputs_ignore_the_future(self):
        day = 600
        p = self.f.panel
        rng = np.random.default_rng(1)
        changed = {n: getattr(p, n).copy() for n in ("to_trade", "after", "value")}
        for a in changed.values():
            a[day + 1:] = a[day + 1:] * rng.uniform(0.2, 3, a[day + 1:].shape)
        q = replace(p, **changed)
        g = facts.Facts(q, self.f.rank, self.f.sector, **facts.derived(q))
        with np.errstate(all="ignore"):
            a, b = inputs.built(self.f, self.member), inputs.built(g, self.member)
            for name in inputs.FAST + inputs.SLOW:
                np.testing.assert_array_equal(a[name][:day + 1], b[name][:day + 1], err_msg=name)
            np.testing.assert_array_equal(inputs.states(self.f, self.member)[:day + 1], inputs.states(g, self.member)[:day + 1])

    def test_label_starts_at_the_next_average_price(self):
        """A jump on day d, before its average price, belongs to labels of days before d - 1 only."""
        p, d = self.f.panel, 500
        to_trade = p.to_trade.copy()
        to_trade[d, 0] += 0.10
        q = replace(p, to_trade=to_trade)
        g = replace(self.f, panel=q, growth=q.total.astype(np.float32))
        with np.errstate(all="ignore"):
            change = inputs.forward(g, self.member, 5)[:, 0] - inputs.forward(self.f, self.member, 5)[:, 0]
        moved = np.flatnonzero(np.abs(np.nan_to_num(change)) > 1e-3)
        self.assertGreaterEqual(moved.min(), d - 6)
        self.assertLessEqual(moved.max(), d - 2)


if __name__ == "__main__":
    unittest.main()
