"""What the live monitor shows of a PROD run, read from its logs and never written.

The chart's price is the engine's own series, rebuilt from the input log by the
engine's rules: K + call − put at the ATM strike of the front month, ticking on
a quote of that pair or when the index moves the ATM strike, in session only
(`market.synthetic`, `engine.step`). Candles form from those ticks as a
broker's chart does: the first tick in a minute opens a candle, every tick
moves its high, low and close, and the next minute's first tick opens the next.

A chart lays a session out from its open (or the run's start) to its close
(or now), with its gaps: a minute or more the run was stopped (no Clock in the
input log), ran without a tick of the series (stale), or ticked with trading
paused (the engine's alerts). The strategy's levels
come from the event log as spans of time: an order from the step that placed
it until the next step, its trigger or a rollover; an observation from the bar
it was made at until the next.

A session has about a million quotes, so what the engine received is read
(`inputs.Reader`) with regexes rather than json: a finished session once, then
from a cache outside the repository, and today on from where it was left
(`Watch`). Every view is plain JSON-ready
data, times in unix seconds."""

from __future__ import annotations

import json
import math
import re
import statistics
import threading
import time
from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from live import inputs, runs
from live.broker import FetchHistory, Place
from live.engine import Alert
from live.facts import Executed, Halted, OrderClosed, Reset, RollFilled, Rolled, Stepped, Triggered
from live.protocol import Fill, Ledger
from live.report import FLAT, booked, equity, paid
from live.runs import IST, Line, Run
from market import calendar as cal
from market.calendar import Session, in_session
from market.instrument import atm

QUOTE = re.compile(rb'\{"event": "Quote", "time": ([^,]+), "instrument": \{"expiry": "([^"]+)", "strike": ([^,]+), '
                   rb'"right": "(\w+)"\}, "bid": ([^,]+), "ask": ([^}]+)\}')
INDEX = re.compile(rb'\{"event": "Index", "time": ([^,]+), "price": ([^}]+)\}')
CLOCK = re.compile(rb'\{"event": "Clock", "now": ([^}]+)\}')
LOOKBACK = 20.0  # seconds of quotes read before a trigger to price the pair it traded
GAP = 60.0  # seconds: a shorter outage is not shown as a gap
RECENT_TICKS = 20_000  # ticks a watch keeps for its readers to catch up on
TAPE_VERSION = 4  # a finished session's cached tape; a new version reads the sessions again

type Key = tuple[str, int, str]  # expiry, strike, right
type PairKey = tuple[str, int]  # expiry, strike


def day_of(at: float) -> date:
    return datetime.fromtimestamp(at, IST).date()


def day_start(day: date) -> float:
    return datetime(day.year, day.month, day.day, tzinfo=IST).timestamp()


# The input log -----------------------------------------------------------------

