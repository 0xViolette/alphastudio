"""A PROD run's strategy on NIFTY futures against the synthetic, each on its own signal, with costs.

The run's own build (its strategy.exe) is stepped on futures bars and offered futures prices, so it triggers at
futures' own times. Futures are warmed up on the front contract's 1 m candles and traded on its 1 s ones; the
synthetic's bars come from the run's log and its ticks from the live tape. Three views:
  live       the synthetic's real fills, against futures blocked whenever the live run was paused or down
  no faults  both simulated with nothing blocked, from the run's start
  check      the synthetic simulated with the live faults, which should give the live run's trades

Each day is barred in the hours the run had that day: F&O's close moved from 15:30 to 15:40 on 3 Aug 2026 and to
15:45 on 7 Dec, and a run took the new hours at its first resume after, from then on with its 15:00 bar running to
F&O's close. Its prices go on to the market's close all the same, where an open position is marked.

A simulated synthetic fill is the pair's touch at the trigger. A futures fill is the last trade of the second that
crossed the stop; the next second's touch is shown as the harsher case. A position still open is marked at the
last session's closing touch, with the fees to close it. Both roll when the live run did: out of the old month and
into the next at that moment, the strategy's history moved by the gap, as a live run does.
Needs `uv run live fetch-futures` first.

Usage: .venv/bin/python research/analysis/compare_own_signal.py RUN_DIR [LAST_DAY]"""

import json
import math
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from live import inputs, monitor, protocol  # noqa: E402
from live.facts import Executed, Halted, Reset, Rolled, RollFilled, SessionChanged, Stepped  # noqa: E402
from live.runs import Run  # noqa: E402
from live.strategy import StrategyProcess  # noqa: E402
from market import calendar as cal  # noqa: E402
from market import fees, store  # noqa: E402
from market.bars import Bar  # noqa: E402
from market.basket import Side  # noqa: E402
from workspace import COSTS_SCHEMA  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
BAR = 1800
FUTURES = store.ROOT / "nse" / "nifty-futures"

schema = json.loads(COSTS_SCHEMA.read_text())
rates, per_order = schema["rates"], float(schema["defaults"]["fee_per_order"])
option_rates = fees.load()


@dataclass
class Tick:
    time: float
    price: float  # what triggers: the synthetic's mid, the futures' trade
    sell: float  # what a sell fills at
    buy: float
    fee: object  # side -> rupees for one lot
    harsh: tuple[float, float] | None = None  # futures: the next second's bid and ask


@dataclass
class Roll:
    time: float
    out: Tick  # the old month and the new one at that moment
    into: Tick

    @property
    def gap(self) -> float:
        return self.into.price - self.out.price


@dataclass
class Trade:
    time: float
    id: str
    side: Side
    trigger: float
    price: float
    fees: float
    harsh: float | None = None


def stamp(t: float) -> str:
    return datetime.fromtimestamp(t, IST).strftime("%d %b %H:%M:%S")


def futures_fee(side: Side, price: float, units: float) -> float:
    turnover = price * units
    txn, sebi = rates["nse_futures_txn_bps"] * 1e-4 * turnover, rates["sebi_bps"] * 1e-4 * turnover
    stt = rates["stt_futures_bps"] * 1e-4 * turnover if side is Side.SELL else 0.0
    stamp_duty = rates["stamp_futures_bps"] * 1e-4 * turnover if side is Side.BUY else 0.0
    return per_order + txn + sebi + stt + stamp_duty + rates["gst"] * (per_order + txn + sebi)


def synthetic_fee(touch: dict, side: Side, lot: int) -> float:
    call, put = (touch["ca"], touch["pb"]) if side is Side.BUY else (touch["cb"], touch["pa"])
    return (fees.option_leg_fee(option_rates, side, call, 1.0, lot)
            + fees.option_leg_fee(option_rates, side.opposite, put, 1.0, lot))


def hours(rows: pl.DataFrame, session: cal.Session) -> tuple[float, float]:
    """The open and close, in unix seconds, of the day [rows] begin on, in [session]."""
    day = cal.day_of(rows["time"][0])
    return cal.at(day, session.opens), cal.at(day, session.close(day))


