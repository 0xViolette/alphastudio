"""The strategy protocol, version 1 (docs/protocol/strategy.md): what the engine
says to the strategy process and what it replies, as plain values, and the one
codec for their JSON. The JSON is derived from the OCaml types: a record is an
object and a variant is a list, its name then its payload (`["Tick", {...}]`,
`["Buy"]`). No other module knows these shapes."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from market.bars import Bar
from market.basket import Side

VERSION = 1


class ProtocolError(Exception):
    """A line that isn't what the protocol allows."""


@dataclass(frozen=True, slots=True)
class Fill:
    """A fill in series terms: [price] after slippage, before [fees]; [trigger_price] the level it triggered at."""
    id: str
    side: Side
    price: float
    trigger_price: float
    lots: float
    fees: float


@dataclass(frozen=True, slots=True)
class Request:
    """A working order the strategy installed: [action] is ("Enter_long", target), ("Enter_short", target),
    ("Exit_long", None) or ("Exit_short", None); [kind] is ("Market", None), ("Limit", price) or ("Stop", price)."""
    id: str
    action: tuple[str, float | None]
    kind: tuple[str, float | None]


@dataclass(frozen=True, slots=True)
class Ledger:
    lots: float  # signed: short negative
    cash: float
    realised: float
    entry: float | None
    avg_entry: float | None


@dataclass(frozen=True, slots=True)
class BarRecord:
    """What one step of the strategy produced."""
    bar: Bar
    fills: tuple[Fill, ...]  # since the previous bar, in order
    orders: tuple[Request, ...]  # working after the step
    new_orders: tuple[Request, ...]
    observations: tuple[tuple[str, float | None], ...]
    roll_gap: float | None
    ledger: Ledger


# Inputs (a `Bar` is an input too) ---------------------------------------------

@dataclass(frozen=True, slots=True)
class Hello:
    lot_size: float
    capital: float
    v: int = VERSION


@dataclass(frozen=True, slots=True)
class Tick:
    price: float
    exits_only: bool


@dataclass(frozen=True, slots=True)
class Executed:
    id: str
    fills: tuple[Fill, ...]


@dataclass(frozen=True, slots=True)
class Roll:
    exit_price: float
    entry_price: float
    fills: tuple[Fill, ...] = ()  # the shadow stream's rollovers have none


@dataclass(frozen=True, slots=True)
class Warmup:
    """The shadow stream only: a bar stepped flat, with nothing executing."""
    bar: Bar


type Input = Hello | Bar | Tick | Executed | Roll | Warmup


# Outputs ---------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Stepped:
    record: BarRecord


@dataclass(frozen=True, slots=True)
class Intent:
    id: str
    side: Side
    lots: float
    trigger_price: float


type Output = Stepped | Intent | BarRecord  # a BarRecord is the shadow stream's ["Record", r]


# Encoding --------------------------------------------------------------------

def _side(side: Side) -> list[str]:
    return ["Buy" if side is Side.BUY else "Sell"]


def _bar(b: Bar) -> dict[str, Any]:
    return {"timestamp": b.timestamp, "open_": b.open, "high": b.high, "low": b.low, "close": b.close}


def _fill(f: Fill) -> dict[str, Any]:
    return {"id": f.id, "side": _side(f.side), "price": f.price, "trigger_price": f.trigger_price, "lots": f.lots,
            "fees": f.fees}


def to_json(value: Input, *, shadow: bool = False) -> list[Any]:
    match value:
        case Hello(lot_size, capital, v):
            return ["Hello", {"v": v, "lot_size": lot_size, "capital": capital}]
        case Bar():
            return ["Bar", _bar(value)]
        case Warmup(bar):
            return ["Warmup", _bar(bar)]
        case Tick(price, exits_only):
            return ["Tick", {"price": price, "exits_only": exits_only}]
        case Executed(id, fills):
            return ["Executed", {"id": id, "fills": [_fill(f) for f in fills]}]
        case Roll(exit_price, entry_price, fills):
            roll: dict[str, Any] = {"exit_price": exit_price, "entry_price": entry_price}
            if not shadow:
                roll["fills"] = [_fill(f) for f in fills]
            return ["Roll", roll]
    raise ProtocolError(f"not an input: {value!r}")


def encode(value: Input, *, shadow: bool = False) -> str:
    """One input line, without its newline."""
    return json.dumps(to_json(value, shadow=shadow), separators=(",", ":"), allow_nan=False)


# Decoding --------------------------------------------------------------------

def _record(j: dict[str, Any]) -> BarRecord:
    led = j["ledger"]
    return BarRecord(
        _bar_of(j["bar"]),
        tuple(_fill_of(f) for f in j["fills"]),
        tuple(_request_of(r) for r in j["orders"]),
        tuple(_request_of(r) for r in j["new_orders"]),
        tuple((name, value) for name, value in j["observations"]),
        j["roll_gap"],
        Ledger(led["lots"], led["cash"], led["realised"], led["entry"], led["avg_entry"]),
    )


def _bar_of(j: dict[str, Any]) -> Bar:
    return Bar(int(j["timestamp"]), float(j["open_"]), float(j["high"]), float(j["low"]), float(j["close"]))


def _side_of(j: list[str]) -> Side:
    return {"Buy": Side.BUY, "Sell": Side.SELL}[j[0]]


def _fill_of(j: dict[str, Any]) -> Fill:
    return Fill(j["id"], _side_of(j["side"]), j["price"], j["trigger_price"], j["lots"], j["fees"])


def _variant(j: list[Any]) -> tuple[str, float | None]:
    return j[0], (j[1] if len(j) > 1 else None)


def _request_of(j: dict[str, Any]) -> Request:
    return Request(j["id"], _variant(j["action"]), _variant(j["kind"]))


def from_json(j: list[Any]) -> Input | Output:
    """Any one protocol value: an input, an output, or a shadow record."""
    try:
        match j:
            case ["Hello", h]:
                return Hello(h["lot_size"], h["capital"], h["v"])
            case ["Bar", b]:
                return _bar_of(b)
            case ["Warmup", b]:
                return Warmup(_bar_of(b))
            case ["Tick", t]:
                return Tick(t["price"], t["exits_only"])
            case ["Executed", e]:
                return Executed(e["id"], tuple(_fill_of(f) for f in e["fills"]))
            case ["Roll", r]:
                return Roll(r["exit_price"], r["entry_price"], tuple(_fill_of(f) for f in r.get("fills", ())))
            case ["Stepped", r]:
                return Stepped(_record(r))
            case ["Record", r]:
                return _record(r)
            case ["Intent", i]:
                return Intent(i["id"], _side_of(i["side"]), i["lots"], i["trigger_price"])
    except (KeyError, TypeError, ValueError, IndexError) as e:
        raise ProtocolError(f"malformed {j!r}: {e!r}") from e
    raise ProtocolError(f"unknown {j!r}")


def decode(line: str) -> list[Output]:
    """One reply line: a list of outputs."""
    try:
        values = json.loads(line)
    except json.JSONDecodeError as e:
        raise ProtocolError(f"not JSON: {line!r}") from e
    if not isinstance(values, list):
        raise ProtocolError(f"a reply is a list: {line!r}")
    outputs = [from_json(v) for v in values]
    if any(not isinstance(o, (Stepped, Intent, BarRecord)) for o in outputs):
        raise ProtocolError(f"not outputs: {line!r}")
    return outputs
