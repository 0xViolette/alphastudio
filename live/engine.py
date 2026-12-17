"""The engine: the functional core of a live run.

`step(state, event)` is a generator. It yields each input for the strategy
process (docs/protocol/strategy.md), is sent that input's reply, and returns the
next state and the effects for the shell, in order. It does no I/O and reads
no clock, so a run is a deterministic function of its events and the
strategy's replies. `run` drives one step, given a function that calls the
strategy. The strategy is only ever called inside a step, so nothing reaches
it while an intent or a rollover executes (rule 5).

A quote on the series' contract (the ATM pair), or an index move that
switches contract, gives a tick. A tick extends the signal bar and, when
trading is allowed and nothing is executing, is offered to the strategy
(rule 7). An intent becomes a ticket, closing the held contract and then
opening the tick's, which order management executes. Its fills go back to the
strategy and the latest tick is offered again (rule 8). A bar is sent once
the clock is past its end plus the grace period and nothing is executing
(rule 6); the ticks held back past its end then go into the next bar. A
rollover is executed like a ticket and then sent as `Roll` (rule 9).

A run starts by asking the venue for its positions: a fresh run must be flat,
a resumed one must reconcile. It then catches up on history (the warmup, or
the bars a resumed run missed) and the open bar so far before it trades; a
catch-up that fails refuses to start. Entries need fresh quotes, a fresh index
(it picks the strike they open), a connected venue, the venue's positions
agreeing with the book, and no halt; a halted engine, or one whose index is
stale, still offers ticks for exits while quotes are fresh and positions agree.
A rollover needs the same in both months. On its day no position opens in the
month that expires: the series moves as soon as the run is flat, [SETTLED_AFTER]
the open at the earliest, and a position held until its time is rolled. Positions that disagree (right after
a fill they may lag it) pause trading, and halt it once they have disagreed
for [MISMATCH_GRACE]. Market data stale in session asks the feed to reconnect
when the operator hears of it and then every [RECONNECT_EVERY]; order updates
down in session ask the venue every [RECONNECT_EVERY]. Nothing is offered or sent
after the close: an execution still running then ends with what filled, and
the strategy's stop, back with the next bar, fires at the open if it is still
crossed."""

from __future__ import annotations

import math
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum, auto

from live import oms, protocol
from live.broker import (Cancel, CheckMargin, FetchHistory, Holding, Index, Margin, OrderUpdate, Place, PlaceFailed,
                         Positions, Quote, Reconnect, ReconnectVenue, RequestOrder, RequestPositions, Subscribe,
                         VenueStatus)
from live.facts import (Executed, Fact, Halted, OrderClosed, Reset, RollFilled, Rolled, RollPlanned, SessionChanged,
                        Stepped, Triggered)
from live.oms import Policy
from live.protocol import ProtocolError
from market import fees, history
from market.bars import Bar, BarRules, Bars, Tick
from market.basket import Basket, BasketFill, Side
from market.book import Book
from market.calendar import (Roll, Rolls, cash_closed, cash_closes_at, closes_at, day_of, in_session, last_bar_end,
                             open_for, previous_monthly, session_last_bar_end)
from market.history import CatchUp, HistoryReply, LastRoll
from market.instrument import Instrument, Pair
from market.synthetic import SyntheticFuture

SQUAREOFF = "ROLLOVER_SQUAREOFF"
REENTRY = "ROLLOVER_REENTRY"
RECHECK_EVERY = 5.0  # seconds between position requests while unanswered at the start or disagreeing
MISMATCH_GRACE = 10.0  # seconds the venue's positions may disagree with the book before the run halts
SETTLED_AFTER = 300.0  # seconds after the open: before, the months' quotes are too wide to take the gap between them
RECONNECT_EVERY = 30.0  # seconds between asks to reconnect, while market data stays stale or order updates down


@dataclass(frozen=True, slots=True)
class Config:
    """A run's parameters, frozen into its event log at a fresh start. [lot_size] and [tick] are the broker's."""
    capital: float = 3_000_000.0
    lot_size: float = 65.0
    tick: float = 0.05
    model: SyntheticFuture = SyntheticFuture()
    bars: BarRules = BarRules()
    rolls: Rolls = Rolls()
    warmup_sessions: int = 16
    stale_after: float = 5.0  # seconds before a quote is stale
    execution: Policy = Policy()
    rates: fees.Rates | None = None  # None charges no fees


# Events and effects -----------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Clock:
    """The time, from the shell every quarter second."""
    now: float