def bars_of(rows: pl.DataFrame, session: cal.Session) -> list[Bar]:
    """30-minute bars of the session, from candles of any resolution."""
    opens, closes = hours(rows, session)
    rows = rows.filter(pl.col("time").is_between(opens, closes, closed="left"))
    end = pl.col("time").map_elements(lambda t: int(cal.session_bar_end(session, BAR, t)), return_dtype=pl.Int64)
    grouped = rows.group_by(end.alias("end"), maintain_order=True).agg(
        pl.col("open").first(), pl.col("high").max(), pl.col("low").min(), pl.col("close").last())
    return [Bar(int(r["end"]), r["open"], r["high"], r["low"], r["close"]) for r in grouped.sort("end").to_dicts()]


def futures_day(day: date, lot: int, front: str, rolled: tuple[float, str] | None, session: cal.Session
                ) -> tuple[list[Bar], list[Tick], Roll | None]:
    """The day's bars and ticks in [front], and from [rolled] on in the month rolled to, with its bars before
    that moved by the gap."""
    bars, ticks = contract_day(day, lot, front, session)
    if rolled is None:
        return bars, ticks, None
    at, into = rolled
    _, later = contract_day(day, lot, into, session)
    roll = Roll(at, [t for t in ticks if t.time <= at][-1], [t for t in later if t.time <= at][-1])
    return *spliced(bars, ticks, later, roll), roll


def spliced(bars: list[Bar], ticks: list[Tick], later: list[Tick], roll: Roll) -> tuple[list[Bar], list[Tick]]:
    """[ticks] until the roll and [later] after it; the bar it falls in, and those after, in the new month."""
    ticks = [t for t in ticks if t.time <= roll.time] + [t for t in later if t.time > roll.time]
    closed = [bar for bar in bars if bar.timestamp <= roll.time]
    for start, end in ((previous.timestamp, bar.timestamp) for previous, bar in zip([None, *bars], bars)
                       if bar.timestamp > roll.time):
        start = start.timestamp if start else -math.inf
        prices = [t.price + (roll.gap if t.time <= roll.time else 0.0) for t in ticks if start <= t.time < end]
        closed.append(Bar(end, prices[0], max(prices), min(prices), prices[-1]))
    return closed, ticks


def contract_day(day: date, lot: int, expiry: str, session: cal.Session) -> tuple[list[Bar], list[Tick]]:
    """The day's bars in [session], and its ticks to the market's close."""
    rows = pl.read_parquet(FUTURES / "1s" / f"{day}.parquet").filter(pl.col("expiry") == expiry)
    rows = rows.sort("time").drop_nulls("close")
    rows = rows.filter(pl.col("time").is_between(*hours(rows, cal.NSE), closed="left")).with_columns(
        pl.col("l1bid").shift(-1).backward_fill().alias("nb"), pl.col("l1ask").shift(-1).backward_fill().alias("na"))
    ticks = []
    for r in rows.to_dicts():
        path = (r["open"], r["low"], r["high"]) if r["close"] >= r["open"] else (r["open"], r["high"], r["low"])
        harsh = None if r["nb"] is None or r["na"] is None else (r["nb"], r["na"])
        for price in dict.fromkeys((*path, r["close"])):
            ticks.append(Tick(r["time"], price, r["close"], r["close"],
                              lambda side, p=r["close"]: futures_fee(side, p, lot), harsh))
    return bars_of(rows, session), ticks


def synthetic_day(run: Run, logged: list, day: date, lot: int, rolled: tuple[float, str] | None
                  ) -> tuple[list[Tick], list[list[float]], Roll | None]:
    """The series' ticks in the session with the pair's touch, where the run was down, and its rollover."""
    start = monitor.day_start(day)
    front, rolls = monitor.front_at(run, logged, start)
    fold = monitor.Fold(front, run.header.config.model.strike_step, cal.NSE, rolls=list(rolls))  # to the close
    ticks, roll = [], None

    def tick(at: float, expiry: str, strike: int, price: float) -> Tick:
        (cb, ca, _), (pb, pa, _) = (fold.touches[(*monitor._spelt((expiry, strike)), r)] for r in (b"CE", b"PE"))
        touch = {"cb": float(cb), "ca": float(ca), "pb": float(pb), "pa": float(pa)}
        return Tick(at, price, strike + touch["cb"] - touch["pa"], strike + touch["ca"] - touch["pb"],
                    lambda side, t=touch: synthetic_fee(t, side, lot))

    with inputs.Reader(run, since=start, history=False) as reader:
        for line in reader.lines():
            front = fold.front
            fold.feed(line)
            if rolled is not None and roll is None and fold.front == rolled[1] != front:
                _, _, strike = fold.last
                old, new = fold.price((front, strike)), fold.price((fold.front, strike))
                roll = Roll(rolled[0], tick(rolled[0], front, strike, old), tick(rolled[0], fold.front, strike, new))
            if fold.clock is not None and fold.clock >= start + 86400:
                break
            for at, price, strike in fold.take():
                ticks.append(tick(at, fold.front, strike, price))
    down = [[start, fold.first_clock or start + 86400], *fold.pauses]
    return ticks, down, roll


