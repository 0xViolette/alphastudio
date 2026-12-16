"""The twelve ways of ranking F&O stocks in PLAN.md. Prints the choosing period only; the second look needs --second.

    uv run --with scikit-learn python -m research.partner_models.stocks [--second]"""

from __future__ import annotations

import json
import sys

import numpy as np
import polars as pl

from research.equities import signals
from research.equities.fetch import EQUITIES
from research.partner_models import bar, book, inputs, models
from research.partner_models.book import CAPITAL, Rules
from research.partner_models.inputs import WORK
from research.partner_models.models import part, standard

INTRADAY = {"choose": ("2018-01-01", "2020-12-31"), "second": ("2021-10-25", "2025-12-31")}


def mean(*names: str) -> np.ndarray:
    i = inputs.load()
    return np.mean([standard(np.nan_to_num(part(n)), i.day) for n in names], axis=0)


def tries() -> dict[str, tuple]:
    """Name to score and rules; the intraday one is apart."""
    main = ("ridge5", "trees5")
    return {
        "1 main": (main, Rules()), "2 ridge": (("ridge5",), Rules()), "3 trees": (("trees5",), Rules()),
        "4 unfitted": (("plain",), Rules()), "5 20 sessions": (("ridge20", "trees20"), Rules()),
        "6 5 and 20 sessions": ((*main, "ridge20", "trees20"), Rules()), "7 fast inputs": (("fast ridge", "fast trees"), Rules()),
        "8 slow inputs": (("slow ridge", "slow trees"), Rules()), "9 weekly": (main, Rules(every=5)),
        "10 long, NIFTY short": (main, Rules(shorts=0)), "12 market states": (("ridge5", "state trees"), Rules())}


def opens() -> np.ndarray:
    """D x N: the day's opening price over its close."""
    f = inputs.known()
    file = WORK / "opens.npy"
    if not file.exists():
        c = pl.read_parquet(EQUITIES / "1d" / "candles.parquet", columns=["date", "key", "symbol", "open", "close", "prev_close"])
        latest = inputs.panel.renames(c)
        c = c.with_columns(pl.col("key").replace(latest), ratio=pl.col("open") / pl.col("close")).select("date", "key", "ratio")
        c = pl.concat([c, pl.read_parquet(EQUITIES / "1d" / "recent.parquet").filter(pl.col("date") > c["date"].max())
                      .select("date", "key", ratio=pl.col("open") / pl.col("close"))])
        c = c.filter(pl.col("key").is_in(f.panel.keys.tolist()))
        out = np.full(f.panel.value.shape, np.nan, np.float32)
        place = {k: n for n, k in enumerate(f.panel.keys)}
        out[np.searchsorted(f.panel.days, c["date"].to_numpy().astype("datetime64[D]")), [place[k] for k in c["key"]]] = c["ratio"]
        np.save(file, out)
    return np.load(file)


def intraday(costs: float = 1.0, picks: list | None = None) -> tuple[np.ndarray, np.ndarray]:
    """D: rupees before costs and costs of five long and five short shares from the open to the close, Rs 10 lakh each. The
    opening spread is taken as twice the usual one. The open is set before trading starts, so the night's gap is known."""
    i, f = inputs.load(), inputs.known()
    p, ratio = f.panel, opens()
    night = np.full(p.value.shape, np.nan, np.float32)
    night[1:] = (1 + f.returns[1:]) * ratio[1:] - 1
    day = 1 / ratio - 1
    today = inputs.Inputs(i.member, i.day + 1, i.share, i.x, i.state, {})
    keep = today.day < len(p.days)
    d, n = today.day[keep], today.share[keep]
    both = np.zeros(p.value.shape, bool)
    both[d, n] = np.isfinite(ratio[d, n]) & (p.last[n] >= d)
    with np.errstate(invalid="ignore"):
        gap = inputs.ranked(night - signals.by_sector(f, night, both), both)[d, n]
        gone = day - signals.by_sector(f, day, both)
    y = np.where(both[d, n], np.clip(gone[d, n] / f.volatility[d - 1, n], -3, 3), np.nan)
    x = np.column_stack([i.x[keep], gap, gap * i.x[keep, models.NAMES.index("volume1")]])
    own = inputs.Inputs(i.member, d, n, x, i.state[keep], {})
    names = [*models.NAMES, "gap", "gap x volume"]
    saved = models.NAMES
    file = WORK / "part intraday.npy"
    if not file.exists():
        models.NAMES = names
        try:
            made = [models.walk(own, 5, kind, names, y=y, gap=1 + models.EMBARGO) for kind in ("ridge", "trees")]
        finally:
            models.NAMES = saved
        np.save(file, np.stack(made))
    s = np.mean([standard(np.nan_to_num(a), d) for a in np.load(file)], axis=0)
    gross, cost = np.zeros((2, len(p.days)))
    start = np.searchsorted(d, np.arange(len(p.days) + 1))
    chosen = []
    size, wide = 1e6, np.maximum(f.half_spread, 0)
    for t in range(int(np.searchsorted(p.days, np.datetime64("2010-01-01"))), len(p.days)):
        rows = np.arange(start[t], start[t + 1])
        rows = rows[both[t, n[rows]]]
        order = rows[np.argsort(-s[rows], kind="stable")]
        if len(order) < 20:
            continue
        up, down = n[order[:5]], n[order[-5:]]
        gross[t] = size * (day[t, up].sum() - day[t, down].sum())
        held = np.r_[up, down]
        chosen += [(t, n_, 1) for n_ in up] + [(t, n_, -1) for n_ in down]
        push = book.IMPACT * f.volatility[t - 1, held] * np.sqrt(size / f.traded[t - 1, held])
        fees = 0.00025 + 0.00003 + 2 * (3.07e-5 + 1e-6 + book.BROKERAGE / size) * 1.18
        cost[t] = size * (fees + 3 * wide[t - 1, held] + 2 * push).sum()
    if picks is not None:
        picks.extend(chosen)
    return gross, cost * costs


