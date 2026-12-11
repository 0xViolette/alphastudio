"""The market data store: data/market/<market>/<instrument>/<resolution>/.

Raw data only, kept apart from the backtests and live runs that use it. Times
are epoch seconds. A finished file is Parquet; only the live tape has files
still being written, as NDJSON (live/tape.py). Each dataset says where it came
from in its source.json."""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl

from workspace import MARKET

ROOT = MARKET
CANDLES = {"time": pl.Int64, "open": pl.Float64, "high": pl.Float64, "low": pl.Float64, "close": pl.Float64,
           "volume": pl.Float64}


def folder(market: str, instrument: str, resolution: str, source: dict[str, str]) -> Path:
    """A dataset's folder, made with its source.json the first time."""
    path = ROOT / market / instrument / resolution
    described = path / "source.json"
    if not described.exists():
        path.mkdir(parents=True, exist_ok=True)
        described.write_text(json.dumps(source, indent=2) + "\n")
    return path


def write(frame: pl.DataFrame, path: Path) -> None:
    """[frame] as [path], whole or not at all."""
    part = path.with_suffix(".part")
    frame.write_parquet(part)
    part.replace(path)
