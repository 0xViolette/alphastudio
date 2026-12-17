"""Order management: executing a ticket, an ordered list of baskets, at the
execution venue, one basket after the other.

A basket that opens a position is margin-checked first; a refused check is
asked again for a few seconds, since the margin a closing basket frees takes
a moment to come back. Its legs go out as one multi-leg LIMIT order, each
leg's limit a few points past its touch (see `Policy`); an unfilled order is
cancelled after a timeout and repriced, each next order of the basket with
twice the room. If the legs end up filled unequally, an order for the lagging
legs brings them level before the rest is repriced together. A cancel the
venue hasn't confirmed a further timeout later may mean the order's updates
were lost, so the venue is asked where the order stands.

A basket fails on a cancel still unconfirmed after that, a margin check still
refused, an order that failed to send (it may be at the broker anyway, so
another could double the position), or a fill the basket can't have had (more
than a leg's quantity, or a closed order's fill without a price). An opening
basket also fails on running out of reprices or completions, an order the
broker rejected, or a leg with no touch. A closing basket doesn't (ADR 0017):
an exit left undone leaves a position without its stop. Past its budget it
goes on at the last reprice's room, and after a rejection or a missing touch
it tries again a timeout later, until it fills or the market closes. A
rejection starts its room over, since a limit too far past the touch may be
what was refused (Nubra's aggressor check, NSE's price band on a cheap leg).
The first time it goes on, it raises an alert. A failed basket ends the
ticket. Nothing is sent once the market has closed: the ticket ends with what
filled (`Closed`), and fails only if the basket's legs are unequal, since one
leg can't be held as a position.

Knows nothing about strategies, instrument models or brokers. A value: every
transition returns the next execution, the commands for the venue, and where
the ticket stands. Order ids are the basket's sequence number and a count,
e.g. e3.2."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace

from live.broker import Cancel, CheckMargin, LegFill, Margin, OrderLeg, OrderUpdate, Place, PlaceFailed, RequestOrder
from market.basket import Basket, BasketFill, Leg, Side
from market.book import Book
from market.instrument import Instrument

type Fee = Callable[[Side, float, int], float]  # a leg's side, average price and units → rupees
type Command = Place | Cancel | CheckMargin | RequestOrder

MARGIN_RECHECK_EVERY = 0.5  # seconds between the asks of a refused margin check


@dataclass(frozen=True, slots=True)
class Policy:
    """How a basket's orders are priced and chased. A limit is a cap, not the price paid: the order fills at
    the best prices the book has up to it (8 Dec UAT: always at the market, the cap untouched). A stop fires
    in a moving market, so the cap must cover how far the price moves before the order reaches the exchange.
    A synthetic's net price moves with the index point for point, whatever the premium, so the room is in
    points: [room] past each leg's touch, twice that on a pair's net price. On 7 Dec the ATM pair's net
    moved against an order by more than 5 points within 2 s less than 1 time in 100. Each next order of a
    basket doubles the room, so a market that runs away is caught within a few orders, not chased."""

    room: float = 5.0  # points past each leg's touch: 5, 10, 20 (9 Dec: 2.5 missed on a fast move)
    timeout: float = 3.0  # seconds before an unfilled order is cancelled (UAT answered within 2 s)
    max_reprices: int = 2  # an opening basket's; a closing basket goes on at the last one's room
    max_completions: int = 3
    margin_wait: float = 3.0  # seconds a refused margin check is asked again


@dataclass(frozen=True, slots=True)
class AwaitingMargin:
    id: str
    asked_at: float
    since: float  # the basket's first check
    refused: bool = False  # the last answer was no: ask again at the next clock tick


@dataclass(frozen=True, slots=True)
class Working:
    id: str
    placed_at: float
    cancelling: bool = False
    asked: bool = False  # the cancel went unconfirmed, and the venue was asked where the order stands
    reported: Mapping[Instrument, LegFill] = field(default_factory=dict)  # the venue's fills so far


@dataclass(frozen=True, slots=True)
class BetweenOrders:
    pass


@dataclass(frozen=True, slots=True)
class Retrying:
    """A closing basket's next order waits for [at]: its last was rejected, or a leg had no touch."""
    at: float


