"""The facts a live run's event log keeps (protocol/events.md), as the engine
records them. A resume rebuilds the engine from them and replays the strategy
conversation they hold; every view of a run reads them."""

from __future__ import annotations

from dataclasses import dataclass

from live.broker import OrderUpdate
from live.protocol import BarRecord, Fill, Intent, Tick
from market.instrument import Pair


@dataclass(frozen=True, slots=True)
class Stepped:
    """The strategy stepped a bar."""
    kind: str  # "warmup", "backfill" or "live"
    record: BarRecord


@dataclass(frozen=True, slots=True)
class Triggered:
    """A tick offered to the strategy triggered a working order."""
    tick: Tick
    intent: Intent


@dataclass(frozen=True, slots=True)
class Executed:
    """An intent's execution ended: its series fills, the pair each traded, and the position after them."""
    id: str
    fills: tuple[Fill, ...]
    pairs: tuple[Pair, ...]
    held: Pair | None
    units: int  # signed


@dataclass(frozen=True, slots=True)
class Rolled:
    """A rollover to [expiry] began: the series moved to it at the gap entry_price − exit_price."""
    expiry: str
    exit_price: float
    entry_price: float

    @property
    def gap(self) -> float:
        return self.entry_price - self.exit_price


@dataclass(frozen=True, slots=True)
class RollFilled:
    """The rollover that began last ended: its squareoff and re-entry fills, the pair each traded, and the
    position after them."""
    fills: tuple[Fill, ...]
    pairs: tuple[Pair, ...]
    held: Pair | None
    units: int


@dataclass(frozen=True, slots=True)
class OrderClosed:
    update: OrderUpdate


@dataclass(frozen=True, slots=True)
class Halted:
    reason: str


@dataclass(frozen=True, slots=True)
class Reset:
    """The operator cleared a halt (`uv run live reset`)."""


type Fact = Stepped | Triggered | Executed | Rolled | RollFilled | OrderClosed | Halted | Reset
