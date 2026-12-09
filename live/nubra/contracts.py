"""NIFTY option contracts from Nubra's instrument master."""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass

from live.broker import Market
from live.nubra.sdk import PAISE, Nubra
from market.instrument import Instrument


@dataclass(frozen=True, slots=True)
class Contracts:
    ref_of: dict[Instrument, int]
    lot_size: int
    tick: float

    @property
    def instrument_of(self) -> dict[int, Instrument]:
        return {ref: instrument for instrument, ref in self.ref_of.items()}

    def market(self) -> Market:
        """The broker's facts about the market."""
        return Market(tuple(sorted({instrument.expiry for instrument in self.ref_of})), self.lot_size, self.tick)


def from_master(frame) -> Contracts:
    """The NIFTY options in an instrument master frame."""
    options = frame[(frame["asset"] == "NIFTY") & (frame["derivative_type"] == "OPT")
                    & (frame["asset_type"] == "INDEX_FO")]
    refs = {Instrument(str(row.expiry), int(row.strike_price / PAISE), row.option_type): int(row.ref_id)
            for row in options.itertuples()}
    return Contracts(refs, int(options["lot_size"].iloc[0]), float(options["tick_size"].iloc[0]) / PAISE)


def load(nubra: Nubra, tries: int = 10, wait: float = 30) -> Contracts:
    """The environment's NIFTY options. Nubra serves an empty master briefly around
    midnight, before the day's is published, so an empty one is fetched again."""
    for attempt in range(1, tries + 1):
        frame = nubra.instrument_master(refresh=attempt > 1)
        if "asset" in frame.columns and len(frame):
            return from_master(frame)
        print(f"instrument master is empty; retrying in {wait:.0f}s ({attempt}/{tries})", file=sys.stderr)
        time.sleep(wait)
    raise SystemExit("Nubra's instrument master stayed empty; try again later")

