"""Signal bars, and building them from ticks.

A tick in session extends the open bar, which ends at the clock-aligned
boundary after its first tick. Ticks stamped at or after that end are held
back until the bar closes, at its end plus a grace period, and then go into
the next bar. A rollover shifts the open bar and the held-back ticks by its
gap. A value: every operation gives new bars. Knows nothing of options."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from market.calendar import Session, bar_end, in_session


@dataclass(frozen=True, slots=True)
class Bar:
    timestamp: int  # its end, unix seconds
    open: float
    high: float
    low: float
    close: float

    @staticmethod
    def point(timestamp: int, price: float) -> Bar:
        return Bar(timestamp, price, price, price, price)

    def extend(self, price: float) -> Bar:
        return replace(self, high=max(self.high, price), low=min(self.low, price), close=price)

    def shift(self, gap: float) -> Bar:
        """The same bar seen from another contract."""
        return Bar(self.timestamp, self.open + gap, self.high + gap, self.low + gap, self.close + gap)


@dataclass(frozen=True, slots=True)
class Tick[C]:
    time: float
    price: float
    contract: C  # where the price came from, e.g. the ATM pair; carried, never read here

    def shift(self, gap: float) -> Tick[C]:
        return replace(self, price=self.price + gap)


@dataclass(frozen=True, slots=True)
class BarRules:
    seconds: float = 1800.0
    session: Session | None = field(default_factory=Session)  # None: always open
    grace: float = 2.0  # seconds past a bar's end before it closes


@dataclass(frozen=True, slots=True)
class Bars[C]:
    rules: BarRules
    open: Bar | None = None
    ends: float = -math.inf  # the end of the open bar, or of the last one closed or stepped
    last: Tick[C] | None = None  # the open bar's latest tick
    held: tuple[Tick[C], ...] = ()  # stamped at or after the open bar's end, oldest first

    def on_tick(self, tick: Tick[C]) -> tuple[Bars[C], bool]:
        """The bars after [tick], and whether it went into the open bar (and so may trigger)."""
        if not in_session(self.rules.session, tick.time):
            return self, False  # pre-open and post-close quotes
        if self.open is not None and tick.time >= self.ends:
            return replace(self, held=(*self.held, tick)), False
        if self.open is None and tick.time < self.ends:
            return self, False  # too late for a bar already stepped
        if self.open is None:
            ends = bar_end(self.rules.seconds, tick.time)
            bar = Bar.point(int(ends), tick.price)
        else:
            ends, bar = self.ends, self.open.extend(tick.price)
        return replace(self, open=bar, ends=ends, last=tick), True

    def due(self, now: float) -> bool:
        """Whether the open bar should close."""
        return self.open is not None and now >= self.ends + self.rules.grace

    def close(self) -> tuple[Bars[C], Bar, tuple[Tick[C], ...]]:
        """Close the open bar: the bars after, the closed bar, and the held-back ticks, which the
        caller feeds back through [on_tick] in order."""
        assert self.open is not None
        return replace(self, open=None, last=None, held=()), self.open, self.held

    def seeded(self, bar: Bar) -> Bars[C]:
        """[bar], built from history, is the open bar so far; ticks already in the open bar extend it."""
        o = self.open
        if o is None:
            return replace(self, open=bar, ends=bar.timestamp)
        if o.timestamp != bar.timestamp:
            return self
        return replace(self, open=Bar(bar.timestamp, bar.open, max(bar.high, o.high), min(bar.low, o.low), o.close))

    def stepped(self, bar: Bar) -> Bars[C]:
        """A bar from history was stepped: no tick before its end opens a bar."""
        return replace(self, ends=max(self.ends, bar.timestamp))

    def shift(self, gap: float) -> Bars[C]:
        """A rollover: everything in the expiring contract's terms moves into the next one's."""
        return replace(
            self,
            open=self.open.shift(gap) if self.open else None,
            last=self.last.shift(gap) if self.last else None,
            held=tuple(t.shift(gap) for t in self.held),
        )
