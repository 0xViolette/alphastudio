"""The list of every contract: what it is called, when it traded, and what is wanted of it."""

import tempfile
import unittest
from datetime import date
from pathlib import Path

import polars as pl

from marketdata import catalogue, official
from marketdata.test_official import BSE_FO, NSE_FO, zipped


def table(*rows: tuple) -> pl.DataFrame:
    """Daily rows of (day, underlying, expiry, strike, right, volume)."""
    names = ("day", "underlying", "expiry", "strike", "right", "volume")
    rows = pl.DataFrame(rows, orient="row", schema={name: official.DAILY[name] for name in names})
    kind = pl.when(pl.col("right").is_null()).then(pl.lit("futures")).otherwise(pl.lit("options"))
    return rows.with_columns(kind=kind, lot=pl.lit(15, pl.Int64), oi=pl.lit(30, pl.Int64), code=pl.lit(None, pl.String),
                             name=pl.lit(None, pl.String))


class Names(unittest.TestCase):
    def names(self, exchange: str, *rows: tuple) -> list[str]:
        return sorted(catalogue.contracts(exchange, table(*rows))["symbol"])

    def test_on_nse_the_monthly_expiry_is_the_one_with_a_future_though_a_weekly_one_follows_it(self):
        day = date(2024, 1, 2)
        self.assertEqual(self.names("nse", (day, "BANKNIFTY", "20240125", None, None, 1),
                                    (day, "BANKNIFTY", "20240125", 4_280_000, "PE", 1),
                                    (day, "BANKNIFTY", "20240131", 5_150_000, "CE", 1)),
                         ["BANKNIFTY2413151500CE", "BANKNIFTY24JAN42800PE", "BANKNIFTY24JANFUT"])

    def test_on_nse_too_there_have_been_weekly_futures(self):
        day = date(2021, 3, 10)
        self.assertEqual(self.names("nse", (day, "FINNIFTY", "20210318", None, None, 1), (day, "FINNIFTY", "20210325", None, None, 1)),
                         ["FINNIFTY21318FUT", "FINNIFTY21MARFUT"])

    def test_a_month_too_far_away_for_a_future_is_named_by_its_last_expiry(self):
        self.assertEqual(self.names("nse", (date(2024, 1, 2), "NIFTY", "20281228", 2_000_000, "CE", 1)), ["NIFTY28DEC20000CE"])

    def test_on_bse_weekly_futures_do_not_make_an_expiry_monthly(self):
        day = date(2023, 8, 11)
        self.assertEqual(self.names("bse", (day, "SENSEX", "20230818", None, None, 1), (day, "SENSEX", "20230825", None, None, 1)),
                         ["SENSEX23818FUT", "SENSEX23AUGFUT"])


class Shares(unittest.TestCase):
    def test_a_share_of_bse_goes_back_to_the_years_whose_files_have_no_names(self):
        with tempfile.TemporaryDirectory() as folder:
            for day, name in ((date(2019, 5, 28), None), (date(2024, 1, 1), "SBIN"), (date(2024, 2, 1), "SBIN")):
                path = catalogue.daily_path(Path(folder), "bse", "cash", f"{day:%Y-%m}")
                path.parent.mkdir(parents=True, exist_ok=True)
                rows = pl.DataFrame({"day": [day], "underlying": [name], "code": ["500112"], "series": ["A"]},
                                    schema={name: official.DAILY[name] for name in ("day", "underlying", "code", "series")})
                rows.write_parquet(path)
            found = catalogue.present_shares(Path(folder), "bse", ["SBIN"])
        self.assertEqual(found["SBIN"].first, date(2019, 5, 28))


