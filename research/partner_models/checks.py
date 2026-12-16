"""Can the two leads that are good alone be leaned on? A later entry, no best names, smaller accounts, other shares, real sizes.

    uv run python -m research.partner_models.checks [opening | 2026 | gold | mix | trades]"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import polars as pl

from research.opening_range import tape, trades
from research.partner_models import bar, combine, leads, unseen
from research.partner_models.book import CAPITAL
from research.partner_models.combine import END, GOLD, OPEN
from research.partner_models.inputs import WORK

ACCOUNTS = (1e7, 5e6, 3e6, 2e6, 1e6, 5e5)


def score(net: np.ndarray, name: str) -> dict:
    a = bar.alone(net, END[name])
    return {"sharpe": round(a["sharpe"], 2), "return %": round(100 * a["return"], 1), "fall %": round(100 * a["fall"], 1)}


def later(t: pl.DataFrame, wait: int, folder=tape.DIRECTORY, days: np.ndarray | None = None) -> pl.DataFrame:
    """The trades of [t] filled at the open [wait] minutes after the break, the stop as far from that price."""
    if days is None:
        days = pl.read_parquet(tape.WORK / "calendar.parquet")["date"].to_numpy().astype("datetime64[D]")

    def one(own: pl.DataFrame) -> pl.DataFrame:
        path = folder / f"{own['symbol'][0]}.parquet"
        o, h, _, c, _ = tape.grid(path, days.astype("int64"))
        d, entry, end = np.searchsorted(days, own["date"].to_numpy().astype("datetime64[D]")), [], []
        for at, minute, scale, atr in zip(d, own["enter"], own["scale"], own["atr"]):
            ahead = np.flatnonzero(o[at, minute + wait:tape.EXIT] > 0)
            if not len(ahead):
                entry.append(np.nan)
                end.append(np.nan)
                continue
            m = minute + wait + int(ahead[0])
            price = o[at, m] * scale
            stop, hit = price + atr / 2, np.flatnonzero(h[at, m:tape.EXIT] * scale >= price + atr / 2)
            left = np.flatnonzero(o[at, tape.EXIT:] > 0)
            flat = (o[at, tape.EXIT + left[0]] if len(left) else c[at, :tape.EXIT][c[at, :tape.EXIT] > 0][-1]) * scale
            end.append(max(stop, o[at, m + hit[0]] * scale if hit[0] else stop) if len(hit) else flat)
            entry.append(price)
        return own.with_columns(entry=pl.Series(entry, dtype=pl.Float64), exit50=pl.Series(end, dtype=pl.Float64))

    with ThreadPoolExecutor(4) as pool:
        return pl.concat(pool.map(one, t.partition_by("symbol"))).filter(pl.col("entry").is_finite()).sort("date", "symbol")


def opening() -> dict:
    t, rule = leads.taken(OPEN), leads.SHORTS[OPEN][0]
    w = bar.window(END[OPEN])
    t = t.filter(pl.col("date").is_between(*(pl.lit(d).str.to_date() for d in END[OPEN])))
    gross, charge = leads.worth(t, rule)
    out = {"as it is": score(leads.by_day(t, gross - charge) / CAPITAL, OPEN) | {"trades": len(t), "shares": t["symbol"].n_unique()}}
    for wait in (1, 2, 5):
        late = later(t, wait)
        g, k = leads.worth(late, rule)
        out[f"filled at the open {wait} min after"] = score(leads.by_day(late, g - k) / CAPITAL, OPEN)
    own = t.with_columns(net=pl.Series(gross - charge)).group_by("symbol").agg(pl.col("net").sum()).sort("net", descending=True)
    keep = ~t["symbol"].is_in(own["symbol"][:5].implode()).to_numpy()
    out["without the best 5 shares"] = score(leads.by_day(t, (gross - charge) * keep) / CAPITAL, OPEN) | {"left out": own["symbol"][:5].to_list()}
    for name in (OPEN, "1 as found"):
        out[f"{name}, by account"] = {f"Rs {a / 1e5:.0f} lakh": round(bar.sharpe(leads.opening(name, capital=a)[0][w]), 2) for a in ACCOUNTS}
    out["random shares"] = others(rule)
    return out


def others(rule: trades.Setup, times: int = 2000, table: pl.DataFrame | None = None, period: tuple[str, str] = END[OPEN]) -> dict:
    """The same number of the day's other falling F&O shares, drawn at random instead of taken by surge."""
    table = leads.candidates() if table is None else table
    pool = table.filter(pl.col("window") == 5, pl.col("fo"), pl.col("side") == -1, pl.col("adv") >= leads.SHORTS[OPEN][1],
                        pl.col("price") > 100, pl.col("atr") > 2,
                        pl.col("date").is_between(*(pl.lit(d).str.to_date() for d in period))).sort("date", "symbol")
    went = (pool["enter"] >= 0).to_numpy() & pool["entry"].is_finite().to_numpy()
    gross, charge = leads.worth(pool, rule)
    both = np.stack([np.where(went, x, 0) for x in (gross - charge, gross)])
    listed = trades.shortlist(table.filter(pl.col("adv") >= leads.SHORTS[OPEN][1]), rule).group_by("date").len()
    day = pool["date"].to_numpy().astype("datetime64[D]")
    count = pool.select("date").join(listed, on="date", how="left")["len"].fill_null(0).to_numpy()
    first = np.maximum.accumulate(np.where(np.r_[True, day[1:] != day[:-1]], np.arange(len(day)), 0))
    place, w, rng, drawn = np.searchsorted(bar.days(), day), bar.window(period), np.random.default_rng(7), []
    for _ in range(times):
        order = np.lexsort((rng.random(len(day)), day))
        chosen = order[(np.arange(len(day)) - first) < count]
        drawn.append([bar.sharpe(np.bincount(place[chosen], x[chosen], len(bar.days()))[w]) for x in both])
    net, before = np.array(drawn).T
    a, b, _ = leads.opening(OPEN, 1.0, table)
    return {"net sharpe": round(bar.sharpe(a[w]), 2), "random": round(float(net.mean()), 2), "95% of random": round(float(np.quantile(net, 0.95)), 2),
            "luck %": round(100 * float((net >= bar.sharpe(a[w])).mean()), 2), "gross": round(bar.sharpe(b[w]), 2),
            "random gross": round(float(before.mean()), 2)}


