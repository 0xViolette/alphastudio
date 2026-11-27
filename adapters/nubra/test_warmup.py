"""Offline checks of the warmup bar builder."""

import unittest
from datetime import datetime

from adapters.nubra.warmup import IST, build_bars, previous_monthly, roll_time, symbol


def at(day, hh, mm):
    return int(datetime(2026, 11, day, hh, mm, tzinfo=IST).timestamp())


class WarmupTest(unittest.TestCase):
    def test_symbol(self):
        self.assertEqual(symbol("20261229", 25400, "CE"), "NIFTY26DEC25400CE")
        self.assertEqual(symbol("20270125", 26000.0, "PE"), "NIFTY27JAN26000PE")

    def test_previous_monthly(self):
        self.assertEqual(previous_monthly("20261229"), "20261124")
        self.assertEqual(previous_monthly("20270125"), "20261229")
        # 24 Nov 2026 was a holiday: the expiry moved to Monday 23 Nov
        from datetime import date
        sessions = [date(2026, 11, d) for d in (19, 20, 23, 25, 26)]
        self.assertEqual(previous_monthly("20261229", sessions), "20261123")

    def test_bars_back_adjusted_across_the_roll(self):
        # index flat at 25010 (ATM 25000); the Nov pair's synthetic is 25010,
        # the Dec pair's 25130: a 120 gap at the 15:20 roll on 24 Nov
        minutes = [at(24, 15, 0) + 60 * i for i in range(30)] + [at(25, 9, 15) + 60 * i for i in range(15)]
        index = {m: 25010.0 for m in minutes}
        legs = {
            ("20261124", 25000, "CE"): {m: 110.0 for m in minutes if m <= roll_time("20261124")},
            ("20261124", 25000, "PE"): {m: 100.0 for m in minutes if m <= roll_time("20261124")},
            ("20261229", 25000, "CE"): {m: 330.0 for m in minutes},
            ("20261229", 25000, "PE"): {m: 200.0 for m in minutes},
        }
        bars, skipped = build_bars(index, legs, "20261229", "20261124")
        self.assertEqual(skipped, 0)
        self.assertEqual([b["t"] for b in bars], [at(24, 15, 30), at(25, 9, 30)])
        # every minute in Dec terms: 25010 + 120 before the roll, 25130 after
        for b in bars:
            self.assertEqual((b["o"], b["h"], b["l"], b["c"]), (25130.0,) * 4)

    def test_missing_leg_minute_uses_the_last_close(self):
        minutes = [at(25, 9, 15) + 60 * i for i in range(5)]
        index = {m: 25000.0 for m in minutes}
        legs = {
            ("20261229", 25000, "CE"): {minutes[0]: 300.0, minutes[3]: 310.0},
            ("20261229", 25000, "PE"): {m: 200.0 for m in minutes},
        }
        bars, skipped = build_bars(index, legs, "20261229", "20261124")
        self.assertEqual(skipped, 0)
        self.assertEqual((bars[0]["o"], bars[0]["h"], bars[0]["c"]), (25100.0, 25110.0, 25110.0))


if __name__ == "__main__":
    unittest.main()
