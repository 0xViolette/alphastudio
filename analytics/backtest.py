"""Run OCaml strategies and read their column-file output (docs/protocol/results.md)."""

from __future__ import annotations

import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Sequence

import numpy as np

from workspace import ROOT, BuildFailed, build, strategies

from . import cache, columns

IST_OFFSET = 19800  # backtest times are unix seconds that read the IST wall clock
CACHED_PAYLOADS = 20  # emitter outputs kept in the cache, most recently used first
CACHED_RESULTS = 40  # backtest results kept in the cache, most recently used first


class BacktestError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Fill:
    side: int
    price: float
    qty: float
    fee: float
    tag: str = ""
    trigger_price: float | None = None


@dataclass(frozen=True, slots=True)
class Bar:
    dt: datetime
    close: float
    fills: tuple[Fill, ...] = ()
    open: float | None = None
    high: float | None = None
    low: float | None = None


@dataclass(slots=True)
class BacktestResult:
    """The backtest's columns, and the same run as bars with their fills."""

    columns: dict[str, np.ndarray]
    ids: list[str]
    bars: list[Bar]

    @property
    def observations(self) -> dict[str, np.ndarray]:
        return {name[4:]: values for name, values in self.columns.items() if name.startswith("obs.")}


def wall_clock(times: np.ndarray) -> list[datetime]:
    """Naive datetimes of backtest times, as the IST wall clock reads them."""
    return ((times + IST_OFFSET) * 1_000_000).astype("datetime64[us]").astype(object).tolist()


def read_result(payload: bytes) -> BacktestResult:
    try:
        data, meta = columns.read(payload)
    except columns.ColumnError as exc:
        raise BacktestError(f"strategy output: {exc}") from exc
    ids = meta["ids"]
    fills_at: dict[int, list[Fill]] = defaultdict(list)
    names = ("fill.bar", "fill.id", "fill.side", "fill.price", "fill.trigger", "fill.qty", "fill.fee")
    for bar, tag, side, price, trigger, qty, fee in zip(*(data[name].tolist() for name in names)):
        fills_at[int(bar)].append(Fill(int(side), price, qty, fee, ids[int(tag)], trigger))
    opens, highs, lows, closes = (data[name].tolist() for name in ("open", "high", "low", "close"))
    bars = [
        Bar(dt, closes[i], tuple(fills_at.get(i, ())), opens[i], highs[i], lows[i])
        for i, dt in enumerate(wall_clock(data["time"]))
    ]
    return BacktestResult(data, ids, bars)


def _emitter_payload(
    emitter: Path,
    *,
    data_paths: Sequence[Path],
    use_cache: bool,
    emitter_args: Sequence[str] = (),
) -> bytes:
    """Return emitter bytes, reusing a content-keyed cache when allowed."""
    key = (
        cache.emitter_key(emitter, data_paths, emitter_args=emitter_args)
        if use_cache
        else None
    )
    if key is not None:
        payload = cache.read_bytes(key)
        if payload is not None:
            return payload

    process = subprocess.run(
        [sys.executable, str(emitter), *emitter_args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=ROOT,
    )
    if process.stderr:
        sys.stderr.write(process.stderr.decode(errors="replace"))
        sys.stderr.flush()
    if process.returncode not in (0, -13, 141):
        raise BacktestError(f"data emitter exited {process.returncode}: {emitter}")
    if not process.stdout:
        raise BacktestError(f"data emitter produced no bars: {emitter}")
    if key is not None:
        cache.write_bytes(key, process.stdout)
        cache.prune(".bin", keep=CACHED_PAYLOADS)
    return process.stdout


def run_backtest(
    strategy: str,
    cost_args: Sequence[str],
    *,
    emitter: Path,
    data_paths: Sequence[Path] = (),
    use_cache: bool = True,
    emitter_args: Sequence[str] = (),
    parse_output: bool = True,
) -> BacktestResult | None:
    """Run the strategy over the emitter's stream. With `use_cache`, the same
    executable, input and arguments return the cached result."""
    if strategy not in strategies():
        raise BacktestError(f"unknown strategy {strategy!r}")

    payload = _emitter_payload(
        emitter,
        data_paths=data_paths,
        use_cache=use_cache,
        emitter_args=emitter_args,
    )
    try:
        executable = build(strategy)
    except BuildFailed as failed:
        raise BacktestError(str(failed)) from None
    command = [str(executable), "backtest", "--binary", *cost_args]
    key = cache.key("backtest", *cache.file_signature(executable), *command[1:], payload) if use_cache else None
    output = cache.read_bytes(key, suffix=".cols") if key else None
    if output is None:
        process = subprocess.run(command, input=payload, capture_output=True, cwd=ROOT)
        if process.returncode:
            stderr = process.stderr.decode(errors="replace").strip()
            raise BacktestError(f"strategy exited {process.returncode}:\n{stderr}")
        output = process.stdout
        if key:
            cache.write_bytes(key, output, suffix=".cols")
            cache.prune(".cols", keep=CACHED_RESULTS)
    if not parse_output:
        return None
    result = read_result(output)
    if not result.bars:
        raise BacktestError("strategy produced no bars")
    return result