type Event = Quote | Index | OrderUpdate | PlaceFailed | Margin | Positions | VenueStatus | HistoryReply | Clock


@dataclass(frozen=True, slots=True)
class Record:
    """One fact for the event log."""
    fact: Fact


@dataclass(frozen=True, slots=True)
class Alert:
    """Something the operator hears of at once."""
    text: str


@dataclass(frozen=True, slots=True)
class Info:
    """A note for the operator's terminal."""
    text: str


@dataclass(frozen=True, slots=True)
class Refuse:
    """The run can't start; a fresh one leaves nothing behind."""
    reason: str


type Command = (Place | Cancel | CheckMargin | RequestOrder | RequestPositions | Subscribe | FetchHistory | Reconnect
                | ReconnectVenue)
type Effect = Command | Record | Alert | Info | Refuse


# State ------------------------------------------------------------------------

class PositionCheck(Enum):
    """The venue's positions at the start: asked for, then checked once they came back fine."""
    UNASKED = auto()
    ASKED = auto()
    CHECKED = auto()


@dataclass(frozen=True, slots=True)
class Starting:
    fresh: bool
    check: PositionCheck = PositionCheck.UNASKED


@dataclass(frozen=True, slots=True)
class CatchingUp:
    catch_up: CatchUp


@dataclass(frozen=True, slots=True)
class Trading:
    pass


@dataclass(frozen=True, slots=True)
class SeriesOrder:
    """One basket in the strategy's terms: the order its fill is reported as."""
    id: str
    side: Side
    trigger_price: float


@dataclass(frozen=True, slots=True)
class Ticket:
    """What is executing, for the strategy: the intent or rollover it answers, and one order per basket."""
    answers: protocol.Intent | Rolled
    orders: tuple[SeriesOrder, ...]


@dataclass(frozen=True, slots=True)
class Idle:
    pass


@dataclass(frozen=True, slots=True)
class Executing:
    execution: oms.Execution
    ticket: Ticket


@dataclass(frozen=True, slots=True)
class Stale:
    """Market data stale, or the venue's order updates down: since when, whether the operator has heard, and the
    last reconnect."""
    since: float
    alerted: bool = False
    reconnected: float | None = None  # when it was last asked to reconnect


class Gate(Enum):
    """What the strategy may be offered now."""
    CLOSED = auto()  # nothing
    EXITS_ONLY = auto()  # a tick, for exits only
    OPEN = auto()


type Phase = Starting | CatchingUp | Trading


@dataclass(frozen=True, slots=True)
class State:
    config: Config
    front: str  # the monthly expiry the series follows
    rolls: tuple[Roll, ...]
    bars: Bars[Pair]
    last_roll: LastRoll | None = None  # the last rollover in the log
    phase: Phase = Trading()
    execution: Idle | Executing = Idle()
    book: Book = Book()
    held: Pair | None = None  # where the position is
    units: int = 0  # the engine's own book of the position, signed: the ledger's lots × lot size
    halted: str | None = None  # why, while halted
    disagreeing_since: float | None = None  # when the venue's positions began to disagree with the book
    venue_down: Stale | None = None  # the order updates, since they went down
    stale: Stale | None = None
    positions_asked_at: float = -math.inf  # at the start, or while they disagree
    seq: int = 0  # baskets started, for order ids
    subscribed: frozenset[Instrument] = frozenset()
    now: float = -math.inf  # the latest time any event carried


type Step = Generator[protocol.Input, list[protocol.Output], tuple[State, list[Effect]]]


# Starting, resuming and stepping ----------------------------------------------

def create(config: Config, front: str, rolls: Iterable[Roll] = ()) -> State:
    """An engine already trading; `start` begins a live run with the position check and catch-up."""
    return State(config, front, tuple(rolls), Bars(config.bars))


def start(s: State, *, fresh: bool) -> State:
    return replace(s, phase=Starting(fresh))


def plan_roll(s: State, planned: RollPlanned) -> State:
    """The rollover to [planned]'s expiry, when the operator says it is."""
    return replace(s, rolls=tuple(replace(roll, at=planned.time, confirmed=True) if roll.expiry == planned.expiry
                                  else roll for roll in s.rolls))


def change_session(s: State, changed: SessionChanged) -> State:
    """The market's hours, from now on. A last bar that ended at the old close stands for that day's last bar:
    backfilling the minutes after it would make a short bar of them, which the strategy never sees (ADR 0021)."""
    old, ends = s.config.bars.session, s.bars.ends
    if ends > -math.inf and ends == closes_at(old, ends - 1):
        ends = closes_at(changed.session, ends - 1)
    rules = replace(s.config.bars, session=changed.session)
    return replace(s, config=replace(s.config, bars=rules), bars=replace(s.bars, rules=rules, ends=ends))


