"""What to run: a backtest, and the Monte Carlo analysis of one.

The command line, its wizard and the UI all give the same settings: each field of `Backtest` and `MonteCarlo` is a
command-line option (`options`) and a key of the config the UI sends and saves (`read`). None takes the market's
default."""

from __future__ import annotations

import inspect
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from functools import wraps
from typing import Annotated, Any, Literal, get_type_hints

import typer

from workspace import strategies

from . import cache
from .costs import CostConfig, schema, synthetic_schema
from .montecarlo_report import build_run_payload
from .montecarlo import MonteCarloConfig, run_montecarlo
from .scenarios import (FUTURES_MARKETS, FUTURES_SYMBOLS, OHLC_CHOICES, Scenario, ScenarioResult, make_scenario,
                        run_scenario)

SCENARIOS = ("futures", "spot", "spot-1m", "synthetic")
OHLC = tuple(dict.fromkeys(choice for choices in OHLC_CHOICES.values() for choice in choices))
KNOBS = {knob["key"]: knob for knob in schema()["knobs"]}
MC = MonteCarloConfig()


def option(help: str, *names: str, **more) -> Any:
    return typer.Option(*names, help=help, **more)


def cost_option(help: str, *names: str, **more) -> Any:
    return option(help, *names, rich_help_panel="Costs, account and dates", **more)


def day(help: str, name: str) -> Any:
    return cost_option(help, name, parser=date.fromisoformat, metavar="YYYY-MM-DD")


@dataclass(frozen=True, kw_only=True)
class Costs:
    costs: Annotated[Literal[tuple(preset["name"] for preset in schema()["presets"])] | None, cost_option(
        "The cost model (default: the market's).")] = None
    lot_size: Annotated[float | None, cost_option("Units in a lot (default: the market's).")] = None
    initial_balance: Annotated[float | None, cost_option("The account's starting cash.")] = None
    from_date: Annotated[date | None, day("First day.", "--from")] = None
    till_date: Annotated[date | None, day("Last day.", "--till")] = None
    knobs: dict[str, float] = field(default_factory=dict)  # the cost knobs given, by their key in the cost schema


@dataclass(frozen=True, kw_only=True)
class Backtest(Costs):
    kind: Annotated[Literal[SCENARIOS] | None, typer.Argument(help="What to trade.")] = None
    strategy: Annotated[Literal[tuple(strategies())] | None, option("The strategy to run.")] = None
    symbol: Annotated[Literal[FUTURES_SYMBOLS] | None, option("futures: the market (default nifty).")] = None
    ohlc: Annotated[Literal[OHLC] | None, option("spot and synthetic: how bars are built.")] = None
    roll_sessions_before: Annotated[int, option(
        "synthetic: roll this many sessions before monthly expiry (1, as live; 0 is expiry day).")] = 1
    rf: Annotated[float, option("Annual risk-free rate, for Sharpe and Sortino.")] = 0.0
    mar: Annotated[float, option("Annual minimum acceptable return, for Sortino.")] = 0.0
    trials: Annotated[int, option("Variants tried, to deflate Sharpe by.")] = 0


@dataclass(frozen=True, kw_only=True)
class MonteCarlo:
    paths: Annotated[int, option("Simulated paths.")] = MC.paths
    block: Annotated[int, option("Block length in sessions.")] = MC.block
    seed: Annotated[int, option("Random seed.")] = MC.seed
    no_sensitivity: Annotated[bool, option("Skip the block-length and daily cross-checks.", "--no-sensitivity")] = False


def read[T: (Costs, Backtest, MonteCarlo)](settings: type[T], values: dict[str, Any]) -> T:
    """[settings] from flat values by name, the cost knobs among them. None is not given."""
    hints = get_type_hints(settings)
    knobs = KNOBS if "knobs" in hints else {}
    given: dict[str, Any] = {"knobs": {}} if knobs else {}
    for name, value in values.items():
        if name == "knobs" or name not in hints and name not in knobs:
            raise ValueError(f"unknown setting {name!r}")
        if value is None:
            continue
        number = name in knobs or hints[name] in (int, float, float | None)
        if number and type(value) not in (int, float):  # True is an int to isinstance
            raise ValueError(f"{name} must be a number")
        if name in knobs:
            given["knobs"][name] = value
        else:
            given[name] = date.fromisoformat(value) if name.endswith("_date") and isinstance(value, str) else value
    return settings(**given)


def options(*classes: type) -> Callable:
    """Give a command an option for every field of the settings it takes first, and for every cost knob in them."""
    def parameters(cls: type) -> list[inspect.Parameter]:
        own = list(inspect.signature(cls, eval_str=True).parameters.values())
        if issubclass(cls, Costs):
            own = [p for p in own if p.name != "knobs"] + [
                inspect.Parameter(key, inspect.Parameter.KEYWORD_ONLY, default=None,
                                  annotation=Annotated[float | None, cost_option(f"{knob['label']}.")])
                for key, knob in KNOBS.items()]
        return own

    def decorate(command: Callable) -> Callable:
        taken = [parameters(cls) for cls in classes]
        rest = list(inspect.signature(command, eval_str=True).parameters.values())[len(classes):]

        @wraps(command)
        def run(**given):
            settings = [read(cls, {p.name: given.pop(p.name) for p in own}) for cls, own in zip(classes, taken)]
            command(*settings, **given)

        keyword = [p.replace(kind=inspect.Parameter.KEYWORD_ONLY) for own in (*taken, rest) for p in own]
        run.__signature__ = inspect.Signature(keyword)
        return run

    return decorate


