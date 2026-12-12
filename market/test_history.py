"""Warmup bars from minute history: two requests, the right legs, the backtest's extrema rule, and minutes
before the rollover back-adjusted into the front month's terms. Plus a golden check against a recorded UAT
run."""

import json
import unittest
from pathlib import Path

from market import calendar as cal
from market.bars import Bar, BarRules
from market.calendar import Rolls
from market.history import CatchUp, Done, HistoryReply, LastRoll, Next
from market.instrument import Instrument, Pair

FRONT = "20261229"
PREVIOUS = "20261124"  # rolled off on Mon 23 Nov at 15:20
RUN = Path(__file__).resolve().parent.parent / "runs" / "uat" / "chandelier" / "2026-12-04-150041"


def minutes(date, start, end):
    day = cal.day_of_date(date)
    return [cal.at(day, m * 60) for m in range(start, end)]


# Mon 23 Nov 15:00–15:29 and Tue 24 Nov 09:15–09:59
INDEX = minutes("20261123", 900, 930) + minutes("20261124", 555, 600)
NOW = cal.at(cal.day_of_date("20261124"), 10 * 3600) + 5


def constant(value):
    return [(m, value) for m in INDEX]


def flat(value, minutes=INDEX):
    """Minute candles that never move."""
    return [(m, value, value, value, value) for m in minutes]


def catch_up(sessions=2):
    return CatchUp.start(FRONT, NOW, None, bars=BarRules(), rolls=Rolls(), strike_step=100, sessions=sessions)


class WarmupTest(unittest.TestCase):
    def test_after_the_cash_close_the_strike_holds_and_the_1500_bar_runs_to_1545(self):
        index = minutes("20261217", 555, 945) + minutes("20261218", 555, 945)
        closes = [(m, 25650.0 if cal.cash_closed(cal.NSE, m) and m % 3600 < 1800 else 25810.0) for m in index]
        now = cal.at(cal.day_of_date("20261218"), cal.hm(15, 50))
        c, _ = CatchUp.start(FRONT, now, None, bars=BarRules(), rolls=Rolls(), strike_step=100, sessions=2)
        step = c.on_reply(HistoryReply("warmup-index", index=closes))
        self.assertEqual({i.strike for i in step.request.instruments}, {25800})  # never the late 25650 print
        pair = Pair(FRONT, 25800)
        legs = {pair.call: flat(200.0, index), pair.put: flat(190.0, index)}
        done = step.catch_up.on_reply(HistoryReply("warmup-legs", legs=legs))
        last_two = [cal.show(b.timestamp)[-5:] for b in done.bars[-2:]]
        self.assertEqual(last_two, ["15:00", "15:45"])
        self.assertEqual(len(done.bars), 26)  # 13 bars a day

    def test_two_requests_then_back_adjusted_bars(self):
        c, first = catch_up()
        self.assertEqual((first.id, first.instruments, first.until), ("warmup-index", None, NOW - 5))
        step = c.on_reply(HistoryReply("warmup-index", index=constant(26020.0)))
        self.assertIsInstance(step, Next)
        self.assertEqual(step.request.id, "warmup-legs")
        for p in (Pair(PREVIOUS, 26000), Pair(FRONT, 26000)):
            self.assertIn(p.call, step.request.instruments)
            self.assertIn(p.put, step.request.instruments)
        # the previous pair is 26050, the front pair 26150: a gap of 100
        legs = {Pair(PREVIOUS, 26000).call: flat(150.0), Pair(PREVIOUS, 26000).put: flat(100.0),
                Pair(FRONT, 26000).call: flat(250.0), Pair(FRONT, 26000).put: flat(100.0)}
        done = step.catch_up.on_reply(HistoryReply("warmup-legs", legs=legs))
        self.assertIsInstance(done, Done)
        self.assertEqual(len(done.bars), 3)
        self.assertTrue(all(b == Bar.point(b.timestamp, 26150.0) for b in done.bars))
        self.assertEqual(cal.show(done.bars[0].timestamp)[-5:], "15:40")

    def test_a_reply_for_another_request_is_not_ours(self):
        c, _ = catch_up()
        self.assertIsNone(c.on_reply(HistoryReply("backfill-index", index=constant(26020.0))))

    def test_too_few_sessions_fails(self):
        c, _ = catch_up(sessions=3)
        self.assertEqual(c.on_reply(HistoryReply("warmup-index", index=constant(26020.0))).reason,
                         "warmup: only 2 sessions of index history")

    def test_a_backfill_keeps_only_bars_after_the_last_logged_one(self):
        last = cal.at(cal.day_of_date("20261124"), cal.hm(9, 30))
        c, first = CatchUp.start(FRONT, NOW, last, bars=BarRules(), rolls=Rolls(), strike_step=100, sessions=2)
        self.assertEqual(first.id, "backfill-index")
        step = c.on_reply(HistoryReply("backfill-index", index=constant(26020.0)))
        legs = {Pair(FRONT, 26000).call: flat(250.0), Pair(FRONT, 26000).put: flat(100.0)}
        done = step.catch_up.on_reply(HistoryReply("backfill-legs", legs=legs))
        self.assertEqual([cal.show(b.timestamp)[-5:] for b in done.bars], ["10:00"])

    def test_a_minutes_high_is_the_calls_high_less_the_puts_low(self):
        """The backtest's extrema rule; a leg with no candle in a minute is flat at its latest close."""
        last = cal.at(cal.day_of_date("20261124"), cal.hm(9, 30))
        c, _ = CatchUp.start(FRONT, NOW, last, bars=BarRules(), rolls=Rolls(), strike_step=100, sessions=2)
        step = c.on_reply(HistoryReply("backfill-index", index=constant(26020.0)))
        minutes = [m for m in INDEX if m >= last]
        call = [(m, 250.0, 256.0, 247.0, 251.0) for m in minutes]
        put = [(m, 100.0, 103.0, 98.0, 101.0) for m in minutes[:5]]  # then no trades: flat at 101
        done = step.catch_up.on_reply(HistoryReply("backfill-legs", legs={Pair(FRONT, 26000).call: call,
                                                                          Pair(FRONT, 26000).put: put}))
        self.assertEqual(done.bars, (Bar(int(last) + 1800, 26150.0, 26158.0, 26144.0, 26150.0),))

    def test_minutes_no_option_close_prices_fail(self):
        last = cal.at(cal.day_of_date("20261124"), cal.hm(9, 30))
        c, _ = CatchUp.start(FRONT, NOW, last, bars=BarRules(), rolls=Rolls(), strike_step=100, sessions=2)
        step = c.on_reply(HistoryReply("backfill-index", index=constant(26020.0)))
        self.assertEqual(step.catch_up.on_reply(HistoryReply("backfill-legs")).reason,
                         "backfill: no option closes for the index's minutes")

    def test_the_bar_still_open_comes_back_as_far_as_it_got(self):
        day = cal.day_of_date("20261124")
        now, last = cal.at(day, cal.hm(10, 10)) + 5, cal.at(day, cal.hm(9, 30))
        c, first = CatchUp.start(FRONT, now, last, bars=BarRules(), rolls=Rolls(), strike_step=100, sessions=2)
        self.assertEqual(first.until, now - 5)
        index = [(m, 26020.0) for m in minutes("20261124", 555, 610)]  # to 10:09
        step = c.on_reply(HistoryReply("backfill-index", index=index))
        legs = {Pair(FRONT, 26000).call: flat(250.0, [m for m, _ in index]),
                Pair(FRONT, 26000).put: flat(100.0, [m for m, _ in index])}
        done = step.catch_up.on_reply(HistoryReply("backfill-legs", legs=legs))
        self.assertEqual([cal.show(b.timestamp)[-5:] for b in done.bars], ["10:00"])
        self.assertEqual(done.open, Bar.point(int(cal.at(day, cal.hm(10, 30))), 26150.0))


