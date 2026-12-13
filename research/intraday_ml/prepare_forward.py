"""Decode independent daily ZIPs into the original feature and order logic. Keep early and later data separate."""

import sys
import time
import zipfile
from datetime import date
from pathlib import Path

import numpy as np
import polars as pl
from polars import col as c

from research.intraday_ml import fetch_forward as ff
from research.intraday_ml.panel import CACHE, cross_section, one
from research.opening_range import contracts, daily, tape
from research.opening_range.fetch import DIRECTORY

DEST = CACHE / "independent"
NAMES = sorted(f.stem for f in DIRECTORY.glob("*.parquet"))
END = date(2026, 9, 24)
BEGIN = date(2026, 1, 1)
COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


def convert(day, source):
    with zipfile.ZipFile(source) as z:
        raw = pl.read_csv(z.read(z.namelist()[0]), infer_schema_length=0)
    if raw["Date"].unique().to_list() != [day.strftime("%d/%m/%Y")]:
        raise ValueError((day, raw["Date"].unique().to_list()[:4]))
    # Bars stamped 09:15:59 are the completed 09:15 minute. First decision is at 09:20:00.
    a = raw.filter(c("Ticker").is_in([s + ".NSE" for s in NAMES]))
    stamp = c("Time").str.strptime(pl.Time, "%H:%M:%S")
    a = a.select(
        symbol=c("Ticker").str.strip_suffix(".NSE"),
        minute=stamp.dt.hour().cast(pl.Int32) * 60 + stamp.dt.minute() - 555,
        **{key: c(key).cast(pl.Float64) for key in COLUMNS},
    )
    a = a.filter(c("minute").is_between(0, 374) & (c("Volume") > 0)).unique(["symbol", "minute"], keep="last")
    if a["symbol"].n_unique() < 250:
        raise ValueError((day, len(a)))
    a.sort("symbol", "minute").write_parquet(DEST / (str(day) + ".parquet"))


def decode(watch):
    DEST.mkdir(parents=True, exist_ok=True)
    files = ff.files()
    while True:
        pending = 0
        for day, row in sorted(files.items()):
            if (DEST / (str(day) + ".parquet")).exists():
                continue
            source = ff.TAPE / Path(row["path"]).name
            if not source.exists():
                pending += 1
                continue
            convert(day, source)
        if not pending:
            break
        if not watch:
            raise ValueError(f"{pending} missing")
        time.sleep(5)
    print("Decoded", len(files), flush=True)


def daily_history():
    a = daily.daily_rows(2025, 2026).filter(c("date").is_between(date(2025, 9, 1), END))
    stamp = date(2026, 2, 1)
    if stamp not in a["date"]:
        x = pl.read_csv(ff.ROOT / "february.csv", infer_schema_length=0)
        x = x.rename({j: j.strip() for j in x.columns}).with_columns(pl.all().str.strip_chars())
        ref = a.filter(c("date") == date(2026, 1, 30)).select("symbol", "key", "adj_factor")
        b = x.filter((c("SERIES") == "EQ") & (c("DATE1").str.to_date("%d-%b-%Y") == stamp)).select(
            date=pl.lit(stamp),
            symbol="SYMBOL",
            open="OPEN_PRICE",
            high="HIGH_PRICE",
            low="LOW_PRICE",
            close="CLOSE_PRICE",
            turnover=c("TURNOVER_LACS").cast(pl.Float64) * 1e5,
            volume="TTL_TRD_QNTY",
        )
        b = b.join(ref, on="symbol").select(a.columns).cast(a.schema)
        assert len(b) > 2000
        a = pl.concat([a, b])
    return daily.features(a)


