"""Stress a fixed signal using only observed one-minute closes for fills."""

import io
from dataclasses import asdict
from datetime import datetime, time, timedelta
from functools import lru_cache

import numpy as np
import pandas as pd
import polars as pl
from develop import execute, performance
from engine import OUT

from research.emitters import synthetic_events_emitter as e


def replay_minutes():
    start = datetime(2025, 1, 1)
    raw = pl.read_parquet(e.DATA).filter(pl.col("time") >= e.unix(start))
    front, spot = e.load_minutes(raw, 1)
    nxt, next_spot = e.load_minutes(raw, 2)
    nxt, _ = e.drop_mismatched(nxt, next_spot, spot)
    last = min(max(front), max(nxt))
    front = {dt: minute for dt, minute in front.items() if dt <= last}
    sessions = sorted({dt.date() for dt in front})
    rolls = e.roll_times(sessions, e.expiry_calendar(sessions), 1, time(15, 20))
    e.close_of = lru_cache(None)(e.close_of)
    bars = e.build_bars(front, nxt, rolls)
    stream = io.BytesIO()
    for end, items in sorted(bars.items()):
        previous = items[0][-1]
        for dt, minute, use_next in items:
            if use_next != previous:
                roll = max(r for r, expiry in rolls if r < dt)
                stream.write(
                    e.ROLL.pack(2, e.unix(roll), *e.legs_at(front, roll), *e.legs_at(nxt, roll + timedelta(minutes=1)))
                )
                previous = use_next
            call, put, strike = minute
            # Keep exactly the original signal construction. Each execution
            # segment is a single paired closing price with its own leg fees.
            path = e.synthetic_minute(minute, False)
            original = e.synthetic_minute(minute, True)
            stream.write(e.SPLIT.pack(4, e.unix(dt), *path, *original, call[3], put[3], strike))
        stream.write(e.CLOSE.pack(3, e.unix(end)))
    print(len(bars), len(stream.getvalue()), flush=True)
    orders = pd.read_csv(OUT / "extrema_signals.csv", index_col=0, parse_dates=True).iloc[:, :7]
    rows = []
    day = {}
    for label, signal in [("ml", orders), ("chandelier", None)]:
        l, p = execute("extrema", signal, "2025-01-01", "2026-12-21", 1, stream.getvalue())
        df = pd.DataFrame([asdict(t) for t in l.trades])
        if signal is not None:
            np.testing.assert_allclose(df.pnl.sum(), p.sum(), atol=0.01)
        df.to_csv(OUT / f"minute_test_{label}_trades.csv", index=False)
        rows.append(dict(strategy=label, trades=int((df.exit_tag != "ROLLOVER_SQUAREOFF").sum()), **performance(p)))
        day[label] = p
        print(label, rows[-1], flush=True)
    day["half"] = (day["ml"] + day["chandelier"]) / 2
    rows.append(dict(strategy="half", **performance(day["half"])))
    pd.DataFrame(rows).to_csv(OUT / "minute_results.csv", index=False)
    pd.DataFrame(day).to_csv(OUT / "minute_test_daily.csv", index_label="day")


if __name__ == "__main__":
    replay_minutes()
