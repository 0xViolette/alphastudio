"""Option leg fees equal the OCaml cost model's (`Costs.option_leg_fee`), on a table it produced."""

import json
import unittest
from pathlib import Path

from market import fees
from market.basket import Side

FIXTURE = Path(__file__).with_name("test_fees_fixture.json")


class FeesTest(unittest.TestCase):
    def test_equal_to_the_backtest(self):
        rates = fees.load()
        for side, price, lots, lot_size, want in json.loads(FIXTURE.read_text()):
            self.assertEqual(fees.option_leg_fee(rates, Side(side), price, lots, lot_size), want,
                             (side, price, lots))
