"""The `live` console command: a strategy traded live, on Nubra.

    uv run live                         a wizard: asks what to do, then does it
    uv run live paper --strategy S      orders to Nubra UAT, market data from PROD
    uv run live trade --strategy S      orders to Nubra PROD: real money
    uv run live status [RUN]            whether it answers, its position, its orders
    uv run live fetch-futures [RUN]     store its sessions' NIFTY futures prices, after the close
    uv run live report [RUN]            a run's report (default: the latest run)
    uv run live reset --strategy S      clear a halt in the latest run (--prod: the PROD one)

`paper` and `trade` build the strategy, then run its executable as the strategy
process (`S.exe serve`, docs/protocol/strategy.md) beside the live engine
(live/shell.py). Each resumes the strategy's latest run on its venue when the
same build started it; changed code or `--fresh` starts a new run, which the
engine allows only when the account is flat. A fresh `trade` run needs
`--capital`. The wizard only paper trades. Runs live under runs/<venue>/, and
the market data they receive under data/market/ (live/tape.py).
"""

from __future__ import annotations

import sys
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from live import logs, runs, wizard, workflows
from live.runs import Run
from workspace import ROOT, strategies

app = typer.Typer(add_completion=False, help="A strategy traded live, on Nubra.")
Strategy = StrEnum("Strategy", {name: name for name in strategies()})
StrategyOption = Annotated[Strategy, typer.Option(help="The strategy to run.")]
FreshOption = Annotated[bool, typer.Option("--fresh", help="Start a new run instead of resuming the latest.")]
HomeOption = Annotated[Path, typer.Option(help="Directory with the Nubra .env and token stores.")]
PaperCapitalOption = Annotated[float | None, typer.Option(
    metavar="RUPEES", help=f"A new run's capital (default {wizard.DEFAULT_CAPITAL:,}).")]
TradeCapitalOption = Annotated[float | None, typer.Option(
    metavar="RUPEES", help="A fresh run's capital: required for one.")]
RunArgument = Annotated[Path | None, typer.Argument(help="The run directory (default: the latest).")]


@app.command()
def paper(
    strategy: StrategyOption,
    fresh: FreshOption = False,
    capital: PaperCapitalOption = None,
    home: HomeOption = ROOT / "nubra",
) -> None:
    """Trade a strategy live: orders to Nubra UAT, market data from PROD."""
    raise typer.Exit(workflows.trade(workflows.UAT, strategy, capital, fresh, home))


@app.command()
def trade(
    strategy: StrategyOption,
    fresh: FreshOption = False,
    capital: TradeCapitalOption = None,
    yes: Annotated[bool, typer.Option("--yes", help="Don't ask for confirmation.")] = False,
    home: HomeOption = ROOT / "nubra",
) -> None:
    """Trade a strategy for real: orders to Nubra PROD."""
    if not yes:
        typer.confirm(f"Trade {strategy} with real money on Nubra PROD?", abort=True)
    raise typer.Exit(workflows.trade(workflows.PROD, strategy, capital, fresh, home))


@app.command("status")
def show_status(run: RunArgument = None) -> None:
    """How a run is doing now: whether it answers, its position, its orders."""
    raise typer.Exit(workflows.show_status(Run(run.resolve()) if run else None))


@app.command("fetch-futures")
def fetch_futures(run: RunArgument = None, home: HomeOption = ROOT / "nubra") -> None:
    """After the close, with the run stopped: store its sessions' NIFTY futures prices (read-only)."""
    raise typer.Exit(workflows.fetch_futures(Run(run.resolve()) if run else None, home))


@app.command("report")
def show_report(run: RunArgument = None) -> None:
    """A run's report: its bars, fills and P&L against the shadow backtest's."""
    raise typer.Exit(workflows.show_report(Run(run.resolve()) if run else None))


@app.command()
def reset(strategy: StrategyOption,
          prod: Annotated[bool, typer.Option("--prod", help="The PROD run, not the UAT one.")] = False) -> None:
    """Clear a halt in the strategy's latest run; trading it again resumes it."""
    raise typer.Exit(workflows.reset(workflows.PROD if prod else workflows.UAT, strategy))


@app.callback(invoke_without_command=True)
def ask(context: typer.Context) -> None:
    """With no command, a wizard asks what to do, then does it."""
    if context.invoked_subcommand is not None:
        return
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print(context.get_help())
        raise typer.Exit()
    try:
        chosen = wizard.wizard()
    except (EOFError, KeyboardInterrupt):
        chosen = None
    if chosen is None:
        print("live: wizard cancelled", file=sys.stderr)
        raise typer.Exit(1)
    app(chosen)


def main() -> None:
    logs.setup()
    try:
        app()
    except runs.Damaged as damaged:
        sys.exit(f"live: {damaged}")


if __name__ == "__main__":
    main()