def hello(config: Config) -> protocol.Hello:
    """The strategy process's first input."""
    return protocol.Hello(config.lot_size, config.capital)


def restore(config: Config, front: str, rolls: Iterable[Roll], logged: Iterable[Fact | Command],
            roll_times: Mapping[str, float] = {}) -> State:
    """An engine rebuilt from its event log, ready to start: from its facts, and from its orders and margin
    checks the order ids it gave out, so the next ones are new. [roll_times] says when the series moved to each
    expiry (else when it was due to). A rollover counts once its fills are
    logged: one the run stopped in the middle of is left out, like an intent's execution, so it is due
    again, and reconciliation finds what the venue holds."""
    s, rolled = create(config, front, rolls), None
    for entry in logged:
        match entry:
            case Stepped(record=record):
                s = replace(s, bars=s.bars.stepped(record.bar))
            case Executed(held=held, units=units):
                s = replace(s, held=held, units=units)
            case RollPlanned():
                s = plan_roll(s, entry)
            case SessionChanged():
                s = change_session(s, entry)
            case Rolled():
                rolled = entry
            case RollFilled(held=held, units=units) if rolled is not None:
                due = next((roll.at for roll in s.rolls if roll.expiry == rolled.expiry), None)
                at = roll_times.get(rolled.expiry, due)
                s = replace(s, last_roll=None if at is None else LastRoll(s.front, at, rolled.gap))
                rolls_left = tuple(roll for roll in s.rolls if roll.expiry != rolled.expiry)
                s = replace(s, front=rolled.expiry, rolls=rolls_left, held=held, units=units)
                rolled = None
            case Halted(reason):
                s = replace(s, halted=reason)
            case Reset():
                s = replace(s, halted=None)
            case Place(id=id) | CheckMargin(id=id):
                s = replace(s, seq=max(s.seq, oms.basket_of(id)))
    return s


def conversation(facts: Iterable[Fact]) -> Iterable[tuple[protocol.Input, list[protocol.Output]]]:
    """What a resumed run tells a fresh strategy process after `hello`, and the reply each input must get:
    every stepped bar, triggering tick, execution and rollover, in order. Ticks that triggered nothing
    changed nothing, so leaving them out is exact. An intent or a rollover the run stopped executing is
    left out too (see `restore`)."""
    triggered = rolled = None
    for fact in facts:
        match fact:
            case Stepped(record=record):
                yield record.bar, [protocol.Stepped(record)]
            case Triggered():
                triggered = fact
            case Executed(id, fills) if triggered is not None:
                yield triggered.tick, [triggered.intent]
                yield protocol.Executed(id, fills), []
                triggered = None
            case Rolled():
                rolled = fact
            case RollFilled(fills) if rolled is not None:
                yield protocol.Roll(rolled.exit_price, rolled.entry_price, fills), []
                rolled = None


def run(s: State, event: Event, call: Callable[[protocol.Input], list[protocol.Output]]) -> tuple[State, list[Effect]]:
    """One step, with [call] answering the strategy inputs it yields."""
    steps = step(s, event)
    try:
        value = next(steps)
        while True:
            value = steps.send(call(value))
    except StopIteration as done:
        return done.value


def step(s: State, event: Event) -> Step:
    """[event] through the engine: yields each strategy input and is sent its reply (see `run`)."""
    match event:
        case Quote(time=t) | Index(time=t) | Clock(now=t):
            s = replace(s, now=max(s.now, t))
    match event:
        case Quote(time, instrument, bid, ask):
            s = replace(s, book=s.book.quote(time, instrument, bid, ask))
            contract = _contract(s)
            if contract is not None and instrument in s.config.model.instruments(contract):
                return (yield from _series_tick(s, time, contract))
            return s, []
        case Index(time, price):
            if cash_closed(s.config.bars.session, time) and s.book.index is not None:
                return s, []  # frozen but for a late print of the official close: the strike holds
            before = _contract(s)
            s, effects = _subscribe_wanted(replace(s, book=s.book.with_index(time, price)))
            contract = _contract(s)
            if contract is not None and contract != before:
                s, more = yield from _series_tick(s, time, contract)
                effects += more
            return s, effects
        case OrderUpdate():
            closed: list[Effect] = [Record(OrderClosed(event))] if event.closed else []
            s, effects = yield from _with_execution(s, lambda e: oms.on_update(e, s.book, s.now, event))
            return s, closed + effects
        case PlaceFailed():
            return (yield from _with_execution(s, lambda e: oms.on_place_failed(e, event)))
        case Margin():
            return (yield from _with_execution(s, lambda e: oms.on_margin(e, s.book, s.now, event)))
        case Positions(holdings):
            return _on_positions(s, holdings)
        case VenueStatus(connected):
            return _on_venue_status(s, connected)
        case HistoryReply():
            return (yield from _on_history(s, event))
        case Clock():
            return (yield from _on_clock(s))
    raise TypeError(f"not an event: {event!r}")