@dataclass(frozen=True, slots=True)
class Running:
    alert: str | None = None  # why a closing basket goes on past where an opening one would fail


@dataclass(frozen=True, slots=True)
class Done:
    fills: tuple[BasketFill, ...]  # one per basket, in order


@dataclass(frozen=True, slots=True)
class Closed:
    """The market closed before the ticket was done; every basket's legs are level."""

    fills: tuple[BasketFill, ...]  # the finished baskets', then the current one's


@dataclass(frozen=True, slots=True)
class Failed:
    reason: str
    fills: tuple[BasketFill, ...]  # the finished baskets', then the failed one's


type Status = Running | Done | Closed | Failed


@dataclass(frozen=True, slots=True)
class Execution:
    policy: Policy
    tick: float
    fee: Fee
    seq: int  # the current basket's
    fill: BasketFill  # the current basket's, so far
    queue: tuple[Basket, ...] = ()  # the baskets after it
    done: tuple[BasketFill, ...] = ()
    phase: AwaitingMargin | Working | BetweenOrders | Retrying = BetweenOrders()
    ids: int = 0  # order ids handed out for the current basket
    orders: int = 0  # orders for the whole of the current basket
    completions: int = 0
    closes_at: float = math.inf  # the market's close: no order is sent at or after it
    persisting: bool = False  # a closing basket that went on where an opening one would have failed

    @property
    def basket(self) -> Basket:
        return self.fill.basket


type Step = tuple[Execution, tuple[Command, ...], Status]

RUNNING = Running()


def start(
    baskets: tuple[Basket, ...],
    book: Book,
    now: float,
    *,
    seq: int,
    policy: Policy,
    tick: float,
    fee: Fee,
    closes_at: float = math.inf,
) -> Step:
    """Execute [baskets] in order; the first one's order ids use [seq], each next basket's one more."""
    first, *rest = baskets
    e = Execution(policy, tick, fee, seq, BasketFill.empty(first), tuple(rest), closes_at=closes_at)
    return _begin(e, book, now)


def on_update(e: Execution, book: Book, now: float, update: OrderUpdate) -> Step:
    """The venue's fills are cumulative per order; fees are charged per order and leg once it closes."""
    working = e.phase
    if not (isinstance(working, Working) and working.id == update.id):
        return e, (), RUNNING
    fill, reported, priceless = _count_fills(e.fill, working.reported, update)
    if (priceless and update.closed) or any(q > leg.qty for q, leg in zip(fill.filled, e.basket.legs)):
        return _fail(
            replace(e, fill=fill),
            f"the venue reported an impossible fill on {update.id}",
            () if update.closed else (Cancel(working.id),),
        )
    if not update.closed:
        return replace(e, fill=fill, phase=replace(working, reported=reported)), (), RUNNING
    e = replace(e, fill=_charge_fees(fill, reported, e.fee), phase=BetweenOrders())
    if update.rejected:
        reason = f"{update.id} rejected" + (f" ({update.reason})" if update.reason else "")
        if e.basket.opens:
            return _fail(e, reason)
        return _retry(replace(e, orders=0, completions=0), now, reason)  # its room starts over
    return _advance(e, book, now)


def on_margin(e: Execution, book: Book, now: float, margin: Margin) -> Step:
    awaiting = e.phase
    if not (isinstance(awaiting, AwaitingMargin) and awaiting.id == margin.id):
        return e, (), RUNNING
    if not margin.ok and now - awaiting.since < e.policy.margin_wait:
        return replace(e, phase=replace(awaiting, refused=True)), (), RUNNING
    e = replace(e, phase=BetweenOrders())
    return _advance(e, book, now) if margin.ok else _fail(e, "margin check failed")