class Moving(unittest.TestCase):
    """A holiday or a new rule moves an expiry, and the exchange lists the same contracts under another date."""

    def found(self, rows: pl.DataFrame, exchange: str = "nse") -> list[tuple]:
        listed = catalogue.contracts(exchange, rows).sort("kind", "first")
        return listed.select("expiry", "symbol", "first", "last", "days").rows()

    def test_a_monthly_contract_keeps_its_name_and_becomes_one_with_the_whole_life(self):
        before, after = date(2023, 6, 27), date(2023, 6, 28)
        rows = table((before, "SBIN", "20230629", None, None, 1), (before, "SBIN", "20230629", 57_000, "CE", 1),
                     (after, "SBIN", "20230628", None, None, 1), (after, "SBIN", "20230628", 57_000, "CE", 1))
        self.assertEqual(self.found(rows), [("20230628", "SBIN23JUNFUT", before, after, 2), ("20230628", "SBIN23JUN570CE", before, after, 2)])

    def test_a_weekly_contract_has_a_name_for_each_date_and_a_row_for_each_name(self):
        rows = table(*((date(2023, 9, d), "BANKNIFTY", e, 4_400_000, "CE", 1) for d, e in (
            (1, "20230907"), (1, "20230914"), (4, "20230906"), (4, "20230913"), (6, "20230906"), (13, "20230913"))),
                     (date(2023, 9, 1), "BANKNIFTY", "20230928", None, None, 1))  # the month's own
        self.assertEqual(sorted(self.found(rows))[:4], [
            ("20230906", "BANKNIFTY2390644000CE", date(2023, 9, 4), date(2023, 9, 6), 2),
            ("20230906", "BANKNIFTY2390744000CE", date(2023, 9, 1), date(2023, 9, 1), 1),
            ("20230913", "BANKNIFTY2391344000CE", date(2023, 9, 4), date(2023, 9, 13), 2),
            ("20230913", "BANKNIFTY2391444000CE", date(2023, 9, 1), date(2023, 9, 1), 1)])

    def test_the_exchanges_number_for_a_contract_tells_what_it_became_and_moves_all_of_that_expiry(self):
        rows = table((date(2024, 12, 31), "SENSEX", "20250110", 7_900_000, "CE", 1), (date(2024, 12, 30), "SENSEX", "20250110", 9_900_000, "CE", 1),
                     (date(2025, 1, 1), "SENSEX", "20250107", 7_900_000, "CE", 1), (date(2025, 1, 1), "SENSEX", "20250114", 7_900_000, "CE", 1))
        rows = rows.with_columns(code=pl.Series(["7", "8", "7", "9"]))
        self.assertEqual({(row[0], row[1]) for row in self.found(rows, "bse")}, {
            ("20250107", "SENSEX2511079000CE"), ("20250107", "SENSEX2511099000CE"), ("20250107", "SENSEX2510779000CE"),
            ("20250114", "SENSEX25JAN79000CE")})

    def test_an_expiry_moved_twice_ends_at_the_last(self):
        rows = table(*((day, "NIFTY", e, 2_500_000, "CE", 1) for day, e in (
            (date(2025, 7, 31), "20260326"), (date(2025, 8, 1), "20260331"), (date(2025, 12, 26), "20260331"), (date(2025, 12, 29), "20260330"))))
        rows = rows.with_columns(code=pl.lit("7"))
        self.assertEqual({row[0] for row in self.found(rows)}, {"20260330"})

    def test_a_number_given_to_a_new_contract_after_the_old_one_expired_joins_nothing(self):
        rows = table((date(2026, 7, 28), "ETERNAL", "20260728", 30_000, "CE", 1), (date(2026, 8, 27), "ETERNAL", "20261027", 30_000, "CE", 1))
        self.assertEqual({row[0] for row in self.found(rows.with_columns(code=pl.lit("7")))}, {"20260728", "20261027"})

    def test_nor_does_a_number_used_again_when_the_old_contract_had_stopped_trading_early(self):
        rows = table((date(2025, 6, 2), "ACC", "20250626", 200_000, "CE", 1), (date(2026, 8, 27), "ACC", "20261027", 200_000, "CE", 1))
        self.assertEqual({row[0] for row in self.found(rows.with_columns(code=pl.lit("7")))}, {"20250626", "20261027"})

    def test_a_future_is_followed_by_its_number_too(self):
        rows = table((date(2024, 12, 27), "SENSEX", "20250124", None, None, 1), (date(2025, 1, 2), "SENSEX", "20250121", None, None, 1))
        self.assertEqual({row[0] for row in self.found(rows.with_columns(code=pl.lit("7")), "bse")}, {"20250121"})

    def test_the_first_trade_after_a_move_may_be_a_week_later(self):
        rows = table((date(2021, 10, 13), "FINNIFTY", "20211103", 1_900_000, "CE", 1), (date(2021, 10, 20), "FINNIFTY", "20211102", 1_900_000, "CE", 1))
        self.assertEqual({row[0] for row in self.found(rows)}, {"20211102"})

    def test_the_nearest_date_is_taken_even_when_another_one_was_traded_sooner(self):
        rows = table((date(2021, 10, 13), "FINNIFTY", "20211118", 1_900_000, "CE", 1), (date(2021, 10, 25), "FINNIFTY", "20211123", 1_900_000, "CE", 1),
                     (date(2021, 11, 8), "FINNIFTY", "20211116", 1_900_000, "CE", 1))
        self.assertEqual({symbol: expiry for expiry, symbol, *_ in self.found(rows)}["FINNIFTY21N1819000CE"], "20211116")

    def test_a_contract_that_was_not_traded_on_its_last_days_did_not_move(self):
        rows = table((date(2019, 6, 20), "SBIN", "20190627", 30_000, "CE", 1), (date(2019, 6, 21), "SBIN", "20190725", 30_000, "CE", 1))
        self.assertEqual({row[0] for row in self.found(rows)}, {"20190627", "20190725"})

    def test_the_exchanges_own_name_is_used_when_it_gives_one(self):
        rows = table((date(2024, 7, 5), "RELIANCE", "20240711", None, None, 1)).with_columns(name=pl.lit("RELIANCE24711FUT"))
        self.assertEqual(self.found(rows, "bse")[0][1], "RELIANCE24711FUT")


