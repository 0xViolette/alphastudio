"""The analytics console command and its interactive wizard."""

from __future__ import annotations

import argparse
import math
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

from . import cache
from .backtest import ROOT, BacktestError, available_strategies, run_backtest
from .costs import CostConfig, schema, synthetic_schema
from .mc_report import build_run_payload as build_mc_payload
from .mc_report import print_summary as print_mc_summary
from .mc_report import write_html as write_mc_html
from .montecarlo import MonteCarloConfig, run_montecarlo
from .report import (
    build_report,
    chart_payload,
    print_report,
    write_html,
    write_trade_log,
)
from .scenarios import (
    FUTURES_MARKETS,
    FUTURES_SYMBOLS,
    OHLC_CHOICES,
    make_scenario,
    run_scenario,
)

MC_DEFAULTS = MonteCarloConfig()
SCENARIOS = ("futures", "spot", "synthetic", "extra")
REPORTS = ROOT / "reports"


def _date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD") from exc


def _add_cost_arguments(parser, meta=None):
    parser.add_argument("--strategy", choices=available_strategies())
    presets = (
        [item["name"] for item in meta["presets"]]
        if meta
        else ["none", "futures", "japan_futures", "synthetic_futures", "simple"]
    )
    parser.add_argument("--costs", choices=presets)
    parser.add_argument("--from", dest="from_date", type=_date)
    parser.add_argument("--till", dest="till_date", type=_date)
    parser.add_argument("--lot-size", type=float)
    parser.add_argument("--initial-balance", type=float)
    for knob in (meta or schema())["knobs"]:
        parser.add_argument(
            f"--{knob['key'].replace('_', '-')}",
            dest=knob["key"],
            type=float,
        )


def _add_analysis_arguments(parser):
    parser.add_argument("--rf", type=float)
    parser.add_argument("--mar", type=float)
    parser.add_argument("--trials", type=int)


def _add_montecarlo_arguments(parser):
    parser.add_argument(
        "--paths", type=int, help=f"simulated paths (default {MC_DEFAULTS.paths})"
    )
    parser.add_argument(
        "--block",
        type=int,
        help=f"block length in sessions (default {MC_DEFAULTS.block})",
    )
    parser.add_argument(
        "--seed", type=int, help=f"random seed (default {MC_DEFAULTS.seed})"
    )
    parser.add_argument(
        "--no-sensitivity",
        action="store_true",
        help="skip block-length and daily cross-checks",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="bypass the market-data cache for this run",
    )


def _add_roll_argument(parser):
    parser.add_argument(
        "--roll-sessions-before",
        type=int,
        default=1,
        help="synthetic: roll this many sessions before monthly expiry (default 1, as live; 0 is expiry day)",
    )


def _add_scenario_arguments(parser):
    """The arguments that say what to backtest, shared by report and montecarlo."""
    parser.add_argument("kind", choices=SCENARIOS, nargs="?")
    parser.add_argument("--symbol", choices=FUTURES_SYMBOLS)
    _add_cost_arguments(parser)
    _add_analysis_arguments(parser)
    parser.add_argument("--ohlc", choices=("full", "close-only", "close", "extrema", "close-signal"))
    _add_roll_argument(parser)
    parser.add_argument(
        "--output", type=Path, help="write a self-contained HTML report"
    )


def build_parser():
    parser = argparse.ArgumentParser(prog="analytics", description=__doc__)
    commands = parser.add_subparsers(dest="command")
    report = commands.add_parser("report", help="run a backtest and analyze it")
    _add_scenario_arguments(report)
    report.add_argument("--trade-log", type=Path, help="write a trade CSV")
    report.add_argument(
        "--write", action="store_true", help="write both reports at standard paths"
    )
    report.add_argument(
        "--chart", action="store_true", help="include interactive candles in HTML"
    )

    montecarlo = commands.add_parser(
        "montecarlo", help="block-bootstrap a completed backtest"
    )
    _add_scenario_arguments(montecarlo)
    _add_montecarlo_arguments(montecarlo)
    montecarlo.add_argument(
        "--write", action="store_true", help="write the report at the standard path"
    )

    benchmark = commands.add_parser("benchmark", help="measure strategy execution time")
    _add_cost_arguments(benchmark, schema())
    checks = commands.add_parser(
        "check-signals", help="cross-check OCaml indicator output"
    )
    _add_cost_arguments(checks, schema())
    ui = commands.add_parser("ui", help="open the analytics UI in a browser")
    ui.add_argument("--port", type=int, default=8765)
    return parser


