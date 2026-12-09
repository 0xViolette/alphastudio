"""The engine against a real strategy process (the fixture strategies in rheo-live/test/fixtures) and the
simulated venue: ticks, bars, executions, safety, rollovers, the start of a run, and the protocol's
sequencing rules 5–10. Ported from rheo-live's test_engine and test_safety.

Each ATM pair is quoted with the put's mid at 100 and a one-point spread on both legs, so the series at
strike K is K + call mid − 100, and buying it at the touch costs its mid + 1 (selling: mid − 1)."""

import unittest
from dataclasses import replace
from pathlib import Path

from live import engine, protocol
from live.broker import (Cancel, CheckMargin, FetchHistory, Holding, Index, LegFill, Margin, OrderUpdate, Place,
                         PlaceFailed, Positions, Quote, Reconnect, RequestOrder, RequestPositions, Subscribe,
                         VenueStatus)
from live.engine import Alert, Clock, Config, Record, Refuse
from live.facts import Executed, Halted, Reset, RollFilled, Rolled, Stepped
from live.simulated import SimulatedVenue, drive
from live.strategy import StrategyProcess
from market import calendar as cal
from market import fees
from market.bars import Bar, BarRules
from market.calendar import Roll
from market.history import HistoryReply
from market.instrument import Instrument, Pair

STRATEGIES = Path(__file__).resolve().parent.parent / "_build/default/rheo-live/test/fixtures/strategies.exe"
EXPIRY = "26DEC"
T0 = 1_800_000_000.0  # a bar boundary, 13:30 IST
T1 = T0 + 1803
CONFIG = Config(capital=1_000_000.0, stale_after=1e9, bars=BarRules(session=None), rates=fees.load())


def setUpModule():
    if not STRATEGIES.exists():
        raise RuntimeError(f"{STRATEGIES} is missing: run `dune build` first")


def call(strike, expiry=EXPIRY):
    return Instrument(expiry, strike, "CE")


def put(strike, expiry=EXPIRY):
    return Instrument(expiry, strike, "PE")


def quote(time, instrument, mid):
    return Quote(time, instrument, mid - 0.5, mid + 0.5)


def price(time, strike, p, expiry=EXPIRY):
    """Move the series at [strike] to [p]."""
    return quote(time, call(strike, expiry), p - strike + 100)


def market(time, index, strike, p):
    """The index at [index], and both legs of its ATM pair quoted at series price [p]."""
    return [quote(time, put(strike), 100), price(time, strike, p), Index(time, index)]


FIRST_BAR = market(T0, 25000, 25000, 25000) + [Clock(T0 + 1802)]  # installs the orders
ENTERED = FIRST_BAR + [price(T1, 25000, 25060), Clock(T0 + 3602)]  # long_breakout: long 1 at 25061


def update(id, *fills):
    return OrderUpdate(id, tuple(LegFill(i, q, p) for i, q, p in fills), closed=True)


class Run:
    """An engine, a simulated venue and a strategy process, advanced event by event. Every strategy input
    and its reply are kept in [conversation]."""

    def __init__(self, test, strategy, config=CONFIG, rolls=(), margin_ok=True, latency=0.0, state=None):
        self.process = StrategyProcess([STRATEGIES, strategy, "serve"])
        test.addCleanup(self.process.close)
        self.process.call(engine.hello(config))
        self.state = state or engine.create(config, EXPIRY, rolls)
        self.venue = SimulatedVenue(latency=latency, margin_ok=margin_ok)
        self.conversation = []

    def call(self, value):
        reply = self.process.call(value)
        self.conversation.append((value, reply))
        return reply

    def drive(self, events):
        """With the simulated venue answering."""
        self.state, self.venue, effects = drive(self.state, events, self.venue, self.call)
        return effects

    def step(self, events):
        """Venue replies are scripted in [events]."""
        effects = []
        for event in events:
            self.state, fx = engine.run(self.state, event, self.call)
            effects += fx
        return effects

    def replay(self, facts):
        """Resume: a fresh process told the logged conversation, every reply checked."""
        for value, want in engine.conversation(facts):
            assert self.call(value) == want, value

    @property
    def position(self):
        return self.state.units / self.state.config.lot_size


def facts(effects, kind=None):
    return [e.fact for e in effects if isinstance(e, Record) and (kind is None or isinstance(e.fact, kind))]


def records(effects):
    return [f.record for f in facts(effects, Stepped)]


def fills(effects):
    return [f for r in records(effects) for f in r.fills]


def places(effects):
    return [e.legs for e in effects if isinstance(e, Place)]


def alerts(effects):
    return [e.text for e in effects if isinstance(e, Alert)]


def asks(effects):
    return sum(isinstance(e, RequestPositions) for e in effects)


def fetches(effects):
    return [e.request for e in effects if isinstance(e, FetchHistory)]


