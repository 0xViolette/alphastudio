"""The live monitor against logs written as a run writes them."""

import io
import random
import time
import unittest
import unittest.mock
from dataclasses import replace
from datetime import date, datetime

from live import inputs, monitor, runs
from live.broker import FetchHistory, Index, OrderLeg, Place, Quote
from live.engine import Alert, Clock, Config
from live.facts import Executed, RollFilled, Rolled, Stepped, Triggered
from live.fixtures import RunsTestCase
from live.monitor import Candles, Fold
from live.protocol import BarRecord, Fill, Intent, Ledger, Request, Tick
from live.runs import IST, Header, Run
from market.bars import BarRules
from market.bars import Bar
from market.basket import Side
from market.book import Book
from market import calendar as cal
from market.calendar import Session
from market.history import HistoryRequest
from market.instrument import Instrument, Pair
from market.synthetic import SyntheticFuture

FRONT = "20261229"
ALWAYS = replace(Config(), bars=BarRules(session=None))


def quote(at, strike, right, bid, ask, expiry=FRONT):
    return runs.input_line(Quote(at, Instrument(expiry, strike, right), bid, ask)).encode()


def index(at, price):
    return runs.input_line(Index(at, price)).encode()


def clock(at):
    return runs.input_line(Clock(at)).encode()


def stop(id, action, price):
    return Request(id, (action, None), ("Stop", price))


def stepped(end, orders=(), observed=None, kind="live"):
    return Stepped(kind, BarRecord(Bar(end, 1, 2, 0.5, 1.5), (), tuple(orders), (), tuple((observed or {}).items()),
                                   None, Ledger(0.0, 1e6, 0.0, None, None)))


def engine_ticks(events, model=SyntheticFuture()):
    """The series ticks by the engine's rule (`engine.step`): a quote of the ATM pair, or an index that
    moves the ATM strike."""
    book, ticks = Book(), []

    def tick(at, contract):
        price = model.price(book, contract)
        if price is not None:
            ticks.append((at, price, contract.strike))
    for event in events:
        if isinstance(event, Quote):
            book = book.quote(event.time, event.instrument, event.bid, event.ask)
            contract = model.contract(book, FRONT)
            if contract is not None and event.instrument in model.instruments(contract):
                tick(event.time, contract)
        else:
            before = model.contract(book, FRONT)
            book = book.with_index(event.time, event.price)
            if (contract := model.contract(book, FRONT)) != before:
                tick(event.time, contract)
    return ticks