def _interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()


def _choose(label, choices, default=None):
    print(f"\n{label}")
    for index, choice in enumerate(choices, 1):
        marker = " (default)" if choice == default else ""
        print(f"  {index}. {choice}{marker}")
    while True:
        prompt = (
            f"Choose 1-{len(choices)}" + (f" [{default}]" if default else "") + ": "
        )
        raw = input(prompt).strip()
        if not raw and default is not None:
            return default
        if raw in choices:
            return raw
        try:
            index = int(raw)
            if 1 <= index <= len(choices):
                return choices[index - 1]
        except ValueError:
            pass
        print("Enter a listed name or number.")


def _optional_date(label):
    while True:
        raw = input(f"{label} (YYYY-MM-DD, Enter = full range): ").strip()
        if not raw:
            return None
        try:
            return date.fromisoformat(raw)
        except ValueError:
            print("Enter a valid YYYY-MM-DD date.")


def _number(label, current, default, *, minimum=None, positive=False, integer=False):
    if current is not None:
        return current
    while True:
        raw = input(f"{label} [{default:g}]: ").strip()
        if not raw:
            return default
        try:
            value = float(raw)
            if not math.isfinite(value):
                raise ValueError
            if integer and not value.is_integer():
                raise ValueError
            if minimum is not None and value < minimum:
                raise ValueError
            if positive and value <= 0:
                raise ValueError
            return int(value) if integer else value
        except ValueError:
            print("Enter a valid number in the permitted range.")


def _yes_no(label):
    return input(f"{label} [y/N]: ").strip().lower() in ("y", "yes")


def cost_meta(kind, symbol=None):
    """The cost schema a scenario offers, with a futures symbol's defaults."""
    return _futures_cost_meta(_schema(kind), symbol)


def _futures_cost_meta(meta, symbol):
    result = dict(meta)
    if symbol != "jpn225":
        result["presets"] = [
            item for item in meta["presets"] if item["name"] != "japan_futures"
        ]
    market = FUTURES_MARKETS.get(symbol) if symbol else None
    if market is None:
        return result
    if market.default_preset is not None:
        result["default_preset"] = market.default_preset
    if market.lot_size is not None:
        result["lot_size"] = market.lot_size
    return result


def _wizard(args, meta, *, prompt_output=True):
    kind = getattr(args, "kind", None)
    if kind == "futures" and getattr(args, "symbol", None) is None:
        args.symbol = _choose("Futures symbol", FUTURES_SYMBOLS, "nifty")
    if hasattr(args, "strategy") and args.strategy is None:
        args.strategy = _choose("Strategy", available_strategies())
    if kind in OHLC_CHOICES and args.ohlc is None:
        choices = OHLC_CHOICES[kind]
        args.ohlc = _choose(f"{kind.capitalize()} OHLC", choices, choices[0])

    meta = _futures_cost_meta(meta, getattr(args, "symbol", None))
    if args.costs is None:
        args.costs = _choose(
            "Cost model",
            [item["name"] for item in meta["presets"]],
            meta["default_preset"],
        )
    for knob in meta["knobs"]:
        if args.costs in knob["applies_to"]:
            value = _number(
                knob["label"],
                getattr(args, knob["key"]),
                knob["default"],
                minimum=knob["min"],
            )
            setattr(args, knob["key"], value)
    if args.from_date is None:
        args.from_date = _optional_date("From date")
    if args.till_date is None:
        args.till_date = _optional_date("Till date")

    if hasattr(args, "paths"):
        args.paths = _number(
            "Monte Carlo paths", args.paths, MC_DEFAULTS.paths, minimum=100, integer=True
        )
        args.block = _number(
            "Block length in sessions", args.block, MC_DEFAULTS.block, minimum=1, integer=True
        )
        args.seed = _number(
            "Random seed", args.seed, MC_DEFAULTS.seed, minimum=0, integer=True
        )

    if prompt_output and hasattr(args, "output") and args.output is None:
        raw = input("HTML report path (Enter = terminal only): ").strip()
        if raw:
            args.output = Path(raw)
    if (
        hasattr(args, "chart")
        and hasattr(args, "output")
        and args.output is not None
        and not args.chart
    ):
        args.chart = _yes_no("Include interactive candles?")
    if hasattr(args, "trade_log") and args.trade_log is None:
        raw = input("Trade-log CSV path (Enter = none): ").strip()
        if raw:
            args.trade_log = Path(raw)


