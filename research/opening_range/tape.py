"""Turn the raw archive into timestamped trade candidates, one file per ticker. Never rank by the outcome."""

import argparse
import json
import time

import numpy as np
import polars as pl

from research.opening_range.daily import WORK
from research.opening_range.fetch import DIRECTORY

MINUTES = 375
EXIT = 360  # 15:15 IST
WINDOWS = (5, 15, 30, 60)
STOPS = (10, 25, 50)
DEST = WORK / "repaired"


def grid(path, calendar):
    """One row per exchange session. Stable last record wins on a duplicate minute."""
    raw = pl.read_parquet(path, columns=["Date", "Open", "High", "Low", "Close", "Volume"])
    stamp = raw["Date"].to_numpy().astype("datetime64[m]").astype(np.int64)
    day = stamp // 1440
    d = calendar.searchsorted(day)
    minute = stamp % 1440 - 555
    keep = (d < len(calendar)) & (minute >= 0) & (minute < MINUTES) & (raw["Volume"].to_numpy() > 0)
    keep &= calendar[d.clip(max=len(calendar) - 1)] == day
    ix = d[keep] * MINUTES + minute[keep]

    def arrange(column):
        x = np.zeros((len(calendar), MINUTES))
        x.ravel()[ix] = raw[column].to_numpy()[keep]
        return x

    return tuple(arrange(x) for x in ["Open", "High", "Low", "Close", "Volume"])


def before(x, n):
    """Strictly prior n daily values. Any missing day invalidates the mean."""
    out = np.full(len(x), np.nan)
    out[n:] = np.lib.stride_tricks.sliding_window_view(x, n)[:-1].mean(1)
    return out


def first_true(mask, start):
    n = mask.argmax(axis=1)
    return np.where(mask[np.arange(len(n)), n], n + start, -1)


def breakout(o, h, l, c, atr, minutes, wait=1, exit_minute=EXIT):
    """A buy stop at the initial high or a sell stop at the low. A gap fills at the worse open."""
    side = np.sign(c[:, minutes - 1] - o[:, 0])
    high = h[:, :minutes].max(1)
    low = np.where(l[:, :minutes] > 0, l[:, :minutes], np.inf).min(1)
    trigger = np.where(side > 0, high, low)
    # Express both directions in signed prices, increasing in the favourable direction.
    best = np.where((side > 0)[:, None], h, -l)
    worst = np.where((side > 0)[:, None], l, -h)
    begin = minutes + wait
    cross = (best[:, begin:exit_minute] >= (trigger * side)[:, None]) & (o[:, begin:exit_minute] > 0)
    minute = first_true(cross, begin)
    at = np.arange(len(side))
    active = (minute >= 0) & (side != 0)
    basis = np.maximum(trigger * side, o[at, minute] * side)
    gap = side[:, None] * o
    end = first_true(o[:, exit_minute:] > 0, exit_minute)
    # Exit fallback is last print before the deadline, explicitly flagged for review.
    fallback = exit_minute - 1 - (c[:, :exit_minute][:, ::-1] > 0).argmax(1)
    close = np.where(end >= 0, gap[at, end], side * c[at, fallback])
    result = {
        "side": side.astype("int8"),
        "trigger": trigger,
        "enter": np.where(active, minute, -1),
        "entry": np.where(active, basis * side, np.nan),
        "late": end != exit_minute,
        "flat": close * side,
    }
    live = (np.arange(begin, exit_minute)[None, :] >= minute[:, None]) & (o[:, begin:exit_minute] > 0)
    for stop in STOPS:
        line = basis - atr * stop / 100
        when = first_true((worst[:, begin:exit_minute] <= line[:, None]) & live, begin)
        # Assume stop after entry if the same minute contains both extremes.
        fill = np.where(when == minute, line, np.minimum(line, gap[at, when]))
        result[f"exit{stop}"] = np.where(when >= 0, fill, close) * side
        result[f"time{stop}"] = np.where(when >= 0, when, end)
        # Optimistic bound: the low happened before a long entry (reverse for shorts).
        # A crossed open or close beyond the stop still forces the same-bar stop.
        if minutes == 5 and wait == 1 and stop in (10, 50):
            certain = (gap[at, minute] >= trigger * side) | (side * c[at, minute] <= line)
            after = np.arange(begin, exit_minute)[None, :] > minute[:, None]
            other = first_true((worst[:, begin:exit_minute] <= line[:, None]) & live & after, begin)
            alternate = np.where(other >= 0, np.minimum(line, gap[at, other]), close)
            result[f"optimistic{stop}"] = (
                np.where((when == minute) & ~certain, alternate, np.where(when >= 0, fill, close)) * side
            )
    return result


