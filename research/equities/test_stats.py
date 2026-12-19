import unittest

import numpy as np

from research.equities import signals, stats


class Statistics(unittest.TestCase):
    def test_a_steady_return(self):
        days = np.arange("2020-01-01", "2020-12-31", dtype="datetime64[D]")[:252]
        got = stats.performance(np.full(252, 0.001) + np.tile([1e-9, -1e-9], 126), np.zeros(252), days)
        self.assertAlmostEqual(got["cagr"], 1.001 ** 252 - 1, places=6)
        self.assertEqual(got["drawdown"], 0.0)

    def test_drawdown_counts_a_loss_on_the_first_day(self):
        np.testing.assert_allclose(stats.drawdown(np.array([-0.1, 0.0, 0.2, -0.5])), [-0.1, -0.1, 0, -0.5])

    def test_months_compound(self):
        days = np.array(["2020-01-30", "2020-01-31", "2020-02-03"], "datetime64[D]")
        months, total = stats.periods(np.array([0.1, 0.1, -0.5]), days, "M")
        self.assertEqual(len(months), 2)
        np.testing.assert_allclose(total, [0.21, -0.5])

    def test_regression_finds_the_coefficients(self):
        x = np.random.default_rng(1).normal(size=(500, 2))
        got, t = stats.regression(0.5 + x @ np.array([2.0, -1.0]) + np.random.default_rng(2).normal(size=500) * 0.1, x)
        np.testing.assert_allclose(got, [0.5, 2, -1], atol=0.02)
        self.assertGreater(t[0], 50)

    def test_noise_has_no_t_statistic_and_the_bootstrap_keeps_its_mean(self):
        noise = np.random.default_rng(3).normal(size=(4000, 1))
        self.assertLess(abs(stats.regression(noise[:, 0])[1][0]), 2.5)
        again = stats.resampled(noise, times=200)
        self.assertEqual(again.shape, (200, 4000, 1))
        self.assertLess(abs(again.mean() - noise.mean()), 0.02)

    def test_more_trials_make_the_same_sharpe_less_convincing(self):
        r = np.random.default_rng(4).normal(0.0006, 0.01, 2500)
        self.assertGreater(stats.chance_of_skill(r, 2), stats.chance_of_skill(r, 200))

    def test_the_best_of_many_worthless_series_looks_like_luck(self):
        tries = np.random.default_rng(5).normal(0, 0.01, (100, 2500))
        best = max(tries, key=lambda r: r.mean() / r.std())
        self.assertGreater(stats.chance_of_skill(best, 2), 0.9)
        self.assertLess(stats.chance_of_skill(best, 100), 0.8)

    def test_a_fall_runs_from_the_peak_to_the_low(self):
        self.assertEqual(stats.falls(np.array([0.1, -0.1, -0.1, 0.05, -0.1, 0.5, -0.05])), [(1, 4)])

    def test_tax_is_paid_on_gains_after_earlier_losses(self):
        days = np.array(["2020-05-01", "2021-05-01"], "datetime64[D]")
        whole = lambda *r: (1 + stats.after_tax(np.array(r), days)) ** (2 / stats.YEAR)  # noqa: E731
        self.assertAlmostEqual(whole(0.10, 0.0), 1.08)
        self.assertAlmostEqual(whole(-0.10, 0.10 / 0.9), 1.0)  # won back the loss: nothing to tax
        self.assertAlmostEqual(whole(-0.10, 0.20 / 0.9), 1.08)

    def test_quarters_are_sorted_by_what_the_index_did(self):
        days = np.array(["2020-01-10", "2020-04-10", "2020-07-10"], "datetime64[D]")
        got = stats.market_states(np.array([0.10, 0.01, -0.10]), days)
        self.assertEqual([got[k].tolist().index(True) for k in ("up over 5%", "within 5%", "down over 5%")], [0, 1, 2])


class Percentiles(unittest.TestCase):
    def test_only_members_with_a_signal_are_ranked(self):
        got = signals.percentile(np.array([[3.0, 1.0, np.nan, 2.0, 9.0]]), np.array([[1, 1, 1, 1, 0]], bool))
        np.testing.assert_allclose(got, [[1.0, 0.0, np.nan, 0.5, np.nan]])

    def test_equal_values_share_a_rank_whatever_their_order(self):
        signal, member = np.array([[0.0, 5.0, 0.0, 3.0, 0.0]]), np.ones((1, 5), bool)
        np.testing.assert_allclose(signals.percentile(signal, member), [[0.25, 1, 0.25, 0.75, 0.25]])

    def test_a_signal_in_its_sector_has_no_sector_average(self):
        class F: sector = np.array([0, 0, 1, 1])  # noqa: E701
        x, member = np.array([[1.0, 3.0, 10.0, 30.0]]), np.ones((1, 4), bool)
        np.testing.assert_allclose(signals.in_sector(lambda f, m: x)(F, member), [[-1, 1, -10, 10]])


if __name__ == "__main__":
    unittest.main()