def _cost_config(args, meta, *, symbol=None):
    meta = _futures_cost_meta(meta, symbol)
    preset = args.costs or meta["default_preset"]
    valid_presets = {item["name"] for item in meta["presets"]}
    if preset not in valid_presets:
        raise ValueError(f"cost model {preset!r} is not available for this scenario")
    values = {}
    for knob in meta["knobs"]:
        if preset not in knob["applies_to"]:
            continue
        value = getattr(args, knob["key"])
        value = knob["default"] if value is None else value
        if not math.isfinite(value) or value < knob["min"]:
            raise ValueError(f"{knob['key']} must be finite and >= {knob['min']:g}")
        values[knob["key"]] = float(value)

    preset_meta = next(item for item in meta["presets"] if item["name"] == preset)
    default_lot_size = preset_meta.get("lot_size", meta["lot_size"])
    lot_size = args.lot_size if args.lot_size is not None else float(default_lot_size)
    initial = (
        args.initial_balance
        if args.initial_balance is not None
        else float(meta["initial_balance"])
    )
    if not math.isfinite(lot_size) or lot_size <= 0:
        raise ValueError("lot size must be finite and positive")
    if not math.isfinite(initial) or initial <= 0:
        raise ValueError("initial balance must be finite and positive")
    if args.from_date and args.till_date and args.from_date > args.till_date:
        raise ValueError("--from must be on or before --till")
    return CostConfig(
        preset=preset,
        values=values,
        lot_size=lot_size,
        initial_balance=initial,
        from_date=args.from_date.isoformat() if args.from_date else None,
        till_date=args.till_date.isoformat() if args.till_date else None,
    )


def _choose_scenario(args, *, prompt_output=True):
    """Fill in the scenario's arguments, asking for them when on a terminal."""
    interactive = _interactive()
    if interactive and args.kind is None:
        args.kind = _choose("Scenario", SCENARIOS)
    if args.kind is None:
        raise ValueError("choose futures, spot, synthetic, or extra")
    if interactive:
        _wizard(args, _schema(args.kind), prompt_output=prompt_output)
    return interactive


def _run_report(args):
    _choose_scenario(args)
    if args.strategy is None:
        raise ValueError("--strategy is required for noninteractive reports")
    scenario, config = prepare(args)
    output = args.output
    trade_log = args.trade_log
    if args.write:
        directory = REPORTS / scenario.slug
        output = output or directory / f"{args.strategy}_report.html"
        trade_log = trade_log or directory / f"{args.strategy}_trades.csv"
    if args.chart and output is None:
        raise ValueError("--chart requires --output or --write")
    result = backtest(args, scenario, config)
    content = build_report(result.performance)
    print_report(content)
    if output:
        write_html(
            output,
            content,
            chart=chart_payload(result, include_candles=args.chart),
        )
        print(f"HTML report: {output}")
    if trade_log:
        write_trade_log(trade_log, result.trade_log)
        print(f"Trade log: {trade_log}")


def _run_montecarlo(args):
    interactive = _choose_scenario(args, prompt_output=False)
    if args.strategy is None:
        raise ValueError("--strategy is required for noninteractive Monte Carlo")
    scenario, config = prepare(args)

    directory = REPORTS / scenario.slug
    standard = directory / f"{args.strategy}_montecarlo.html"
    if interactive and args.output is None and not args.write:
        raw = input(f"HTML report path [{standard}]: ").strip()
        args.output = Path(raw) if raw else standard
    output = (args.output or standard) if args.write else args.output

    analysis, payload = montecarlo(args, scenario, config)
    print_mc_summary(analysis, output=output)
    if output:
        write_mc_html(output, payload)
        print(f"HTML report: {output}")


