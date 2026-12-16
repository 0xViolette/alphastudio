"""The twelve NIFTY models of PLAN.md, on breadth of the share market and on what options imply.

    uv run --with scikit-learn python -m research.partner_models.nifty [--second] [names]"""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from functools import cache

import numpy as np
import polars as pl

from research.equities import benchmarks
from research.equities.facts import rolling
from research.partner_models import bar, inputs
from research.partner_models.book import GST, NSE, SEBI, STAMP, STT
from research.partner_models.inputs import WORK
from workspace import MARKET

RISK, MOST = 0.15, 2.0  # volatility aimed at, and the most NIFTY held, over the capital
SLIP = 1e-4  # a side
SIDE = SLIP + (STT + STAMP) / 2 + (NSE + SEBI) * (1 + GST)
FIRST = 2010
EXPLORE = ("2024-01-01", "2026-12-23")
PRICE = ["n1", "n5", "n21", "n63", "n252", "risk21", "risk change", "above 200"]
BREADTH = ["above 50", "above 200 share", "up 1", "up 5", "highs", "spread", "together", "up value", "small 5", "small 21", "sectors up"]
OPTION = ["implied", "implied change", "premium", "term", "basis", "basis change"]


@cache
def market() -> dict[str, np.ndarray]:
    """D: the index from open to close and from close to open, and every input, known at the close."""
    f = inputs.known()
    member = inputs.load().member
    days = f.panel.days
    nifty = np.nan_to_num(benchmarks.index("NIFTY 50", days))
    level = np.cumprod(1 + nifty)
    one = lambda x: np.asarray(x, np.float32)[:, None]  # noqa: E731
    past = lambda n: np.r_[np.full(n, np.nan), level[n:] / level[:-n] - 1]  # noqa: E731
    share = lambda x: np.nanmean(np.where(member, x, np.nan), axis=1)  # noqa: E731
    r, growth = f.returns, np.nan_to_num(f.growth)
    before = np.r_[np.zeros((1, member.shape[1]), bool), member[:-1]]
    average = np.nan_to_num(np.nanmean(np.where(before, r, np.nan), axis=1))
    risk = lambda x, n: np.sqrt(np.maximum(rolling(one(x) ** 2, n)[:, 0] / n - (rolling(one(x), n)[:, 0] / n) ** 2, 1e-10))  # noqa: E731
    r5, r21 = rolling(r, 5), rolling(r, 21)
    own = rolling(r ** 2, 63) / 63
    top = np.concatenate([np.full((251, member.shape[1]), np.inf, np.float32),
                          np.lib.stride_tricks.sliding_window_view(growth, 252, axis=0).max(-1)])
    value = np.where(member, f.panel.value, 0)
    sector = np.stack([np.nanmean(np.where(member[:, f.sector == s], r21[:, f.sector == s], np.nan), axis=1)
                       for s in range(f.sector.max() + 1)])
    return {
        "nifty": nifty, "n1": past(1), "n5": past(5), "n21": past(21), "n63": past(63), "n252": past(252),
        "risk21": risk(nifty, 21), "risk change": risk(nifty, 21) / risk(nifty, 252),
        "above 200": level / (rolling(one(level), 200)[:, 0] / 200) - 1,
        "above 50": share(growth > rolling(f.growth, 50) / 50), "above 200 share": share(growth > rolling(f.growth, 200) / 200),
        "up 1": share(r > 0), "up 5": share(r5 > 0), "highs": share(growth >= 0.98 * top), "spread": np.nanstd(np.where(member, r21, np.nan), axis=1),
        "together": risk(average, 63) ** 2 / share(own), "up value": (value * (r > 0)).sum(1) / np.maximum(value.sum(1), 1),
        "small 5": rolling(one(average - nifty), 5)[:, 0], "small 21": rolling(one(average - nifty), 21)[:, 0],
        "sectors up": np.nanmean(sector > 0, axis=0)}


@cache
def opening() -> np.ndarray:
    """D: the day's open over its close, from the futures and, where they end, the index itself."""
    days, out = bar.days(), np.full(len(bar.days()), np.nan)
    bars = pl.read_parquet(MARKET / "nse/nifty-futures/30m/candles.parquet").sort("time").with_columns(
        date=pl.from_epoch(pl.col("time") + 19800).dt.date())
    day = bars.group_by("date").agg(pl.col("open").first(), pl.col("close").last())
    index = pl.concat([pl.read_parquet(f).select("date", "index", "open", "close") for f in [MARKET / "nse/indices/1d/candles.parquet"]])
    index = index.filter(pl.col("index") == "Nifty 50").unique("date").select("date", "open", "close")
    minutes = pl.concat([pl.read_parquet(p) for p in sorted((MARKET / "nse/nifty/1m").glob("*.parquet"))]).sort("time").with_columns(
        date=pl.from_epoch(pl.col("time") + 19800).dt.date(), minute=pl.from_epoch(pl.col("time") + 19800).dt.time())
    minutes = minutes.filter(pl.col("minute").is_between(pl.time(9, 15), pl.time(15, 29))).group_by("date").agg(
        pl.col("open").first(), pl.col("close").last())
    for frame in (minutes, index, day):
        at = np.searchsorted(days, frame["date"].to_numpy().astype("datetime64[D]"))
        good = at < len(days)
        good[good] &= days[at[good]] == frame["date"].to_numpy().astype("datetime64[D]")[good]
        out[at[good]] = (frame["open"] / frame["close"]).to_numpy()[good]
    return np.where(np.isfinite(out), out, 1.0)