class BackfillWindowTest(unittest.TestCase):
    """A backfill asks for the days it needs, not the warmup's 39."""

    def start(self, front, now, last):
        return CatchUp.start(front, now, last, bars=BarRules(), rolls=Rolls(), strike_step=100, sessions=16)

    def test_it_asks_for_the_index_from_just_over_a_week_before_the_last_bar_and_for_options_from_its_day(self):
        day = cal.day_of_date("20261217")
        last, now = cal.at(day, cal.hm(12, 0)), cal.at(day, cal.hm(12, 40)) + 5
        c, first = self.start(FRONT, now, last)
        self.assertEqual(cal.date(first.since), "20261208")
        index = [(m, 25620.0) for d in ("20261216", "20261217") for m in minutes(d, 555, 760)]
        step = c.on_reply(HistoryReply("backfill-index", index=index))
        self.assertEqual(step.request.since, cal.at(day, 0))

    def test_a_warmup_still_asks_for_every_session(self):
        _, first = self.start(FRONT, NOW, None)
        self.assertEqual(cal.day_of(NOW) - cal.day_of(first.since), 39)

    def test_the_day_after_a_rollover_still_finds_the_rollover(self):
        """Rolled Mon 28 Dec at 15:20, the last bar at 15:45; resumed at 10:05 on expiry day."""
        monday, tuesday = cal.day_of_date("20261228"), cal.day_of_date("20261229")
        last, now = cal.at(monday, cal.hm(15, 45)), cal.at(tuesday, cal.hm(10, 5)) + 5
        c, first = self.start("20270125", now, last)
        index = [(m, 25620.0) for d, end in (("20261224", 930), ("20261228", 930), ("20261229", 605))
                 for m in minutes(d, 555, end)]
        self.assertLessEqual(first.since, index[0][0])
        step = c.on_reply(HistoryReply("backfill-index", index=index))
        self.assertEqual((step.catch_up.plan.previous, cal.show(step.catch_up.plan.roll)),
                         ("20261229", "2026-12-28 15:20"))
        at = [m for m, _ in index]
        legs = {Pair(e, 25600).call: flat(call, at) for e, call in (("20261229", 120.0), ("20270125", 220.0))}
        legs |= {Pair(e, 25600).put: flat(100.0, at) for e in ("20261229", "20270125")}
        done = step.catch_up.on_reply(HistoryReply("backfill-legs", legs=legs))
        self.assertEqual([b.close for b in done.bars], [25720.0] * 2)

    def test_a_rollover_the_run_made_is_backfilled_across_at_its_own_gap(self):
        """Rolled Mon 28 Dec at 15:20 and stopped before the 15:45 bar. Until Tuesday trades, the sessions don't
        show that the old month expires on it, so the rollover comes from the log."""
        monday, tuesday = cal.day_of_date("20261228"), cal.day_of_date("20261229")
        rolled = LastRoll("20261229", cal.at(monday, cal.hm(15, 20)), 97.0)
        for now, ends in ((cal.at(monday, cal.hm(15, 26)), 926), (cal.at(tuesday, cal.hm(9, 0)), 945)):
            c, _ = CatchUp.start("20270125", now + 5, cal.at(monday, cal.hm(15, 0)), bars=BarRules(), rolls=Rolls(),
                                 strike_step=100, sessions=16, last_roll=rolled)
            index = [(m, 25620.0) for d, end in (("20261224", 945), ("20261228", ends)) for m in minutes(d, 555, end)]
            step = c.on_reply(HistoryReply("backfill-index", index=index))
            self.assertEqual({i.expiry for i in step.request.instruments}, {"20261229", "20270125"})
            at = [m for m, _ in index]
            legs = {Pair(e, 25600).call: flat(call, at) for e, call in (("20261229", 120.0), ("20270125", 220.0))}
            legs |= {Pair(e, 25600).put: flat(100.0, at) for e in ("20261229", "20270125")}
            done = step.catch_up.on_reply(HistoryReply("backfill-legs", legs=legs))
            bar = Bar(int(cal.at(monday, cal.hm(15, 45))), 25717.0, 25720.0, 25717.0, 25720.0)
            self.assertEqual((done.bars, done.open), ((bar,), None) if now > bar.timestamp else ((), bar))


