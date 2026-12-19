"""Test both videos and save every figure the page and the note show.

    uv run python -m research.dual_momentum.study          # about three minutes, on three cores
    uv run python -m research.dual_momentum.study video    # only some steps, the rest stays as saved

Results go to reports/dual-momentum/results.json."""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, replace
from itertools import product
from multiprocessing import Pool

import numpy as np
import polars as pl

from research.dual_momentum import fetch, prices, shares, switch
from research.dual_momentum.switch import CASH, GOLD, STOCKS, Choice, Rule, daily, earned, held, measured, mixed
from research.equities import benchmarks, stats
from research.equities.fetch import INDEX
from workspace import ROOT

OUT = ROOT / "reports" / "dual-momentum" / "results.json"
WORKERS = 3
HALF = (0.0, 0.5, 0.5)  # of cash, stocks and gold
SPANS = {"2001–2007": ("2001-03-16", "2007-03-19"), "2007–2015": ("2007-03-19", "2015-04-01"),
         "the video’s years": ("2015-04-01", "2024-05-10"), "since then": ("2024-05-10", "2026-12-23"),
         "all": ("2001-03-16", "2026-12-23")}
SETTINGS_FROM = "2001-10-01"  # so that the longest look-back has its history too
WEEKS, HURDLES = (4, 8, 13, 20, 26, 28, 30, 36, 40, 44, 52), (0.0, 0.01, 0.02, 0.03, 0.04, 0.05)
US_SPANS = {"1972–1979": ("1972-01", "1980-01"), "1980–2000": ("1980-01", "2000-08"), "2000–2015": ("2000-08", "2015-04"),
            "2015–2026": ("2015-04", "2026-10"), "all": ("1972-01", "2026-10")}
PAID_SPANS = {"2007–2015": ("2007-03-20", "2015-12-31"), "2016–2020": ("2015-12-31", "2020-12-31"),
              "2021–2026": ("2020-12-31", "2026-12-23"), "all": ("2007-03-20", "2026-12-23")}
LIVE = ("2025-12-05", "2026-11-23")  # the review's own year; 7 December 2025 was a Sunday
FILMED = ("2025-12-11", "2026-12-11")  # and "the last one year" of the video, made on 12 December 2026
READINGS = [shares.Reading(classes, own, skip, keep) for classes, (own, skip), keep in product(
    [(3,), (6,), (9,), (12,), (6, 12)], [((6,), 0), ((12,), 0), ((12,), 1), ((6, 12), 0)], [15, 22, 30])]
PARTS = {"As published: the best two of four": shares.Reading(),
         "No choice of classes: a quarter in each": shares.Reading(always=(0, 1, 2, 3)),
         "Both kinds of shares, always": shares.Reading(always=(0, 1)),
         "Large caps and gold, always": shares.Reading(always=(0, 2)),
         "Smaller caps and gold, always": shares.Reading(always=(1, 2))}
RANDOM = 60  # portfolios with shares drawn at random


def rule_and_others(c: Choice, rule: Rule = Rule()) -> dict[str, np.ndarray]:
    return {"rule": earned(c, held(c, rule), rule), "half": mixed(c, HALF), "stocks": daily(c)[STOCKS], "gold": daily(c)[GOLD]}


def table(c: Choice, series: dict[str, np.ndarray], spans: dict[str, tuple]) -> dict:
    return {span: {name: measured(c, r, *ends) for name, r in series.items()} for span, ends in spans.items()}


def lines(days: np.ndarray, series: dict[str, np.ndarray], start, points: int = 700) -> dict:
    """What one rupee became since [start], on about [points] days."""
    used = days >= np.datetime64(start)
    at = np.unique(np.linspace(0, used.sum() - 1, points).astype(int))
    grown = {name: np.concatenate([[1], np.cumprod(1 + r[used][1:])])[at] for name, r in series.items()}
    return {"days": [str(d) for d in days[used][at]], "series": grown}


def yearly(days: np.ndarray, series: dict[str, np.ndarray], start) -> dict:
    used = days > np.datetime64(start)
    years = [str(y) for y in stats.periods(next(iter(series.values()))[used], days[used], "Y")[0]]
    return {"years": years, "series": {name: stats.periods(r[used], days[used], "Y")[1] for name, r in series.items()}}


