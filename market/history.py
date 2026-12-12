"""Warmup and backfill bars of the synthetic series, from minute candles.

Each minute is priced at the ATM strike of the index close, in the contract
held then, by the backtest's rule (`--ohlc extrema` in
research/emitters/synthetic_events_emitter.py): its open is K + call open −
put open, its high K + call high − put low, its low K + call low − put high
and its close K + call close − put close. On 7 Dec these bars' highs and lows
came within about a point of the live bars built from every tick, where
closes alone made bars 13% narrower than live ones. A leg with no candle in a
minute is flat at its latest close. Minutes before the rollover into the
front month are back-adjusted by its roll gap, so every bar is in the front
month's terms: by the gap the run rolled at, if it did (`LastRoll`), else by
the one between the two months' closes. One rollover can be adjusted, so a
window that spans two starts after the earlier one.

Catching up is two requests: the index's minute closes over the window, then
exactly the option legs its minutes need. The window runs to the last whole
minute, so the bar still open then comes back too, as far as it got: the
live bar carries on from it. Index minutes no option close could price fail
it."""

from __future__ import annotations

import bisect
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from market.bars import Bar, BarRules
from market.calendar import Rolls, at, cash_closed, day_of, in_session, last_bar_end, previous_monthly, session_bar_end
from market.instrument import Instrument, Pair, atm

type Closes = Sequence[tuple[float, float]]  # (minute start, close)
type Candle = tuple[float, float, float, float]  # open, high, low, close
type Candles = Sequence[tuple[float, float, float, float, float]]  # (minute start, open, high, low, close)


@dataclass(frozen=True, slots=True)
class HistoryRequest:
    """Minutes over [since, until): candles of [instruments], or the index's closes when None."""
    id: str
    since: float
    until: float
    instruments: tuple[Instrument, ...] | None


@dataclass(frozen=True, slots=True)
class HistoryReply:
    id: str
    index: Closes = ()
    legs: Mapping[Instrument, Candles] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Next:
    catch_up: CatchUp
    request: HistoryRequest


@dataclass(frozen=True, slots=True)
class Done:
    bars: tuple[Bar, ...]  # the completed ones
    open: Bar | None = None  # the bar still open at the end of the window, so far


@dataclass(frozen=True, slots=True)
class Failed:
    reason: str


type Progress = Next | Done | Failed


@dataclass(frozen=True, slots=True)
class LastRoll:
    """The rollover into the front month, as a run made it."""
    previous: str  # the expiry rolled from
    at: float  # when the series switched
    gap: float


@dataclass(frozen=True, slots=True)
class Plan:
    index: dict[float, float]  # minute → index close, in order
    previous: str  # the expiry rolled from
    roll: float  # the minute of that rollover


def close_at(series: Mapping[float, float], minute: float) -> float | None:
    """The latest close at or before [minute], within half an hour."""
    for n in range(30):
        if (v := series.get(minute - n * 60)) is not None:
            return v
    return None


def candle_at(series: Mapping[float, Candle], minute: float) -> Candle | None:
    """[minute]'s candle, or one flat at the latest close within half an hour before it."""
    if (c := series.get(minute)) is not None:
        return c
    for n in range(1, 30):
        if (c := series.get(minute - n * 60)) is not None:
            return c[3], c[3], c[3], c[3]
    return None


