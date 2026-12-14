import importlib.util
import io
import struct
import unittest
from datetime import date, datetime, time, timedelta
from pathlib import Path

import polars as pl

from market import calendar as cal

PATH = Path(__file__).resolve().parents[2] / "research" / "emitters" / "synthetic_events_emitter.py"
SPEC = importlib.util.spec_from_file_location("synthetic_events_emitter", PATH)
emitter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(emitter)


def minute(call, put, strike):
    """a flat minute: o = h = l = c for both legs"""
    return (call,) * 4, (put,) * 4, strike


def decode(payload):
    records, i = [], 0
    while i < len(payload):
        tag = payload[i]
        if tag == 1:
            records.append(("segment",) + struct.unpack_from("<Qddddddd", payload, i + 1))
            i += 65
        elif tag == 2:
            records.append(("roll",) + struct.unpack_from("<Qdddddd", payload, i + 1))
            i += 57
        else:
            records.append(("close",) + struct.unpack_from("<Q", payload, i + 1))
            i += 9
    return records


class ExpiryTests(unittest.TestCase):
    def test_weekday_rule_changes_from_thursday_to_tuesday(self):
        self.assertEqual(emitter.nominal_expiry(2025, 8), date(2025, 8, 28))
        self.assertEqual(emitter.nominal_expiry(2026, 8), date(2026, 8, 25))

    def test_closed_expiry_moves_to_the_previous_session(self):
        sessions = [date(2026, 8, 24), date(2026, 8, 26)]
        self.assertEqual(emitter.expiry_calendar(sessions), [date(2026, 8, 24)])

    def test_rolls_happen_sessions_before_expiry(self):
        sessions = [date(2026, 8, 21), date(2026, 8, 24), date(2026, 8, 25)]
        expiry = date(2026, 8, 25)
        at = time(15, 20)
        self.assertEqual(
            emitter.roll_times(sessions, [expiry], 0, at),
            [(datetime(2026, 8, 25, 15, 20), expiry)],
        )
        self.assertEqual(
            emitter.roll_times(sessions, [expiry], 1, at),
            [(datetime(2026, 8, 24, 15, 20), expiry)],
        )
        # an expiry outside the data never rolls
        self.assertEqual(emitter.roll_times(sessions, [date(2026, 9, 29)], 0, at), [])


class EventTests(unittest.TestCase):
    def test_roll_splits_the_bar_into_front_and_next_segments(self):
        day = datetime(2026, 8, 25)
        front, nxt = {}, {}
        for m in range(31):  # 15:00 .. 15:30
            dt = day.replace(hour=15) + timedelta(minutes=m)
            front[dt] = minute(100.0 + m, 50.0, 24000.0)
            nxt[dt] = minute(300.0 + m, 50.0, 24000.0)
        rolls = [(day.replace(hour=15, minute=20), day.date())]
        out = io.BytesIO()
        emitter.emit(out, emitter.build_bars(front, nxt, rolls), front, nxt, rolls, ohlc="close")
        records = decode(out.getvalue())
        self.assertEqual([r[0] for r in records], ["segment", "roll", "segment", "close"])
        end = emitter.unix(day.replace(hour=15, minute=40))  # F&O's close that day
        first, roll, second, close = records
        # front 15:00..15:20: synthetic = 24000 + call - 50
        self.assertEqual(first[1:6], (end, 24050.0, 24070.0, 24050.0, 24070.0))
        self.assertEqual(first[6:], (120.0, 50.0, 24000.0))
        self.assertEqual(
            roll[1:], (emitter.unix(rolls[0][0]), 120.0, 50.0, 24000.0, 321.0, 50.0, 24000.0)
        )
        # next month from 15:21, the 15:30 minute joining the closing bar
        self.assertEqual(second[2:6], (24271.0, 24280.0, 24271.0, 24280.0))
        self.assertEqual(close[1], end)

    def test_the_1500_bar_runs_on_to_f_and_os_close(self):
        for day, last, ends in ((datetime(2025, 7, 1), 30, [15, 30]),  # the 15:30 minute joins the 15:30 bar
                                (datetime(2026, 9, 1), 39, [15, 40]),
                                (datetime(2026, 12, 8), 44, [15, 45])):
            front = {day.replace(hour=15) + timedelta(minutes=m): minute(100.0, 50.0, 24000.0)
                     for m in range(last + 1)}
            bars = emitter.build_bars(front, {}, [])
            got = [x for end in sorted(bars) for x in (end.hour, end.minute)]
            self.assertEqual(got, ends, day)

    def test_extrema_minute_uses_opposite_leg_extremes(self):
        m = ((10.0, 15.0, 8.0, 12.0), (20.0, 26.0, 18.0, 22.0), 100.0)
        # high = 100 + call high - put low; low = 100 + call low - put high
        self.assertEqual(emitter.synthetic_minute(m, True), (90.0, 97.0, 82.0, 90.0))
        self.assertEqual(emitter.synthetic_minute(m, False), (90.0, 90.0, 90.0, 90.0))


class MismatchedRowTests(unittest.TestCase):
    def test_minutes_from_another_underlying_are_dropped(self):
        at, later = datetime(2025, 3, 25, 15, 19), datetime(2025, 3, 25, 15, 20)
        minutes = {at: minute(477.0, 289.0, 51600.0), later: minute(470.0, 300.0, 23700.0)}
        spots = {at: 51633.65, later: 23690.0}
        reference = {at: 23680.0, later: 23689.0}
        kept, dropped = emitter.drop_mismatched(minutes, spots, reference)
        self.assertEqual((list(kept), dropped), ([later], 1))

    def test_minutes_without_a_reference_are_kept(self):
        at = datetime(2025, 3, 27, 15, 25)
        kept, dropped = emitter.drop_mismatched({at: minute(1, 1, 23700.0)}, {at: 23700.0}, {})
        self.assertEqual((list(kept), dropped), ([at], 0))


@unittest.skipUnless(emitter.DATA.exists(), "needs the NIFTY options data, which is local only")
class LiveRollsTest(unittest.TestCase):
    def test_live_rolls_when_the_backtest_does(self):
        """On every past expiry: as the warmup counts it, and as the operator's answers place it."""
        times = pl.scan_parquet(emitter.DATA).filter(pl.col("month") == 1).select(pl.col("time").unique()).collect()
        days = sorted({cal.day_of(t) for t in times["time"]})
        sessions = [date.fromisoformat(f"{cal.date_of_day(day)}") for day in days]
        rolls = emitter.roll_times(sessions, emitter.expiry_calendar(sessions), 1, time(15, 20))
        self.assertGreater(len(rolls), 50)
        for roll, expiry in rolls:
            name, want = f"{expiry:%Y%m%d}", f"{roll:%Y-%m-%d %H:%M}"
            self.assertEqual(cal.show(cal.Rolls().time(name, days)), want)
            answered = cal.trading_day(cal.Rolls().time(name), lambda at: cal.day_of(at) in set(days))
            self.assertEqual(cal.show(answered), want)


if __name__ == "__main__":
    unittest.main()