@dataclass
class Fold:
    """The input log so far: the touch of each instrument, the index, the engine's clock, the venue's
    connection and positions, and the series' ticks in session. A quote is kept as its log has it, and
    parsed only when the series or a view prices its pair: a session has over a million."""
    front: str
    strike_step: int
    session: Session | None
    rolls: list[tuple[float, str]] = field(default_factory=list)  # (at, the new front), in order
    touches: dict[tuple[bytes, bytes, bytes], tuple[bytes, bytes, bytes]] = field(default_factory=dict)
    index: float | None = None
    index_time: float | None = None
    clock: float | None = None  # the engine's latest Clock
    first_clock: float | None = None
    pauses: list[list[float]] = field(default_factory=list)  # [from, to]: a minute or more without a Clock
    venue: bool | None = None  # the latest VenueStatus
    positions: dict[Key, int] | None = None  # the venue's, when last asked
    positions_at: float | None = None
    last: tuple[float, float, int] | None = None  # the series' latest tick: time, price, strike
    ticks: list[tuple[float, float, int]] = field(default_factory=list)  # in session, not yet taken
    pair: tuple[bytes, bytes] | None = None  # the series' pair, as the log spells it

    def series_pair(self) -> PairKey | None:
        return None if self.index is None else (self.front, atm(self.index, self.strike_step))

    def price(self, pair: PairKey) -> float | None:
        call, put = (self._mid(_spelt(pair), right) for right in (b"CE", b"PE"))
        return None if call is None or put is None else pair[1] + call - put

    def quoted(self, pair: PairKey) -> float | None:
        """When both legs of [pair] were last quoted, the older of the two."""
        touches = [self.touches.get((*_spelt(pair), right)) for right in (b"CE", b"PE")]
        return None if None in touches else min(float(touch[2]) for touch in touches)

    def feed(self, line: bytes) -> None:
        if match := QUOTE.match(line):
            stamp, expiry, strike, right, bid, ask = match.groups()
            self.touches[expiry, strike, right] = bid, ask, stamp
            if (expiry, strike) == self.pair:
                self._tick(float(stamp))
        elif match := INDEX.match(line):
            stamp, before = float(match[1]), self.pair
            if self.index is not None and self.session and (stamp + cal.IST_OFFSET) % cal.DAY >= self.session.closes:
                return  # frozen until the next morning, but for a late print of its official close
            self.index, self.index_time = float(match[2]), stamp
            self._repair()
            if self.pair != before:
                self._tick(stamp)
        elif match := CLOCK.match(line):
            now = float(match[1])
            if self.clock is None:
                self.first_clock = now
            elif now - self.clock >= GAP:
                self.pauses.append([self.clock, now])
            self.clock = now
            if self.rolls and self.rolls[0][0] <= self.clock:
                self.front = self.rolls.pop(0)[1]
                self._repair()
        elif line.startswith(b'{"event": "VenueStatus"'):
            self.venue = json.loads(line)["connected"]
        elif line.startswith(b'{"event": "Positions"'):
            holdings = json.loads(line)["holdings"]
            self.positions = {_key(h["instrument"]): h["qty"] for h in holdings if h["qty"]}
            self.positions_at = self.clock

    def take(self) -> list[tuple[float, float, int]]:
        ticks, self.ticks = self.ticks, []
        return ticks

    def _mid(self, pair: tuple[bytes, bytes], right: bytes) -> float | None:
        touch = self.touches.get((*pair, right))
        if touch is None or touch[0] == b"null" or touch[1] == b"null":
            return None
        return (float(touch[0]) + float(touch[1])) / 2

    def _repair(self) -> None:
        series = self.series_pair()
        self.pair = None if series is None else _spelt(series)

    def _tick(self, stamp: float) -> None:
        series = self.series_pair()
        price = None if series is None else self.price(series)
        if price is None:
            return
        self.last = (stamp, price, series[1])
        if in_session(self.session, stamp):
            self.ticks.append(self.last)


def _spelt(pair: PairKey) -> tuple[bytes, bytes]:
    """[pair] as the input log spells it."""
    return pair[0].encode(), str(pair[1]).encode()


def _key(instrument: dict) -> Key:
    return instrument["expiry"], int(instrument["strike"]), instrument["right"]


