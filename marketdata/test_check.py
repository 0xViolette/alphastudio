"""Every contract-day of every saved file is held against the exchange's own row for it."""

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import polars as pl

from marketdata import catalogue, check, fetch, files, official
from marketdata.contracts import Contract
from marketdata.wanted import at

DAY, NEXT = date(2023, 6, 27), date(2023, 6, 28)
CALL, FUTURE = Contract("NIFTY", "20230629", 1_880_000, "CE"), Contract("NIFTY", "20230629")
OPTIONS, FUTURES = "nse/options/1m/fyers/by-expiry/NIFTY/20230629.parquet", "nse/futures/1m/fyers/by-expiry/NIFTY/20230629.parquet"
SHARES = "nse/shares/1m/fyers/by-quarter/2023Q2.parquet"


def bars(contract: Contract, day: date, volume: int = 100, minutes: range = range(375), **changes: int) -> pl.DataFrame:
    """A day of minutes from 09:15, all at 100 rupees but for a high of 110 at 10:15 and a low of 90 at 11:15."""
    first = int(at(day, 9)) + 15 * 60
    rows = pl.DataFrame({"time": [first + 60 * m for m in minutes]}).with_columns(
        **{name: pl.lit(10_000) for name in ("open", "close")}, volume=pl.lit(volume), oi=pl.lit(None), bid=pl.lit(None), ask=pl.lit(None),
        high=pl.when(pl.col("time") == first + 3600).then(changes.get("high", 11_000)).otherwise(10_000),
        low=pl.when(pl.col("time") == first + 7200).then(changes.get("low", 9_000)).otherwise(10_000),
        **{name: pl.lit(value) for name, value in zip(files.CONTRACT, contract)})
    return rows.select(*files.SCHEMA).cast(files.SCHEMA)


def row(day: date, contract: Contract, volume: int = 37_500, high: int | None = 11_000, low: int | None = 9_000, **more) -> dict:
    """The exchange's row for a day of [bars]."""
    kind = "options" if contract.right else "futures" if contract.expiry else "shares"
    return dict.fromkeys(official.DAILY) | contract._asdict() | {"day": day, "kind": kind, "high": high, "low": low, "volume": volume} | (
        {"lot": 1} if contract.expiry else {"trades": 37_500, "isin": "A1", "series": "EQ"}) | more


class Library(unittest.TestCase):
    """A library in a folder of its own, with the exchange's rows and a broker's files put in by the test."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def official(self, *rows: dict, segment: str = "fo") -> None:
        """The exchange's daily table of June 2023, built from files of both days."""
        path = catalogue.daily_path(self.root, "nse", segment, "2023-06")
        path.parent.mkdir(parents=True, exist_ok=True)
        table = pl.DataFrame(list(rows), schema=official.DAILY)
        table.write_parquet(path, metadata={"days": f"{DAY} {NEXT}"})
        if segment == "fo":
            listed = catalogue.contracts("nse", table).select(pl.lit("nse").alias("exchange"), pl.all())
            (self.root / "catalogue").mkdir(exist_ok=True)
            listed.write_parquet(self.root / "catalogue" / "contracts.parquet")

    def save(self, path: str, *pieces: pl.DataFrame, empty: tuple[Contract, ...] = (), broker: str = "fyers") -> None:
        rows = pl.concat([pl.DataFrame(schema=files.SCHEMA), *pieces])
        checksum = files.write([rows.sort(*files.CONTRACT, "time")], self.root / path, {})
        with fetch.appending(fetch.record_path(self.root, broker)) as add:
            add({"file": path, "sha256": checksum, "rows": rows.height, "empty": [str(contract) for contract in empty]})


