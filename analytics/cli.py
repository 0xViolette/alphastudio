"""The `analytics` console command: backtests, their reports and the UI.

    uv run analytics                        a wizard: asks what to run, then runs it
    uv run analytics report SCENARIO        run a backtest and analyze it
    uv run analytics montecarlo SCENARIO    block-bootstrap a backtest
    uv run analytics ui                     the analytics UI in a browser

On a terminal, `report`, `montecarlo` and `benchmark` ask for everything not given when the scenario or the strategy
is missing (analytics/wizard.py); with both, what is not given takes its default."""

from __future__ import annotations

import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Annotated

import questionary
import typer

from workspace import ROOT

from . import settings, wizard
from .backtest import BacktestError, run_backtest
from .montecarlo_report import print_summary
from .montecarlo_report import write_html as write_mc_html
from .report import build_report, chart_payload, print_report, write_html, write_trade_log
from .scenarios import backtest_args
from .settings import Backtest, MonteCarlo, options

REPORTS = ROOT / "reports"

app = typer.Typer(add_completion=False, help="Backtests, their reports and the analytics UI.")
OutputOption = Annotated[Path | None, typer.Option(help="Write a self-contained HTML report here.")]


def interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def incomplete(backtest: Backtest) -> bool:
    """Whether the wizard must ask; off a terminal, where it can't, an error."""
    if backtest.kind and backtest.strategy:
        return False
    if not interactive():
        raise ValueError("give a scenario and a --strategy")
    return True


@app.command()
@options(Backtest)
def report(
    backtest: Backtest,
    output: OutputOption = None,
    trade_log: Annotated[Path | None, typer.Option(help="Write a trade CSV here.")] = None,
    write: Annotated[bool, typer.Option("--write", help="Write both at their standard paths in reports/.")] = False,
    chart: Annotated[bool, typer.Option("--chart", help="Include interactive candles in the HTML.")] = False,
) -> None:
    """Run a backtest and analyze it."""
    if incomplete(backtest):
        backtest = wizard.backtest(backtest)
        if not write:
            output = output or wizard.file("HTML report path (empty for the terminal only)")
            trade_log = trade_log or wizard.file("Trade-log CSV path (empty for none)")
        if not chart and (output or write):
            chart = questionary.confirm("Include interactive candles?", default=False).unsafe_ask()
    scenario, _ = settings.prepare(backtest)
    if write:
        output = output or REPORTS / scenario.slug / f"{backtest.strategy}_report.html"
        trade_log = trade_log or REPORTS / scenario.slug / f"{backtest.strategy}_trades.csv"
    if chart and output is None:
        raise ValueError("--chart requires --output or --write")
    result = settings.backtest(backtest)
    content = build_report(result.performance)
    print_report(content)
    if output:
        write_html(output, content, chart=chart_payload(result, include_candles=chart))
        print(f"HTML report: {output}")
    if trade_log:
        write_trade_log(trade_log, result.trade_log)
        print(f"Trade log: {trade_log}")


@app.command()
@options(Backtest, MonteCarlo)
def montecarlo(
    backtest: Backtest,
    analysis: MonteCarlo,
    output: OutputOption = None,
    write: Annotated[bool, typer.Option("--write", help="Write it at its standard path in reports/.")] = False,
    no_cache: Annotated[bool, typer.Option("--no-cache", help="Neither read nor write the backtest cache.")] = False,
) -> None:
    """Block-bootstrap a completed backtest."""
    asked = incomplete(backtest)
    if asked:
        backtest, analysis = wizard.backtest(backtest), wizard.montecarlo(analysis)
    scenario, _ = settings.prepare(backtest)
    standard = REPORTS / scenario.slug / f"{backtest.strategy}_montecarlo.html"
    if write:
        output = output or standard
    elif asked and output is None:
        output = wizard.file("HTML report path (empty for the terminal only)", standard)
    ran, payload = settings.montecarlo(backtest, analysis, use_cache=not no_cache)
    print_summary(ran, output=output)
    if output:
        write_mc_html(output, payload)
        print(f"HTML report: {output}")


@app.command()
@options(Backtest)
def benchmark(backtest: Backtest) -> None:
    """Measure a strategy's execution time, on NIFTY futures unless told otherwise."""
    backtest = replace(backtest, kind=backtest.kind or "futures")
    if incomplete(backtest):
        backtest = wizard.backtest(backtest)
    scenario, config = settings.prepare(backtest)
    started = time.perf_counter()
    run_backtest(backtest.strategy, backtest_args(scenario, config), emitter=scenario.emitter,
                 data_paths=scenario.data_paths, emitter_args=scenario.emitter_args, use_cache=False,
                 parse_output=False)
    print(f"strategy: {backtest.strategy}\nwall time: {time.perf_counter() - started:.3f}s")


@app.command()
def check_signals() -> None:
    """Cross-check the OCaml indicators against Python's."""
    from .diagnostics import N_BARS, check_signals

    checked = check_signals()
    for name, problems in checked.items():
        print(f"{name:<10} {'agrees' if not problems else f'differs on {len(problems)} bars'}")
        for problem in problems[:4]:
            print(f"  {problem}")
    if any(checked.values()):
        raise SystemExit(1)
    print(f"OCaml and Python agree on {len(checked)} signals over {N_BARS} bars")


@app.command()
def ui(port: Annotated[int, typer.Option(help="The port to serve on.")] = 8765) -> None:
    """Open the analytics UI in a browser."""
    from .server import serve

    serve(port)


@app.callback(invoke_without_command=True)
def ask(context: typer.Context) -> None:
    """With no command, a wizard asks what to run, then runs it."""
    if context.invoked_subcommand is not None:
        return
    if not interactive():
        print(context.get_help())
        raise typer.Exit()
    app([wizard.choose("Analysis", ("report", "montecarlo"))])


def main(argv: list[str] | None = None) -> None:
    try:
        app(argv)
    except (BacktestError, ValueError, OSError, subprocess.CalledProcessError) as error:
        print(f"analytics: {error}", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