def simulate(run: Run, warmup: list[Bar], days: list[tuple[list[Bar], list[Tick], Roll | None]],
             blocked: list[list[float]]) -> tuple[list[Trade], object]:
    """The run's build over [days] after [warmup], offered no tick inside [blocked]."""
    config = run.header.config
    trades: list[Trade] = []
    record = None
    with StrategyProcess([run.path / "strategy.exe", "serve"]) as process:
        process.call(protocol.Hello(config.lot_size, config.capital))

        def step(bar: Bar):
            [stepped] = process.call(bar)
            assert all(o.kind[0] == "Stop" for o in stepped.record.orders)
            return stepped.record

        def levels(record) -> tuple[float, float]:
            buys = [o.kind[1] for o in record.orders if o.action[0] in ("Enter_long", "Exit_short")]
            sells = [o.kind[1] for o in record.orders if o.action[0] in ("Enter_short", "Exit_long")]
            return max(sells, default=float("-inf")), min(buys, default=float("inf"))

        for bar in warmup:
            record = step(bar)
        def trade(tick: Tick, id: str, side: Side, trigger: float) -> protocol.Fill:
            sell = side is Side.SELL
            price, fee = tick.sell if sell else tick.buy, tick.fee(side)
            trades.append(Trade(tick.time, id, side, trigger, price, fee, tick.harsh and tick.harsh[0 if sell else 1]))
            return protocol.Fill(id, side, price, trigger, 1.0, fee)

        def roll_over(roll: Roll) -> None:
            fills = ()
            if len(trades) % 2:  # every trade opens or closes the one lot, so a position is open
                held = trades[-1].side
                fills = (trade(roll.out, "roll out", held.opposite, roll.out.price),
                         trade(roll.into, "roll in", held, roll.into.price))
            process.call(protocol.Roll(roll.out.price, roll.into.price, fills))

        for bars, ticks, roll in days:
            at = 0
            for bar in bars:
                if record is not None and bar.timestamp <= record.bar.timestamp:
                    continue
                low, high = levels(record)
                while at < len(ticks) and ticks[at].time < bar.timestamp:
                    tick = ticks[at]
                    if roll is not None and tick.time > roll.time:
                        roll_over(roll)
                        low, high, roll = low + roll.gap, high + roll.gap, None
                    at += 1
                    if low < tick.price < high or any(a <= tick.time < b for a, b in blocked):
                        continue
                    while reply := process.call(protocol.Tick(tick.price, False)):
                        [intent] = reply
                        assert intent.lots == 1.0, intent
                        fill = trade(tick, intent.id, intent.side, intent.trigger_price)
                        process.call(protocol.Executed(intent.id, (fill,)))
                record = step(bar)
    return trades, record


def legs(trades: list[Trade], last: Tick, lot: int, harsh: bool = False) -> list[dict]:
    """Round trips, an open one marked at [last]."""
    rows, entry = [], None
    price = lambda t: t.harsh if harsh and t.harsh else t.price  # noqa: E731
    for trade in trades:
        if entry is None:
            entry = trade
            continue
        rows.append((entry, trade, False))
        entry = None
    if entry is not None:
        side = entry.side.opposite
        mark = last.harsh[0 if side is Side.SELL else 1] if last.harsh else (last.sell if side is Side.SELL else last.buy)
        rows.append((entry, Trade(last.time, "open", side, mark, mark, last.fee(side)), True))
    return [{"entry": e, "exit": x, "open": is_open, "gross": e.side.sign * (price(x) - price(e)) * lot,
             "fees": e.fees + x.fees} for e, x, is_open in rows]


def show(title: str, rows: list[dict]) -> float:
    print(f"\n{title}")
    for r in rows:
        e, x = r["entry"], r["exit"]
        print(f"  {'long ' if e.side is Side.BUY else 'short'} {e.id:9}{stamp(e.time)} stop {e.trigger:9.2f} at {e.price:9.2f}"
              f"  {x.id:9}{stamp(x.time)} stop {x.trigger:9.2f} at {x.price:9.2f}"
              f"  gross {r['gross']:+8,.0f}  fees {r['fees']:6,.0f}  net {r['gross'] - r['fees']:+8,.0f}{'  (open)' if r['open'] else ''}")
    gross, cost = sum(r["gross"] for r in rows), sum(r["fees"] for r in rows)
    print(f"  {'total':70} gross {gross:+,.0f}  fees {cost:,.0f}  net {gross - cost:+,.0f}")
    return gross - cost


