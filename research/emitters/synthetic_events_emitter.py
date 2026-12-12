"""Emit NIFTY ATM synthetic-futures events (docs/protocol/synthetic.md) as binary.

Per one-minute row, the synthetic price is strike + call - put. With
``--ohlc extrema`` a minute's high is strike + call high - put low and its low
strike + call low - put high; with ``--ohlc close`` only the closes are used.
``--ohlc close-signal`` writes both: orders fill against the extrema path,
while the strategy is stepped with the bar built from closes.
Minutes are bucketed into clock-aligned 30-minute bars labelled by their end.

The held contract is the front month until the roll before each monthly
expiry (``--roll-sessions-before`` sessions earlier, at ``--roll-time``), and
the next month from then until that expiry. A bar containing the roll is
split into two segments around a roll record carrying both pairs' legs.

Usage:
    python synthetic_events_emitter.py [--ohlc extrema] | <strategy> backtest --instrument synthetic
"""

import argparse
import calendar
import struct
import sys
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import polars as pl

from market import calendar as cal
from workspace import MARKET

DATA = MARKET / "nse" / "nifty-atm-options" / "1m" / "candles.parquet"
IST = timezone(timedelta(hours=5, minutes=30))
WEEK = timedelta(days=7)
QUOTE_LOOKBACK_MINUTES = 30  # how far back a roll looks for the last option quote

SEGMENT = struct.Struct("<BQddddddd")
SPLIT = struct.Struct("<BQddddddddddd")
ROLL = struct.Struct("<BQdddddd")
CLOSE = struct.Struct("<BQ")

# monthly expiry weekday (Mon=0) by effective date: Thursday, then Tuesday
EXPIRY_RULES = ((date(2000, 1, 1), 3), (date(2025, 9, 1), 1))


def load_minutes(data, month):
    """dt (IST wall clock) -> (call o/h/l/c, put o/h/l/c, strike) for the
    month's same-strike pairs, and dt -> the index spot the call row carries."""
    legs = defaultdict(dict)
    spots = {}
    columns = ("time", "right", "strike", "spot", "open", "high", "low", "close")
    for t, right, strike, spot, *ohlc in data.filter(pl.col("month") == month).select(columns).iter_rows():
        dt = datetime.fromtimestamp(t, IST).replace(tzinfo=None)
        legs[dt][right] = (tuple(ohlc), strike)
        if right == "call":
            spots[dt] = spot
    minutes = {}
    for dt, pair in legs.items():
        if "call" in pair and "put" in pair and pair["call"][1] == pair["put"][1]:
            minutes[dt] = (pair["call"][0], pair["put"][0], pair["call"][1])
    return minutes, spots


def drop_mismatched(minutes, spots, reference, tolerance=0.02):
    """Minutes whose index spot is off the reference spot at the same minute
    by more than `tolerance` belong to another underlying (the next-month file
    has BANKNIFTY-sized rows); drop them. Returns the kept minutes and the
    number dropped."""
    bad = {
        dt for dt, spot in spots.items()
        if dt in reference and abs(spot - reference[dt]) > tolerance * reference[dt]
    }
    kept = {dt: minute for dt, minute in minutes.items() if dt not in bad}
    return kept, len(minutes) - len(kept)


def nominal_expiry(year, month):
    weekday = [w for effective, w in EXPIRY_RULES if date(year, month, 1) >= effective][-1]
    last = date(year, month, calendar.monthrange(year, month)[1])
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def expiry_calendar(sessions):
    """Monthly expiries, moved to the previous session when the nominal day
    was a closure (known only once later sessions exist)."""
    present = set(sessions)
    first, last = sessions[0], sessions[-1]
    expiries = []
    year, month = first.year, first.month
    while date(year, month, 1) <= last:
        nominal = nominal_expiry(year, month)
        expiry = nominal
        if nominal not in present and any(nominal < d <= nominal + WEEK for d in present):
            earliest = max(date(year, month, 1), nominal - WEEK)
            earlier = [d for d in sessions if earliest <= d < nominal]
            if earlier:
                expiry = earlier[-1]
        expiries.append(expiry)
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return expiries


def roll_times(sessions, expiries, sessions_before, at):
    """(roll datetime, expiry) for every expiry inside the data"""
    index = {d: i for i, d in enumerate(sessions)}
    return [
        (datetime.combine(sessions[index[e] - sessions_before], at), e)
        for e in expiries
        if e in index and index[e] >= sessions_before
    ]


def synthetic_minute(minute, extrema):
    (co, ch, cl, cc), (po, ph, pl, pc), k = minute
    if extrema:
        return k + co - po, k + ch - pl, k + cl - ph, k + cc - pc
    close = k + cc - pc
    return close, close, close, close


