"""Shared cost configuration backed by the OCaml cost schema."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@lru_cache(maxsize=1)
def schema() -> dict:
    return json.loads((ROOT / "rheo-backtest" / "costs_schema.json").read_text())


# Synthetic backtests price the option legs themselves, so the premium
# approximations are not offered.
_PREMIUM_KNOBS = {"call_premium_pct", "put_premium_pct"}


@lru_cache(maxsize=1)
def synthetic_schema() -> dict:
    """The cost menu of a synthetic backtest: no costs, or the option costs."""
    base = schema()
    return {
        **base,
        "default_preset": "synthetic_futures",
        "presets": [p for p in base["presets"] if p["name"] in ("none", "synthetic_futures")],
        "knobs": [
            k
            for k in base["knobs"]
            if "synthetic_futures" in k["applies_to"] and k["key"] not in _PREMIUM_KNOBS
        ],
    }


@dataclass(frozen=True, slots=True)
class CostConfig:
    preset: str
    values: dict[str, float]
    lot_size: float
    initial_balance: float
    from_date: str | None = None
    till_date: str | None = None

    def argv(self) -> list[str]:
        args = [
            "--costs",
            self.preset,
            "--lot-size",
            _number(self.lot_size),
            "--initial-balance",
            _number(self.initial_balance),
            "--print-costs",
        ]
        for key, value in self.values.items():
            args.extend((f"--{key.replace('_', '-')}", _number(value)))
        if self.from_date:
            args.extend(("--from", self.from_date))
        if self.till_date:
            args.extend(("--till", self.till_date))
        return args

    def label(self) -> str:
        if self.preset in {"futures", "synthetic_futures"}:
            return f"{self.preset} (NSE rates as of {schema()['as_of']})"
        if self.preset == "japan_futures":
            return f"Nikkei 225 mini (IBKR Japan fixed, checked {schema()['japan_as_of']})"
        return self.preset


def _number(value: float) -> str:
    return f"{value:.10g}"
