"""The run's first synthetic fill priced in NIFTY futures at the same moment, both marked at the 15:30 close.

This is the same-decision view: is the synthetic cheaper to trade? It is not what a strategy run on futures
would have done, since futures bars trigger at their own times (on 10 Dec, 12:49 against the synthetic's
13:06). That own-signal view needs the strategy run on futures bars (issue 02).
Needs fetch_session_futures.py first.

Usage: .venv/bin/python research/analysis/compare_session_futures.py RUN_DIR"""

import bisect
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from live import inputs  # noqa: E402
from live.runs import Run  # noqa: E402
from market import fees, store  # noqa: E402
from market.basket import Side  # noqa: E402
from workspace import COSTS_SCHEMA  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
run = Path(sys.argv[1])
hhmmss = lambda t: datetime.fromtimestamp(t, IST).strftime("%H:%M:%S")  # noqa: E731

schema = json.loads(COSTS_SCHEMA.read_text())
r, per_order = schema["rates"], float(schema["defaults"]["fee_per_order"])
option_rates = fees.load()


def futures_fee(side: str, price: float, units: float) -> float:
    turnover = price * units
    txn, sebi = r["nse_futures_txn_bps"] * 1e-4 * turnover, r["sebi_bps"] * 1e-4 * turnover
    stt = r["stt_futures_bps"] * 1e-4 * turnover if side == "sell" else 0.0
    stamp = r["stamp_futures_bps"] * 1e-4 * turnover if side == "buy" else 0.0
    return per_order + txn + sebi + stt + stamp + r["gst"] * (per_order + txn + sebi)


events = [json.loads(line) for line in run.joinpath("events.ndjson").open()]
header, lot = events[0], events[0]["config"]["lot_size"]
triggers = [e for e in events if e.get("fact") == "Triggered"]
executed = [e for e in events if e.get("fact") == "Executed"]
held = executed[-1]["held"]
units = executed[-1]["units"]
close_time = datetime.strptime(run.name[:10], "%Y-%m-%d").replace(hour=15, minute=30, tzinfo=IST).timestamp()

# the held pair's quotes: last at or before each moment of interest
moments = {"trigger": triggers[0]["at"], "close": close_time - 1e-6}
legs = {(held["expiry"], held["strike"], right): right for right in ("CE", "PE")}
book, seen = {}, {}
for line in inputs.Reader(Run(run.resolve()), history=False).lines():
    if b'"Quote"' not in line or b'"strike": %d' % held["strike"] not in line:
        continue
    q = json.loads(line)
    i = q["instrument"]
    right = legs.get((i["expiry"], i["strike"], i["right"]))
    if right is None:
        continue
    for name, t in moments.items():
        if q["time"] <= t:
            seen[(name, right)] = q
pair = {name: (seen[(name, "CE")], seen[(name, "PE")]) for name in moments}


def synthetic(name: str) -> dict:
    ce, pe = pair[name]
    return {"bid": held["strike"] + ce["bid"] - pe["ask"], "ask": held["strike"] + ce["ask"] - pe["bid"],
            "mid": held["strike"] + (ce["bid"] + ce["ask"] - pe["bid"] - pe["ask"]) / 2, "ce": ce, "pe": pe}


path = store.ROOT / "nse" / "nifty-futures" / "1s" / f"{run.name[:10]}.parquet"
rows = pl.read_parquet(path).filter(pl.col("expiry") == held["expiry"]).drop_nulls("l1bid").to_dicts()
times = [row["time"] for row in rows]


def futures(t: float, after: bool = False) -> dict:
    k = bisect.bisect_left(times, t) if after else bisect.bisect_right(times, t) - 1
    row = rows[k]
    return {"bid": row["l1bid"], "ask": row["l1ask"], "mid": (row["l1bid"] + row["l1ask"]) / 2, "time": row["time"]}


fill = executed[0]["fills"][0]
side = fill["side"]
sign = -1 if side == "sell" else 1  # position direction
exit_side = "buy" if side == "sell" else "sell"
fill_at = executed[0]["at"]

s_t, s_c = synthetic("trigger"), synthetic("close")
f_t, f_fill, f_next, f_c = futures(triggers[0]["at"]), futures(fill_at), futures(fill_at, after=True), futures(close_time - 1)
f_entry = f_fill["bid"] if side == "sell" else f_fill["ask"]
s_exit = s_c["ask"] if exit_side == "buy" else s_c["bid"]
f_exit = f_c["ask"] if exit_side == "buy" else f_c["bid"]

