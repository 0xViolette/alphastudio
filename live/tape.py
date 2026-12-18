"""The live tape: every index tick and option quote a live run received, in arrival order, one file a day in
the market store (data/market/nse/nifty/tape/), apart from the run that recorded it.

A day being recorded is `<day>.ndjson`: a line {"from": <row>}, then a line for each row, the engine's `Index`
or `Quote` event. When the run stops it becomes `<day>.parquet`; a run started again that day records on in a
new .ndjson, from the row the .parquet ends at. A row keeps its number in its day for good, so a run's input
log says by row number what it received and when (live/inputs.py).

One process records at a time, holding a lock on the .ndjson. A PROD run always records; a UAT run only while
no PROD run is up, and it lets go within a clock tick of one starting."""

from __future__ import annotations

import fcntl
import io
import json
import logging
import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import IO

import polars as pl

from market import store

SOURCE = {"what": "NIFTY index ticks and the quotes of the options a live run subscribed, in arrival order: an "
                  "index tick has a price; a quote an instrument, a bid and an ask (null: no such side)",
          "from": "Nubra PROD market data, recorded by live runs (live/tape.py)",
          "time": "the exchange's time of the tick, in seconds"}
COLUMNS = {"time": pl.Float64, "price": pl.Float64, "expiry": pl.String, "strike": pl.Int64, "right": pl.String,
           "bid": pl.Float64, "ask": pl.Float64}
EVENT = {"event": pl.String, "time": pl.Float64, "price": pl.Float64,
         "instrument": pl.Struct({"expiry": pl.String, "strike": pl.Int64, "right": pl.String}),
         "bid": pl.Float64, "ask": pl.Float64}

PATIENCE = 2.0  # seconds for a PROD run's claim: a UAT run's look at it takes microseconds

log = logging.getLogger("feed").info


def folder() -> Path:
    return store.folder("nse", "nifty", "tape", SOURCE)


def _height(parquet: Path) -> int:
    return pl.scan_parquet(parquet).select(pl.len()).collect().item() if parquet.exists() else 0


# Lines and rows -----------------------------------------------------------------

def _lines(frame: pl.DataFrame) -> Iterator[bytes]:
    """Each row as its NDJSON line, exactly as it was recorded."""
    instrument = pl.concat_str(pl.lit('{"expiry": "'), "expiry", pl.lit('", "strike": '), "strike",
                               pl.lit(', "right": "'), "right", pl.lit('"}'))  # null for an index tick
    for at, price, leg, bid, ask in frame.select("time", "price", instrument.alias("leg"), "bid", "ask").iter_rows():
        if leg is None:
            line = f'{{"event": "Index", "time": {at!r}, "price": {price!r}}}\n'
        else:
            line = (f'{{"event": "Quote", "time": {at!r}, "instrument": {leg}, '
                    f'"bid": {"null" if bid is None else bid}, "ask": {"null" if ask is None else ask}}}\n')
        yield line.encode()


def _frame(lines: list[bytes]) -> pl.DataFrame:
    instrument = pl.col("instrument").struct
    return pl.read_ndjson(io.BytesIO(b"".join(lines)), schema=EVENT).select(
        "time", "price", instrument.field("expiry"), instrument.field("strike"), instrument.field("right"),
        "bid", "ask")


# Who records ----------------------------------------------------------------------

