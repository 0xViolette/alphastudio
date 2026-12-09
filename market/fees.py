"""Option leg fees, as the backtest charges them (`Costs.option_leg_fee`).

The rates live once, in the OCaml cost model; `rheo-backtest/costs_schema.json`
is generated from it (a dune rule keeps the two equal) and `load` reads it.
Only this formula is repeated here, in the same order of operations."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from market.basket import Side

SCHEMA = Path(__file__).resolve().parent.parent / "rheo-backtest" / "costs_schema.json"


@dataclass(frozen=True, slots=True)
class Rates:
    per_order: float  # brokerage, rupees per executed order and leg
    txn_bps: float  # NSE options transaction charges, on turnover
    sebi_bps: float
    stt_bps: float  # on the sell side
    stamp_bps: float  # on the buy side
    gst: float  # on brokerage, transaction and SEBI charges


def load(schema: Path = SCHEMA) -> Rates:
    """The cost model's option rates. The only I/O in `market/`."""
    s = json.loads(schema.read_text())
    r = s["rates"]
    return Rates(float(s["defaults"]["fee_per_order"]), r["nse_options_txn_bps"], r["sebi_bps"],
                 r["stt_options_bps"], r["stamp_options_bps"], r["gst"])


def option_leg_fee(rates: Rates, side: Side, price: float, lots: float, lot_size: float) -> float:
    """The fees on one executed leg order: [lots] at [price]."""
    turnover = price * lots * lot_size
    brokerage = rates.per_order
    txn = rates.txn_bps * 1e-4 * turnover
    sebi = rates.sebi_bps * 1e-4 * turnover
    stt = rates.stt_bps * 1e-4 * turnover if side is Side.SELL else 0.0
    stamp = rates.stamp_bps * 1e-4 * turnover if side is Side.BUY else 0.0
    return brokerage + txn + sebi + stt + stamp + rates.gst * (brokerage + txn + sebi)
