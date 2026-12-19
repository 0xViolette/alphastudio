"""Fetch the study's data from Nubra into the market store: daily prices after the public database ends, closes to
check it against, two days of bids and asks, and company accounts. Run it only while no live run uses the account.

    uv run python -m research.equities.nubra

A part whose file is there is skipped, and stopped accounts carry on where they were."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import numpy as np
import polars as pl
from nubra_python_sdk.marketdata.validation import FundamentalsTypeEnum, ResultTypeEnum

from analytics import cache
from live.nubra.sdk import PAISE, Nubra, seconds
from market import store
from research.equities import facts, panel
from research.equities.fetch import INDEX

IST = timezone(timedelta(hours=5, minutes=30))
RECENT_FROM = "2026-10-15"  # a few days before the database ends, to line the two up
QUOTE_DAYS = ["2026-12-09", "2026-12-22"]
ACCOUNTS_SINCE = "2013-07-01"  # companies in the universe since then
CLOSES_SINCE = 2020  # the year from which Nubra's closes check the public database's
INDICES = {"NIFTY": "Nifty 50", "NIFTY500": "Nifty 500"}  # Nubra's name and the exchange's
HISTORY_RATE, ACCOUNTS_RATE = 0.8, 4.0  # calls a second; Nubra allows 60 history calls a minute


class Paced:
    """Makes calls at most [rate] times a second across threads, and again after a failure."""

    def __init__(self, rate: float):
        self.gap, self.lock, self.next = 1 / rate, threading.Lock(), 0.0

    def __call__(self, call, *args, **options):
        for wait in (2, 15, 60, None):
            with self.lock:
                time.sleep(max(0.0, self.next - time.monotonic()))
                self.next = time.monotonic() + self.gap
            try:
                return call(*args, **options)
            except Exception as error:  # the SDK raises its own type for every failure
                if wait is None or "not found" in str(error).lower():
                    raise
                time.sleep(wait)


def history(market, paced: Paced, symbols: list[str], fields: dict[str, str], start: str, end: str,
            interval: str, kind: str = "STOCK") -> pl.DataFrame:
    """Rows of key, time and [fields] (Nubra's name to ours); a batch with an unknown symbol is split to find it."""
    def ask(batch: list[str]) -> list[pl.DataFrame]:
        try:
            answer = paced(market.historical_data, {
                "exchange": "NSE", "type": kind, "values": batch, "fields": list(fields), "interval": interval,
                "startDate": f"{start}T00:00:00.000Z", "endDate": f"{end}T18:00:00.000Z", "intraDay": False,
                "realTime": False})
        except Exception as error:
            if len(batch) == 1:
                print(f"  {batch[0]}: {str(error)[:80]}", flush=True)
                return []
            half = len(batch) // 2
            return ask(batch[:half]) + ask(batch[half:])
        return [series(key, chart) for group in answer.result or [] for item in group.values or []
                for key, chart in item.items()]

    def series(key: str, chart) -> pl.DataFrame:
        columns = {name: {int(seconds(p.timestamp)): p.value for p in getattr(chart, field) or []}
                   for field, name in fields.items()}
        times = sorted(set().union(*columns.values()))
        return pl.DataFrame({"key": [key] * len(times), "time": times} |
                            {name: [at.get(t) for t in times] for name, at in columns.items()},
                            schema={"key": pl.String, "time": pl.Int64} | {n: pl.Float64 for n in fields.values()})

    batches = [symbols[i:i + 10] for i in range(0, len(symbols), 10)]
    return pl.concat([frame for batch in batches for frame in ask(batch)])


def day_of(column: str) -> pl.Expr:
    return pl.from_epoch(pl.col(column) + int(IST.utcoffset(None).total_seconds())).dt.date()


def prices(market, paced: Paced, symbols: list[str]) -> None:
    path = panel.EQUITIES / "1d" / "recent.parquet"
    if path.exists():
        return
    names = {"open": "open", "high": "high", "low": "low", "close": "close", "cumulative_volume": "volume"}
    frame = history(market, paced, symbols, names, RECENT_FROM, datetime.now(IST).strftime("%Y-%m-%d"), "1d")
    frame = frame.drop_nulls().filter(pl.col("volume") > 0).with_columns(
        pl.col("open", "high", "low", "close") / PAISE, date=day_of("time"))
    # Nubra gives no traded value: the middle of the day's range and close stands in for the average price
    typical = (pl.col("high") + pl.col("low") + pl.col("close")) / 3
    store.write(frame.with_columns(turnover=typical * pl.col("volume")).drop("time").sort("key", "date"), path)
    print(f"prices: {frame['key'].n_unique()} shares to {frame['date'].max()}", flush=True)


def closes(market, paced: Paced, symbols: list[str]) -> None:
    """A second source for closes the public database has too, to check it against."""
    path = panel.EQUITIES / "1d" / "nubra.parquet"
    if path.exists():
        return
    today = datetime.now(IST).strftime("%Y-%m-%d")
    frame = pl.concat([history(market, paced, symbols, {"close": "close"}, f"{year}-01-01", min(f"{year}-12-31", today), "1d")
                       for year in range(CLOSES_SINCE, int(today[:4]) + 1)])
    store.write(frame.select("key", date=day_of("time"), close=pl.col("close") / PAISE).sort("key", "date"), path)
    print(f"closes: {frame['key'].n_unique()} shares since {CLOSES_SINCE}", flush=True)


def indices(market, paced: Paced) -> None:
    path = INDEX / "recent.parquet"
    if path.exists():
        return
    today = datetime.now(IST).strftime("%Y-%m-%d")
    frame = history(market, paced, list(INDICES), {"close": "close"}, RECENT_FROM, today, "1d", "INDEX")
    store.write(frame.select(index=pl.col("key").replace_strict(INDICES), date=day_of("time"), close=pl.col("close") / PAISE), path)
    print(f"indices: {frame['key'].unique().to_list()}", flush=True)


def quotes(market, paced: Paced, symbols: list[str]) -> None:
    folder = store.folder("nse", "equities", "1m", {"from": "Nubra history", "note": f"minutes of {QUOTE_DAYS}, rupees"})
    if (folder / "quotes.parquet").exists():
        return
    names = {"close": "close", "l1bid": "bid", "l1ask": "ask", "cumulative_volume": "volume"}
    frame = pl.concat([history(market, paced, symbols, names, day, day, "1m") for day in QUOTE_DAYS])
    store.write(frame.with_columns(pl.col("close", "bid", "ask") / PAISE).sort("key", "time"), folder / "quotes.parquet")
    print(f"quotes: {frame['key'].n_unique()} shares", flush=True)


def lines(answer) -> Iterator[tuple[str, str, float]]:
    """Period, label and value of each line of a statement; a line within another is `Outer/Inner`."""
    statement = next(iter((answer.model_dump()["result"] or {}).values()), None) or {}
    for line in statement.get("data") or []:
        for at in line["values"] or []:
            yield at["date"], line["label"], at["value"]
            for part in at["children"] or []:
                yield at["date"], f"{line['label']}/{part['label']}", part["value"]


def company(market, paced: Paced, key: str, symbols: list[str]) -> dict:
    """Every statement Nubra has for [key], under the first of its [symbols] that has any."""
    found, wanted = {}, {
        "profit_loss annual": lambda s, b: paced(market.profit_loss, s, result_type=ResultTypeEnum.ANNUAL,
                                                 limit=60, fundamentals_type=b),
        "balance_sheet annual": lambda s, b: paced(market.balance_sheet, s, limit=60, fundamentals_type=b),
        "cash_flow annual": lambda s, b: paced(market.cash_flow, s, limit=60, fundamentals_type=b),
        "profit_loss quarterly": lambda s, b: paced(market.profit_loss, s, result_type=ResultTypeEnum.QUARTERLY,
                                                    limit=60, fundamentals_type=b)}
    for symbol in (quote(name, safe="") for name in symbols):  # the SDK puts it in the address as it is
        for statement, ask in wanted.items():
            for basis in (FundamentalsTypeEnum.CONSOLIDATED, FundamentalsTypeEnum.STANDALONE):
                if got := list(lines(ask(symbol, basis))):
                    found[f"{statement} {basis.name.lower()}"] = got
            if not found:
                break
        if found:
            return {"key": key, "symbol": symbol, "statements": found}
    return {"key": key, "symbol": None, "statements": {}}


def accounts(market, paced: Paced, names: dict[str, list[str]]) -> None:
    folder = store.folder("nse", "equities", "accounts", {
        "from": "Nubra fundamentals", "note": "values in paise as sent, margins in %; no publication dates"})
    if (folder / "statements.parquet").exists():
        return
    partial = cache.root() / "equities" / "accounts.jsonl"
    partial.parent.mkdir(parents=True, exist_ok=True)
    done = {json.loads(line)["key"] for line in partial.open()} if partial.exists() else set()
    left, failed, lock = [k for k in names if k not in done], [], threading.Lock()

    def fetch(key: str) -> None:
        try:
            got = company(market, paced, key, names[key])
        except Exception as error:
            failed.append(key)
            print(f"  accounts {key}: {type(error).__name__} {str(error)[:80]}", flush=True)
            return
        with lock, partial.open("a") as out:
            out.write(json.dumps(got) + "\n")

    began = time.monotonic()
    with ThreadPoolExecutor(6) as pool:
        for n, _ in enumerate(pool.map(fetch, left), 1):
            if n % 100 == 0:
                print(f"accounts: {n} of {len(left)} after {(time.monotonic() - began) / 60:.0f} min", flush=True)
    if failed:
        print(f"accounts: {len(failed)} companies failed; run again to retry them", flush=True)
        return
    store.write(flattened(partial), folder / "statements.parquet")
    print("accounts: done", flush=True)


def flattened(partial) -> pl.DataFrame:
    rows = [(got["key"], *kind.split(), period, label, value) for got in map(json.loads, partial.open())
            for kind, statement in got["statements"].items() for period, label, value in statement]
    return pl.DataFrame(rows, orient="row", schema={
        "key": pl.String, "statement": pl.Categorical, "period": pl.Categorical, "basis": pl.Categorical,
        "ending": pl.String, "label": pl.Categorical, "value": pl.Float64}).sort("key", "statement", "ending")


def main() -> None:
    whole = panel.load()
    rank = facts.ranks(whole)
    alive = whole.last == len(whole.days) - 1
    listed = whole.keys[alive].tolist()
    liquid = whole.keys[alive & (rank[-1] > 0)].tolist()
    def among(most: int, since: str) -> np.ndarray:
        """The companies that were among the [most] traded on some day since then."""
        seen = rank[whole.days.searchsorted(np.datetime64(since)):]
        return ((seen > 0) & (seen <= most)).any(0)

    wanted = whole.keys[among(panel.KEPT, ACCOUNTS_SINCE)].tolist()
    checked = whole.keys[alive & among(facts.WIDEST, f"{CLOSES_SINCE}-01-01")].tolist()
    before = dict(pl.read_parquet(panel.EQUITIES / "1d" / "symbols.parquet").select("key", "previous_symbols").iter_rows())
    names = {key: [key, *[s.strip() for s in (before.get(key) or "").replace("|", ",").split(",") if s.strip()]]
             for key in wanted}
    print(f"{len(listed)} listed, {len(liquid)} eligible now, accounts for {len(wanted)}", flush=True)
    market = Nubra.login(store.ROOT.parents[1] / "nubra", "prod").market_data
    slow, fast = Paced(HISTORY_RATE), Paced(ACCOUNTS_RATE)
    with ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(lambda: (prices(market, slow, listed), indices(market, slow), quotes(market, slow, liquid),
                                     closes(market, slow, checked))),
                pool.submit(accounts, market, fast, names)]
        for job in jobs:
            job.result()


if __name__ == "__main__":
    main()