def process(path, days, a):
    calendar = days.astype("int64")
    o, h, l, c, v = grid(path, calendar)
    idx = a["ord"].to_numpy()

    def vector(name):
        z = np.full(len(days), np.nan)
        z[idx] = a[name].to_numpy()
        return z

    raw_open = vector("open")
    # Corporate action price scale known at the open, inferred from the raw exchange opening price.
    factor = vector("adj_factor")
    scale = np.divide(raw_open, o[:, 0], where=o[:, 0] > 0, out=np.ones(len(days)))
    scale = np.where(abs(scale - 1) < 0.003, 1.0, scale)

    # The vendor multiplies past share volume when dividing prices for a split.
    # Restore as-traded units using the contemporaneous open ratio. Never use
    # the full day's volume to normalize the signal.
    v /= np.where(np.isfinite(scale) & (scale > 0), scale, 1.0)[:, None]

    def lag(name, adjust=False):
        x = vector(name)
        if adjust:
            x = x / factor
        x = np.r_[np.nan, x[:-1]]
        return x * factor if adjust else x

    adv = lag("adv")
    atr = lag("atr", True)
    valid = (
        (adv >= 1e8)
        & (lag("span") <= 22)
        & (o[:, 0] > 0)
        & (raw_open >= 50)
        & (atr > 0)
        & (days >= np.datetime64("2018-02-01"))
    )
    if not valid.any():
        return None
    prev = lag("close", True)
    # Diagnostics only, never a condition on entry.
    matched = (h.max(1) * scale <= vector("high") * 1.003) & (
        np.where(v > 0, l, np.inf).min(1) * scale >= vector("low") * 0.997
    )
    common = {
        "date": days[valid],
        "symbol": path.stem,
        "price": raw_open[valid],
        "prev": prev[valid],
        "avgvol": lag("av")[valid],
        "adv": adv[valid],
        "atr": atr[valid],
        "vol": lag("vol")[valid],
        "matched": matched[valid],
        "factor": factor[valid],
        "volume_check": (v[valid].sum(1) / vector("volume")[valid]),
        "scale": scale[valid],
    }
    vv = v[valid]
    oo, hh, ll, cc = [x[valid] * scale[valid, None] for x in (o, h, l, c)]
    rows = []
    for n in WINDOWS:
        ov = v[:, :n].sum(1)
        avg = before(np.where(ov > 0, ov, np.nan), 14)
        rv = ov[valid] / avg[valid]
        z = breakout(oo, hh, ll, cc, atr[valid], n)
        if n == 5:
            immediate = breakout(oo, hh, ll, cc, atr[valid], n, wait=0)
            for key in ["entry", "exit10", "enter", "time10"]:
                z[key + "_now"] = immediate[key]
            z["print_vol_now"] = vv[np.arange(len(vv)), immediate["enter"]]
        z["openvol"] = ov[valid]
        z["rvol"] = rv
        z["window"] = n
        z["last"] = cc[:, n - 1]
        z["range"] = (hh[:, :n].max(1) - np.where(ll[:, :n] > 0, ll[:, :n], np.inf).min(1)) / atr[valid]
        z["print_vol"] = vv[np.arange(len(vv)), z["enter"]]
        rows.append(
            pl.DataFrame(common | z).filter((pl.col("last") > 0) & pl.col("rvol").is_finite() & (pl.col("rvol") >= 1))
        )

    # Independent overnight idea. Observe through 14:59, simulate a buy in 15:05-09 and a sale the next morning.
    def mark(start):
        prices = np.where(v[:, start : start + 5] > 0, c[:, start : start + 5], np.nan)
        return prices.mean(1) * scale

    def tomorrow(start):
        return np.r_[mark(start)[1:] / factor[1:] * factor[:-1], np.nan]

    # Keep alternate execution marks separate from the ORB outcomes.
    signal = cc[:, 344]

    def shift_price(x):
        return np.r_[x[1:] / factor[1:] * factor[:-1], np.nan][valid]

    def capacity(start):
        block = slice(start, start + 5)
        return np.where((h[:, block].max(1) > l[:, block].min(1)) & (v[:, block].min(1) > 0), v[:, block].sum(1), 0)

    def average(start):
        window = slice(start, start + 5)
        volume = v[:, window]
        # Use an OHLC typical-price proxy weighted by volume in the execution window.
        price = (h[:, window] + l[:, window] + c[:, window]) / 3
        return (price * volume).sum(1) / np.maximum(1, volume.sum(1)) * scale

    late = pl.DataFrame(
        common
        | {
            "move": signal / prev[valid] - 1,
            "relative": vv[:, :345].sum(1) / lag("roll")[valid],
            "signal": signal,
            "busy": (vv[:, 340:345].min(1) > 0) & (hh[:, 340:345].max(1) > ll[:, 340:345].min(1)),
            "high": hh[:, :345].max(1),
            "lastvol": vv[:, 340:345].sum(1),
            "entry": average(350)[valid],
            "cap": capacity(350)[valid],
            "latecap": capacity(360)[valid],
            "exit_cap": np.r_[capacity(5)[1:], 0][valid],
            "worstbuy": hh[:, 350:355].max(1),
            "worstsell": shift_price(np.where(l[:, 5:10] > 0, l[:, 5:10], np.inf).min(1) * scale),
            "price_check": shift_price(vector("low")),
            "nextclose": shift_price(vector("close")),
            "markbuy": mark(350)[valid],
            "marksell": tomorrow(5)[valid],
            "later": average(360)[valid],
            "exit": shift_price(average(5)),
            "slow": tomorrow(30)[valid],
            "close": vector("close")[valid],
            "nextopen": np.r_[raw_open[1:] / factor[1:] * factor[:-1], np.nan][valid],
        }
    )
    return pl.concat(rows, how="diagonal"), late.filter((pl.col("move") > 0) & (pl.col("relative") >= 1))


def collect(watch=False):
    days = pl.read_parquet(WORK / "calendar.parquet")["date"].to_numpy().astype("datetime64[D]")
    ref = pl.read_parquet(WORK / "history.parquet").partition_by("symbol", as_dict=True)
    DEST.mkdir(exist_ok=True, parents=True)
    names = {
        r["path"]: r["size"]
        for r in json.loads((DIRECTORY / "tree.json").read_bytes())["tree"]
        if r["path"].endswith(".parquet") and "INDEX" not in r["path"]
    }
    while True:
        pending = 0
        for name, size in names.items():
            src = DIRECTORY / name
            dest = DEST / name
            if dest.exists() or (src.stem,) not in ref:
                continue
            if not src.exists() or src.stat().st_size != size:
                pending += 1
                continue
            rows = process(src, days, ref[(src.stem,)])
            if rows is not None:
                rows[1].write_parquet(DEST / ("late_" + name))
                rows[0].write_parquet(dest)
            else:
                pl.DataFrame().write_parquet(dest)
        if not watch or not pending or (WORK / "stop_repaired").exists():
            print("Missing", pending)
            return
        time.sleep(4)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--watch", action="store_true")
    collect(parser.parse_args().watch)
