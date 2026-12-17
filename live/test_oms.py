"""Order management: margin, limits, reprices, leg completion, cancels, fees, and tickets of
several baskets (ported from rheo-live's test_engine and test_safety)."""

import unittest

from live import oms
from live.broker import Cancel, CheckMargin, LegFill, Margin, OrderLeg, OrderUpdate, Place, RequestOrder
from market.basket import Basket, Leg, Side
from market.book import Book
from market.instrument import Pair

PAIR = Pair("20261229", 25000)
NEXT = Pair("20261229", 25100)
POLICY = oms.Policy(room=0.1, timeout=5, max_reprices=3, max_completions=3)  # limits 2 ticks out


def fee(side, price, units):
    return 1.0 + (0.5 if side is Side.SELL else 0.0)  # per order and leg, whatever the size


def quoted(*pairs):
    b = Book()
    for p in pairs or (PAIR, NEXT):
        b = b.quote(0, p.call, 160.5, 161.5).quote(0, p.put, 99.5, 100.5)
    return b


def basket(pair=PAIR, side=Side.BUY, qty=65, opens=False):
    return Basket((Leg(pair.call, side, qty), Leg(pair.put, side.opposite, qty)), opens)


def update(id, *fills, closed=True, **kw):
    return OrderUpdate(id, tuple(LegFill(i, q, p) for i, q, p in fills), closed, **kw)


class Run:
    """An execution and everything it sent."""

    def __init__(self, *baskets, book=None):
        self.book = book or quoted()
        self.e, commands, self.status = oms.start(baskets, self.book, 0.0, seq=1, policy=POLICY, tick=0.05, fee=fee)
        self.commands = list(commands)

    def _then(self, step):
        self.e, commands, self.status = step
        self.commands += commands
        return self

    def update(self, *args, **kw):
        return self._then(oms.on_update(self.e, self.book, 0.0, update(*args, **kw)))

    def margin(self, id, ok, now=0.0):
        return self._then(oms.on_margin(self.e, self.book, now, Margin(id, ok)))

    def clock(self, now):
        return self._then(oms.on_clock(self.e, self.book, now))

    def places(self):
        return [c for c in self.commands if isinstance(c, Place)]

    def cancels(self):
        return [c for c in self.commands if isinstance(c, Cancel)]


