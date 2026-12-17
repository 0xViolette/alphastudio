"""The engine against a real strategy process (the fixture strategies in rheoverse/rheo-live/test/fixtures) and the
simulated venue: ticks, bars, executions, safety, rollovers, the start of a run, and the protocol's
sequencing rules 5–10. Ported from rheo-live's test_engine and test_safety.

Each ATM pair is quoted with the put's mid at 100 and a one-point spread on both legs, so the series at
strike K is K + call mid − 100, and buying it at the touch costs its mid + 1 (selling: mid − 1)."""

import unittest
from dataclasses import replace
from pathlib import Path

from live import engine, protocol
from live.broker import (Cancel, CheckMargin, FetchHistory, Holding, Index, LegFill, Margin, OrderUpdate, Place,
                         PlaceFailed, Positions, Quote, Reconnect, ReconnectVenue, RequestOrder, RequestPositions,
                         Subscribe, VenueStatus)
from live.engine import Alert, Clock, Config, Record, Refuse
from live.facts import Executed, Halted, Reset, RollFilled, Rolled, RollPlanned, Stepped, Triggered
from live.simulated import SimulatedVenue, drive
from live.strategy import StrategyProcess
from market import calendar as cal
from market import fees
from market.bars import Bar, BarRules
from market.calendar import Roll, Session
from market.history import HistoryReply
from market.instrument import Instrument, Pair

