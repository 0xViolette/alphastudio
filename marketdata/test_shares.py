"""A share is followed through its new names, as brokers know it only by the present one."""

import unittest
from datetime import date

import polars as pl

from marketdata.shares import Share, present

LAST = date(2026, 12, 24)


def cash(*rows: tuple) -> pl.DataFrame:
    return pl.DataFrame(rows, orient="row", schema={"day": pl.Date, "underlying": pl.String, "isin": pl.String, "series": pl.String})


class Following(unittest.TestCase):
    def test_a_new_name_with_the_same_isin(self):
        rows = cash((date(2018, 1, 1), "TATAMOTORS", "A1", "EQ"), (date(2025, 10, 23), "TATAMOTORS", "A1", "EQ"),
                    (date(2025, 10, 24), "TMPV", "A1", "EQ"), (LAST, "TMPV", "A1", "EQ"), (LAST, "TMCV", "B1", "EQ"))
        self.assertEqual(present("nse", rows, ["TATAMOTORS"]), {"TATAMOTORS": Share("TMPV", "NSE:TMPV-EQ", date(2018, 1, 1))})

    def test_a_new_isin_with_the_same_name_as_after_a_split(self):
        rows = cash((date(2020, 1, 1), "BOSCHLTD", "A1", "EQ"), (date(2026, 12, 22), "BOSCHLTD", "A1", "EQ"), (LAST, "BOSCHLTD", "A2", "BE"))
        self.assertEqual(present("nse", rows, ["BOSCHLTD"]), {"BOSCHLTD": Share("BOSCHLTD", "NSE:BOSCHLTD-BE", date(2020, 1, 1))})

    def test_two_names_one_after_the_other_and_a_split_between(self):
        rows = cash((date(2019, 1, 1), "LTI", "A1", "EQ"), (date(2022, 11, 1), "LTI", "A1", "EQ"), (date(2022, 11, 2), "LTIM", "A1", "EQ"),
                    (date(2024, 1, 1), "LTIM", "A1", "EQ"), (date(2024, 1, 2), "LTIM", "A2", "EQ"), (date(2025, 1, 1), "LTIM", "A2", "EQ"),
                    (date(2025, 1, 2), "LTM", "A2", "EQ"), (LAST, "LTM", "A2", "EQ"))
        share = Share("LTM", "NSE:LTM-EQ", date(2019, 1, 1))
        self.assertEqual(present("nse", rows, ["LTI", "LTIM"]), {"LTI": share, "LTIM": share})

    def test_a_share_that_is_no_longer_traded_has_no_present_name(self):
        rows = cash((date(2023, 7, 12), "HDFC", "A1", "EQ"), (LAST, "HDFCBANK", "B1", "EQ"))
        self.assertEqual(present("nse", rows, ["HDFC", "NEVERWAS"]), {})

    def test_files_without_names_are_followed_by_the_number_alone(self):
        old = [(date(2019, 5, 28), None, "500112", "A"), (date(2018, 1, 1), None, "500180", "A"),
               (date(2023, 12, 29), None, "500112", "A"), (date(2023, 7, 12), None, "500180", "A")]
        rows = cash(*old, (date(2024, 1, 1), "SBIN", "500112", "A"), (LAST, "SBIN", "500112", "A"))
        self.assertEqual(present("bse", rows, ["SBIN"]), {"SBIN": Share("SBIN", "BSE:SBIN-A", date(2019, 5, 28))})

    def test_a_name_used_again_years_later_is_another_share(self):
        rows = cash((date(2018, 1, 1), "ABC", "A1", "EQ"), (date(2025, 1, 1), "ABC", "Z9", "EQ"), (LAST, "ABC", "Z9", "EQ"))
        self.assertEqual(present("nse", rows, ["ABC"])["ABC"].first, date(2025, 1, 1))


if __name__ == "__main__":
    unittest.main()