# The series and the gate ------------------------------------------------------

def _contract(s: State, expiry: str | None = None) -> Pair | None:
    return s.config.model.contract(s.book, expiry or s.front)


def _priced(s: State, expiry: str) -> tuple[float, Pair] | None:
    """The series price in [expiry]'s month now, and its contract."""
    contract = _contract(s, expiry)
    if contract is None:
        return None
    price = s.config.model.price(s.book, contract)
    return None if price is None else (price, contract)


def _quotes_fresh(s: State) -> bool:
    """Whether the series' contract, and the held one, were quoted within [stale_after]."""
    model, contract = s.config.model, _contract(s)
    if contract is None:
        return False
    watched = model.instruments(contract) + (model.instruments(s.held) if s.held else ())
    return s.book.fresh(watched, s.now, s.config.stale_after)


def _index_fresh(s: State) -> bool:
    """Whether the index is fresh. It picks the strike an entry opens; an exit needs only quotes. After the
    cash close it no longer moves, so what counts is that it was fresh then (ADR 0021)."""
    stops = cash_closes_at(s.config.bars.session, s.now)
    return min(s.now, stops) - s.book.index_time <= s.config.stale_after and s.book.index_time < stops


def _on_roll_day(s: State) -> bool:
    """Whether the next rollover's day has come and the series hasn't moved yet."""
    return bool(s.rolls) and day_of(s.now) >= day_of(s.rolls[0].at)


def _gate(s: State) -> Gate:
    """Closed unless trading in session, with the venue connected, fresh quotes and the venue's positions
    agreeing with the book; exits only while halted, the index is stale, or it is the rollover's day and the
    series hasn't moved: a position opened that day opens in the next month."""
    trading = (isinstance(s.phase, Trading) and in_session(s.config.bars.session, s.now) and s.venue_down is None
               and _quotes_fresh(s) and s.disagreeing_since is None)
    if not trading:
        return Gate.CLOSED
    if s.halted is not None or not _index_fresh(s) or _on_roll_day(s):
        return Gate.EXITS_ONLY
    return Gate.OPEN


def _subscribe_wanted(s: State) -> tuple[State, list[Effect]]:
    """Subscribe what the model wants for the front month and the next rollover's."""
    expiries = [s.front, *([s.rolls[0].expiry] if s.rolls else [])]
    wanted = s.config.model.wanted(s.book, expiries, s.held)
    new = tuple(dict.fromkeys(i for i in wanted if i not in s.subscribed))
    if not new:
        return s, []
    return replace(s, subscribed=s.subscribed | set(new)), [Subscribe(new)]


def _series_tick(s: State, time: float, contract: Pair) -> Step:
    price = s.config.model.price(s.book, contract)
    if price is None:
        return s, []
    return (yield from _on_tick(s, Tick(time, price, contract)))


def _on_tick(s: State, tick: Tick[Pair]) -> Step:
    if not isinstance(s.phase, Trading):
        return replace(s, bars=s.bars.hold(tick)), []  # `bars.ends` still says where the backfill starts
    bars, offered = s.bars.on_tick(tick)
    s = replace(s, bars=bars)
    return (yield from _offer(s)) if offered else (s, [])


def _offer(s: State) -> Step:
    """The open bar's latest tick to the strategy, if nothing is executing, the gate allows, and no rollover
    came after it."""
    tick, gate = s.bars.last, _gate(s)
    if tick is None or tick.contract is None or not isinstance(s.execution, Idle) or gate is Gate.CLOSED:
        return s, []
    offered = protocol.Tick(tick.price, exits_only=gate is Gate.EXITS_ONLY)
    match (yield offered):
        case []:
            return s, []
        case [protocol.Intent() as intent]:
            return (yield from _trade(s, offered, intent, tick.contract))
        case reply:
            raise ProtocolError(f"a tick's reply: {reply!r}")


