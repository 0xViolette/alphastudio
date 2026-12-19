import unittest

import numpy as np
import polars as pl

from research.dual_momentum import fetch
from research.dual_momentum.switch import CASH, GOLD, STOCKS, Choice, Rule, better, earned, held, measured, mixed, spreadsheet, taxed


def walk(n: int = 1500, seed: int = 1) -> Choice:
    """Random prices on weekdays from Monday 1 January 2001."""
    rng, days = np.random.default_rng(seed), np.arange("2001-01-01", "2020-01-01", dtype="datetime64[D]")
    days = days[(days.astype(int) + 3) % 7 < 5][:n]
    stocks, gold = np.exp(np.cumsum(rng.normal(0.0003, 0.01, (2, n)), axis=1))
    return Choice(days, 1.0002 ** np.arange(n), stocks, gold)


class Timing(unittest.TestCase):
    def test_the_future_changes_no_decision(self):
        whole = walk()
        for cut in (300, 777, 1203):
            part = Choice(*(x[:cut] for x in (whole.days, whole.cash, whole.stocks, whole.gold)))
            np.testing.assert_array_equal(held(part, Rule())[:cut - 5], held(whole, Rule())[:cut - 5])

    def test_a_decision_earns_only_after_its_trade(self):
        choice = walk(10)
        wanted = np.array([CASH, CASH, CASH, GOLD, GOLD, GOLD, GOLD, GOLD, GOLD, GOLD])
        gold, cash = (x[1:] / x[:-1] - 1 for x in (choice.gold, choice.cash))
        for delay in (-1, 0, 1, 2):  # decided at close 3, so it may earn from close 3 + delay on
            got = earned(choice, wanted, Rule(delay=delay, cost=0))[1:]
            first = 3 + delay
            np.testing.assert_allclose(got[:first], cash[:first])
            np.testing.assert_allclose(got[first:], gold[first:])

    def test_decisions_are_made_once_a_week_on_the_chosen_day(self):
        choice = walk()
        for weekday in range(5):
            changed = np.flatnonzero(np.diff(held(choice, Rule(weekday=weekday)))) + 1
            self.assertGreater(len(changed), 5)
            self.assertEqual(set(((choice.days[changed].astype(int) + 3) % 7).tolist()), {weekday})


class Deciding(unittest.TestCase):
    def test_the_better_one_above_the_hurdle(self):
        stocks, gold = np.array([.05, .01, .05, .01, np.nan]), np.array([.01, .05, .06, .02, .05])
        np.testing.assert_array_equal(better(stocks, gold, .03), [STOCKS, GOLD, GOLD, CASH, CASH])
        # the video's flow chart asks about stocks first, so weak stocks also rule out gold
        np.testing.assert_array_equal(better(stocks, gold, .03, stocks_first=True), [STOCKS, CASH, GOLD, CASH, CASH])


class Accounts(unittest.TestCase):
    def test_a_swap_is_two_orders_and_cash_is_free(self):
        flat = Choice(walk(6).days, *np.ones((3, 6)))
        got = earned(flat, np.array([STOCKS, STOCKS, GOLD, GOLD, CASH, CASH]), Rule(delay=0, cost=0.01))
        np.testing.assert_allclose(got, [0, -.01, 0, .99 ** 2 - 1, 0, -.01])

    def test_yearly_rebalancing_of_a_fixed_mix(self):
        days = np.array(["2001-12-28", "2001-12-31", "2002-01-01", "2002-01-02"], "datetime64[D]")
        choice = Choice(days, np.ones(4), np.array([1, 2, 2, 4.]), np.ones(4))
        np.testing.assert_allclose(np.cumprod(1 + mixed(choice, (0, .5, .5), 0)), [1, 1.5, 1.5, 2.25])

    def test_tax_by_kind_and_time_held(self):
        days = np.array(["2001-01-01", "2001-06-01", "2002-01-01", "2003-06-01"], "datetime64[D]")
        choice = Choice(days, np.ones(4), np.array([1, 1.5, 1.5, 3]), np.array([1, 1, 2, 2.]))
        only = lambda k: tuple(float(k == each) for each in range(3))  # noqa: E731
        self.assertAlmostEqual(taxed(choice, [(0, only(STOCKS))], 0), 3 - .125 * 2)
        self.assertAlmostEqual(taxed(choice, [(0, only(STOCKS)), (1, only(CASH))], 0), 1.5 - .20 * .5)
        # half a rupee made in stocks, taxed; what is left doubles in gold within a year, taxed again
        self.assertAlmostEqual(taxed(choice, [(0, only(STOCKS)), (1, only(GOLD)), (2, only(CASH))], 0), 1.4 * 2 - .30 * 1.4)
        falling = Choice(days, np.ones(4), np.array([1, .5, .5, .5]), np.array([1, 1, 3, 3.]))
        # half a rupee lost, then one made: only the half above the loss is taxed
        self.assertAlmostEqual(taxed(falling, [(0, only(STOCKS)), (1, only(GOLD)), (2, only(CASH))], 0), 1.5 - .30 * .5)

    def test_measures_use_the_calendar(self):
        choice = walk(1500)
        found = measured(choice, np.where(np.arange(1500) == 700, 1.0, 0.0), choice.days[0], choice.days[-1])
        years = (choice.days[-1] - choice.days[0]).astype(int) / 365.25
        self.assertAlmostEqual(found["cagr"], 2 ** (1 / years) - 1)
        self.assertEqual(found["drawdown"], 0)


SHEET = fetch.path("factorlab", "dual-momentum", "1w")


@unittest.skipUnless(SHEET.exists(), "needs the author's prices, see fetch.py")
class TheVideo(unittest.TestCase):
    def test_both_results_to_the_second_decimal(self):
        rows = pl.read_parquet(SHEET)
        video, corrected = (spreadsheet(rows, delay)["Strategy"] for delay in (-1, 0))
        self.assertEqual((round(video["total"] * 100, 2), round(video["drawdown"] * 100, 2)), (382.33, -11.42))
        self.assertEqual((round(corrected["total"] * 100, 2), round(corrected["drawdown"] * 100, 2)), (193.88, -18.04))


if __name__ == "__main__":
    unittest.main()