class SeriesTest(unittest.TestCase):
    def test_the_series_ticks_as_the_engines_does(self):
        rng, events, at = random.Random(7), [], 1_800_000_000.0
        for _ in range(3000):
            at += rng.random()
            if rng.random() < 0.15:
                events.append(Index(at, 25000 + rng.uniform(-160, 160)))
            else:
                strike, side = 24800 + 100 * rng.randrange(5), rng.choice(["CE", "PE"])
                bid = None if rng.random() < 0.03 else round(rng.uniform(100, 300), 2)
                events.append(Quote(at, Instrument(FRONT, strike, side), bid, None if bid is None else bid + 0.5))
        fold = Fold(FRONT, 100, None)
        for event in events:
            fold.feed(runs.input_line(event).encode())
        expected = engine_ticks(events)
        self.assertGreater(len(expected), 500)
        self.assertEqual(fold.take(), expected)

    def test_only_ticks_in_session_form_candles(self):
        fold = Fold(FRONT, 100, Session())
        open_ = datetime(2026, 12, 14, 9, 15, tzinfo=IST).timestamp()
        for line in (index(open_ - 60, 25010), quote(open_ - 60, 25000, "CE", 200, 201),
                     quote(open_ - 59, 25000, "PE", 190, 191), quote(open_ + 1, 25000, "CE", 202, 203)):
            fold.feed(line)
        self.assertEqual(fold.take(), [(open_ + 1, 25012.0, 25000)])
        self.assertEqual(fold.last, (open_ + 1, 25012.0, 25000))

    def test_after_the_cash_close_the_series_keeps_its_pair_and_ticks_to_1545(self):
        fold = Fold(FRONT, 100, cal.NSE)
        at = datetime(2026, 12, 18, 15, 29, tzinfo=IST).timestamp()
        for line in (index(at, 25808), quote(at, 25800, "CE", 219, 220), quote(at, 25800, "PE", 179, 180),
                     index(at + 600, 25728.55),  # 15:39: the index's late print of its official close
                     quote(at + 900, 25800, "CE", 194, 195), quote(at + 900, 25800, "PE", 200, 201),
                     quote(at + 960, 25800, "CE", 190, 191)):  # 15:45: closed
            fold.feed(line)
        self.assertEqual(fold.series_pair(), (FRONT, 25800))
        self.assertEqual(fold.take()[-1], (at + 900, 25794.0, 25800))

    def test_an_index_print_after_the_close_leaves_the_last_price_alone(self):
        fold = Fold(FRONT, 100, cal.NSE)
        at = datetime(2026, 12, 18, 15, 29, tzinfo=IST).timestamp()
        for line in (index(at, 25808), quote(at, 25800, "CE", 194, 195), quote(at, 25800, "PE", 200, 201),
                     quote(at, 25700, "CE", 250, 251), quote(at, 25700, "PE", 158, 159),
                     index(at + 961, 25728.55)):  # 15:45:01
            fold.feed(line)
        self.assertEqual(fold.last, (at, 25794.0, 25800))
        fold.feed(index(at + 63600, 25728.55))  # the next morning, 09:09
        self.assertEqual(fold.series_pair(), (FRONT, 25700))

    def test_a_candle_opens_on_its_minutes_first_tick_and_closes_on_its_last(self):
        candles = Candles()
        for at, price in [(120.5, 10), (130, 12), (150, 9), (179.9, 11), (180, 11.5), (179.95, 8)]:
            candles.add(at, price)
        self.assertEqual(candles.rows, [[120, 10, 12, 8, 8], [180, 11.5, 11.5, 11.5, 11.5]])


class LogTest(unittest.TestCase):
    def test_seek_finds_the_first_line_stamped_at_or_after_a_time(self):
        log = b'{"event": "HistoryReply", "bars": [1, 2, 3]}\n' + b"".join(
            quote(100.0 + n, 25000, "CE", 1, 2) for n in range(50))
        file = io.BytesIO(log)
        offset = inputs.seek(file, 120.5)
        self.assertEqual(log[offset:].split(b"\n")[0], quote(121.0, 25000, "CE", 1, 2).strip())
        self.assertEqual(inputs.seek(file, 0), 0)
        self.assertEqual(inputs.seek(file, 1e12), len(log))


class GapsTest(unittest.TestCase):
    def test_a_minute_without_a_clock_is_stopped_and_a_minute_without_a_tick_while_running_is_stale(self):
        stopped = [[-500, 20], [100, 250], [600, 630]]  # into the span by 20 s, then 150 s, then 30 s: too short
        quiet = [[0, 400], [700, 730]]
        self.assertEqual(monitor.gaps(0, 1000, stopped, quiet),
                         [[20, 100, "stale"], [100, 250, "stopped"], [250, 400, "stale"]])

    def test_a_pause_shows_only_where_the_run_was_up_and_ticking_with_the_reasons_that_held_a_minute(self):
        stopped, quiet = [[600, 700]], [[100, 200]]
        paused = [[90, 205, "stale quotes"], [150, 400, "venue disconnected"], [650, 800, "venue disconnected"],
                  [900, 930, "stale quotes"]]
        self.assertEqual(monitor.gaps(0, 1000, stopped, quiet, paused),
                         [[100, 200, "stale"], [200, 400, "paused", "venue disconnected"], [600, 700, "stopped"],
                          [700, 800, "paused", "venue disconnected"]])


