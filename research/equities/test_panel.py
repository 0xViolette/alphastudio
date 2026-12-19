"""Hand-worked cases for the traps in the raw daily files."""

import unittest
from datetime import date, timedelta

import numpy as np
import polars as pl

from research.equities import panel

START = date(2020, 1, 1)


def candles(rows, key="A", adj=None, start=0):
    """Rows of (open, average, close); 100 shares trade a day."""
    return pl.DataFrame({
        "date": [START + timedelta(start + i) for i in range(len(rows))], "key": [key] * len(rows),
        "open": [float(o) for o, _, _ in rows], "close": [float(c) for _, _, c in rows], "volume": [100] * len(rows),
        "turnover": [100.0 * a for _, a, _ in rows], "adj_factor": [float(x) for x in adj or [1] * len(rows)]})


def actions(*rows):
    return pl.DataFrame([dict(zip(("key", "ex_date", "type", "amount", "purpose"), r)) for r in rows],
                        schema={"key": pl.String, "ex_date": pl.Date, "type": pl.String, "amount": pl.Float64,
                                "purpose": pl.String})


def second_day(frame, *events):
    row = panel.daily_returns(frame, actions(*events)).row(1, named=True)
    return row["to_trade"], row["after"], (1 + row["to_trade"]) * (1 + row["after"]) - 1


class DailyReturns(unittest.TestCase):
    day = START + timedelta(1)

    def test_an_ordinary_day_splits_at_the_average_price(self):
        to_trade, after, whole = second_day(candles([(100, 100, 100), (101, 102, 104)]))
        self.assertAlmostEqual(to_trade, 0.02)
        self.assertAlmostEqual(after, 104 / 102 - 1)
        self.assertAlmostEqual(whole, 0.04)

    def test_a_split_is_not_a_loss(self):
        *_, whole = second_day(candles([(100, 100, 100), (50, 51, 52)], adj=[2, 1]))
        self.assertAlmostEqual(whole, 0.04)

    def test_a_dividend_is_earned(self):
        *_, whole = second_day(candles([(100, 100, 100), (97, 97, 97)]), ("A", self.day, "DIVIDEND", 3.0, "Div Rs 3"))
        self.assertAlmostEqual(whole, 0.0)

    def test_a_percent_dividend_is_not_taken_as_rupees(self):
        *_, whole = second_day(candles([(20, 20, 20), (20, 20, 20)]), ("A", self.day, "DIVIDEND", 150.0, "Dividend-150%"))
        self.assertAlmostEqual(whole, panel.PERCENT_DIVIDEND)

    def test_a_huge_dividend_counts_only_if_the_price_fell(self):
        paid = ("A", self.day, "DIVIDEND", 974.0, "Interim Dividend - Rs 974")
        self.assertAlmostEqual(second_day(candles([(985, 985, 985), (12, 12, 12)]), paid)[2], 986 / 985 - 1, places=4)
        self.assertAlmostEqual(second_day(candles([(985, 985, 985), (980, 985, 985)]), paid)[2], 0.0)

    def test_a_spin_off_is_not_a_loss_but_a_crash_is(self):
        spin_off = candles([(100, 100, 100), (40, 40, 42)])
        self.assertAlmostEqual(second_day(spin_off)[2], 0.05)
        crash = candles([(179, 179, 179), (179, 90, 40)])  # Satyam: opened level, fell through the day
        self.assertAlmostEqual(second_day(crash)[2], 40 / 179 - 1)
        at_the_limit = candles([(100, 100, 100), (80, 80, 80)])  # Paytm: opened at the 20% limit
        self.assertAlmostEqual(second_day(at_the_limit)[2], -0.2)

    def test_a_listed_scheme_with_a_small_gap_is_not_a_loss(self):
        frame = candles([(100, 100, 100), (92, 92, 92)])
        self.assertAlmostEqual(second_day(frame, ("A", self.day, "SCHEME", None, "Demerger"))[2], 0.0)
        self.assertAlmostEqual(second_day(frame)[2], -0.08)


class Renames(unittest.TestCase):
    def frame(self, new_prev=52.0):
        old = candles([(100, 100, 100), (50, 50, 52)], key="OLD", adj=[2, 1]).with_columns(prev_close=pl.lit(99.0))
        new = candles([(52, 52, 53), (26, 26, 26)], key="NEW", adj=[2, 1], start=2).with_columns(prev_close=pl.lit(new_prev))
        return pl.concat([old, new])

    def test_a_new_symbol_that_carries_on_the_price_is_the_same_company(self):
        self.assertEqual(panel.renames(self.frame()), {"OLD": "NEW"})
        self.assertEqual(panel.renames(self.frame(new_prev=70.0)), {})

    def test_split_factors_carry_back_through_a_rename(self):
        frame = self.frame()
        whole = panel.joined(frame.drop("prev_close"), panel.renames(frame))
        self.assertEqual(whole["key"].unique().to_list(), ["NEW"])
        self.assertEqual((whole["close"] / whole["adj_factor"]).to_list(), [25.0, 26.0, 26.5, 26.0])


class Arrays(unittest.TestCase):
    def test_a_day_without_a_trade_keeps_the_last_price_and_earns_nothing(self):
        frame = pl.concat([candles([(10, 10, 10), (12, 12, 12)], key="A"), candles([(5, 5, 5)] * 3, key="B")])
        frame = frame.filter(~((pl.col("key") == "B") & (pl.col("date") == START + timedelta(1)))).with_columns(
            high=pl.col("close") + 1, low=pl.col("close"), series=pl.lit("EQ")).sort("key", "date")
        got = panel.arrays(panel.daily_returns(frame, actions()), lambda keys: np.zeros(len(keys), np.int8))
        self.assertEqual(got.price[:, 1].tolist(), [5, 5, 5])
        self.assertEqual((got.value[1, 1], got.can_trade[1, 1], got.to_trade[1, 1]), (0, False, 0))
        self.assertEqual(got.last.tolist(), [1, 2])
        self.assertAlmostEqual(float(got.total[-1, 0]), 1.2, places=5)


if __name__ == "__main__":
    unittest.main()