def expiry(day: date) -> date:
    """The last Thursday, or from September 2025 Tuesday, of the month [day] is in."""
    end = (day.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    want = 1 if end >= date(2025, 9, 1) else 3
    return end - timedelta(days=(end.weekday() - want) % 7)


@cache
def options() -> dict[str, np.ndarray]:
    """D: at-the-money implied volatility and what goes with it, at 15:25; blank before October 2021."""
    days = bar.days()
    clock = pl.from_epoch(pl.col("time") + 19800)
    t = (pl.scan_parquet(MARKET / "nse/nifty-atm-options/1m/*.parquet").with_columns(date=clock.dt.date())
         .filter(clock.dt.time() <= pl.time(15, 25)).sort("time").group_by("date", "month", "right").last()
         .select("date", "month", "right", "strike", "spot", "close").collect())
    wide = t.pivot("right", index=["date", "month"], values=["strike", "spot", "close"]).sort("date", "month")
    out = {name: np.full(len(days), np.nan) for name in ("one", "two", "basis")}
    for day, month, call_k, put_k, spot, _, call, put in wide.select(
            "date", "month", "strike_call", "strike_put", "spot_call", "spot_put", "close_call", "close_put").iter_rows():
        at = int(np.searchsorted(days, np.datetime64(day)))
        if call_k != put_k or call is None or put is None or at >= len(days) or days[at] != np.datetime64(day):
            continue
        end = expiry(day)
        front = end if end > day else expiry((end.replace(day=1) + timedelta(days=32)).replace(day=1))
        until = front if month == 1 else expiry((front.replace(day=1) + timedelta(days=32)).replace(day=1))
        years = max((until - day).days, 1) / 365
        implied = (call + put - abs(call_k + call - put - call_k)) / (0.8 * spot * np.sqrt(years))
        out["one" if month == 1 else "two"][at] = implied
        if month == 1:
            out["basis"][at] = ((call_k + call - put) / spot - 1) / years if years > 5 / 365 else np.nan
    carried = {k: benchmarks.carried(v) for k, v in out.items()}
    realised = market()["risk21"] * np.sqrt(252)
    back = lambda x, n: np.r_[np.full(n, np.nan), x[n:] - x[:-n]]  # noqa: E731
    return {"implied": carried["two"], "implied change": back(carried["two"], 5), "premium": carried["two"] - realised,
            "term": carried["two"] - carried["one"], "basis": carried["basis"], "basis change": back(carried["basis"], 5)}


@cache
def vix() -> np.ndarray:
    t = pl.read_parquet(MARKET / "nse/indices/1d/candles.parquet").filter(pl.col("index") == "India VIX").unique("date").sort("date")
    out, at = np.full(len(bar.days()), np.nan), np.searchsorted(bar.days(), t["date"].to_numpy().astype("datetime64[D]"))
    out[at[at < len(out)]] = t["close"].to_numpy()[at < len(out)]
    return np.where(np.arange(len(out)) >= at[0], benchmarks.carried(out), np.nan)


def table(names: list[str]) -> np.ndarray:
    """D x inputs, each over its own past: less the mean and over the deviation of the last three years."""
    have = market() | options() | {"vix": vix()}
    columns = []
    for name in names:
        x = np.asarray(have[name], float)
        known = np.isfinite(x)
        filled = np.where(known, x, 0)
        sums = [np.cumsum(np.r_[np.zeros(1), a]) for a in (filled, filled ** 2, known.astype(float))]
        end = np.arange(1, len(x) + 1)
        start = np.maximum(end - 756, 0)
        total, square, count = (s[end] - s[start] for s in sums)
        n = np.maximum(count, 1)
        z = (x - total / n) / np.sqrt(np.maximum(square / n - (total / n) ** 2, 1e-12))
        columns.append(np.where(known & (count >= 120), np.clip(z, -4, 4), np.nan))
    return np.stack(columns, axis=1)


def target(h: int) -> np.ndarray:
    """D: the index from the next open to the open [h] sessions later over its risk. For h = 0 the next open to close."""
    n, open_ = market()["nifty"], opening()
    level = np.cumprod(1 + n)
    at_open = level * open_
    out = np.full(len(n), np.nan)
    if h == 0:
        out[:-1] = level[1:] / at_open[1:] - 1
    else:
        out[:-(h + 1)] = at_open[h + 1:] / at_open[1:-h] - 1
    return np.clip(out / (market()["risk21"] * np.sqrt(max(h, 1))), -3, 3)


def forecast(names: list[str], h: int, kind: str, first: int = FIRST) -> np.ndarray:
    """D: fitted each January on all that went before."""
    x, y = table(names), target(h)
    years = bar.days().astype("datetime64[Y]").astype(int) + 1970
    out = np.full(len(y), np.nan)
    ready = np.isfinite(x).all(1)
    x = np.nan_to_num(x)
    for year in range(first, 2027):
        start = int(np.searchsorted(years, year))
        train = ready & np.isfinite(y) & (np.arange(len(y)) < start - h - 6)
        if train.sum() < 400:
            continue
        rows = (years == year) & ready
        if kind == "ridge":
            made = x[train]
            fit = np.linalg.solve(made.T @ made + 0.5 * len(made) * np.eye(x.shape[1]), made.T @ y[train])
            out[rows], scale = x[rows] @ fit, (made @ fit).std()
        else:
            from sklearn.ensemble import HistGradientBoostingRegressor
            model = HistGradientBoostingRegressor(max_iter=100, learning_rate=0.03, max_leaf_nodes=4, min_samples_leaf=100,
                                                  l2_regularization=10, early_stopping=False, random_state=0).fit(x[train], y[train])
            made = model.predict(x[train])
            out[rows], scale = model.predict(x[rows]) - y[train].mean(), made.std()
        out[rows] /= max(scale, 1e-9)
    return out


def unfitted() -> np.ndarray:
    """More shares taking part, and rising together with small ones, is taken as good."""
    good = ["above 50", "above 200 share", "up 5", "highs", "up value", "small 21", "sectors up"]
    return np.nanmean(table(good), axis=1)


ALL = PRICE + BREADTH
TRIES = {"1 main": (ALL, 5, "ridge"), "2 trees": (ALL, 5, "trees"), "3 average": None, "4 breadth": (BREADTH, 5, "ridge"),
         "5 1 session": (ALL, 1, "ridge"), "6 20 sessions": (ALL, 20, "ridge"), "7 unfitted": None,
         "8 with VIX": ([*ALL, "vix"], 5, "ridge", 2017), "9 options": (OPTION, 5, "ridge", 2024),
         "10 options and breadth": (OPTION + BREADTH, 5, "trees", 2024), "11 long or flat": None, "12 open to close": (ALL, 0, "ridge")}


@cache
def signal(name: str) -> np.ndarray:
    file = WORK / f"nifty {name}.npy"
    if not file.exists():
        if name == "3 average":
            s = (signal("1 main") + signal("2 trees")) / 2
        elif name == "7 unfitted":
            s = unfitted()
        elif name == "11 long or flat":
            s = np.maximum(signal("1 main"), 0)
        else:
            s = forecast(*TRIES[name])
        np.save(file, s)
    return np.load(file)


def series(name: str, costs: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """D: return after and before costs."""
    s, n, open_ = signal(name), market()["nifty"], opening()
    cash = np.nan_to_num(benchmarks.factors(bar.days())["cash"])
    want = np.clip(np.nan_to_num(s) / 1.5, -1, 1) * np.minimum(RISK / (market()["risk21"] * np.sqrt(252)), MOST)
    want = np.nan_to_num(want)
    want[: int(np.searchsorted(bar.days(), np.datetime64(f"{FIRST}-01-01")))] = 0
    held = np.r_[0, want[:-1]]  # from the open
    down = 1 / open_ - 1  # open to close
    if name.startswith("12"):
        gross, moved = held * down, 2 * np.abs(held)
    else:
        small = 0.1  # a change of less than a tenth of the capital waits
        for d in range(1, len(held)):
            if abs(held[d] - held[d - 1]) < small and held[d] != 0:
                held[d] = held[d - 1]
        night = (1 + n) / (1 + down) - 1
        gross = np.r_[0, held[:-1]] * (night - cash) + held * down
        moved = np.abs(np.diff(held, prepend=0))
        month = bar.days().astype("datetime64[M]")
        moved = moved + 2 * np.abs(held) * np.r_[month[1:] != month[:-1], False]  # the roll
    return gross - costs * SIDE * moved, gross


def main() -> None:
    look = "second" if "--second" in sys.argv else "choose"
    folder = WORK / f"nifty {look}"
    folder.mkdir(parents=True, exist_ok=True)
    for name in [n for n in sys.argv[1:] if not n.startswith("--")] or TRIES:
        period = bar.SECOND if look == "second" else bar.CHOOSE
        if name.startswith("8") and look == "choose":
            period = ("2017-01-01", "2020-12-31")
        if name.startswith(("9", "10")):
            if look == "choose":
                print(f"{name}: no choosing period")
                signal(name)
                continue
            period = EXPLORE
        (net, gross), w = series(name), bar.window(period)
        a = bar.alone(net, period)
        found = json.dumps({"try": name, "gross sharpe": round(bar.sharpe(gross[w]), 2), "sharpe": round(a["sharpe"], 2),
                            "return %": round(100 * a["return"], 1), "fall %": round(100 * a["fall"], 1),
                            "double": round(bar.sharpe(series(name, 2.0)[0][w]), 2)})
        (folder / f"{name}.json").write_text(found)
        print(found, flush=True)


if __name__ == "__main__":
    main()
