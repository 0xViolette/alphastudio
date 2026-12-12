"""Emit NIFTY spot one-minute OHLC bars of regular sessions, without resampling."""

import os
import struct
import sys
from datetime import datetime

import polars as pl

from _spot_ohlc import IST, REGULAR_CLOSE, regular
from workspace import MARKET

DATA = MARKET / "nse" / "nifty" / "1m" / "candles.parquet"
STRUCT = struct.Struct("<Qdddd")


def emit(source, out):
    for row in pl.read_parquet(source, columns=["time", "open", "high", "low", "close"]).iter_rows():
        at = datetime.fromtimestamp(row[0], IST)
        if regular(at) and at.time() != REGULAR_CLOSE:  # a minute is labelled by its start: the last is 15:29
            out.write(STRUCT.pack(*row))


def main():
    if sys.stdout.isatty():
        print("Refusing to write binary OHLC to terminal", file=sys.stderr)
        raise SystemExit(2)
    try:
        emit(DATA, sys.stdout.buffer)
        sys.stdout.buffer.flush()
    except BrokenPipeError:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())


if __name__ == "__main__":
    main()
