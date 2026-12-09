"""The latest touch of every instrument, and the index. A value: an update
gives a new book."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace

from market.basket import Side
from market.instrument import Instrument


@dataclass(frozen=True, slots=True)
class Touch:
    bid: float | None
    ask: float | None
    time: float


@dataclass(frozen=True, slots=True)
class Book:
    touches: Mapping[Instrument, Touch] = field(default_factory=dict)
    index: float | None = None
    index_time: float = -math.inf

    def quote(self, time: float, instrument: Instrument, bid: float | None, ask: float | None) -> Book:
        return replace(self, touches={**self.touches, instrument: Touch(bid, ask, time)})

    def with_index(self, time: float, price: float) -> Book:
        return replace(self, index=price, index_time=time)

    def mid(self, instrument: Instrument) -> float | None:
        touch = self.touches.get(instrument)
        if touch is None or touch.bid is None or touch.ask is None:
            return None
        return (touch.bid + touch.ask) / 2

    def executable(self, instrument: Instrument, side: Side) -> float | None:
        """The price a [side] order executes at now: the ask to buy, the bid to sell."""
        touch = self.touches.get(instrument)
        if touch is None:
            return None
        return touch.ask if side is Side.BUY else touch.bid

    def fresh(self, instruments: Iterable[Instrument], now: float, within: float) -> bool:
        """Whether every one of [instruments] was quoted within [within] seconds of [now]."""
        return all((touch := self.touches.get(instrument)) is not None and now - touch.time <= within
                   for instrument in instruments)
