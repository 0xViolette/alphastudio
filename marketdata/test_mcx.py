"""MCX's futures come from a broker's list of the day, as its site gives scripts no files."""

import tempfile
import unittest
from datetime import date
from itertools import pairwise
from pathlib import Path

from marketdata import mcx, wanted
from marketdata.contracts import Contract
from marketdata.fetch import Failed
from marketdata.wanted import at

LIST = """1120270119590022,CRUDEOIL 19 Jan 27 FUT,30,100,1.0,,0900-2355|1815-1915:,2026-12-24,1800383100,MCX:CRUDEOIL27JANFUT,11,20,590022,CRUDEOIL,294,-1.0,XX,1120000000294,1800383100,0,0.0
1120270205590011,GOLD 05 Feb 27 FUT,30,100,1.0,,0900-2355|1815-1915:,2026-12-24,1801851900,MCX:GOLD27FEBFUT,11,20,590011,GOLD,114,-1.0,XX,1120000000114,1801851900,0,0.0
1120270128590033,GOLD 28 Jan 27 130000 CE,31,100,0.5,,0900-2355|1815-1915:,2026-12-24,1801160700,MCX:GOLD27JAN130000CE,11,20,590033,GOLD,114,130000.0,CE,1120000000114,1801160700,0,0.0
"""
CRUDE, GOLD = Contract("CRUDEOIL", "20270119"), Contract("GOLD", "20270205")


class Listed(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_the_list_gives_the_futures_with_their_expiries(self):
        self.assertEqual(mcx.parse(LIST), [CRUDE, GOLD])

    def test_a_page_that_is_no_list_is_refused(self):
        for text in ("", "<html>error</html>", LIST.replace("MCX:", "")):
            with self.subTest(text[:20]), self.assertRaises(Failed):
                mcx.parse(text)

    def test_a_day_has_what_any_list_had_that_had_not_expired(self):
        mcx.update(self.root, date(2027, 1, 18), get=lambda url: LIST)
        mcx.update(self.root, date(2027, 1, 20), get=lambda url: LIST.split("\n", 1)[1])
        self.assertEqual(mcx.futures(self.root, date(2027, 1, 19)), [CRUDE, GOLD])
        self.assertEqual(mcx.futures(self.root, date(2027, 1, 20)), [GOLD])

    def test_the_list_of_a_day_is_got_once(self):
        mcx.update(self.root, date(2027, 1, 18), get=lambda url: LIST)
        mcx.update(self.root, date(2027, 1, 18), get=lambda url: self.fail("asked again"))

    def test_the_weekdays_that_are_over_are_asked_for_with_nubras_names(self):
        mcx.update(self.root, date(2026, 12, 25), get=lambda url: LIST)
        batches = mcx.evenings(self.root, date(2026, 12, 24), date(2026, 12, 29))
        self.assertEqual([b.path for b in batches], [f"mcx/futures/1m/nubra/by-day/2026-12-{day}.parquet" for day in (24, 25, 28)])
        (ask,) = batches[0].asks
        self.assertEqual(ask.symbols, ("MCX:FUT:FUT_CRUDEOIL_20270119", "MCX:FUT:FUT_GOLD_20270205"))
        self.assertEqual((ask.contracts, ask.since, ask.until), ((CRUDE, GOLD), at(date(2026, 12, 24), 8), at(date(2026, 12, 25), 0)))


class Past(unittest.TestCase):
    """The futures that expired before the daily lists began, from Fyers' own lists of them."""
    TODAY = date(2027, 1, 20)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.asked = Path(folder.name), []
        mcx.update(self.root, date(2027, 1, 18), get=lambda url: LIST)

    def expiries(self, symbol: str, since: date, until: date) -> list[date]:
        self.asked.append((symbol, since, until))
        return [day for day in (date(2018, 12, 6), date(2021, 1, 1), date(2021, 1, 30)) if "GOLD" in symbol and since <= day <= until]

    def past(self) -> list[dict]:
        mcx.update_past(self.root, self.TODAY, self.expiries)
        return mcx.past(self.root, self.TODAY).sort("expiry").rows(named=True)

    def test_each_underlying_is_asked_for_by_a_contract_of_now_a_year_at_a_time(self):
        self.past()
        self.assertEqual({symbol for symbol, _, _ in self.asked}, {"MCX:CRUDEOIL27JANFUT", "MCX:GOLD27FEBFUT"})
        of_gold = [(since, until) for symbol, since, until in self.asked if "GOLD" in symbol]
        self.assertEqual((of_gold[0][0], of_gold[-1][1]), (date(2018, 10, 10), date(2027, 1, 19)))
        self.assertTrue(all((until - since).days <= 365 for since, until in of_gold))
        for one, following in pairwise(of_gold):
            self.assertEqual((following[0] - one[1]).days, 1)

    def test_what_expired_since_is_known_from_the_daily_lists(self):
        self.assertEqual([(row["underlying"], row["expiry"]) for row in self.past()],
                         [("GOLD", "20181206"), ("GOLD", "20210101"), ("GOLD", "20210130"), ("CRUDEOIL", "20270119")])

    def test_one_listed_on_the_first_of_a_month_is_named_by_the_month_before(self):
        self.assertEqual([row["symbol"] for row in self.past()], ["GOLD18DECFUT", "GOLD20DECFUT", "GOLD21JANFUT", "CRUDEOIL27JANFUT"])

    def test_a_contract_whose_expiry_was_moved_is_there_once(self):
        mcx.keep([Contract("NICKEL", "20250930"), Contract("NICKEL", "20250917")], self.root / "mcx" / "listed" / "expired.parquet")
        self.assertEqual([(row["expiry"], row["symbol"]) for row in self.past() if row["underlying"] == "NICKEL"], [("20250917", "NICKEL25SEPFUT")])

    def test_the_one_second_contract_of_a_month_has_its_own_name(self):
        mcx.keep([Contract("GOLDM", "20241004"), Contract("GOLDM", "20241031")], self.root / "mcx" / "listed" / "expired.parquet")
        self.assertEqual([row["symbol"] for row in self.past() if row["underlying"] == "GOLDM"], ["GOLDM24OCTFUT", "GOLDM2431OCTFUT"])

    def test_fyers_is_asked_once(self):
        self.past()
        asked = len(self.asked)
        self.past()
        self.assertEqual(len(self.asked), asked)

    def test_its_last_year_is_asked_for_in_a_file_of_its_own(self):
        mcx.update_past(self.root, self.TODAY, self.expiries)
        batches = {b.path: b for b in wanted.expired(mcx.past(self.root, self.TODAY), self.TODAY)}
        asks = batches["mcx/futures/1m/fyers/by-expiry/GOLD/20210130.parquet"].asks
        self.assertEqual(({ask.symbols for ask in asks}, len(asks)), ({("MCX:GOLD21JANFUT",)}, 4))
        self.assertEqual(asks[-1].until, at(date(2021, 1, 31), 0))
        first = batches["mcx/futures/1m/fyers/by-expiry/GOLD/20181206.parquet"].asks
        self.assertEqual(first[0].since, at(date(2018, 10, 10), 0))


if __name__ == "__main__":
    unittest.main()
