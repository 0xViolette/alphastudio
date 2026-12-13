"""Fetch a session's NIFTY front-month futures (1 s with l1 bid/ask, and 1 m) into the market store, as
nse/nifty-futures/{1s,1m}/DATE.parquet. DATE defaults to the run's start day, and the front month is the one the
run started on. A read-only history call on the PROD login, run after the close with the live run stopped
(issue 01 of .scratch/live-after-prod, by hand until it is a command).

Usage: .venv/bin/python research/analysis/fetch_session_futures.py RUN_DIR [YYYY-MM-DD]"""

import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from live.nubra.sdk import Nubra, seconds  # noqa: E402
from market import store  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
PRICES = ("open", "high", "low", "close")
SOURCE = {"what": "NIFTY futures candles of the contract expiring on `expiry`, a file a day; 1 s ones with the best "
                  "bid and ask", "from": "Nubra PROD history (research/analysis/fetch_session_futures.py)",
          "time": "start of the candle"}
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

run = Path(sys.argv[1])
header = json.loads(run.joinpath("events.ndjson").open().readline())
front = header["front"]
expiry = datetime.strptime(front, "%Y%m%d")
symbol = f"NIFTY{expiry.year % 100:02d}{MONTHS[expiry.month - 1]}FUT"
day = datetime.strptime(sys.argv[2] if len(sys.argv) > 2 else run.name[:10], "%Y-%m-%d").replace(tzinfo=IST)


def utc(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


nubra = Nubra.login(ROOT / "nubra", "prod")


def fetch(interval: str, fields: tuple[str, ...]) -> list[dict]:
    response = nubra.market_data.historical_data({
        "exchange": "NSE", "type": "FUT", "values": [symbol], "fields": list(fields),
        "startDate": utc(day.replace(hour=9)), "endDate": utc(day.replace(hour=15, minute=40)),
        "interval": interval, "intraDay": False, "realTime": False,
    })
    merged = defaultdict(dict)
    for group in response.result or []:
        for item in group.values or []:
            for _, chart in item.items():
                for field in fields:
                    for point in getattr(chart, field, None) or []:
                        merged[int(seconds(point.timestamp))][field] = point.value / 100.0
    return [{"time": t, **v} for t, v in sorted(merged.items())]


for interval, fields in (("1s", (*PRICES, "l1bid", "l1ask")), ("1m", PRICES)):
    rows = fetch(interval, fields)
    path = store.folder("nse", "nifty-futures", interval, SOURCE) / f"{day:%Y-%m-%d}.parquet"
    schema = {"time": pl.Int64, "expiry": pl.String, **dict.fromkeys(fields, pl.Float64)}
    store.write(pl.DataFrame([{"expiry": front, **row} for row in rows], schema=schema), path)
    quoted = sum(1 for r in rows if "l1bid" in r)
    first, last = (datetime.fromtimestamp(rows[i]["time"], IST).strftime("%H:%M:%S") for i in (0, -1)) if rows else ("-", "-")
    print(f"{symbol} {interval}: {len(rows)} rows ({quoted} with bid/ask), {first} to {last} -> {path.name}")
