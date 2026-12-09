"""Warmup bars from minute history: two requests, the right legs, the backtest's extrema rule, and minutes
before the rollover back-adjusted into the front month's terms. Plus a golden check against a recorded UAT
run."""

import json
import unittest
from pathlib import Path

from market import calendar as cal
from market.bars import Bar, BarRules
from market.calendar import Rolls
from market.history import CatchUp, Done, HistoryReply, Next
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
        self.assertEqual(cal.show(done.bars[0].timestamp)[-5:], "15:30")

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