class Listing(unittest.TestCase):
    def test_a_contract_has_the_days_it_first_and_last_traded_and_those_that_never_did_are_left_out(self):
        rows = [(date(2024, 1, d), "NIFTY", "20240125", 2_100_000, "CE", v) for d, v in ((1, 0), (2, 5), (3, 0), (4, 7), (5, 0))]
        found = catalogue.contracts("nse", table(*rows, (date(2024, 1, 2), "NIFTY", "20240125", 9_900_000, "CE", 0))).to_dicts()
        self.assertEqual([(f["strike"], f["first"], f["last"], f["days"]) for f in found],
                         [(2_100_000, date(2024, 1, 2), date(2024, 1, 4), 2)])

    def test_the_daily_tables_are_built_once_and_again_only_for_a_month_with_a_new_file(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for exchange, day, text in (("nse", date(2024, 1, 2), NSE_FO), ("bse", date(2026, 12, 23), BSE_FO)):
                official.keep(zipped(text), official.path_of(root, exchange, "fo", day))
            self.assertEqual(catalogue.build_daily(root), 2)
            self.assertEqual(catalogue.build_daily(root), 0)
            official.keep(zipped(NSE_FO.replace("2024-01-02", "2024-01-03")), official.path_of(root, "nse", "fo", date(2024, 1, 3)))
            self.assertEqual(catalogue.build_daily(root), 1)
            days = catalogue.daily(root, "nse", "fo").collect()
            self.assertEqual(days["day"].unique().sort().to_list(), [date(2024, 1, 2), date(2024, 1, 3)])
            self.assertEqual(days.filter(pl.col("volume") == 0).height, 0)  # nothing traded: no row
            listed = catalogue.listed(root)
            self.assertEqual(set(listed["exchange"]), {"nse", "bse"})
            self.assertTrue((root / "catalogue" / "contracts.parquet").exists())
            official.keep(zipped(NSE_FO.replace("2024-01-02", "2024-01-04")), official.path_of(root, "nse", "fo", date(2024, 1, 4)))
            self.assertEqual(catalogue.listed(root)["last"].min(), date(2024, 1, 4))  # a new file is taken in by itself


if __name__ == "__main__":
    unittest.main()
