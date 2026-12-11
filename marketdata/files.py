"""One Parquet file of minutes: writing it whole, saying what it holds, and noticing damage.

Prices are whole paise and every number is delta encoded, which made the user's own minutes 34 to 42% smaller than
rupees as decimals and faster to read (docs/adr/0023). Polars can't choose an encoding, so pyarrow writes. Rows are in
order of contract, then time, so a reader after one contract skips the rest of the file."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterable, Iterator
from pathlib import Path

import polars as pl
import pyarrow.parquet as pq
from polars import col as c

SCALE = 100  # paise in a rupee
CONTRACT = ("underlying", "expiry", "strike", "right")
PRICES = ("open", "high", "low", "close", "bid", "ask")
SCHEMA = {"underlying": pl.String, "expiry": pl.String, "strike": pl.Int32, "right": pl.String, "time": pl.Int64,
          "open": pl.Int32, "high": pl.Int32, "low": pl.Int32, "close": pl.Int32, "volume": pl.Int64, "oi": pl.Int64,
          "bid": pl.Int32, "ask": pl.Int32}
TEXT = [name for name, kind in SCHEMA.items() if kind == pl.String]
NUMBERS = [name for name in SCHEMA if name not in TEXT]
BLOCK = 250_000  # rows
NOISE = 1e-4  # of a paisa: what a price as a float may be off by


def in_paise(rupees: pl.DataFrame) -> pl.DataFrame:
    """[rupees], prices and strikes as floats, in the files' columns. Raises ValueError on a price that is no whole
    number of paise: rounding it would change what the broker said."""
    for name in (*PRICES, "strike"):
        paise = rupees[name].cast(pl.Float64) * SCALE
        if (odd := rupees.filter((paise - paise.round()).abs() > NOISE)).height:
            raise ValueError(f"{name} has {odd.height} prices of a fraction of a paisa, such as {odd[name][0]}")
    return rupees.with_columns((c(*PRICES, "strike").cast(pl.Float64) * SCALE).round()).select(*SCHEMA).cast(SCHEMA)


def write(pieces: Iterable[pl.DataFrame], path: Path, about: dict[str, str]) -> str:
    """The rows of [pieces] as the finished file [path], whole or not at all, with [about] inside it; its SHA-256.
    A piece is one or more whole contracts, and those of the next come after them."""
    about = {**about, "schema": "1", "price_scale": str(SCALE), "prices": "paise", "time": "start of the bar, epoch seconds"}
    path.parent.mkdir(parents=True, exist_ok=True)
    part, written = path.with_suffix(".part"), []
    schema = pl.DataFrame(schema=SCHEMA).to_arrow().schema.with_metadata(about)
    with pq.ParquetWriter(part, schema, compression="zstd", compression_level=3, use_dictionary=TEXT, write_page_checksum=True,
                          column_encoding=dict.fromkeys(NUMBERS, "DELTA_BINARY_PACKED")) as file:
        for block in blocks(ordered(pieces, path.name)):
            file.write_table(block.to_arrow().replace_schema_metadata(about), row_group_size=BLOCK)
            written.append((block.height, digest(block)))
    start = 0
    for height, was in written:
        if digest(pl.scan_parquet(part).slice(start, height).collect()) != was:
            raise OSError(f"{path.name} did not read back as it was written")
        start += height
    sync(part)
    part.chmod(0o444)
    checksum = sha256(part)
    part.replace(path)
    sync(path.parent)
    return checksum


def ordered(pieces: Iterable[pl.DataFrame], name: str) -> Iterator[pl.DataFrame]:
    """Each piece in order of contract, then time. Raises ValueError on a minute given twice, or pieces that aren't in
    order themselves."""
    last = None
    for piece in pieces:
        if piece.is_empty():
            continue
        rows = piece.select(*SCHEMA).sort(*CONTRACT, "time")
        if rows.select(pl.struct(*CONTRACT, "time").is_duplicated().any()).item():
            raise ValueError(f"{name}: a contract's minute is there twice")
        first, end = (order(rows.select(*CONTRACT).row(n)) for n in (0, -1))
        if last is not None and first <= last:
            raise ValueError(f"{name}: its pieces are not in order")
        last = end
        yield rows


def order(contract: tuple) -> tuple:
    """What sorts contracts as Polars does, with what they lack first."""
    return tuple((value is not None, value) for value in contract)


def blocks(pieces: Iterable[pl.DataFrame]) -> Iterator[pl.DataFrame]:
    """The same rows, [BLOCK] at a time."""
    waiting = pl.DataFrame(schema=SCHEMA)
    for piece in pieces:
        waiting = pl.concat([waiting, piece])
        while waiting.height >= BLOCK:
            yield waiting.head(BLOCK)
            waiting = waiting.slice(BLOCK)
    if waiting.height:
        yield waiting


def digest(rows: pl.DataFrame) -> str:
    return hashlib.sha256(rows.hash_rows(seed=0).to_numpy().tobytes()).hexdigest()


def about(path: Path) -> dict[str, str]:
    """What the file says it holds."""
    return {key.decode(): value.decode() for key, value in pq.read_metadata(path).metadata.items()
            if not key.startswith(b"ARROW:")}


def intact(path: Path, checksum: str) -> bool:
    return path.exists() and sha256(path) == checksum


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def sync(path: Path) -> None:
    """[path], a file or a folder's list of files, onto the disk itself, so that a power cut can't undo it."""
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
