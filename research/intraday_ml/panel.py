"""Construct one row per liquid stock and trading day. All predictors stop at 09:19 IST."""

from pathlib import Path

import numpy as np
import polars as pl
from polars import col as c

from research.opening_range import tape
from research.opening_range.daily import WORK
from research.opening_range.fetch import DIRECTORY

CACHE = Path(".scratch/intraday_ml")
OUT = Path("reports/intraday_ml")
START = "2021-10-25"


def prior(x, n=1):
    a = np.full(len(x), np.nan)
    a[n:] = x[:-n]
    return a


def one(name, days, a, bars=None):
    o, h, l, k, v = tape.grid(DIRECTORY / (name + ".parquet"), days.astype("int64")) if bars is None else bars
    i = a["ord"].to_numpy()

    def get(col):
        y = np.full(len(days), np.nan)
        y[i] = a[col].to_numpy()
        return y

    adj = get("adj_factor")
    raw = get("open")
    # Scale from the contemporaneous open only. This also restores raw shares.
    scale = raw / o[:, 0]
    scale = np.where(abs(scale - 1) < 0.003, 1, scale)
    prev = prior(get("close") / adj) * adj
    atr = prior(get("atr") / adj) * adj
    turnover = prior(get("adv"))
    first = v[:, :5].sum(axis=1) / scale
    usual = tape.before(np.where(first > 0, first, np.nan), 14)
    ok = (
        (days >= np.datetime64("2018-02-01"))
        & (raw > 100)
        & (atr > 2)
        & (turnover >= 1e8)
        & (prior(get("span")) <= 22)
        & (v[:, :5].min(1) > 0)
        & np.isfinite(usual)
        & (usual > 0)
        & (prev > 0)
    )
    if not ok.any():
        return None
    prev_high = prior(get("high") / adj) * adj
    prev_low = prior(get("low") / adj) * adj
    close = get("close") / adj
    prior_day = (get("close") - get("open")) / get("atr")
    target = (get("close") - get("open")) / get("open")
    f = scale[:, None]
    hi = h[:, :5].max(1) * scale
    lo = l[:, :5].min(1) * scale
    last = k[:, 4] * scale
    vw = (((h[:, :5] + l[:, :5] + k[:, :5]) / 3) * v[:, :5]).sum(1) / v[:, :5].sum(1) * scale
    # Values below are all known before signal publication.
    features = {
        "gap": (raw - prev) / atr,
        "opening": (last - raw) / atr,
        "change": (last - prev) / atr,
        "first_move": (k[:, 0] * scale - raw) / atr,
        "late_move": (last - k[:, 1] * scale) / atr,
        "range5": (hi - lo) / atr,
        "loc": (last - lo) / np.maximum(hi - lo, 0.01),
        "vwdev": (last - vw) / atr,
        "volume1": v[:, 0] / v[:, :5].sum(1),
        "volume_last": v[:, 3:5].sum(1) / v[:, :5].sum(1),
        "logrv": np.log(first / usual),
        "share": np.log(first / prior(get("av"))),
        "trend1": prior(get("ret")) * prev / atr,
        "day1": prior(prior_day),
        "pos1": (prev - prev_low) / np.maximum(prev_high - prev_low, 0.01),
        "range1": (prev_high - prev_low) / atr,
        "abvol1": np.log(prior(get("volume")) / prior(get("av"), 2)),
        "trend5": (prev - prior(close, 6) * adj) / atr,
        "trend20": (prev - prior(close, 21) * adj) / atr,
        "daytrend": tape.before(target, 10) * prev / atr,
        "atrpct": atr / prev,
        "vol20": prior(get("vol")),
        "logadv": np.log(turnover),
        "above_high": (last - prev_high) / atr,
        "below_low": (last - prev_low) / atr,
        "gap_fraction": abs(raw - prev) / (abs(raw - prev) + abs(last - raw) + 0.01),
        "signedvol": ((np.sign(k[:, :5] - o[:, :5]) * v[:, :5]).sum(1) / v[:, :5].sum(1)),
    }
    d = {
        "date": days[ok],
        "symbol": name,
        "atr": atr[ok],
        "price": raw[ok],
        "last": last[ok],
        "low5": lo[ok],
        "openvol": first[ok],
        "rvol": (first / usual)[ok],
    }
    d.update({"x_" + col: x[ok] for col, x in features.items()})
    # Execution outcomes. No eligibility filter uses any of these fields.
    v = v[ok] / f[ok]
    o, h, l, k = [x[ok] * f[ok] for x in (o, h, l, k)]
    d["matched"] = (h.max(1) <= get("high")[ok] * 1.003) & (np.where(v > 0, l, np.inf).min(1) >= get("low")[ok] * 0.997)
    d["volcheck"] = v.sum(1) / get("volume")[ok]

    def next_print(start, end):
        t = tape.first_true(v[:, start:end] > 0, start)
        j = np.arange(len(t))
        return t, np.where(t >= 0, o[j, t], np.nan), np.where(t >= 0, v[j, t], 0.0)

    for n in [6, 7, 10, 360]:
        d["t" + str(n)], d["p" + str(n)], d["v" + str(n)] = next_print(n, 360 if n < 360 else 375)
    d["fallback"] = get("close")[ok]
    return pl.DataFrame(d)


def assemble():
    days = pl.read_parquet(WORK / "calendar.parquet")["date"].to_numpy().astype("datetime64[D]")
    history = pl.read_parquet(WORK / "history.parquet").partition_by("symbol", as_dict=True)
    directory = CACHE / "raw"
    directory.mkdir(exist_ok=True, parents=True)
    files = sorted(DIRECTORY.glob("*.parquet"))
    if len(files) != 548:
        raise ValueError("Incomplete minute archive")
    for n, path in enumerate(files):
        dest = directory / path.name
        if dest.exists() or (path.stem,) not in history:
            continue
        with np.errstate(invalid="ignore", divide="ignore"):
            table = one(path.stem, days, history[(path.stem,)])
        if table is not None:
            table.write_parquet(dest)
        if n % 100 == 0:
            print(n, flush=True)
    a = pl.read_parquet(directory / "*.parquet")
    a = cross_section(a, pl.read_parquet(WORK / "contracts.parquet"))
    a.write_parquet(CACHE / "panel.parquet")
    print(a.shape, a["eligible"].sum())


def cross_section(a, listings):
    a = a.with_columns(month=c("date").dt.truncate("1mo")).join(listings, on=["month", "symbol"], how="left")
    a = a.with_columns(eligible=(c("date") <= c("expiry")).fill_null(False))
    # Rank against all observable liquid stocks first, including ineligible ones.
    a = a.with_columns(
        x_rel_move=c("x_change") - c("x_change").median().over("date"),
        x_rel_open=c("x_opening") - c("x_opening").median().over("date"),
        x_rel_gap=c("x_gap") - c("x_gap").median().over("date"),
        x_rel_vol=c("x_logrv") - c("x_logrv").median().over("date"),
        x_rank_move=c("x_change").rank().over("date") / pl.len().over("date"),
        x_rank_volume=c("x_logrv").rank().over("date") / pl.len().over("date"),
    )
    a = a.sort("date", "symbol")
    assert a.n_unique(["date", "symbol"]) == len(a)
    return a


if __name__ == "__main__":
    assemble()