class TicksAndExecutionTest(unittest.TestCase):
    def test_a_gap_through_the_stop_triggers_at_the_stop(self):
        r = Run(self, "long_breakout")
        effects = r.drive(FIRST_BAR + [price(T1, 25000, 25090), Clock(T0 + 3602)])
        (f,) = fills(effects)
        self.assertEqual((f.price, f.trigger_price, f.lots), (25091.0, 25050.0, 1.0))
        self.assertGreater(f.fees, 0)
        self.assertEqual((r.position, r.state.held), (1.0, Pair(EXPIRY, 25000)))

    def test_the_series_switches_pair_mid_bar(self):
        r = Run(self, "long_breakout")
        effects = r.drive(FIRST_BAR + [price(T1, 25000, 25020)] + market(T1 + 1, 25060, 25100, 25040)
                          + [price(T1 + 2, 25100, 25070), Clock(T0 + 3602)])
        b = records(effects)[1].bar
        self.assertEqual((b.open, b.high, b.low), (25020.0, 25070.0, 25020.0))
        (legs,) = places(effects)
        self.assertEqual({leg.instrument.strike for leg in legs}, {25100})
        self.assertEqual(r.state.held, Pair(EXPIRY, 25100))

    def test_a_reversal_closes_the_held_pair_then_opens_the_atm_pair(self):
        r = Run(self, "reversal")
        effects = r.drive(FIRST_BAR + [price(T1, 25000, 24940), Clock(T0 + 3602),
                                       Index(T0 + 3700, 25160), price(T0 + 3700, 25000, 25160),
                                       quote(T0 + 3700, put(25200), 100), price(T0 + 3700, 25200, 25160),
                                       Clock(T0 + 5402)])
        strikes = [[(leg.instrument.strike, leg.side.value) for leg in legs] for legs in places(effects)]
        self.assertEqual(strikes, [[(25000, "sell"), (25000, "buy")], [(25000, "buy"), (25000, "sell")],
                                   [(25200, "buy"), (25200, "sell")]])
        s, c, o = fills(effects)
        self.assertEqual((s.price, c.price, o.price, c.lots, o.lots), (24939.0, 25161.0, 25161.0, 1.0, 1.0))
        self.assertEqual((r.position, r.state.held), (1.0, Pair(EXPIRY, 25200)))

    def test_two_orders_crossed_by_one_tick_execute_in_turn(self):
        r = Run(self, "same_tick")
        effects = r.drive(FIRST_BAR + [price(T1, 25000, 24940), Clock(T0 + 3602), price(T0 + 3700, 25000, 25060),
                                       Clock(T0 + 5402)])
        self.assertEqual([(f.id, f.lots) for f in fills(effects)], [("short", 1.0), ("cover", 1.0), ("long", 1.0)])
        self.assertEqual(r.position, 1.0)

    def test_ticks_past_the_end_wait_for_the_grace_period(self):
        events = market(T0, 25000, 25000, 25000) + [price(T0 + 1799, 25000, 25010),
                                                     price(T0 + 1800.5, 25000, 25030)]
        r = Run(self, "long_breakout")
        self.assertEqual(records(r.step(events + [Clock(T0 + 1801)])), [])
        r = Run(self, "long_breakout")
        (record,) = records(r.step(events + [Clock(T0 + 1802)]))
        self.assertEqual(record.bar.close, 25010.0)

    def test_leg_completion_exhausted_halts_without_a_fill(self):
        r = Run(self, "long_breakout")
        effects = r.step(FIRST_BAR + [price(T1, 25000, 25060), Margin("e1.1", True),
                                      update("e1.2", (call(25000), 65, 161.0), (put(25000), 0, 0.0)),
                                      update("e1.3"), update("e1.4"), update("e1.5")])
        pair, c1, _, _ = places(effects)
        self.assertEqual(len(pair), 2)
        self.assertEqual([(leg.instrument, leg.side.value, leg.qty) for leg in c1], [(put(25000), "sell", 65)])
        self.assertEqual(alerts(effects), ["halted: leg completion exhausted on long"])
        self.assertEqual((r.position, r.state.halted), (0.0, "leg completion exhausted on long"))
        self.assertEqual(places(r.step([price(T1 + 10, 25000, 25100)])), [])

    def test_a_completion_that_fills_ends_with_one_matched_fill(self):
        r = Run(self, "long_breakout")
        effects = r.step(FIRST_BAR + [price(T1, 25000, 25060), Margin("e1.1", True),
                                      update("e1.2", (call(25000), 65, 161.0), (put(25000), 0, 0.0)),
                                      update("e1.3", (put(25000), 65, 99.0)), Clock(T0 + 3602)])
        (f,) = fills(effects)
        self.assertEqual((f.price, f.lots, r.position), (25000 + 161.0 - 99.0, 1.0, 1.0))

    def test_reprices_exhausted(self):
        events = FIRST_BAR + [price(T1, 25000, 25060), Margin("e1.1", True)]
        for n in range(1, 5):
            events += [Clock(T1 + 5 * n), update(f"e1.{n + 1}")]
        r = Run(self, "long_breakout")
        effects = r.step(events)
        self.assertEqual((len(places(effects)), sum(isinstance(e, Cancel) for e in effects)), (4, 4))
        self.assertEqual(alerts(effects), ["halted: reprices exhausted on long"])
        self.assertEqual(r.position, 0.0)

    def test_an_order_that_failed_to_send_is_never_sent_again(self):
        """Nubra may have it: the answer was lost. The positions decide whether it filled."""
        r = Run(self, "long_breakout")
        effects = r.step(FIRST_BAR + [price(T1, 25000, 25060), Margin("e1.1", True), PlaceFailed("e1.2", "timeout"),
                                      Clock(T1 + 30)])
        self.assertEqual(len(places(effects)), 1)
        self.assertEqual(alerts(effects), ["halted: sending e1.2 failed on long"])
        self.assertEqual((r.position, r.state.disagreeing_since is not None, asks(effects)), (0.0, True, 1))

    def test_a_refused_margin_check_is_asked_again_while_margin_frees_up(self):
        r = Run(self, "long_breakout")
        effects = r.step(FIRST_BAR + [price(T1, 25000, 25060), Margin("e1.1", False), Clock(T1 + 0.5)])
        self.assertEqual(sum(isinstance(e, CheckMargin) for e in effects), 2)
        self.assertEqual(len(places(r.step([Margin("e1.1", True)]))), 1)
        self.assertIsNone(r.state.halted)

    def test_margin_rejected(self):
        r = Run(self, "long_breakout", margin_ok=False)
        effects = r.drive(FIRST_BAR + [price(T1, 25000, 25060)] + [Clock(T1 + 0.5 * n) for n in range(1, 7)])
        self.assertEqual((places(effects), sum(isinstance(e, CheckMargin) for e in effects)), ([], 7))
        self.assertEqual(r.state.halted, "margin check failed on long")

    def test_margin_timeout(self):
        r = Run(self, "long_breakout")
        self.assertEqual(places(r.step(FIRST_BAR + [price(T1, 25000, 25060), Clock(T1 + 5)])), [])
        self.assertEqual(r.state.halted, "margin check timed out on long")