STRATEGIES = Path(__file__).resolve().parent.parent / "_build/default/rheoverse/rheo-live/test/fixtures/strategies.exe"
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
        orders = 1 + Config().execution.max_reprices
        events = FIRST_BAR + [price(T1, 25000, 25060), Margin("e1.1", True)]
        for n in range(1, orders + 1):
            events += [Clock(T1 + 5 * n), update(f"e1.{n + 1}")]
        r = Run(self, "long_breakout")
        effects = r.step(events)
        self.assertEqual((len(places(effects)), sum(isinstance(e, Cancel) for e in effects)), (orders, orders))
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
        """The close is 15:30 IST (T0 + 7200) in a run from before F&O closed at 15:45; the venue fills 10 s
        after an order, past its 3 s timeout."""
        r = Run(self, "long_breakout", config=replace(CONFIG, bars=BarRules(session=Session())), latency=10.0)
        close, next_open = T0 + 7200, T0 + 7200 + 63900
        r.drive(FIRST_BAR)
        effects = r.drive(market(close - 2, 25000, 25000, 25060) + [Clock(close + 1.5), Clock(close + 3)])
        self.assertEqual(len(places(effects)), 1)  # not repriced after the close
        self.assertIn("market closed before the order filled: a stop still crossed fires at the open",
                      alerts(effects))
        self.assertEqual((r.state.halted, r.position), (None, 0.0))
        self.assertEqual(len(places(r.drive(market(next_open + 1, 25000, 25000, 25060)))), 1)

    def after_the_cash_close(self, index_at):
        """A run whose index was last seen [index_at] seconds from the cash close (15:30, T0 + 7200)."""
        r = Run(self, "long_breakout", config=replace(CONFIG, bars=BarRules(), stale_after=5.0))
        close = T0 + 7200
        r.drive(FIRST_BAR + market(close + index_at, 25000, 25000, 25000))
        return r, close, r.drive([Index(close + 59, 24000), quote(close + 60, put(25000), 100),
                                  price(close + 60, 25000, 25060), Clock(close + 62)])

    def test_after_the_cash_close_entries_trade_on_the_strike_the_index_left(self):
        """F&O trades on to 15:45 but the index doesn't: its ticks are ignored, so a late print of its official
        close can't move the strike, and nothing calls it stale."""
        r, _, effects = self.after_the_cash_close(index_at=-1)
        [legs] = places(effects)
        self.assertEqual({leg.instrument.strike for leg in legs}, {25000})
        self.assertEqual(alerts(effects), [])
        self.assertEqual((r.state.book.index, engine._gate(r.state)), (25000, engine.Gate.OPEN))

    def test_an_index_stale_at_the_cash_close_leaves_only_exits_and_asks_for_no_reconnect(self):
        r, close, effects = self.after_the_cash_close(index_at=-60)
        self.assertEqual((places(effects), engine._gate(r.state)), ([], engine.Gate.EXITS_ONLY))
        effects += r.drive([e for at in (64, 68, 100, 140) for e in
                            (quote(close + at, put(25000), 100), price(close + at, 25000, 25010), Clock(close + at))])
        self.assertEqual((alerts(effects).count("exits only: stale index"), effects.count(Reconnect())), (1, 0))

    def test_a_run_started_after_the_cash_close_takes_the_first_index_for_exits_only(self):
        """Without an index there is no ATM pair, so no series and no exits."""
        r = Run(self, "long_breakout", config=replace(CONFIG, bars=BarRules(), stale_after=5.0))
        close = T0 + 7200
        r.drive([*market(close + 300, 25000, 25000, 25000), Index(close + 301, 24000), Clock(close + 302)])
        self.assertEqual((r.state.book.index, engine._gate(r.state)), (25000, engine.Gate.EXITS_ONLY))

    def test_stale_quotes_pause_and_resume(self):
        r = Run(self, "long_breakout", config=replace(CONFIG, stale_after=5.0))
        self.assertIn("paused: stale quotes", alerts(r.drive(FIRST_BAR + [Clock(T0 + 1808)])))
        self.assertEqual(places(r.drive([price(T1, 25000, 25060)])), [])  # the call is fresh, the put is not
        effects = r.drive([Index(T1 + 1, 25000), quote(T1 + 1, put(25000), 100), Clock(T1 + 2)])
        self.assertEqual(len(places(effects)), 1)
        self.assertIn("resumed: market data fresh", alerts(effects))

    def test_stale_market_data_asks_the_feed_to_reconnect_as_the_operator_hears_and_then_every_30s(self):
        """A feed that died silently came back within seconds of a reconnect (10 and 11 Dec)."""
        r = Run(self, "long_breakout", config=replace(CONFIG, stale_after=5.0))

        def reconnects(events):
            return r.drive(events).count(Reconnect())
        r.drive(FIRST_BAR)  # stale since T0 + 1802
        self.assertEqual(reconnects([Clock(T0 + 1806)]), 0)
        effects = r.drive([Clock(T0 + 1807)])
        self.assertEqual((alerts(effects), effects.count(Reconnect())), (["paused: stale quotes"], 1))
        self.assertEqual((reconnects([Clock(T0 + 1836)]), reconnects([Clock(T0 + 1837)])), (0, 1))
        self.assertIn("reconnecting market data: stale for 65 s", alerts(r.drive([Clock(T0 + 1867)])))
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

    def test_a_close_that_failed_to_send_waits_for_positions_to_agree(self):
        """Nubra may have it: the positions decide, and the next bar re-installs the exit."""
        r = Run(self, "long_breakout")
        r.step(FIRST_BAR + [price(T1, 25000, 25060), Margin("e1.1", True),
                            update("e1.2", (call(25000), 65, 161.5), (put(25000), 65, 99.5)),
                            Positions((Holding(call(25000), 65), Holding(put(25000), -65))), Clock(T0 + 3602),
                            price(T0 + 3700, 25000, 24940), PlaceFailed("e2.1", "timeout")])
        self.assertEqual(r.state.halted, "sending e2.1 failed on exit")
        self.assertEqual(asks(r.step([Clock(T0 + 3702)])), 1)
        r.step([Clock(T0 + 5402)])  # the next bar re-installs the exit; its trigger must wait
        early = r.step([price(T0 + 5403, 25000, 24930)])
        self.assertFalse(any(isinstance(e, (Place, CheckMargin)) for e in early))
        r.step([Positions((Holding(call(25000), 65), Holding(put(25000), -65)))])
        self.assertTrue(places(r.step([price(T0 + 5404, 25000, 24920)])))

    def test_an_exit_never_halts_it_goes_on_past_its_reprices(self):
        r = Run(self, "long_breakout")
        r.drive(ENTERED)
        effects = r.step([price(T0 + 3700, 25000, 24940)])
        orders = 1 + Config().execution.max_reprices
        for n in range(1, orders + 3):
            effects += r.step([Clock(T0 + 3700 + 4 * n), update(f"e2.{n}")])
        self.assertEqual(len(places(effects)), orders + 3)
        self.assertEqual(alerts(effects), ["exit not filled, still trying: reprices exhausted on exit"])
        self.assertIsNone(r.state.halted)
        done = r.step([update(f"e2.{orders + 3}", (call(25000), 65, 39.5), (put(25000), 65, 100.5))])
        (executed,) = facts(done, Executed)
        self.assertEqual([(f.id, f.price, f.lots) for f in executed.fills], [("exit", 24939.0, 1.0)])
        self.assertEqual((r.position, r.state.halted), (0.0, None))

    def test_a_rejected_exit_is_sent_again_a_timeout_later(self):
        r = Run(self, "long_breakout")
        r.drive(ENTERED)
        rejected = OrderUpdate("e2.1", (), closed=True, rejected=True, reason="RMS: price band")
        effects = r.step([price(T0 + 3700, 25000, 24940), rejected])
        self.assertEqual(alerts(effects), ["exit not filled, still trying: e2.1 rejected (RMS: price band) on exit"])
        self.assertEqual(places(r.step([Clock(T0 + 3702.9)])), [])
        self.assertEqual(len(places(r.step([Clock(T0 + 3703)]))), 1)
        self.assertIsNone(r.state.halted)

    def test_a_close_missing_a_legs_touch_waits_for_it(self):
        """The close of a long: the call sold, the put not bought, and the put's ask gone."""
        r = Run(self, "long_breakout")
        effects = r.step(FIRST_BAR + [price(T1, 25000, 25060), Margin("e1.1", True),
                                      update("e1.2", (call(25000), 65, 161.5), (put(25000), 65, 99.5)),
                                      Positions((Holding(call(25000), 65), Holding(put(25000), -65))),
                                      Clock(T0 + 3602), price(T0 + 3700, 25000, 24940),
                                      Quote(T0 + 3701, put(25000), 99.5, None),
                                      update("e2.1", (call(25000), 65, 64.5))])
        self.assertEqual(alerts(effects), ["exit not filled, still trying: no touch for 26DEC 25000 PE on exit"])
        r.step([quote(T0 + 3702, put(25000), 100)])
        self.assertEqual(places(r.step([Clock(T0 + 3703.9)])), [])
        (legs,) = places(r.step([Clock(T0 + 3704)]))
        self.assertEqual([(leg.instrument, leg.side.value, leg.qty) for leg in legs], [(put(25000), "buy", 65)])
        r.step([update("e2.2", (put(25000), 65, 100.5))])
        self.assertEqual((r.position, r.state.halted), (0.0, None))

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

    def test_a_venue_that_stays_down_is_asked_to_reconnect_every_30s(self):
        """The SDK retries the order updates for about 4½ minutes and then never again (11 Dec)."""
        r = Run(self, "long_breakout")
        r.drive(FIRST_BAR)
        r.step([VenueStatus(False)])  # down since T0 + 1802

        def reconnects(events):
            return r.step(events).count(ReconnectVenue())
        self.assertEqual(reconnects([Clock(T0 + 1831)]), 0)
        effects = r.step([Clock(T0 + 1832)])
        self.assertEqual(effects.count(ReconnectVenue()), 1)
        self.assertIn("reconnecting order updates: down for 30 s", alerts(effects))
        self.assertEqual((reconnects([Clock(T0 + 1861)]), reconnects([Clock(T0 + 1862)])), (0, 1))
        self.assertIn("resumed: venue connected", alerts(r.step([VenueStatus(True)])))
        self.assertEqual(reconnects([Clock(T0 + 1900)]), 0)