def build():
    cal, history = daily_history()
    days = cal["date"].to_numpy().astype("datetime64[D]")
    assert set(cal.filter(c("date") >= date(2025, 12, 1))["date"]) == set(ff.files())
    data = np.zeros((len(NAMES), 5, len(days), 375), dtype=np.float64)
    numbers = {s: n for n, s in enumerate(NAMES)}
    for n, day in enumerate(cal["date"]):
        if day < date(2025, 12, 1):
            continue
        a = pl.read_parquet(DEST / (str(day) + ".parquet"))
        ix = a["symbol"].replace_strict(numbers, return_dtype=pl.Int32).to_numpy()
        data[ix, :, n, a["minute"].to_numpy()] = a.select(COLUMNS).to_numpy()
    ref = history.partition_by("symbol", as_dict=True)
    records = []
    for symbol, j in numbers.items():
        if (symbol,) not in ref:
            continue
        bars = data[j]
        with np.errstate(divide="ignore", invalid="ignore"):
            t = one(symbol, days, ref[(symbol,)], bars)
        if t is None:
            continue
        indices = np.searchsorted(days, t["date"].to_numpy())
        o, h, l, k, v = bars[:, indices, :]
        scale = t["price"].to_numpy() / o[:, 0]
        scale = np.where(abs(scale - 1) < 0.003, 1, scale)
        z = tape.breakout(*[a * scale[:, None] for a in (o, h, l, k)], t["atr"].to_numpy(), 5)
        # The 3 August 2026 closing auction changed the broker square-off to
        # 15:12 in affected equities. Stop entering and flatten at 15:10.
        early = t["date"].to_numpy() >= np.datetime64("2026-08-03")
        if early.any():
            cut = tape.breakout(
                *[a[early] * scale[early, None] for a in (o, h, l, k)], t["atr"].to_numpy()[early], 5, exit_minute=355
            )
            for key in z:
                z[key][early] = cut[key]
            when = tape.first_true(v[:, 355:357] > 0, 355)
            at = np.arange(len(t))
            t = t.with_columns(
                t360=pl.Series(np.where(early, when, t["t360"].to_numpy())),
                p360=pl.Series(np.where(early, np.where(when >= 0, o[at, when] * scale, np.nan), t["p360"].to_numpy())),
                v360=pl.Series(np.where(early, np.where(when >= 0, v[at, when] / scale, 0.0), t["v360"].to_numpy())),
            )
        z["print_vol"] = v[np.arange(len(t)), z["enter"]] / scale
        records.append(
            t.with_columns(
                [
                    pl.Series(f, z[f])
                    for f in ["side", "trigger", "enter", "entry", "exit50", "time50", "late", "print_vol"]
                ]
            )
        )
    listings = pl.DataFrame(contracts.symbols(ff.FO), schema=["stamp", "symbol", "expiry"], orient="row")
    listings = listings.with_columns(month=c("stamp").dt.truncate("1mo").dt.offset_by("1mo"))
    assert listings["month"].n_unique() == 9
    a = cross_section(pl.concat(records), listings)
    a = a.with_columns(
        x_active_gap=c("x_rel_gap") * c("x_rel_vol"),
        x_active_open=c("x_rel_open") * c("x_rel_vol"),
        x_active_trend=c("x_trend5") * c("x_rel_vol"),
        window=pl.lit(5),
        fo=c("eligible"),
        prev=c("price") - c("x_gap") * c("atr"),
        range=c("x_range5"),
    )
    a.write_parquet(CACHE / "new.parquet")
    print(a.shape, a["eligible"].sum(), a.filter(c("eligible"))["date"].n_unique(), flush=True)
    # Cross-source calibration uses only December 2025, before looking at 2026 performance.
    older = pl.read_parquet(CACHE / "panel.parquet").filter(c("date") >= date(2025, 12, 1))
    overlap = a.join(older, on=["symbol", "date"])
    print(
        "Dev overlap",
        len(overlap),
        overlap.select(
            *[(c(f) / c(f + "_right") - 1).abs().median().alias(f) for f in ["last", "rvol", "openvol", "p6", "p360"]]
        ).to_dicts(),
    )


if __name__ == "__main__":
    decode("--watch" in sys.argv)
    build()