@dataclass(frozen=True, slots=True)
class CatchUp:
    """A warmup (the last [sessions] sessions before a fresh start) or a backfill (the bars a
    resumed run missed after [last], its last logged bar)."""
    front: str
    since: float
    until: float  # the end of the last whole minute
    last: float | None
    bars: BarRules
    rolls: Rolls
    strike_step: int
    sessions: int
    last_roll: LastRoll | None = None  # None: worked out from the calendar
    plan: Plan | None = None

    @staticmethod
    def start(front: str, now: float, last: float | None, *, bars: BarRules, rolls: Rolls, strike_step: int,
              sessions: int, last_roll: LastRoll | None = None) -> tuple[CatchUp, HistoryRequest]:
        """The first request: the index's minutes, over enough days to tell which the sessions were. For a
        backfill that is the week before its last bar, with the sessions a rollover is counted back in."""
        until = last_bar_end(60, now)
        if last is None:
            first = day_of(until) - (sessions * 2 + 7)
        else:
            first = day_of(last) - (7 + 2 * rolls.sessions_before)
        c = CatchUp(front, at(first, 0), until, last, bars, rolls, strike_step, sessions, last_roll)
        return c, HistoryRequest(c.id, c.since, until, None)

    @property
    def backfill(self) -> bool:
        return self.last is not None

    @property
    def kind(self) -> str:
        return "backfill" if self.backfill else "warmup"

    @property
    def id(self) -> str:
        return f"{self.kind}-{'index' if self.plan is None else 'legs'}"

    def on_reply(self, reply: HistoryReply) -> Progress | None:
        """The next step after [reply]; None when the reply isn't this catch-up's."""
        if reply.id != self.id:
            return None
        if self.plan is None:
            plan = self._plan(reply.index)
            if isinstance(plan, str):
                return Failed(f"{self.kind}: {plan}")
            since = at(day_of(min(plan.index)), 0) if self.backfill else self.since
            nxt = replace(self, plan=plan, since=since)
            return Next(nxt, HistoryRequest(nxt.id, nxt.since, self.until, self._legs(plan)))
        bars = self._build(self.plan, reply.legs)
        if isinstance(bars, str):
            return Failed(f"{self.kind}: {bars}")
        if not bars and any(self.last is None or m >= self.last for m in self.plan.index):
            return Failed(f"{self.kind}: no option closes for the index's minutes")
        complete = tuple(b for b in bars if b.timestamp <= self.until)
        return Done(complete, bars[-1] if len(bars) > len(complete) else None)

    def _roll_minute(self, index: dict[float, float], expiry: str, sessions: Sequence[int]) -> float:
        """The minute a rollover off [expiry] happened: its roll time on the [sessions] there were, or the
        first minute of history after it."""
        roll = self.rolls.time(expiry, sessions)
        minutes = list(index)
        i = bisect.bisect_left(minutes, roll)
        return minutes[i] if i < len(minutes) else roll

    def _plan(self, closes: Closes) -> Plan | str:
        index = self._held_after_cash_close({m: v for m, v in sorted(dict(closes).items())
                                             if m < self.until and in_session(self.bars.session, m)})
        all_days = sorted({day_of(m) for m in index})
        if self.last is not None:
            days = {d for d in all_days if d >= day_of(self.last)}
        elif len(all_days) < self.sessions:
            return f"only {len(all_days)} sessions of index history"
        else:
            days = set(all_days[len(all_days) - self.sessions:])
        index = {m: v for m, v in index.items() if day_of(m) in days}
        previous = self.last_roll.previous if self.last_roll else previous_monthly(self.front, all_days)
        earlier = self._roll_minute(index, previous_monthly(previous, all_days), all_days)
        index = {m: v for m, v in index.items() if m >= earlier}
        if not index:
            return "no index history"
        if self.last_roll:
            roll = last_bar_end(60, self.last_roll.at)  # the minute it happened in is the new month's
        else:
            roll = self._roll_minute(index, previous, all_days)
        return Plan(index, previous, roll)

    def _held_after_cash_close(self, index: dict[float, float]) -> dict[float, float]:
        """After the cash close the index is frozen but for one late print of its official close, which can
        be far from its last price: those minutes keep the day's last price before the cash close, as the
        live engine does, so the strike doesn't jump."""
        held, last = {}, {}
        for m, price in index.items():
            if cash_closed(self.bars.session, m):
                if day_of(m) not in last:
                    continue
                price = last[day_of(m)]
            else:
                last[day_of(m)] = price
            held[m] = price
        return held

    def _legs(self, p: Plan) -> tuple[Instrument, ...]:
        legs = set()
        for m, price in p.index.items():
            strike = atm(price, self.strike_step)
            if abs(m - p.roll) < 3600:
                expiries = [p.previous, self.front]
            else:
                expiries = [p.previous if m < p.roll else self.front]
            for expiry in expiries:
                pair = Pair(expiry, strike)
                legs |= {pair.call, pair.put}
        return tuple(sorted(legs, key=Instrument.key))

    def _build(self, p: Plan, legs: Mapping[Instrument, Candles]) -> tuple[Bar, ...] | str:
        series = {i: {m: tuple(ohlc) for m, *ohlc in candles} for i, candles in legs.items()}

        def pair_at(expiry: str, strike: int, minute: float) -> tuple[Candle, Candle] | None:
            pair = Pair(expiry, strike)
            call = candle_at(series.get(pair.call, {}), minute)
            put = candle_at(series.get(pair.put, {}), minute)
            return None if call is None or put is None else (call, put)

        gap = self.last_roll.gap if self.last_roll else 0.0
        if self.last_roll is None and min(p.index) < p.roll <= max(p.index):
            index_close = close_at(p.index, p.roll)
            if index_close is None:
                return f"no index close at the {p.previous} roll"
            k = atm(index_close, self.strike_step)
            old, new = pair_at(p.previous, k, p.roll), pair_at(self.front, k, p.roll)
            if old is None or new is None:
                return f"no option closes at the {p.previous} roll for strike {k}"
            gap = (new[0][3] - new[1][3]) - (old[0][3] - old[1][3])
        bars: list[Bar] = []
        for m, index in p.index.items():
            expiry = p.previous if m < p.roll else self.front
            strike = atm(index, self.strike_step)
            if (legs_then := pair_at(expiry, strike, m)) is None:
                continue
            (co, ch, cl, cc), (po, ph, pl, pc) = legs_then
            k = strike + (gap if expiry == p.previous else 0.0)
            ends = session_bar_end(self.bars.session, self.bars.seconds, m)
            minute = Bar(int(ends), k + co - po, k + ch - pl, k + cl - ph, k + cc - pc)
            if bars and bars[-1].timestamp == minute.timestamp:
                last = bars[-1]
                bars[-1] = Bar(last.timestamp, last.open, max(last.high, minute.high), min(last.low, minute.low),
                               minute.close)
            else:
                bars.append(minute)
        return tuple(b for b in bars if self.last is None or b.timestamp > self.last)
