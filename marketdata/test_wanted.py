"""The questions that get everything the exchanges list, the same ones in every run."""

import unittest
from datetime import UTC, date, datetime
from unittest import mock

import polars as pl

from market.calendar import IST
from marketdata import catalogue, wanted
from marketdata.contracts import Contract, symbol
from marketdata.shares import Share
from marketdata.test_catalogue import table

TODAY = date(2026, 12, 25)


def listed(*rows: tuple) -> pl.DataFrame:
    return catalogue.contracts("nse", table(*rows))


def at(year: int, month: int, day: int) -> float:
    return datetime(year, month, day, tzinfo=IST).timestamp()


class Expired(unittest.TestCase):
    def batches(self, *rows: tuple):
        return list(wanted.expired(listed(*rows).with_columns(exchange=pl.lit("nse")), TODAY))

    def test_an_index_expiry_is_a_file_and_each_contract_a_question_for_the_days_it_traded(self):
        first, last = date(2025, 3, 3), date(2025, 3, 27)
        (batch,) = self.batches((first, "NIFTY", "20250327", 2_300_000, "CE", 1), (last, "NIFTY", "20250327", 2_300_000, "CE", 1),
                                (last, "NIFTY", "20250327", 2_300_000, "PE", 1))
        self.assertEqual(batch.path, "nse/options/1m/fyers/by-expiry/NIFTY/20250327.parquet")
        call, put = batch.asks
        self.assertEqual((call.contracts, call.symbols), ((Contract("NIFTY", "20250327", 2_300_000, "CE"),), ("NSE:NIFTY25MAR23000CE",)))
        self.assertEqual((call.since, call.until), (at(2025, 3, 3), at(2025, 3, 28)))
        self.assertEqual(put.since, at(2025, 3, 27))

    def test_a_long_life_is_asked_for_in_windows_that_touch_and_have_names_of_their_own(self):
        (batch,) = self.batches((date(2024, 1, 1), "NIFTY", "20241226", 2_300_000, "CE", 1), (date(2024, 12, 26), "NIFTY", "20241226", 2_300_000, "CE", 1))
        self.assertEqual((batch.asks[0].since, batch.asks[-1].until), (at(2024, 1, 1), at(2024, 12, 27)))
        for one, following in zip(batch.asks, batch.asks[1:]):
            self.assertEqual(one.until, following.since)
        self.assertTrue(all(ask.until - ask.since <= 100 * 86400 for ask in batch.asks))
        self.assertEqual(len({ask.name for ask in batch.asks}), 4)

    def test_all_shares_contracts_of_an_expiry_are_one_file(self):
        day = date(2025, 3, 20)
        batches = self.batches((day, "SBIN", "20250327", 80_000, "CE", 1), (day, "TCS", "20250327", 400_000, "CE", 1),
                               (day, "SBIN", "20250327", None, None, 1))
        self.assertEqual([(b.path, len(b.asks)) for b in batches], [("nse/futures/1m/fyers/by-expiry/stocks/20250327.parquet", 1),
                                                                   ("nse/options/1m/fyers/by-expiry/stocks/20250327.parquet", 2)])

    def test_shares_and_indices_go_before_every_contract(self):
        (one,) = wanted.cash("nse", "shares", Cash.SHARES[:1], date(2021, 1, 1), date(2021, 4, 1))
        batches = self.batches((date(2025, 3, 20), "NIFTY", "20250327", 2_300_000, "CE", 1), (date(2025, 3, 20), "NIFTY", "20250327", None, None, 1))
        self.assertEqual([wanted.KINDS[wanted.rank(b)] for b in (one, *batches)], ["shares and indices", "index options", "futures"])

    def test_the_most_wanted_come_first_and_of_those_the_latest(self):
        day = date(2025, 3, 20)
        batches = self.batches((day, "SBIN", "20250424", 80_000, "CE", 1), (day, "NIFTY", "20250327", None, None, 1),
                               (day, "NIFTY", "20250327", 2_300_000, "CE", 1), (day, "NIFTY", "20250424", 2_300_000, "CE", 1))
        self.assertEqual([b.path.split("/1m/")[0] + b.path[-17:-8] for b in batches],
                         ["nse/options/20250424", "nse/options/20250327", "nse/futures/20250327", "nse/options/20250424"])

    def test_both_exchanges_together_keep_that_order(self):
        day, both = date(2025, 3, 20), []
        for exchange, index in (("nse", "NIFTY"), ("bse", "SENSEX")):
            rows = catalogue.contracts(exchange, table((day, index, "20250327", None, None, 1), (day, index, "20250327", 7_500_000, "CE", 1),
                                                       (day, "SBIN", "20250327", 80_000, "CE", 1)))
            both.append(rows.with_columns(exchange=pl.lit(exchange)))
        self.assertEqual([b.path.split("/1m/")[0] for b in wanted.expired(pl.concat(both), TODAY)],
                         ["nse/options", "bse/options", "nse/futures", "bse/futures", "nse/options", "bse/options"])

    def test_what_has_not_expired_yet_is_left_for_the_evening_update(self):
        day = date(2026, 12, 24)
        self.assertEqual(self.batches((day, "NIFTY", "20261229", 2_600_000, "CE", 1), (day, "NIFTY", "20261225", 2_600_000, "CE", 1)), [])

    def test_a_file_is_planned_only_when_its_turn_comes(self):
        day = date(2025, 3, 20)
        rows = listed((day, "NIFTY", "20250327", 2_300_000, "CE", 1), (day, "NIFTY", "20250424", 2_300_000, "CE", 1))
        with mock.patch.object(wanted, "windows", wraps=wanted.windows) as windows:
            next(wanted.expired(rows.with_columns(exchange=pl.lit("nse")), TODAY))
        self.assertEqual(windows.call_count, 1)  # all of them at once take 2 GB

    def test_the_plan_is_the_same_every_time(self):
        rows = [(date(2025, 3, d), "NIFTY", "20250327", 2_300_000 + 5_000 * k, r, 1) for d in (3, 27) for k in range(9) for r in ("CE", "PE")]
        self.assertEqual(self.batches(*rows), self.batches(*reversed(rows)))