def _locked(file: IO, how: int = fcntl.LOCK_EX) -> bool:
    try:
        fcntl.flock(file, how | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def claim() -> IO:
    """A PROD run's claim on the tape, for as long as the returned file is open."""
    file, until = open(folder() / ".prod", "a"), time.monotonic() + PATIENCE
    while not _locked(file):
        if time.monotonic() > until:
            file.close()
            raise BlockingIOError("another PROD run records it")
        time.sleep(0.01)
    return file


def claimed() -> bool:
    """Whether a PROD run is up."""
    with open(folder() / ".prod", "a") as file:
        return not _locked(file, fcntl.LOCK_SH)


def _lock(path: Path) -> IO[bytes] | None:
    """[path] open to read and append, every write straight to the file, and locked to this process; None while
    another has it."""
    while True:
        file = open(path, "ab+", buffering=0)
        if not _locked(file):
            file.close()
            return None
        try:
            if path.stat().st_ino == os.fstat(file.fileno()).st_ino:
                return file
        except FileNotFoundError:
            pass
        file.close()  # it became a .parquet between opening it and locking it


class Recorder:
    """A day's tape, to append to."""

    def __init__(self, day: str, file: IO[bytes], row: int):
        self.day, self.file, self.row = day, file, row  # [row]: how many rows the day has so far

    def write(self, line: str) -> None:
        self.file.write(line.encode())
        self.row += 1

    def close(self) -> None:
        self.file.close()


def record(day: str) -> Recorder | None:
    """Record [day] on from where its tape ends; None while another process has it."""
    path = folder() / f"{day}.ndjson"
    if (file := _lock(path)) is None:
        return None
    height = _height(path.with_suffix(".parquet"))
    first, rows = _read(file)
    if first is None or first < height:  # new, or already in the .parquet
        file.truncate(0)
        file.write(json.dumps({"from": height}).encode() + b"\n")
        return Recorder(day, file, height)
    return Recorder(day, file, first + len(rows))


def _read(file: IO[bytes]) -> tuple[int | None, list[bytes]]:
    """The first row's number and the rows of an .ndjson, cutting off a line a killed run left half written."""
    file.seek(0)
    data = file.read()
    if torn := len(data) - (data.rfind(b"\n") + 1):
        file.truncate(len(data) - torn)
        data = data[:-torn]
    first, *rows = data.splitlines(keepends=True) or [None]
    return (None if first is None else json.loads(first)["from"]), rows


# Finishing ------------------------------------------------------------------------

def finish() -> None:
    """Every tape nobody records any more, from .ndjson to .parquet. One that fails stays an .ndjson, which reads
    just as well."""
    for path in sorted(folder().glob("*.ndjson")):
        try:
            if (file := _lock(path)) is not None:
                with file:
                    _finish(path, file)
        except Exception as error:
            log(f"the tape of {path.stem} stays in {path.name}: {error!r}")


def _finish(path: Path, file: IO[bytes]) -> None:
    """The .ndjson goes only once every row of it reads back from the .parquet as it was recorded."""
    parquet = path.with_suffix(".parquet")
    height = _height(parquet)
    first, rows = _read(file)
    if first is not None and first > height:
        raise ValueError(f"it starts at row {first}, but {parquet.name} has {height}")
    if rows and first == height:
        log(f"storing the tape of {path.stem} as {parquet.name}: {len(rows):,} rows")
        before = pl.read_parquet(parquet) if height else pl.DataFrame(schema=COLUMNS)
        checked = path.with_suffix(".check")
        store.write(pl.concat([before, _frame(rows)]), checked)
        written = pl.read_parquet(checked)
        if not written.head(height).equals(before) or list(_lines(written.slice(height))) != rows:
            checked.unlink()
            raise ValueError("it does not read back from Parquet as it was recorded")
        checked.replace(parquet)
    path.unlink()


# Reading --------------------------------------------------------------------------

class Rows:
    """A day's rows from [row] on, as lines, read on as the tape grows."""

    def __init__(self, day: str, row: int):
        self.path, self.row, self.lines = folder() / f"{day}.ndjson", row, iter(())

    def take(self, until: int) -> Iterator[bytes]:
        """The rows up to row [until] (or as many as there are)."""
        while self.row < until:
            line = next(self.lines, None)
            if line is None:  # the first rows asked for, or the .ndjson read so far has become a .parquet
                self.lines = self._from(self.row)
                if (line := next(self.lines, None)) is None:
                    self.row = until
                    return
            self.row += 1
            yield line

    def _from(self, row: int) -> Iterator[bytes]:
        parquet = self.path.with_suffix(".parquet")
        if row < _height(parquet):
            yield from _lines(pl.scan_parquet(parquet).slice(row).collect())
            return
        try:
            file = open(self.path, "rb")
        except FileNotFoundError:
            return
        with file:
            for _ in range(row - json.loads(file.readline())["from"]):
                file.readline()
            while (line := file.readline()).endswith(b"\n"):
                yield line
