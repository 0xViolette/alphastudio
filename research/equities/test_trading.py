"""Hand-worked accounts: who earns which part of a day, what cannot be traded, and what an order costs."""

import unittest
from types import SimpleNamespace

import numpy as np

from research.equities import factors, trading
from research.equities.trading import Costs, Rules

FREE = Costs(tax=0, exchange=0, stamp=0, gst=0, brokerage=0, depository=0, impact=0)


def facts(to_trade, after, can_trade=None, last=None, sector=None):
    """A market of a few days (rows) and shares (columns) with no spread."""
    to_trade, after = np.array(to_trade, float), np.array(after, float)
    days, shares = to_trade.shape
    panel = SimpleNamespace(days=np.arange(days), value=np.ones((days, shares)), to_trade=to_trade, after=after,
                            can_trade=np.ones((days, shares), bool) if can_trade is None else np.array(can_trade, bool),
                            last=np.full(shares, days - 1) if last is None else np.array(last))
    flat = np.ones((days, shares))
    return SimpleNamespace(panel=panel, growth=np.cumprod((1 + to_trade) * (1 + after), axis=0), half_spread=flat * 0,
                           volatility=flat * 0.02, traded=flat * 1e9, beta=flat,
                           sector=np.zeros(shares, int) if sector is None else np.array(sector))


def run(market, score, rules, costs=FREE):
    score = np.array(score, float)
    return trading.simulate(market, np.isfinite(score), score, rules, costs, begin=0)


class Accounts(unittest.TestCase):
    def test_a_buyer_earns_only_what_follows_the_average_price(self):
        market = facts([[0], [0.10], [0.02], [0]], [[0], [0.05], [0.03], [0]])
        result = run(market, [[1]] * 4, Rules(hold=1, keep=1, every=10, starts=1))
        np.testing.assert_allclose(result.gross[0], [0, 0.05, 1.02 * 1.03 - 1, 0], atol=1e-6)

    def test_a_seller_earns_the_way_to_the_average_price(self):
        market = facts([[0, 0], [0, 0], [0.10, 0.20], [0, 0]], [[0, 0], [0, 0], [0.01, 0.04], [0, 0]])
        result = run(market, [[2, 1], [1, 2], [1, 2], [1, 2]], Rules(hold=1, keep=1, every=1, starts=1))
        self.assertAlmostEqual(result.gross[0, 2], 1.10 * 1.04 - 1, places=6)
        self.assertAlmostEqual(result.traded[0, 2], 2.0, places=6)

    def test_a_longer_delay_trades_later(self):
        market = facts([[0]] * 4, [[0], [0.05], [0.07], [0]])
        result = run(market, [[1]] * 4, Rules(hold=1, keep=1, every=10, starts=1, delay=2))
        np.testing.assert_allclose(result.gross[0], [0, 0, 0.07, 0], atol=1e-6)

    def test_a_locked_share_is_not_bought_and_its_money_stays_in_cash(self):
        market = facts([[0, 0]] * 3, [[0, 0], [0.10, 0.10], [0.10, 0.10]], can_trade=[[1, 1], [0, 1], [1, 1]])
        result = run(market, [[2, 1]] * 3, Rules(hold=2, keep=2, every=10, starts=1))
        self.assertAlmostEqual(result.gross[0, 1], 0.05, places=6)

    def test_a_locked_share_cannot_be_sold(self):
        market = facts([[0, 0], [0, 0], [-0.2, 0]], [[0, 0], [0, 0], [0, 0.5]], can_trade=[[1, 1], [1, 1], [0, 1]])
        result = run(market, [[2, np.nan], [1, 2], [1, 2]], Rules(hold=1, keep=1, every=1, starts=1))
        self.assertAlmostEqual(result.gross[0, 2], -0.2, places=6)
        self.assertEqual(result.traded[0, 2], 0)

    def test_a_vanished_share_returns_its_last_price_and_a_written_off_one_nothing(self):
        after = [[0, 0], [0, 0], [0, 0], [0, 0.1], [0, 0]]
        traded = [[1, 1], [1, 1], [0, 1], [0, 1], [0, 1]]
        rules = Rules(hold=1, keep=1, every=2, starts=1)
        scores = [[2, 1], [2, 1], [np.nan, 1], [np.nan, 1], [np.nan, 1]]
        sold = run(facts([[0, 0]] * 5, after, traded, last=[1, 4]), scores, rules)
        self.assertAlmostEqual(np.prod(1 + sold.gross[0]), 1.1, places=6)
        both = Rules(hold=2, keep=2, every=10, starts=1)
        lost = run(facts([[0, 0], [0, 0], [-1, 0], [0, 0], [0, 0]], np.zeros((5, 2)), traded, last=[1, 4]), scores, both)
        self.assertAlmostEqual(np.prod(1 + lost.gross[0]), 0.5, places=6)

    def test_what_each_share_earned_adds_up(self):
        market = facts([[0, 0], [0, 0], [0.1, 0.0]], [[0, 0], [0.04, 0.0], [0, -0.02]])
        result = run(market, [[2, 1]] * 3, Rules(hold=2, keep=2, every=10, starts=1))
        self.assertAlmostEqual(result.earned.sum(), np.prod(1 + result.gross[0]) - 1, places=6)


