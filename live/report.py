"""The run report: a run's bars, fills and P&L, and its live fills against
the shadow backtest's, read from the run's log."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from rich import box
from rich.console import Console, RenderableType
from rich.table import Table
from rich.text import Text

from live import runs
from live.engine import Alert
from live.facts import Executed, Halted, RollFilled, Stepped
from live.protocol import BarRecord, Fill, Ledger
from live.runs import BarStep, Line, Run, format_ist
from market.instrument import Pair


def slip(fill: Fill) -> float:
    """What filling away from the trigger cost, in points per lot (positive is worse)."""
    return fill.side.sign * (fill.price - fill.trigger_price)


def fills(lines: list[Line]) -> list[tuple[float, Fill, Pair]]:
    """Every fill, with when it was booked and the pair it traded."""
    return [(line.at, fill, pair) for line in lines if isinstance(line.value, Executed | RollFilled)
            for fill, pair in zip(line.value.fills, line.value.pairs)]


def decisions(record: BarRecord) -> list[tuple]:
    """What a strategy decided on one bar, without what the market made of it. Live fills a reversal as
    two baskets, closing and opening, where the backtest has one fill: they are one decision."""
    lots: Counter[tuple] = Counter()
    for fill in record.fills:
        lots[fill.id, fill.side.value, round(fill.trigger_price, 2)] += fill.lots
    return [(*decision, n) for decision, n in lots.items()]


def booked(ledger: Ledger, fills: Iterable[Fill], lot_size: float) -> Ledger:
    """[ledger] after [fills], as the strategy's own books them (rheo-trading's `Ledger.apply_fill`), which
    the log shows only at the next bar. The log keeps the open lots' average price, so a close is booked at
    it: the same as the strategy's first in, first out while a position comes from one entry, and it does,
    since an entry waits while its side is held."""
    for fill in fills:
        signed = fill.side.sign * fill.lots
        closed = min(abs(ledger.lots), fill.lots) if ledger.lots * signed < 0 else 0.0
        gain = -fill.side.sign * closed * lot_size * (fill.price - ledger.avg_entry) if closed else 0.0
        lots, entry, average = ledger.lots + signed, ledger.entry, ledger.avg_entry
        if lots == 0:
            entry = average = None
        elif ledger.lots * lots <= 0:  # opened, or turned over
            entry = average = fill.price
        elif not closed:
            average = (average * ledger.lots + fill.price * signed) / lots
        ledger = Ledger(lots, ledger.cash + gain - fill.fees, ledger.realised + gain - fill.fees, entry, average)
    return ledger


FLAT = Ledger(0.0, 0.0, 0.0, None, None)


def paid(ledger: Ledger, logged: Ledger) -> Ledger:
    """[ledger], booked from fills alone, so its average is what the open lots truly cost. The strategy's
    own, [logged], moves the entry by the gap at a rollover, though the profit until then is realised
    already: marking from it would count that profit twice. [logged] when the fills don't explain it."""
    return ledger if ledger.lots == logged.lots else logged


def equity(records: Iterable[BarRecord], lot_size: float) -> list[float]:
    """After each record: realised P&L plus the open position marked at the close."""
    values, ledger = [], FLAT
    for record in records:
        ledger, logged = booked(ledger, record.fills, lot_size), record.ledger
        ledger = paid(ledger, logged)
        open_pnl = logged.lots * lot_size * (record.bar.close - ledger.avg_entry) if logged.lots else 0.0
        values.append(logged.realised + open_pnl)
    return values


def table(title: str, *columns: str) -> Table:
    return Table(*columns, title=title, title_justify="left", box=box.SIMPLE_HEAD)


def fills_table(booked: list[tuple[float, Fill, Pair]]) -> list[Table]:
    if not booked:
        return []
    out = table("fills", "time", "id", "side", "lots", "expiry", "strike", "trigger", "price", "slip", "fees")
    for column in out.columns[3:]:
        column.justify = "right"
    for at, fill, pair in booked:
        out.add_row(format_ist(at, "%d %b %H:%M:%S"), fill.id, fill.side.value, f"{fill.lots:g}", pair.expiry,
                    f"{pair.strike:g}", f"{fill.trigger_price:.2f}", f"{fill.price:.2f}", f"{slip(fill):+.2f}",
                    f"₹{fill.fees:,.0f}")
    return [out]


def pnl_section(steps: list[BarStep], lot_size: float) -> list[RenderableType]:
    """P&L and decisions, live against backtest, over the steps the shadow also ran."""
    if not steps:
        return []
    stepped = [fill for step in steps for fill in step.record.fills]
    fees = sum(fill.fees for fill in stepped)
    slipped = sum(slip(fill) * fill.lots * lot_size for fill in stepped)
    live = equity([step.record for step in steps], lot_size)[-1]
    backtest = equity([step.shadow for step in steps], lot_size)[-1]
    gap = live - backtest

    differing = table("fills differ", "bar", "live", "backtest")
    agree = 0
    for step in steps:
        live_decisions, backtest_decisions = decisions(step.record), decisions(step.shadow)
        if live_decisions != backtest_decisions:
            differing.add_row(format_ist(step.record.bar.timestamp, "%d %b %H:%M"), Text(str(live_decisions)),
                              Text(str(backtest_decisions)))
        elif live_decisions:
            agree += 1
    return [Text(f"P&L at the last close: live ₹{live:,.0f}, backtest ₹{backtest:,.0f} (no costs)\n"
                 f"  gap ₹{gap:,.0f} = fees ₹{-fees:,.0f} + slippage ₹{-slipped:,.0f} "
                 f"+ residual ₹{gap + fees + slipped:,.0f}\n"
                 f"decisions over {len(steps)} bars: fills agree on {agree}, differ on {differing.row_count}"),
            *([differing] if differing.row_count else [])]


def alerts_section(lines: list[Line]) -> list[RenderableType]:
    out = []
    for line in lines:
        match line.value:
            case Alert(text=text):
                message = text
            case Halted(reason=reason):
                message = f"HALT: {reason}"
            case _:
                continue
        out.append(Text(f"  {format_ist(line.at, '%d %b %H:%M:%S')}  {message}", style="red"))
    return [Text("alerts:", style="bold"), *out] if out else []


def view(run: Run, lines: list[Line]) -> list[RenderableType]:
    header = run.header
    kinds = Counter(line.value.kind for line in lines if isinstance(line.value, Stepped))
    compared = [step for step in runs.steps((line.value for line in lines), run.shadow_records())
                if step.shadow is not None]
    return [Text(f"{run.name}  ({header.strategy} on {header.venue}, front {header.front}, "
                 f"capital ₹{header.config.capital:,.0f})", style="bold"),
            Text("bars: " + ", ".join(f"{count} {kind}" for kind, count in kinds.items())),
            *fills_table(fills(lines)),
            *pnl_section(compared, header.config.lot_size),
            *alerts_section(lines)]


def show(run: Run, lines: list[Line], console: Console | None = None) -> None:
    console = console or Console()
    for part in view(run, lines):
        console.print(part)