def on_place_failed(e: Execution, failed: PlaceFailed) -> Step:
    working = e.phase
    if not (isinstance(working, Working) and working.id == failed.id):
        return e, (), RUNNING
    return _fail(e, f"sending {failed.id} failed")


def on_clock(e: Execution, book: Book, now: float) -> Step:
    timeout = e.policy.timeout
    match e.phase:
        case Retrying(at) if now >= at:
            return _advance(replace(e, phase=BetweenOrders()), book, now)
        case AwaitingMargin(refused=True) as awaiting if now - awaiting.asked_at >= MARGIN_RECHECK_EVERY:
            asking = AwaitingMargin(awaiting.id, now, awaiting.since)
            return replace(e, phase=asking), (_check_margin(e, awaiting.id),), RUNNING
        case AwaitingMargin(refused=False, asked_at=asked) if now - asked >= timeout:
            return _fail(e, "margin check timed out")
        case Working(cancelling=True, asked=False) as working if now - working.placed_at >= 2 * timeout:
            # the venue never confirmed the cancel: its updates may have been lost, so ask where it stands
            return replace(e, phase=replace(working, asked=True)), (RequestOrder(working.id),), RUNNING
        case Working(cancelling=True, asked=True) as working if now - working.placed_at >= 3 * timeout:
            # still unconfirmed: give up, and send the cancel once more
            return _fail(e, "cancel unconfirmed", (Cancel(working.id),))
        case Working(cancelling=False) as working if now - working.placed_at >= timeout:
            return replace(e, phase=replace(working, cancelling=True)), (Cancel(working.id),), RUNNING
    return e, (), RUNNING


def _count_fills(
    fill: BasketFill, reported: Mapping[Instrument, LegFill], update: OrderUpdate
) -> tuple[BasketFill, dict[Instrument, LegFill], bool]:
    """[fill] with what [update] adds to the order's fills [reported] so far, those fills after it, and
    whether a leg reported a fill without its price, which counts once the price comes."""
    leg_index = {leg.instrument: k for k, leg in enumerate(fill.basket.legs)}
    filled, values, reported = list(fill.filled), list(fill.values), dict(reported)
    priceless = [leg_fill for leg_fill in update.fills if leg_fill.filled and leg_fill.avg_price <= 0]
    for leg_fill in update.fills:
        k = leg_index.get(leg_fill.instrument)
        if k is None or leg_fill in priceless:
            continue
        before = reported.get(leg_fill.instrument)
        filled_before, value_before = (before.filled, before.filled * before.avg_price) if before else (0, 0.0)
        filled[k] += leg_fill.filled - filled_before
        values[k] = values[k] + leg_fill.filled * leg_fill.avg_price - value_before
        reported[leg_fill.instrument] = leg_fill
    return replace(fill, filled=tuple(filled), values=tuple(values)), reported, bool(priceless)


def _charge_fees(fill: BasketFill, reported: Mapping[Instrument, LegFill], fee: Fee) -> BasketFill:
    """[fill] with the fees on a closed order's legs, [reported] its fills."""
    leg_index = {leg.instrument: k for k, leg in enumerate(fill.basket.legs)}
    fees = list(fill.fees)
    for instrument, leg_fill in reported.items():
        if leg_fill.filled:
            k = leg_index[instrument]
            fees[k] += fee(fill.basket.legs[k].side, leg_fill.avg_price, leg_fill.filled)
    return replace(fill, fees=tuple(fees))


def _next_id(e: Execution) -> tuple[str, Execution]:
    return f"e{e.seq}.{e.ids + 1}", replace(e, ids=e.ids + 1)


def basket_of(id: str) -> int:
    """The basket an order or margin check id belongs to: 3 for e3.2."""
    return int(id[1:].split(".")[0])


