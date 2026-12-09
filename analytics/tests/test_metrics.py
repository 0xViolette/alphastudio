import unittest

from analytics.ledger import replay
from analytics.metrics import analyze, cagr_of, geometric_growth

from .fixtures import account_bars


class PerformanceCharacterizationTests(unittest.TestCase):
    def test_first_session_accounting_and_source_benchmark(self):
        bars = account_bars()
        benchmark = [10_000 * bar.close / bars[0].close for bar in bars]
        result = analyze(
            bars,
            initial=10_000,
            strategy="fixture",
            data="fixture.csv",
            cost_model="fixture costs",
            benchmark_equity=benchmark,
        )
        values = result.metrics
        self.assertEqual(result.day_equity, [11975, 11460])
        self.assertEqual(result.returns[0], 0.1975)
        self.assertAlmostEqual(result.returns[1], 11460 / 11975 - 1)
        self.assertEqual(values["final"], 11460)
        self.assertAlmostEqual(values["total"], 0.146)
        self.assertEqual(values["total_fees"], 40)
        self.assertEqual(values["n_trades"], 3)
        self.assertEqual(values["exposure"], 0.8)
        self.assertEqual(values["maxdd"], -1510)
        self.assertAlmostEqual(values["maxdd_pct"], -1510 / 11975)
        self.assertAlmostEqual(values["monthly"][(2024, 1)], 0.146)
        self.assertAlmostEqual(values["annual"][2024], 0.146)
        self.assertEqual(values["monthly_points"][(2024, 1)], 15)
        self.assertEqual(result.benchmark_equity, benchmark)
        self.assertIsNotNone(values["bench"])

    def test_trade_and_period_statistics_remain_distinct(self):
        bars = account_bars()
        result = analyze(
            bars,
            account=replay(bars, 10_000),
            initial=10_000,
            strategy="fixture",
            data="fixture.csv",
            cost_model="fixture costs",
        )
        self.assertEqual(result.metrics["trades"]["n"], 3)
        self.assertAlmostEqual(result.metrics["trades"]["win_rate"], 2 / 3)
        self.assertEqual(result.metrics["pos_days"], 1)
        self.assertEqual(result.metrics["n_days"], 2)


if __name__ == "__main__":
    unittest.main()


class CagrTests(unittest.TestCase):
    def test_a_balance_at_or_below_zero_is_a_total_loss(self):
        self.assertAlmostEqual(cagr_of(121.0, 100.0, 2.0), 0.1)
        self.assertEqual(cagr_of(-5.0, 100.0, 2.0), -1.0)
        self.assertEqual(cagr_of(0.0, 100.0, 2.0), -1.0)


class GeometricGrowthTests(unittest.TestCase):
    def test_compounded_mean_and_total_loss(self):
        self.assertAlmostEqual(geometric_growth([0.1, -0.1]), 0.99 ** 0.5 - 1)
        self.assertAlmostEqual(geometric_growth([0.21, 0.0]), 0.1)
        self.assertEqual(geometric_growth([0.5, -1.0]), -1.0)
        self.assertEqual(geometric_growth([]), 0.0)

    def test_each_trade_is_sized_against_equity_before_entry(self):
        bars = account_bars()
        result = analyze(bars, initial=10_000, strategy="f", data="f", cost_model="f")
        # trades 1 and 2 split the 200 bought on bar 0 (equity before: 10,000);
        # trade 3 is the short entered on bar 2, after bar 1 closed at 11,975
        hprs = (1 + 985 / 10_000) * (1 - 515 / 10_000) * (1 + 990 / 11_975)
        self.assertAlmostEqual(result.metrics["trade_growth"], hprs ** (1 / 3) - 1)