class OmsTest(unittest.TestCase):
    def test_limits_at_the_touch_plus_two_ticks(self):
        r = Run(basket())
        self.assertEqual(r.commands, [Place("e1.1", (OrderLeg(PAIR.call, Side.BUY, 65, 161.6),
                                                     OrderLeg(PAIR.put, Side.SELL, 65, 99.4)))])
        r.update("e1.1", (PAIR.call, 65, 161.0), (PAIR.put, 65, 99.75))
        self.assertIsInstance(r.status, oms.Done)
        (f,) = r.status.fills
        self.assertEqual((f.filled, f.values, f.fees), ((65, 65), (65 * 161.0, 65 * 99.75), (1.0, 1.5)))

    def test_limits_go_the_room_past_the_touch_doubling_with_each_order(self):
        policy = oms.Policy(room=1.0, timeout=5)
        e, (first,), _ = oms.start((basket(),), quoted(), 0.0, seq=1, policy=policy, tick=0.05, fee=fee)
        self.assertEqual([leg.limit for leg in first.legs], [162.5, 98.5])
        e, _, _ = oms.on_clock(e, quoted(), 5.0)
        e, (second,), _ = oms.on_update(e, quoted(), 5.0, update("e1.1"))
        self.assertEqual([leg.limit for leg in second.legs], [163.5, 97.5])

    def test_an_overfill_fails_the_basket_and_cancels_an_open_order(self):
        r = Run(basket()).update("e1.1", (PAIR.call, 130, 161.0), closed=False)
        self.assertEqual(r.status.reason, "the venue reported an impossible fill on e1.1")
        self.assertEqual((len(r.places()), r.cancels()), (1, [Cancel("e1.1")]))
        self.assertEqual(r.status.fills[0].filled, (130, 0))

    def test_a_fill_without_a_price_waits_for_its_price_but_fails_a_closed_order(self):
        r = Run(basket()).update("e1.1", (PAIR.call, 65, 0.0), closed=False)
        self.assertIsInstance(r.status, oms.Running)
        r.update("e1.1", (PAIR.call, 65, 161.0), (PAIR.put, 65, 0.0))
        self.assertEqual(r.status.reason, "the venue reported an impossible fill on e1.1")
        self.assertEqual((len(r.places()), r.cancels()), (1, []))

    def test_a_sell_limit_is_never_below_one_tick(self):
        cheap = Book().quote(0, PAIR.call, 0.05, 0.1).quote(0, PAIR.put, 0.05, 0.1)
        _, (place,), _ = oms.start((basket(side=Side.SELL),), cheap, 0, seq=1, policy=POLICY, tick=0.05, fee=fee)
        self.assertEqual([leg.limit for leg in place.legs], [0.05, 0.2])

    def test_an_opening_basket_checks_margin_first(self):
        r = Run(basket(opens=True))
        self.assertEqual(r.commands, [CheckMargin("e1.1", (OrderLeg(PAIR.call, Side.BUY, 65, 0.0),
                                                           OrderLeg(PAIR.put, Side.SELL, 65, 0.0)))])
        r.margin("e1.0", True)  # someone else's answer
        self.assertEqual(len(r.commands), 1)
        r.margin("e1.1", True)
        self.assertEqual([p.id for p in r.places()], ["e1.2"])

    def test_a_refused_margin_check_is_asked_again_while_margin_frees_up(self):
        r = Run(basket(opens=True)).margin("e1.1", False)
        r.clock(0.25)  # too soon to ask again
        r.clock(0.5)
        self.assertEqual([c.id for c in r.commands if isinstance(c, CheckMargin)], ["e1.1", "e1.1"])
        r.margin("e1.1", True, now=0.5)
        self.assertEqual([p.id for p in r.places()], ["e1.2"])

    def test_margin_rejected(self):
        r = Run(basket(opens=True)).margin("e1.1", False).clock(2.5).margin("e1.1", False, now=2.5)
        self.assertIsInstance(r.status, oms.Running)
        r.clock(3.0).margin("e1.1", False, now=3.0)
        self.assertEqual((r.status.reason, r.places()), ("margin check failed", []))
        self.assertEqual(r.status.fills[0].matched, 0)

    def test_a_rejected_entry_fails_the_basket_at_once(self):
        r = Run(basket(opens=True)).margin("e1.1", True)
        r.update("e1.2", (PAIR.call, 65, 161.0), rejected=True, reason="RMS: price band")
        self.assertEqual((r.status.reason, len(r.places())), ("e1.2 rejected (RMS: price band)", 1))
        self.assertEqual(r.status.fills[0].filled, (65, 0))  # what it filled is kept

    def test_a_rejected_exit_is_sent_again_a_timeout_later(self):
        r = Run(basket()).update("e1.1", (PAIR.call, 65, 161.0), rejected=True, reason="RMS: price band")
        self.assertEqual(r.status, oms.Running("e1.1 rejected (RMS: price band)"))
        r.clock(4.9)
        self.assertEqual(len(r.places()), 1)
        r.clock(5.0)  # what it filled is kept: the next order completes the put, its room started over
        self.assertEqual(r.places()[-1].legs, (OrderLeg(PAIR.put, Side.SELL, 65, 99.4),))
        r.update("e1.2", rejected=True)
        self.assertEqual(r.status, oms.RUNNING)  # alerted once
        r.clock(10.0).update("e1.3", (PAIR.put, 65, 99.0))
        self.assertEqual(r.status.fills[0].matched, 65)

    def test_margin_timeout(self):
        r = Run(basket(opens=True)).clock(4.9)
        self.assertIsInstance(r.status, oms.Running)
        r.clock(5.0)
        self.assertEqual(r.status.reason, "margin check timed out")

    def test_a_rejected_exit_starts_its_room_over(self):
        """A limit too far past the touch may be what was refused: Nubra's aggressor check, NSE's band."""
        r = Run(basket()).clock(5.0).update("e1.1").clock(10.0).update("e1.2").update("e1.3", rejected=True)
        r.clock(15.0)
        self.assertEqual([round(p.legs[0].limit, 2) for p in r.places()], [161.6, 161.7, 161.9, 161.6])

    def test_an_entrys_leg_completion_exhausted(self):
        r = Run(basket(opens=True)).margin("e1.1", True).update("e1.2", (PAIR.call, 65, 161.0), (PAIR.put, 0, 0.0))
        self.assertEqual(r.places()[1].legs, (OrderLeg(PAIR.put, Side.SELL, 65, 99.3),))  # a second order: 4 ticks
        r.update("e1.3").update("e1.4").update("e1.5")
        self.assertEqual(len(r.places()), 4)
        self.assertEqual(r.status.reason, "leg completion exhausted")
        (f,) = r.status.fills
        self.assertEqual((f.filled, f.matched), ((65, 0), 0))

    def test_an_exit_completes_past_its_budget_at_the_last_reprices_room(self):
        r = Run(basket()).update("e1.1", (PAIR.call, 65, 161.0), (PAIR.put, 0, 0.0))
        r.update("e1.2").update("e1.3").update("e1.4")
        self.assertEqual(r.status, oms.Running("leg completion exhausted"))
        r.update("e1.5")
        self.assertEqual(r.status, oms.RUNNING)  # alerted once
        self.assertEqual([round(p.legs[0].limit, 2) for p in r.places()[1:]], [99.3, 99.1, 98.7, 98.7, 98.7])
        r.update("e1.6", (PAIR.put, 65, 99.0))
        self.assertEqual(r.status.fills[0].matched, 65)

    def test_leg_completion_fills(self):
        r = Run(basket()).update("e1.1", (PAIR.call, 65, 161.0)).update("e1.2", (PAIR.put, 65, 99.0))
        (f,) = r.status.fills
        self.assertEqual((f.matched, f.avg(0), f.avg(1)), (65, 161.0, 99.0))
        self.assertEqual(f.fees, (1.0, 1.5))

    def test_an_entrys_reprices_exhausted(self):
        r = Run(basket(opens=True)).margin("e1.1", True)
        for n in range(2, 6):
            r.clock(5.0 * n)
            r.update(f"e1.{n}")
        self.assertEqual((len(r.places()), len(r.cancels())), (4, 4))
        self.assertEqual(r.status.reason, "reprices exhausted")

    def test_an_exit_goes_on_past_its_reprices_at_the_last_ones_room(self):
        r = Run(basket())
        for n in range(1, 7):
            r.clock(5.0 * n)
            r.update(f"e1.{n}")
            if n == 4:
                self.assertEqual(r.status, oms.Running("reprices exhausted"))
        self.assertEqual(r.status, oms.RUNNING)  # alerted once
        self.assertEqual([round(p.legs[0].limit, 2) for p in r.places()],
                         [161.6, 161.7, 161.9, 162.3, 162.3, 162.3, 162.3])
        r.update("e1.7", (PAIR.call, 65, 161.0), (PAIR.put, 65, 99.75))
        self.assertIsInstance(r.status, oms.Done)

    def test_an_exit_that_went_on_leaves_the_next_basket_its_own_budget(self):
        r = Run(basket(side=Side.SELL), basket(NEXT, opens=True))
        for n in range(1, 6):
            r.clock(5.0 * n)
            r.update(f"e1.{n}")
        r.update("e1.6", (PAIR.call, 65, 160.0), (PAIR.put, 65, 101.0)).margin("e2.1", True)
        self.assertEqual(r.places()[-1].legs[0].limit, 161.6)  # the reversal's open starts at the room again
        for n in range(2, 6):
            r.clock(100.0 + 5.0 * n)
            r.update(f"e2.{n}")
        self.assertEqual(r.status.reason, "reprices exhausted")
        self.assertEqual([f.matched for f in r.status.fills], [65, 0])

    def test_an_unconfirmed_cancel_asks_where_the_order_stands_then_fails(self):
        r = Run(basket()).clock(5.0)
        self.assertEqual(r.cancels(), [Cancel("e1.1")])
        r.clock(9.9)
        self.assertIsInstance(r.status, oms.Running)
        r.clock(10.0)
        self.assertEqual(r.commands[-1], RequestOrder("e1.1"))
        r.clock(14.9)
        self.assertIsInstance(r.status, oms.Running)
        r.clock(15.0)
        self.assertEqual((r.status.reason, r.cancels()), ("cancel unconfirmed", [Cancel("e1.1")] * 2))

    def test_an_unconfirmed_cancel_goes_on_once_the_venue_says_where_the_order_stands(self):
        r = Run(basket()).clock(5.0).clock(10.0)
        r.update("e1.1", (PAIR.call, 65, 161.0), (PAIR.put, 65, 99.75))  # it had filled: the update was lost
        self.assertIsInstance(r.status, oms.Done)

    def test_partial_fills_across_orders(self):
        r = Run(basket(qty=130))
        r.update("e1.1", (PAIR.call, 65, 161.0), (PAIR.put, 30, 99.0), closed=False)
        r.update("e1.1", (PAIR.call, 65, 161.0), (PAIR.put, 65, 99.5))  # cumulative: put 65 at 99.5 in all
        self.assertEqual(r.places()[1].legs, (OrderLeg(PAIR.call, Side.BUY, 65, 161.7),
                                              OrderLeg(PAIR.put, Side.SELL, 65, 99.3)))
        r.update("e1.2", (PAIR.call, 65, 162.0), (PAIR.put, 65, 99.0))
        (f,) = r.status.fills
        self.assertEqual((f.filled, f.avg(0), f.avg(1)), ((130, 130), 161.5, 99.25))
        self.assertEqual(f.fees, (2.0, 3.0))

    def test_updates_for_other_orders_are_ignored(self):
        r = Run(basket()).update("e9.1", (PAIR.call, 65, 1.0), (PAIR.put, 65, 1.0))
        self.assertIsInstance(r.status, oms.Running)
        self.assertEqual(r.e.fill.filled, (0, 0))

    def test_a_ticket_of_two_baskets(self):
        r = Run(basket(side=Side.SELL), basket(NEXT, opens=True))
        r.update("e1.1", (PAIR.call, 65, 160.0), (PAIR.put, 65, 101.0))
        self.assertEqual(r.commands[-1].id, "e2.1")  # the next basket's margin check
        r.margin("e2.1", True).update("e2.2", (NEXT.call, 65, 161.0), (NEXT.put, 65, 100.0))
        self.assertEqual([f.basket for f in r.status.fills], [basket(side=Side.SELL), basket(NEXT, opens=True)])
        self.assertEqual(r.e.seq, 2)

    def test_a_failed_second_basket_keeps_the_first(self):
        r = Run(basket(side=Side.SELL), basket(NEXT, opens=True))
        r.update("e1.1", (PAIR.call, 65, 160.0), (PAIR.put, 65, 101.0)).margin("e2.1", False, now=3.0)
        self.assertEqual([f.matched for f in r.status.fills], [65, 0])

    def test_an_entry_with_no_touch_fails(self):
        e, _, _ = oms.start((basket(opens=True),), Book(), 0, seq=1, policy=POLICY, tick=0.05, fee=fee)
        _, commands, status = oms.on_margin(e, Book(), 0, Margin("e1.1", True))
        self.assertEqual((commands, status.reason), ((), "no touch for 20261229 25000 CE"))

    def test_an_exit_with_no_touch_waits_for_one(self):
        e, commands, status = oms.start((basket(),), Book(), 0, seq=1, policy=POLICY, tick=0.05, fee=fee)
        self.assertEqual((commands, status), ((), oms.Running("no touch for 20261229 25000 CE")))
        e, commands, status = oms.on_clock(e, Book(), 5.0)
        self.assertEqual((commands, status), ((), oms.RUNNING))  # still none: tried again, alerted once
        e, commands, _ = oms.on_clock(e, quoted(), 9.9)
        self.assertEqual(commands, ())
        _, (place,), _ = oms.on_clock(e, quoted(), 10.0)
        self.assertEqual(place.id, "e1.1")

    def test_a_basket_of_one_leg(self):
        one = Basket((Leg(PAIR.call, Side.BUY, 65),), opens=False)
        r = Run(one)
        self.assertEqual(r.places()[0].legs, (OrderLeg(PAIR.call, Side.BUY, 65, 161.6),))
        r.update("e1.1", (PAIR.call, 65, 161.0))
        self.assertEqual(r.status.fills[0].matched, 65)

    def test_three_legs_complete_every_lagging_leg(self):
        third = Pair("20261229", 25200).call
        three = Basket((Leg(PAIR.call, Side.BUY, 65), Leg(PAIR.put, Side.SELL, 65), Leg(third, Side.BUY, 65)),
                       opens=False)
        r = Run(three, book=quoted().quote(0, third, 50.0, 51.0))
        r.update("e1.1", (PAIR.call, 65, 161.0), (PAIR.put, 0, 0.0), (third, 0, 0.0))
        self.assertEqual(r.places()[-1], Place("e1.2", (OrderLeg(PAIR.put, Side.SELL, 65, 99.3),
                                                        OrderLeg(third, Side.BUY, 65, 51.2))))


