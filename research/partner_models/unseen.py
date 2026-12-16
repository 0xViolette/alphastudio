"""The opening-range short on 2026, a year no study had seen: its minutes from Nubra, then the same trades and costs.

    uv run python -m research.partner_models.unseen --fetch   only while no live run uses the account
    uv run python -m research.partner_models.unseen"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import numpy as np
import polars as pl
from polars import col as c

from research.equities import panel
from research.opening_range import tape
from research.opening_range.daily import CANDLES
from research.opening_range.daily import WORK as ORIGINAL
from research.partner_models import bar, leads
from research.partner_models.inputs import WORK

RAW = WORK / "minutes 2026"
LAST = date(2026, 12, 23)


def names() -> list[str]:
    """Shares with futures in the last monthly list on disk, for November 2025."""
    t = pl.read_parquet(ORIGINAL / "contracts.parquet")
    return sorted(t.filter(pl.col("month") == t["month"].max())["symbol"].unique())


def months() -> list[tuple[date, date]]:
    starts = [date(2025, 12, 1), *(date(2026, m, 1) for m in range(1, 13))]
    ends = [*(s - timedelta(days=1) for s in starts[1:]), LAST]
    return list(zip(starts, ends))


def fetch() -> None:
    from live.nubra.sdk import PAISE, Nubra
    from market import store
    from research.equities.nubra import HISTORY_RATE, Paced, history

    fields = {"open": "open", "high": "high", "low": "low", "close": "close", "cumulative_volume": "volume"}
    market, paced = Nubra.login(store.ROOT.parents[1] / "nubra", "prod").market_data, Paced(HISTORY_RATE)
    RAW.mkdir(parents=True, exist_ok=True)
    shares = names()

    def month(span: tuple[date, date]) -> None:
        file = RAW / f"{span[0]:%Y-%m}.parquet"
        if not file.exists():
            t = history(market, paced, shares, fields, *map(str, span), "1m")
            store.write(t.with_columns(pl.col("open", "high", "low", "close") / PAISE).sort("key", "time"), file)
            print(f"{file.stem}: {t['key'].n_unique()} of {len(shares)} shares, {t.height:,} rows", flush=True)

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(month, months()))


def minutes(files: str = "*.parquet") -> pl.DataFrame:
    """Nubra's minutes in the archive's form: the volume of the minute, the auction's in the first one."""
    t = pl.scan_parquet(sorted(RAW.glob(files))).with_columns(Date=pl.from_epoch(c("time") + 19800)).drop_nulls("close")
    t = t.with_columns(day=c("Date").dt.date(), clock=c("Date").dt.time()).sort("key", "time").collect()
    t = t.with_columns(before=c("volume").shift(1).over("key", "day").fill_null(0)).filter(c("clock").is_between(pl.time(9, 15), pl.time(15, 29)))
    first = c("time") == c("time").min().over("key", "day")
    return t.select("key", "day", "Date", Open="open", High="high", Low="low", Close="close",
                    Volume=pl.when(first).then(c("volume")).otherwise(c("volume") - c("before")).clip(0))


def daily(shares: list[str]) -> pl.DataFrame:
    """What research.opening_range.daily makes, for 2025 and 2026."""
    a = pl.scan_parquet(CANDLES).filter(c("date") >= date(2025, 6, 1), c("volume") > 0).select(
        "date", "key", "symbol", "series", "open", "high", "low", "close", "prev_close", "volume", "turnover", "adj_factor").collect()
    a = panel.continued(a, pl.read_parquet(panel.EQUITIES / "1d" / "recent.parquet").filter(c("volume") > 0))
    a = a.filter(c("series") == "EQ").with_columns(symbol=c("symbol").cast(pl.String).forward_fill().over("key", order_by="date"))
    calendar = a.group_by("date").len().filter(c("len") >= 500).sort("date").with_row_index("ord").drop("len")
    a = a.filter(c("symbol").is_in(shares)).join(calendar, on="date").sort("key", "date")
    m = c("adj_factor")
    prev = (c("close") / m).shift().over("key")
    tr = pl.max_horizontal(c("high") / m, prev) - pl.min_horizontal(c("low") / m, prev)
    return a.with_columns(tr=tr, ret=c("close") / m / prev - 1).with_columns(
        atr=c("tr").rolling_mean(14).over("key") * m, av=c("volume").rolling_mean(14).over("key"),
        adv=c("turnover").rolling_mean(14).over("key"), vol=c("ret").rolling_std(20).over("key"),
        span=c("ord") - c("ord").shift(20).over("key"), roll=c("volume").rolling_mean(20).over("key"))