class SafetyTest(unittest.TestCase):
    def test_a_restored_engine_takes_the_same_decisions(self):
        live = Run(self, "long_breakout")
        logged = facts(live.drive(ENTERED))
        restored = Run(self, "long_breakout", state=engine.restore(CONFIG, EXPIRY, (), logged))
        restored.replay(logged)
        self.assertEqual((restored.state.units, restored.state.held), (live.state.units, live.state.held))
        restored.venue = live.venue
        later = market(T0 + 3700, 25000, 25000, 24940) + [Clock(T0 + 5402)]
        self.assertEqual([f.id for f in fills(live.drive(later))], ["exit"])
        self.assertEqual([f.id for f in fills(restored.drive(later))], ["exit"])

    def test_a_restored_engine_numbers_its_orders_after_the_logged_ones(self):
        live = Run(self, "long_breakout")
        effects = live.drive(ENTERED)  # the long's margin check e1.1 and order e1.2
        logged = [e.fact if isinstance(e, Record) else e for e in effects]
        restored = Run(self, "long_breakout", state=engine.restore(CONFIG, EXPIRY, (), logged))
        restored.replay(facts(effects))
        restored.venue = live.venue
        exit = restored.drive(market(T0 + 3700, 25000, 25000, 24940))
        self.assertEqual([e.id for e in exit if isinstance(e, Place)], ["e2.1"])

    def test_a_resume_refuses_a_different_conversation(self):
        logged = facts(Run(self, "long_breakout").drive(ENTERED))
        other = Run(self, "reversal")
        with self.assertRaises(AssertionError):
            other.replay(logged)

    def test_an_order_unfilled_at_the_close_is_let_go_and_the_stop_fires_again_at_the_open(self):
        """The close is 15:30 IST (T0 + 7200); the venue fills 10 s after an order, past its 3 s timeout."""
        r = Run(self, "long_breakout", config=replace(CONFIG, bars=BarRules()), latency=10.0)
        close, next_open = T0 + 7200, T0 + 7200 + 63900
        r.drive(FIRST_BAR)
        effects = r.drive(market(close - 2, 25000, 25000, 25060) + [Clock(close + 1.5), Clock(close + 3)])
        self.assertEqual(len(places(effects)), 1)  # not repriced after the close
        self.assertIn("market closed before the order filled: a stop still crossed fires at the open",
                      alerts(effects))
        self.assertEqual((r.state.halted, r.position), (None, 0.0))
        self.assertEqual(len(places(r.drive(market(next_open + 1, 25000, 25000, 25060)))), 1)

    def test_stale_quotes_pause_and_resume(self):
        r = Run(self, "long_breakout", config=replace(CONFIG, stale_after=5.0))
        self.assertIn("paused: stale quotes", alerts(r.drive(FIRST_BAR + [Clock(T0 + 1808)])))
        self.assertEqual(places(r.drive([price(T1, 25000, 25060)])), [])  # the call is fresh, the put is not
        effects = r.drive([Index(T1 + 1, 25000), quote(T1 + 1, put(25000), 100), Clock(T1 + 2)])
        self.assertEqual(len(places(effects)), 1)
        self.assertIn("resumed: market data fresh", alerts(effects))

    def test_stale_market_data_asks_the_feed_to_reconnect_every_30s(self):
        r = Run(self, "long_breakout", config=replace(CONFIG, stale_after=5.0))

        def reconnects(events):
            return sum(isinstance(e, Reconnect) for e in r.drive(events))
        r.drive(FIRST_BAR + [Clock(T0 + 1807)])  # stale since T0 + 1802
        self.assertEqual(reconnects([Clock(T0 + 1831)]), 0)
        effects = r.drive([Clock(T0 + 1832)])
        self.assertIn(Reconnect(), effects)
        self.assertIn("reconnecting market data: stale for 30 s", alerts(effects))
        self.assertEqual((reconnects([Clock(T0 + 1861)]), reconnects([Clock(T0 + 1862)])), (0, 1))
        effects = r.drive(market(T0 + 1870, 25000, 25000, 25000) + [Clock(T0 + 1871), Clock(T0 + 1910)])
        self.assertIn("resumed: market data fresh", alerts(effects))
        self.assertNotIn(Reconnect(), effects)

    def test_a_stale_index_allows_only_exits(self):
        """The index picks the strike an entry opens; an exit needs only the held pair's quotes."""
        r = Run(self, "long_breakout", config=replace(CONFIG, stale_after=5.0))

        def pair(time, p, *index):
            return [*index, quote(time, put(25000), 100), price(time, 25000, p)]
        r.drive(FIRST_BAR)
        effects = r.drive(pair(T1, 25060) + [Clock(T1 + 5)])  # the index is 30 min old
        self.assertEqual(places(effects), [])
        self.assertEqual(r.conversation[-1][0], protocol.Tick(25060.0, exits_only=True))
        self.assertIn("exits only: stale index", alerts(effects))
        effects = r.drive(pair(T1 + 6, 25060, Index(T1 + 6, 25000)) + [Clock(T1 + 7)])
        self.assertEqual(len(places(effects)), 1)
        self.assertIn("resumed: market data fresh", alerts(effects))
        r.drive([Clock(T0 + 3602), *pair(T0 + 3700, 24940)])  # the index is stale again
        self.assertEqual(r.position, 0.0)

    def test_positions_that_disagree_pause_trading(self):
        """Right after a fill the venue's positions may lag it."""
        r = Run(self, "long_breakout")
        r.drive(ENTERED)
        self.assertEqual(alerts(r.step([Positions(())])), [])
        self.assertEqual(places(r.drive([price(T0 + 3603, 25000, 24940)])), [])  # an exit, but paused
        self.assertEqual(alerts(r.step([Clock(T0 + 3611), Positions(())])), [])  # 9 s: asked again
        r.step([Positions((Holding(call(25000), 65), Holding(put(25000), -65)))])
        self.assertEqual(len(places(r.drive([price(T0 + 3612, 25000, 24930)]))), 1)
        self.assertIsNone(r.state.halted)

    def test_a_mismatch_for_10s_halts_and_blocks_exits_until_positions_agree(self):
        r = Run(self, "long_breakout")
        r.drive(ENTERED)
        r.step([Positions(())])
        self.assertEqual(alerts(r.step([Clock(T0 + 3612), Positions(())])), ["halted: reconciliation mismatch"])
        self.assertEqual(places(r.drive([price(T0 + 3700, 25000, 24940)])), [])
        self.assertEqual(alerts(r.step([Positions((Holding(call(25000), 65), Holding(put(25000), -65)))])), [])
        self.assertEqual(len(places(r.drive([price(T0 + 3701, 25000, 24930)]))), 1)
        self.assertEqual(r.position, 0.0)
        self.assertEqual(places(r.drive([price(T0 + 3702, 25000, 25100), Clock(T0 + 5402)])), [])
        self.assertEqual(r.state.halted, "reconciliation mismatch")

    def test_positions_are_asked_again_every_5s_while_they_disagree(self):
        r = Run(self, "long_breakout")
        r.drive(ENTERED)
        r.step([Positions(())])
        self.assertEqual(asks(r.step([Clock(T0 + 3603)])), 1)
        self.assertEqual(asks(r.step([Clock(T0 + 3604)])), 0)
        self.assertEqual(asks(r.step([Clock(T0 + 3608)])), 1)

    def test_a_failed_close_waits_for_positions_to_agree(self):
        """The close of a long fails with the call sold and the put not bought."""
        r = Run(self, "long_breakout")
        r.step(FIRST_BAR + [price(T1, 25000, 25060), Margin("e1.1", True),
                            update("e1.2", (call(25000), 65, 161.5), (put(25000), 65, 99.5)),
                            Positions((Holding(call(25000), 65), Holding(put(25000), -65))), Clock(T0 + 3602),
                            price(T0 + 3700, 25000, 24940), Quote(T0 + 3701, put(25000), 99.5, None),
                            update("e2.1", (call(25000), 65, 64.5))])
        self.assertIsNotNone(r.state.halted)
        self.assertEqual(asks(r.step([Clock(T0 + 3702)])), 1)
        r.step([Clock(T0 + 5402)])  # the next bar re-installs the exit; its trigger must wait
        early = r.step([quote(T0 + 5403, put(25000), 100), price(T0 + 5403, 25000, 24930)])
        self.assertFalse(any(isinstance(e, (Place, CheckMargin)) for e in early))
        r.step([Positions((Holding(call(25000), 65), Holding(put(25000), -65)))])
        self.assertTrue(places(r.step([price(T0 + 5404, 25000, 24920)])))

    def test_an_unconfirmed_cancel_halts_and_bars_still_close(self):
        r = Run(self, "long_breakout")
        r.step(FIRST_BAR + [price(T1, 25000, 25060), Margin("e1.1", True), Clock(T1 + 5)])
        self.assertEqual(r.step([Clock(T1 + 6)])[-1], RequestOrder("e1.2"))  # its updates may have been lost
        gave_up = r.step([Clock(T1 + 9)])
        self.assertEqual(r.state.halted, "cancel unconfirmed on long")
        self.assertIn(Cancel("e1.2"), gave_up)
        self.assertTrue(records(r.step([Clock(T0 + 3602)])))

    def test_a_resumed_run_subscribes_its_held_pair(self):
        logged = facts(Run(self, "long_breakout").drive(ENTERED))
        r = Run(self, "long_breakout", state=engine.restore(CONFIG, EXPIRY, (), logged))
        subscribed = [i for e in r.step([Index(T0 + 3700, 26000)]) if isinstance(e, Subscribe) for i in e.instruments]
        self.assertIn(call(25000), subscribed)
        self.assertIn(put(25000), subscribed)

    def test_no_trade_while_the_venue_is_down(self):
        r = Run(self, "long_breakout")
        r.drive(FIRST_BAR)
        down = r.drive([VenueStatus(False), price(T1, 25000, 25060)])
        self.assertIn("paused: venue disconnected", alerts(down))
        self.assertEqual(places(down), [])
        up = r.step([VenueStatus(True)])
        self.assertIn(RequestPositions(), up)
        self.assertIn("resumed: venue connected", alerts(up))
        self.assertTrue(places(r.drive([price(T1 + 1, 25000, 25061)])))


