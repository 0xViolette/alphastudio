"""Accounts must appear only when they could have been read, and per-share figures must survive later splits."""

import unittest

import numpy as np
import polars as pl

from research.equities import accounts

CRORE = 1e9  # in paise


def statements(period, basis, ending, **lines):
    return [("X", "s", period, basis, ending, accounts.LINES[name], float(value)) for name, value in lines.items()]


def table(*rows):
    return pl.DataFrame([r for part in rows for r in part], orient="row",
                        schema=["key", "statement", "period", "basis", "ending", "label", "value"])


def years(*rows, lender=False):
    wide = accounts.wide(table(*rows), "annual").with_columns(financial=pl.lit(lender))
    return accounts.one_basis(accounts.yearly(wide))


class Timing(unittest.TestCase):
    days = np.arange("2019-04-01", "2021-12-31", dtype="datetime64[D]")

    def seen(self, period, ending, column="profit"):
        frame = accounts.wide(table(statements(period, "standalone", ending, profit=5, equity=50, sales=9)), period)
        got = accounts.daily(frame, [column], period, self.days, np.array(["X"]))[column][:, 0]
        return self.days[np.isfinite(got)]

    def test_march_accounts_are_known_from_july(self):
        seen = self.seen("annual", "201903")
        self.assertEqual(str(seen[0]), "2019-07-01")
        self.assertEqual(str(seen[-1]), "2020-08-03")  # and forgotten 400 days later

    def test_a_quarter_is_known_sixty_days_after_it_ends(self):
        self.assertEqual(str(self.seen("quarterly", "201912")[0]), "2020-02-29")

    def test_new_accounts_replace_old_ones(self):
        rows = [statements("annual", "standalone", e, profit=p, equity=50) for e, p in (("201903", 5), ("202003", 7))]
        frame = accounts.wide(table(*rows), "annual")
        got = accounts.daily(frame, ["profit"], "annual", self.days, np.array(["X"]))["profit"][:, 0]
        self.assertEqual(got[self.days == np.datetime64("2020-06-30")], 5)
        self.assertEqual(got[self.days == np.datetime64("2020-07-01")], 7)


class Signals(unittest.TestCase):
    def test_growth_compares_the_same_kind_of_accounts(self):
        got = years(statements("annual", "standalone", "201803", profit=10, equity=100),
                    statements("annual", "consolidated", "201903", profit=30, equity=200),
                    statements("annual", "standalone", "201903", profit=12, equity=110))
        last = got.row(-1, named=True)
        self.assertEqual((last["basis"], last["profit"]), ("consolidated", 30))
        self.assertIsNone(last["profit growth"])  # no consolidated accounts a year earlier

    def test_ratios_worked_by_hand(self):
        got = years(statements("annual", "standalone", "201803", profit=10, equity=100, sales=200, costs=160, block=50),
                    statements("annual", "standalone", "201903", profit=20, equity=120, sales=300, costs=225, block=70,
                               debt=30, before_tax=27, interest=3, operating=75, assets=250, cash_earned=45,
                               depreciation=10, eps=1000, cash=5)).row(-1, named=True)
        self.assertAlmostEqual(got["return on equity"], 20 / 120)
        self.assertAlmostEqual(got["return on capital"], 30 / 150)
        self.assertAlmostEqual(got["little debt"], -0.25)
        self.assertAlmostEqual(got["profit backed by cash"], 0.1)
        self.assertAlmostEqual(got["free_cash"], 45 - (20 + 10))
        self.assertAlmostEqual(got["profit growth"], 0.1)
        self.assertAlmostEqual(got["margin growth"], 0.25 - 0.20)
        self.assertAlmostEqual(got["owed"], 25)

    def test_a_lender_has_no_debt_or_capital_ratios(self):
        got = years(statements("annual", "standalone", "201903", profit=20, equity=120, before_tax=27, debt=900,
                               operating=75, assets=2500), lender=True).row(-1, named=True)
        self.assertIsNone(got["little debt"])
        self.assertIsNone(got["return on capital"])
        self.assertAlmostEqual(got["return on equity"], 20 / 120)

    def test_shares_come_from_profit_over_earnings_a_share(self):
        got = years(statements("annual", "standalone", "201503", profit=898 * CRORE, equity=4800 * CRORE, eps=17960))
        self.assertAlmostEqual(got["shares"][0] / 1e7, 5.0, places=2)


if __name__ == "__main__":
    unittest.main()
