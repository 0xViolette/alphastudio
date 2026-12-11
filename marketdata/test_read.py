"""Reading gives the days that can be trusted, each from the source that has it best, and says what it leaves out."""

import unittest
import warnings
from datetime import date

import polars as pl

from market.calendar import NSE, session_bar_end
from marketdata import check, read
from marketdata.contracts import Contract
from marketdata.test_check import CALL, DAY, FUTURE, FUTURES, NEXT, OPTIONS, SHARES, Library, bars, row
from marketdata.wanted import at


class Reading(Library):
    def bars(self, contract: Contract, size: str = "1m", since: date = DAY, until: date = NEXT, **more) -> pl.DataFrame:
        check.check(self.root)
        return read.bars(contract, since, until, size, root=self.root, **more)

    def test_prices_are_in_rupees_and_time_is_the_start_of_the_minute(self):
        self.official(row(DAY, CALL))
        self.save(OPTIONS, bars(CALL, DAY))
        found = self.bars(CALL)
        self.assertEqual(found.height, 375)
        self.assertEqual(found.row(60, named=True), {"time": int(at(DAY, 10)) + 15 * 60, "open": 100.0, "high": 110.0, "low": 100.0,
                                                     "close": 100.0, "volume": 100, "oi": None, "bid": None, "ask": None, "source": "fyers"})

    def test_a_day_that_failed_its_check_is_left_out_and_named(self):
        self.official(row(DAY, CALL), row(NEXT, CALL))
        self.save(OPTIONS, bars(CALL, DAY), bars(CALL, NEXT, high=10_500))
        with self.assertWarnsRegex(UserWarning, "NIFTY 20230629 18800 CE.*2023-06-28 differs"):
            found = self.bars(CALL)
        self.assertEqual(found["time"].max(), int(at(DAY, 15)) + 29 * 60)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            self.assertEqual(self.bars(CALL, everything=True).height, 750)

    def test_a_missing_day_is_named_too(self):
        self.official(row(DAY, CALL), row(NEXT, CALL))
        self.save(OPTIONS, bars(CALL, DAY))
        with self.assertWarnsRegex(UserWarning, "2023-06-28 missing"):
            self.bars(CALL)

    def test_each_day_comes_whole_from_the_source_that_has_it_best(self):
        self.official(row(DAY, CALL), row(NEXT, CALL))
        self.save(OPTIONS, bars(CALL, DAY), bars(CALL, NEXT))
        self.save(f"nse/options/1m/nubra/by-day/{DAY}.parquet", bars(CALL, DAY).with_columns(bid=pl.lit(9_995, pl.Int32)), broker="nubra")
        self.save(f"nse/options/1m/nubra/by-day/{NEXT}.parquet", bars(CALL, NEXT, minutes=range(300)), broker="nubra")
        found = self.bars(CALL).with_columns(day=pl.from_epoch(pl.col("time") + 19800).dt.date())
        self.assertEqual(found.group_by("day", "source").len().sort("day").rows(), [(DAY, "nubra", 375), (NEXT, "fyers", 375)])  # it has bid and ask

    def test_half_hours_are_the_ones_the_live_run_makes(self):
        self.official(row(DAY, CALL))
        self.save(OPTIONS, bars(CALL, DAY, minutes=[-1, *range(375)]))
        found = self.bars(CALL, "30m", everything=True)
        self.assertEqual(found.height, 13)
        self.assertEqual(found["volume"].to_list(), [1500] + [3000] * 12)
        self.assertEqual(found.select("high", "low").rows()[1:5], [(100.0, 100.0), (110.0, 100.0), (100.0, 100.0), (100.0, 90.0)])

    def test_a_bars_high_and_low_contain_its_open(self):
        self.official(row(DAY, CALL, high=12_000))
        self.save(OPTIONS, bars(CALL, DAY).with_columns(open=pl.when(pl.int_range(pl.len()) == 0).then(12_000).otherwise("open").cast(pl.Int32)))
        self.assertEqual(self.bars(CALL).row(0, named=True) | {"time": 0}, self.bars(CALL).row(1, named=True) | {"time": 0, "open": 120.0, "high": 120.0})

    def test_the_last_bar_runs_to_the_close_of_futures_and_options(self):
        for day, minutes in ((date(2026, 7, 31), 375), (date(2026, 8, 3), 385), (date(2026, 12, 7), 390)):
            with self.subTest(day=day):
                found = read.sized(bars(FUTURE, day, minutes=range(minutes)).with_columns(source=pl.lit("fyers")), 1800, NSE)
                self.assertEqual((found.height, found["volume"][-1]), (13, 100 * (minutes - 345)))
                self.assertEqual(session_bar_end(NSE, 1800, found["time"][-1]), at(day, 9) + (minutes + 15) * 60)

    def test_shares_are_as_they_traded_that_day_whatever_split_came_later(self):
        share, after = Contract("ETERNAL"), date(2023, 6, 29)
        self.official(row(DAY, Contract("ZOMATO"), volume=18_750, high=22_000, low=18_000), row(NEXT, share), row(after, share), segment="cash")
        self.save(SHARES, *(bars(share, day) for day in (DAY, NEXT, after)))
        found = self.bars(share, until=after)
        self.assertEqual((found["open"][0], found["volume"][0], found["open"][-1], found["volume"][-1]), (200.0, 50, 100.0, 100))

    def test_a_contract_is_found_by_its_last_expiry_in_the_files_of_its_days(self):
        moved = CALL._replace(expiry="20230628")
        future, moved_future = FUTURE, FUTURE._replace(expiry="20230628")
        self.official(row(DAY, CALL), row(DAY, future), row(NEXT, moved), row(NEXT, moved_future))
        self.save(f"nse/options/1m/nubra/by-day/{DAY}.parquet", bars(CALL, DAY), broker="nubra")
        self.save(f"nse/options/1m/nubra/by-day/{NEXT}.parquet", bars(moved, NEXT), broker="nubra")
        self.assertEqual(self.bars(moved).height, 750)

    def test_what_was_never_saved_is_an_empty_table(self):
        self.official(row(DAY, FUTURE))
        self.save(FUTURES, bars(FUTURE, DAY))
        self.assertEqual(self.bars(CALL).height, 0)

    def test_incomplete_are_the_days_no_source_has_whole(self):
        self.official(row(DAY, CALL), row(NEXT, CALL))
        self.save(OPTIONS, bars(CALL, DAY, high=10_500), bars(CALL, NEXT, high=10_500))
        self.save(f"nse/options/1m/nubra/by-day/{DAY}.parquet", bars(CALL, DAY), broker="nubra")
        check.check(self.root)
        self.assertEqual(read.incomplete("nse", "options", root=self.root).select("day", "status").rows(), [(NEXT, "differs")])


if __name__ == "__main__":
    unittest.main()
