"""The instrument model: how a strategy's one price series maps onto real
contracts. `InstrumentModel` is the seam; `SyntheticFuture` is the only model
so far, a futures-like series made of a same-strike call and put.

A model's contract is where a series price comes from and where a position is
held: for the synthetic, a `Pair`. The engine keeps contracts without looking
inside them."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from market.bars import BarRules
from market.basket import Basket, BasketFill, Leg, Side
from market.book import Book
from market.calendar import Rolls
from market.history import CatchUp, HistoryRequest, LastRoll
from market.instrument import Instrument, Pair, atm


class InstrumentModel[C](Protocol):
    def contract(self, book: Book, expiry: str) -> C | None:
        """The contract the series follows now in [expiry]'s month, if the book can tell."""
        ...

    def price(self, book: Book, contract: C) -> float | None:
        """The series price of [contract] now, if it is quoted."""
        ...

    def instruments(self, contract: C) -> tuple[Instrument, ...]:
        """What [contract] is made of: its price needs their quotes."""
        ...

    def wanted(self, book: Book, expiries: Iterable[str], held: C | None) -> tuple[Instrument, ...]:
        """The instruments to subscribe: the held contract, and what the series may move to."""
        ...

    def basket(self, contract: C, side: Side, units: int, *, opens: bool) -> Basket:
        """Buying or selling [units] of the series in [contract]."""
        ...

    def contract_of(self, basket: Basket) -> C:
        ...

    def fill_price(self, fill: BasketFill) -> float:
        """The series price a basket filled at."""
        ...

    def holdings(self, held: C | None, units: int) -> dict[Instrument, int]:
        """The venue positions a series position of [units] (signed) in [held] is."""
        ...

    def catch_up(self, front: str, now: float, last: float | None, *, bars: BarRules, rolls: Rolls,
                 sessions: int, last_roll: LastRoll | None = None) -> tuple[CatchUp, HistoryRequest]:
        """Warmup (last None) or backfill bars of the series, from history requests."""
        ...


@dataclass(frozen=True, slots=True)
class SyntheticFuture:
    """K + call − put at the ATM strike: the series switches pair whenever the ATM strike moves,
    even mid-bar. A position stays in the pair it was opened in (the held pair) until it is
    closed or rolled."""
    strike_step: int = 100
    width: int = 5  # strikes either side of the ATM to subscribe

    def contract(self, book: Book, expiry: str) -> Pair | None:
        return None if book.index is None else Pair(expiry, atm(book.index, self.strike_step))

    def price(self, book: Book, contract: Pair) -> float | None:
        c, p = book.mid(contract.call), book.mid(contract.put)
        return None if c is None or p is None else contract.strike + c - p

    def instruments(self, contract: Pair) -> tuple[Instrument, ...]:
        return contract.call, contract.put

    def wanted(self, book: Book, expiries: Iterable[str], held: Pair | None) -> tuple[Instrument, ...]:
        """The held pair, however far the index has moved from it, and the strikes within [width]
        of the ATM in each of [expiries]."""
        if book.index is None:
            return ()
        strike = atm(book.index, self.strike_step)
        pairs = [held] if held else []
        pairs += [Pair(e, strike + k * self.strike_step) for e in expiries
                  for k in range(-self.width, self.width + 1)]
        return tuple(i for p in pairs for i in (p.call, p.put))

    def basket(self, contract: Pair, side: Side, units: int, *, opens: bool) -> Basket:
        """Buying the synthetic buys the call and sells the put."""
        return Basket((Leg(contract.call, side, units), Leg(contract.put, side.opposite, units)), opens)

    def contract_of(self, basket: Basket) -> Pair:
        call = basket.legs[0].instrument
        return Pair(call.expiry, call.strike)

    def fill_price(self, fill: BasketFill) -> float:
        return self.contract_of(fill.basket).strike + fill.avg(0) - fill.avg(1)

    def holdings(self, held: Pair | None, units: int) -> dict[Instrument, int]:
        return {} if held is None or units == 0 else {held.call: units, held.put: -units}

    def catch_up(self, front: str, now: float, last: float | None, *, bars: BarRules, rolls: Rolls,
                 sessions: int, last_roll: LastRoll | None = None) -> tuple[CatchUp, HistoryRequest]:
        return CatchUp.start(front, now, last, bars=bars, rolls=rolls, strike_step=self.strike_step,
                             sessions=sessions, last_roll=last_roll)