def close_of(day):
    """F&O's close on [day]: 15:30, then 15:40 from 3 Aug 2026 and 15:45 from 7 Dec 2026 (market.calendar)."""
    seconds = cal.NSE.close(cal.day_of_date(f"{day:%Y%m%d}"))
    return datetime.combine(day, time(int(seconds // 3600), int(seconds % 3600 // 60)))


def bar_end(dt, session_end, bars):
    start = dt.replace(minute=(dt.minute // 30) * 30, second=0, microsecond=0)
    close = close_of(dt.date())
    # a session's final minute on a boundary joins the bar it closes
    if dt == session_end and dt == start and (dt == close or start in bars):
        return start
    end = start + timedelta(minutes=30)
    # the bar that reaches the cash close runs on to a later F&O close (cal.session_bar_end)
    cash = datetime.combine(dt.date(), time(15, 30))
    return close if cash <= end and cash < close and dt <= close else end


def build_bars(front, nxt, rolls):
    """bar end -> list of (dt, minute, is_next) in time order."""
    # each day from a roll to its expiry -> that roll's time
    next_from = {}
    for roll, expiry in rolls:
        day = roll.date()
        while day <= expiry:
            next_from[day] = roll
            day += timedelta(days=1)

    def held_next(dt):
        roll = next_from.get(dt.date())
        return roll is not None and roll < dt

    stream = []
    for dt in sorted(front):
        use_next = held_next(dt)
        minute = (nxt if use_next else front).get(dt)
        if minute is not None:
            stream.append((dt, minute, use_next))

    sessions, session = [], []
    for item in stream:
        if session and (item[0].date() != session[-1][0].date()
                        or item[0] - session[-1][0] > timedelta(minutes=1)):
            sessions.append(session)
            session = []
        session.append(item)
    if session:
        sessions.append(session)

    bars = defaultdict(list)
    for session in sessions:
        close = close_of(session[0][0].date())
        if session[0][0] <= close:
            session = [item for item in session if item[0] <= close]
        if not session:
            continue
        end = session[-1][0]
        for item in session:
            bars[bar_end(item[0], end, bars)].append(item)
    return bars


def legs_at(minutes, dt):
    """call close, put close, strike of the latest same-day minute at or before dt"""
    for back in range(QUOTE_LOOKBACK_MINUTES):
        minute = minutes.get(dt - timedelta(minutes=back))
        if minute is not None:
            return minute[0][3], minute[1][3], minute[2]
    raise SystemExit(f"no option quote within {QUOTE_LOOKBACK_MINUTES} minutes before {dt}")


def unix(dt):
    return int(dt.replace(tzinfo=IST).timestamp())


def segment_ohlc(segment, extrema):
    prices = [synthetic_minute(m, extrema) for _, m, _ in segment]
    return prices[0][0], max(p[1] for p in prices), min(p[2] for p in prices), prices[-1][3]


def emit(out, bars, front, nxt, rolls, ohlc):
    roll_at = {roll: expiry for roll, expiry in rolls}
    for end in sorted(bars):
        items = bars[end]
        segments = [[items[0]]]
        for item in items[1:]:
            if item[2] != segments[-1][-1][2]:
                segments.append([])
            segments[-1].append(item)
        for i, segment in enumerate(segments):
            if i > 0:
                roll = max(r for r in roll_at if r < segment[0][0])
                exit_legs = legs_at(front, roll)
                entry_legs = legs_at(nxt, roll + timedelta(minutes=1))
                out.write(ROLL.pack(2, unix(roll), *exit_legs, *entry_legs))
            calls, puts, strike = segment[-1][1]
            legs = (calls[3], puts[3], strike)
            if ohlc == "close-signal":
                path, signal = segment_ohlc(segment, True), segment_ohlc(segment, False)
                out.write(SPLIT.pack(4, unix(end), *path, *signal, *legs))
            else:
                out.write(SEGMENT.pack(1, unix(end), *segment_ohlc(segment, ohlc == "extrema"), *legs))
        out.write(CLOSE.pack(3, unix(end)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ohlc", choices=("close", "extrema", "close-signal"), default="extrema")
    parser.add_argument("--roll-sessions-before", type=int, default=1)
    parser.add_argument("--roll-time", default="15:20", help="HH:MM IST")
    parser.add_argument("--data", type=Path, default=DATA, help="the ATM options dataset (month 1 front, 2 next)")
    args = parser.parse_args()
    if sys.stdout.isatty():
        sys.exit("refusing to write binary events to a terminal")

    data = pl.read_parquet(args.data)
    (front, front_spots), (nxt, nxt_spots) = load_minutes(data, 1), load_minutes(data, 2)
    nxt, dropped = drop_mismatched(nxt, nxt_spots, front_spots)
    if dropped:
        print(f"dropped {dropped} next-month minutes whose spot is >2% off the front month's", file=sys.stderr)
    last = min(max(front), max(nxt))
    front = {dt: m for dt, m in front.items() if dt <= last}
    sessions = sorted({dt.date() for dt in front})
    rolls = roll_times(
        sessions, expiry_calendar(sessions), args.roll_sessions_before,
        datetime.strptime(args.roll_time, "%H:%M").time(),
    )
    bars = build_bars(front, nxt, rolls)
    out = sys.stdout.buffer
    try:
        emit(out, bars, front, nxt, rolls, args.ohlc)
        out.flush()
    except BrokenPipeError:
        pass


if __name__ == "__main__":
    main()