def video() -> dict:
    """The author's own sheet, with its mistake and without it."""
    rows = pl.read_parquet(fetch.path("factorlab", "dual-momentum", "1w"))
    wrong, right = (switch.spreadsheet(rows, delay) for delay in (-1, 0))
    days, wanted, last = wrong["days"], wrong["wanted"], np.searchsorted(wrong["days"], np.datetime64("2015-04-01"))
    turned = np.flatnonzero(np.diff(wanted, prepend=CASH))
    turned = turned[turned > last]
    credited, real = (np.diff(np.log(x["Strategy"]["growth"]), prepend=0) for x in (wrong, right))
    of = np.stack([np.full(len(days), switch.HURDLE / 40), *(prices.change(rows[k].to_numpy()) for k in ("nifty", "gold"))])
    weeks = [{"day": str(days[i]), "from": int(wanted[i - 1]), "to": int(wanted[i]), "stocks": of[STOCKS, i], "gold": of[GOLD, i],
              "credited": of[wanted[i], i], "earned": of[wanted[i - 1], i]} for i in turned]
    figures = {name: {who: {k: v for k, v in x[who].items() if k != "growth"} for who in ("Strategy", "NIFTYBEES", "GOLDBEES")}
               for name, x in {"wrong": wrong, "right": right}.items()}
    growth = {"wrong": wrong["Strategy"]["growth"], "right": right["Strategy"]["growth"],
              "stocks": right["NIFTYBEES"]["growth"], "gold": right["GOLDBEES"]["growth"]}
    return figures | {"switches": len(turned), "in switch weeks": {"wrong": np.expm1(credited[turned].sum()), "right": np.expm1(real[turned].sum())},
                      "helped": sum(w["credited"] > w["earned"] for w in weeks),
                      "examples": sorted(weeks, key=lambda w: w["earned"] - w["credited"])[:4], "prices": agreement(rows),
                      "lines": {"days": [str(d) for d in days[last:]], "series": {k: v[last:] for k, v in growth.items()}}}


def agreement(rows: pl.DataFrame) -> list[dict]:
    """The author's closes against NSE's files, and those against Nubra's history."""
    nubra, out = pl.read_parquet(fetch.path("nse", "etfs", "1d")), []
    for key, column in {"NIFTYBEES": "nifty", "GOLDBEES": "gold"}.items():
        for name, other in {"the video": rows.select("date", other=column), "Nubra": nubra.filter(pl.col("key") == key).select("date", other="close")}.items():
            gap = other.join(prices.etf(key).filter(pl.col("date") <= pl.date(2026, 10, 26)), on="date").select((pl.col("other") / pl.col("close") - 1).abs()).to_series()
            out.append({"key": key, "with": name, "days": gap.len(), "close": float((gap < 0.001).mean()), "worst": gap.max()})
    return out


def after_tax(c: Choice, start: str) -> dict[str, float]:
    """Yearly return when everything is sold and taxed at the end, for each way to invest."""
    a = np.searchsorted(c.days, np.datetime64(start))
    part = Choice(*(x[a:] for x in (c.days, c.cash, c.stocks, c.gold)))
    own, only = held(c, Rule())[a:], np.eye(3)
    turned = np.flatnonzero(np.diff(own, prepend=-1))
    ends = np.flatnonzero(np.diff(part.days.astype("datetime64[Y]").astype(int)))
    orders = {"rule": [(int(t) + 1, only[own[t]]) for t in turned if t + 1 < len(own) - 1], "stocks": [(0, only[STOCKS])],
              "gold": [(0, only[GOLD])], "half": [(0, HALF), *((int(t), HALF) for t in ends)]}
    years = (part.days[-1] - part.days[0]).astype(int) / 365.25
    return {name: switch.taxed(part, each) ** (1 / years) - 1 for name, each in orders.items()}


def india() -> dict:
    c, start = prices.india(), SPANS["all"][0]
    series, own = rule_and_others(c), held(c, Rule())
    spans = table(c, series, SPANS)
    for span, (a, b) in SPANS.items():
        i, j = np.searchsorted(c.days, np.datetime64(a)), np.searchsorted(c.days, np.datetime64(b), "right")
        spans[span]["held"] = {"switches": int((np.diff(own[i:j]) != 0).sum()), "time": [float((own[i:j] == k).mean()) for k in range(3)]}
    return {"spans": spans, "lines": lines(c.days, series, start), "years": yearly(c.days, series, start), "after tax": after_tax(c, start)}


def settings() -> dict:
    c, ends = prices.india(), (SETTINGS_FROM, SPANS["all"][1])
    run = lambda rule, on=c: measured(on, earned(on, held(on, rule), rule), *ends)  # noqa: E731
    grid = [[run(Rule(weeks=w, hurdle=h)) for h in (*HURDLES, None)] for w in WEEKS]
    others = {"The video’s settings": run(Rule()), "Next 50 in place of the NIFTY 50": run(Rule(), prices.india("JUNIORBEES")),
              "The video’s flow chart: no gold while stocks trail the deposit": run(Rule(stocks_first=True)),
              "Look every 2 weeks": run(Rule(every=2)), "Look every 4 weeks": run(Rule(every=4)),
              "Trade 3 days later": run(Rule(delay=4)), "No costs": run(Rule(cost=0)), "0.25% an order": run(Rule(cost=0.0025)),
              "0.5% an order": run(Rule(cost=0.005))}
    days = {name: run(Rule(weekday=k)) for k, name in enumerate(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])}
    next50 = prices.india("JUNIORBEES")
    beside = {k: measured(c, r, *ends) for k, r in rule_and_others(c).items() if k != "rule"}
    return {"weeks": WEEKS, "hurdles": [*HURDLES, None], "grid": grid, "others": others, "weekdays": days,
            "compared": beside | {"half next 50": measured(next50, mixed(next50, HALF), *ends)}}