def instrument(j) -> Instrument:
    return Instrument(j["expiry"], int(j["strike"]), "CE" if j["right"] == ["Call"] else "PE")


@unittest.skipUnless(RUN.exists(), "needs the 4 Dec UAT run under runs/")
class RecordedRunTest(unittest.TestCase):
    """The warmup bars built from the run's recorded history replies equal the bars its OCaml
    engine stepped. It recorded minute closes, so its legs are flat candles here."""

    def test_warmup_bars_equal_the_engines(self):
        events = [json.loads(line) for line in (RUN / "events.ndjson").read_text().splitlines()]
        header, actions = events[0], [e["action"] for e in events[1:]]
        config = header["config"]
        stepped = [a[1][1]["bar"] for a in actions if a[0] == "Log" and a[1][0] == "Stepped"
                   and a[1][1]["kind"] == ["Warmup"]]
        request = next(a[1][1] for a in actions if a[0] == "Send" and a[1][0] == "Fetch_history")
        replies = [json.loads(line)[1][1] for line in (RUN / "inputs.ndjson").read_text().splitlines()
                   if '"History"' in line]
        session = cal.Session(*config["session"])
        rules = BarRules(config["bar_seconds"], session, config["grace"])
        rolls = Rolls(config["roll_sessions_before"], config["roll_time"])
        c, first = CatchUp.start(header["front"], request["until"], None, bars=rules, rolls=rolls,
                                 strike_step=int(config["strike_step"]), sessions=config["warmup_sessions"])
        self.assertEqual((first.since, first.until), (request["from"], request["until"]))
        index = replies[0]
        step = c.on_reply(HistoryReply(index["id"], index=index["index"]))
        logged = next(a[1][1]["target"][1] for a in actions
                      if a[0] == "Send" and a[1][0] == "Fetch_history" and a[1][1]["id"] == "warmup-legs")
        self.assertEqual(set(step.request.instruments), {instrument(i) for i in logged})
        legs = {instrument(i): [(m, c, c, c, c) for m, c in closes] for i, closes in replies[1]["legs"]}
        done = step.catch_up.on_reply(HistoryReply(replies[1]["id"], legs=legs))
        want = [Bar(b["timestamp"], b["open_"], b["high"], b["low"], b["close"]) for b in stepped]
        self.assertEqual(len(done.bars), len(want))
        self.assertEqual(list(done.bars), want)