@dataclass
class Candles:
    """Candles of [seconds], each [start, open, high, low, close], formed from ticks."""
    seconds: int = 60
    rows: list[list[float]] = field(default_factory=list)

    def add(self, stamp: float, price: float) -> None:
        start = int(stamp // self.seconds * self.seconds)
        for row in reversed(self.rows[-3:]):  # a tick can be stamped a moment before the last one
            if row[0] == start:
                row[2], row[3], row[4] = max(row[2], price), min(row[3], price), price
                return
            if row[0] < start:
                break
        self.rows.append([start, price, price, price, price])
        if len(self.rows) > 1 and self.rows[-2][0] > start:
            self.rows.sort(key=lambda row: row[0])


@dataclass
class Tape:
    """A session of the series as its chart lays it out from [start]: its one-minute candles, and the
    stretches of a minute or more without a tick."""
    start: float
    candles: Candles = field(default_factory=Candles)
    quiet: list[list[float]] = field(default_factory=list)  # [from, to]
    last: float | None = None  # the latest tick

    def add(self, stamp: float, price: float) -> None:
        self.candles.add(stamp, price)
        since = self.start if self.last is None else self.last
        if stamp - since >= GAP:
            self.quiet.append([since, stamp])
        self.last = max(since, stamp)

    def view(self, fold: Fold, end: float, paused: list[list]) -> dict:
        """The tape up to [end], with its gaps: the run is stopped before its first Clock and after its last."""
        stopped = [[self.start, end]] if fold.first_clock is None else [
            [self.start, fold.first_clock], *fold.pauses, [fold.clock, end]]
        quiet = [*self.quiet, [self.start if self.last is None else self.last, end]]
        return {"span": [self.start, end], "candles": self.candles.rows,
                "gaps": gaps(self.start, end, stopped, quiet, paused)}


def _minus(spans: Iterable[list[float]], covered: list[list[float]]) -> list[list[float]]:
    """What of [spans] ([from, to]) [covered] leaves."""
    left = []
    for a, b in spans:
        for c, d in sorted(covered):
            if d <= a or c >= b:
                continue
            if c > a:
                left.append([a, c])
            a = max(a, d)
        if a < b:
            left.append([a, b])
    return left


def gaps(start: float, end: float, stopped: list[list[float]], quiet: list[list[float]],
         paused: Iterable[list] = ()) -> list[list]:
    """The stretches of [start, end] a chart shows as gaps, each a minute or longer: "stopped" where the run
    was not running, "stale" where it ran without a tick of the series, and "paused" where it ticked with
    trading paused ([from, to, reason]), with the reasons that held a minute of it (or the longest)."""
    def clip(spans: Iterable[list]) -> list[list]:
        return sorted([max(a, start), min(b, end), *rest] for a, b, *rest in spans if min(b, end) > max(a, start))

    down = clip(stopped)
    stale = _minus(clip(quiet), down)
    left = sorted([c, d, reason] for a, b, reason in clip(paused) for c, d in _minus([[a, b]], down + stale))
    stretches: list[list] = []  # [from, to, {reason: seconds}]
    for a, b, reason in left:
        if not stretches or a > stretches[-1][1]:
            stretches.append([a, b, {}])
        stretches[-1][1] = max(stretches[-1][1], b)
        held = stretches[-1][2]
        held[reason] = held.get(reason, 0.0) + b - a
    rows = [[a, b, "stopped"] for a, b in down] + [[a, b, "stale"] for a, b in stale] + [
        [a, b, "paused", "; ".join(r for r, t in sorted(held.items(), key=lambda item: -item[1])
                                   if t >= GAP or t == max(held.values()))] for a, b, held in stretches]
    return sorted(row for row in rows if row[1] - row[0] >= GAP)


# The event log -----------------------------------------------------------------

def _fold(run: Run, front: str, rolls: list[tuple[float, str]]) -> Fold:
    return Fold(front, run.header.config.model.strike_step, _session(run), rolls=list(rolls))


def front_at(run: Run, logged: Iterable[Line], at: float) -> tuple[str, list[tuple[float, str]]]:
    """The front month at [at], and the rollovers after it."""
    front, later = run.header.front, []
    for line in logged:
        if isinstance(line.value, Rolled):
            if line.at <= at:
                front = line.value.expiry
            else:
                later.append((line.at, line.value.expiry))
    return front, later


@lru_cache(maxsize=4096)
def price_at(run: Run, at: float, pair: PairKey) -> float | None:
    """[pair]'s synthetic price as the engine saw it at [at]."""
    fold = Fold(pair[0], run.header.config.model.strike_step, None)
    with inputs.Reader(run, since=at - LOOKBACK, history=False) as reader:
        for line in reader.lines():
            if (match := inputs.STAMP.search(line)) and float(match[1]) > at:
                break
            fold.feed(line)
    return fold.price(pair)


def executions(run: Run, logged: list[Line]) -> list[dict]:
    """Every fill, with its trigger and timing; its slippage in points (positive is worse) split into the
    overshoot (the tick that crossed the trigger), the strike basis (the traded pair against the series'
    pair, at the trigger) and the execution (the fill against the traded pair)."""
    lot_size = run.header.config.lot_size
    rows, trigger, placed, broker = [], None, None, None
    for line in logged:
        match line.value:
            case Triggered(tick, intent):
                trigger, placed, broker = (line.at, tick.price, intent), None, None
            case Place() if placed is None:
                placed = line.at
            case OrderClosed(update) if update.received_at and update.filled_at:
                broker = (broker or 0.0) + update.filled_at - update.received_at
            case Executed(fills=fills, pairs=pairs) | RollFilled(fills=fills, pairs=pairs):
                for fill, pair in zip(fills, pairs):
                    side = fill.side.sign
                    row = {"at": line.at, "id": fill.id, "side": fill.side.value, "lots": fill.lots,
                           "pair": [pair.expiry, pair.strike], "trigger": fill.trigger_price, "price": fill.price,
                           "fees": fill.fees, "slip": side * (fill.price - fill.trigger_price), "roll": False}
                    row["slip_rupees"] = row["slip"] * fill.lots * lot_size
                    if isinstance(line.value, RollFilled) or trigger is None:
                        row["roll"] = isinstance(line.value, RollFilled)
                    else:
                        at, tick, _ = trigger
                        traded = price_at(run, at, (pair.expiry, pair.strike))
                        row |= {"triggered_at": at, "tick": tick, "overshoot": side * (tick - fill.trigger_price),
                                "basis": None if traded is None else side * (traded - tick),
                                "execution": None if traded is None else side * (fill.price - traded),
                                "latency": line.at - at, "to_place": None if placed is None else placed - at,
                                "at_broker": broker}
                    rows.append(row)
                trigger = None
    return rows


def _hold(spans: list[list], at: float, value) -> None:
    """[spans] hold [value] from [at] (None: nothing): the open span ends unless it holds it already."""
    if spans and spans[-1][1] is None:
        if spans[-1][2] == value:
            return
        spans[-1][1] = at
    if value is not None:
        spans.append([at, None, value])


def history(run: Run, logged: list[Line]) -> dict:
    """The strategy over time, each level as spans [from, to, value] (to None: still so). A working order
    lasts from the step that placed it until the next step, its trigger, or a rollover that moves it by
    the gap; an observation from the end of the bar it was made at until the next; the position, in lots,
    steps at each execution. Also every bar stepped, [end, open, high, low, close], and when the run began."""
    lot_size = run.header.config.lot_size
    started = logged[0].at if logged else None
    bars, orders, observations, position, gap = [], {}, {}, [], None
    if started is not None:
        _hold(position, started, 0.0)
    for line in logged:
        match line.value:
            case Stepped(record=record):
                b, at = record.bar, record.bar.timestamp
                bars.append([at, b.open, b.high, b.low, b.close])
                working = {order.id: order for order in record.orders if order.kind[1] is not None}
                for id, order in orders.items():
                    if id not in working:
                        _hold(order["spans"], at, None)
                for order in working.values():
                    kept = orders.setdefault(order.id, {"action": order.action[0], "type": order.kind[0], "spans": []})
                    _hold(kept["spans"], at, order.kind[1])
                for name, value in record.observations:
                    _hold(observations.setdefault(name, []), at, value)
            case Triggered(intent=intent) if intent.id in orders:
                _hold(orders[intent.id]["spans"], line.at, None)
            case Rolled() as rolled:
                gap = rolled.gap
            case RollFilled(units=units):
                for order in orders.values():  # the strategy moves its orders when it hears of the rollover
                    if gap is not None and (spans := order["spans"]) and spans[-1][1] is None:
                        _hold(spans, line.at, spans[-1][2] + gap)
                gap = None
                _hold(position, line.at, units / lot_size)
            case Executed(units=units):
                _hold(position, line.at, units / lot_size)
    return {"started": started, "bars": bars, "orders": orders, "observations": observations, "position": position}


RESUMED = {"paused: stale quotes": "resumed: market data fresh", "exits only: stale index": "resumed: market data fresh",
           "paused: venue disconnected": "resumed: venue connected"}  # each pause's alert, and the one that ends it
REASON = {"paused: stale quotes": "stale quotes", "exits only: stale index": "stale index, exits only",
          "paused: venue disconnected": "venue disconnected"}


def paused(run: Run, logged: Iterable[Line]) -> list[list]:
    """The stretches [from, to, reason] the engine paused trading in, from its alerts: until the alert that
    resumes it, or an engine starting again (it starts unpaused, and fetches history then only). Stale market
    data also ends at the session's close, where the engine lets it go without a word."""
    since: dict[str, list] = {}  # the open pauses, by the alert that ends each
    stretches = []

    def end(resumed: str, at: float) -> None:
        start, reason = since.pop(resumed)
        if resumed == RESUMED["paused: stale quotes"]:
            at = min(at, day_start(day_of(start)) + _hours(run, day_of(start))[1])
        stretches.append([start, at, reason])

    for line in logged:
        match line.value:
            case Alert(text=text) if text in RESUMED and RESUMED[text] not in since:
                since[RESUMED[text]] = [line.at, REASON[text]]
            case Alert(text=text) if text in since:
                end(text, line.at)
            case FetchHistory():
                for resumed in list(since):
                    end(resumed, line.at)
    for resumed in list(since):
        end(resumed, math.inf)
    return sorted(stretches)


def standing(run: Run, logged: list[Line], until: float) -> dict:
    """Before [until]: the ledger after the last bar and the fills since, the position held and any halt."""
    lot_size = run.header.config.lot_size
    ledger, held, units, halted, gap = None, None, 0, None, 0.0
    cost = FLAT  # the same position at what it truly cost, which a rollover's carried entry isn't

    def book(fills: tuple[Fill, ...]) -> None:
        nonlocal ledger, cost
        before, cost = cost, booked(cost, fills, lot_size)
        if ledger is not None:
            gained = cost.realised - before.realised
            ledger = replace(booked(ledger, fills, lot_size), cash=ledger.cash + gained,
                             realised=ledger.realised + gained)

    for line in logged:
        if line.at >= until:
            break
        match line.value:
            case Stepped(record=record):
                ledger = record.ledger
                cost = paid(cost, ledger)
            case Executed(fills=fills, held=h, units=n):
                held, units = h, n
                book(fills)
            case Rolled() as rolled:
                gap = rolled.gap
            case RollFilled(fills=fills, held=h, units=n):
                held, units = h, n
                entry = ledger and ledger.entry
                book(fills)
                if ledger and fills:
                    if entry is not None and ledger.lots * fills[-1].side.sign > 0:  # re-entered: the entry rolls too
                        ledger = replace(ledger, entry=entry + gap, avg_entry=entry + gap)
            case Halted(reason=reason):
                halted = reason
            case Reset():
                halted = None
    return {
        "ledger": None if ledger is None else {
            "lots": ledger.lots, "realised": ledger.realised, "entry": ledger.entry, "avg_entry": ledger.avg_entry},
        "cost": cost.avg_entry,
        "held": None if held is None else {"pair": [held.expiry, held.strike], "units": units,
                                           "lots": units / lot_size},
        "halted": halted,
    }


def facts(run: Run, logged: list[Line]) -> dict:
    """What the event log says: the strategy's history, every fill and alert, and where the run stands now."""
    alerts = [{"at": line.at, "text": line.value.text} for line in logged if isinstance(line.value, Alert)]
    return {**history(run, logged), "fills": executions(run, logged), "alerts": alerts,
            **standing(run, logged, math.inf)}


# Views -------------------------------------------------------------------------

def prod_runs() -> list[Run]:
    """Every PROD run, newest first."""
    return list(reversed(runs.find("prod")))


def find(strategy: str, name: str) -> Run | None:
    return next((run for run in prod_runs() if run.strategy == strategy and run.path.name == name), None)


def listing() -> list[dict]:
    now = time.time()
    return [{"strategy": run.strategy, "name": run.path.name, "front": run.header.front,
             "active": run.inputs_file.exists() and now - run.inputs_file.stat().st_mtime < 5}
            for run in prod_runs()]


def _about(run: Run) -> dict:
    config = run.header.config
    session = None if _session(run) is None else list(_hours(run, day_of(time.time())))  # today's hours
    return {"strategy": run.strategy, "name": run.path.name, "front": run.header.front, "lot_size": config.lot_size,
            "capital": config.capital, "session": session, "stale_after": config.stale_after}


def _position(facts: dict, fold: Fold) -> dict | None:
    """The held pair now: its synthetic price, and the open P&L at it, from what the
    contract held cost (`report.paid`)."""
    held, ledger = facts["held"], facts["ledger"]
    if held is None or not held["units"] or ledger is None or ledger["avg_entry"] is None:
        return None
    price = fold.price(tuple(held["pair"]))
    return {**held, "price": price, "avg_entry": ledger["avg_entry"], "cost": facts["cost"],
            "open_pnl": None if price is None else held["units"] * (price - facts["cost"])}


def health(run: Run, facts: dict, fold: Fold, now: float) -> dict:
    """How the run looks right now, from its logs: up while its clock ticks into the input log."""
    series = fold.series_pair()
    held = facts["held"]
    watched = [p for p in (series, tuple(held["pair"]) if held and held["units"] else None) if p]
    quoted = [fold.quoted(p) for p in watched]
    expected = {}
    if held and held["units"]:
        expected = {(*held["pair"], "CE"): held["units"], (*held["pair"], "PE"): -held["units"]}
    return {
        "now": now,
        "in_session": in_session(_session(run), now),
        "clock_age": None if fold.clock is None else now - fold.clock,
        "quotes_age": None if not quoted or None in quoted else now - min(quoted),
        "index_age": None if fold.index_time is None else now - fold.index_time,
        "index": fold.index,
        "venue": fold.venue,
        "positions_agree": None if fold.positions is None else fold.positions == expected,
        "positions_at": fold.positions_at,
        "halted": facts["halted"],
    }


def _series(fold: Fold) -> dict | None:
    return None if fold.last is None else {"at": fold.last[0], "price": fold.last[1], "strike": fold.last[2]}


def _session(run: Run) -> Session | None:
    """The market's hours, for the chart and the figures, whatever hours an older run's bars kept: None for a
    run without a session."""
    return None if run.session() is None else cal.NSE


def _hours(run: Run, day: date) -> tuple[float, float]:
    """[day]'s open and close, in seconds after midnight IST: the whole day without a session."""
    session = _session(run)
    return (0.0, 86400.0) if session is None else (session.opens, session.close(cal.day_of_date(f"{day:%Y%m%d}")))


def _began(run: Run) -> float | None:
    """When the run began: its input log's first time."""
    with open(run.inputs_file, "rb") as file:
        return inputs.stamp_after(file, 0)[1]


def sessions(run: Run, today: date) -> list[str]:
    """The weekdays before [today] the run logged in session, oldest first."""
    if (began := _began(run)) is None:
        return []
    found, day = [], day_of(began)
    with open(run.inputs_file, "rb") as file:
        while day < today:
            if day.weekday() < 5:
                opens, closes = _hours(run, day)
                _, stamp = inputs.stamp_after(file, inputs.seek(file, day_start(day) + opens))
                if stamp is not None and stamp < day_start(day) + closes:
                    found.append(day.isoformat())
            day += timedelta(days=1)
    return found


def _start(run: Run, day: date) -> float:
    """Where [day]'s chart starts: the open, or the run's start that day."""
    return max(day_start(day) + _hours(run, day)[0], _began(run) or 0.0)


def _end(run: Run, day: date, start: float, now: float) -> float:
    """Where [day]'s chart ends: the close, or now."""
    return max(start, min(day_start(day) + _hours(run, day)[1], now))


def read_day(run: Run, logged: list[Line], day: date) -> tuple[Fold, Tape, inputs.Reader]:
    """What the engine received on [day], folded: its fold, its tape and the reader, which reads on from there."""
    start, end = day_start(day), day_start(day + timedelta(days=1))
    fold, tape = _fold(run, *front_at(run, logged, start)), Tape(_start(run, day))
    reader = inputs.Reader(run, since=start, history=False)
    for line in reader.lines():
        fold.feed(line)
        if fold.clock is not None and fold.clock >= end:
            break
    for stamp, price, _ in fold.take():
        tape.add(stamp, price)
    return fold, tape, reader


_reading = threading.Lock()  # one finished session read at a time: each takes seconds


def tape(run: Run, logged: list[Line], day: date) -> dict:
    """A finished session's tape, and the position, ledger and series at its close. Read from the input
    log once, then from the cache: a finished session's logs no longer change."""
    cached = run.cache / f"{day.isoformat()}.v{TAPE_VERSION}.json"
    with _reading:
        if cached.exists():
            return json.loads(cached.read_text())
        fold, read, reader = read_day(run, logged, day)
        reader.file.close()
        then = standing(run, logged, day_start(day + timedelta(days=1)))
        view = {"day": day.isoformat(), **read.view(fold, _end(run, day, read.start, math.inf), paused(run, logged)),
                "close": {"position": _position(then, fold), "ledger": then["ledger"], "series": _series(fold)}}
        cached.parent.mkdir(parents=True, exist_ok=True)
        written = cached.with_suffix(".part")
        written.write_text(json.dumps(view))
        written.replace(cached)
        return view


def finished(run: Run, day: date) -> dict | None:
    """[day]'s tape when it is a finished session of the run."""
    return tape(run, list(run.lines()), day) if day.isoformat() in sessions(run, day_of(time.time())) else None


def outline(run: Run) -> dict:
    """The run, and its finished sessions."""
    return {"run": _about(run), "sessions": sessions(run, day_of(time.time()))}


def tapes(run: Run) -> list[dict]:
    """Every finished session's tape, oldest first."""
    logged = list(run.lines())
    return [tape(run, logged, date.fromisoformat(day)) for day in sessions(run, day_of(time.time()))]


def worth(capital: float, ledger: dict | None, position: dict | None) -> float | None:
    """The account with its position at the held pair's price, as the Position panel has it: None when the
    pair isn't quoted, or before the first bar."""
    if ledger is None or (ledger["lots"] and (position is None or position["open_pnl"] is None)):
        return None
    return capital + ledger["realised"] + (position["open_pnl"] if position and ledger["lots"] else 0.0)


def ends(run: Run) -> dict[str, tuple[float, float]]:
    """What the account was worth at the end of each session, and is worth now in today's: [day: (when, worth)]."""
    closes = [(tape["day"], tape["span"][1], tape["close"]) for tape in tapes(run)]
    now = watch(run).view()
    if now["active"]:
        closes.append((now["today"]["day"], now["today"]["span"][1],
                       {"ledger": now["facts"]["ledger"], "position": now["position"]}))
    values = {day: (at, worth(run.header.config.capital, close["ledger"], close["position"])) for day, at, close in closes}
    return {day: (at, value) for day, (at, value) in values.items() if value is not None}


def summary(run: Run) -> dict:
    """The whole run: equity at each bar, marked at the series' price, and at each session's end, marked at
    the held pair's; every fill, and the totals and days."""
    logged = list(run.lines())
    config = run.header.config
    records = [line.value.record for line in logged if isinstance(line.value, Stepped) and line.value.kind != "warmup"]
    curve, by_day = {}, {}
    for record, pnl in zip(records, equity(records, config.lot_size)):
        curve[record.bar.timestamp] = by_day[day_of(record.bar.timestamp - 1).isoformat()] = config.capital + pnl
    for day, (at, value) in ends(run).items():
        curve[at] = by_day[day] = value
    fills = executions(run, logged)
    day_rows, previous = [], config.capital
    for day, value in sorted(by_day.items()):
        day_fills = [row for row in fills if day_of(row["at"]).isoformat() == day]
        day_rows.append({"day": day, "pnl": value - previous, "equity": value, "fills": len(day_fills),
                         "fees": sum(row["fees"] for row in day_fills)})
        previous = value
    ledger = standing(run, logged, math.inf)["ledger"]
    latencies = [row["latency"] for row in fills if "latency" in row]
    return {
        "run": _about(run),
        "equity": [list(point) for point in sorted(curve.items())],
        "fills": fills,
        "days": day_rows,
        "totals": {
            "equity": previous,
            "realised": ledger["realised"] if ledger else 0.0,
            "fees": sum(row["fees"] for row in fills),
            "slip_rupees": sum(row["slip_rupees"] for row in fills),
            "fills": len(fills),
            "median_latency": statistics.median(latencies) if latencies else None,
        },
    }


# Watching today ------------------------------------------------------------------

class Watch:
    """Today's view of a run kept up as its logs grow: each update reads on from where the last stopped.
    Its readers share it: each asks for the ticks after the last one it had."""

    def __init__(self, run: Run):
        self.run = run
        self.lock = threading.Lock()
        self.day: date | None = None
        self.events_size = -1
        self.facts_version = 0

    def _update(self) -> None:
        today = day_of(time.time())
        if self.day != today or self.run.events_file.stat().st_size != self.events_size:
            self.events_size = self.run.events_file.stat().st_size
            self.logged = list(self.run.lines())
            self.facts = facts(self.run, self.logged)
            self.paused = paused(self.run, self.logged)
            self.facts_version += 1
            rolls = front_at(self.run, self.logged, day_start(today))
            if self.day != today or rolls != self.rolls:  # a rollover just logged: the reader may be past it
                self.fold, self.tape, self.reader = read_day(self.run, self.logged, today)
                self.recent: deque[tuple[int, float, float]] = deque(maxlen=RECENT_TICKS)
                self.day, self.rolls, self.seq = today, rolls, 0
                self.whole_from = self.facts_version
                return
        for line in self.reader.lines():
            self.fold.feed(line)
        for stamp, price, _ in self.fold.take():
            self.tape.add(stamp, price)
            self.seq += 1
            self.recent.append((self.seq, stamp, price))

    def _now(self) -> dict:
        """Today's session so far and how the run looks now. It is a session once the run logs on a weekday."""
        now = time.time()
        assert self.day is not None
        return {"active": self.day.weekday() < 5 and self.fold.first_clock is not None,
                "today": {"day": self.day.isoformat(),
                          **self.tape.view(self.fold, _end(self.run, self.day, self.tape.start, now), self.paused)},
                "health": health(self.run, self.facts, self.fold, now),
                "position": _position(self.facts, self.fold),
                "series": _series(self.fold)}

    def view(self) -> dict:
        with self.lock:
            self._update()
            return {"run": _about(self.run), **self._now(), "facts": self.facts, "seq": self.seq,
                    "facts_version": self.facts_version}

    def since(self, seq: int, facts_version: int) -> dict | None:
        """What changed after tick [seq] and facts [facts_version]: the new ticks, today's span and gaps,
        and the facts when they changed. None when the ticks after [seq] are gone (the reader fell behind,
        the day turned, or the run rolled) and the reader needs the whole view again."""
        with self.lock:
            self._update()
            if facts_version < self.whole_from or seq > self.seq or (self.recent and self.recent[0][0] > seq + 1):
                return None
            now = self._now()
            update = {"seq": self.seq, "ticks": [[t, p] for s, t, p in self.recent if s > seq], "active": now["active"],
                      "span": now["today"]["span"], "gaps": now["today"]["gaps"],
                      **{key: now[key] for key in ("health", "position", "series")}}
            if facts_version != self.facts_version:
                update |= {"facts": self.facts, "facts_version": self.facts_version}
            return update


_watches: dict[Path, Watch] = {}
_watches_lock = threading.Lock()


def watch(run: Run) -> Watch:
    with _watches_lock:
        return _watches.setdefault(run.path, Watch(run))


def warm() -> None:
    """Read the newest PROD run's logs before the first page asks: a session takes seconds."""
    if latest := next(iter(prod_runs()), None):
        watch(latest).view()
        tapes(latest)


def stream(run: Run, period: float = 0.25) -> Iterator[tuple[str, dict]]:
    """Server-sent events for today: the whole view, then every [period] what changed, at least each second."""
    w = watch(run)
    view = w.view()
    yield "view", view
    seq, version, quiet = view["seq"], view["facts_version"], 0.0
    while True:
        time.sleep(period)
        update = w.since(seq, version)
        if update is None:
            view = w.view()
            yield "view", view
            seq, version, quiet = view["seq"], view["facts_version"], 0.0
            continue
        quiet += period
        if update["ticks"] or "facts" in update or quiet >= 1.0:
            yield "update", update
            seq, version, quiet = update["seq"], update.get("facts_version", version), 0.0