def year_2026() -> dict:
    """The same doubts about 2026."""
    year, table = ("2026-01-01", str(unseen.LAST)), unseen.candidates()
    t, rule, w = leads.taken(OPEN, table), leads.SHORTS[OPEN][0], bar.window(year)
    days = pl.scan_parquet(sorted((unseen.RAW / "by share").glob("*.parquet"))).select(pl.col("Date").dt.date().unique().sort()).collect()
    days = days["Date"].to_numpy().astype("datetime64[D]")
    gross, charge = leads.worth(t, rule)
    net = leads.by_day(t, gross - charge) / CAPITAL
    out = {"as it is": round(bar.sharpe(net[w]), 2)}
    for wait in (1, 2, 5):
        late = later(t, wait, unseen.RAW / "by share", days)
        g, k = leads.worth(late, rule)
        out[f"filled at the open {wait} min after"] = round(bar.sharpe((leads.by_day(late, g - k) / CAPITAL)[w]), 2)
    own = t.with_columns(net=pl.Series(gross - charge)).group_by("symbol").agg(pl.col("net").sum()).sort("net", descending=True)
    keep = ~t["symbol"].is_in(own["symbol"][:5].implode()).to_numpy()
    out["without the best 5 shares"] = round(bar.sharpe(leads.by_day(t, (gross - charge) * keep)[w]), 2)
    best = np.sort(net[w])[:-5]
    out["without the best 5 days"] = round(best.mean() / best.std() * np.sqrt(252), 2)
    out["by account"] = {f"Rs {a / 1e5:.0f} lakh": round(bar.sharpe(leads.opening(OPEN, 1.0, table, a)[0][w]), 2) for a in ACCOUNTS}
    out["won %"], out["average trade, rupees"] = round(100 * float((gross > charge).mean())), round(float((gross - charge).mean()))
    month = bar.days()[w].astype("datetime64[M]")
    out["return % by month"] = {str(m): round(100 * float(net[w][month == m].sum()), 2) for m in np.unique(month)}
    c, m = combine.mix(bar.chandelier(), unseen.opening(OPEN), w)
    out["gain range"] = combine.gain_range(c, m)
    out["random shares"] = others(rule, table=table, period=year)
    return out


