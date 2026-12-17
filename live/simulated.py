"""A simulated execution venue; `drive`, which runs the engine against it; and
`Simulated`, the same venue behind the `Venue` protocol, for a shell.

An order goes live [latency] seconds after it is placed and then fills
all-or-none, every leg at its touch, as soon as each leg's limit crosses: a
buy at or above the ask, a sell at or below the bid. A cancel closes an
unfilled order. The venue keeps the positions its fills make, so
reconciliation sees what a real venue would report. A value, fed the same
market data and clock as the engine. Tests and the differential check use it."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace

from live import engine, protocol
from live.broker import (Cancel, CheckMargin, Holding, LegFill, Margin, OrderLeg, OrderUpdate, Place, Positions,
                         Quote, RequestOrder, RequestPositions)
from live.engine import Clock, Effect, Event, State
from market.basket import Side
from market.book import Book
from market.instrument import Instrument


@dataclass(frozen=True, slots=True)
class Order:
    place: Place
    live_at: float


@dataclass(frozen=True, slots=True)
class SimulatedVenue:
    latency: float = 0.0
    margin_ok: bool = True
    book: Book = Book()
    orders: tuple[Order, ...] = ()
    positions: Mapping[Instrument, int] = field(default_factory=dict)
    now: float = -math.inf

    def observe(self, event: Event) -> tuple[SimulatedVenue, list[Event]]:
        """The venue's replies to the market data and clock it sees."""
        match event:
            case Quote(time, instrument, bid, ask):
                return replace(self, now=max(self.now, time), book=self.book.quote(time, instrument, bid, ask))._fill()
            case Clock(now):
                return replace(self, now=max(self.now, now))._fill()
        return self, []

    def command(self, command: Place | Cancel | CheckMargin | RequestOrder | RequestPositions
                ) -> tuple[SimulatedVenue, list[Event]]:
        match command:
            case Place():
                return replace(self, orders=(*self.orders, Order(command, self.now + self.latency)))._fill()
            case Cancel(id):
                if any(order.place.id == id for order in self.orders):
                    return (replace(self, orders=tuple(order for order in self.orders if order.place.id != id)),
                            [OrderUpdate(id, (), closed=True)])
                return self, []
            case CheckMargin(id):
                return self, [Margin(id, self.margin_ok)]
            case RequestOrder(id):  # an open order is unfilled; a closed one has said so already
                return self, [OrderUpdate(id, (), closed=False) for order in self.orders if order.place.id == id]
            case RequestPositions():
                held = sorted(self.positions.items(), key=lambda position: position[0].key())
                return self, [Positions(tuple(Holding(instrument, qty) for instrument, qty in held if qty))]
        return self, []

    def _touch(self, leg: OrderLeg) -> float | None:
        touch = self.book.executable(leg.instrument, leg.side)
        if touch is None or (leg.limit < touch if leg.side is Side.BUY else leg.limit > touch):
            return None
        return touch

    def _fill(self) -> tuple[SimulatedVenue, list[Event]]:
        waiting, updates, positions = [], [], dict(self.positions)
        for order in self.orders:
            legs = order.place.legs
            touches = [self._touch(leg) for leg in legs]
            if self.now < order.live_at or any(touch is None for touch in touches):
                waiting.append(order)
                continue
            fills = tuple(LegFill(leg.instrument, leg.qty, touch) for leg, touch in zip(legs, touches)
                          if touch is not None)
            updates.append(OrderUpdate(order.place.id, fills, closed=True))
            for leg in legs:
                positions[leg.instrument] = positions.get(leg.instrument, 0) + leg.side.sign * leg.qty
        return replace(self, orders=tuple(waiting), positions=positions), updates


type Call = Callable[[protocol.Input], list[protocol.Output]]


def drive(state: State, events: Iterable[Event], venue: SimulatedVenue, call: Call
          ) -> tuple[State, SimulatedVenue, list[Effect]]:
    """Feed [events] to the engine with [venue] answering its venue commands, the way the shell would,
    and [call] answering its strategy inputs. Each event is seen by the venue, then stepped through the
    engine; the effects are carried out in order, and what the venue answers is delivered as soon as it
    occurs. Returns the final engine and venue, and every effect in order."""
    effects: list[Effect] = []

    def deliver(event: Event) -> None:
        nonlocal state, venue
        venue, replies = venue.observe(event)
        state, fx = engine.run(state, event, call)
        for effect in fx:
            effects.append(effect)
            if isinstance(effect, (Place, Cancel, CheckMargin, RequestOrder, RequestPositions)):
                venue, answers = venue.command(effect)
                for answer in answers:
                    deliver(answer)
        for reply in replies:
            deliver(reply)

    for event in events:
        deliver(event)
    return state, venue, effects


class Simulated:
    """`SimulatedVenue` as a `Venue`. It sees the market data a test's feed emits through `observe`, and emits
    the order updates that makes, and those its commands make."""

    def __init__(self, latency: float = 0.0, margin_ok: bool = True):
        self.venue = SimulatedVenue(latency=latency, margin_ok=margin_ok)
        self.emit: Callable[[Event], None] = lambda _: None

    def _apply(self, step: tuple[SimulatedVenue, list[Event]]) -> list[Event]:
        self.venue, replies = step
        return replies

    def start(self, emit: Callable[[Event], None]) -> None:
        self.emit = emit

    def observe(self, event: Event) -> None:
        for reply in self._apply(self.venue.observe(event)):
            self.emit(reply)

    def place(self, order: Place) -> None:
        for reply in self._apply(self.venue.command(order)):
            self.emit(reply)

    def cancel(self, id: str) -> None:
        for reply in self._apply(self.venue.command(Cancel(id))):
            self.emit(reply)

    def request_order(self, id: str) -> None:
        for reply in self._apply(self.venue.command(RequestOrder(id))):
            self.emit(reply)

    def margin_ok(self, order: CheckMargin) -> bool:
        return self.venue.margin_ok

    def positions(self) -> Positions:
        (positions,) = self._apply(self.venue.command(RequestPositions()))
        return positions

    def reconnect(self) -> None:
        pass  # never disconnected

    def close(self) -> None:
        pass
