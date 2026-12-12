"""Dates and times in IST: sessions, bar boundaries, monthly expiries and
rollovers. Holidays are never declared: past ones are seen in history, and the
operator is asked whether the market is open on the day of the next rollover
(ADR 0020). A rollover due on a holiday all the same happens at the next open.

A time is unix seconds. A day is a count of days since 1970-01-01 (in IST).
An expiry is a YYYYMMDD string."""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime, timedelta, timezone

DAY = 86400
IST_OFFSET = 19800  # seconds east of UTC; IST has no daylight saving
IST = timezone(timedelta(seconds=IST_OFFSET))
EPOCH = Date(1970, 1, 1)
TUESDAY = 1  # Monday is 0


def hm(hours: int, minutes: int) -> float:
    """Seconds after midnight."""
    return float(hours * 3600 + minutes * 60)


# Days -------------------------------------------------------------------------

def day_of(time: float) -> int:
    """The day holding [time] in IST."""
    return math.floor((time + IST_OFFSET) / DAY)


def at(day: int, seconds: float) -> float:
    """The time [seconds] after midnight IST on [day]."""
    return day * DAY + seconds - IST_OFFSET


def day_of_date(yyyymmdd: str) -> int:
    return (datetime.strptime(yyyymmdd, "%Y%m%d").date() - EPOCH).days


def date_of_day(day: int) -> str:
    return (EPOCH + timedelta(days=day)).strftime("%Y%m%d")


def date(time: float) -> str:
    """The YYYYMMDD date holding [time] in IST."""
    return date_of_day(day_of(time))


def show(time: float) -> str:
    """"YYYY-MM-DD HH:MM" in IST."""
    return datetime.fromtimestamp(time, IST).strftime("%Y-%m-%d %H:%M")


def weekday(day: int) -> int:
    return (day + 3) % 7  # 1970-01-01 was a Thursday


def weekdays_before(day: int, n: int) -> int:
    """The day [n] weekdays before [day]."""
    while n > 0:
        day -= 1
        if weekday(day) < 5:
            n -= 1
    return day


def trading_day(time: float, is_open: Callable[[float], bool]) -> float:
    """[time], or the same time on the latest weekday before it that [is_open]."""
    while not is_open(time):
        time = at(weekdays_before(day_of(time), 1), (time + IST_OFFSET) % DAY)
    return time


# Sessions and bars ------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Session:
    """Trading hours, as seconds after midnight IST: [opens, closes), the cash market's, and so the index's.
    F&O trades on past it, to the later close of each change in [f_and_o] from its day. An index contract
    expiring that day closes at [closes]; not modelled, since a run rolls the day before. A run's header from
    before F&O's hours were known here has no changes: 15:30 always."""
    opens: float = hm(9, 15)
    closes: float = hm(15, 30)
    f_and_o: tuple[tuple[int, float], ...] = ()  # (from day, F&O's close), oldest first

    def close(self, day: int) -> float:
        """When F&O closes on [day], in seconds after midnight IST."""
        close = self.closes
        for since, later in self.f_and_o:
            if day >= since:
                close = later
        return close


# NSE equity derivatives: to 15:40 from Mon 3 Aug 2026, to 15:45 from Mon 7 Dec 2026 (seen in the option minutes)
NSE = Session(f_and_o=((day_of_date("20260803"), hm(15, 40)), (day_of_date("20261207"), hm(15, 45))))


def in_session(session: Session | None, time: float) -> bool:
    """Whether [time] is in the session; with no session, always."""
    if session is None:
        return True
    seconds = (time + IST_OFFSET) % DAY
    return session.opens <= seconds < session.close(day_of(time))


def open_for(session: Session | None, time: float) -> float:
    """The seconds since the open of [time]'s day, below 0 before it; with no session, the day's."""
    return (time + IST_OFFSET) % DAY - (0.0 if session is None else session.opens)


def cash_closed(session: Session | None, time: float) -> bool:
    """Whether [time] is in the session but past the cash market's close, when the index no longer moves."""
    return session is not None and in_session(session, time) and (time + IST_OFFSET) % DAY >= session.closes


