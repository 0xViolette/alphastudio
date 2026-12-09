"""The synthetic-future instrument model: its contract, price, subscriptions, baskets and fills."""

import unittest

from market.basket import BasketFill, Leg, Side
from market.book import Book
from market.instrument import Instrument, Pair
from market.synthetic import SyntheticFuture

MODEL = SyntheticFuture(strike_step=100, width=1)
DEC = "20261229"


def quoted(index, strike, call, put, time=0.0):
    p = Pair(DEC, strike)
    book = Book().with_index(time, index).quote(time, p.call, call - 0.5, call + 0.5)
    return book.quote(time, p.put, put - 0.5, put + 0.5)


class SyntheticTest(unittest.TestCase):
    def test_contract_and_price(self):
        book = quoted(25049.0, 25000, 160.0, 100.0)
        self.assertIsNone(MODEL.contract(Book(), DEC))
        self.assertEqual(MODEL.contract(book, DEC), Pair(DEC, 25000))
        self.assertEqual(MODEL.contract(book.with_index(0.0, 25050.0), DEC), Pair(DEC, 25100))  # a half rounds up
        self.assertEqual(MODEL.price(book, Pair(DEC, 25000)), 25060.0)
        self.assertIsNone(MODEL.price(book, Pair(DEC, 25100)))

    def test_wanted_keeps_the_held_pair_first(self):
        book = Book().with_index(0.0, 25010.0)
        wanted = MODEL.wanted(book, [DEC, "20270126"], Pair(DEC, 24500))
        self.assertEqual(wanted[:2], (Pair(DEC, 24500).call, Pair(DEC, 24500).put))
        self.assertEqual(len(wanted), 2 + 2 * 3 * 2)
        self.assertIn(Instrument("20270126", 25100, "PE"), wanted)
        self.assertEqual(MODEL.wanted(Book(), [DEC], None), ())

    def test_baskets_and_their_fills(self):
        pair = Pair(DEC, 25000)
        basket = MODEL.basket(pair, Side.BUY, 130, opens=True)
        self.assertEqual(basket.legs, (Leg(pair.call, Side.BUY, 130), Leg(pair.put, Side.SELL, 130)))
        self.assertEqual(MODEL.contract_of(basket), pair)
        fill = BasketFill(basket, (130, 130), (130 * 161.0, 130 * 99.5), (25.0, 25.0))
        self.assertEqual(MODEL.fill_price(fill), 25061.5)
        self.assertEqual(MODEL.holdings(pair, -65), {pair.call: -65, pair.put: 65})
        self.assertEqual(MODEL.holdings(None, 0), {})