s_fee_entry = fill["fees"]
ce_c, pe_c = s_c["ce"], s_c["pe"]
s_fee_exit = (fees.option_leg_fee(option_rates, Side.BUY if exit_side == "buy" else Side.SELL, ce_c["ask"] if exit_side == "buy" else ce_c["bid"], abs(units) / lot, lot)
              + fees.option_leg_fee(option_rates, Side.SELL if exit_side == "buy" else Side.BUY, pe_c["bid"] if exit_side == "buy" else pe_c["ask"], abs(units) / lot, lot))
f_fee_entry, f_fee_exit = futures_fee(side, f_entry, abs(units)), futures_fee(exit_side, f_exit, abs(units))

n = abs(units)
s_gross = sign * (s_exit - fill["price"]) * n
f_gross = sign * (f_exit - f_entry) * n
s_net = s_gross - s_fee_entry - s_fee_exit
f_net = f_gross - f_fee_entry - f_fee_exit

# split: gross difference = basis + entry execution + exit spread
basis = sign * ((s_c["mid"] - f_c["mid"]) - (s_t["mid"] - f_t["mid"])) * n
entry_exec = sign * ((s_t["mid"] - fill["price"]) - (f_t["mid"] - f_entry)) * n
exit_exec = sign * ((s_exit - s_c["mid"]) - (f_exit - f_c["mid"])) * n
fee_diff = (f_fee_entry + f_fee_exit) - (s_fee_entry + s_fee_exit)

print(f"Trade: {side} {n / lot:g} lot, trigger {fill['trigger_price']} at {hhmmss(triggers[0]['at'])}, filled {hhmmss(fill_at)}; marked at the 15:30 close (position still open)\n")
print(f"{'':28}{'synthetic':>12}{'futures':>12}")
print(f"{'mid at trigger':28}{s_t['mid']:12.2f}{f_t['mid']:12.2f}   basis (syn - fut) {s_t['mid'] - f_t['mid']:+.2f}")
print(f"{'touch at trigger':28}{s_t['bid']:6.2f}/{s_t['ask']:<6.2f}{f_t['bid']:6.2f}/{f_t['ask']:.2f}")
print(f"{'entry fill':28}{fill['price']:12.2f}{f_entry:12.2f}   futures: {'bid' if side == 'sell' else 'ask'} at {hhmmss(f_fill['time'])}; next second {f_next['bid' if side == 'sell' else 'ask']:.2f}")
print(f"{'entry cost vs own mid, pts':28}{sign * (fill['price'] - s_t['mid']):12.2f}{sign * (f_entry - f_t['mid']):12.2f}")
print(f"{'mid at close':28}{s_c['mid']:12.2f}{f_c['mid']:12.2f}   basis {s_c['mid'] - f_c['mid']:+.2f}")
print(f"{'exit at close touch':28}{s_exit:12.2f}{f_exit:12.2f}")
print(f"{'gross P&L, Rs':28}{s_gross:12,.0f}{f_gross:12,.0f}")
print(f"{'fees entry + exit, Rs':28}{s_fee_entry + s_fee_exit:12,.0f}{f_fee_entry + f_fee_exit:12,.0f}   ({s_fee_entry:.0f}+{s_fee_exit:.0f} vs {f_fee_entry:.0f}+{f_fee_exit:.0f})")
print(f"{'net P&L, Rs':28}{s_net:12,.0f}{f_net:12,.0f}")
print(f"\nSynthetic minus futures: Rs {s_net - f_net:+,.0f} ({(s_net - f_net) / n:+.2f} pts)")
print(f"  fees               {fee_diff:+8,.0f}   ({fee_diff / n:+.2f} pts)")
print(f"  entry execution    {entry_exec:+8,.0f}   ({entry_exec / n:+.2f} pts)")
print(f"  exit spread        {exit_exec:+8,.0f}   ({exit_exec / n:+.2f} pts)")
print(f"  basis change       {basis:+8,.0f}   ({basis / n:+.2f} pts)")
print(f"  check: parts sum to {fee_diff + entry_exec + exit_exec + basis:+,.0f}")