ROLL_AT = T0 + 87600  # the day after, as no entry opens in the old month on a rollover's own day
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
        exit = r.drive([price(ROLL_AT + 101, 25000, 25065, "27JAN"), Clock(ROLL_AT + 602)])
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
                                                       Clock(ROLL_AT + 602)])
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

    def test_an_entry_crossed_before_the_rollover_waits_for_the_next_months_tick(self):
        """It crossed while the venue was down, which came back with no new tick just before the rollover."""
        r = Run(self, "long_breakout", rolls=ROLLS)
        r.drive(FIRST_BAR + [Clock(ROLL_AT - 2), VenueStatus(False), price(ROLL_AT - 1, 25000, 25060),
                             *jan_quotes(ROLL_AT - 1)])
        rolled = r.drive([VenueStatus(True), Clock(ROLL_AT)])
        self.assertEqual((len(facts(rolled, Rolled)), facts(rolled, Triggered)), (1, []))
        entered = r.drive([price(ROLL_AT + 1, 25000, 25180, "27JAN")])
        self.assertEqual([f.pairs for f in facts(entered, Executed)], [(Pair("27JAN", 25000),)])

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

    def test_a_run_that_exits_on_the_rollovers_day_opens_its_next_position_in_the_next_month(self):
        r = Run(self, "same_tick", rolls=ROLLS)
        r.drive(FIRST_BAR + [price(T1, 25000, 24940), Clock(T0 + 3602)])  # short, from the day before
        noon = ROLL_AT - 3000
        r.drive(market(noon, 25000, 25000, 25000) + jan_quotes(noon) + [Clock(noon)])
        self.assertEqual((r.state.front, r.position), (EXPIRY, -1.0))  # a held position waits for the rollover's time
        covered = r.drive([price(noon + 10, 25000, 25060), Clock(noon + 10.25)])
        self.assertEqual([f.pairs for f in facts(covered, Executed)], [(Pair(EXPIRY, 25000),)])
        self.assertEqual((len(facts(covered, Rolled)), r.state.front, r.position), (1, "27JAN", 0.0))
        entered = r.drive([price(noon + 11, 25000, 25180, "27JAN")])
        self.assertEqual([(f.id, f.pairs) for f in facts(entered, Executed)], [("long", (Pair("27JAN", 25000),))])
        self.assertEqual((r.position, r.state.rolls), (1.0, ()))  # nothing is left to roll at the rollover's time

    def test_no_position_opens_on_the_rollovers_day_until_the_next_month_is_quoted(self):
        r, morning = Run(self, "long_breakout", rolls=ROLLS), ROLL_AT - 3000
        r.drive(FIRST_BAR)
        waiting = r.drive(market(morning, 25000, 25000, 25060)
                          + [Clock(morning), price(morning + 5, 25000, 25070), Clock(morning + 6)])
        self.assertEqual((facts(waiting, Triggered), r.state.front, r.state.halted), ([], EXPIRY, None))
        r.drive(jan_quotes(morning + 7) + [Clock(morning + 8)])
        entered = r.drive([price(morning + 9, 25000, 25180, "27JAN")])
        self.assertEqual([f.pairs for f in facts(entered, Executed)], [(Pair("27JAN", 25000),)])

    def test_a_halted_run_keeps_its_rollover_until_its_time(self):
        """Skipped any sooner, a run reset that day would go on in the month that expires."""
        r = Run(self, "long_breakout", rolls=ROLLS, state=replace(engine.create(CONFIG, EXPIRY, ROLLS), halted="why"))
        noon = ROLL_AT - 3000
        early = r.drive(market(noon, 25000, 25000, 25000) + jan_quotes(noon) + [Clock(noon)])
        self.assertEqual((alerts(early), r.state.rolls), ([], ROLLS))
        self.assertEqual(alerts(r.drive([Clock(ROLL_AT)])), ["roll to 27JAN skipped: halted"])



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
    def resumed(self, last_bar=at(9, 30), config=CONFIG):
        """A run whose last logged bar ended at [last_bar], resumed with a flat account."""
        last = Bar.point(int(last_bar), 26100.0)
        record = protocol.BarRecord(last, (), (), (), (), None, protocol.Ledger(0.0, 1e6, 0.0, None, None))
        state = engine.start(engine.restore(config, DEC, (), [Stepped("live", record)]), fresh=False)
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

    def test_ticks_that_come_before_the_catch_up_do_not_skip_it(self):
        """They open the bar of now, which must not pass for the last bar the run stepped."""
        pair = Pair(DEC, 26000)
        for now in (at(9, 40), at(11, 5)):
            r = self.resumed()
            early = [Index(now, 26020), quote(now, pair.put, 100), quote(now, pair.call, 250)]
            effects = r.step([Clock(now), *early, Positions(()), quote(now + 0.1, pair.call, 251), Clock(now + 0.25)])
            (index,) = fetches(effects)
            self.assertEqual(index.id, "backfill-index")

    def test_a_buffered_tick_from_history_cannot_overwrite_the_next_bar(self):
        r, pair = self.resumed(), Pair(DEC, 26000)
        tick = at(9, 59) + 59
        r.step([Clock(tick), Index(tick, 26020), quote(tick, pair.put, 100), quote(tick, pair.call, 320),
                Clock(tick + 65), Positions(()), Clock(tick + 65.25)])
        calls = flat(250, 46)
        calls[44] = (at(9, 59), 320, 320, 320, 320)
        fx = r.step([HistoryReply("backfill-index", index=closes(26020, 46)),
                     HistoryReply("backfill-legs", legs={pair.call: calls, pair.put: flat(100, 46)})])
        self.assertEqual(records(fx)[-1].bar.high, 26220)
        self.assertEqual(r.state.bars.open, Bar.point(int(at(10, 30)), 26150))

    def test_ticks_that_come_while_starting_extend_the_bar_history_leaves_open(self):
        r, pair, now = self.resumed(), Pair(DEC, 26000), at(9, 40) + 5
        (index,) = fetches(r.step([Clock(now), Positions(()), Clock(now + 0.25)]))
        (legs,) = fetches(r.step([Index(now + 1, 26020), quote(now + 1, pair.put, 100), quote(now + 1, pair.call, 260),
                                  HistoryReply(index.id, index=closes(26020.0, 25)), quote(now + 2, pair.call, 240)]))
        r.step([HistoryReply(legs.id, legs={pair.call: flat(250.0, 25), pair.put: flat(100.0, 25)})])
        self.assertEqual(r.state.bars.open, Bar(int(at(10, 0)), 26150.0, 26160.0, 26140.0, 26140.0))

    def test_a_bar_that_ends_while_history_loads_is_stepped(self):
        r, pair, now = self.resumed(), Pair(DEC, 26000), at(9, 59) + 55
        (index,) = fetches(r.step([Clock(now), Positions(()), Clock(now + 0.25)]))
        early = at(10, 0) + 1  # the next bar's first tick, before the history of this one
        r.step([Index(early, 26020), quote(early, pair.put, 100), quote(early, pair.call, 270)])
        (legs,) = fetches(r.step([HistoryReply(index.id, index=closes(26020.0, 44))]))
        r.step([HistoryReply(legs.id, legs={pair.call: flat(250.0, 44), pair.put: flat(100.0, 44)})])
        (stepped,) = facts(r.step([Clock(at(10, 0) + 5)]), Stepped)
        self.assertEqual(stepped.record.bar, Bar.point(int(at(10, 0)), 26150.0))
        self.assertEqual(r.state.bars.open, Bar.point(int(at(10, 30)), 26170.0))

    def test_a_last_bar_cut_at_the_cash_close_stands_for_that_days_last(self):
        """F&O closed at 15:40 on 24 Nov, but the run's last bar ended at 15:30 (a run of 21 Dec 2026, before
        its bars took F&O's hours): the minutes after it are not backfilled as a short bar."""
        r = self.resumed(at(15, 30), replace(CONFIG, bars=BarRules(session=cal.NSE)))
        now = at(10, 0, "20261125") + 5
        (index,) = fetches(r.step([Clock(now), Positions(()), Clock(now + 0.25)]))
        evening = [(at(15, 0) + i * 60, 26020.0) for i in range(40)]
        morning = [(at(9, 15, "20261125") + i * 60, 26020.0) for i in range(45)]
        (legs,) = fetches(r.step([HistoryReply(index.id, index=evening + morning)]))
        pair, candles = Pair(DEC, 26000), [(t, 1.0, 1.0, 1.0, 1.0) for t, _ in evening + morning]
        caught_up = r.step([HistoryReply(legs.id, legs={pair.call: [(t, *[250.0] * 4) for t, *_ in candles],
                                                         pair.put: [(t, *[100.0] * 4) for t, *_ in candles]})])
        self.assertEqual([cal.show(f.record.bar.timestamp) for f in facts(caught_up, Stepped)],
                         ["2026-11-25 09:30", "2026-11-25 10:00"])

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


    def test_a_roll_moved_before_a_holiday_is_not_in_the_gap_of_a_later_resume(self):
        """Rolled on the Friday, since the Monday before expiry was a holiday; resumed on the Tuesday."""
        jan = "20270126"
        rolls = cal.schedule(cal.Rolls(), DEC, [jan])
        friday = cal.at(cal.day_of_date("20261225"), cal.hm(15, 20))
        record = protocol.BarRecord(Bar.point(int(friday) + 600, 26100.0), (), (), (), (), None,
                                    protocol.Ledger(0.0, 1e6, 0.0, None, None))
        logged = [RollPlanned(jan, friday), Rolled(jan, 26000.0, 26100.0), RollFilled((), (), None, 0)]
        tuesday = cal.at(cal.day_of_date("20261229"), cal.hm(9, 0))

        def resume(facts):
            r = Run(self, "long_breakout", state=engine.start(engine.restore(CONFIG, DEC, rolls, facts), fresh=False))
            self.assertEqual(r.state.front, jan)
            return r.step([Clock(tuesday), Positions(()), Clock(tuesday + 0.25)])[-1]

        self.assertIsInstance(resume([*logged, Stepped("live", record)]), FetchHistory)
        early = Stepped("live", replace(record, bar=Bar.point(int(friday) - 1200, 26100.0)))
        fetch = resume([early, *logged])  # stopped before the rollover's own bar was stepped: it is backfilled
        self.assertIsInstance(fetch, FetchHistory)

    def test_a_flat_run_moves_to_the_next_month_once_the_open_has_settled(self):
        """At 09:15 the months' quotes are too wide to take the gap between them."""
        jan, day, config = "20270125", "20261228", replace(CONFIG, bars=BarRules(), stale_after=5.0)
        old, new, opened = Pair(DEC, 25000), Pair(jan, 25000), at(9, 15, "20261228")

        def quotes(t, value):
            return [Index(t, 25000), quote(t, old.put, 100), quote(t, old.call, value - 25000 + 100),
                    quote(t, new.put, 100), quote(t, new.call, value - 25000 + 220), Clock(t)]

        r = Run(self, "long_breakout", config, state=engine.create(config, DEC, cal.schedule(cal.Rolls(), DEC, [jan])))
        thursday = at(15, 0, "20261224")
        r.drive([e for t in (thursday, thursday + 2690) for e in quotes(t, 25000)] + [Clock(at(15, 45, "20261224") + 3)])
        waiting = r.drive([e for s in range(0, 300, 4) for e in quotes(opened + s, 25060)])
        self.assertEqual((facts(waiting, Rolled), facts(waiting, Triggered), r.state.front), ([], [], DEC))
        moved = r.drive(quotes(opened + 300, 25060))
        self.assertEqual(([f.gap for f in facts(moved, Rolled)], places(moved), r.state.front), ([120.0], [], jan))
        entered = r.drive(quotes(opened + 304, 25060))
        self.assertEqual([f.pairs for f in facts(entered, Executed)], [(new,)])

    def test_a_run_stopped_between_its_rollover_and_that_bars_end_makes_the_bar_an_unbroken_run_makes(self):
        """The 28 Dec rollover at 15:20, in the bar that ends at 15:45."""
        self.compare_roll_restart(20)

    def test_restarting_after_a_delayed_roll_uses_the_actual_switch_minute(self):
        self.compare_roll_restart(25)

    def compare_roll_restart(self, switched):
        jan, day = "20270125", "20261228"
        rolls = cal.schedule(cal.Rolls(), DEC, [jan])
        old, new = Pair(DEC, 24600), Pair(jan, 24600)  # below the entry's stop

        def market_at(t):  # December's call falls and January's rises, a point a minute, off 15:00
            n = (t - at(15, 0, day)) // 60
            if n < switched:
                return [Index(t, 24620), quote(t, old.put, 100), quote(t, old.call, 120 - n), Clock(t)]
            return [Index(t, 24620), quote(t, old.put, 100), quote(t, new.put, 100), quote(t, old.call, 120 - n),
                    quote(t, new.call, 220 + n), Clock(t)]

        def candles(value, end):  # every minute at the price it is quoted at
            return [(t, *[value((t - at(15, 0, day)) // 60)] * 4) for t in range(int(at(14, 30, day)), int(end), 60)]

        def minutes_to(end):
            return {old.call: candles(lambda n: 120 - n, end), new.call: candles(lambda n: 220 + n, end),
                    old.put: candles(lambda n: 100, end), new.put: candles(lambda n: 100, end)}

        record = protocol.BarRecord(Bar.point(int(at(15, 0, day)), 24620.0), (), (), (), (), None,
                                    protocol.Ledger(0.0, 1e6, 0.0, None, None))
        before, config = [Stepped("live", record)], replace(CONFIG, bars=BarRules())

        def run(logged):
            state = engine.restore(config, DEC, rolls, logged, roll_times={jan: at(15, switched, day) + .25})
            r = Run(self, "long_breakout", config=config, state=state)
            r.call(record.bar)
            for fact in logged[1:]:
                if isinstance(fact, Rolled):
                    r.call(protocol.Roll(fact.exit_price, fact.entry_price, ()))
            return r

        unbroken = run(before)
        effects = unbroken.drive([e for m in range(0, 46) for e in market_at(at(15, m, day))] + [Clock(at(15, 45, day) + 3)])
        (whole,), (rolled,), (filled,) = (facts(effects, kind) for kind in (Stepped, Rolled, RollFilled))
        self.assertEqual(rolled.expiry, jan)
        for stopped, back in ((25, at(15, 26, day)), (40, at(15, 41, day)), (40, at(9, 0, "20261229"))):
            r = run([*before, rolled, filled])
            r.state = engine.start(r.state, fresh=False)
            now = back + 5
            (index,) = fetches(r.step([Clock(now), Positions(()), Clock(now + 0.25)]))
            end = min(back, at(15, 45, day))
            step = r.step([HistoryReply(index.id, index=[(t, 24620.0) for t, *_ in candles(lambda n: 0, end)])])
            (legs,) = fetches(step)
            effects = r.step([HistoryReply(legs.id, legs=minutes_to(end))])
            if back < end + 1 and end < at(15, 45, day):
                rest = range(int((back - at(15, 0, day)) // 60) + 1, 46)
                effects = r.drive([e for m in rest for e in market_at(at(15, m, day))] + [Clock(at(15, 45, day) + 3)])
            (made,) = facts(effects, Stepped)
            self.assertEqual((made.record.bar, made.record.orders), (whole.record.bar, whole.record.orders),
                             f"stopped 15:{stopped}, back {cal.show(back)}")


class SequencingRulesTest(unittest.TestCase):
    """The rules Python guarantees (docs/protocol/strategy.md, 5–10)."""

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
