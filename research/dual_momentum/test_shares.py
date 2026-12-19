"""Hand-worked accounts of the paid strategy: a small market with known gains."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from research.dual_momentum import shares
from research.dual_momentum.shares import DEBT, GOLD, LARGE, SMALLER, Reading, World, gain, one
from research.equities.trading import Costs

FREE = Costs(tax=0, exchange=0, stamp=0, gst=0, brokerage=0, depository=0, impact=0)
SHORT = Reading(classes=(1,), shares=(1,), keep=1, hold=1)


def market(gold: float, debt: float, days: int = 9) -> World:
    """Two large and two smaller shares. Large ones gain 1% and 2% a day, smaller ones 3% and 4%, half of it by the
    day's average price; gold and debt gain what is asked."""
    halves = np.tile(np.sqrt(1 + np.array([.01, .02, .03, .04])) - 1, (days, 1))
    flat, large = np.ones((days, 4)), np.tile([True, True, False, False], (days, 1))
    panel = SimpleNamespace(value=flat, to_trade=halves, after=halves, can_trade=flat > 0, last=np.full(4, days - 1))
    known = SimpleNamespace(panel=panel, growth=np.cumprod((1 + halves) ** 2, axis=0), half_spread=flat * 0,
                            volatility=flat * .02, traded=flat * 1e9, sector=np.zeros(4, int))
    classes = np.cumprod(1 + np.tile([[.02], [.04], [gold], [debt]], (1, days)), axis=1)
    return World(known, np.arange(days).astype("datetime64[D]"), classes, {LARGE: large, SMALLER: ~large})


@patch.multiple(shares, MONTH=3, COSTS=FREE, COST=0.0)
class Accounts(unittest.TestCase):
    def test_the_best_two_classes_get_half_each(self):
        for gold, debt, held in ((0, 0, {LARGE: .5, SMALLER: .5}), (.05, .01, {SMALLER: .5, GOLD: .5}),
                                 (.06, .05, {GOLD: .5, DEBT: .5})):
            weight = one(market(gold, debt), SHORT, 3)[3][:, -1]
            np.testing.assert_allclose(weight, [held.get(kind, 0) for kind in range(4)])

    def test_a_ranking_earns_from_the_next_days_average_price(self):
        net = one(market(0, 0), SHORT, 3)[0]
        np.testing.assert_allclose(net[:4], 0)  # ranked at close 3
        self.assertAlmostEqual(net[4], (np.sqrt(1.02) + np.sqrt(1.04)) / 2 - 1)  # the best large and smaller share
        self.assertAlmostEqual(net[5], (np.sqrt(1.02) * 1.02 + np.sqrt(1.04) * 1.04) / (np.sqrt(1.02) + np.sqrt(1.04)) - 1)

    def test_gold_is_bought_at_the_close(self):
        net = one(market(.06, .05), SHORT, 3)[0]
        self.assertAlmostEqual(net[4], 0)
        self.assertAlmostEqual(net[5], (.06 + .05) / 2)

    def test_the_accounts_of_a_whole_run_equal_its_parts(self):
        """Rebalanced after three days: both halves run on their own, and are made equal again."""
        net = one(market(.05, .01), SHORT, 3)[0]
        first = (np.sqrt(1.04) * 1.04 ** 2 * np.sqrt(1.04) + 1.05 ** 3) / 2  # to the average price of day 7, gold to its close
        self.assertAlmostEqual(np.prod(1 + net[4:7]) * (1 + net[7]), first * (1 + (np.sqrt(1.04) - 1) / 2))

    def test_gains_leave_out_the_latest_months(self):
        value = 1.1 ** np.arange(20.)[:, None]
        self.assertAlmostEqual(gain(value, 12, (2, 4), skip=1)[0], ((1.1 ** 3) + (1.1 ** 9)) / 2 - 1)


if __name__ == "__main__":
    unittest.main()