def from_auction(t: pl.DataFrame, a: pl.DataFrame) -> pl.DataFrame:
    """The first minute opens at the exchange's opening price, as in the archive; Nubra's opens at the first trade after
    it. Nubra's prices are in today's units, so a later split is undone by the ratio of the day's closes."""
    a = a.select(day="date", key="symbol", official="open", end="close")
    t = t.join(a, on=["day", "key"], how="left", maintain_order="left")
    unit = c("end") / c("Close").last().over("key", "day")
    t = t.with_columns(official=c("official") / pl.when((unit - 1).abs() < 0.05).then(1.0).otherwise(unit))
    first = (c("Date").dt.time() == pl.time(9, 15)) & c("official").is_not_null()
    return t.with_columns(Open=pl.when(first).then("official").otherwise("Open"),
                          High=pl.when(first).then(pl.max_horizontal("High", "official")).otherwise("High"),
                          Low=pl.when(first).then(pl.min_horizontal("Low", "official")).otherwise("Low")).drop("official", "end")


def table() -> pl.DataFrame:
    """Trade candidates as research.opening_range.tape makes them. A day without the first minutes is left out for all."""
    t, a = minutes(), daily(names())
    opened = t.filter(c("Date").dt.time() < pl.time(9, 20)).group_by("day").agg(c("key").n_unique()).filter(c("key") >= 100)
    days = opened.filter(c("day").is_in(a["date"].unique().implode()))["day"].sort()
    print(f"{len(days)} sessions, {days[0]} to {days[-1]}; left out: {sorted(set(t['day'].unique()) - set(days))}", flush=True)
    t = from_auction(t, a)
    a = a.drop("ord").join(pl.DataFrame({"date": days}).with_row_index("ord"), on="date")
    folder, out = RAW / "by share", []
    folder.mkdir(exist_ok=True)
    for (key,), own in t.partition_by("key", as_dict=True, include_key=False).items():
        file, mine = folder / f"{key}.parquet", a.filter(c("symbol") == key)
        if mine.height:
            own.drop("day").write_parquet(file)
            rows = tape.process(file, days.to_numpy().astype("datetime64[D]"), mine)
            out += [] if rows is None else [rows[0].filter(c("window") == 5)]
    return pl.concat(out).with_columns(fo=True)


def candidates() -> pl.DataFrame:
    file = WORK / "unseen candidates.parquet"
    if not file.exists():
        table().write_parquet(file)
    return pl.read_parquet(file).filter(c("date") >= date(2026, 1, 1))


def opening(name: str, costs: float = 1.0, capital: float = leads.CAPITAL) -> np.ndarray:
    """D: the return of an opening-range try after costs, on the archive to 2025 and on Nubra's minutes in 2026."""
    return leads.opening(name, costs, None, capital)[0] + leads.opening(name, costs, candidates(), capital)[0]


def main() -> None:
    if "--fetch" in sys.argv:
        return fetch()
    t, year = candidates(), ("2026-01-01", str(LAST))
    w = bar.window(year)
    for name in ("2 Rs 100 crore a day", "1 as found", "3 no stop", "6 ten slots"):
        (net, gross, count), double = leads.opening(name, 1.0, t), leads.opening(name, 2.0, t)[0]
        a, both = bar.alone(net, year), bar.pair(opening(name), year)
        print(json.dumps({"try": name, "trades": count, "gross sharpe": round(bar.sharpe(gross[w]), 2), "sharpe": round(a["sharpe"], 2),
                          "double": round(bar.sharpe(double[w]), 2), "return %": round(100 * a["return"], 1), "fall %": round(100 * a["fall"], 1),
                          "beside chandelier": {k: round(v, 2) for k, v in both.items()}}), flush=True)


if __name__ == "__main__":
    main()