class Cash(unittest.TestCase):
    """Shares and indices from Fyers: a file for each quarter that is over."""
    SHARES = (Share("SBIN", "NSE:SBIN-EQ", date(2017, 7, 3)), Share("ETERNAL", "NSE:ETERNAL-EQ", date(2021, 7, 23)))

    def test_every_share_is_asked_for_once_in_each_quarter_since_it_was_listed(self):
        batches = wanted.cash("nse", "shares", self.SHARES, date(2021, 1, 1), date(2021, 12, 31))
        self.assertEqual([b.path for b in batches], [f"nse/shares/1m/fyers/by-quarter/2021Q{q}.parquet" for q in (1, 2, 3)])
        self.assertEqual([len(b.asks) for b in batches], [1, 1, 2])
        ask = batches[2].asks[1]
        self.assertEqual((ask.symbols, ask.contracts, ask.since, ask.until),
                         (("NSE:SBIN-EQ",), (Contract("SBIN"),), at(2021, 7, 1), at(2021, 10, 1)))

    def test_the_oldest_quarter_comes_first_and_begins_where_the_history_does(self):
        batches = wanted.cash("bse", "index", [Share("SENSEX", "BSE:SENSEX-INDEX", date(2019, 5, 28))], date(2019, 5, 28), date(2019, 10, 1))
        self.assertEqual([b.path[-14:-8] for b in batches], ["2019Q2", "2019Q3"])
        self.assertEqual(batches[0].asks[0].since, at(2019, 5, 28))

    def test_no_question_is_longer_than_fyers_allows(self):
        for batch in wanted.cash("nse", "shares", self.SHARES, date(2018, 1, 1), TODAY):
            self.assertTrue(all(ask.until - ask.since <= 100 * 86400 for ask in batch.asks))


class Evening(unittest.TestCase):
    """What Nubra is asked for after a session, by what the exchange says traded in it."""
    DAY = date(2026, 12, 23)

    def rows(self) -> pl.DataFrame:
        rows = [(self.DAY, "NIFTY", "20261229", None, None, 9), (self.DAY, "NIFTY", "20270125", None, None, 9), (self.DAY, "SBIN", "20261229", None, None, 9)]
        rows += [(self.DAY, "NIFTY", expiry, strike, "CE", 9) for expiry in ("20261229", "20270105", "20270112")
                 for strike in range(2_400_000, 2_700_001, 5_000)]
        rows += [(self.DAY, "SBIN", "20261229", 80_000, "CE", 9)]
        frame = table(*rows)
        names = [symbol(Contract(*row), True) for row in frame.select(*catalogue.CONTRACT).iter_rows()]
        return frame.with_columns(name=pl.Series(names), low=pl.lit(2_535_000), high=pl.lit(2_557_800))

    def test_every_contract_that_traded_and_its_share_or_index_by_the_minute(self):
        batches = {b.path: b for b in wanted.minutes("nse", self.DAY, self.rows())}
        self.assertEqual(sorted(batches), [f"nse/{kind}/1m/nubra/by-day/2026-12-23.parquet" for kind in ("futures", "index", "options", "shares")])
        options = batches["nse/options/1m/nubra/by-day/2026-12-23.parquet"].asks
        self.assertEqual(sum(len(ask.contracts) for ask in options), 61 * 3 + 1)
        self.assertTrue(all(len(ask.contracts) <= 10 for ask in options))
        self.assertEqual(len({ask.name for ask in options}), len(options))
        self.assertTrue(all(symbol.startswith("NSE:OPT:") for ask in options for symbol in ask.symbols))
        self.assertEqual([ask.symbols for ask in batches["nse/shares/1m/nubra/by-day/2026-12-23.parquet"].asks], [("NSE:STOCK:SBIN",)])
        self.assertEqual([ask.symbols for ask in batches["nse/index/1m/nubra/by-day/2026-12-23.parquet"].asks], [("NSE:INDEX:NIFTY",)])

    def test_seconds_of_nifty_futures_and_of_options_near_the_money_in_the_two_nearest_expiries(self):
        futures, options = wanted.seconds(self.DAY, self.rows())
        self.assertEqual(futures.path, "nse/futures/1s/nubra/by-day/2026-12-23.parquet")
        self.assertEqual([c.expiry for ask in futures.asks for c in ask.contracts], ["20261229", "20270125"])
        asked = [c for ask in options.asks for c in ask.contracts]
        self.assertEqual({c.expiry for c in asked}, {"20261229", "20270105"})
        self.assertEqual((min(c.strike for c in asked), max(c.strike for c in asked)), (2_485_000, 2_605_000))
        self.assertTrue(all(ask.bar == 1 for ask in (*futures.asks, *options.asks)))

    def test_a_question_stays_within_one_day_in_utc_as_nubra_wants_for_seconds(self):
        for batch in wanted.seconds(self.DAY, self.rows()):
            for ask in batch.asks:
                self.assertEqual({datetime.fromtimestamp(t, UTC).date() for t in (ask.since, ask.until)}, {self.DAY})
                self.assertLessEqual(ask.since, datetime(2026, 12, 23, 9, 0, tzinfo=IST).timestamp())
                self.assertGreaterEqual(ask.until, datetime(2026, 12, 23, 15, 45, tzinfo=IST).timestamp())


if __name__ == "__main__":
    unittest.main()
