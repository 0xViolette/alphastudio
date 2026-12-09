"""Rebuild a live synthetic paper fill and compare it with direct NIFTY futures.

Fetch:  .venv/bin/python research/analysis/live_futures_comparison.py --fetch
Offline: python3 research/analysis/live_futures_comparison.py
"""

from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import html
import json
import math
import re
import struct
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from analytics import columns
from analytics.diagnostics import reference
from analytics.page import json_script, kit_css, kit_js

IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc
BAR = 1800
INITIAL_BALANCE = 3_000_000.0
LEVERAGE = 2.0
RISK = 0.01
ATR_MULTIPLIER = 2.0
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
PRICE_FIELDS = ("open", "high", "low", "close", "l1bid", "l1ask")


def ist(timestamp):
    return datetime.fromtimestamp(timestamp, IST)


def iso(timestamp):
    return ist(timestamp).isoformat() if timestamp is not None else None


def utc_request(timestamp):
    return datetime.fromtimestamp(timestamp, UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def read_ndjson(path):
    with path.open() as handle:
        return [json.loads(line) for line in handle if line.strip()]


def write_ndjson(path, rows):
    with path.open("w") as handle:
        for row in rows:
            handle.write(json.dumps(row, separators=(",", ":")) + "\n")


def run_date(run_dir):
    match = re.search(r"(20\d{2})-(\d{2})-(\d{2})", run_dir.name)
    if match:
        return datetime.strptime(match.group(0), "%Y-%m-%d").date()
    ticks = sorted(run_dir.glob("ticks-*.ndjson"))
    if not ticks:
        raise ValueError(f"cannot infer run date from {run_dir}")
    return datetime.strptime(ticks[0].stem.removeprefix("ticks-"), "%Y%m%d").date()


def load_run(run_dir):
    events = read_ndjson(run_dir / "events.ndjson")
    bars = []
    fills = []
    for event in events[1:]:
        if "bar" in event:
            value = event["bar"]
            bars.append({"t": value["t"], "o": value["o"], "h": value["h"], "l": value["l"], "c": value["c"]})
        elif "fill" in event:
            fills.append({**event, "bar_index": len(bars) - 1})
    if not fills:
        raise ValueError("the comparison requires at least one live fill")
    ticks = sorted(run_dir.glob("ticks-*.ndjson"))
    if not ticks:
        raise FileNotFoundError(f"no ticks file in {run_dir}")
    session = None
    first_index = None
    with ticks[0].open() as handle:
        for line in handle:
            message = json.loads(line)
            if message.get("type") == "session" and session is None:
                session = message
            if message.get("type") == "index":
                first_index = message["time"]
                break
    if session is None or first_index is None:
        raise ValueError("ticks file has no session/index preamble")
    return {"events": events, "bars": bars, "fills": fills, "ticks": ticks[0], "session": session, "first_index": first_index}


def future_symbol(expiry):
    parsed = datetime.strptime(expiry, "%Y%m%d")
    return f"NIFTY{parsed.year % 100:02d}{MONTHS[parsed.month - 1]}FUT"


def previous_expiry(front, sessions):
    """The last Tuesday of the month before [front], or the last session before it (a holiday)."""
    last = datetime.strptime(front, "%Y%m%d").date().replace(day=1) - timedelta(days=1)
    nominal = last - timedelta(days=(last.weekday() - 1) % 7)
    earlier = [d for d in sessions if nominal - timedelta(days=7) < d <= nominal]
    return (max(earlier) if earlier else nominal).strftime("%Y%m%d")


def expiry_roll(expiry):
    parsed = datetime.strptime(expiry, "%Y%m%d")
    return datetime(parsed.year, parsed.month, parsed.day, 15, 20, tzinfo=IST).timestamp()


def sdk_seconds(timestamp):
    value = float(timestamp)
    for threshold, scale in ((1e17, 1e9), (1e14, 1e6), (1e11, 1e3)):
        if value > threshold:
            return value / scale
    return value


def fetch_futures(output, run):
    from live.nubra.sdk import bound, login
    from nubra_python_sdk.marketdata.market_data import MarketData
    from nubra_python_sdk.refdata.instruments import InstrumentData

    day = run_date(output)
    front = run["session"]["front"]
    warmup_dates = sorted({ist(bar["t"]).date() for bar in run["bars"] if ist(bar["t"]).date() < day})
    previous = previous_expiry(front, warmup_dates)
    symbols = [future_symbol(previous), future_symbol(front)]
    start = datetime.combine(min(warmup_dates), datetime.min.time(), IST).timestamp()
    end = datetime.combine(day + timedelta(days=1), datetime.min.time(), IST).timestamp()
    client = login(str((ROOT / "nubra").resolve()))
    market_data = bound(MarketData, type(client))(client)
    instruments = InstrumentData(client).get_instruments_dataframe()
    selected = instruments[(instruments["asset"] == "NIFTY") & (instruments["derivative_type"] == "FUT") & (instruments["expiry"].astype(str) == front)]
    if selected.empty:
        raise ValueError(f"front futures contract {front} is absent from the instrument master")
    instrument = selected.iloc[0]

    def request(interval, fields):
        payload = {
            "exchange": "NSE",
            "type": "FUT",
            "values": symbols if interval == "1m" else [future_symbol(front)],
            "fields": fields,
            "startDate": utc_request(start if interval == "1m" else datetime.combine(day, datetime.min.time(), IST).replace(hour=9).timestamp()),
            "endDate": utc_request(end if interval == "1m" else datetime.combine(day, datetime.min.time(), IST).replace(hour=15, minute=40).timestamp()),
            "interval": interval,
            "intraDay": False,
            "realTime": False,
        }
        response = market_data.historical_data(payload)
        merged = defaultdict(dict)
        for group in response.result or []:
            for item in group.values or []:
                for symbol, chart in item.items():
                    for field in fields:
                        for point in getattr(chart, field, None) or []:
                            timestamp = int(sdk_seconds(point.timestamp))
                            merged[(symbol, timestamp)][field] = point.value / 100.0
        rows = [{"symbol": symbol, "time": timestamp, **values} for (symbol, timestamp), values in sorted(merged.items())]
        return payload, rows

    request_1m, rows_1m = request("1m", ["open", "high", "low", "close"])
    request_1s, rows_1s = request("1s", list(PRICE_FIELDS))
    write_ndjson(output / "futures-1m.ndjson", rows_1m)
    write_ndjson(output / "futures-1s.ndjson", rows_1s)
    metadata = {
        "front_expiry": front,
        "previous_expiry": previous,
        "front_symbol": future_symbol(front),
        "previous_symbol": future_symbol(previous),
        "lot_size": int(instrument["lot_size"]),
        "tick_size": float(instrument["tick_size"]) / 100.0,
        "ref_id": int(instrument["ref_id"]),
        "requests": {"1m": request_1m, "1s": request_1s},
        "rows": {"1m": len(rows_1m), "1s": len(rows_1s)},
        "fetched_at": datetime.now(IST).isoformat(),
        "minute_filter": "09:15 <= IST minute < 15:30",
    }
    write_json(output / "fetch.json", metadata)
    return metadata


def load_futures(output):
    metadata = json.loads((output / "fetch.json").read_text())
    rows_1m = read_ndjson(output / "futures-1m.ndjson")
    rows_1s = read_ndjson(output / "futures-1s.ndjson")
    return metadata, rows_1m, rows_1s


def futures_fee(side, price, lots, lot_size=65):
    turnover = price * lots * lot_size
    brokerage = 20.0
    txn = 0.183e-4 * turnover
    sebi = 0.01e-4 * turnover
    stt = 5.0e-4 * turnover if side == "sell" else 0.0
    stamp = 0.2e-4 * turnover if side == "buy" else 0.0
    return brokerage + txn + sebi + stt + stamp + 0.18 * (brokerage + txn + sebi)


def option_leg_fee(side, price, lots, lot_size=65):
    turnover = price * lots * lot_size
    brokerage = 20.0
    txn = 3.553e-4 * turnover
    sebi = 0.01e-4 * turnover
    stt = 15.0e-4 * turnover if side == "sell" else 0.0
    stamp = 0.3e-4 * turnover if side == "buy" else 0.0
    return brokerage + txn + sebi + stt + stamp + 0.18 * (brokerage + txn + sebi)


def synthetic_analysis(run, day):
    fill_event = run["fills"][0]
    fill = fill_event["fill"]
    pair = fill_event["pair"]
    strike = int(pair["strike"])
    expiry = pair["expiry"]
    side = fill["side"]
    lots = fill["lots"]
    close = datetime.combine(day, datetime.min.time(), IST).replace(hour=15, minute=30).timestamp()
    start = run["bars"][fill_event["bar_index"]]["t"]
    next_bars = [bar["t"] for bar in run["bars"][fill_event["bar_index"] + 1 :]]
    end = next_bars[0] if next_bars else close
    latest = {}
    quotes = {"CE": [], "PE": []}
    previous_mid = None
    candidates = []
    chart = []
    with run["ticks"].open() as handle:
        for line_number, line in enumerate(handle, 1):
            message = json.loads(line)
            if message.get("type") != "quote" or message["expiry"] != expiry or int(message["strike"]) != strike:
                continue
            right = message["right"]
            quotes[right].append(message)
            if start - 600 <= message["time"] <= end:
                latest[right] = message
                if len(latest) < 2:
                    continue
                call, put = latest["CE"], latest["PE"]
                mid = strike + (call["bid"] + call["ask"]) / 2 - (put["bid"] + put["ask"]) / 2
                chart.append({"time": message["time"], "mid": mid})
                executable = strike + call["ask"] - put["bid"] if side == "buy" else strike + call["bid"] - put["ask"]
                call_side = side
                put_side = "sell" if side == "buy" else "buy"
                call_touch = call["ask"] if side == "buy" else call["bid"]
                put_touch = put["bid"] if side == "buy" else put["ask"]
                fees = option_leg_fee(call_side, call_touch, lots) + option_leg_fee(put_side, put_touch, lots)
                crossed = previous_mid is not None and ((side == "buy" and previous_mid < fill["trigger"] <= mid) or (side == "sell" and previous_mid > fill["trigger"] >= mid))
                if abs(executable - fill["price"]) < 1e-6 and abs(fees - fill["fees"]) < 1e-6:
                    candidates.append({"time": message["time"], "line": line_number, "mid": mid, "crossed": crossed, "call": call, "put": put, "call_touch": call_touch, "put_touch": put_touch})
                previous_mid = mid
    crossed = [candidate for candidate in candidates if candidate["crossed"]]
    if not crossed and not candidates:
        raise ValueError("could not reconcile the synthetic fill to its option quotes")
    selected = (crossed or candidates)[0]
    close_quotes = {}
    final_quotes = {}
    for right, series in quotes.items():
        before = [quote for quote in series if quote["time"] <= close]
        if not before:
            raise ValueError(f"no {right} quote before the regular close")
        close_quotes[right] = max(before, key=lambda quote: quote["time"])
        final_quotes[right] = max(series, key=lambda quote: quote["time"])

    def mark(mark_quotes):
        call, put = mark_quotes["CE"], mark_quotes["PE"]
        liquidation = strike + call["bid"] - put["ask"] if side == "buy" else strike + call["ask"] - put["bid"]
        mid = strike + (call["bid"] + call["ask"]) / 2 - (put["bid"] + put["ask"]) / 2
        exit_call = call["bid"] if side == "buy" else call["ask"]
        exit_put = put["ask"] if side == "buy" else put["bid"]
        exit_side = "sell" if side == "buy" else "buy"
        exit_fees = option_leg_fee(exit_side, exit_call, lots) + option_leg_fee("buy" if exit_side == "sell" else "sell", exit_put, lots)
        direction = 1 if side == "buy" else -1
        gross = direction * (liquidation - fill["price"]) * lots * 65
        return {
            "time": max(call["time"], put["time"]),
            "call_bid": call["bid"], "call_ask": call["ask"], "put_bid": put["bid"], "put_ask": put["ask"],
            "liquidation": liquidation, "mid": mid, "gross": gross,
            "after_entry_fees": gross - fill["fees"], "exit_fees": exit_fees,
            "net_liquidation": gross - fill["fees"] - exit_fees,
        }

    return {
        "fill": fill_event,
        "entry_time": selected["time"],
        "entry_line": selected["line"],
        "entry_legs": {"call": selected["call_touch"], "put": selected["put_touch"]},
        "entry_mid": selected["mid"],
        "close": mark(close_quotes),
        "final": mark(final_quotes),
        "chart": [point for point in chart if selected["time"] - 300 <= point["time"] <= selected["time"] + 300],
    }


def close_at(series, minute):
    for back in range(0, 30 * 60, 60):
        row = series.get(minute - back)
        if row is not None and "close" in row:
            return row["close"]
    return None


def aggregate(rows):
    grouped = defaultdict(list)
    for row in sorted(rows, key=lambda item: item["time"]):
        end = (row["time"] // BAR + 1) * BAR
        grouped[end].append(row)
    bars = []
    for end, values in sorted(grouped.items()):
        bars.append({
            "t": end,
            "o": values[0]["open"],
            "h": max(value["high"] for value in values),
            "l": min(value["low"] for value in values),
            "c": values[-1]["close"],
            "samples": len(values),
        })
    return bars


def build_futures_bars(run, metadata, rows_1m, rows_1s, day):
    front = metadata["front_symbol"]
    previous = metadata["previous_symbol"]
    by_symbol = defaultdict(dict)
    for row in rows_1m:
        if all(field in row for field in ("open", "high", "low", "close")):
            by_symbol[row["symbol"]][row["time"]] = row
    roll = expiry_roll(metadata["previous_expiry"])
    old_close = close_at(by_symbol[previous], int(roll))
    new_close = close_at(by_symbol[front], int(roll))
    if old_close is None or new_close is None:
        raise ValueError("cannot calculate the futures roll gap at 15:20")
    gap = new_close - old_close
    warmup_dates = {ist(bar["t"]).date() for bar in run["bars"] if ist(bar["t"]).date() < day}
    minutes = sorted(set(by_symbol[front]) | set(by_symbol[previous]))
    continuous = []
    for minute in minutes:
        date = ist(minute).date()
        wall = ist(minute)
        if date not in warmup_dates or not (9 * 60 + 15 <= wall.hour * 60 + wall.minute < 15 * 60 + 30):
            continue
        use_previous = minute < roll
        symbol = previous if use_previous else front
        row = by_symbol[symbol].get(minute)
        if row is None:
            continue
        adjustment = gap if use_previous else 0.0
        continuous.append({"time": minute, **{field: row[field] + adjustment for field in ("open", "high", "low", "close")}})
    today = [row for row in rows_1s if row["symbol"] == front and run["first_index"] <= row["time"] < datetime.combine(day, datetime.min.time(), IST).replace(hour=15, minute=30).timestamp() and all(field in row for field in ("open", "high", "low", "close"))]
    bars = aggregate(continuous + today)
    expected = [bar["t"] for bar in run["bars"]]
    actual = [bar["t"] for bar in bars]
    if actual != expected:
        missing = sorted(set(expected) - set(actual))
        extra = sorted(set(actual) - set(expected))
        raise ValueError(f"futures bar boundaries do not match live: missing={missing}, extra={extra}, counts={len(actual)}/{len(expected)}")
    return bars, {"roll_time": roll, "previous_close": old_close, "front_close": new_close, "gap": gap, "warmup_1m_samples": len(continuous), "today_1s_ohlc_samples": len(today)}


def bar_tuples(bars):
    return [(bar["t"], bar["o"], bar["h"], bar["l"], bar["c"]) for bar in bars]


def sizing(indicators, index, lot_size=65):
    atr = indicators["atr"][index]
    le = indicators["le"][index]
    se = indicators["se"][index]
    mov = indicators["mov"][index]
    if any(value is None for value in (atr, le, se, mov)):
        raise ValueError("indicators are not ready at the signal bar")
    net_equity = INITIAL_BALANCE * LEVERAGE
    qty1 = net_equity * RISK / (ATR_MULTIPLIER * atr * lot_size)
    qty2 = net_equity / (le * lot_size)
    qty3 = net_equity / (se * lot_size)
    floors = [math.floor(qty1), math.floor(qty2), math.floor(qty3)]
    return {
        "bar_time": indicators["bars"][index][0],
        "close": indicators["bars"][index][4],
        "atr1": indicators["atr1"][index], "atr": atr, "ema65": mov, "le": le, "se": se,
        "net_equity": net_equity, "risk_budget": net_equity * RISK,
        "qty_risk": qty1, "qty_long_notional": qty2, "qty_short_notional": qty3,
        "floor_risk": floors[0], "floor_long_notional": floors[1], "floor_short_notional": floors[2],
        "lots": max(min(floors), 2),
        "binding": "risk" if floors[0] == min(floors) else ("long_notional" if floors[1] <= floors[2] else "short_notional"),
        "stop_distance": ATR_MULTIPLIER * atr,
        "two_atr_risk_at_final_lots": ATR_MULTIPLIER * atr * lot_size * max(min(floors), 2),
        "leverage_for_four_lots": 4 * le * lot_size / INITIAL_BALANCE,
    }


def quote_series(rows_1s, symbol):
    return sorted((row for row in rows_1s if row["symbol"] == symbol and "l1bid" in row and "l1ask" in row), key=lambda row: row["time"])


def quote_before(series, timestamp):
    index = bisect.bisect_right([row["time"] for row in series], timestamp) - 1
    if index < 0:
        raise ValueError(f"no futures quote at or before {iso(timestamp)}")
    return series[index]


def quote_after(series, timestamp):
    index = bisect.bisect_left([row["time"] for row in series], timestamp)
    if index >= len(series):
        raise ValueError(f"no futures quote at or after {iso(timestamp)}")
    return series[index]


def futures_result(side, lots, entry_price, entry_fee, close_quote):
    direction = 1 if side == "buy" else -1
    exit_side = "sell" if side == "buy" else "buy"
    exit_price = close_quote["l1bid"] if side == "buy" else close_quote["l1ask"]
    gross = direction * (exit_price - entry_price) * lots * 65
    exit_fee = futures_fee(exit_side, exit_price, lots)
    return {
        "close_time": close_quote["time"], "close_bid": close_quote["l1bid"], "close_ask": close_quote["l1ask"],
        "exit_price": exit_price, "gross": gross, "after_entry_fees": gross - entry_fee,
        "exit_fees": exit_fee, "net_liquidation": gross - entry_fee - exit_fee,
    }


def touch_entry(side, lots, quote):
    price = quote["l1ask"] if side == "buy" else quote["l1bid"]
    mid = (quote["l1bid"] + quote["l1ask"]) / 2
    return {
        "time": quote["time"], "side": side, "lots": lots, "bid": quote["l1bid"], "ask": quote["l1ask"],
        "mid": mid, "fill_price": price, "touch_cost_points": abs(price - mid),
        "touch_cost_value": abs(price - mid) * lots * 65, "entry_fees": futures_fee(side, price, lots),
    }


def native_entry(series, signal_bar, sizing_result, close):
    side = "buy" if signal_bar["c"] > sizing_result["ema65"] else ("sell" if signal_bar["c"] < sizing_result["ema65"] else None)
    if side is None:
        return None
    trigger = sizing_result["le"] if side == "buy" else sizing_result["se"]
    for quote in series:
        if quote["time"] < signal_bar["t"] + 2 or quote["time"] > close:
            continue
        mid = (quote["l1bid"] + quote["l1ask"]) / 2
        if (side == "buy" and mid >= trigger) or (side == "sell" and mid <= trigger):
            return {**touch_entry(side, sizing_result["lots"], quote), "trigger": trigger}
    return None


def rounded_tick(price, tick, side):
    ticks = price / tick
    return (math.ceil(ticks - 1e-10) if side == "buy" else math.floor(ticks + 1e-10)) * tick


def backtest_entry(bars, signal_index, sizing_result, signal_bar, tick):
    side = "buy" if signal_bar["c"] > sizing_result["ema65"] else "sell"
    trigger = sizing_result["le"] if side == "buy" else sizing_result["se"]
    for bar in bars[signal_index + 1 :]:
        raw = None
        if side == "buy":
            if bar["o"] > trigger:
                raw = bar["o"]
            elif bar["l"] <= trigger <= bar["h"]:
                raw = trigger
        else:
            if bar["o"] < trigger:
                raw = bar["o"]
            elif bar["l"] <= trigger <= bar["h"]:
                raw = trigger
        if raw is None:
            continue
        direction = 1 if side == "buy" else -1
        unrounded = raw + direction * (tick + 0.01 * (bar["h"] - bar["l"]))
        price = rounded_tick(unrounded, tick, side)
        return {
            "time": bar["t"], "side": side, "lots": sizing_result["lots"], "trigger": trigger,
            "raw_fill": raw, "bar_range": bar["h"] - bar["l"], "fill_price": price,
            "slippage_points": direction * (price - raw),
            "entry_fees": futures_fee(side, price, sizing_result["lots"]),
        }
    return None


def engine_check(bars, index, expected_header):
    executable = ROOT / "_build/default/research/strategies/baseline.exe"
    if not executable.exists():
        return {"available": False}
    blob = b"".join(struct.pack("<qdddd", *bar) for bar in bar_tuples(bars))
    process = subprocess.run([str(executable), "backtest", "--binary", "--costs", "none"], input=blob, capture_output=True)
    if process.returncode != 0:
        return {"available": True, "error": process.stderr.decode(errors="replace"), "returncode": process.returncode}
    data, _ = columns.read(process.stdout)
    digest = hashlib.md5(executable.read_bytes()).hexdigest()
    return {
        "available": True, "binary_md5": digest, "live_event_md5": expected_header,
        "same_binary": digest == expected_header,
        "observations": {name.removeprefix("obs."): float(data[name][index]) if math.isfinite(data[name][index]) else None for name in data if name.startswith("obs.")},
    }


def chart_data(run, futures_bars, synthetic, futures_1s, native, controlled):
    entry_time = synthetic["entry_time"]
    futures_mid = [{"time": row["time"], "mid": (row["l1bid"] + row["l1ask"]) / 2} for row in futures_1s if entry_time - 300 <= row["time"] <= entry_time + 300 and "l1bid" in row and "l1ask" in row]
    start = max(0, len(run["bars"]) - 40)
    return {
        "entry": {
            "synthetic": synthetic["chart"], "futures": futures_mid,
            "synthetic_entry": {"time": entry_time, "price": synthetic["fill"]["fill"]["price"]},
            "controlled_entry": {"time": controlled["time"], "price": controlled["fill_price"]},
            "native_entry": None if native is None else {"time": native["time"], "price": native["fill_price"]},
            "synthetic_trigger": run["fills"][0]["fill"]["trigger"],
        },
        "bars": [
            {"time": run["bars"][i]["t"], "synthetic": run["bars"][i]["c"], "futures": futures_bars[i]["c"]}
            for i in range(start, len(run["bars"]))
        ],
    }


def money(value):
    return f"₹{value:,.0f}"


def signed_money(value):
    return f"{'+' if value >= 0 else '−'}₹{abs(value):,.0f}"


def number(value, digits=2):
    return f"{value:,.{digits}f}"


def build_report_data(run, live_sizing, futures_sizing, synthetic, controlled, controlled_next, native, backtest, results, metadata, roll, engine, day):
    live_fill = run["fills"][0]["fill"]
    controlled_result = results["controlled"]
    native_result = results["native"]
    gross_delta = controlled_result["gross"] - synthetic["close"]["gross"]
    entry_fee_delta = controlled["entry_fees"] - live_fill["fees"]
    exit_fee_delta = controlled_result["exit_fees"] - synthetic["close"]["exit_fees"]
    net_delta = controlled_result["net_liquidation"] - synthetic["close"]["net_liquidation"]
    futures_exit_stt = 5.0e-4 * controlled_result["exit_price"] * controlled["lots"] * 65
    cards = [
        {"label": "Verified live size", "value": f"{live_sizing['lots']} lots", "note": f"{live_sizing['binding'].replace('_', ' ')} cap · {int(live_sizing['lots'] * 65)} units", "sign": 0},
        {"label": "ATR-risk cap", "value": f"{live_sizing['qty_risk']:.2f} → {live_sizing['floor_risk']}", "note": f"ATR {live_sizing['atr']:.2f} · risk was not binding", "sign": 0},
        {"label": "Controlled futures net", "value": money(controlled_result["net_liquidation"]), "note": "same signal + 3 lots · 15:30 liquidation mark", "sign": 1 if controlled_result["net_liquidation"] >= 0 else -1},
        {"label": "Futures-native size", "value": "No fill" if native is None else f"{native['lots']} lots", "note": "no futures-native entry" if native is None else f"filled {iso(native['time'])[11:19]} · {synthetic['entry_time'] - native['time']:.1f}s before synthetic", "sign": 0},
    ]
    sizing_rows = []
    for label, values in (("Live synthetic", live_sizing), ("Futures-native", futures_sizing)):
        sizing_rows.append([label, number(values["atr"]), number(values["le"]), number(values["se"]), number(values["qty_risk"], 3), number(values["qty_long_notional"], 3), number(values["qty_short_notional"], 3), str(values["lots"])])
    comparison_rows = [[
        "Actual synthetic", iso(synthetic["entry_time"])[11:19], str(live_fill["lots"]), number(live_fill["price"]),
        number(live_fill["price"] - live_fill["trigger"], 3), money(live_fill["fees"]),
        money(synthetic["close"]["gross"]), money(synthetic["close"]["net_liquidation"]),
    ], [
        "Futures · controlled", iso(controlled["time"])[11:19], str(controlled["lots"]), number(controlled["fill_price"]),
        number(controlled["touch_cost_points"], 3), money(controlled["entry_fees"]),
        money(controlled_result["gross"]), money(controlled_result["net_liquidation"]),
    ]]
    if native is not None:
        comparison_rows.append([
            "Futures · native touch", iso(native["time"])[11:19], str(native["lots"]), number(native["fill_price"]),
            number(native["touch_cost_points"], 3), money(native["entry_fees"]),
            money(native_result["gross"]), money(native_result["net_liquidation"]),
        ])
    if backtest is not None:
        backtest_result = results["backtest"]
        comparison_rows.append([
            "Futures · native 30m model", iso(backtest["time"])[11:19], str(backtest["lots"]), number(backtest["fill_price"]),
            number(backtest["slippage_points"], 3), money(backtest["entry_fees"]),
            money(backtest_result["gross"]), money(backtest_result["net_liquidation"]),
        ])
    cost_rows = [
        ["Gross P&L at 15:30", money(synthetic["close"]["gross"]), money(controlled_result["gross"]), signed_money(gross_delta)],
        ["Entry fees", money(live_fill["fees"]), money(controlled["entry_fees"]), signed_money(-entry_fee_delta)],
        ["Estimated exit fees", money(synthetic["close"]["exit_fees"]), money(controlled_result["exit_fees"]), signed_money(-exit_fee_delta)],
        ["Estimated net liquidation", money(synthetic["close"]["net_liquidation"]), money(controlled_result["net_liquidation"]), signed_money(net_delta)],
    ]
    return {
        "title": "Synthetic options vs direct futures",
        "subtitle": f"{day.isoformat()} · baseline live paper reconstruction · all times IST",
        "cards": cards,
        "sizing_rows": sizing_rows,
        "comparison_rows": comparison_rows,
        "cost_rows": cost_rows,
        "cost_explanation": f"Controlled futures versus synthetic: gross effect {signed_money(gross_delta)}, entry-fee effect {signed_money(-entry_fee_delta)}, exit-fee effect {signed_money(-exit_fee_delta)}, and net effect {signed_money(net_delta)}. Futures sell-side STT alone is {money(futures_exit_stt)} because it is charged on full futures notional.",
        "formula": {
            "net_equity": money(live_sizing["net_equity"]),
            "risk_budget": money(live_sizing["risk_budget"]),
            "risk": f"(6,000,000 × 1%) ÷ (2 × {live_sizing['atr']:.6f} × 65) = {live_sizing['qty_risk']:.6f} → floor {live_sizing['floor_risk']}",
            "long": f"6,000,000 ÷ ({live_sizing['le']:.3f} × 65) = {live_sizing['qty_long_notional']:.6f} → floor {live_sizing['floor_long_notional']}",
            "short": f"6,000,000 ÷ ({live_sizing['se']:.3f} × 65) = {live_sizing['qty_short_notional']:.6f} → floor {live_sizing['floor_short_notional']}",
            "final": f"max(min({live_sizing['floor_risk']}, {live_sizing['floor_long_notional']}, {live_sizing['floor_short_notional']}), 2) = {live_sizing['lots']} lots",
        },
        "details": [
            ["Live ATR / EMA65", f"{live_sizing['atr']:.6f} / {live_sizing['ema65']:.6f}", "13:00 signal bar"],
            ["Live 2×ATR distance", f"{live_sizing['stop_distance']:.3f} points", f"{money(live_sizing['two_atr_risk_at_final_lots'])} at 3 lots"],
            ["Leverage needed for 4 lots", f"{live_sizing['leverage_for_four_lots']:.3f}×", "at the same LE and account balance; actual 2.0×"],
            ["Futures contract", metadata["front_symbol"], f"lot {metadata['lot_size']} · tick ₹{metadata['tick_size']:.2f}"],
            ["Futures roll gap", f"{roll['gap']:+.2f}", f"{metadata['previous_symbol']} → {metadata['front_symbol']} at 15:20"],
            ["Next-second controlled fill", number(controlled_next["fill_price"]), f"{money(controlled_next['entry_fees'])} entry fees · sensitivity only"],
            ["Controlled futures vs synthetic price", f"{controlled['fill_price'] - live_fill['price']:+.2f} points", "different instrument price series, not a like-for-like slippage adjustment"],
            ["Native entry timing", "no fill" if native is None else f"{synthetic['entry_time'] - native['time']:.1f}s earlier", "futures-native LE differs from synthetic LE"],
            ["Futures sell-side STT", money(futures_exit_stt), "0.05% of full futures notional at the 15:30 exit mark"],
            ["Engine cross-check", "matching binary" if engine.get("same_binary") else "different binary hash", f"obs.tradecon {engine.get('observations', {}).get('tradecon', 'n/a')}; independent reconstruction is primary"],
        ],
        "methodology": [
            "Controlled futures keeps the synthetic fill timestamp and live quantity. Its primary fill uses the latest futures L1 quote at or before that timestamp; the next quote is shown separately as sensitivity.",
            "Futures-native uses eight prior sessions, the same 15:20 expiry-roll convention, today's partial startup bar, futures-built ATR/channels/EMA, and 1-second L1 mid for stop detection.",
            "The 30-minute model applies the existing futures assumptions: one tick plus 1% of the triggering bar's range, rounded adversely to the instrument tick. Its bar timestamp is a bar label, not a claimed exact execution second.",
            "Near-touch fills use the displayed L1 ask for buys and bid for sells, with no added latency or market impact. Close P&L uses the 15:30 bid for a long exit; estimated net includes entry and exit fees.",
            "The original live binary is not archived in this run directory. The current engine observations corroborate the independent calculation but are not represented as a bit-for-bit replay.",
            "This is a historical counterfactual, not a claim that quoted size was available or that the strategy would have produced identical subsequent decisions after a different fill.",
        ],
        "files": [
            ["analysis.json", "All sizing, fills, fee calculations, and comparison outputs"],
            ["sizing.csv", "Spreadsheet-friendly indicator and lot-cap audit"],
            ["report-data.json", "Chart series and rendered report content"],
            ["futures-30m.ndjson", "Roll-adjusted futures bars used by the reconstruction"],
            ["futures-1m.ndjson", "Retained Nubra 1-minute source history"],
            ["futures-1s.ndjson", "Retained Nubra 1-second OHLC and L1 source history"],
            ["fetch.json", "Instrument metadata and request lineage"],
        ],
    }


REPORT_CSS = r"""
.page-header{margin-bottom:var(--s6)}.page-header h1{font-size:26px;letter-spacing:-.035em;margin-top:var(--s1)}
#report-subtitle{color:var(--muted);margin-top:var(--s1)}.report-nav{display:flex;gap:var(--s2);flex-wrap:wrap;margin-top:var(--s4)}
.report-nav a,.button{padding:6px 10px;border:1px solid var(--border);border-radius:var(--radius-small);background:var(--glass);cursor:pointer}
.report-nav a:hover,.button:hover{border-color:var(--accent)}.hero-grid{display:grid;grid-template-columns:1.2fr .8fr;gap:var(--s3)}
.decision{padding:var(--s6);border:1px solid var(--glass-edge);border-radius:var(--radius);background:linear-gradient(135deg,var(--glass-strong),var(--glass));box-shadow:var(--glass-shadow)}
.decision .kicker{color:var(--accent);text-transform:uppercase;letter-spacing:.12em;font-size:10px;font-weight:600}.decision h2{font-size:20px;margin:var(--s2) 0}.decision p{color:var(--muted);max-width:68ch}
.formula{display:grid;gap:var(--s2);font:12px/1.6 var(--mono)}.formula div{padding:var(--s2) var(--s3);background:var(--raised);border-radius:var(--radius-small);overflow-wrap:anywhere}
.split{display:grid;grid-template-columns:1fr 1fr;gap:var(--s3)}.chart{height:320px}.chart.short{height:240px}
.badge{display:inline-flex;padding:2px 7px;border-radius:999px;background:var(--raised);color:var(--strong);font:10px var(--mono);text-transform:uppercase;letter-spacing:.06em}
.insight{border-left:2px solid var(--accent);padding-left:var(--s3);color:var(--muted)}.file-links{display:grid;gap:var(--s2)}
.file-links a{display:grid;grid-template-columns:190px 1fr;gap:var(--s3);padding:var(--s2) 0;border-bottom:1px solid var(--border)}
.file-links a:hover{color:var(--accent)}.method{margin:0;padding-left:18px;color:var(--muted)}.method li+li{margin-top:var(--s2)}
.footer{color:var(--muted);font-size:11px;padding:var(--s6) 0}.table-scroll td:first-child{white-space:nowrap}
@media(max-width:900px){.hero-grid,.split{grid-template-columns:1fr}.file-links a{grid-template-columns:1fr}.page-header h1{font-size:22px}}
@media print{.report-nav,#theme-toggle{display:none}.chart{height:260px}.decision{box-shadow:none}}
"""

REPORT_JS = r"""
const data = JSON.parse(document.getElementById('report-data').textContent);
const charts = JSON.parse(document.getElementById('chart-data').textContent);
const root = document.getElementById('report');
const chartInstances = [];
function addPanel(title, hint) { const p = panel(title, {hint}); root.append(p.section); return p.body; }
function addTable(body, headers, rows, align=[]) { body.append(dataTable(headers, rows, align)); }
function time(t) { return Math.floor(t + 19800); }
function linePoints(rows, key='mid') { const out=[]; let last; const ordered=rows.slice().sort((a,b)=>a.time-b.time); for (const r of ordered) { const t=time(r.time); if(t===last) out[out.length-1]={time:t,value:r[key]}; else out.push({time:t,value:r[key]}); last=t; } return out; }
function showAll(chart,points){if(points.length){const first=points[0].time,last=points[points.length-1].time,pad=Math.max((last-first)*0.03,1);chart.timeScale().setVisibleRange({from:first-pad,to:last+pad});}else chart.timeScale().fitContent();}
function makeChart(id, series, markers=[]) {
  const host=document.getElementById(id); const chart=LightweightCharts.createChart(host,chartOptions({timeScale:{secondsVisible:true}}));
  const made=[];
  series.forEach((s,i)=>{const line=chart.addSeries(LightweightCharts.LineSeries,{color:seriesColor(i),lineWidth:2,priceLineVisible:false,lastValueVisible:true,crosshairMarkerVisible:true});line.setData(s.points);if(s.trigger!==undefined)line.createPriceLine({price:s.trigger,color:seriesColor(i),lineWidth:1,lineStyle:LightweightCharts.LineStyle.Dashed,axisLabelVisible:true,title:s.title});made.push(line);});
  if(markers.length && made[0]) LightweightCharts.createSeriesMarkers(made[0],markers);
  showAll(chart,series[0].points);
  chartInstances.push({chart,made,series}); return chart;
}
document.getElementById('report-title').textContent=data.title;
document.getElementById('report-subtitle').textContent=data.subtitle;
root.append(cards(data.cards));
const verdict=addPanel('Sizing verdict','the constraint that actually produced 3 lots');
const hero=document.createElement('div');hero.className='hero-grid';
hero.innerHTML=`<div class="decision"><span class="kicker">Not an ATR limit</span><h2>Notional leverage capped the trade at 3.</h2><p>The ATR rule allows ${data.sizing_rows[0][4]} raw lots (${data.formula.risk.split('→')[1].trim()} after flooring). The long and short notional rules both floor to 3, so they bind before risk does. Raising only ATR-based risk tolerance would not change this fill.</p></div><div class="formula"><div>${data.formula.risk}</div><div>${data.formula.long}</div><div>${data.formula.short}</div><div><strong>${data.formula.final}</strong></div></div>`;
verdict.append(hero);
const sizingBody=addPanel('Indicator and sizing audit','raw quantity → floor → final lot count');
addTable(sizingBody,['Series','ATR','LE','SE','Risk qty','Long cap','Short cap','Lots'],data.sizing_rows,[0,1,1,1,1,1,1,1]);
const entryBody=addPanel('Entry and same-day outcome','controlled execution and independent futures-native reconstruction');
addTable(entryBody,['Scenario','Entry IST','Lots','Fill','Slip / touch ₹pts','Entry fees','Gross @ 15:30','Est. net liquidation'],data.comparison_rows,[0,0,1,1,1,1,1,1]);
const costBody=addPanel('Why direct futures nets less','gross advantage, fee drag, and final controlled difference');
const costInsight=document.createElement('p');costInsight.className='insight';costInsight.textContent=data.cost_explanation;costBody.append(costInsight);
addTable(costBody,['Controlled bridge','Synthetic','Direct futures','Effect on net'],data.cost_rows,[0,1,1,1]);
const entryChart=addPanel('The seconds around entry','synthetic mid vs futures L1 mid · dashed line = synthetic trigger');
const host1=document.createElement('div');host1.id='entry-chart';host1.className='chart';entryChart.append(host1);
const s1=linePoints(charts.entry.synthetic), f1=linePoints(charts.entry.futures);
const entryMarkers=[{time:time(charts.entry.synthetic_entry.time),position:'belowBar',color:seriesColor(0),shape:'arrowUp',text:`Synthetic ${charts.entry.synthetic_entry.price.toFixed(2)}`}];
if(charts.entry.native_entry)entryMarkers.push({time:time(charts.entry.native_entry.time),position:'aboveBar',color:seriesColor(2),shape:'arrowDown',text:`Native futures`});
makeChart('entry-chart',[{points:s1,trigger:charts.entry.synthetic_trigger,title:'Synthetic LE'},{points:f1}],entryMarkers);
const barsBody=addPanel('Warm-up through the close','last 40 bar closes · roll-adjusted futures in front-contract terms');
const host2=document.createElement('div');host2.id='bars-chart';host2.className='chart short';barsBody.append(host2);
const bs=linePoints(charts.bars,'synthetic'), bf=linePoints(charts.bars,'futures');
makeChart('bars-chart',[{points:bs},{points:bf}]);
const detailsBody=addPanel('Cross-checks and sensitivities','what supports the reconstruction');
addTable(detailsBody,['Check','Value','Interpretation'],data.details,[0,1,0]);
const methodBody=addPanel('Methodology and limitations','read before treating the counterfactual as executable');
const list=document.createElement('ul');list.className='method';data.methodology.forEach(text=>{const li=document.createElement('li');li.textContent=text;list.append(li)});methodBody.append(list);
const filesBody=addPanel('Retained analysis bundle','offline reproducibility and source lineage');
const files=document.createElement('div');files.className='file-links';data.files.forEach(([name,description])=>{const a=document.createElement('a');a.href=name;const code=document.createElement('span');code.className='num';code.textContent=name;const text=document.createElement('span');text.className='muted';text.textContent=description;a.append(code,text);files.append(a)});filesBody.append(files);
const footer=document.createElement('div');footer.className='footer';footer.textContent='Generated by research/analysis/live_futures_comparison.py · self-contained HTML · source data retained alongside this report';root.append(footer);
const button=document.getElementById('theme-toggle');
function setTheme(theme){document.documentElement.dataset.theme=theme;button.textContent=theme==='light'?'Dark theme':'Light theme';chartInstances.forEach(({chart,series})=>{chart.applyOptions(chartOptions());showAll(chart,series[0].points)});localStorage.setItem('comparison-theme',theme)}
button.addEventListener('click',()=>setTheme(document.documentElement.dataset.theme==='light'?'midnight':'light'));
setTheme(localStorage.getItem('comparison-theme')||'midnight');
"""


def render_report(output, report_data, charts):
    template = """<!doctype html>
<html lang="en" data-theme="midnight"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>$TITLE</title><style>$CSS</style></head><body><main class="page">
<header class="page-header"><div><p class="eyebrow">AlphaStudio execution research</p><h1 id="report-title"></h1><p id="report-subtitle"></p>
<nav class="report-nav"><a href="#report">Analysis</a><a href="analysis.json">Calculations</a><a href="futures-30m.ndjson">Bars</a></nav></div>
<button id="theme-toggle" class="button" type="button"></button></header>
<noscript><p class="error">This report requires JavaScript for its tables and charts.</p></noscript><div id="report" class="stack"></div></main>
<script id="report-data" type="application/json">$DATA</script><script id="chart-data" type="application/json">$CHARTS</script>
<script>$CHART_LIBRARY</script><script>$KIT_JS</script><script>$JS</script></body></html>"""
    from string import Template

    chart_library = (ROOT / "analytics/assets/lightweight-charts.js").read_text()
    page = Template(template).substitute(
        TITLE=html.escape(report_data["title"]), CSS=kit_css() + REPORT_CSS,
        DATA=json_script(report_data), CHARTS=json_script(charts), CHART_LIBRARY=chart_library,
        KIT_JS=kit_js(), JS=REPORT_JS,
    )
    (output / "report.html").write_text(page)


def analyze(run_dir, output):
    day = run_date(run_dir)
    run = load_run(run_dir)
    metadata, rows_1m, rows_1s = load_futures(output)
    futures_bars, roll = build_futures_bars(run, metadata, rows_1m, rows_1s, day)
    write_ndjson(output / "futures-30m.ndjson", futures_bars)
    live_indicators = reference(bar_tuples(run["bars"]))
    live_indicators["bars"] = bar_tuples(run["bars"])
    signal_index = run["fills"][0]["bar_index"]
    live_sizing = sizing(live_indicators, signal_index, run["session"]["lot_size"])
    futures_indicators = reference(bar_tuples(futures_bars))
    futures_indicators["bars"] = bar_tuples(futures_bars)
    futures_sizing = sizing(futures_indicators, signal_index, metadata["lot_size"])
    synthetic = synthetic_analysis(run, day)
    front_series = quote_series(rows_1s, metadata["front_symbol"])
    close = datetime.combine(day, datetime.min.time(), IST).replace(hour=15, minute=30).timestamp()
    close_quote = quote_before(front_series, close)
    live_fill = run["fills"][0]["fill"]
    controlled_quote = quote_before(front_series, synthetic["entry_time"])
    controlled = touch_entry(live_fill["side"], live_fill["lots"], controlled_quote)
    controlled_next = touch_entry(live_fill["side"], live_fill["lots"], quote_after(front_series, synthetic["entry_time"]))
    native = native_entry(front_series, futures_bars[signal_index], futures_sizing, close)
    backtest = backtest_entry(futures_bars, signal_index, futures_sizing, futures_bars[signal_index], metadata["tick_size"])
    results = {"controlled": futures_result(controlled["side"], controlled["lots"], controlled["fill_price"], controlled["entry_fees"], close_quote)}
    results["controlled_next"] = futures_result(controlled_next["side"], controlled_next["lots"], controlled_next["fill_price"], controlled_next["entry_fees"], close_quote)
    results["native"] = None if native is None else futures_result(native["side"], native["lots"], native["fill_price"], native["entry_fees"], close_quote)
    results["backtest"] = None if backtest is None else futures_result(backtest["side"], backtest["lots"], backtest["fill_price"], backtest["entry_fees"], close_quote)
    engine = engine_check(run["bars"], signal_index, run["events"][0].get("strategy", ""))
    charts = chart_data(run, futures_bars, synthetic, front_series, native, controlled)
    comparison = {
        "run_date": day.isoformat(), "generated_at": datetime.now(IST).isoformat(),
        "run_dir": str(run_dir), "output_dir": str(output),
        "contract": metadata, "roll": roll,
        "live_sizing": live_sizing, "futures_sizing": futures_sizing,
        "synthetic": {key: value for key, value in synthetic.items() if key != "chart"},
        "controlled": controlled, "controlled_next_second": controlled_next,
        "native": native, "native_30m_backtest": backtest, "results": results,
        "engine_check": engine,
        "validation": {
            "live_fill_lots_matches_sizing": live_fill["lots"] == live_sizing["lots"],
            "live_trigger_matches_le": abs(live_fill["trigger"] - live_sizing["le"]) < 1e-8,
            "bar_count": len(futures_bars), "signal_bar_index": signal_index,
            "regular_close": close,
        },
    }
    validation = comparison["validation"]
    validation["controlled_lots_match_live"] = controlled["lots"] == live_fill["lots"]
    validation["native_lots_match_futures_sizing"] = native is None or native["lots"] == futures_sizing["lots"]
    validation["controlled_cost_bridge_reconciles"] = abs(
        (results["controlled"]["gross"] - synthetic["close"]["gross"])
        - (controlled["entry_fees"] - live_fill["fees"])
        - (results["controlled"]["exit_fees"] - synthetic["close"]["exit_fees"])
        - (results["controlled"]["net_liquidation"] - synthetic["close"]["net_liquidation"])
    ) < 1e-8
    if engine.get("observations"):
        validation["engine_atr_matches"] = abs(engine["observations"]["atr"] - live_sizing["atr"]) < 1e-10
        validation["engine_tradecon_matches"] = engine["observations"]["tradecon"] == live_sizing["lots"]
    required = ("live_fill_lots_matches_sizing", "live_trigger_matches_le", "controlled_lots_match_live", "native_lots_match_futures_sizing", "controlled_cost_bridge_reconciles")
    failed = [name for name in required if not validation[name]]
    if failed:
        raise ValueError(f"validation failed: {failed}")
    write_json(output / "analysis.json", comparison)
    report_data = build_report_data(run, live_sizing, futures_sizing, synthetic, controlled, controlled_next, native, backtest, results, metadata, roll, engine, day)
    write_json(output / "report-data.json", {"report": report_data, "charts": charts})
    with (output / "sizing.csv").open("w", newline="") as handle:
        fields = ["series", "bar_time", "atr", "ema65", "le", "se", "qty_risk", "qty_long_notional", "qty_short_notional", "floor_risk", "floor_long_notional", "floor_short_notional", "lots", "binding"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for name, values in (("live_synthetic", live_sizing), ("futures_native", futures_sizing)):
            writer.writerow({"series": name, **{field: values[field] for field in fields if field != "series"}})
    render_report(output, report_data, charts)
    return comparison


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, default=ROOT / "live/paper/baseline-2026-11-30")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--fetch", action="store_true", help="fetch and retain Nubra futures history before analyzing")
    args = parser.parse_args()
    run_dir = args.run_dir.resolve()
    output = (args.output or ROOT / "reports/futures/live-paper-comparison" / run_date(run_dir).isoformat()).resolve()
    output.mkdir(parents=True, exist_ok=True)
    if args.fetch:
        run = load_run(run_dir)
        fetch_futures(output, run)
    comparison = analyze(run_dir, output)
    print(f"live lots: {comparison['live_sizing']['lots']} ({comparison['live_sizing']['binding']})")
    print(f"futures-native lots: {comparison['futures_sizing']['lots']}")
    print(f"report: {output / 'report.html'}")


if __name__ == "__main__":
    main()
