"""Sessions, bars, expiries and rollovers in IST (ported from rheo-live's test_safety)."""

import unittest
from dataclasses import replace
from datetime import datetime

from market import calendar as cal
from market.calendar import Roll, Rolls, Session


def ist(text: str) -> float:
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=cal.IST).timestamp()


class CalendarTest(unittest.TestCase):
    def test_roll_days(self):
        rolls = Rolls()
        self.assertEqual(cal.date(rolls.time("20261229")), "20261228")  # Tuesday expiry
        self.assertEqual(cal.date(rolls.deadline("20261229")), "20261229")
        self.assertEqual(cal.show(rolls.time("20261229")), "2026-12-28 15:20")
        self.assertEqual(cal.date(rolls.time("20270125")), "20270122")  # Monday expiry: the Friday before
        self.assertEqual(cal.date(Rolls(sessions_before=0).time("20261229")), "20261229")

    def test_a_past_roll_is_counted_in_the_sessions_there_were(self):
        sessions = [cal.day_of_date(d) for d in ("20260122", "20260123", "20260127", "20260128")]
        self.assertEqual(cal.show(Rolls().time("20260127", sessions)), "2026-01-23 15:20")  # Monday a holiday
        self.assertEqual(cal.show(Rolls(sessions_before=0).time("20260127", sessions)), "2026-01-27 15:20")
        self.assertEqual(Rolls().time("20260127", sessions[2:]), Rolls().time("20260127"))  # too few sessions

    def test_a_trading_day_goes_back_over_holidays_and_weekends(self):
        closed = {"20261228", "20261225"}
        def is_open(time):
            return cal.date(time) not in closed
        self.assertEqual(cal.show(cal.trading_day(ist("2026-12-28 15:20"), is_open)), "2026-12-24 15:20")
        self.assertEqual(cal.trading_day(ist("2026-12-29 15:20"), is_open), ist("2026-12-29 15:20"))

    def test_previous_monthly(self):
        self.assertEqual(cal.previous_monthly("20261229"), "20261124")
        sessions = [cal.day_of_date(d) for d in ("20261120", "20261123", "20261125")]
        self.assertEqual(cal.previous_monthly("20261229", sessions), "20261123")  # Tuesday a holiday

    def test_monthly_expiries(self):
        self.assertEqual(cal.monthly(["20261208", "20261229", "20261215", "20270126", "20270105"]),
                         ["20261229", "20270126"])

    def test_rolls_follow_the_session(self):
        rolls = cal.schedule(Rolls(), "20261229", ["20270126", "20261208", "20261229", "20270105", "20270126",
                                                   "20270223"])
        self.assertEqual(rolls, (Roll(Rolls().time("20261229"), Rolls().deadline("20261229"), "20270126"),
                                 Roll(Rolls().time("20270126"), Rolls().deadline("20270126"), "20270223")))

    def test_session_hours(self):
        self.assertFalse(cal.in_session(Session(), ist("2026-12-04 09:14")))
        self.assertTrue(cal.in_session(Session(), ist("2026-12-04 09:15")))
        self.assertTrue(cal.in_session(Session(), ist("2026-12-04 15:29")))
        self.assertFalse(cal.in_session(Session(), ist("2026-12-04 15:30")))
        self.assertTrue(cal.in_session(None, ist("2026-12-04 23:00")))

    def test_f_and_o_trades_to_1540_from_3_aug_and_to_1545_from_7_dec_2026(self):
        nse = cal.NSE
        self.assertFalse(cal.in_session(nse, ist("2026-07-31 15:30")))  # before 3 Aug 2026: 15:30
        self.assertTrue(cal.in_session(nse, ist("2026-08-03 15:39")))  # then 15:40
        self.assertFalse(cal.in_session(nse, ist("2026-12-04 15:40")))
        self.assertTrue(cal.in_session(nse, ist("2026-12-07 15:35")))
        self.assertTrue(cal.in_session(nse, ist("2026-12-07 15:44")))
        self.assertFalse(cal.in_session(nse, ist("2026-12-07 15:45")))
        self.assertEqual(cal.show(cal.closes_at(nse, ist("2026-07-31 10:00"))), "2026-07-31 15:30")
        self.assertEqual(cal.show(cal.closes_at(nse, ist("2026-12-04 10:00"))), "2026-12-04 15:40")
        self.assertEqual(cal.show(cal.closes_at(nse, ist("2026-12-07 10:00"))), "2026-12-07 15:45")
        self.assertEqual(Session(), replace(nse, f_and_o=()))  # an old run's header: 15:30 always
        self.assertFalse(cal.in_session(Session(), ist("2026-12-18 15:35")))

    def test_the_cash_market_still_closes_at_1530(self):
        nse = cal.NSE
        self.assertFalse(cal.cash_closed(nse, ist("2026-12-07 15:29")))
        self.assertTrue(cal.cash_closed(nse, ist("2026-12-07 15:30")))
        self.assertTrue(cal.cash_closed(nse, ist("2026-12-07 15:44")))
        self.assertFalse(cal.cash_closed(nse, ist("2026-12-07 15:45")))  # out of session altogether
        self.assertFalse(cal.cash_closed(None, ist("2026-12-07 15:35")))

    def test_the_bar_reaching_the_cash_close_runs_on_to_f_and_os(self):
        nse, end = cal.NSE, lambda text: cal.show(cal.session_bar_end(cal.NSE, 1800, ist(text)))
        self.assertEqual(end("2026-12-18 14:59"), "2026-12-18 15:00")
        self.assertEqual(end("2026-12-18 15:00"), "2026-12-18 15:45")
        self.assertEqual(end("2026-12-18 15:44"), "2026-12-18 15:45")
        self.assertEqual(end("2026-12-04 15:10"), "2026-12-04 15:40")
        self.assertEqual(end("2026-07-31 15:10"), "2026-07-31 15:30")
        self.assertEqual(cal.show(cal.session_bar_end(None, 1800, ist("2026-12-18 15:30"))), "2026-12-18 16:00")

    def test_no_bar_ends_between_the_cash_close_and_f_and_os(self):
        last = lambda text: cal.show(cal.session_last_bar_end(cal.NSE, 1800, ist(text)))
        self.assertEqual(last("2026-12-18 15:35"), "2026-12-18 15:00")
        self.assertEqual(last("2026-12-18 15:46"), "2026-12-18 15:45")
        self.assertEqual(last("2026-07-31 15:35"), "2026-07-31 15:30")

    def test_bars_are_clock_aligned(self):
        t = ist("2026-12-04 09:15")
        self.assertEqual(cal.show(cal.bar_end(1800, t)), "2026-12-04 09:30")
        self.assertEqual(cal.show(cal.bar_end(1800, ist("2026-12-04 09:30"))), "2026-12-04 10:00")
        self.assertEqual(cal.show(cal.last_bar_end(1800, ist("2026-12-04 09:45"))), "2026-12-04 09:30")

    def test_days(self):
        day = cal.day_of_date("20261204")
        self.assertEqual(cal.date_of_day(day), "20261204")
        self.assertEqual(cal.weekday(day), 4)  # a Friday
        self.assertEqual(cal.day_of(ist("2026-12-04 00:00")), day)
        self.assertEqual(cal.day_of(ist("2026-12-03 23:59")), day - 1)
        self.assertEqual(cal.at(day, cal.hm(9, 15)), ist("2026-12-04 09:15"))