class Fifths(unittest.TestCase):
    def test_halves_earn_what_the_same_portfolios_would(self):
        rng = np.random.default_rng(5)
        market = facts(rng.normal(0, 0.01, (40, 6)), rng.normal(0, 0.01, (40, 6)))
        score = rng.random((40, 6))
        halves = factors.fifths(market, np.ones((40, 6), bool), score, every=7, starts=3, count=2)
        for column, side in ((1, score), (0, -score)):
            result = run(market, side, Rules(hold=3, keep=3, every=7, starts=3))
            np.testing.assert_allclose(halves[:, column], result.gross.mean(0), atol=1e-6)

    def test_decay_starts_at_the_trade(self):
        market = facts(np.zeros((9, 5)), np.tile([0, 0, 0, 0, 0.01], (9, 1)))
        got = factors.decay(market, np.ones((9, 5), bool), np.tile(np.arange(5.0), (9, 1)), reach=3, step=1)
        self.assertAlmostEqual(got[0], 0.01, places=6)


class Choosing(unittest.TestCase):
    def pick(self, score, held, sector=None, **rules):
        sector = np.zeros(len(score), int) if sector is None else np.array(sector)
        return trading.pick(np.array(score, float), np.array(held, bool), Rules(**rules), sector).tolist()

    def test_a_held_share_stays_until_it_falls_below_the_keep_rank(self):
        self.assertEqual(self.pick([5, 4, 3, 2], [0, 0, 1, 0], hold=1, keep=3), [2])
        self.assertEqual(self.pick([5, 4, 3, 2], [0, 0, 0, 1], hold=1, keep=3), [0])

    def test_no_sector_takes_more_than_its_share(self):
        self.assertEqual(self.pick([5, 4, 3, 2], [0] * 4, [0, 0, 0, 1], hold=4, keep=4, sector_cap=0.5), [0, 1, 3])

    def test_a_share_that_moves_too_much_with_the_market_is_left_out(self):
        market = facts([[0, 0]] * 3, [[0, 0], [0.10, 0.20], [0, 0]])
        market.beta = np.array([[1.5, 0.9]] * 3)
        result = run(market, [[2, 1]] * 3, Rules(hold=1, keep=1, every=10, starts=1, beta_cap=1.0))
        self.assertAlmostEqual(result.gross[0, 1], 0.20, places=6)

    def test_a_blank_score_is_never_picked(self):
        self.assertEqual(self.pick([np.nan, 1], [1, 0], hold=2, keep=2), [1])

    def test_a_cap_moves_the_excess_to_the_others(self):
        np.testing.assert_allclose(trading.capped(np.array([0.6, 0.2, 0.2]), 0.4), [0.4, 0.3, 0.3])
        np.testing.assert_allclose(trading.capped(np.array([0.5, 0.5]), 0.3), [0.3, 0.3])


class OrderCosts(unittest.TestCase):
    def test_one_order_of_ten_lakh_worked_by_hand(self):
        ten_lakh = np.array([1e6])
        rate = lambda buying: Costs().rate(np.array([buying]), ten_lakh, np.array([0.0005]),  # noqa: E731
                                           np.array([0.02]), np.array([1e8]))[0] * 1e6
        # STT 1000; exchange and SEBI 30.8, brokerage 20, GST on both 9.144; half spread 500; impact 1.2% x 0.1 = 1200
        both = 1000 + 30.8 + 20 + 9.144 + 500 + 1200
        self.assertAlmostEqual(rate(True), both + 150, places=2)  # stamp duty
        self.assertAlmostEqual(rate(False), both + 15.34, places=2)  # depository charge


if __name__ == "__main__":
    unittest.main()
