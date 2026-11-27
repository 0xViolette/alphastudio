"""Offline checks of the UAT venue against a fake SDK (no login, no network)."""

import queue
import unittest
from types import SimpleNamespace as NS

from adapters.nubra.venue import Venue, order_update, positions_message, strategy_order, tag_of

REFS = {("20261229", 25900, "CE"): 11, ("20261229", 25900, "PE"): 12}
INSTRUMENTS = {ref: key for key, ref in REFS.items()}


def leg(right, side, limit, qty=65):
    return {"expiry": "20261229", "strike": 25900.0, "right": right, "side": side, "qty": qty, "limit": limit}


LONG = [leg("CE", "buy", 481.95), leg("PE", "sell", 343.55)]


def ws_order(order_id, status, filled=0, call=0, put=0, rejection=None):
    """A websocket order snapshot (snake_case), prices in paise."""
    return NS(intent_order_id=order_id, order_status=status, rejection_msg=rejection, legs=[
        NS(ref_id=11, filled_qty=filled, filled_price=call),
        NS(ref_id=12, filled_qty=-filled, filled_price=put),
    ])


class FakeTrader:
    def __init__(self, venue=None):
        self.created, self.cancelled, self.venue, self.before_return = [], [], venue, None
        self.margin = 100

    def create_order(self, payload):
        self.created.append(payload)
        if self.before_return:
            self.before_return()
        return NS(orders=[NS(intentOrderId=7, status="INTENT_ORDER_STATUS_OPEN", legs=[])])

    def cancel_orders_sentinel(self, request):
        self.cancelled.append(request)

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
    v = Venue(None, queue.Queue(), "rheo-baseline", trader=FakeTrader(), portfolio=FakePortfolio())
    v.refs, v.instruments, v.tick = REFS, INSTRUMENTS, 0.05
    return v


def drain(q):
    out = []
    while not q.empty():
        out.append(q.get())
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
        legs = [leg("CE", "buy", 373.55), leg("PE", "sell", 434.02)]
        self.assertEqual(strategy_order(legs, REFS, 0.05, "t")["entryPrice"], -6045)

    def test_short_synthetic_flips_the_legs(self):
        legs = [leg("CE", "sell", 480.6), leg("PE", "buy", 344.8)]
        order = strategy_order(legs, REFS, 0.05, "t")
        self.assertEqual(order["legs"], [{"refId": 11, "unitQty": -1}, {"refId": 12, "unitQty": 1}])
        self.assertEqual(order["entryPrice"], -13580)

    def test_market_order_has_no_price(self):
        order = strategy_order(LONG, REFS, 0.05, "t", market=True)
        self.assertNotIn("entryPrice", order)
        self.assertEqual((order["priceType"], order["validityType"]), ("MARKET", "IOC"))

    def test_unequal_legs_are_refused(self):
        with self.assertRaises(ValueError):
            strategy_order([leg("CE", "buy", 1.0), leg("PE", "sell", 1.0, qty=130)], REFS, 0.05, "t")

    def test_tag(self):
        self.assertEqual(tag_of("chandelier_35"), "rheo-chandelier-35")


class MessagesTest(unittest.TestCase):
    def test_executed_websocket_snapshot(self):
        msg = order_update("e1", ws_order(7, "INTENT_ORDER_STATUS_EXECUTED", 65, 48200, 34400), INSTRUMENTS)
        self.assertTrue(msg["closed"])
        self.assertEqual(msg["fills"], [
            {"expiry": "20261229", "strike": 25900, "right": "CE", "filled": 65, "avg_price": 482.0},
            {"expiry": "20261229", "strike": 25900, "right": "PE", "filled": 65, "avg_price": 344.0},
        ])

    def test_open_rest_snapshot(self):
        rest = NS(status="INTENT_ORDER_STATUS_OPEN", legs=[NS(refId=11, filledQty=0, filledPrice=0)])
        self.assertEqual(order_update("e1", rest, INSTRUMENTS),
                         {"type": "order_update", "id": "e1", "fills": [], "closed": False})

    def test_positions_keep_known_nonzero_legs(self):
        positions = [NS(refId=11, netQuantity=65), NS(refId=99, netQuantity=5), NS(refId=12, netQuantity=0)]
        self.assertEqual(positions_message(positions, INSTRUMENTS)["legs"],
                         [{"expiry": "20261229", "strike": 25900, "right": "CE", "qty": 65}])