# Execution --------------------------------------------------------------------

def _units(lots: float, lot_size: float) -> int:
    return math.floor(lots * lot_size + 0.5)


def _trade(s: State, offered: protocol.Tick, intent: protocol.Intent, at: Pair) -> Step:
    """Close the held contract first, then open [at], the contract of the tick that triggered."""
    effects: list[Effect] = [Record(Triggered(offered, intent))]
    model, wanted = s.config.model, _units(intent.lots, s.config.lot_size)
    closing = min(abs(s.units), wanted) if s.units * intent.side.sign < 0 else 0  # against the position
    opening = wanted - closing
    if closing and s.held is None:
        s, more = yield from _finish(s, Ticket(intent, ()), (), "position without a held pair")
        return s, effects + more
    baskets = []
    if closing and s.held is not None:
        baskets.append(model.basket(s.held, intent.side, closing, opens=False))
    if opening:
        baskets.append(model.basket(at, intent.side, opening, opens=True))
    ticket = Ticket(intent, (SeriesOrder(intent.id, intent.side, intent.trigger_price),) * len(baskets))
    s, more = yield from _execute(s, tuple(baskets), ticket)
    return s, effects + more


def _execute(s: State, baskets: tuple[Basket, ...], ticket: Ticket) -> Step:
    if not baskets:
        return (yield from _finish(s, ticket, (), None))
    config = s.config
    rates, lot_size = config.rates, config.lot_size

    def fee(side: Side, price: float, units: int) -> float:
        return 0.0 if rates is None else fees.option_leg_fee(rates, side, price, units / lot_size, lot_size)

    started = oms.start(baskets, s.book, s.now, seq=s.seq + 1, policy=config.execution, tick=config.tick, fee=fee,
                        closes_at=closes_at(config.bars.session, s.now))
    return (yield from _settle(s, ticket, started))


def _with_execution(s: State, handle: Callable[[oms.Execution], oms.Step]) -> Step:
    """Hand the execution in flight, if any, to [handle]."""
    if not isinstance(s.execution, Executing):
        return s, []
    return (yield from _settle(s, s.execution.ticket, handle(s.execution.execution)))


def _settle(s: State, ticket: Ticket, oms_step: oms.Step) -> Step:
    execution, commands, status = oms_step
    effects: list[Effect] = list(commands)
    s = replace(s, seq=execution.seq)
    match status:
        case oms.Running(alert):
            if alert is not None:  # an exit goes on where an entry would halt (ADR 0017)
                order = ticket.orders[len(execution.done)].id
                effects.append(Alert(f"exit not filled, still trying: {alert} on {order}"))
            return replace(s, execution=Executing(execution, ticket)), effects
        case oms.Done(fills):
            s, more = yield from _finish(replace(s, execution=Idle()), ticket, fills, None)
        case oms.Closed(fills):
            # what didn't fill is let go: a stop still crossed at the next open fires again
            s, more = yield from _finish(replace(s, execution=Idle()), ticket, fills, None)
            more = [Alert("market closed before the order filled: a stop still crossed fires at the open"), *more]
        case oms.Failed(reason, fills):
            # the venue may now hold what the book doesn't: no exit until its positions agree again
            s = replace(s, execution=Idle(), disagreeing_since=s.now)
            failed = ticket.orders[len(fills) - 1].id
            s, more = yield from _finish(s, ticket, fills, f"{reason} on {failed}")
    return s, effects + more


def _finish(s: State, ticket: Ticket, done: Sequence[BasketFill], halt: str | None) -> Step:
    """Book the baskets' fills and tell the strategy (`Executed` or `Roll`); then offer the latest tick
    again, or [halt]."""
    model, held, units, series, pairs = s.config.model, s.held, s.units, [], []
    for fill, order in zip(done, ticket.orders):
        if fill.matched == 0:
            continue
        series.append(protocol.Fill(order.id, order.side, model.fill_price(fill), order.trigger_price,
                                    fill.matched / s.config.lot_size, fill.fee))
        pairs.append(model.contract_of(fill.basket))
        units += order.side.sign * fill.matched
        if units == 0:
            held = None
        elif fill.basket.opens:
            held = pairs[-1]
    s, fills, pairs = replace(s, held=held, units=units), tuple(series), tuple(pairs)
    fact: Fact
    match ticket.answers:
        case protocol.Intent(id=id):
            fact, reply = Executed(id, fills, pairs, held, units), (yield protocol.Executed(id, fills))
        case Rolled(_, exit_price, entry_price):
            fact, reply = RollFilled(fills, pairs, held, units), (yield protocol.Roll(exit_price, entry_price, fills))
    if reply:
        raise ProtocolError(f"an execution's reply: {reply!r}")
    effects: list[Effect] = [Record(fact)]
    if halt is not None:
        s, halted = _halt(s, halt)
        return s, effects + halted
    if done:
        effects.append(RequestPositions())
    s, more = yield from _offer(s)
    return s, effects + more