def _check_margin(e: Execution, id: str) -> CheckMargin:
    return CheckMargin(id, tuple(OrderLeg(leg.instrument, leg.side, leg.qty, 0.0) for leg in e.basket.legs))


def _fail(e: Execution, reason: str, commands: tuple[Command, ...] = ()) -> Step:
    return e, commands, Failed(reason, (*e.done, e.fill))


def _persist(e: Execution, reason: str) -> tuple[Execution, Running]:
    """A closing basket goes on where an opening one would fail; the first time, it alerts [reason]."""
    return (e, RUNNING) if e.persisting else (replace(e, persisting=True), Running(reason))


def _retry(e: Execution, now: float, reason: str) -> Step:
    """A closing basket's next order, a timeout from [now]."""
    e, status = _persist(replace(e, phase=Retrying(now + e.policy.timeout)), reason)
    return e, (), status


def _begin(e: Execution, book: Book, now: float) -> Step:
    if not e.basket.opens:
        return _advance(e, book, now)
    id, e = _next_id(e)
    return replace(e, phase=AwaitingMargin(id, now, now)), (_check_margin(e, id),), RUNNING


def _advance(e: Execution, book: Book, now: float) -> Step:
    """The next order the basket needs, or the next basket, or the end; at the close, the end."""
    legs = e.basket.legs
    missing = [leg.qty - f for leg, f in zip(legs, e.fill.filled)]
    least = min(missing)
    level, complete = all(m == least for m in missing), all(m == 0 for m in missing)
    if complete and not e.queue:
        done = (*e.done, e.fill)
        return replace(e, done=done), (), Done(done)
    if now >= e.closes_at:
        return (e, (), Closed((*e.done, e.fill))) if level else _fail(e, "the market closed with the legs unequal")
    if complete:
        following, *rest = e.queue
        return _begin(
            Execution(
                e.policy,
                e.tick,
                e.fee,
                e.seq + 1,
                BasketFill.empty(following),
                tuple(rest),
                (*e.done, e.fill),
                closes_at=e.closes_at,
            ),
            book,
            now,
        )
    if level:
        e, reason = replace(e, orders=e.orders + 1), "reprices exhausted"
        spent = e.orders > 1 + e.policy.max_reprices
        wanted = list(zip(legs, missing))
    else:
        e, reason = replace(e, completions=e.completions + 1), "leg completion exhausted"
        spent = e.completions > e.policy.max_completions
        wanted = [(leg, m - least) for leg, m in zip(legs, missing) if m > least]
    if not spent:
        return _place(e, book, now, wanted)
    if e.basket.opens:
        return _fail(e, reason)
    e, status = _persist(e, reason)
    e, commands, _ = _place(e, book, now, wanted)  # running: a closing basket's order, or its retry
    return e, commands, status


def _place(e: Execution, book: Book, now: float, legs: list[tuple[Leg, int]]) -> Step:
    """One order for [legs], each leg's limit past its touch by the policy's room, doubled for every order
    the basket sent before; a closing basket's no more than its last reprice's, since it goes on past
    them. A sell is never below one tick."""
    widen = 2 ** (e.orders + e.completions - 1)
    if not e.basket.opens:
        widen = min(widen, 2 ** e.policy.max_reprices)
    order = []
    for leg, qty in legs:
        touch = book.executable(leg.instrument, leg.side)
        if touch is None:
            missing = leg.instrument
            reason = f"no touch for {missing.expiry} {missing.strike} {missing.right}"
            return _fail(e, reason) if e.basket.opens else _retry(e, now, reason)
        room = e.policy.room * widen
        limit = touch + room if leg.side is Side.BUY else max(e.tick, touch - room)
        order.append(OrderLeg(leg.instrument, leg.side, qty, limit))
    id, e = _next_id(e)
    return replace(e, phase=Working(id, now)), (Place(id, tuple(order)),), RUNNING