def _schema(kind):
    return synthetic_schema() if kind == "synthetic" else schema()


def _option(value, default):
    """An optional argument's value, or its default when it was not given."""
    return default if value is None else value


def _initial_source(args):
    return "command line" if args.initial_balance is not None else "cost configuration"


def prepare(args):
    """The scenario and cost configuration that report/montecarlo args describe."""
    scenario = make_scenario(
        args.kind,
        symbol=args.symbol,
        ohlc=args.ohlc,
        roll_sessions_before=args.roll_sessions_before,
    )
    return scenario, _cost_config(args, _schema(args.kind), symbol=scenario.symbol)


def backtest(args, scenario, config):
    trials = args.trials or 0
    if trials < 0:
        raise ValueError("--trials must be non-negative")
    return run_scenario(
        scenario,
        strategy=args.strategy,
        config=config,
        rf=args.rf or 0.0,
        mar=args.mar or 0.0,
        trials=trials,
        initial_source=_initial_source(args),
    )


def _cache_note(args):
    if args.no_cache:
        return "Market-data cache: disabled for this run (--no-cache)."
    stats = cache.STATS
    return (
        f"Market-data cache: {cache.root()} · {stats['hits']} hit(s), "
        f"{stats['misses']} miss(es), {stats['writes']} write(s). "
        "Only parsed option data and emitter bytes are cached; the strategy "
        "always runs a fresh backtest."
    )


def montecarlo(args, scenario, config):
    """Run the backtest, bootstrap it, and build the report payload."""
    mc_config = MonteCarloConfig(
        paths=_option(args.paths, MC_DEFAULTS.paths),
        block=_option(args.block, MC_DEFAULTS.block),
        seed=_option(args.seed, MC_DEFAULTS.seed),
        rf=_option(args.rf, MC_DEFAULTS.rf),
        mar=_option(args.mar, MC_DEFAULTS.mar),
        sensitivity=not args.no_sensitivity,
    )
    if mc_config.paths < 100:
        raise ValueError("--paths must be at least 100")
    if mc_config.block < 1:
        raise ValueError("--block must be at least 1")
    if mc_config.seed < 0:
        raise ValueError("--seed must be non-negative")

    cache.reset_stats()
    started = time.perf_counter()
    result = run_scenario(
        scenario,
        strategy=args.strategy,
        config=config,
        rf=mc_config.rf,
        mar=mc_config.mar,
        initial_source=_initial_source(args),
        use_cache=not args.no_cache,
        include_benchmark=False,
    )
    analysis = run_montecarlo(
        result,
        config=mc_config,
        timings={"backtest": time.perf_counter() - started},
    )
    payload = build_mc_payload(
        analysis,
        strategy=args.strategy,
        scenario=scenario,
        config=config,
        cache_note=_cache_note(args),
    )
    return analysis, payload


def _run_benchmark(args):
    if _interactive():
        _wizard(args, schema())
    if args.strategy is None:
        raise ValueError("--strategy is required for noninteractive benchmarks")
    config = _cost_config(args, schema())
    scenario = make_scenario("futures")
    started = time.perf_counter()
    run_backtest(
        args.strategy,
        config.argv(),
        emitter=scenario.emitter,
        data_paths=scenario.data_paths,
        emitter_args=scenario.emitter_args,
        use_cache=False,
        parse_output=False,
    )
    print(f"strategy: {args.strategy}\nwall time: {time.perf_counter() - started:.3f}s")


def _run_check_signals(args):
    from .diagnostics import check_signals

    check_signals(_cost_config(args, schema()))


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        if not _interactive():
            parser.print_help()
            return
        mode = _choose("Analysis", ("report", "montecarlo"), "report")
        args = parser.parse_args([mode])
    try:
        if args.command == "report":
            _run_report(args)
        elif args.command == "montecarlo":
            _run_montecarlo(args)
        elif args.command == "benchmark":
            _run_benchmark(args)
        elif args.command == "ui":
            from .server import serve

            serve(args.port)
        else:
            _run_check_signals(args)
    except (BacktestError, ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"analytics: {exc}\n")
    except (EOFError, KeyboardInterrupt):
        parser.exit(1, "analytics: wizard cancelled\n")


if __name__ == "__main__":
    main()
