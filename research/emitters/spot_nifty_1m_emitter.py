"""Emit NIFTY spot one-minute OHLC bars without resampling."""

import csv
import os
import struct
import sys
from datetime import datetime
from pathlib import Path

CSV = Path(__file__).resolve().parents[2] / "data" / "raw" / "nifty50_1min.csv"
STRUCT = struct.Struct("<Qdddd")


def emit(source, out):
    with source.open(newline="") as f:
        for row in csv.DictReader(f):
            dt = datetime.fromisoformat(row["datetime"])
            values = [float(row[key]) for key in ("open", "high", "low", "close")]
            out.write(STRUCT.pack(int(dt.timestamp()), *values))


def main():
    if sys.stdout.isatty():
        print("Refusing to write binary OHLC to terminal", file=sys.stderr)
        raise SystemExit(2)
    try:
        emit(CSV, sys.stdout.buffer)
        sys.stdout.buffer.flush()
    except BrokenPipeError:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())


if __name__ == "__main__":
    main()