def _halt(s: State, reason: str) -> tuple[State, list[Effect]]:
    return replace(s, halted=reason, execution=Idle()), [Record(Halted(reason)), Alert(f"halted: {reason}")]


# Bars and rollovers -----------------------------------------------------------

def _step_bar(s: State, kind: str, bar: Bar) -> Step:
    """Step the strategy with [bar], and check its ledger against the book (rule 10)."""
    match (yield bar):
        case [protocol.Stepped(record)]:
            pass
        case reply:
            raise ProtocolError(f"a bar's reply: {reply!r}")
    s = replace(s, bars=s.bars.stepped(bar))
    effects: list[Effect] = [Record(Stepped(kind, record))]
    if round(record.ledger.lots * s.config.lot_size) != s.units and s.halted is None:
        s, halt = _halt(s, "ledger and book disagree")
        effects += halt
    return s, effects


def _roll_quotes(s: State, roll: Roll) -> tuple[tuple[float, Pair], tuple[float, Pair]] | str:
    """Both months' prices and contracts for [roll], or why it can't execute now: both priced from fresh
    quotes (the held pair's too), the index fresh, and the venue connected."""
    old, new = _priced(s, s.front), _priced(s, roll.expiry)
    if old is None or new is None:
        return "no quotes for both months"
    if not (_quotes_fresh(s) and s.book.fresh(s.config.model.instruments(new[1]), s.now, s.config.stale_after)):
        return "stale quotes"
    if not _index_fresh(s):
        return "stale index"
    if s.venue_down is not None:
        return "the venue is disconnected"
    return (old, new) if s.disagreeing_since is None else "positions disagree"


def _roll_due(s: State, roll: Roll) -> bool:
    """Due once it can execute, or when halted (to skip it), or at its deadline (to halt). A flat run doesn't
    wait for its time, only for its day's open to settle."""
    if not in_session(s.config.bars.session, s.now):
        return False
    if s.now < roll.at:
        early = _on_roll_day(s) and open_for(s.config.bars.session, s.now) >= SETTLED_AFTER
        return early and s.units == 0 and s.halted is None and not isinstance(_roll_quotes(s, roll), str)
    return s.halted is not None or s.now >= roll.deadline or not isinstance(_roll_quotes(s, roll), str)


def _start_roll(s: State, roll: Roll) -> Step:
    """Move the series to the next month at the gap between the two months' prices, then close the held
    contract and reopen the position in the next month's."""
    s = replace(s, rolls=s.rolls[1:])
    if s.halted is not None:
        return s, [Alert(f"roll to {roll.expiry} skipped: halted")]
    quotes = _roll_quotes(s, roll)
    if isinstance(quotes, str):
        return _halt(s, f"roll to {roll.expiry}: {quotes}")
    (exit_price, _), (entry_price, entry) = quotes
    rolled = Rolled(roll.expiry, exit_price, entry_price)
    s = replace(s, front=roll.expiry, bars=s.bars.shift(rolled.gap))
    if s.held is None or s.units == 0:
        baskets, ticket = (), Ticket(rolled, ())
    else:
        side, size, model = (Side.BUY if s.units > 0 else Side.SELL), abs(s.units), s.config.model
        baskets = (model.basket(s.held, side.opposite, size, opens=False),
                   model.basket(entry, side, size, opens=True))
        ticket = Ticket(rolled, (SeriesOrder(SQUAREOFF, side.opposite, exit_price),
                                 SeriesOrder(REENTRY, side, entry_price)))
    s, effects = yield from _execute(s, baskets, ticket)
    return s, [Record(rolled), *effects]


def _run_due(s: State) -> Step:
    """Rollovers and bars that are due, while nothing executes."""
    effects: list[Effect] = []
    while isinstance(s.execution, Idle) and isinstance(s.phase, Trading):
        if s.rolls and _roll_due(s, s.rolls[0]):
            s, more = yield from _start_roll(s, s.rolls[0])
        elif s.bars.due(s.now):
            bars, bar, held_back = s.bars.close()
            s, more = yield from _step_bar(replace(s, bars=bars), "live", bar)
            for tick in held_back:
                s, again = yield from _on_tick(s, tick)
                more += again
        else:
            break
        effects += more
    return s, effects


