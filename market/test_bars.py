"""Signal bars from ticks: extending, grace, held-back ticks, contract switches and roll shifts."""

import unittest

from market import calendar as cal
from market.bars import Bar, BarRules, Bars, Tick

T0 = 1_800_000_000  # a bar boundary
ALWAYS = BarRules(seconds=1800, session=None, grace=2)


def feed(bars, *ticks):
    offered = []
    for t in ticks:
        bars, ok = bars.on_tick(t)
        offered.append(ok)
    return bars, offered


class BarsTest(unittest.TestCase):
    def test_ticks_extend_the_open_bar(self):
        bars, offered = feed(Bars(ALWAYS), Tick(T0 + 1, 100.0, "a"), Tick(T0 + 2, 105.0, "a"),
                             Tick(T0 + 3, 98.0, "a"), Tick(T0 + 4, 101.0, "a"))
        self.assertEqual(offered, [True] * 4)
        self.assertEqual(bars.open, Bar(T0 + 1800, 100.0, 105.0, 98.0, 101.0))
        self.assertEqual(bars.last, Tick(T0 + 4, 101.0, "a"))

    def test_a_bar_from_history_is_the_open_bar_so_far(self):
        bars = Bars(ALWAYS).seeded(Bar(T0 + 1800, 100.0, 110.0, 95.0, 105.0))
        self.assertEqual(bars.ends, T0 + 1800)
        bars, _ = feed(bars, Tick(T0 + 900, 112.0, "a"))
        self.assertEqual(bars.open, Bar(T0 + 1800, 100.0, 112.0, 95.0, 112.0))

    def test_ticks_already_in_the_open_bar_extend_the_bar_from_history(self):
        bars, _ = feed(Bars(ALWAYS), Tick(T0 + 600, 90.0, "a"), Tick(T0 + 601, 104.0, "a"))
        seeded = bars.seeded(Bar(T0 + 1800, 100.0, 110.0, 95.0, 101.0))
        self.assertEqual(seeded.open, Bar(T0 + 1800, 100.0, 110.0, 90.0, 104.0))
        self.assertEqual(seeded.last, Tick(T0 + 601, 104.0, "a"))
        self.assertIs(bars.seeded(Bar(T0, 1.0, 1.0, 1.0, 1.0)), bars)  # an earlier bar: the ticks' bar stays

    def test_a_tick_on_a_boundary_opens_the_next_bar(self):
        bars, _ = feed(Bars(ALWAYS), Tick(T0, 100.0, "a"))
        self.assertEqual(bars.ends, T0 + 1800)

    def test_closes_after_the_grace_period(self):
        bars, _ = feed(Bars(ALWAYS), Tick(T0 + 1, 100.0, "a"))
        self.assertFalse(bars.due(T0 + 1801))
        self.assertTrue(bars.due(T0 + 1802))
        bars, bar, replay = bars.close()
        self.assertEqual(bar, Bar.point(T0 + 1800, 100.0))
        self.assertEqual((bars.open, bars.last, replay), (None, None, ()))
        self.assertFalse(bars.due(T0 + 9999))

    def test_ticks_past_the_end_wait_for_the_close(self):
        late = Tick(T0 + 1800.5, 110.0, "b")
        bars, offered = feed(Bars(ALWAYS), Tick(T0 + 1, 100.0, "a"), late)
        self.assertEqual(offered, [True, False])
        self.assertEqual(bars.open.close, 100.0)
        bars, bar, replay = bars.close()
        self.assertEqual(replay, (late,))
        bars, offered = feed(bars, *replay)
        self.assertEqual(offered, [True])
        self.assertEqual(bars.open, Bar.point(T0 + 3600, 110.0))

    def test_a_tick_too_late_for_a_stepped_bar_is_dropped(self):
        bars = Bars(ALWAYS).stepped(Bar.point(T0 + 1800, 100.0))
        bars, offered = feed(bars, Tick(T0 + 1000, 99.0, "a"), Tick(T0 + 1800, 101.0, "a"))
        self.assertEqual(offered, [False, True])
        self.assertEqual(bars.open, Bar.point(T0 + 3600, 101.0))

    def test_the_contract_switches_mid_bar(self):
        bars, _ = feed(Bars(ALWAYS), Tick(T0 + 1, 100.0, "25000"), Tick(T0 + 2, 160.0, "25100"))
        self.assertEqual(bars.open, Bar(T0 + 1800, 100.0, 160.0, 100.0, 160.0))
        self.assertEqual(bars.last.contract, "25100")

    def test_a_roll_shifts_the_open_bar_and_held_ticks(self):
        bars, _ = feed(Bars(ALWAYS), Tick(T0 + 1, 100.0, "a"), Tick(T0 + 1801, 90.0, "a"))
        bars = bars.shift(120.0)
        self.assertEqual(bars.open, Bar.point(T0 + 1800, 220.0))
        self.assertEqual(bars.last, Tick(T0 + 1, 220.0, None))  # the contract they came from is no longer traded
        self.assertEqual(bars.held, (Tick(T0 + 1801, 210.0, None),))

    def test_out_of_session_ticks_build_nothing(self):
        late = 1_800_009_000  # 16:00 IST
        bars, offered = feed(Bars(BarRules()), Tick(late, 100.0, "a"))
        self.assertEqual((offered, bars.open), ([False], None))

    def test_the_1500_bar_runs_on_to_the_f_and_o_close(self):
        day = cal.day_of_date("20261218")
        bars, offered = feed(Bars(BarRules()), Tick(cal.at(day, cal.hm(15, 29)), 100.0, "a"),
                             Tick(cal.at(day, cal.hm(15, 30)), 101.0, "a"), Tick(cal.at(day, cal.hm(15, 44)), 99.0, "a"),
                             Tick(cal.at(day, cal.hm(15, 45)), 98.0, "a"))
        self.assertEqual(offered, [True, True, True, False])  # 15:45 is past the close
        self.assertEqual(bars.open, Bar(int(cal.at(day, cal.hm(15, 45))), 100.0, 101.0, 99.0, 99.0))

    def test_the_last_bar_ends_at_each_days_close(self):
        for date, close in (("20260731", None), ("20261204", "15:40"), ("20261207", "15:45")):  # 15:30 ticks
            day = cal.day_of_date(date)
            bars, _ = feed(Bars(BarRules()), Tick(cal.at(day, cal.hm(15, 30)), 100.0, "a"))
            self.assertEqual(None if bars.open is None else cal.show(bars.ends)[-5:], close, date)
