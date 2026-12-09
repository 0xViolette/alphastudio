"""The run report: a run's bars, fills and P&L, and its live fills against
the shadow backtest's, read from the run's steps and events."""

from __future__ import annotations

from collections import Counter

from rich import box
from rich.console import Console, RenderableType
from rich.table import Table
from rich.text import Text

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


def marked(ledger: Ledger, close: float, lot_size: float) -> float:
    """Realised P&L plus the open position marked at [close]."""
    open_pnl = ledger.lots * lot_size * (close - ledger.avg_entry) if ledger.lots else 0.0
    return ledger.realised + open_pnl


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
    last = steps[-1]
    close = last.record.bar.close
    live = marked(last.record.ledger, close, lot_size)
    backtest = marked(last.shadow.ledger, close, lot_size)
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


def view(run: Run) -> list[RenderableType]:
    header, lines = run.header, list(run.lines())
    kinds = Counter(line.value.kind for line in lines if isinstance(line.value, Stepped))
    compared = [step for step in run.steps() if step.shadow is not None]
    return [Text(f"{run.name}  ({header.strategy} on {header.venue}, front {header.front}, "
                 f"capital ₹{header.config.capital:,.0f})", style="bold"),
            Text("bars: " + ", ".join(f"{count} {kind}" for kind, count in kinds.items())),
            *fills_table(fills(lines)),
            *pnl_section(compared, header.config.lot_size),
            *alerts_section(lines)]


def show(run: Run, console: Console | None = None) -> None:
    console = console or Console()
    for part in view(run):
        console.print(part)