ROLL_AT = T0 + 4800  # in the third bar, once the exit is working
ROLLS = (Roll(ROLL_AT, ROLL_AT + 86400, "27JAN"),)


def jan_quotes(time):
    """The next month's pair, quoted 120 above the current one."""
    return [quote(time, put(25000, "27JAN"), 100), quote(time, call(25000, "27JAN"), 25180 - 25000 + 100)]


class RolloverTest(unittest.TestCase):
    def test_a_rollover_moves_the_position_and_the_series(self):
        r = Run(self, "long_breakout", rolls=ROLLS)
        before = r.drive(ENTERED)
        rolled = r.drive(jan_quotes(ROLL_AT - 10) + [Clock(ROLL_AT)])
        (roll,), (filled,) = facts(rolled, Rolled), facts(rolled, RollFilled)
        self.assertEqual((roll.gap, [f.lots for f in filled.fills]), (120.0, [1.0, 1.0]))
        self.assertEqual(filled.pairs, (Pair(EXPIRY, 25000), Pair("27JAN", 25000)))
        self.assertLess(rolled.index(Record(roll)), rolled.index(Record(filled)))
        self.assertEqual((r.state.front, r.state.held, r.position), ("27JAN", Pair("27JAN", 25000), 1.0))
        # until the bar closes, the exit stop is the shifted 24950 + 120 = 25070
        held = r.drive([price(ROLL_AT + 100, 25000, 25075, "27JAN")])
        self.assertEqual(places(held), [])
        exit = r.drive([price(ROLL_AT + 101, 25000, 25065, "27JAN"), Clock(T0 + 5402)])
        self.assertEqual(len(places(exit)), 1)
        self.assertEqual([f.id for f in fills(before + exit)], ["long", "ROLLOVER_SQUAREOFF", "ROLLOVER_REENTRY", "exit"])
        (record,) = records(exit)
        self.assertEqual(record.roll_gap, 120.0)
        restored = engine.restore(CONFIG, EXPIRY, ROLLS, facts(before + rolled + held + exit))
        self.assertEqual((restored.front, restored.units, restored.rolls), ("27JAN", r.state.units, ()))

    def test_a_rollover_the_run_stopped_in_is_due_again_on_resume(self):
        r = Run(self, "long_breakout", rolls=ROLLS)
        logged = facts(r.drive(ENTERED + jan_quotes(ROLL_AT - 10) + [Clock(ROLL_AT)]))
        stopped = logged[:next(i for i, f in enumerate(logged) if isinstance(f, RollFilled))]
        self.assertTrue(any(isinstance(f, Rolled) for f in stopped))  # it began, its orders filled, then the run stopped
        restored = engine.restore(CONFIG, EXPIRY, ROLLS, stopped)
        self.assertEqual((restored.front, restored.rolls, restored.units), (EXPIRY, ROLLS, 65))
        self.assertFalse(any(isinstance(value, protocol.Roll) for value, _ in engine.conversation(stopped)))

    def test_the_strategy_keeps_its_entry_moved_by_the_gap(self):
        r = Run(self, "long_breakout", rolls=ROLLS)
        r.drive(ENTERED)
        effects = r.drive(jan_quotes(ROLL_AT - 10) + [Clock(ROLL_AT), price(ROLL_AT + 1, 25000, 25190, "27JAN"),
                                                       Clock(T0 + 5402)])
        (record,) = records(effects)
        self.assertEqual((record.ledger.lots, record.ledger.entry), (1.0, 25061.0 + 120))

    def test_a_failed_reentry_halts_flat_and_survives_a_restart_until_reset(self):
        r = Run(self, "long_breakout", rolls=ROLLS)
        effects = r.step(FIRST_BAR + [price(T1, 25000, 25060), Margin("e1.1", True),
                                      update("e1.2", (call(25000), 65, 161.5), (put(25000), 65, 99.5))]
                         + jan_quotes(ROLL_AT - 10)
                         + [Clock(ROLL_AT), update("e2.1", (call(25000), 65, 160.5), (put(25000), 65, 100.5)),
                            Margin("e3.1", False), Clock(ROLL_AT + 3), Margin("e3.1", False)])
        self.assertEqual(r.state.halted, "margin check failed on ROLLOVER_REENTRY")
        self.assertEqual((r.position, r.state.held), (0.0, None))
        logged = facts(effects)
        self.assertIsNotNone(engine.restore(CONFIG, EXPIRY, ROLLS, logged).halted)
        self.assertIsNone(engine.restore(CONFIG, EXPIRY, ROLLS, logged + [Reset()]).halted)

    def test_a_rollover_waits_for_quotes_until_its_deadline(self):
        rolls = (Roll(ROLL_AT, ROLL_AT + 600, "27JAN"),)
        r = Run(self, "long_breakout", rolls=rolls)
        r.drive(ENTERED + [Clock(ROLL_AT), Clock(ROLL_AT + 60)])
        self.assertEqual((r.state.halted, r.state.front), (None, EXPIRY))
        r.drive(jan_quotes(ROLL_AT + 120) + [Clock(ROLL_AT + 121)])
        self.assertEqual(r.state.front, "27JAN")
        late = Run(self, "long_breakout", rolls=rolls)
        late.drive(ENTERED + [Clock(ROLL_AT), Clock(ROLL_AT + 600)])
        self.assertEqual(late.state.halted, "roll to 27JAN: no quotes for both months")


    def test_a_rollover_waits_for_fresh_quotes_in_both_months_and_the_venue(self):
        rolls = (Roll(ROLL_AT, ROLL_AT + 600, "27JAN"),)
        config = replace(CONFIG, stale_after=5.0)
        r = Run(self, "long_breakout", config=config, rolls=rolls)
        r.drive(FIRST_BAR + jan_quotes(ROLL_AT - 1) + [Clock(ROLL_AT)])  # this month's quotes are 50 min old
        self.assertEqual(r.state.front, EXPIRY)
        r.drive([VenueStatus(False), *market(ROLL_AT + 10, 25000, 25000, 25000), *jan_quotes(ROLL_AT + 10),
                 Clock(ROLL_AT + 11)])
        self.assertEqual(r.state.front, EXPIRY)
        r.drive([VenueStatus(True), Clock(ROLL_AT + 12)])
        self.assertEqual(r.state.front, "27JAN")
        late = Run(self, "long_breakout", config=config, rolls=rolls)
        late.drive(FIRST_BAR + jan_quotes(ROLL_AT + 599) + [Clock(ROLL_AT + 600)])
        self.assertEqual((late.state.halted, late.state.front), ("roll to 27JAN: stale quotes", EXPIRY))
        no_index = Run(self, "long_breakout", config=config, rolls=rolls)
        no_index.drive(FIRST_BAR + market(ROLL_AT + 599, 25000, 25000, 25000)[:2] + jan_quotes(ROLL_AT + 599)
                       + [Clock(ROLL_AT + 600)])
        self.assertEqual(no_index.state.halted, "roll to 27JAN: stale index")


