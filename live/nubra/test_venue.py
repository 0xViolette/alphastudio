"""The venue against a fake SDK: no login, no network."""

import unittest
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest import mock

from live.broker import CheckMargin, Holding, LegFill, OrderLeg, OrderUpdate, Place, Positions, VenueStatus
from live.nubra import venue as nubra_venue
from live.nubra.contracts import Contracts
from live.nubra.sdk import Nubra
from nubra_python_sdk.interceptor.errors import BadRequestError

from live.nubra.venue import NubraVenue, order_update, plain_order, positions_of, strategy_order, tag_of
from market.basket import Side
from market.instrument import Instrument

REFS = {Instrument("20261229", 25900, "CE"): 11, Instrument("20261229", 25900, "PE"): 12}
INSTRUMENTS = {ref: key for key, ref in REFS.items()}


CALL, PUT = Instrument("20261229", 25900, "CE"), Instrument("20261229", 25900, "PE")


def leg(right, side, limit, qty=65):
    return OrderLeg(CALL if right == "CE" else PUT, Side(side), qty, limit)


LONG = (leg("CE", "buy", 481.95), leg("PE", "sell", 343.55))


def ws_order(order_id, status, filled=0, call=0, put=0, rejection=None):
    """A websocket order snapshot (snake_case), prices in paise."""
    return NS(intent_order_id=order_id, order_status=status, rejection_msg=rejection, legs=[
        NS(ref_id=11, filled_qty=filled, filled_price=call),
        NS(ref_id=12, filled_qty=-filled, filled_price=put),
    ])


def replace_ns(namespace, **changes):
    return NS(**{**vars(namespace), **changes})


class FakeTrader:
    def __init__(self, venue=None):
        self.created, self.cancelled, self.venue, self.before_return = [], [], venue, None
        self.margin = 100
        self.open, self.cancels_work = [], True  # orders open at Nubra from earlier processes

    def create_order(self, payload):
        self.created.append(payload)
        if self.before_return:
            self.before_return()
        return NS(orders=[NS(intentOrderId=7, status="INTENT_ORDER_STATUS_OPEN", legs=[])])

    def cancel_orders_sentinel(self, request):
        self.cancelled.append(request)
        if self.cancels_work:
            ids = {r["orderId"] for r in request}
            self.open = [o for o in self.open if o.intentOrderId not in ids]

    def orders(self, status, strat_tags):
        return NS(orders={"OPEN": list(self.open)}) if self.open else []

    def get_order(self, ids):
        self.fetched = ids
        return [NS(intentOrderId=7, status="INTENT_ORDER_STATUS_EXECUTED",
                   legs=[NS(refId=11, filledQty=65, filledPrice=48200), NS(refId=12, filledQty=-65, filledPrice=34400)])]

    def get_margin(self, payload):
        self.margin_payload = payload
        return NS(totalFundsRequired=self.margin)


class FakePortfolio:
    available = 150

    def funds(self):
        return NS(portFundsAndMargin=NS(netMarginAvailable=self.available))

    def positions(self):
        return NS(portfolio=NS(positions=[NS(refId=11, netQuantity=65), NS(refId=12, netQuantity=-65)]))


def venue():
    sent = []
    nubra = Nubra(client=None, market_data=None, trader=FakeTrader(), portfolio=FakePortfolio())
    v = NubraVenue(nubra, Contracts(REFS, 65, 0.05), "rheo-baseline")
    v.emit, v.out = sent.append, sent
    return v


def drain(sent):
    out = list(sent)
    sent.clear()
    return out


