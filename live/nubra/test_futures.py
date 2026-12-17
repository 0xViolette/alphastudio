"""Fetching futures candles: which days and contracts, and what is stored. No login, no network."""

import unittest
from types import SimpleNamespace as NS

import polars as pl

from live import runs
from live.engine import Config
from live.facts import Rolled, Stepped
from live.fixtures import RunsTestCase
from live.nubra import futures
from live.protocol import BarRecord, Ledger
from live.runs import Header, Line
from market import calendar as cal
from market.bars import Bar

DEC, JAN, FEB = "20261229", "20270125", "20270223"
THURSDAY, FRIDAY = cal.day_of_date("20261217"), cal.day_of_date("20261218")
MONDAY = cal.day_of_date("20261228")
NOW = cal.at(FRIDAY, cal.hm(19, 0))


def stepped(day, kind="live"):
    end = cal.at(day, cal.hm(9, 30))
    return Line(end, Stepped(kind, BarRecord(Bar(int(end), 1, 1, 1, 1), (), (), (), (), None, Ledger(0, 0, 0, None, None))))


class FakeMarketData:
    """Two candles for every contract but those in [silent]."""

    def __init__(self, silent=()):
        self.requests, self.silent = [], silent

    def historical_data(self, request):
        self.requests.append(request)
        (name,) = request["values"]
        if name in self.silent:
            return NS(result=[])
        points = [NS(timestamp=(1_800_000_000 + n) * 10**9, value=2_560_000 + n) for n in range(2)]
        return NS(result=[NS(values=[{name: NS(**{field: points for field in request["fields"]})}])])


class FuturesTest(RunsTestCase):
    def setUp(self):
        super().setUp()
        self.run = runs.Run(runs.RUNS / "prod" / "chandelier" / "x")
        runs.create(self.run, Header("chandelier", "b", "prod", DEC, JAN, Config()))

    def test_the_sessions_a_run_traded_whose_candles_are_all_there(self):
        lines = [stepped(THURSDAY - 1, "warmup"), stepped(THURSDAY), stepped(FRIDAY)]
        self.assertEqual(futures.sessions(lines, cal.at(FRIDAY, cal.hm(15, 49))), [THURSDAY])
        self.assertEqual(futures.sessions(lines, cal.at(FRIDAY, cal.hm(15, 50))), [THURSDAY, FRIDAY])

    def test_the_front_month_changes_the_day_after_a_rollover(self):
        lines = [Line(cal.at(MONDAY, cal.hm(15, 20)), Rolled(JAN, 25000.0, 25100.0))]
        of = lambda day: futures.contracts(self.run, lines, day, [DEC, JAN, FEB])
        self.assertEqual([of(THURSDAY), of(MONDAY), of(MONDAY + 1)], [(DEC, JAN), (DEC, JAN), (JAN, FEB)])

    def test_a_day_stored_only_to_1540_is_asked_for_again(self):
        early = cal.at(THURSDAY, cal.hm(15, 39) + 59)
        for kind in futures.KINDS:
            futures.file(THURSDAY, kind).parent.mkdir(parents=True, exist_ok=True)
            pl.DataFrame({"time": [int(early)]}).write_parquet(futures.file(THURSDAY, kind))
        self.assertEqual(futures.missing([THURSDAY], NOW), [THURSDAY])
        self.assertEqual(futures.missing([THURSDAY], cal.at(THURSDAY + 8, 0)), [])  # Nubra no longer has it
        for kind in futures.KINDS:
            pl.DataFrame({"time": [int(cal.at(THURSDAY, cal.hm(15, 44)))]}).write_parquet(futures.file(THURSDAY, kind))
        self.assertEqual(futures.missing([THURSDAY], NOW), [])

    def test_a_day_is_stored_once_with_both_contracts(self):
        market_data = FakeMarketData()
        self.assertEqual(futures.missing([THURSDAY], NOW), [THURSDAY])
        self.assertEqual(futures.fetch(NS(market_data=market_data), (DEC, JAN), THURSDAY), {"1s": 2, "1m": 2})
        self.assertEqual(futures.missing([THURSDAY], NOW), [])
        stored = pl.read_parquet(futures.file(THURSDAY, "1s"))
        self.assertEqual(stored.columns, ["time", "expiry", "open", "high", "low", "close", "l1bid", "l1ask"])
        self.assertEqual(stored["expiry"].to_list(), [DEC, DEC, JAN, JAN])
        self.assertEqual(stored["close"].to_list(), [25600.0, 25600.01] * 2)
        self.assertEqual(futures.file(THURSDAY, "1s").name, "2026-12-17.parquet")
        first = market_data.requests[0]
        self.assertEqual((first["values"], first["startDate"], first["endDate"]),
                         (["NIFTY26DECFUT"], "2026-12-17T03:30:00.000Z", "2026-12-17T10:20:00.000Z"))

    def test_a_day_without_its_front_month_stays_missing(self):
        futures.fetch(NS(market_data=FakeMarketData(silent=["NIFTY26DECFUT"])), (DEC, JAN), THURSDAY)
        self.assertEqual(futures.missing([THURSDAY], NOW), [THURSDAY])

    def test_a_quiet_next_month_is_no_failure(self):
        futures.fetch(NS(market_data=FakeMarketData(silent=["NIFTY27JANFUT"])), (DEC, JAN), THURSDAY)
        self.assertEqual(pl.read_parquet(futures.file(THURSDAY, "1m"))["expiry"].unique().to_list(), [DEC])


if __name__ == "__main__":
    unittest.main()