# The clock, the venue and the start -------------------------------------------

def _on_clock(s: State) -> Step:
    """At the start, the position check and then the catch-up; after it, [_keep_watch]."""
    match s.phase:
        case Starting(fresh, PositionCheck.UNASKED):
            asked = replace(s, phase=Starting(fresh, PositionCheck.ASKED), positions_asked_at=s.now)
            return asked, [RequestPositions()]
        case Starting(_, PositionCheck.ASKED) if s.now >= s.positions_asked_at + RECHECK_EVERY:
            return replace(s, positions_asked_at=s.now), [RequestPositions()]  # unanswered: the call failed
        case Starting(fresh, PositionCheck.CHECKED):
            if fresh or s.bars.ends == -math.inf:
                return _catch_up(s, None)
            return _backfill(s)
    return (yield from _keep_watch(s))


def _keep_watch(s: State) -> Step:
    """The execution's timeouts, the market data's staleness, the positions' recheck, and what is due."""
    s, effects = yield from _with_execution(s, lambda e: oms.on_clock(e, s.book, s.now))
    s, more = _watch_staleness(s)
    effects += more
    s, more = _watch_venue(s)
    effects += more
    s, more = _recheck_positions(s)
    effects += more
    s, more = yield from _run_due(s)
    return s, effects + more


def _watch_staleness(s: State) -> tuple[State, list[Effect]]:
    """Trading stops as soon as quotes are stale, and entries as soon as the index is; the operator hears of
    it only once it has stayed so for [stale_after], in session. Then the feed is asked to reconnect, and
    every [RECONNECT_EVERY] while it stays so: a market-data connection can die without the broker's SDK
    noticing (three times on 10 and 11 Dec, back within seconds of a reconnect), or stop retrying."""
    active = in_session(s.config.bars.session, s.now) and isinstance(s.phase, Trading)
    frozen = cash_closed(s.config.bars.session, s.now) and _quotes_fresh(s)  # no reconnect moves the index then
    match active, _stale_data(s), s.stale:
        case False, _, _:
            return replace(s, stale=None), []
        case True, None, Stale(alerted=alerted):
            return replace(s, stale=None), [Alert("resumed: market data fresh")] if alerted else []
        case True, str(), None:
            return replace(s, stale=Stale(s.now)), []
        case True, str() as stale, Stale(since, False) as was if s.now - since >= s.config.stale_after:
            return (replace(s, stale=replace(was, alerted=True, reconnected=s.now)),
                    [Alert(stale), *([] if frozen else [Reconnect()])])
        case True, str(), Stale(since, True, float(last)) as was if s.now - last >= RECONNECT_EVERY and not frozen:
            return (replace(s, stale=replace(was, reconnected=s.now)),
                    [Reconnect(), Alert(f"reconnecting market data: stale for {s.now - since:.0f} s")])
    return s, []


def _watch_venue(s: State) -> tuple[State, list[Effect]]:
    """While the venue's order updates are down in session, ask it every [RECONNECT_EVERY] to connect them
    again: the SDK retries for about 4½ minutes and then never again (11 Dec, with Wi-Fi down for nearly 7)."""
    down = s.venue_down
    active = in_session(s.config.bars.session, s.now) and isinstance(s.phase, Trading)
    if down is None or not active or s.now - (down.reconnected or down.since) < RECONNECT_EVERY:
        return s, []
    return (replace(s, venue_down=replace(down, reconnected=s.now)),
            [ReconnectVenue(), Alert(f"reconnecting order updates: down for {s.now - down.since:.0f} s")])


def _stale_data(s: State) -> str | None:
    """What stale market data stops, as the operator hears it; None while it is fresh."""
    if not _quotes_fresh(s):
        return "paused: stale quotes"
    if not _index_fresh(s):
        return "exits only: stale index"
    return None


def _recheck_positions(s: State) -> tuple[State, list[Effect]]:
    """While the venue's positions disagree with the book, ask again every [RECHECK_EVERY] seconds: a reply
    that lagged a fill must not block exits for good."""
    due = s.now >= s.positions_asked_at + RECHECK_EVERY
    if s.disagreeing_since is None or not isinstance(s.execution, Idle) or not due:
        return s, []
    return replace(s, positions_asked_at=s.now), [RequestPositions()]


