"""Emit a DD/MM/YYYY OHLC CSV as raw little-endian binary to stdout.

Date and Time are joined into a single timestamp and emitted as Unix
seconds. The source wall clock is IST by default; UTC and JST are available
with --source-timezone. Assumes the CSV is already in chronological order
(per protocol/ohlc.md).

Input timestamps are either separate Date (DD/MM/YYYY) and Time (HHMM)
fields, or a single Time field in M/D/YYYY HH:MM format. Volume is ignored;
the wire format is OHLC only. --resample-30m combines rows into OHLC bars
aligned to :00 and :30. --skip-invalid drops candles with non-finite,
non-positive, or inconsistent OHLC prices and reports the skipped count.

Usage:
    python ohlc_csv_emitter.py > ohlc.bin
    python ohlc_csv_emitter.py --csv data/raw/BTCUSDT_30m_futures.csv \
        --source-timezone UTC > btc.bin

Direct runs in a terminal are refused; stdout must be redirected or piped.
"""

import argparse
import csv
import math
import os
import struct
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

CSV = Path(__file__).resolve().parents[2] / "data" / "raw" / "new_data.csv"
STRUCT = struct.Struct("<Qdddd")
IST = timezone(timedelta(hours=5, minutes=30))
JST = timezone(timedelta(hours=9))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=CSV)
    parser.add_argument("--source-timezone", choices=("IST", "UTC", "JST"), default="IST")
    parser.add_argument("--resample-30m", action="store_true")
    parser.add_argument("--skip-invalid", action="store_true")
    args = parser.parse_args()
    source_timezone = {"IST": IST, "UTC": timezone.utc, "JST": JST}[
        args.source_timezone
    ]

    # Restore default SIGPIPE disposition so a downstream consumer that
    # exits early (e.g. `| head -c 40`) kills us with exit 141 instead of
    # raising BrokenPipeError with a traceback. Guarded for Windows.
    try:
        from signal import SIG_DFL, SIGPIPE, signal

        signal(SIGPIPE, SIG_DFL)
    except (AttributeError, ImportError, OSError, ValueError):
        pass
    if sys.stdout.isatty():
        print(
            "Refusing to write binary OHLC to terminal; "
            "redirect to a file (> ohlc.bin) or pipe to a consumer (| ...).",
            file=sys.stderr,
        )
        raise SystemExit(2)
    out = sys.stdout.buffer
    try:
        with args.csv.open(newline="") as f:
            bucket = None
            ohlc = None
            skipped = 0
            for row in csv.DictReader(f):
                if row.get("Date") is None:
                    stamp = datetime.strptime(row["Time"], "%m/%d/%Y %H:%M")
                else:
                    stamp = datetime.strptime(
                        f"{row['Date']} {row['Time']}", "%d/%m/%Y %H%M"
                    )
                stamp = stamp.replace(tzinfo=source_timezone)
                values = [
                    float(row["Open"]),
                    float(row["High"]),
                    float(row["Low"]),
                    float(row["Close"]),
                ]
                if args.skip_invalid and (
                    not all(math.isfinite(value) for value in values)
                    or min(values) <= 0
                    or values[1] < max(values[0], values[3])
                    or values[2] > min(values[0], values[3])
                    or values[1] < values[2]
                ):
                    skipped += 1
                    continue
                if not args.resample_30m:
                    out.write(STRUCT.pack(int(stamp.timestamp()), *values))
                    continue
                current = stamp.replace(minute=0 if stamp.minute < 30 else 30)
                if current != bucket:
                    if ohlc is not None:
                        out.write(STRUCT.pack(int(bucket.timestamp()), *ohlc))
                    bucket = current
                    ohlc = values
                else:
                    ohlc[1] = max(ohlc[1], values[1])
                    ohlc[2] = min(ohlc[2], values[2])
                    ohlc[3] = values[3]
            if ohlc is not None:
                out.write(STRUCT.pack(int(bucket.timestamp()), *ohlc))
            if skipped:
                print(f"Skipped {skipped} invalid OHLC rows from {args.csv}", file=sys.stderr)
    except BrokenPipeError:
        # Downstream closed the pipe early. Silence the traceback and the
        # second "Exception ignored on flushing sys.stdout" error by
        # redirecting stdout to devnull before exiting.
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except (OSError, ValueError):
            pass
        raise SystemExit(1)


if __name__ == "__main__":
    main()
