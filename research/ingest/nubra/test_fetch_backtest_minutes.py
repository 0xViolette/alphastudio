import unittest

import polars as pl

from market import calendar as cal
from research.ingest.nubra.fetch_backtest_minutes import fetch_day, months_held, splice

def day(yyyymmdd: str) -> int:
    return cal.day_of_date(yyyymmdd)

class FetchBacktestMinutes(unittest.TestCase):
    def test_month_one_is_held_through_its_expiry_day(self):
        self.assertEqual(months_held(day("20261124")), ("20261124", "20261229"))
        self.assertEqual(months_held(day("20261125")), ("20261229", "20270126"))
        self.assertEqual(months_held(day("20261218")), ("20261229", "20270126"))

    def test_each_minute_takes_the_strike_nearest_the_index_close(self):
        t = cal.at(day("20261210"), cal.hm(9, 15))
        index = [(t, 25990.0, 26010.0, 25980.0, 26024.0), (t + 60, 26024.0, 26030.0, 26020.0, 26026.0)]
        asked = []

        def fetch(kind, symbols, since, until):
            asked.append((kind, tuple(symbols)))
            if kind == "INDEX":
                return {"NIFTY": index}
            return {s: [(t, 1.0, 2.0, 0.5, 1.5), (t + 60, 1.5, 2.5, 1.0, 2.0)] for s in symbols}

        index_rows, option_rows = fetch_day(fetch, day("20261210"))

        self.assertEqual([r["close"] for r in index_rows], [26024.0, 26026.0])
        self.assertEqual({(r["time"], r["strike"]) for r in option_rows}, {(t, 26000.0), (t + 60, 26050.0)})
        self.assertEqual({(r["month"], r["right"]) for r in option_rows}, {(1, "call"), (1, "put"), (2, "call"), (2, "put")})
        self.assertIn("NIFTY27JAN26050PE", {s for kind, symbols in asked for s in symbols})

    def test_a_day_without_index_minutes_is_shut(self):
        self.assertEqual(fetch_day(lambda *_: {}, day("20261124")), ([], []))

    def test_splice_replaces_rows_from_since(self):
        old = pl.DataFrame({"time": [1, 2, 3], "close": [1.0, 2.0, 3.0]})
        new = [{"time": 2, "close": 20.0}, {"time": 4, "close": 40.0}]
        self.assertEqual(splice(old, new, 2).rows(), [(1, 1.0), (2, 20.0), (4, 40.0)])
