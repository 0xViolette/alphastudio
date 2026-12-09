"""Dates and times in IST: sessions, bar boundaries, monthly expiries and
rollovers. Holidays are never declared: they are seen in history, and a
rollover due on one happens at the next open.

A time is unix seconds. A day is a count of days since 1970-01-01 (in IST).
An expiry is a YYYYMMDD string."""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable, Sequence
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


# Sessions and bars ------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Session:
    """Trading hours, as seconds after midnight IST: [opens, closes)."""
    opens: float = hm(9, 15)
    closes: float = hm(15, 30)


def in_session(session: Session | None, time: float) -> bool:
    """Whether [time] is in the session; with no session, always."""
    if session is None:
        return True
    seconds = (time + IST_OFFSET) % DAY
    return session.opens <= seconds < session.closes


def closes_at(session: Session | None, time: float) -> float:
    """When the session on [time]'s day closes; with no session, never."""
    return math.inf if session is None else at(day_of(time), session.closes)


def bar_end(bar_seconds: float, time: float) -> float:
    """The end of the clock-aligned bar holding [time]; a time on a boundary opens the next bar."""
    return (math.floor(time / bar_seconds) + 1) * bar_seconds


def last_bar_end(bar_seconds: float, time: float) -> float:
    """The end of the last bar completed by [time]."""
    return math.floor(time / bar_seconds) * bar_seconds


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
    """When a position moves off an expiring month: [sessions_before] weekdays before expiry, at
    [time_of_day] (seconds after midnight IST). The deadline is that time on expiry day."""
    sessions_before: int = 1
    time_of_day: float = hm(15, 20)

    def time(self, expiry: str) -> float:
        return at(weekdays_before(day_of_date(expiry), self.sessions_before), self.time_of_day)

    def deadline(self, expiry: str) -> float:
        return at(day_of_date(expiry), self.time_of_day)


@dataclass(frozen=True, slots=True)
class Roll:
    at: float
    deadline: float  # a rollover still without quotes then halts
    expiry: str  # the expiry rolled to


def schedule(rules: Rolls, front: str, expiries: Sequence[str]) -> tuple[Roll, ...]:
    """A rollover off every monthly expiry from [front], each to the next monthly, so a run that
    lasts months keeps rolling."""
    months = [e for e in monthly([front, *expiries]) if e >= front]
    return tuple(Roll(rules.time(a), rules.deadline(a), b) for a, b in itertools.pairwise(months))
