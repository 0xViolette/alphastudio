"""Sessions, bars, expiries and rollovers in IST (ported from rheo-live's test_safety)."""

import unittest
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
