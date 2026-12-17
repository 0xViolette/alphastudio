"""What a broker implements, and the broker-neutral messages.

A broker is a `Feed` (market data and history) and a `Venue` (orders and
positions). Both emit their events from their own threads; everything else is
a plain call from the run's one loop. Adding a broker is implementing these
two against its API, and nothing else.

Market data and venue replies are what they emit or return; the commands are
what the engine gives the shell, which turns each into a call."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from market.basket import Side
from market.history import HistoryReply, HistoryRequest
from market.instrument import Instrument

# Market data -----------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Market:
    """The broker's facts about the market."""
    expiries: tuple[str, ...]  # every option expiry it lists, YYYYMMDD
    lot_size: float
    tick: float


@dataclass(frozen=True, slots=True)
class Index:
    time: float
    price: float


@dataclass(frozen=True, slots=True)
class Quote:
    time: float
    instrument: Instrument
    bid: float | None
    ask: float | None


# Venue replies ---------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class LegFill:
    """How much of one leg of an order has filled so far, and at what average price."""
    instrument: Instrument
    filled: int
    avg_price: float


@dataclass(frozen=True, slots=True)
class OrderUpdate:
    """The state of an order. Once [closed] (filled, cancelled or rejected) no more fills follow; a
    [rejected] one the broker refused, which another price won't change."""
    id: str
    fills: tuple[LegFill, ...]
    closed: bool
    rejected: bool = False
    broker_id: int | None = None  # the broker's own details, kept in the log for readers
    status: str | None = None
    reason: str | None = None
    received_at: float | None = None  # the broker's clock: when it took the order, sent it to the exchange
    sent_at: float | None = None  # and saw it filled, in seconds; for latency, read only by people
    filled_at: float | None = None


@dataclass(frozen=True, slots=True)
class PlaceFailed:
    """Sending an order raised. The broker may still have it (the answer was lost), so it is never sent
    again: the execution fails and the positions decide."""
    id: str
    reason: str


@dataclass(frozen=True, slots=True)
class Margin:
    id: str
    ok: bool


@dataclass(frozen=True, slots=True)
class Holding:
    instrument: Instrument
    qty: int  # negative when short


@dataclass(frozen=True, slots=True)
class Positions:
    """The venue's net quantity per leg."""
    holdings: tuple[Holding, ...]


@dataclass(frozen=True, slots=True)
class VenueStatus:
    """The venue's order connection went up or down."""
    connected: bool


# Commands --------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class OrderLeg:
    """One leg of an order: [qty] in units (not lots), [limit] the leg's price."""
    instrument: Instrument
    side: Side
    qty: int
    limit: float


@dataclass(frozen=True, slots=True)
class Place:
    """One multi-leg LIMIT order."""
    id: str
    legs: tuple[OrderLeg, ...]


@dataclass(frozen=True, slots=True)
class Cancel:
    id: str


@dataclass(frozen=True, slots=True)
class CheckMargin:
    """Whether the account has the margin for this order; answered by a `Margin`."""
    id: str
    legs: tuple[OrderLeg, ...]


@dataclass(frozen=True, slots=True)
class RequestOrder:
    """Where an order stands at the broker, asked when its cancel goes unconfirmed: its updates may have
    been lost. The answer comes as an `OrderUpdate`."""
    id: str


@dataclass(frozen=True, slots=True)
class RequestPositions:
    pass


@dataclass(frozen=True, slots=True)
class Reconnect:
    """Connect the market data again: its quotes went stale in session."""


@dataclass(frozen=True, slots=True)
class ReconnectVenue:
    """Connect the venue's order updates again: they stayed down in session."""


@dataclass(frozen=True, slots=True)
class Subscribe:
    instruments: tuple[Instrument, ...]


@dataclass(frozen=True, slots=True)
class FetchHistory:
    request: HistoryRequest


# The protocols ---------------------------------------------------------------

class Feed(Protocol):
    def market(self) -> Market: ...

    def start(self, emit: Callable[[Index | Quote], None]) -> None:
        """Emit the index from now on, and the quotes of what is subscribed."""

    def subscribe(self, instruments: Sequence[Instrument]) -> None:
        """Quote [instruments] too; one already subscribed stays so."""

    def reconnect(self) -> None:
        """Connect again, everything subscribed again, without holding up the caller."""

    def history(self, request: HistoryRequest) -> HistoryReply: ...

    def close(self) -> None: ...


class Venue(Protocol):
    def start(self, emit: Callable[[OrderUpdate | VenueStatus], None]) -> None:
        """Emit every order's updates, and the order connection going down or up."""

    def place(self, order: Place) -> None:
        """Send [order]; its updates are emitted. Raises when it can't be sent or the broker refuses it."""

    def cancel(self, id: str) -> None: ...

    def request_order(self, id: str) -> None:
        """Emit the order's state as the broker has it now."""

    def margin_ok(self, order: CheckMargin) -> bool: ...

    def positions(self) -> Positions: ...

    def reconnect(self) -> None:
        """Connect the order updates again, without holding up the caller."""

    def close(self) -> None: ...