class StrategyOrderTest(unittest.TestCase):
    def test_long_synthetic(self):
        order = strategy_order(LONG, REFS, 0.05, "rheo-baseline")
        self.assertEqual(order["legs"], [{"refId": 11, "unitQty": 1}, {"refId": 12, "unitQty": -1}])
        self.assertEqual(order["qty"], 65)
        self.assertEqual(order["side"], "BUY")
        self.assertEqual(order["entryPrice"], 13840)  # 481.95 - 343.55, in paise
        self.assertEqual((order["priceType"], order["validityType"]), ("LIMIT", "DAY"))
        self.assertEqual(order["stratTags"], ["rheo-baseline"])

    def test_net_price_can_be_negative_and_snaps_to_tick(self):
        legs = (leg("CE", "buy", 373.55), leg("PE", "sell", 434.02))
        self.assertEqual(strategy_order(legs, REFS, 0.05, "t")["entryPrice"], -6045)

    def test_short_synthetic_flips_the_legs(self):
        legs = (leg("CE", "sell", 480.6), leg("PE", "buy", 344.8))
        order = strategy_order(legs, REFS, 0.05, "t")
        self.assertEqual(order["legs"], [{"refId": 11, "unitQty": -1}, {"refId": 12, "unitQty": 1}])
        self.assertEqual(order["entryPrice"], -13580)

    def test_market_order_has_no_price(self):
        order = strategy_order(LONG, REFS, 0.05, "t", market=True)
        self.assertNotIn("entryPrice", order)
        self.assertEqual((order["priceType"], order["validityType"]), ("MARKET", "IOC"))

    def test_unequal_legs_are_refused(self):
        with self.assertRaises(ValueError):
            strategy_order((leg("CE", "buy", 1.0), leg("PE", "sell", 1.0, qty=130)), REFS, 0.05, "t")

    def test_one_leg_is_a_plain_order_with_its_own_side_and_a_positive_price(self):
        self.assertEqual(plain_order(leg("PE", "sell", 343.57), REFS, 0.05, "rheo-x"),
                         {"refId": 12, "qty": 65, "side": "SELL", "deliveryType": "CNC", "executionMode": "ENTRY",
                          "priceType": "LIMIT", "validityType": "DAY", "entryPrice": 34355, "stratTags": ["rheo-x"]})

    def test_tag(self):
        self.assertEqual(tag_of("chandelier_35"), "rheo-chandelier-35")


class MessagesTest(unittest.TestCase):
    def test_executed_websocket_snapshot(self):
        msg = order_update("e1", ws_order(7, "INTENT_ORDER_STATUS_EXECUTED", 65, 48200, 34400), INSTRUMENTS)
        self.assertTrue(msg.closed)
        self.assertEqual(msg.fills, (LegFill(CALL, 65, 482.0), LegFill(PUT, 65, 344.0)))

    def test_open_rest_snapshot(self):
        rest = NS(intentOrderId=7, status="INTENT_ORDER_STATUS_OPEN", legs=[NS(refId=11, filledQty=0, filledPrice=0)])
        self.assertEqual(order_update("e1", rest, INSTRUMENTS),
                         OrderUpdate("e1", (), closed=False, broker_id=7, status="OPEN"))

    def test_rejected_snapshot_has_its_reason(self):
        msg = order_update("e1", ws_order(7, "INTENT_ORDER_STATUS_REJECTED", rejection="price band"), INSTRUMENTS)
        self.assertEqual((msg.closed, msg.rejected, msg.broker_id, msg.status, msg.reason),
                         (True, True, 7, "REJECTED", "price band"))
        self.assertFalse(order_update("e1", ws_order(7, "INTENT_ORDER_STATUS_CANCELLED"), INSTRUMENTS).rejected)

    def test_a_plain_order_is_its_own_leg(self):
        ws = NS(intent_order_id=7, order_status="INTENT_ORDER_STATUS_EXECUTED", rejection_msg=None, legs=None,
                ref_id=12, filled_qty=65, filled_price=34400)
        rest = NS(intentOrderId=7, status="INTENT_ORDER_STATUS_EXECUTED", legs=[], refId=11, filledQty=65,
                  filledPrice=48200)
        self.assertEqual(order_update("e1", ws, INSTRUMENTS).fills, (LegFill(PUT, 65, 344.0),))
        self.assertEqual(order_update("e1", rest, INSTRUMENTS).fills, (LegFill(CALL, 65, 482.0),))

    def test_nubras_times_in_seconds(self):
        ns = 1_796_722_321_887_248_368
        ws = replace_ns(ws_order(7, "INTENT_ORDER_STATUS_EXECUTED", 65, 48200, 34400),
                        nubra_timestamps=NS(intent_created_at=ns, sent_to_colo_at=ns + 7_462_000,
                                            filled_at=ns + 344_254_000))
        rest = NS(intentOrderId=7, status="INTENT_ORDER_STATUS_EXECUTED", legs=[], timestamps={
            "intentCreatedAt": "2026-12-08T09:32:01.887248368Z", "sentToColoAt": "2026-12-08T09:32:01.894710368Z"})
        for snapshot in (ws, rest):
            msg = order_update("e1", snapshot, INSTRUMENTS)
            self.assertAlmostEqual(msg.received_at, ns / 1e9, places=3)
            self.assertAlmostEqual(msg.sent_at - msg.received_at, 0.007462, places=5)
        self.assertAlmostEqual(order_update("e1", ws, INSTRUMENTS).filled_at - ns / 1e9, 0.344254, places=5)
        self.assertIsNone(order_update("e1", rest, INSTRUMENTS).filled_at)

    def test_positions_keep_known_nonzero_legs(self):
        held = [NS(refId=11, netQuantity=65), NS(refId=99, netQuantity=5), NS(refId=12, netQuantity=0)]
        self.assertEqual(positions_of(held, INSTRUMENTS), Positions((Holding(CALL, 65),)))