class MarketCloseTest(unittest.TestCase):
    """Nothing is sent at or after the close (here at 10 s); what is unfilled then is let go."""

    def closed_at_10(self, *baskets, fills=()):
        """[baskets] started before the close, the first order closing after it with [fills]."""
        e, _, _ = oms.start(baskets, quoted(), 0.0, seq=1, policy=POLICY, tick=0.05, fee=fee, closes_at=10.0)
        return oms.on_update(e, quoted(), 10.0, update("e1.1", *fills))

    def test_an_order_unfilled_at_the_close_ends_the_ticket_unfilled(self):
        _, commands, status = self.closed_at_10(basket())
        self.assertEqual(commands, ())
        self.assertIsInstance(status, oms.Closed)
        self.assertEqual([f.matched for f in status.fills], [0])

    def test_a_level_part_fill_at_the_close_is_kept(self):
        _, commands, status = self.closed_at_10(basket(), fills=((PAIR.call, 30, 161.0), (PAIR.put, 30, 99.75)))
        self.assertEqual((commands, [f.matched for f in status.fills]), ((), [30]))
        self.assertIsInstance(status, oms.Closed)

    def test_unequal_legs_at_the_close_fail(self):
        _, commands, status = self.closed_at_10(basket(), fills=((PAIR.call, 65, 161.0),))
        self.assertEqual((commands, status.reason), ((), "the market closed with the legs unequal"))

    def test_a_ticket_filled_at_the_close_is_done(self):
        _, _, status = self.closed_at_10(basket(), fills=((PAIR.call, 65, 161.0), (PAIR.put, 65, 99.75)))
        self.assertIsInstance(status, oms.Done)

    def test_an_exit_waiting_to_try_again_ends_at_the_close(self):
        e, _, _ = oms.start((basket(),), Book(), 0.0, seq=1, policy=POLICY, tick=0.05, fee=fee, closes_at=10.0)
        _, commands, status = oms.on_clock(e, quoted(), 10.0)
        self.assertEqual(commands, ())
        self.assertIsInstance(status, oms.Closed)

    def test_a_reversal_closed_after_its_first_basket_keeps_that_basket(self):
        filled = ((PAIR.call, 65, 161.0), (PAIR.put, 65, 99.75))
        _, commands, status = self.closed_at_10(basket(), basket(NEXT, Side.SELL, opens=True), fills=filled)
        self.assertEqual(commands, ())  # not even the next basket's margin check
        self.assertIsInstance(status, oms.Closed)
        self.assertEqual([f.matched for f in status.fills], [65])