class RunTest(RunsTestCase):
    def setUp(self):
        super().setUp()
        self.run = Run(runs.RUNS / "prod" / "chandelier" / "2026-12-14-090000")
        runs.create(self.run, Header("chandelier", "build", "prod", FRONT, "20270125", ALWAYS))
        self.inputs = self.run.inputs_file.open("ab")
        self.events = self.run.events_file.open("a")

    def tearDown(self):
        self.inputs.close()
        self.events.close()

    def write(self, *lines):
        self.inputs.write(b"".join(lines))
        self.inputs.flush()

    def log(self, at, *values):
        for value in values:
            self.events.write(runs.logged_line(at, value))
        self.events.flush()

    def test_a_fills_slippage_splits_into_overshoot_strike_basis_and_execution(self):
        """A short trigger at 24,995, crossed as the ATM 24,900 pair ticked 24,994.5, sold the 25,000 pair,
        at 24,993 then, for 24,992."""
        t = 1_800_000_000.0
        self.write(index(t, 24940), quote(t, 24900, "CE", 200, 201), quote(t, 24900, "PE", 106, 106),
                   quote(t + 0.5, 25000, "CE", 150, 151), quote(t + 0.5, 25000, "PE", 157, 158))
        sell = Fill("SE", Side.SELL, 24992.0, 24995.0, 1.0, 100.0)
        self.log(t + 1, Triggered(Tick(24994.5, False), Intent("SE", Side.SELL, 1.0, 24995.0)),
                 Place("e1.1", (OrderLeg(Instrument(FRONT, 25000, "CE"), Side.SELL, 65, 140.0),)))
        self.log(t + 1.6, Executed("SE", (sell,), (Pair(FRONT, 25000),), Pair(FRONT, 25000), -65))
        (row,) = monitor.executions(self.run, list(self.run.lines()))
        self.assertEqual((row["overshoot"], row["basis"], row["execution"], row["slip"]), (0.5, 1.5, 1.0, 3.0))
        self.assertEqual(row["slip_rupees"], 3.0 * 65)
        self.assertAlmostEqual(row["latency"], 0.6, places=3)

    def test_a_working_order_lasts_from_its_step_until_the_next_step_or_its_trigger(self):
        t = 1_800_000_000
        self.log(t + 2, stepped(t, [stop("SE", "Enter_short", 100.0), stop("SE cover", "Exit_long", 100.0)]))
        self.log(t + 1802, stepped(t + 1800, [stop("SE", "Enter_short", 95.0), stop("2NS", "Exit_short", 120.0)]))
        self.log(t + 1860, Triggered(Tick(94.5, False), Intent("SE", Side.SELL, 1.0, 95.0)))
        self.log(t + 3602, stepped(t + 3600, [stop("2NS", "Exit_short", 120.0)]))
        orders = monitor.history(self.run, list(self.run.lines()))["orders"]
        self.assertEqual(orders["SE"], {"action": "Enter_short", "type": "Stop",
                                        "spans": [[t, t + 1800, 100.0], [t + 1800, t + 1860, 95.0]]})
        self.assertEqual(orders["SE cover"]["spans"], [[t, t + 1800, 100.0]])
        self.assertEqual(orders["2NS"]["spans"], [[t + 1800, None, 120.0]])

    def test_an_observation_holds_from_its_bar_until_the_next_and_a_missing_one_breaks_it(self):
        t = 1_800_000_000
        for n, value in enumerate([1.0, 1.0, None, 2.0]):
            self.log(t + 1800 * n + 2, stepped(t + 1800 * n, observed={"chand_l": value}))
        history = monitor.history(self.run, list(self.run.lines()))
        self.assertEqual(history["observations"]["chand_l"], [[t, t + 3600, 1.0], [t + 5400, None, 2.0]])
        self.assertEqual([bar[0] for bar in history["bars"]], [t, t + 1800, t + 3600, t + 5400])

    def test_the_position_steps_at_each_execution_and_a_rollover_moves_the_working_orders(self):
        t, lot = 1_800_000_000, self.run.header.config.lot_size
        self.log(t - 100, Alert("started"))
        self.log(t + 2, stepped(t, [stop("2NS", "Exit_short", 120.0)]))
        sell = Fill("SE", Side.SELL, 99.0, 100.0, 1.0, 10.0)
        self.log(t + 60, Executed("SE", (sell,), (Pair(FRONT, 25000),), Pair(FRONT, 25000), int(-lot)))
        self.log(t + 600, Rolled("20270125", 99.0, 109.0))
        self.log(t + 605, RollFilled((), (), Pair("20270125", 25000), int(-lot)))
        history = monitor.history(self.run, list(self.run.lines()))
        self.assertEqual(history["started"], t - 100)
        self.assertEqual(history["position"], [[t - 100, t + 60, 0.0], [t + 60, None, -1.0]])
        self.assertEqual(history["orders"]["2NS"]["spans"], [[t, t + 605, 120.0], [t + 605, None, 130.0]])

    def ledger(self):
        ledger = monitor.standing(self.run, list(self.run.lines()), float("inf"))["ledger"]
        return {key: value if value is None else round(value, 2) for key, value in ledger.items()}

    def filled(self, at, id, side, price, fees, units, lots=1.0):
        pair = Pair(FRONT, 25900)
        self.log(at, Executed(id, (Fill(id, side, price, price, lots, fees),), (pair,), pair if units else None, units))

    def test_a_reversal_between_bars_moves_the_ledger_at_once(self):
        """14 Dec 2026, 12:00: the panel showed the new short at the closed long's entry until 12:30."""
        t = 1_800_000_000
        held = Ledger(1.0, 1008630.762827358, 8630.762827357952, 25998.2, 25998.2)
        bar = stepped(t)
        self.log(t + 2, replace(bar, record=replace(bar.record, ledger=held)))
        self.filled(t + 3, "SE cover", Side.SELL, 25917.9, 94.57219537700001, 0)
        self.assertEqual(self.ledger(), {"lots": 0.0, "realised": 3316.69, "entry": None, "avg_entry": None})
        self.filled(t + 4, "SE", Side.SELL, 25919.25, 94.6559549295, -65)
        self.assertEqual(self.ledger(), {"lots": -1.0, "realised": 3222.03, "entry": 25919.25, "avg_entry": 25919.25})
        self.assertEqual(round(monitor.summary(self.run)["totals"]["realised"], 2), 3222.03)

    def test_a_partial_close_keeps_the_entry(self):
        t = 1_800_000_000
        self.log(t + 2, stepped(t))
        self.filled(t + 3, "SE", Side.SELL, 100.0, 10.0, -130, lots=2.0)
        self.filled(t + 4, "2NS", Side.BUY, 90.0, 5.0, -65)
        self.assertEqual(self.ledger(), {"lots": -1.0, "realised": 635.0, "entry": 100.0, "avg_entry": 100.0})

    def test_a_rollover_carries_the_entry_by_the_gap(self):
        t, later = 1_800_000_000, Pair("20270125", 25900)
        self.log(t + 2, stepped(t))
        self.filled(t + 3, "LE", Side.BUY, 100.0, 10.0, 65)
        self.log(t + 4, Rolled("20270125", 110.0, 130.0))
        self.log(t + 5, RollFilled((Fill("ROLLOVER_SQUAREOFF", Side.SELL, 109.0, 110.0, 1.0, 5.0),
                                    Fill("ROLLOVER_REENTRY", Side.BUY, 131.0, 130.0, 1.0, 5.0)),
                                   (Pair(FRONT, 25900), later), later, 65))
        self.assertEqual(self.ledger(), {"lots": 1.0, "realised": 565.0, "entry": 120.0, "avg_entry": 120.0})

    def rolled(self, t):
        """Long from 25,000, rolled out at 25,200 into the next month at 25,300: 200 points made, no fees."""
        self.log(t + 2, stepped(t))
        self.filled(t + 3, "LE", Side.BUY, 25000.0, 0.0, 65)
        self.log(t + 4, Rolled("20270125", 25200.0, 25300.0))
        fills = (Fill("ROLLOVER_SQUAREOFF", Side.SELL, 25200.0, 25200.0, 1.0, 0.0),
                 Fill("ROLLOVER_REENTRY", Side.BUY, 25300.0, 25300.0, 1.0, 0.0))
        later = Pair("20270125", 25300)
        self.log(t + 5, RollFilled(fills, (Pair(FRONT, 25900), later), later, 65))
        return fills

    def test_open_profit_after_a_rollover_is_what_the_new_contract_made(self):
        t = 1_800_000_000
        self.rolled(t)
        facts = monitor.standing(self.run, list(self.run.lines()), float("inf"))
        position = monitor._position(facts, unittest.mock.Mock(price=lambda pair: 25310.0))
        self.assertEqual((position["avg_entry"], position["cost"], position["open_pnl"]), (25100.0, 25300.0, 650.0))
        self.assertEqual(facts["ledger"]["realised"], 13000.0)

    def test_a_close_after_a_rollover_books_what_the_new_contract_made(self):
        t = 1_800_000_000
        fills = self.rolled(t)
        self.filled(t + 6, "2NL", Side.SELL, 25310.0, 0.0, 0)
        self.assertEqual(self.ledger()["realised"], 13650.0)
        bar = stepped(t + 1800)  # and the same once a bar has shown the strategy's ledger, its entry moved by the gap
        held = Ledger(1.0, 1013000.0, 13000.0, 25100.0, 25100.0)
        self.run.events_file.write_text("")
        runs.create(self.run, Header("chandelier", "build", "prod", FRONT, "20270125", ALWAYS))
        self.rolled(t)
        bought = Fill("LE", Side.BUY, 25000.0, 25000.0, 1.0, 0.0)
        self.log(t + 1802, replace(bar, record=replace(bar.record, bar=Bar(t + 1800, 25300, 25310, 25290, 25310.0),
                                                       fills=(bought, *fills), ledger=held)))
        self.assertEqual(monitor.summary(self.run)["equity"][-1][1], ALWAYS.capital + 13650.0)
        self.filled(t + 1803, "2NL", Side.SELL, 25310.0, 0.0, 0)
        self.assertEqual(self.ledger()["realised"], 13650.0)

    def holding(self, at):
        """Long one lot from 25,900 since [at], the held pair quoted at 25,910, the last bar closed before the entry."""
        self.write(clock(at), index(at, 25900), quote(at, 25900, "CE", 50, 52), quote(at, 25900, "PE", 40, 42), clock(at + 60))
        self.log(at, stepped(at))
        self.filled(at + 3, "LE", Side.BUY, 25900.0, 10.0, 65)
        return ALWAYS.capital - 10.0 + 650.0

    def test_a_day_ends_with_its_position_at_the_held_pairs_price_as_the_position_panel_has_it(self):
        """18 Dec 2026: the home page read 2,987 rupees more than the panel, marking at the last bar's close."""
        worth = self.holding(datetime(2026, 12, 11, 12, tzinfo=IST).timestamp())
        with unittest.mock.patch.object(time, "time", return_value=datetime(2026, 12, 13, 12, tzinfo=IST).timestamp()):
            summary = monitor.summary(self.run)
            close = monitor.tapes(self.run)[0]["close"]
        self.assertEqual(ALWAYS.capital + close["ledger"]["realised"] + close["position"]["open_pnl"], worth)
        midnight = datetime(2026, 12, 12, tzinfo=IST).timestamp()  # this run's session closes at the day's end
        self.assertEqual(summary["equity"][-1], [midnight, worth])
        self.assertEqual([(row["day"], row["equity"], row["pnl"]) for row in summary["days"]], [("2026-12-11", worth, 640.0)])
        self.assertEqual(summary["totals"]["equity"], worth)

    def test_today_counts_at_the_price_now_between_bars(self):
        noon = datetime(2026, 12, 11, 12, tzinfo=IST).timestamp()
        worth = self.holding(noon)
        with unittest.mock.patch.object(time, "time", return_value=noon + 61):
            summary = monitor.summary(self.run)
        self.assertEqual(summary["equity"][-1], [noon + 61, worth])
        self.assertEqual(summary["days"][-1]["equity"], worth)

    def test_a_finished_sessions_tape_shows_where_the_run_stopped_and_its_data_went_stale_and_is_read_once(self):
        """Ticks each second from 10:00 to 10:05, the venue down 10:01 to 10:04; quiet from 10:05 (the run up)
        and stopped 10:07 to 10:10; ticks again until 10:12."""
        day = datetime(2026, 12, 11, tzinfo=IST)
        ten = day.replace(hour=10).timestamp()
        lines = [index(ten - 1, 25010), quote(ten - 1, 25000, "PE", 190, 191)]
        for s in range(0, 12 * 60):
            if 7 * 60 <= s < 10 * 60:
                continue
            lines.append(clock(ten + s))
            if s < 5 * 60 or s >= 10 * 60:
                lines.append(quote(ten + s + 0.5, 25000, "CE", 200 + s % 3, 201 + s % 3))
        self.write(*lines)
        self.log(ten + 60, Alert("paused: venue disconnected"))
        self.log(ten + 240, Alert("resumed: venue connected"))
        tape = monitor.tape(self.run, list(self.run.lines()), day.date())
        self.assertEqual(len(tape["candles"]), 7)
        self.assertEqual(tape["candles"][0][:2], [ten, 25010.0])
        start, end = tape["span"]
        self.assertEqual(start, ten - 1)  # the run's first line: it began that day
        self.assertEqual(tape["gaps"], [[ten + 60, ten + 240, "paused", "venue disconnected"],
                                        [ten + 299.5, ten + 419, "stale"], [ten + 419, ten + 600, "stopped"],
                                        [ten + 719, end, "stopped"]])
        self.run.inputs_file.write_bytes(b"")  # a finished day comes from the cache now
        self.assertEqual(monitor.tape(self.run, list(self.run.lines()), day.date()), tape)

    def test_a_tape_runs_to_fnos_close_even_when_the_runs_bars_stop_at_the_cash_close(self):
        """18 Dec 2026: the last candle read 25,840.30 and the price at the close 25,792.58."""
        run = Run(runs.RUNS / "prod" / "chandelier" / "2026-12-18-090000")
        runs.create(run, Header("chandelier", "build", "prod", FRONT, "20270125", replace(ALWAYS, bars=BarRules(session=Session()))))
        at = datetime(2026, 12, 18, 15, 29, tzinfo=IST).timestamp()
        run.inputs_file.write_bytes(b"".join([
            clock(at), index(at, 25808), quote(at, 25800, "PE", 179, 180), quote(at, 25800, "CE", 219, 220),
            clock(at + 900), quote(at + 900, 25800, "CE", 171, 172)]))
        tape = monitor.tape(run, list(run.lines()), date(2026, 12, 18))
        self.assertEqual(tape["span"][1], at + 960)  # 15:45
        self.assertEqual(tape["candles"][-1][4], tape["close"]["series"]["price"])

    def test_trading_is_paused_until_the_engine_resumes_it_the_session_closes_or_the_engine_starts_again(self):
        t = datetime(2026, 12, 11, 12, tzinfo=IST).timestamp()
        self.log(t, Alert("paused: venue disconnected"))
        self.log(t + 100, Alert("resumed: venue connected"))
        self.log(t + 200, Alert("paused: venue disconnected"))
        self.log(t + 300, FetchHistory(HistoryRequest("backfill-index", t - 900, t + 300, None)))  # a restart
        self.log(t + 400, Alert("exits only: stale index"))
        self.log(t + 500, Alert("resumed: market data fresh"))
        self.log(t + 600, Alert("paused: stale quotes"))  # still stale at the close, where the engine lets it go
        midnight = datetime(2026, 12, 12, tzinfo=IST).timestamp()  # this run's session closes at the day's end
        self.assertEqual(monitor.paused(self.run, list(self.run.lines())),
                         [[t, t + 100, "venue disconnected"], [t + 200, t + 300, "venue disconnected"],
                          [t + 400, t + 500, "stale index, exits only"], [t + 600, midnight, "stale quotes"]])

    def test_the_sessions_are_the_weekdays_before_today_the_run_logged(self):
        days = [datetime(2026, 12, d, 11, tzinfo=IST).timestamp() for d in (10, 11, 12, 14)]  # Thu, Fri, Sat, Mon
        self.write(*(clock(t) for t in days))
        self.assertEqual(monitor.sessions(self.run, date(2026, 12, 14)), ["2026-12-10", "2026-12-11"])

    def test_a_watch_reads_on_from_where_it_stopped(self):
        t = time.time() - 30
        self.write(clock(t), index(t, 25010), quote(t, 25000, "CE", 200, 201), quote(t + 1, 25000, "PE", 190, 191))
        self.log(t + 2, Alert("paused: stale quotes"))
        watch = monitor.Watch(self.run)
        view = watch.view()
        self.assertEqual(len(view["today"]["candles"]), 1)
        self.assertEqual(view["series"]["price"], 25010.0)
        self.assertEqual([alert["text"] for alert in view["facts"]["alerts"]], ["paused: stale quotes"])
        self.write(quote(t + 3, 25000, "CE", 204, 205), b'{"event": "Quote", "ti')  # the last still being written
        update = watch.since(view["seq"], view["facts_version"])
        self.assertEqual(update["ticks"], [[t + 3, 25014.0]])
        self.assertNotIn("facts", update)
        self.assertEqual(watch.since(update["seq"], view["facts_version"])["ticks"], [])
        self.assertIsNone(watch.since(update["seq"] + 5, view["facts_version"]))  # a reader from elsewhere
        self.log(t + 4, Alert("resumed: market data fresh"))
        self.assertEqual(len(watch.since(update["seq"], view["facts_version"])["facts"]["alerts"]), 2)

    def test_a_watch_moves_to_the_next_month_when_the_run_rolls(self):
        """The rollover is logged after the watch began, so its reader may be past it."""
        jan, t = "20270125", time.time() - 30
        both = [quote(t, 25000, right, bid, bid + 1, expiry) for expiry, call in ((FRONT, 200), (jan, 300))
                for right, bid in (("CE", call), ("PE", 190))]
        self.write(clock(t), index(t, 25010), *both, clock(t + 1))
        watch = monitor.Watch(self.run)
        view = watch.view()
        self.write(clock(t + 2), quote(t + 2, 25000, "CE", 210, 211), clock(t + 3))
        other = watch.since(view["seq"], view["facts_version"])  # a second reader, up to date before the rollover
        self.assertEqual(other["series"]["price"], 25020.0)
        self.log(t + 2.5, Rolled(jan, 25020.0, 25110.0))
        self.log(t + 2.5, RollFilled((), (), None, 0))
        self.write(quote(t + 4, 25000, "CE", 302, 303, jan), clock(t + 4))
        for seen in (view, other):
            self.assertIsNone(watch.since(seen["seq"], seen.get("facts_version", view["facts_version"])))
        rolled = watch.view()
        self.assertEqual(rolled["series"], monitor.Watch(self.run).view()["series"])
        self.assertEqual(rolled["series"]["price"], 25112.0)
        self.write(quote(t + 5, 25000, "CE", 304, 305, jan))
        self.assertEqual(watch.since(rolled["seq"], rolled["facts_version"])["ticks"], [[t + 5, 25114.0]])


if __name__ == "__main__":
    unittest.main()