def luck() -> dict:
    """The rule's own holdings moved to other dates, and how sure its lead over half and half is."""
    c, rule = prices.india(), Rule()
    a = np.searchsorted(c.days, np.datetime64(SPANS["all"][0]))
    own = np.concatenate([np.full(rule.delay + 1, CASH), held(c, rule)])[a + 1:len(c.days)]
    each, at, years = daily(c)[:, a + 1:], np.arange(len(own)), (c.days[-1] - c.days[a]).astype(int) / 365.25

    def yearly_return(own: np.ndarray) -> float:
        before = np.concatenate([own[:1], own[:-1]])
        orders = np.where(own != before, (own != CASH).astype(int) + (before != CASH), 0)
        return float(np.prod((1 + each[own, at]) * (1 - rule.cost) ** orders) ** (1 / years) - 1)

    shifted = np.array([yearly_return(np.roll(own, k)) for k in range(250, len(own) - 250, 5)])
    out = {"real": yearly_return(own), "shifted": shifted, "better": float((shifted > yearly_return(own)).mean())}
    for name, c, start, block in (("India", c, SPANS["all"][0], 63), ("US", prices.monthly("US"), "1972-01-01", 6)):
        series = rule_and_others(c)
        used = c.days > np.datetime64(start)
        both = np.log1p(np.stack([series["rule"], series["half"]], axis=1)[used])
        a_year = used.sum() / ((c.days[-1] - np.datetime64(start)).astype(int) / 365.25)
        ahead = np.concatenate([(x[..., 0] - x[..., 1]).mean(1) * a_year for x in (
            stats.resampled(both, times=500, block=block, seed=seed) for seed in range(4))])
        out[name] = {"ahead": float((both[:, 0] - both[:, 1]).mean() * a_year), "range": np.quantile(ahead, [.05, .95]), "chance": float((ahead > 0).mean())}
    return out


def elsewhere() -> dict:
    us, old = prices.monthly("US"), prices.monthly("India")
    countries = {}
    for fund, name in fetch.COUNTRIES.items():
        c = prices.country(fund)
        start = max(np.datetime64(SETTINGS_FROM), c.days[0] + 200)
        countries[name] = {k: measured(c, r, start, "2026-10-30") for k, r in rule_and_others(c).items()} | {"since": str(start)[:4]}
    series = rule_and_others(us)
    return {"US": table(us, series, US_SPANS), "US lines": lines(us.days, series, "1972-01-01"), "countries": countries,
            "India monthly": table(old, rule_and_others(old), {"all": ("1998-02", "2026-11")})["all"]}


def compared(w: shares.World) -> tuple[Choice, dict[str, np.ndarray]]:
    """On the days of the share study: the NIFTY 50, half NIFTY and half gold, and the free rule."""
    c = Choice(w.days, w.classes[shares.DEBT], w.classes[shares.LARGE], w.classes[shares.GOLD])
    own = prices.india()
    rule = np.interp(w.days.astype(int), own.days.astype(int), np.cumprod(1 + earned(own, held(own, Rule()), Rule())))
    return c, {"stocks": daily(c)[STOCKS], "half": mixed(c, HALF), "rule": prices.change(rule)}


def summary(reading: shares.Reading) -> dict:
    """One way to fill the gaps in the paid strategy's rules: twenty years, and the year of the review."""
    run, w = shares.simulate(reading), shares.world()
    c, _ = compared(w)
    gross = (1 + run.net) / (1 - run.cost) - 1
    return {"reading": asdict(reading), "spans": {span: measured(c, run.net.mean(0), *ends) for span, ends in PAID_SPANS.items()},
            "live": [measured(c, r, *LIVE)["total"] for r in gross]}