DEC = "20261229"


def at(h, m, date="20261124"):
    return cal.at(cal.day_of_date(date), cal.hm(h, m))


def closes(value, minutes=45):
    """Minute closes from 09:15."""
    return [(at(9, 15) + i * 60, value) for i in range(minutes)]


def flat(value, minutes=45):
    """Minute candles from 09:15 that never move."""
    return [(t, value, value, value, value) for t, _ in closes(value, minutes)]


class StartTest(unittest.TestCase):
    def resumed(self, last_bar=at(9, 30)):
        """A run whose last logged bar ended at [last_bar], resumed with a flat account."""
        last = Bar.point(int(last_bar), 26100.0)
        record = protocol.BarRecord(last, (), (), (), (), None, protocol.Ledger(0.0, 1e6, 0.0, None, None))
        state = engine.start(engine.restore(CONFIG, DEC, (), [Stepped("live", record)]), fresh=False)
        r = Run(self, "long_breakout", state=state)
        r.call(last)  # what the replay would have told it
        return r

    def test_a_fresh_start_needs_the_account_flat(self):
        def start(*holdings):
            r = Run(self, "long_breakout")
            r.state = engine.start(r.state, fresh=True)
            return r.step([Clock(T0), Positions(holdings), Clock(T0 + 0.25)])

        refused = start(Holding(call(25000), 65), Holding(put(25000), -65))
        self.assertEqual([type(e) for e in refused], [RequestPositions, Refuse])
        flat = start()
        self.assertEqual(type(flat[0]), RequestPositions)
        self.assertEqual((flat[1].request.id, flat[1].request.instruments), ("warmup-index", None))

    def test_an_unanswered_positions_request_is_asked_again(self):
        r = Run(self, "long_breakout")
        r.state = engine.start(r.state, fresh=False)
        self.assertEqual(asks(r.step([Clock(T0)])), 1)  # the venue's call failed: no answer comes
        self.assertEqual(asks(r.step([Clock(T0 + 1), Clock(T0 + 4.9)])), 0)
        self.assertEqual(asks(r.step([Clock(T0 + 5), Clock(T0 + 6)])), 1)
        r.step([Positions(())])
        self.assertEqual(r.state.phase, engine.Starting(False, engine.PositionCheck.CHECKED))

    def test_a_resumed_run_backfills_the_bars_it_missed(self):
        r = self.resumed()
        now = at(10, 0) + 5
        (index,) = fetches(r.step([Clock(now), Positions(()), Clock(now + 0.25)]))
        (legs,) = fetches(r.step([HistoryReply(index.id, index=closes(26020.0))]))
        pair = Pair(DEC, 26000)
        caught_up = r.step([HistoryReply(legs.id, legs={pair.call: flat(250.0), pair.put: flat(100.0)})])
        (stepped,) = facts(caught_up, Stepped)
        self.assertEqual((stepped.kind, stepped.record.bar.timestamp, stepped.record.bar.close),
                         ("backfill", int(at(10, 0)), 26150.0))
        self.assertEqual(alerts(caught_up), ["backfilled 1 missed bars"])
        self.assertIsInstance(r.state.phase, engine.Trading)

    def test_a_resume_mid_bar_carries_the_open_bar_on_from_history(self):
        r = self.resumed()
        now = at(10, 10) + 5
        (index,) = fetches(r.step([Clock(now), Positions(()), Clock(now + 0.25)]))
        self.assertEqual(index.until, at(10, 10))
        (legs,) = fetches(r.step([HistoryReply(index.id, index=closes(26020.0, 55))]))
        pair = Pair(DEC, 26000)
        call_candles = [(t, *[250.0 if t < at(10, 5) else 280.0] * 4) for t, _ in closes(0.0, 55)]
        r.step([HistoryReply(legs.id, legs={pair.call: call_candles, pair.put: flat(100.0, 55)})])
        self.assertEqual(r.state.bars.open, Bar(int(at(10, 30)), 26150.0, 26180.0, 26150.0, 26180.0))
        # the venue is down, so the strategy isn't offered the tick; it still goes into the bar
        tick = [VenueStatus(False), quote(at(10, 20), pair.put, 100), quote(at(10, 20), pair.call, 230),
                Index(at(10, 20), 26020)]
        (stepped,) = facts(r.step(tick + [Clock(at(10, 30) + 2)]), Stepped)
        self.assertEqual((stepped.kind, stepped.record.bar),
                         ("live", Bar(int(at(10, 30)), 26150.0, 26180.0, 26130.0, 26130.0)))

    def test_a_backfill_that_fails_refuses_to_start(self):
        r = self.resumed()
        now = at(10, 0) + 5
        (index,) = fetches(r.step([Clock(now), Positions(()), Clock(now + 0.25)]))
        (refused,) = r.step([HistoryReply(index.id)])  # the history call failed
        self.assertEqual(refused, Refuse("backfill: no index history"))

    def test_a_rollover_in_the_gap_refuses_to_start(self):
        r = self.resumed(last_bar=at(15, 0, "20261123"))  # the roll off November was at 15:20 that day
        now = at(10, 0) + 5
        *_, refused = r.step([Clock(now), Positions(()), Clock(now + 0.25)])
        self.assertIsInstance(refused, Refuse)
        self.assertIn("a rollover fell while the run was stopped", refused.reason)