def repriced(costs: float = 1.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """[intraday] with its picks bought at the 09:20 price and closed at 15:15: rupees before costs, costs, and trades, by day.
    Before 2018 and after 2025 there are no minute prices."""
    from research.partner_models.intraday_check import LAST, prices
    f, (_, _, picks) = inputs.known(), intraday_picks()
    price = prices((560, LAST))
    t, share, sign = picks.T
    move = sign * (price[LAST][t, share] / price[560][t, share] - 1)
    good = np.isfinite(move) & (f.panel.days[t] >= np.datetime64("2018-01-01")) & f.panel.can_trade[t, share]
    t, share, move, size = t[good], share[good], move[good], 1e6
    push = book.IMPACT * f.volatility[t - 1, share] * np.sqrt(size / f.traded[t - 1, share])
    fees = 0.00025 + 0.00003 + 2 * (3.07e-5 + 1e-6 + book.BROKERAGE / size) * 1.18
    out = np.zeros((3, len(f.panel.days)))
    np.add.at(out[0], t, size * move)
    np.add.at(out[1], t, size * costs * (fees + 3 * f.half_spread[t - 1, share] + 2 * push))
    np.add.at(out[2], t, 1)
    return out[0], out[1], out[2]


def intraday_picks() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """What [intraday] earns and pays, and each pick as day, share and direction."""
    picks: list = []
    gross, cost = intraday(picks=picks)
    return gross, cost, np.array(picks)


def series(name: str, costs: float = 1.0, **changes) -> tuple[np.ndarray, dict]:
    """The daily return of a try and what trading it took."""
    if name.startswith("11"):
        gross, cost, trades = repriced(costs)
        return (gross - cost) / CAPITAL, {"gross": gross / CAPITAL, "turnover": 2e6 * trades / CAPITAL}
    from dataclasses import replace
    parts, rules = tries()[name]
    b = book.run(mean(*parts), replace(rules, costs=costs, **changes))
    return b.net, {"gross": b.gross / CAPITAL, "turnover": b.traded / CAPITAL, "earned": b.earned}


def row(name: str, period: tuple[str, str]) -> dict:
    net, more = series(name)
    double, _ = series(name, costs=2.0)
    w = bar.window(period)
    if name.startswith("11"):
        w = bar.window(INTRADAY["second" if period == bar.SECOND else "choose"])
    r = net[w]
    a = {"sharpe": bar.sharpe(r), "return": r.mean() * 252, "fall": bar.fall(r)}
    return {"try": name, "gross sharpe": round(bar.sharpe(more["gross"][w]), 2), "sharpe": round(a["sharpe"], 2),
            "return %": round(100 * a["return"], 1), "fall %": round(100 * a["fall"], 1),
            "double": round(bar.sharpe(double[w]), 2), "traded x a year": round(float(more["turnover"][w].mean() * 252), 0)}


def main() -> None:
    names = [n for n in sys.argv[1:] if not n.startswith("--")] or sorted([*tries(), "11 intraday"], key=lambda s: int(s.split()[0]))
    look = "second" if "--second" in sys.argv else "choose"
    folder = WORK / f"stocks {look}"
    folder.mkdir(exist_ok=True)
    for name in names:
        found = json.dumps(row(name, bar.SECOND if look == "second" else bar.CHOOSE))
        (folder / f"{name}.json").write_text(found)
        print(found, flush=True)


if __name__ == "__main__":
    main()