class VenueTest(unittest.TestCase):
    def test_place_then_fill(self):
        v = venue()
        v.handle({"type": "place", "id": "e1", "legs": LONG})
        self.assertEqual(drain(v.out), [{"type": "order_update", "id": "e1", "fills": [], "closed": False}])
        v.on_update(NS(intent_order_response=ws_order(7, "INTENT_ORDER_STATUS_EXECUTED", 65, 48200, 34400)))
        [msg] = drain(v.out)
        self.assertTrue(msg["closed"])
        self.assertEqual(len(msg["fills"]), 2)
        # nothing follows a closed update
        v.on_update(NS(intent_order_response=ws_order(7, "INTENT_ORDER_STATUS_EXECUTED", 65, 48200, 34400)))
        self.assertEqual(drain(v.out), [])

    def test_update_before_create_returns(self):
        v = venue()
        v.trader.before_return = lambda: v.on_update(
            NS(intent_order_response=ws_order(7, "INTENT_ORDER_STATUS_EXECUTED", 65, 48200, 34400)))
        v.handle({"type": "place", "id": "e1", "legs": LONG})
        [msg] = drain(v.out)
        self.assertTrue(msg["closed"])
        self.assertEqual(msg["fills"][0]["filled"], 65)

    def test_failed_place_closes_the_order(self):
        v = venue()
        v.trader.create_order = lambda payload: {"error": "bad"}
        v.handle({"type": "place", "id": "e1", "legs": LONG})
        self.assertEqual(drain(v.out), [{"type": "order_update", "id": "e1", "fills": [], "closed": True}])

    def test_cancel(self):
        v = venue()
        v.handle({"type": "cancel", "id": "unknown"})
        v.handle({"type": "place", "id": "e1", "legs": LONG})
        v.handle({"type": "cancel", "id": "e1"})
        self.assertEqual(v.trader.cancelled, [[{"orderId": 7}]])
        v.on_update(NS(intent_order_response=ws_order(7, "INTENT_ORDER_STATUS_CANCELLED")))
        v.handle({"type": "cancel", "id": "e1"})  # already closed: not sent again
        self.assertEqual(len(v.trader.cancelled), 1)

    def test_margin(self):
        v = venue()
        v.handle({"type": "check_margin", "id": "e1", "legs": [dict(l, limit=0.0) for l in LONG]})
        self.assertEqual(drain(v.out), [{"type": "margin", "id": "e1", "ok": True}])
        self.assertEqual(v.trader.margin_payload["requestType"], "NEW")
        v.trader.margin = 200
        v.handle({"type": "check_margin", "id": "e2", "legs": LONG})
        self.assertEqual(drain(v.out), [{"type": "margin", "id": "e2", "ok": False}])

    def test_margin_without_funds_check(self):
        v = venue()
        v.check_funds = False
        v.trader.margin = 10**9
        v.handle({"type": "check_margin", "id": "e1", "legs": LONG})
        self.assertEqual(drain(v.out), [{"type": "margin", "id": "e1", "ok": True}])
        v.trader.margin = None  # Nubra couldn't price it
        v.handle({"type": "check_margin", "id": "e2", "legs": LONG})
        self.assertEqual(drain(v.out), [{"type": "margin", "id": "e2", "ok": False}])

    def test_margin_error_refuses(self):
        v = venue()
        v.trader.get_margin = lambda payload: 1 / 0
        v.handle({"type": "check_margin", "id": "e1", "legs": LONG})
        self.assertEqual(drain(v.out), [{"type": "margin", "id": "e1", "ok": False}])

    def test_positions(self):
        v = venue()
        v.handle({"type": "request_positions"})
        [msg] = drain(v.out)
        self.assertEqual([l["qty"] for l in msg["legs"]], [65, -65])


if __name__ == "__main__":
    unittest.main()