def _reconcile(s: State, holdings: Sequence[Holding]) -> tuple[State, list[Effect]]:
    """The venue's positions must be what the book holds. Right after a fill they may lag it, so positions
    that disagree pause trading and are asked for again; they halt it once they have disagreed for
    [MISMATCH_GRACE]."""
    if not isinstance(s.execution, Idle):
        return s, []
    got = {h.instrument: h.qty for h in holdings if h.qty != 0}
    if got == s.config.model.holdings(s.held, s.units):
        return replace(s, disagreeing_since=None), []
    if s.disagreeing_since is None:
        return (replace(s, disagreeing_since=s.now),
                [Info("the venue's positions disagree with the book: asking again")])
    if s.halted is None and s.now - s.disagreeing_since >= MISMATCH_GRACE:
        return _halt(s, "reconciliation mismatch")
    return s, []


def _on_positions(s: State, holdings: Sequence[Holding]) -> tuple[State, list[Effect]]:
    match s.phase:
        case Starting(fresh=True):
            if any(h.qty for h in holdings):
                return s, [Refuse("the account holds a position: a fresh start needs the account flat")]
            return replace(s, phase=Starting(True, PositionCheck.CHECKED)), []
        case Starting(fresh=False):
            s, effects = _reconcile(s, holdings)
            return replace(s, phase=Starting(False, PositionCheck.CHECKED)), effects
    return _reconcile(s, holdings)


def _on_venue_status(s: State, connected: bool) -> tuple[State, list[Effect]]:
    if connected == (s.venue_down is None):
        return s, []
    if not connected:
        return replace(s, venue_down=Stale(s.now)), [Alert("paused: venue disconnected")]
    return replace(s, venue_down=None), [Alert("resumed: venue connected"), RequestPositions()]


# Catching up ------------------------------------------------------------------

def _catch_up(s: State, last: float | None) -> tuple[State, list[Effect]]:
    config = s.config
    catch_up, request = config.model.catch_up(s.front, s.now, last, bars=config.bars, rolls=config.rolls,
                                              sessions=config.warmup_sessions, last_roll=s.last_roll)
    return replace(s, phase=CatchingUp(catch_up)), [FetchHistory(request)]


def _trading(s: State) -> State:
    """Caught up: the ticks that came meanwhile go into the bars, and the next one may trigger."""
    since = s.phase.catch_up.until if isinstance(s.phase, CatchingUp) else s.bars.ends
    return replace(s, phase=Trading(), bars=s.bars.release(since))


def _backfill(s: State) -> tuple[State, list[Effect]]:
    """The bars a resumed run missed and its open bar so far, across a rollover the run made. One in the gap
    that the log doesn't hold refuses: the log is in the old month's terms. A last bar cut at the cash close on
    a day F&O traded past it (a run's bars before they took F&O's hours, 21 Dec 2026) stands for that day's
    last: the minutes after it make no short bar."""
    config, since = s.config, s.bars.ends
    if since > -math.inf and since == cash_closes_at(config.bars.session, since - 1):
        since = closes_at(config.bars.session, since - 1)
        s = replace(s, bars=replace(s.bars, ends=since))
    mid_bar = in_session(config.bars.session, s.now) and last_bar_end(60, s.now) > since
    if session_last_bar_end(config.bars.session, config.bars.seconds, s.now) <= since and not mid_bar:
        return _trading(s), []
    if s.last_roll is None and since < config.rolls.time(previous_monthly(s.front)) <= s.now:
        return s, [Refuse("a rollover fell while the run was stopped, so its missed bars can't be backfilled: "
                          "start fresh")]
    return _catch_up(s, since)


def _on_history(s: State, reply: HistoryReply) -> Step:
    if not isinstance(s.phase, CatchingUp):
        return s, []
    catch_up = s.phase.catch_up
    match catch_up.on_reply(reply):
        case history.Next(following, request):
            return replace(s, phase=CatchingUp(following)), [FetchHistory(request)]
        case history.Failed(reason):
            return s, [Refuse(reason)]
        case history.Done(bars, open_bar):
            effects: list[Effect] = []
            for bar in bars:
                s, more = yield from _step_bar(s, catch_up.kind, bar)
                effects += more
            s = _trading(s if open_bar is None else replace(s, bars=s.bars.seeded(open_bar)))
            if not catch_up.backfill:
                return s, effects + [Info(f"warmed up on {len(bars)} bars")]
            if bars:
                held = ", a position was held through them" if s.held else ""
                effects.append(Alert(f"backfilled {len(bars)} missed bars{held}"))
            return s, effects
    return s, []