class SequencingRulesTest(unittest.TestCase):
    """The rules Python guarantees (protocol/strategy.md, 5–10)."""

    def test_5_nothing_reaches_the_strategy_while_an_execution_runs(self):
        r = Run(self, "long_breakout", latency=3.0)  # orders fill 3 s after they are placed
        r.drive(FIRST_BAR + [price(T1, 25000, 25060), price(T1 + 1, 25000, 25055), Clock(T1 + 1.5),
                             price(T1 + 2, 25000, 25058), Clock(T1 + 4)])
        values = [value for value, _ in r.conversation]
        intent = next(i for i, (_, reply) in enumerate(r.conversation) if reply and isinstance(reply[0], protocol.Intent))
        executed, *rest = values[intent + 1:]
        self.assertIsInstance(executed, protocol.Executed)
        self.assertEqual(rest, [protocol.Tick(25058.0, exits_only=False)])  # only the latest tick, again
        self.assertEqual(r.position, 1.0)

    def test_6_a_bar_waits_for_the_execution_it_holds(self):
        r = Run(self, "long_breakout", latency=4.0)  # placed at 3598, fills at 3602 when the bar is due
        r.drive(FIRST_BAR + [price(T0 + 3598, 25000, 25060), Clock(T0 + 3602)])
        kinds = [type(v).__name__ for v, _ in r.conversation[-3:]]
        self.assertEqual(kinds, ["Tick", "Executed", "Tick"])  # the bar isn't sent while it executes
        effects = r.drive([Clock(T0 + 3603)])
        (record,) = records(effects)
        self.assertEqual([f.id for f in record.fills], ["long"])
        self.assertEqual(record.bar.timestamp, int(T0 + 3600))

    def test_7_ticks_follow_the_gate(self):
        r = Run(self, "long_breakout")
        r.drive(ENTERED)
        r.step([Positions(()), Clock(T0 + 3612), Positions(())])  # a mismatch for 10 s: halted, and paused
        n = len(r.conversation)
        r.drive([price(T0 + 3700, 25000, 25010)])
        self.assertEqual(len(r.conversation), n)  # no tick at all
        r.step([Positions((Holding(call(25000), 65), Holding(put(25000), -65)))])
        r.drive([price(T0 + 3701, 25000, 25020)])
        self.assertEqual(r.conversation[-1][0], protocol.Tick(25020.0, exits_only=True))

    def test_7_a_tick_past_the_end_goes_into_the_next_bar(self):
        r = Run(self, "long_breakout")
        r.drive(FIRST_BAR + [price(T1, 25000, 25010), price(T0 + 3600.5, 25000, 25060), Clock(T0 + 3602)])
        kinds = [type(v).__name__ for v, _ in r.conversation[-4:]]
        self.assertEqual(kinds, ["Bar", "Tick", "Executed", "Tick"])
        self.assertEqual(r.conversation[-4][1][0].record.bar.close, 25010.0)

    def test_8_the_latest_tick_is_offered_again_after_an_execution(self):
        r = Run(self, "same_tick")
        r.drive(FIRST_BAR + [price(T1, 25000, 24940), Clock(T0 + 3602), price(T0 + 3700, 25000, 25060)])
        ticks = [(v, reply) for v, reply in r.conversation if isinstance(v, protocol.Tick)][-3:]
        self.assertEqual({v.price for v, _ in ticks}, {25060.0})
        self.assertEqual([reply[0].id if reply else None for _, reply in ticks], ["cover", "long", None])

    def test_9_the_roll_comes_before_any_tick_in_the_next_months_terms(self):
        r = Run(self, "long_breakout", rolls=ROLLS)
        r.drive(ENTERED)
        n = len(r.conversation)
        r.drive(jan_quotes(ROLL_AT - 10) + [Clock(ROLL_AT), price(ROLL_AT + 1, 25000, 25200, "27JAN")])
        kinds = [type(v).__name__ for v, _ in r.conversation[n:]]
        self.assertEqual(kinds[0], "Roll")
        self.assertEqual(r.conversation[n + 1][0], protocol.Tick(25200.0, exits_only=False))

    def test_10_a_book_that_disagrees_with_the_ledger_halts(self):
        wrong = Executed("long", (), (), Pair(EXPIRY, 25000), 65)  # the book says long; the strategy never was
        r = Run(self, "long_breakout", state=engine.restore(CONFIG, EXPIRY, (), [wrong]))
        effects = r.drive(FIRST_BAR)
        self.assertEqual(facts(effects, Halted), [Halted("ledger and book disagree")])


class PurityTest(unittest.TestCase):
    def test_the_core_does_no_io(self):
        import ast

        live = Path(__file__).parent
        for name in ("engine.py", "oms.py", "protocol.py", "facts.py", "broker.py"):
            tree = ast.parse((live / name).read_text())
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    modules = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                    for m in modules:
                        self.assertNotIn(m.split(".")[0], {"subprocess", "threading", "time", "socket", "nubra",
                                                           "live.nubra", "live.strategy", "live.shell"},
                                         f"{name} imports {m}")
                        self.assertFalse(m.startswith(("live.nubra", "live.strategy", "live.shell")), f"{name}: {m}")
                if isinstance(node, ast.Call) and getattr(node.func, "id", None) in {"print", "open"}:
                    self.fail(f"{name} calls {node.func.id}")


if __name__ == "__main__":
    unittest.main()
