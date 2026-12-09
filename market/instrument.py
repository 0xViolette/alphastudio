"""NIFTY option contracts: one instrument, a same-strike pair, and the ATM rule."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class Instrument:
    expiry: str  # YYYYMMDD
    strike: int
    right: str  # "CE" (call) or "PE" (put)

    @property
    def symbol(self) -> str:
        """The NSE monthly option symbol, e.g. NIFTY26DEC25400CE."""
        expiry = datetime.strptime(self.expiry, "%Y%m%d")
        return f"NIFTY{expiry:%y%b}{self.strike}{self.right}".upper()

    def key(self) -> tuple[str, int, str]:
        return self.expiry, self.strike, self.right


@dataclass(frozen=True, slots=True)
class Pair:
    """The call and put of one expiry and strike: the contract behind a synthetic price."""
    expiry: str
    strike: int

    @property
    def call(self) -> Instrument:
        return Instrument(self.expiry, self.strike, "CE")

    @property
    def put(self) -> Instrument:
        return Instrument(self.expiry, self.strike, "PE")


def atm(index: float, strike_step: int) -> int:
    """The multiple of [strike_step] nearest [index]; a half rounds up."""
    return math.floor(index / strike_step + 0.5) * strike_step