class Checking(Library):
    def found(self) -> list[tuple]:
        check.check(self.root)
        return check.coverage(self.root).sort("day", *files.CONTRACT).select("day", "status").collect().rows()

    def one(self) -> dict:
        check.check(self.root)
        return check.coverage(self.root).collect().row(0, named=True)

    def test_bars_that_make_the_exchanges_day_are_complete(self):
        self.official(row(DAY, CALL))
        self.save(OPTIONS, bars(CALL, DAY))
        self.assertEqual(self.found(), [(DAY, "complete")])
        self.assertEqual([self.one()[name] for name in ("exchange", "kind", "bars", "source")], ["nse", "options", "1m", "fyers"])

    def test_a_day_the_exchange_has_and_the_broker_has_not_is_missing(self):
        self.official(row(DAY, CALL), row(NEXT, CALL))
        self.save(OPTIONS, bars(CALL, DAY))
        self.assertEqual(self.found(), [(DAY, "complete"), (NEXT, "missing")])

    def test_a_contract_without_any_answer_is_missing(self):
        put = CALL._replace(right="PE")
        self.official(row(DAY, CALL), row(DAY, put))
        self.save(OPTIONS, bars(CALL, DAY), empty=(put,))
        self.assertEqual(self.found(), [(DAY, "complete"), (DAY, "missing")])

    def test_a_wrong_high_or_low_differs(self):
        self.official(row(DAY, CALL))
        for wrong in ({"high": 10_500}, {"low": 9_500}, {"high": 11_500}):
            with self.subTest(wrong):
                self.save(OPTIONS, bars(CALL, DAY, **wrong))
                self.assertEqual(self.found(), [(DAY, "differs")])

    def test_a_missing_hour_of_an_option_shows_in_its_volume(self):
        self.official(row(DAY, CALL))
        self.save(OPTIONS, bars(CALL, DAY, minutes=range(315)))
        self.assertEqual(self.found(), [(DAY, "differs")])

    def test_one_unit_of_volume_too_many_is_how_fyers_counts(self):
        self.official(row(DAY, CALL, volume=24))
        self.save(OPTIONS, bars(CALL, DAY, volume=1, minutes=range(60, 121, 60)), bars(CALL, DAY, volume=23, minutes=range(200, 201)))
        self.assertEqual(self.found(), [(DAY, "complete")])

    def test_a_futures_volume_may_lack_the_spread_orders_but_not_exceed_the_exchanges(self):
        self.official(row(DAY, FUTURE, volume=90_000), row(NEXT, FUTURE, volume=30_000))
        self.save(FUTURES, bars(FUTURE, DAY), bars(FUTURE, NEXT))
        self.assertEqual(self.found(), [(DAY, "complete"), (NEXT, "differs")])

    def test_a_hole_in_a_busy_future_is_noticed_by_its_length(self):
        self.official(row(DAY, FUTURE, volume=90_000), row(NEXT, FUTURE, volume=90_000))
        self.save(FUTURES, bars(FUTURE, DAY, minutes=[*range(200), *range(215, 375)]), bars(FUTURE, NEXT, minutes=[*range(200), *range(203, 375)]))
        self.assertEqual(self.found(), [(DAY, "differs"), (NEXT, "complete")])

    def test_a_future_that_trades_little_may_have_long_gaps(self):
        self.official(row(DAY, FUTURE, volume=7))
        self.save(FUTURES, bars(FUTURE, DAY, volume=1, minutes=range(0, 375, 60)))
        self.assertEqual(self.found(), [(DAY, "complete")])

    def test_an_outage_is_a_hole_though_the_bar_after_it_has_all_the_volume(self):
        self.official(row(DAY, CALL, volume=36_500))  # a feed counts the day's volume, so nothing of it is lost
        after = int(at(DAY, 9)) + (15 + 215) * 60
        volume = pl.when(pl.col("time") == after).then(600).otherwise(100).cast(pl.Int64)  # less than usual, as at noon
        self.save(OPTIONS, bars(CALL, DAY, minutes=[*range(200), *range(215, 375)]).with_columns(volume=volume))
        self.assertEqual(self.found(), [(DAY, "differs")])

    def test_a_long_gap_is_an_outage_whatever_the_bar_after_it_has(self):
        share = Contract("JINDALSTEL")
        self.official(row(DAY, share, volume=34_500, trades=3_450), segment="cash")
        self.save(SHARES, bars(share, DAY, minutes=[*range(200), *range(230, 375)]))
        self.assertEqual(self.found(), [(DAY, "differs")])

    def test_a_large_trade_after_a_pause_is_no_outage_at_the_open_or_in_a_thin_contract(self):
        thin = CALL._replace(strike=2_500_000)
        self.official(row(DAY, CALL, volume=40_000), row(DAY, thin, volume=3_600))
        def first(minute: int, volume: int) -> pl.Expr:
            return pl.when(pl.col("time") == int(at(DAY, 9)) + (15 + minute) * 60).then(volume).otherwise(100).cast(pl.Int64)
        self.save(OPTIONS, bars(CALL, DAY, minutes=[-7, *range(375)]).with_columns(volume=first(0, 2_500)),
                  bars(thin, DAY, minutes=[0, 2, 30, 60, 61, 90, 120, 130, 150]).with_columns(volume=first(130, 2_800)))
        self.assertEqual(self.found(), [(DAY, "complete")] * 2)

    def test_a_quiet_spell_is_no_hole_when_the_volume_is_all_there(self):
        self.official(row(DAY, CALL, volume=36_000))
        self.save(OPTIONS, bars(CALL, DAY, minutes=[*range(200), *range(215, 375)]))
        self.assertEqual(self.found(), [(DAY, "complete")])

    def test_minutes_of_the_index_from_before_the_session_do_not_make_it_longer(self):
        self.official(row(DAY, FUTURE, volume=90_000))
        self.save("nse/index/1m/nubra/by-day/2023-06-27.parquet", bars(Contract("NIFTY"), DAY, minutes=range(-25, 405)), broker="nubra")
        self.save(FUTURES, bars(FUTURE, DAY))
        check.check(self.root)
        self.assertEqual(check.coverage(self.root).filter(pl.col("kind") == "futures").select("status", "hole").collect().rows(), [("complete", 0)])

    def test_the_quiet_before_the_open_and_the_closing_auction_is_no_hole(self):
        self.official(row(DAY, FUTURE, volume=90_000))
        self.save(FUTURES, bars(FUTURE, DAY, minutes=[-7, *range(375), 383]))  # 09:08 and 15:38
        self.assertEqual((self.one()["status"], self.one()["hole"]), ("complete", 0))

    def test_the_evening_session_of_diwali_is_an_hour_long(self):
        self.official(row(DAY, FUTURE, volume=90_000), row(NEXT, FUTURE, volume=90_000))
        evening = range(540, 600)  # from 18:15
        self.save("nse/index/1m/fyers/by-quarter/2023Q2.parquet", *(bars(Contract("NIFTY"), day, minutes=evening) for day in (DAY, NEXT)))
        busy = [bars(FUTURE, day, minutes=minutes).with_columns(high=pl.lit(11_000, pl.Int32), low=pl.lit(9_000, pl.Int32))
                for day, minutes in ((DAY, evening), (NEXT, range(540, 580)))]
        self.save(FUTURES, *busy)
        check.check(self.root)
        futures = check.coverage(self.root).filter(pl.col("kind") == "futures").sort("day")
        self.assertEqual(futures.select("status", "hole").collect().rows(), [("complete", 0), ("differs", 20)])

    def test_a_missing_start_or_end_is_a_hole_by_the_minutes_of_the_index(self):
        self.official(row(DAY, FUTURE), row(NEXT, FUTURE))
        self.save("nse/index/1m/fyers/by-quarter/2023Q2.parquet", bars(Contract("NIFTY"), DAY), bars(Contract("NIFTY"), NEXT))
        self.save(FUTURES, bars(FUTURE, DAY, minutes=range(30, 375)), bars(FUTURE, NEXT, minutes=range(345)))
        check.check(self.root)
        futures = check.coverage(self.root).filter(pl.col("kind") == "futures").collect()
        self.assertEqual(futures.sort("day").select("status", "hole").rows(), [("differs", 30), ("differs", 30)])

    def test_a_share_adjusted_for_a_split_is_complete_and_the_ratio_is_kept(self):
        share = Contract("TECHM")
        self.official(row(DAY, share, volume=18_750, high=22_000, low=18_000), segment="cash")
        self.save(SHARES, bars(share, DAY))
        self.assertEqual((self.one()["status"], self.one()["ratio"]), ("complete", 2.0))

    def test_the_ratio_is_that_of_the_days_around_so_one_wrong_low_shows(self):
        share, days = Contract("TECHM"), [date(2023, 6, day) for day in (19, 20, 21, 22, 23, 26)]
        split = [2.0] * 4 + [1.0] * 2
        self.official(*(row(day, share, volume=int(37_500 / by), high=int(11_000 * by), low=int(9_000 * by)) for day, by in zip(days, split)), segment="cash")
        self.save(SHARES, *(bars(share, day, low=9_100 if day == days[2] else 9_000) for day in days))
        check.check(self.root)
        found = check.coverage(self.root).sort("day").select("status", "ratio").collect().rows()
        self.assertEqual(found, [("complete", 2.0), ("complete", 2.0), ("differs", 2.0), ("complete", 2.0), ("complete", 1.0), ("complete", 1.0)])

    def test_a_demerger_changes_the_prices_and_not_the_volume(self):
        share, days = Contract("BHARTIARTL"), [date(2023, 6, day) for day in (19, 20, 21, 22, 23)]
        self.official(*(row(day, share, volume=18_750, high=24_200, low=19_800) for day in days), segment="cash")  # a split too
        self.save(SHARES, *(bars(share, day, volume=60 if day == days[1] else 100) for day in days))
        check.check(self.root)
        found = check.coverage(self.root).sort("day").select("status", "ratio", "volume_ratio").collect()
        self.assertEqual(found["status"].to_list(), ["complete", "differs", "complete", "complete", "complete"])
        self.assertEqual({(round(ratio, 4), volume) for ratio, volume in found.select("ratio", "volume_ratio").iter_rows()}, {(2.2, 2.0)})

    def test_a_split_does_not_undo_itself_the_next_day(self):
        share, days = Contract("TECHM"), [date(2023, 6, day) for day in (19, 20, 21, 22, 23)]
        self.official(*(row(day, share) for day in days), segment="cash")
        self.save(SHARES, *(bars(share, day, high=12_000 if day == days[2] else 11_000) for day in days))
        check.check(self.root)
        found = check.coverage(self.root).sort("day").select("status", "ratio").collect().rows()
        self.assertEqual(found, [(status, 1.0) for status in ("complete", "complete", "differs", "complete", "complete")])

    def test_a_small_adjustment_of_many_days_is_one(self):
        share, days = Contract("GRASIM"), [date(2023, 6, day) for day in (19, 20, 21, 22, 23)]
        self.official(*(row(day, share, high=11_044, low=9_036) for day in days), segment="cash")
        self.save(SHARES, *(bars(share, day) for day in days))
        self.assertEqual({status for _, status in self.found()}, {"complete"})
        self.assertAlmostEqual(self.one()["ratio"], 1.004, 6)

    def test_a_single_day_a_little_off_is_not_taken_for_a_split(self):
        share = Contract("TECHM")
        self.official(row(DAY, share), segment="cash")
        self.save(SHARES, bars(share, DAY, low=9_050))
        self.assertEqual((self.one()["status"], self.one()["ratio"]), ("differs", 1.0))

    def test_a_share_is_held_against_the_rows_of_its_old_name(self):
        self.official(row(DAY, Contract("ZOMATO")), row(NEXT, Contract("ETERNAL")), segment="cash")
        self.save(SHARES, bars(Contract("ETERNAL"), DAY), bars(Contract("ETERNAL"), NEXT))
        self.assertEqual(self.found(), [(DAY, "complete"), (NEXT, "complete")])

    def test_a_contract_whose_expiry_was_moved_is_held_against_the_rows_of_both_dates(self):
        moved = CALL._replace(expiry="20230628")
        future, moved_future = CALL._replace(strike=None, right=None), moved._replace(strike=None, right=None)
        self.official(row(DAY, CALL), row(DAY, future), row(NEXT, moved), row(NEXT, moved_future))
        self.save(OPTIONS.replace("20230629", "20230628"), bars(moved, DAY), bars(moved, NEXT))
        self.assertEqual(self.found(), [(DAY, "complete"), (NEXT, "complete")])

    def test_without_the_exchanges_file_a_day_is_unchecked(self):
        self.official(row(DAY, CALL))
        self.save(OPTIONS, bars(CALL, DAY), bars(CALL, NEXT + timedelta(days=1)))
        self.assertEqual(self.found(), [(DAY, "complete"), (NEXT + timedelta(days=1), "unchecked")])

    def test_mcx_is_unchecked_as_its_site_gives_no_files(self):
        self.save(f"mcx/futures/1m/nubra/by-day/{DAY}.parquet", bars(Contract("GOLD", "20230804"), DAY), broker="nubra")
        self.assertEqual(self.found(), [(DAY, "unchecked")])

    def test_an_index_is_unchecked_as_the_exchanges_files_lack_it(self):
        self.save("nse/index/1m/fyers/by-quarter/2023Q2.parquet", bars(Contract("NIFTY"), DAY))
        self.assertEqual(self.found(), [(DAY, "unchecked")])

    def test_bars_on_a_day_the_exchange_saw_no_trade_differ(self):
        self.official(row(DAY, CALL))
        self.save(OPTIONS, bars(CALL, DAY), bars(CALL, NEXT))
        self.assertEqual(self.found(), [(DAY, "complete"), (NEXT, "differs")])

    def test_quotes_without_a_trade_are_no_day(self):
        self.official(row(DAY, CALL))
        self.save(OPTIONS, bars(CALL, DAY), bars(CALL, NEXT, volume=0))
        self.assertEqual(self.found(), [(DAY, "complete")])

    def test_a_future_that_traded_only_in_spread_orders_is_not_missing(self):
        self.official(row(DAY, FUTURE), row(NEXT, FUTURE, high=None, low=None))
        self.save(FUTURES, bars(FUTURE, DAY))
        self.assertEqual(self.found(), [(DAY, "complete")])

    def test_a_file_of_one_day_answers_for_that_day_and_what_was_asked(self):
        other = CALL._replace(strike=2_500_000)
        self.official(row(DAY, CALL), row(NEXT, CALL), row(DAY, other))
        self.save(f"nse/options/1s/nubra/by-day/{DAY}.parquet", bars(CALL, DAY), broker="nubra")
        self.assertEqual(self.found(), [(DAY, "complete")])

    def test_a_bar_whose_high_is_below_its_close_differs(self):
        self.official(row(DAY, CALL))
        odd = bars(CALL, DAY).with_columns(close=pl.when(pl.int_range(pl.len()) == 5).then(10_500).otherwise("close").cast(pl.Int32))
        self.save(OPTIONS, odd)
        self.assertEqual(self.found(), [(DAY, "differs")])

    def test_the_summary_has_the_part_of_the_volume_that_is_complete(self):
        self.official(row(DAY, CALL, volume=37_500), row(NEXT, CALL, volume=12_500))
        self.save(OPTIONS, bars(CALL, DAY))
        check.check(self.root)
        (found,) = check.summary(check.coverage(self.root)).to_dicts()
        self.assertEqual({name: found[name] for name in ("year", "complete", "differs", "missing", "unchecked", "volume")},
                         {"year": 2023, "complete": 1, "differs": 0, "missing": 1, "unchecked": 0, "volume": 0.75})

    def test_a_damaged_or_absent_file_is_found(self):
        self.save(OPTIONS, bars(CALL, DAY))
        self.save(FUTURES, bars(FUTURE, DAY))
        self.assertEqual(check.damaged(self.root), [])
        (self.root / FUTURES).unlink()
        (self.root / OPTIONS).chmod(0o644)
        (self.root / OPTIONS).write_bytes((self.root / OPTIONS).read_bytes()[:-1] + b"?")
        self.assertEqual(sorted(check.damaged(self.root)), sorted([OPTIONS, FUTURES]))

    def test_the_auctions_price_as_the_first_open_counts_for_the_high(self):
        self.official(row(DAY, CALL, high=12_000))
        self.save(OPTIONS, bars(CALL, DAY).with_columns(open=pl.when(pl.int_range(pl.len()) == 0).then(12_000).otherwise("open").cast(pl.Int32)))
        self.assertEqual(self.found(), [(DAY, "complete")])

    def test_only_a_new_file_is_checked(self):
        self.official(row(DAY, CALL))
        self.save(OPTIONS, bars(CALL, DAY, high=10_500))
        self.assertEqual([check.check(self.root), check.check(self.root)], [1, 0])
        self.save(OPTIONS, bars(CALL, DAY))
        self.assertEqual(self.found(), [(DAY, "complete")])


if __name__ == "__main__":
    unittest.main()