class VenueTest(unittest.TestCase):
    def test_place_then_fill(self):
        v = venue()
        v.place(Place("e1", LONG))
        self.assertEqual(drain(v.out), [OrderUpdate("e1", (), closed=False, broker_id=7, status="OPEN")])
        v.on_update(NS(intent_order_response=ws_order(7, "INTENT_ORDER_STATUS_EXECUTED", 65, 48200, 34400)))
        [msg] = drain(v.out)
        self.assertTrue(msg.closed)
        self.assertEqual(len(msg.fills), 2)
        # nothing follows a closed update
        v.on_update(NS(intent_order_response=ws_order(7, "INTENT_ORDER_STATUS_EXECUTED", 65, 48200, 34400)))
        self.assertEqual(drain(v.out), [])

    def test_update_before_create_returns(self):
        v = venue()
        v.trader.before_return = lambda: v.on_update(
            NS(intent_order_response=ws_order(7, "INTENT_ORDER_STATUS_EXECUTED", 65, 48200, 34400)))
        v.place(Place("e1", LONG))
        [msg] = drain(v.out)
        self.assertTrue(msg.closed)
        self.assertEqual(msg.fills[0].filled, 65)

    def test_a_refused_place_raises(self):
        v = venue()
        v.trader.create_order = lambda payload: {"error": "bad"}
        with self.assertRaisesRegex(RuntimeError, "create_order returned"):
            v.place(Place("e1", LONG))
        self.assertEqual(drain(v.out), [])

    def test_cancel(self):
        v = venue()
        v.cancel("unknown")
        v.place(Place("e1", LONG))
        v.cancel("e1")
        self.assertEqual(v.trader.cancelled, [[{"orderId": 7}]])
        v.on_update(NS(intent_order_response=ws_order(7, "INTENT_ORDER_STATUS_CANCELLED")))
        v.cancel("e1")  # already closed: not sent again
        self.assertEqual(len(v.trader.cancelled), 1)

    def test_margin(self):
        v = venue()
        self.assertTrue(v.margin_ok(CheckMargin("e1", tuple(replace(l, limit=0.0) for l in LONG))))
        self.assertEqual(v.trader.margin_payload["requestType"], "NEW")
        v.trader.margin = 200
        self.assertFalse(v.margin_ok(CheckMargin("e2", LONG)))

    def test_margin_without_funds_check(self):
        v = venue()
        v.check_funds = False
        v.trader.margin = 10**9
        self.assertTrue(v.margin_ok(CheckMargin("e1", LONG)))
        v.trader.margin = None  # Nubra couldn't price it
        self.assertFalse(v.margin_ok(CheckMargin("e2", LONG)))

    def test_reconnect_fetches_open_orders(self):
        v = venue()
        v.place(Place("e1", LONG))
        drain(v.out)
        v.on_close("dropped")
        v.on_connect("WebSocket Connected!")
        msgs = drain(v.out)
        self.assertEqual(msgs[0], VenueStatus(connected=False))
        self.assertEqual(msgs[1], VenueStatus(connected=True))
        self.assertEqual(v.trader.fetched, [7])
        self.assertTrue(msgs[2].closed)  # the fill made while disconnected
        self.assertEqual([fill.filled for fill in msgs[2].fills], [65, 65])
        v.on_connect("again")  # nothing left open: nothing fetched
        self.assertEqual(drain(v.out), [VenueStatus(connected=True)])

    def test_an_order_asked_for_is_fetched_and_emitted(self):
        v = venue()
        v.request_order("unknown")  # never placed: nothing to ask
        v.place(Place("e1", LONG))
        drain(v.out)
        v.request_order("e1")
        [msg] = drain(v.out)
        self.assertEqual((v.trader.fetched, msg.id, msg.closed), ([7], "e1", True))
        v.request_order("e1")  # closed already: nothing follows
        self.assertEqual(drain(v.out), [])

    def test_close_cancels_the_orders_still_open_and_waits_until_none_are(self):
        v = venue()
        v.place(Place("e1", LONG))
        v.trader.open = [NS(intentOrderId=7, status="INTENT_ORDER_STATUS_OPEN", stratTags=["rheo-baseline"])]
        v.close()
        self.assertEqual((v.trader.cancelled, v.trader.open), ([[{"orderId": 7}]], []))
        v.close()  # nothing open: nothing sent
        self.assertEqual(len(v.trader.cancelled), 1)

    def test_close_says_when_an_order_will_not_cancel(self):
        v = venue()
        v.trader.open, v.trader.cancels_work = [NS(intentOrderId=7, status="OPEN", stratTags=["rheo-baseline"])], False
        v.cancel_leftovers = lambda: NubraVenue.cancel_leftovers(v, wait=0)
        with self.assertRaisesRegex(RuntimeError, r"still open at Nubra after cancelling: \[7\]"):
            v.close()

    def test_start_cancels_the_orders_an_earlier_process_left_open(self):
        v = venue()
        open_order = lambda id, tag, status="INTENT_ORDER_STATUS_OPEN": NS(intentOrderId=id, status=status,
                                                                            stratTags=[tag])
        v.trader.open = [open_order(5, "rheo-baseline"), open_order(6, "rheo-other"),
                         open_order(8, "rheo-baseline", "INTENT_ORDER_STATUS_EXECUTED")]
        v.cancel_leftovers(wait=0)
        self.assertEqual(v.trader.cancelled, [[{"orderId": 5}]])
        v.trader.cancelled.clear()
        v.cancel_leftovers(wait=0)  # none left: nothing sent
        self.assertEqual(v.trader.cancelled, [])

    def test_a_one_leg_place_is_a_plain_order(self):
        v = venue()
        v.place(Place("e1.3", (leg("PE", "sell", 343.55),)))
        [payload] = v.trader.created
        self.assertEqual((payload["refId"], payload["side"], payload["entryPrice"], "legs" in payload),
                         (12, "SELL", 34355, False))

    def test_a_cancel_already_in_progress_is_waited_out(self):
        v = venue()
        v.trader.open = [NS(intentOrderId=5, status="OPEN", stratTags=["rheo-baseline"])]
        refusals, cancel = [BadRequestError("Cancellation in progress. Hold on.")], v.trader.cancel_orders_sentinel

        def refuse_once(request):
            if refusals:
                raise refusals.pop()
            cancel(request)

        v.trader.cancel_orders_sentinel = refuse_once
        v.cancel_leftovers(wait=0)
        self.assertEqual(v.trader.open, [])

    def test_a_leftover_that_will_not_cancel_stops_the_start(self):
        v = venue()
        v.trader.open, v.trader.cancels_work = [NS(intentOrderId=5, status="OPEN", stratTags=["rheo-baseline"])], False
        with self.assertRaisesRegex(RuntimeError, r"still open at Nubra after cancelling: \[5\]"):
            v.cancel_leftovers(wait=0)

    def test_positions(self):
        v = venue()
        self.assertEqual([holding.qty for holding in v.positions().holdings], [65, -65])

    def test_warming_asks_nubra_for_the_open_orders(self):
        v = venue()
        asked = []
        v.trader.orders = lambda status, strat_tags: asked.append((status, strat_tags)) or []
        v.warm()
        self.assertEqual(asked, [("OPEN", ["rheo-baseline"])])

    def test_warming_is_skipped_while_an_order_is_being_placed(self):
        v = venue()
        v.trader.orders = lambda status, strat_tags: self.fail("warmed during a place")
        v.trader.before_return = v.warm
        v.place(Place("e1", LONG))

    def test_a_failed_warming_is_only_said(self):
        v = venue()
        v.trader.orders = mock.Mock(side_effect=ConnectionError("down"))
        v.warm()
        v.warm()  # the connection is free again
        self.assertEqual(v.trader.orders.call_count, 2)

    def test_close_stops_the_warming(self):
        with (mock.patch.object(nubra_venue.orderupdate, "OrderUpdate", FakeOrderSocket),
              mock.patch.object(nubra_venue, "close_socket", FakeOrderSocket.close)):
            v = venue()
            v.start(v.out.append)
            v.close()
        self.assertTrue(v.stopped.is_set())

    def test_a_reconnect_makes_a_new_order_socket_and_listens_only_to_it(self):
        with (mock.patch.object(nubra_venue.orderupdate, "OrderUpdate", FakeOrderSocket),
              mock.patch.object(nubra_venue, "close_socket", FakeOrderSocket.close)):
            v = venue()
            v.start(v.out.append)
            first = v.socket
            v.reconnect()
            with v.reconnecting:  # until the reconnect's thread is done
                second = v.socket
        self.assertTrue(first.closed and second.connected)
        first.on_connect("late")
        first.on_close("late")
        second.on_connect("WebSocket Connected!")
        self.assertEqual(drain(v.out), [VenueStatus(connected=True)])  # the old socket's close went unheard


class FakeOrderSocket:
    """The SDK's order-update socket: connects at once, and its close calls on_close like the SDK's."""

    def __init__(self, client, on_order_update, on_trade_update, on_error, on_connect, on_close):
        self.on_connect, self.on_close = on_connect, on_close
        self.connected = self.closed = False

    def connect(self):
        self.connected = True

    def close(self):
        self.closed = True
        self.on_close("WebSocket closed")


if __name__ == "__main__":
    unittest.main()
