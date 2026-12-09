"""Two CSV tables across every run, rebuilt from the event logs:

bars.csv      one row per live or backfill bar: OHLC, the strategy's observed
              values, and the live and backtest positions and realised P&L
activity.csv  one row per thing that happened: fills (with slippage), orders
              placed and closed, cancels, rolls, halts, resets and alerts
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from pathlib import Path

import pandas as pd

from live.broker import Cancel, LegFill, OrderLeg, OrderUpdate, Place
from live.engine import Alert
from live.facts import Executed, Halted, OrderClosed, Reset, RollFilled, Rolled
from live.report import slip
from live.runs import RUNS, Run, find, format_ist

ACTIVITY_COLUMNS = ["run", "time", "kind", "id", "side", "lots", "expiry", "strike", "trigger", "price", "slip",
                    "fees", "legs", "status", "reason", "broker_id", "detail"]


def bar_rows(run: Run) -> Iterator[dict]:
    for step in run.steps():
        if step.kind == "warmup":
            continue
        record, shadow = step.record, step.shadow
        bar = record.bar
        yield {"run": run.name, "time": format_ist(bar.timestamp), "kind": step.kind,
               "open": bar.open, "high": bar.high, "low": bar.low, "close": bar.close,
               **dict(record.observations),
               "lots": record.ledger.lots, "realised": record.ledger.realised, "fills": len(record.fills),
               "backtest_lots": shadow.ledger.lots if shadow else None,
               "backtest_realised": shadow.ledger.realised if shadow else None,
               "backtest_fills": len(shadow.fills) if shadow else 0}


def placed_legs_text(legs: Iterable[OrderLeg]) -> str:
    """e.g. `buy 25900CE 195@482.00`."""
    return " ".join(f"{leg.side} {leg.instrument.strike}{leg.instrument.right} {leg.qty}@{leg.limit:.2f}"
                    for leg in legs)


def filled_legs_text(fills: Iterable[LegFill]) -> str:
    """e.g. `25900CE 195@482.00`."""
    return " ".join(f"{fill.instrument.strike}{fill.instrument.right} {fill.filled}@{fill.avg_price:.2f}"
                    for fill in fills)


def activity_rows(run: Run) -> Iterator[dict]:
    for line in run.lines():
        row = {"run": run.name, "time": format_ist(line.at)}
        match line.value:
            case Executed(fills=fills, pairs=pairs) | RollFilled(fills=fills, pairs=pairs):
                for fill, pair in zip(fills, pairs):
                    yield row | {"kind": "fill", "id": fill.id, "side": fill.side.value, "lots": fill.lots,
                                 "expiry": pair.expiry, "strike": pair.strike, "trigger": fill.trigger_price,
                                 "price": fill.price, "slip": round(slip(fill), 2), "fees": round(fill.fees, 2)}
            case Place(id=order_id, legs=legs):
                yield row | {"kind": "place", "id": order_id, "legs": placed_legs_text(legs)}
            case Cancel(id=order_id):
                yield row | {"kind": "cancel", "id": order_id}
            case OrderClosed(update=OrderUpdate(id=order_id, fills=fills, broker_id=broker_id, status=status,
                                                reason=reason)):
                yield row | {"kind": "closed", "id": order_id, "legs": filled_legs_text(fills), "status": status,
                             "reason": reason, "broker_id": broker_id}
            case Rolled(expiry=expiry) as rolled:
                yield row | {"kind": "roll", "expiry": expiry, "detail": f"gap {rolled.gap:.2f}"}
            case Halted(reason=reason):
                yield row | {"kind": "halt", "detail": reason}
            case Reset():
                yield row | {"kind": "reset"}
            case Alert(text=text):
                yield row | {"kind": "alert", "detail": text}


def write(path: Path, rows: Iterable[dict], columns: list[str] | None = None) -> None:
    """Strategies observe different values, so without [columns] they are the union, in first-seen order."""
    pd.DataFrame(list(rows), columns=columns, dtype=object).to_csv(path, index=False)


def rebuild(out: Path = RUNS) -> None:
    runs = find()
    out.mkdir(parents=True, exist_ok=True)
    write(out / "bars.csv", (row for run in runs for row in bar_rows(run)))
    write(out / "activity.csv", (row for run in runs for row in activity_rows(run)), ACTIVITY_COLUMNS)
    print(f"tables: {out / 'bars.csv'}, {out / 'activity.csv'}")
