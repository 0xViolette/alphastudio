"""The feed's translations: no login, no network."""

import unittest
from types import SimpleNamespace as NS
from unittest import mock

import pandas as pd
from nubra_python_sdk.start_sdk import InitNubraSdk

from live.broker import Index, Market, Quote
from live.nubra import feed as nubra_feed
from live.nubra.contracts import Contracts, from_master
from live.nubra.feed import NubraFeed, quote
from live.nubra.history import MinuteHistory
from live.nubra.sdk import HTTP_TIMEOUT, Nubra, bound, isolated_sdk, seconds, with_timeout
from market.history import HistoryReply, HistoryRequest
from market.instrument import Instrument

MASTER = pd.DataFrame({
    "asset": ["NIFTY", "NIFTY", "NIFTY", "BANKNIFTY"],
    "derivative_type": ["OPT", "OPT", "OPT", "OPT"],
    "asset_type": ["INDEX_FO"] * 4,
    "expiry": [20261229, 20270126, 20261229, 20261229],
    "strike_price": [2540000, 2545000, 2540000, 5000000],
    "option_type": ["CE", "CE", "PE", "CE"],
    "ref_id": [1, 2, 3, 4],
    "lot_size": [65] * 4,
    "tick_size": [5] * 4,
})


class SdkTest(unittest.TestCase):
    def test_seconds(self):
        for ts in (1_800_000_000, 1_800_000_000_000, 1_800_000_000_000_000, 1_800_000_000_000_000_000):
            self.assertAlmostEqual(seconds(ts), 1_800_000_000.0)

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
        self.assertIs(bound(MarketData, Prod).HEADERS, Prod.HEADERS)
        self.assertNotIn("Authorization", MarketData.HEADERS)

    def test_every_http_call_has_a_timeout(self):
        sent = []
        session = NS(request=lambda method, url, **kwargs: sent.append(kwargs))
        with_timeout(NS(client=NS(session=session))).client.session.request("get", "u", json={})
        self.assertEqual(sent, [{"timeout": HTTP_TIMEOUT, "json": {}}])


class ContractsTest(unittest.TestCase):
    def test_nifty_options(self):
        c = from_master(MASTER)
        self.assertEqual(c.ref_of, {Instrument("20261229", 25400, "CE"): 1, Instrument("20270126", 25450, "CE"): 2,
                                  Instrument("20261229", 25400, "PE"): 3})
        self.assertEqual((c.lot_size, c.tick), (65, 0.05))
        self.assertEqual(c.market(), Market(("20261229", "20270126"), 65, 0.05))

    def test_symbol(self):
        self.assertEqual(Instrument("20261229", 25400, "CE").symbol, "NIFTY26DEC25400CE")


class QuoteTest(unittest.TestCase):
    def test_quote(self):
        book = NS(timestamp=1_800_000_000_000_000_000, bids=[NS(price=16150)], asks=[])
        call = Instrument("20261229", 25400, "CE")
        self.assertEqual(quote(call, book), Quote(1_800_000_000.0, call, bid=161.5, ask=None))


class FakeSocket:
    """The SDK's market-data socket: connects at once and remembers what it was asked to subscribe."""

    def __init__(self, client, on_index_data, on_orderbook_data, on_error, on_close):
        self.on_index, self.on_book = on_index_data, on_orderbook_data
        self.connected, self.closed, self.subscribed = False, False, []

    def connect(self):
        self.connected = True

    def subscribe(self, symbols, data_type, exchange=None):
        self.subscribed.append((data_type, tuple(symbols)))

    def close(self):
        self.closed = True


class FeedTest(unittest.TestCase):
    def test_a_reconnect_makes_a_new_socket_with_everything_subscribed_and_listens_only_to_it(self):
        call = Instrument("20261229", 25400, "CE")
        with mock.patch.object(nubra_feed.websocketdata, "NubraDataSocket", FakeSocket):
            feed, got = NubraFeed(Nubra(None, None, None, None), Contracts({call: 11}, 65, 0.05)), []
            feed.start(got.append)
            feed.subscribe([call])
            first = feed.socket
            feed.reconnect()
            with feed.reconnecting:  # until the reconnect's thread is done
                second = feed.socket
        self.assertTrue(first.closed)
        self.assertEqual(second.subscribed, [("index", ("NIFTY",)), ("orderbook", ("11",))])
        index = NS(index_value=2_540_000, timestamp=1_800_000_000_000_000_000)
        first.on_index(index)
        second.on_index(index)
        self.assertEqual(got, [Index(1_800_000_000.0, 25400.0)])


class FakeMarketData:
    def __init__(self):
        self.requests = []

    def historical_data(self, request):
        self.requests.append(request)
        def chart(v):
            points = lambda value: [NS(timestamp=1_800_000_030_000_000_000, value=value)]
            return NS(**{f: points(v + offset) for f, offset in zip(("open", "high", "low", "close"), (0, 500, -300, 100))
                         if f in request["fields"]})

        return NS(result=[NS(values=[{name: chart(2_540_000 if name == "NIFTY" else 12_000)}
                                     for name in request["values"]])])


class HistoryTest(unittest.TestCase):
    def history(self):
        return MinuteHistory(Nubra(client=None, market_data=FakeMarketData(), trader=None, portfolio=None))

    def test_index(self):
        history = self.history()
        reply = history.answer(HistoryRequest("warmup-index", 1_799_990_000, 1_800_000_000, instruments=None))
        self.assertEqual(reply, HistoryReply("warmup-index", index=((1_800_000_000, 25401.0),)))
        self.assertEqual(history.market_data.requests[0]["fields"], ["close"])
        self.assertEqual(history.market_data.requests[0]["startDate"], "2027-01-15T05:13:20.000Z")

    def test_legs_in_batches(self):
        history = self.history()
        wanted = tuple(Instrument("20261229", 25000 + 100 * k, "CE") for k in range(12))
        reply = history.answer(HistoryRequest("warmup-legs", 0, 1, wanted))
        self.assertEqual([len(request["values"]) for request in history.market_data.requests], [10, 2])
        self.assertEqual(len(reply.legs), 12)
        self.assertEqual(reply.legs[wanted[0]], ((1_800_000_000, 120.0, 125.0, 117.0, 121.0),))  # open to close


if __name__ == "__main__":
    unittest.main()