# Costs ------------------------------------------------------------------------

def cost_meta(kind: str, symbol: str | None = None) -> dict:
    """The cost schema a scenario offers, with a futures symbol's defaults."""
    meta = dict(synthetic_schema() if kind == "synthetic" else schema())
    if symbol != "jpn225":
        meta["presets"] = [item for item in meta["presets"] if item["name"] != "japan_futures"]
    if symbol is not None:
        market = FUTURES_MARKETS[symbol]
        meta["default_preset"] = market.default_preset or meta["default_preset"]
        meta["lot_size"] = market.lot_size or meta["lot_size"]
    return meta


def cost_config(settings: Costs, meta: dict) -> CostConfig:
    presets = {item["name"]: item for item in meta["presets"]}
    name = settings.costs or meta["default_preset"]
    if name not in presets:
        raise ValueError(f"cost model {name!r} is not available for this scenario")
    values = {}
    for knob in meta["knobs"]:
        if name in knob["applies_to"]:
            value = values[knob["key"]] = float(settings.knobs.get(knob["key"], knob["default"]))
            if not math.isfinite(value) or value < knob["min"]:
                raise ValueError(f"{knob['key']} must be finite and >= {knob['min']:g}")
    lot_size = presets[name].get("lot_size", meta["lot_size"]) if settings.lot_size is None else settings.lot_size
    initial = meta["initial_balance"] if settings.initial_balance is None else settings.initial_balance
    for label, value in (("lot size", lot_size), ("initial balance", initial)):
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{label} must be finite and positive")
    first, last = settings.from_date, settings.till_date
    if first and last and first > last:
        raise ValueError("--from must be on or before --till")
    return CostConfig(preset=name, values=values, lot_size=float(lot_size), initial_balance=float(initial),
                      from_date=first and first.isoformat(), till_date=last and last.isoformat())


# Running ----------------------------------------------------------------------

def prepare(settings: Backtest) -> tuple[Scenario, CostConfig]:
    """The scenario and cost configuration the settings describe."""
    if settings.kind not in SCENARIOS:
        raise ValueError(f"choose a scenario: {', '.join(SCENARIOS)}")
    if settings.strategy not in strategies():
        raise ValueError("choose a strategy")
    scenario = make_scenario(settings.kind, symbol=settings.symbol, ohlc=settings.ohlc,
                             roll_sessions_before=settings.roll_sessions_before)
    return scenario, cost_config(settings, cost_meta(settings.kind, scenario.symbol))


def _initial_source(settings: Backtest) -> str:
    return "cost configuration" if settings.initial_balance is None else "command line"


def backtest(settings: Backtest) -> ScenarioResult:
    scenario, config = prepare(settings)
    if settings.trials < 0:
        raise ValueError("--trials must be non-negative")
    return run_scenario(scenario, strategy=settings.strategy, config=config, rf=settings.rf, mar=settings.mar,
                        trials=settings.trials, initial_source=_initial_source(settings))


def montecarlo(settings: Backtest, analysis: MonteCarlo, use_cache: bool = True):
    """Run the backtest, bootstrap it, and build the report payload."""
    scenario, config = prepare(settings)
    if analysis.paths < 100:
        raise ValueError("--paths must be at least 100")
    if analysis.block < 1:
        raise ValueError("--block must be at least 1")
    if analysis.seed < 0:
        raise ValueError("--seed must be non-negative")
    cache.reset_stats()
    started = time.perf_counter()
    result = run_scenario(scenario, strategy=settings.strategy, config=config, rf=settings.rf, mar=settings.mar,
                          initial_source=_initial_source(settings), use_cache=use_cache, include_benchmark=False)
    ran = run_montecarlo(
        result,
        config=MonteCarloConfig(paths=analysis.paths, block=analysis.block, seed=analysis.seed, rf=settings.rf,
                                mar=settings.mar, sensitivity=not analysis.no_sensitivity),
        timings={"backtest": time.perf_counter() - started},
    )
    return ran, build_run_payload(ran, strategy=settings.strategy, scenario=scenario, config=config,
                                  cache_note=_cache_note(use_cache))


def _cache_note(used: bool) -> str:
    if not used:
        return "Cache: disabled for this run (--no-cache)."
    stats = cache.STATS
    return (f"Cache: {cache.root()} · {stats['hits']} hit(s), {stats['misses']} miss(es), {stats['writes']} write(s). "
            "Emitter output and backtest results are cached by content; a rebuilt strategy or changed input runs a "
            "fresh backtest.")
