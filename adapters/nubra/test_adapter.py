"""Offline checks of the adapter's conversions (no login, no network)."""

import unittest
from datetime import date
from types import SimpleNamespace as NS

import pandas as pd

from adapters.nubra.adapter import atm, bound, isolated_sdk, monthly_expiries, option_map, quote_message, seconds
from nubra_python_sdk.start_sdk import InitNubraSdk


class AdapterTest(unittest.TestCase):
    def test_seconds(self):
        for ts in (1_800_000_000, 1_800_000_000_000, 1_800_000_000_000_000, 1_800_000_000_000_000_000):
            self.assertAlmostEqual(seconds(ts), 1_800_000_000.0)

    def test_atm(self):
        self.assertEqual(atm(24149.95), 24100)
        self.assertEqual(atm(24150.0), 24200)

    def test_monthly_expiries(self):
        weeklies = [20261203, 20261210, 20261229, 20270105, 20270126, 20270223]
        self.assertEqual(monthly_expiries(weeklies, date(2026, 12, 1)), ["20261229", "20270126", "20270223"])
        self.assertEqual(monthly_expiries(weeklies, date(2026, 12, 30)), ["20270126", "20270223"])

    def test_option_map_keeps_100_grid(self):
        rows = pd.DataFrame({
            "expiry": [20261229, 20261229, 20261229],
            "strike_price": [2540000, 2545000, 2540000],
            "option_type": ["CE", "CE", "PE"],
            "ref_id": [1, 2, 3],
        })
        self.assertEqual(option_map(rows, {"20261229"}),
                         {("20261229", 25400, "CE"): 1, ("20261229", 25400, "PE"): 3})

    def test_quote_message(self):
        book = NS(timestamp=1_800_000_000_000_000_000,
                  bids=[NS(price=16150)], asks=[])
        msg = quote_message(("20261229", 25400, "CE"), book)
        self.assertEqual(msg, {"type": "quote", "time": 1_800_000_000.0, "expiry": "20261229",
                               "strike": 25400, "right": "CE", "bid": 161.5, "ask": None})

    def test_environments_do_not_share_state(self):
        Prod, Uat = isolated_sdk("P", "p.db"), isolated_sdk("U", "u.db")
        Prod.HEADERS["Authorization"] = "x"
        Prod.FLAG["value"] = True
        Prod.REF_ID_MAP[1] = "a"
        self.assertNotIn("Authorization", Uat.HEADERS)
        self.assertNotIn("Authorization", InitNubraSdk.HEADERS)
        self.assertFalse(Uat.FLAG["value"])
        self.assertEqual(Uat.REF_ID_MAP, {})
        self.assertIsNot(Prod.DF_REF_DATA_NSE, InitNubraSdk.DF_REF_DATA_NSE)

    def test_bound_modules_send_the_environment_token(self):
        from nubra_python_sdk.marketdata.market_data import MarketData

        Prod = isolated_sdk("P2", "p2.db")
        Prod.HEADERS["Authorization"] = "Bearer prod"
        Data = bound(MarketData, Prod)
        self.assertIs(Data.HEADERS, Prod.HEADERS)
        self.assertNotIn("Authorization", MarketData.HEADERS)


if __name__ == "__main__":
    unittest.main()