def closes_at(session: Session | None, time: float) -> float:
    """When the session on [time]'s day closes; with no session, never."""
    if session is None:
        return math.inf
    day = day_of(time)
    return at(day, session.close(day))


def cash_closes_at(session: Session | None, time: float) -> float:
    """When the cash market closes on [time]'s day; with no session, never."""
    return math.inf if session is None else at(day_of(time), session.closes)


def bar_end(bar_seconds: float, time: float) -> float:
    """The end of the clock-aligned bar holding [time]; a time on a boundary opens the next bar."""
    return (math.floor(time / bar_seconds) + 1) * bar_seconds


def session_bar_end(session: Session | None, bar_seconds: float, time: float) -> float:
    """The end of the bar holding [time]. When F&O trades past the cash close, the bar that reaches the cash
    close runs on to F&O's: 15:00–15:45, so a day keeps its 13 bars (ADR 0021)."""
    end, cash, close = bar_end(bar_seconds, time), cash_closes_at(session, time), closes_at(session, time)
    return close if cash < close and end >= cash else min(end, close)


def last_bar_end(bar_seconds: float, time: float) -> float:
    """The end of the last bar completed by [time]."""
    return math.floor(time / bar_seconds) * bar_seconds


def session_last_bar_end(session: Session | None, bar_seconds: float, time: float) -> float:
    """The end of the last bar completed by [time]: no bar ends between the cash close and a later F&O close,
    and the last one ends at F&O's."""
    end, cash, close = last_bar_end(bar_seconds, time), cash_closes_at(session, time), closes_at(session, time)
    if cash < close and cash <= end < close:
        end = last_bar_end(bar_seconds, cash - 1)
    return max(end, close if close <= time else -math.inf)


# Expiries and rollovers -------------------------------------------------------

def monthly(expiries: Iterable[str]) -> list[str]:
    """The monthly expiries among [expiries]: the last of each month, in order."""
    last: dict[str, str] = {}
    for expiry in sorted(set(expiries)):
        last[expiry[:6]] = expiry
    return list(last.values())


def previous_monthly(front: str, sessions: Iterable[int] = ()) -> str:
    """The monthly expiry before [front]: the last Tuesday of the month before (NIFTY monthly
    expiries are last Tuesdays from September 2025), moved back to the last of [sessions] (days)
    in the week up to it when that Tuesday was a holiday."""
    first = datetime.strptime(front, "%Y%m%d").date().replace(day=1)
    end_of_previous_month = (first - EPOCH).days - 1
    tuesday = end_of_previous_month - (weekday(end_of_previous_month) - TUESDAY) % 7
    that_week = [d for d in sessions if tuesday - 7 < d <= tuesday]
    return date_of_day(max(that_week, default=tuesday))


@dataclass(frozen=True, slots=True)
class Rolls:
    """When a position moves off an expiring month: [sessions_before] sessions before expiry, at
    [time_of_day] (seconds after midnight IST). The deadline is that time on expiry day."""
    sessions_before: int = 1
    time_of_day: float = hm(15, 20)

    def time(self, expiry: str, sessions: Sequence[int] = ()) -> float:
        """The rollover off [expiry], counted in [sessions], the days the market traded, in order; in
        weekdays when they don't reach back that far, as for an expiry still to come."""
        day = day_of_date(expiry)
        before = [d for d in sessions if d < day]
        if 0 < self.sessions_before <= len(before):
            return at(before[-self.sessions_before], self.time_of_day)
        return at(weekdays_before(day, self.sessions_before), self.time_of_day)

    def deadline(self, expiry: str) -> float:
        return at(day_of_date(expiry), self.time_of_day)


@dataclass(frozen=True, slots=True)
class Roll:
    at: float
    deadline: float  # a rollover still without quotes then halts
    expiry: str  # the expiry rolled to
    confirmed: bool = False  # the operator said the market is open on its day


def schedule(rules: Rolls, front: str, expiries: Sequence[str]) -> tuple[Roll, ...]:
    """A rollover off every monthly expiry from [front], each to the next monthly, so a run that
    lasts months keeps rolling."""
    months = [e for e in monthly([front, *expiries]) if e >= front]
    return tuple(Roll(rules.time(a), rules.deadline(a), b) for a, b in itertools.pairwise(months))
