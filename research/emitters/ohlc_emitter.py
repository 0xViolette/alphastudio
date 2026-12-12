"""Emit a candles dataset (data/market/.../candles.parquet) as raw little-endian
binary OHLC to stdout, per docs/protocol/ohlc.md. Volume is not on the wire.

--resample-30m combines candles into bars aligned to :00 and :30 (every
source clock here is a whole or half hour off UTC, so epoch alignment is
clock alignment). --skip-invalid drops candles with non-finite,
non-positive or inconsistent prices and reports the count.

Usage:
    python ohlc_emitter.py --data data/market/binance/btcusdt/30m/candles.parquet > btc.bin

Direct runs in a terminal are refused; stdout must be redirected or piped.
"""

import argparse
import math
import os
import struct
import sys
from pathlib import Path

import polars as pl

from workspace import MARKET

DATA = MARKET / "nse" / "nifty-futures" / "30m" / "candles.parquet"
STRUCT = struct.Struct("<Qdddd")
HALF_HOUR = 1800


def valid(o, h, l, c):
    return (all(math.isfinite(v) for v in (o, h, l, c)) and min(o, h, l, c) > 0
            and h >= max(o, c) and l <= min(o, c) and h >= l)


def bars(rows, *, resample):
    """(time, o, h, l, c) as given, or combined into half-hour buckets."""
    if not resample:
        yield from rows
        return
    bucket = ohlc = None
    for t, o, h, l, c in rows:
        start = t - t % HALF_HOUR
        if start != bucket:
            if ohlc is not None:
                yield bucket, *ohlc
            bucket, ohlc = start, [o, h, l, c]
        else:
            ohlc[1], ohlc[2], ohlc[3] = max(ohlc[1], h), min(ohlc[2], l), c
    if ohlc is not None:
        yield bucket, *ohlc


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--resample-30m", action="store_true")
    parser.add_argument("--skip-invalid", action="store_true")
    args = parser.parse_args()
    if sys.stdout.isatty():
        sys.exit("refusing to write binary OHLC to a terminal; redirect it to a file or pipe it")

    rows = pl.read_parquet(args.data, columns=["time", "open", "high", "low", "close"]).rows()
    total = len(rows)
    if args.skip_invalid:
        rows = [row for row in rows if valid(*row[1:])]
    out = sys.stdout.buffer
    try:
        for bar in bars(rows, resample=args.resample_30m):
            out.write(STRUCT.pack(*bar))
        out.flush()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())  # silence the flush at exit
        raise SystemExit(1) from None
    if skipped := total - len(rows):
        print(f"Skipped {skipped} invalid OHLC rows from {args.data}", file=sys.stderr)


if __name__ == "__main__":
    main()
