"""Asks for what a command needs and was not given: the scenario and strategy, and everything that goes with them."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from pathlib import Path

import questionary

from workspace import strategies

from .scenarios import FUTURES_SYMBOLS, OHLC_CHOICES
from .settings import SCENARIOS, Backtest, MonteCarlo, cost_meta


def choose(label: str, choices, default: str | None = None) -> str:
    return questionary.select(label, list(choices), default=default).unsafe_ask()


def ask[T](label: str, read: Callable[[str], T], default: str = "") -> T:
    """What [read] makes of the answer; a ValueError from it asks again."""
    def valid(text: str) -> bool | str:
        try:
            read(text)
        except ValueError as error:
            return str(error)
        return True

    return read(questionary.text(label, default=default, validate=valid).unsafe_ask())


def number(label: str, default: float, minimum: float, kind: type = float):
    def read(text: str):
        try:
            if math.isfinite(value := kind(text)) and value >= minimum:
                return value
        except ValueError:
            pass
        raise ValueError(f"Enter a {'whole ' if kind is int else ''}number, at least {minimum:g}")

    return ask(label, read, f"{default:.10g}")


def day(label: str) -> date | None:
    return ask(f"{label} (YYYY-MM-DD, empty: all)", lambda text: date.fromisoformat(text) if text else None)


def file(label: str, default: Path | None = None) -> Path | None:
    text = ask(label, str.strip, str(default or ""))
    return Path(text) if text else None


def backtest(given: Backtest) -> Backtest:
    """[given], with what it leaves open asked for. The statistical and account settings keep their defaults."""
    kind = given.kind or choose("Scenario", SCENARIOS)
    symbol = given.symbol or (choose("Futures symbol", FUTURES_SYMBOLS, "nifty") if kind == "futures" else None)
    strategy = given.strategy or choose("Strategy", strategies())
    ohlc = given.ohlc or (choose("OHLC", OHLC_CHOICES[kind]) if kind in OHLC_CHOICES else None)
    meta = cost_meta(kind, symbol)
    costs = given.costs or choose("Cost model", [item["name"] for item in meta["presets"]], meta["default_preset"])
    knobs = {knob["key"]: number(knob["label"], knob["default"], knob["min"]) for knob in meta["knobs"]
             if costs in knob["applies_to"] and knob["key"] not in given.knobs}
    return replace(given, kind=kind, symbol=symbol, strategy=strategy, ohlc=ohlc, costs=costs,
                   knobs={**given.knobs, **knobs}, from_date=given.from_date or day("From"),
                   till_date=given.till_date or day("Till"))


def montecarlo(given: MonteCarlo) -> MonteCarlo:
    return replace(given, paths=number("Monte Carlo paths", given.paths, 100, int),
                   block=number("Block length in sessions", given.block, 1, int),
                   seed=number("Random seed", given.seed, 0, int))
