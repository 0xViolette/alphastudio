"""Warmup bars from Nubra's 1-minute history: the last few sessions of signal
bars, so a strategy's indicators have values when live trading starts.

Each minute's synthetic price is K + call close - put close at the ATM strike
(the index close rounded to the nearest 100, a half up) of the contract held
then: the previous monthly contract until 15:20 on its expiry day, the front
one after. Minutes before that roll are back-adjusted by the roll gap, the
front minus the previous synthetic at 15:20, so every bar is in the front
contract's terms, as the live engine's series is. Bars are 30-minute,
clock-aligned and labelled by their end, like the live bars.
"""

from __future__ import annotations

import calendar
import json
import sys
from datetime import date, datetime, timedelta, timezone

from adapters.nubra.adapter import PAISE, atm, bound, seconds

IST = timezone(timedelta(hours=5, minutes=30))
BAR = 1800
ROLL_TIME = (15, 20)
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")


def symbol(expiry, strike, right):
    """NSE monthly option symbol, e.g. NIFTY26DEC25400CE."""
    d = datetime.strptime(expiry, "%Y%m%d")
    return f"NIFTY{d.year % 100:02d}{MONTHS[d.month - 1]}{int(strike)}{right}"


def previous_monthly(front, sessions=None):
    """The monthly expiry before [front]: the last Tuesday of the month
    before (NIFTY monthly expiries are last Tuesdays from September 2025),
    moved back to the last session on or before it when that Tuesday was a
    holiday. [sessions] are the trading dates known from history."""
    d = datetime.strptime(front, "%Y%m%d").date().replace(day=1) - timedelta(days=1)
    last = d.replace(day=calendar.monthrange(d.year, d.month)[1])
    nominal = last - timedelta(days=(last.weekday() - 1) % 7)
    if sessions:
        earlier = [d for d in sessions if nominal - timedelta(days=7) < d <= nominal]
        if earlier:
            nominal = max(earlier)
    return nominal.strftime("%Y%m%d")


def roll_time(expiry):
    d = datetime.strptime(expiry, "%Y%m%d")
    return datetime(d.year, d.month, d.day, *ROLL_TIME, tzinfo=IST).timestamp()


def close_at(series, minute):
    """The latest close at or before [minute], within the same day."""
    for back in range(0, 30 * 60, 60):
        value = series.get(minute - back)
        if value is not None:
            return value
    return None


def build_bars(index, legs, front, previous):
    """Bars from minute closes.

    index: {minute: index close}; legs: {(expiry, strike, right): {minute: close}};
    minutes are unix seconds at the start of each minute. Returns the bars
    oldest first as dicts with t (end), o, h, l, c, and the minutes skipped
    for missing leg data."""
    roll = roll_time(previous)
    gap = None
    if min(index) < roll <= max(index):
        k = atm(close_at(index, roll))
        old = [close_at(legs.get((previous, k, r), {}), roll) for r in ("CE", "PE")]
        new = [close_at(legs.get((front, k, r), {}), roll) for r in ("CE", "PE")]
        if None in old or None in new:
            raise SystemExit(f"warmup: no option closes at the {previous} roll for strike {k}")
        gap = (new[0] - new[1]) - (old[0] - old[1])

    bars, skipped = {}, 0
    for minute in sorted(index):
        expiry = previous if minute < roll else front
        k = atm(index[minute])
        call = close_at(legs.get((expiry, k, "CE"), {}), minute)
        put = close_at(legs.get((expiry, k, "PE"), {}), minute)
        if call is None or put is None:
            skipped += 1
            continue
        price = k + call - put + (gap if expiry == previous and gap is not None else 0.0)
        end = (minute // BAR + 1) * BAR
        bar = bars.get(end)
        if bar is None:
            bars[end] = {"t": end, "o": price, "h": price, "l": price, "c": price}
        else:
            bar["h"] = max(bar["h"], price)
            bar["l"] = min(bar["l"], price)
            bar["c"] = price
    return [bars[t] for t in sorted(bars)], skipped


def _series(points):
    return {int(seconds(p.timestamp)) // 60 * 60: p.value / PAISE for p in points or []}


def _fetch(market_data, kind, values, start, end):
    response = market_data.historical_data({
        "exchange": "NSE", "type": kind, "values": values, "fields": ["close"],
        "startDate": start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "endDate": end.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "interval": "1m", "intraDay": False, "realTime": False,
    })
    out = {}
    for group in response.result or []:
        for item in group.values or []:
            for name, chart in item.items():
                out[name] = _series(chart.close)
    return out


def fetch_bars(client, front, sessions, now=None):
    """Warmup bars for the last [sessions] sessions up to [now]: every bar
    completed by then, today's included, so a run started mid-session has no
    gap before its first live bar."""
    from nubra_python_sdk.marketdata.market_data import MarketData

    market_data = bound(MarketData, type(client))(client)
    now = now or datetime.now(IST)
    end = datetime.fromtimestamp(int(now.timestamp()) // BAR * BAR, IST)  # the last bar boundary
    start = datetime.combine(end.date() - timedelta(days=sessions * 2 + 7), datetime.min.time(), IST)
    index = _fetch(market_data, "INDEX", ["NIFTY"], start, end).get("NIFTY", {})
    index = {m: v for m, v in index.items()
             if m < end.timestamp() and 9 * 60 + 15 <= _ist_minute_of_day(m) < 15 * 60 + 30}
    if not index:
        raise SystemExit("warmup: no index history")
    all_days = sorted({datetime.fromtimestamp(m, IST).date() for m in index})
    days = all_days[-sessions:]
    if len(days) < sessions:
        raise SystemExit(f"warmup: only {len(days)} sessions of index history")
    index = {m: v for m, v in index.items() if datetime.fromtimestamp(m, IST).date() in days}

    previous = previous_monthly(front, all_days)
    roll = roll_time(previous)
    wanted = set()
    for minute, value in index.items():
        k = atm(value)
        expiries = [previous if minute < roll else front]
        if abs(minute - roll) < 3600:
            expiries = [previous, front]
        for expiry in expiries:
            for right in ("CE", "PE"):
                wanted.add((expiry, k, right))
    names = {symbol(*key): key for key in wanted}
    legs = {}
    batch = sorted(names)
    for i in range(0, len(batch), 10):
        for name, series in _fetch(market_data, "OPT", batch[i:i + 10], start, end).items():
            legs[names[name]] = series
    missing = sorted(set(names) - {symbol(*k) for k in legs})
    if missing:
        print(f"warmup: no history for {len(missing)} legs, e.g. {missing[:3]}", file=sys.stderr)
    bars, skipped = build_bars(index, legs, front, previous)
    print(f"warmup: {len(bars)} bars over {len(days)} sessions ({days[0]} to {days[-1]}), "
          f"{skipped} minutes without both legs", file=sys.stderr)
    return bars


def _ist_minute_of_day(minute):
    t = datetime.fromtimestamp(minute, IST)
    return t.hour * 60 + t.minute


def write(bars, path):
    with open(path, "w") as f:
        for bar in bars:
            f.write(json.dumps({"bar": bar}) + "\n")
