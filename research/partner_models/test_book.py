"""The book's accounts on made-up scores: money in equals money out, costs scale, and nothing trades on its own day."""

import unittest
from dataclasses import replace

import numpy as np

from research.partner_models import book, inputs
from research.partner_models.book import Rules


class Accounts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        i = inputs.load()
        cls.i, cls.f = i, inputs.known()
        cls.noise = np.random.default_rng(3).normal(size=len(i.day)).astype(np.float32)
        cls.first = "2024-01-01"

    def test_counts_and_neutrality(self):
        b = book.run(self.noise, Rules(every=5), self.first)
        live = b.long > 0
        self.assertAlmostEqual(np.median(b.long[live]) / 1e7, 1, delta=0.1)
        self.assertAlmostEqual(np.median(-b.short[live]) / 1e7, 1, delta=0.1)

    def test_costs_double_and_do_not_touch_gross(self):
        a, b = (book.run(self.noise, Rules(every=5, costs=c), self.first) for c in (1, 2))
        np.testing.assert_allclose(a.gross, b.gross)
        np.testing.assert_allclose(2 * a.cost, b.cost)

    def test_shares_add_up_to_the_book(self):
        b = book.run(self.noise, Rules(every=5, hedge=False), self.first)
        cash = np.nan_to_num(inputs.benchmarks.factors(self.f.panel.days)["cash"])
        carry = np.r_[0, (b.long + b.short)[:-1]] * cash
        self.assertAlmostEqual((b.gross + carry).sum(), b.earned.sum(), delta=5)

    def test_knowing_tomorrow_pays_and_knowing_today_does_not(self):
        """A score equal to the return after the trade earns a fortune; one equal to the day's own move, known only at the
        close it is computed from, must earn no more than an ordinary signal."""
        p, i = self.f.panel, self.i
        ahead = np.zeros(p.value.shape, np.float32)
        ahead[:-1] = p.after[1:]
        b = book.run(ahead[i.day, i.share], Rules(keep=15), self.first)
        self.assertGreater(b.gross.sum(), 1e7)
        today = book.run(p.after[i.day, i.share], Rules(keep=15), self.first)
        self.assertLess(abs(today.gross.sum()), 0.2 * b.gross.sum())

    def test_a_later_trade_uses_an_older_score(self):
        a = book.run(self.noise, Rules(every=5), self.first)
        b = book.run(self.noise, replace(Rules(every=5), delay=2), self.first)
        self.assertFalse(np.allclose(a.gross, b.gross))


if __name__ == "__main__":
    unittest.main()