def gold() -> dict:
    net, _, _ = leads.mixed(GOLD)
    w = bar.window(END[GOLD])
    out = {"as it is": score(net, GOLD)}
    out["by account"] = {f"Rs {a / 1e5:.0f} lakh": round(bar.sharpe(leads.mixed(GOLD, capital=a)[0][w]), 2) for a in ACCOUNTS}
    cash = np.nan_to_num(leads.benchmarks.factors(bar.days())["cash"])
    metal = np.nan_to_num(leads.gold()) - cash
    stock = np.nan_to_num(leads.shares(1.0)[0]) - cash
    out["gold alone"], out["shares alone"] = round(bar.sharpe(metal[w]), 2), round(bar.sharpe(stock[w]), 2)
    early = bar.window(bar.CHOOSE)
    out["gold alone, 2010-20"], out["shares alone, 2010-20"] = round(bar.sharpe(metal[early]), 2), round(bar.sharpe(stock[early]), 2)
    for label, part in (("gold", metal), ("shares", stock)):
        x = leads.MONEY * 0.5 * part
        p = bar.pair(x, END[GOLD])
        out[f"chandelier with {label} only"] = {"gain": round(p["gain"], 2), "fall %": round(100 * p["pair fall"], 1)}
    return out


def sized() -> dict:
    """Chandelier at Rs 1 crore with the partners at sizes that can be held, costs worked out at that size."""
    c, out = np.nan_to_num(bar.chandelier()), {}
    for label, end, names in (("all three", bar.SECOND, (OPEN, GOLD)), ("opening range", bar.SECOND, (OPEN,)), ("momentum and gold", bar.SECOND, (GOLD,))):
        w = bar.window(end)
        out[label] = {"chandelier alone": [round(bar.sharpe(c[w]), 2), round(100 * c[w].mean() * 252, 1), round(100 * bar.fall(c[w]), 1)]}
        for times in (0.5, 1.0, 1.5, 2.0):
            r = c.copy()
            for n in names:
                r += times * np.nan_to_num(unseen.opening(n, capital=CAPITAL * times) if n == OPEN else leads.mixed(n, capital=CAPITAL * times)[0])
            out[label][f"partners at {times}"] = [round(bar.sharpe(r[w]), 2), round(100 * r[w].mean() * 252, 1), round(100 * bar.fall(r[w]), 1),
                                                  combine.gain_range(c[w], r[w])]
    return out


def dependence() -> dict:
    """neurotrader's runs test on chandelier's own trades, and its results after a losing and a winning one."""
    from analytics.settings import Backtest, backtest
    out = {}
    for kind, knobs in (("futures", {}), ("synthetic", {"opt_slip_ticks": 0.0, "opt_slip_pct": 0.5})):
        made = backtest(Backtest(kind=kind, strategy="chandelier", initial_balance=1e7, knobs=knobs)).account.trades
        gain = np.array([t.pnl for t in made])
        won = gain > 0
        up, down, n = won.sum(), (~won).sum(), len(won)
        runs, want = 1 + (won[1:] != won[:-1]).sum(), 2 * up * down / n + 1
        spread = np.sqrt((want - 1) * (want - 2) / (n - 1))
        out[kind] = {"trades": n, "won %": round(100 * won.mean()), "runs z": round(float((runs - want) / spread), 2),
                     "average after a loser": round(float(gain[1:][~won[:-1]].mean())), "after a winner": round(float(gain[1:][won[:-1]].mean()))}
    return out


def main() -> None:
    parts = {"opening": opening, "2026": year_2026, "gold": gold, "mix": sized, "trades": dependence}
    for name in sys.argv[1:] or parts:
        found = parts[name]()
        (WORK / f"check {name}.json").write_text(json.dumps(found, indent=1))
        print(name, json.dumps(found, indent=1), flush=True)


if __name__ == "__main__":
    main()