def hours_on(run: Run, logged: list, day: date) -> cal.Session:
    """The hours the run had on [day]: its header's, until it took the new ones on a resume."""
    start = monitor.day_start(day)
    changed = [line.value.session for line in logged if isinstance(line.value, SessionChanged) and line.at < start]
    return changed[-1] if changed else run.header.config.bars.session


def main() -> None:
    run = Run(Path(sys.argv[1]).resolve())
    logged = list(run.lines())
    lot = int(run.header.config.lot_size)
    until = date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else date.max
    rolls = {monitor.day_of(line.at): (line.at, line.value.expiry) for line in logged if isinstance(line.value, Rolled)}
    front_on = lambda day: next((to for d, (_, to) in sorted(rolls.items(), reverse=True) if d < day), run.header.front)  # noqa: E731
    live_bars = [line.value.record.bar for line in logged if isinstance(line.value, Stepped)]
    first = monitor.day_of(next(line.at for line in logged))
    sessions = sorted({d for d in (monitor.day_of(b.timestamp) for b in live_bars) if first <= d <= until})

    warmup = []
    for path in sorted((FUTURES / "1m").glob("*.parquet")):
        if date.fromisoformat(path.stem) < first:
            rows = pl.read_parquet(path).filter(pl.col("expiry") == run.header.front).sort("time")
            if rows.height:
                warmup += bars_of(rows, run.header.config.bars.session)
    futures = [futures_day(day, lot, front_on(day), rolls.get(day), hours_on(run, logged, day)) for day in sessions]
    synthetic_ticks, down, synthetic_rolls = [], [], []
    for day in sessions:
        ticks, stopped, roll = synthetic_day(run, logged, day, lot, rolls.get(day))
        synthetic_ticks.append(ticks)
        synthetic_rolls.append(roll)
        down += stopped
    began = [[0.0, down[0][1]]]  # nothing trades before the run's first start
    paused = [[a, b] for a, b, *_ in monitor.paused(run, logged)]
    halts, since = [], None
    for line in logged:
        if isinstance(line.value, Halted):
            since = line.at
        elif isinstance(line.value, Reset) and since is not None:
            halts.append([since, line.at])
            since = None
    faults = began + paused + down

    synthetic_days = [([b for b in live_bars if monitor.day_of(b.timestamp) == day], ticks, roll)
                      for day, ticks, roll in zip(sessions, synthetic_ticks, synthetic_rolls)]
    synthetic_warmup = [b for b in live_bars if monitor.day_of(b.timestamp) < first]
    print(f"{run.name}: {sessions[0]} to {sessions[-1]}, {len(sessions)} sessions, 1 lot of {lot}; "
          f"futures warmed up on {len(warmup)} bars, the synthetic on {len(synthetic_warmup)} before the first session")

    actual = [Trade(line.at, f.id, f.side, f.trigger_price, f.price, f.fees) for line in logged
              if isinstance(line.value, Executed | RollFilled) and monitor.day_of(line.at) <= until for f in line.value.fills]
    last_s, last_f = synthetic_ticks[-1][-1], futures[-1][1][-1]
    views = {
        "synthetic, live fills": (actual, last_s),
        "synthetic, simulated with the live faults": (simulate(run, synthetic_warmup, synthetic_days, faults + halts)[0], last_s),
        "synthetic, no faults": (simulate(run, synthetic_warmup, synthetic_days, began)[0], last_s),
        "futures, the live faults": (simulate(run, warmup, futures, faults)[0], last_f),
        "futures, no faults": (simulate(run, warmup, futures, began)[0], last_f),
    }
    net = {name: show(name, legs(trades, last, lot)) for name, (trades, last) in views.items()}
    harsh = {name: sum(r["gross"] - r["fees"] for r in legs(*views[name], lot, harsh=True))
             for name in views if name.startswith("futures")}
    print("\nSynthetic minus futures, net rupees (futures filled at the next second's touch)")
    for label, a, b in (("live", "synthetic, live fills", "futures, the live faults"),
                        ("no faults", "synthetic, no faults", "futures, no faults")):
        print(f"  {label:10}{net[a] - net[b]:+8,.0f}  ({net[a] - harsh[b]:+,.0f})")


if __name__ == "__main__":
    main()
