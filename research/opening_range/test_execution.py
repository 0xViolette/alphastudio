"""Small synthetic tapes exercise execution without touching the research data."""

import unittest
from datetime import date

import numpy as np
import polars as pl

from research.opening_range import evaluate, overnight, tape, trades


class Intraday(unittest.TestCase):
    def setUp(self):
        self.o = np.full((1, 10), 100.0)
        self.c = self.o.copy()
        self.c[0, 4] = 101
        self.h = np.maximum(self.o, self.c)
        self.l = np.minimum(self.o, self.c)

    def run_trade(self, wait=1):
        return tape.breakout(self.o, self.h, self.l, self.c, np.array([10.0]), 5, wait=wait, exit_minute=9)

    def test_lookback(self):
        series = tape.before(np.array([7, 3, 20, np.nan, 4]), 2)
        np.testing.assert_allclose(series, [np.nan, np.nan, 5, 11.5, np.nan])

    def test_wait_doji_and_no_fill(self):
        self.h[0, 5] = 102
        self.assertEqual(self.run_trade(0)["enter"][0], 5)
        self.assertEqual(self.run_trade()["enter"][0], -1)
        self.c[0, 4] = 100
        self.assertEqual(self.run_trade(0)["enter"][0], -1)

    def test_both_levels_crossed(self):
        self.h[0, 6] = 103
        self.c[0, 6] = 102
        self.o[0, 7:] = self.l[0, 7:] = self.h[0, 7:] = self.c[0, 7:] = 104
        r = self.run_trade()
        self.assertEqual(r["entry"][0], 101)
        self.assertEqual(r["exit10"][0], 100)
        self.assertEqual(r["optimistic10"][0], 104)
        self.assertEqual(r["exit50"][0], 104)

    def test_long_gap(self):
        self.o[0, 6] = self.l[0, 6] = self.h[0, 6] = self.c[0, 6] = 105
        r = self.run_trade()
        self.assertEqual(r["entry"][0], 105)
        self.assertEqual(r["exit10"][0], 100)

    def test_short_gap(self):
        self.c[0, 4] = self.l[0, 4] = 99
        self.o[0, 6] = self.l[0, 6] = self.h[0, 6] = self.c[0, 6] = 97
        r = self.run_trade()
        self.assertEqual(r["side"][0], -1)
        self.assertEqual(r["entry"][0], 97)
        self.assertEqual(r["exit10"][0], 100)

    def test_rank_precedes_trigger(self):
        x = pl.DataFrame(
            {
                "symbol": ["A", "B"],
                "date": [date(2023, 2, 2)] * 2,
                "window": [5] * 2,
                "price": [101] * 2,
                "atr": [5] * 2,
                "rvol": [5.0, 4.0],
                "avgvol": [2e6] * 2,
                "fo": [True] * 2,
                "range": [1.0] * 2,
                "side": [1] * 2,
                "prev": [100] * 2,
                "trigger": [101] * 2,
                "enter": [-1, 6],
                "entry": [np.nan, 101.0],
                "exit10": [0.0, 105.0],
                "openvol": [40000] * 2,
            }
        )
        self.assertTrue(trades.simulate(x, trades.Setup(picks=1)).is_empty())
        t = trades.simulate(x, trades.Setup(picks=2, cap_open=0.005))
        self.assertEqual(t["qty"][0], 200)
        self.assertEqual(t["gross"][0], 800)
        self.assertAlmostEqual(t["slippage"][0], 20.6)

    def test_costs(self):
        self.assertAlmostEqual(trades.costs(1e5, 1e5), (40 + 6.34) * 1.18 + 25 + 3)
        self.assertAlmostEqual(trades.costs(1e5, 1e5, True), (40 + 6.34) * 1.18 + 200 + 15 + 15.34)


class Delivery(unittest.TestCase):
    def setUp(self):
        self.d = date(2023, 4, 10)
        self.row = pl.DataFrame(
            {
                "symbol": ["X"],
                "date": [self.d],
                "price": [200.0],
                "move": [0.07],
                "vol": [0.03],
                "relative": [4.0],
                "busy": [True],
                "entry": [214.0],
                "exit": [219.0],
                "close": [216.0],
                "signal": [214.0],
                "cap": [50_000],
                "exit_cap": [60_000],
                "nextopen": [217.0],
                "nextclose": [220.0],
            }
        )

    def test_missing_exit(self):
        t, _ = overnight.simulate(self.row.with_columns(exit=pl.lit(np.nan), exit_cap=pl.lit(0)))
        self.assertEqual(t.height, 1)
        self.assertTrue(t["bad_exit"][0])
        self.assertAlmostEqual(t["cover_or_sell"][0], 217 * 0.95)
        self.assertLess(t["net"][0], 0)

    def test_fill_size_and_calendar(self):
        t, _ = overnight.simulate(self.row)
        self.assertEqual(t["qty"][0], 500)
        p = evaluate.daily(t, [self.d, date(2023, 4, 11), date(2023, 4, 12)], True)
        self.assertAlmostEqual(p.strategy_pnl.sum(), t["net"][0])
        self.assertAlmostEqual(p.strategy_pnl.iloc[1] - p.strategy_pnl.iloc[0], 500)
        self.assertEqual(p.exposure.iloc[2], 0)

    def test_locked_or_unfilled(self):
        self.assertEqual(overnight.simulate(self.row.with_columns(move=pl.lit(0.1)))[1], 0)
        t, n = overnight.simulate(self.row.with_columns(cap=pl.lit(0)))
        self.assertEqual((len(t), n), (0, 1))