def paid(pool) -> dict:
    w, run = shares.world(), shares.simulate(shares.Reading())
    c, others = compared(w)
    series = {"paid": run.net.mean(0)} | others
    used, years = w.days > shares.BEGIN, measured(c, series["paid"], *PAID_SPANS["all"])["years"]
    gain, spell, _ = run.closed.T
    won = gain > 0
    # a subscriber has one start day, so one-year leads are counted for each of the four
    taxed = {name: stats.after_tax(series[name][used], w.days[used], 0.2) for name in ("paid", "stocks", "half")}
    grown = np.cumprod(1 + np.vstack([run.net, others["stocks"]])[:, used], axis=1)
    year = grown[:, 248:] / grown[:, :-248] - 1
    lead = (year[:-1] - year[-1]).ravel()
    chance = pool.map(summary, [shares.Reading(chance=seed) for seed in range(RANDOM)], chunksize=4)
    readings = pool.map(summary, READINGS, chunksize=4)
    parts = dict(zip(PARTS, pool.map(summary, PARTS.values())))
    return {"spans": table(c, series, PAID_SPANS), "lines": lines(w.days, series, "2007-03-20"),
            "starts": {span: [measured(c, r, *ends)["cagr"] for r in run.net] for span, ends in PAID_SPANS.items()},
            "cost": float(run.cost.sum(1).mean() / years), "turnover": float(run.traded.sum(1).mean() / 2 / years),
            "weight": run.weight[:, :, used].mean((0, 2)), "taxed each year": taxed,
            "closed": {"count": len(gain) / shares.STARTS, "won": float(won.mean()), "gain": float(gain[won].mean()), "loss": float(gain[~won].mean()),
                       "days won": float(spell[won].mean()), "days lost": float(spell[~won].mean())},
            "lead": {"above": float((lead >= 0.219).mean()), "below": float((lead <= -0.219).mean()), "behind": float((lead < 0).mean()),
                     "quantiles": np.quantile(lead, [.05, .25, .5, .75, .95])},
            "live": {k: measured(c, r, *LIVE)["total"] for k, r in series.items()},
            "readings": readings, "random": [x["spans"]["all"] | {"live": x["live"]} for x in chance], "parts": parts}


def claims() -> dict:
    """The review's market figures against the exchange's closes."""
    reports = pl.concat([pl.read_parquet(INDEX / name, columns=["date", "index", "close"]) for name in ("candles.parquet", "recent.parquet")])
    reports = reports.unique(["date", "index"], keep="first").sort("date")
    gold = prices.etf("GOLDBEES")

    def close(name: str, day: str) -> float:
        own = gold if name == "Gold" else reports.filter(pl.col("index") == name)
        return own.filter(pl.col("date") <= pl.lit(day).str.to_date())["close"][-1]

    marks = [LIVE[0], "2026-03-13", "2026-06-27", LIVE[1]]
    names = {"Nifty 50": 3, "Nifty Midcap 150": 2, "Nifty Smallcap 250": 2, "Nifty Microcap 250": 2, "Gold": 3}
    phases = {name: [close(name, b) / close(name, a) - 1 for a, b in zip(marks[:known], marks[1:])] for name, known in names.items()}
    days, smaller = [pl.lit(day).str.to_date() for day in FILMED], prices.yahoo()
    filmed = {name: (own := smaller.filter(pl.col("key") == key).sort("date")).filter(pl.col("date") <= days[1])["close"][-1]
              / own.filter(pl.col("date") <= days[0])["close"][-1] - 1 for name, key in zip(("Mid caps", "Small caps"), fetch.SMALLER)}
    filmed |= {name: close(name, FILMED[1]) / close(name, FILMED[0]) - 1 for name in ("Nifty 50", "Gold")}
    week = [close("Gold", day) for day in ("2026-01-22", "2026-01-29", "2026-02-05")]
    return {"phases": phases, "year": close("Nifty 50", LIVE[1]) / close("Nifty 50", LIVE[0]) - 1, "filmed": filmed,
            "gold weeks": [b / a - 1 for a, b in zip(week, week[1:])]}


def plain(x):
    """[x] as JSON takes it: five digits, blanks as null."""
    if isinstance(x, dict):
        return {str(k): plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, np.ndarray)):
        return [plain(v) for v in x]
    if isinstance(x, (float, np.floating)):
        return float(f"{x:.5g}") if math.isfinite(x) else None
    return x.item() if isinstance(x, np.generic) else x


def main() -> None:
    steps = {step.__name__: step for step in (video, india, settings, luck, elsewhere, claims, paid)}
    asked = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    asked.add_argument("steps", nargs="*", metavar="step", help=f"any of {', '.join(steps)}; all when left out")
    wanted = asked.parse_args().steps or list(steps)
    results = json.loads(OUT.read_text()) if OUT.exists() else {}
    with Pool(WORKERS) as pool:
        for name in wanted:
            results[name] = plain(steps[name](pool) if name == "paid" else steps[name]())
            print(name, flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results))
    print(OUT.relative_to(ROOT), f"{OUT.stat().st_size / 1e3:.0f} kB")


if __name__ == "__main__":
    main()
