"""Trading instruments in groups: a basket is legs that must end equally
filled, such as the two legs of a synthetic pair, and a basket fill is what
it got over all the orders it took."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

from market.instrument import Instrument


class Side(StrEnum):
    BUY = "buy"
    SELL = "sell"

    @property
    def sign(self) -> int:
        """+1 for a buy, -1 for a sell: the direction a fill moves the position."""
        return 1 if self is Side.BUY else -1

    @property
    def opposite(self) -> Side:
        return Side.SELL if self is Side.BUY else Side.BUY


@dataclass(frozen=True, slots=True)
class Leg:
    instrument: Instrument
    side: Side
    qty: int  # units, not lots


@dataclass(frozen=True, slots=True)
class Basket:
    """Legs that must end equally filled. One that opens a position is margin-checked first."""
    legs: tuple[Leg, ...]
    opens: bool


@dataclass(frozen=True, slots=True)
class BasketFill:
    """Per leg, in the basket's leg order: units filled, their value (price × units) and the fees
    paid, over every order the basket took."""
    basket: Basket
    filled: tuple[int, ...]
    values: tuple[float, ...]
    fees: tuple[float, ...]

    @staticmethod
    def empty(basket: Basket) -> BasketFill:
        n = len(basket.legs)
        return BasketFill(basket, (0,) * n, (0.0,) * n, (0.0,) * n)

    @property
    def matched(self) -> int:
        """The units every leg has: the part of the basket that is done."""
        return min(self.filled)

    @property
    def fee(self) -> float:
        return sum(self.fees)

    def avg(self, leg: int) -> float:
        return self.values[leg] / self.filled[leg] if self.filled[leg] else math.nan
