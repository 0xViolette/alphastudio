"""Run from the repository root with python -m research.steady.study."""

from datetime import date
from functools import lru_cache

import numpy as np
import pandas as pd

from analytics.backtest import run_backtest
from analytics.ledger import replay
from analytics.scenarios import backtest_args
from analytics.settings import Backtest, prepare
from research.equities import signals, stats
from research.steady.portfolio import Data, Rules, simulate

CAPITAL = 3_000_000
END = "2026-12-21"


@lru_cache
def chandelier(kind="synthetic", capital=CAPITAL, slip=0.5, strategy="chandelier"):
    end = "2020-12-31" if kind == "futures" else END
    settings = Backtest(
        kind=kind,
        strategy=strategy,
        initial_balance=capital,
        till_date=date.fromisoformat(end),
        knobs={"opt_slip_pct": slip} if kind == "synthetic" else {},
    )
    scenario, config = prepare(settings)
    bars = run_backtest(
        strategy,
        backtest_args(scenario, config),
        emitter=scenario.emitter,
        data_paths=scenario.data_paths,
        emitter_args=scenario.emitter_args,
    ).bars
    account = replay(bars, capital)
    rows = []
    held = 0.0
    for bar, equity in zip(bars, account.equity):
        largest = abs(held)
        for fill in bar.fills:
            held += fill.qty * fill.side
            largest = max(largest, abs(held))
        rows.append((bar.dt.date(), equity, largest * bar.high))
    frame = pd.DataFrame(rows, columns=["day", "equity", "peak"]).groupby("day").agg({"equity": "last", "peak": "max"})
    frame.index = pd.to_datetime(frame.index)
    frame["pnl"] = np.diff(frame.equity, prepend=capital)
    return frame[["pnl", "peak"]]


def metrics(x):
    days = x.index.to_numpy().astype("datetime64[D]")

    def describe(key):
        values = stats.performance(x[key].to_numpy(), x.rf.to_numpy(), days)
        years = ((x.index[-1] - x.index[0]).days + 1) / 365.25
        values["cagr"] = np.expm1(np.log1p(x[key]).sum() / years)
        values["calmar"] = values["cagr"] / -values["drawdown"] if values["drawdown"] else np.nan
        return values

    return pd.DataFrame({k: describe(k) for k in ["solo", "combined"]}).T


def intervals(x, reference, block=21, trials=5000):
    """Paired circular block bootstrap. Batch to keep peak memory independent of trial count."""
    paths = []
    rng = np.random.default_rng(2412)
    series = np.stack([x.combined, reference, x.rf])
    n = len(x)
    for i in range(0, trials, 100):
        count = min(100, trials - i)
        starts = rng.integers(n, size=(count, (n + block - 1) // block))
        ids = (starts[:, :, None] + np.arange(block)).reshape(count, -1)[:, :n] % n
        candidate, other, rf = series[:, ids]

        def numbers(r, rf):
            excess = r - rf
            return np.stack(
                [
                    np.expm1(np.log1p(r).mean(1) * 365.25 * n / ((x.index[-1] - x.index[0]).days + 1)),
                    excess.mean(1) * np.sqrt(252) / excess.std(1),
                ],
                axis=1,
            )

        paths.append(numbers(candidate, rf) - numbers(other, rf))
    sample = np.vstack(paths)
    return dict(
        zip(
            ["growth_low", "growth_high", "sharpe_low", "sharpe_high"],
            np.quantile(sample, [0.025, 0.975], axis=0).T.flatten(),
        )
    )


def summary(x):
    row = {}
    for key, r in metrics(x).iterrows():
        for name in ["cagr", "sharpe", "drawdown", "volatility", "worst_month"]:
            row[key + "_" + name] = r[name]
    for key in ("available", "prefunded"):
        row[key + "_ratio"] = (x[key] / x.peak).min()
        row[key + "_short15"] = int((x[key] < x.peak * 0.15).sum())
        row[key + "_short20"] = int((x[key] < x.peak * 0.2).sum())
    return row | {
        "correlation": x.addition.corr(x.solo),
        "turnover": (x.traded / x.nav).mean() * 252,
        "costs": (x.fees / x.nav).mean() * 252,
        "total_fees": x.fees.sum(),
        "final": x.nav.iloc[-1],
        "solo_final": x.base.iloc[-1],
    }


def study():
    from workspace import ROOT

    out = ROOT / "reports" / "steady"
    out.mkdir(parents=True, exist_ok=True)
    data = Data.load("2026-12-23")
    rows, tests, annual, separate = [], [], [], []
    with np.errstate(invalid="ignore"):  # Pre-listing and written-off stocks have no valid price ratio.
        data.prior = signals.family(data.f, data.f.members(), signals.MOMENTUM)
    for kind in ["synthetic", "futures"]:
        book = chandelier(kind)
        log = []
        x = simulate(data, book, CAPITAL, log=log)
        print(kind, x.index[0], x.index[-1], len(x), flush=True)
        print(metrics(x).round(4).to_string(), flush=True)
        rows.append({"kind": kind, "case": "main"} | summary(x))
        x.to_csv(out / f"{kind}.csv", index_label="date")
        pd.DataFrame(log, columns=["signal", "execution", "symbol", "net_buy_inr", "cost_inr"]).to_csv(
            out / f"{kind}_orders.csv", index=False
        )
        for year, part in x.groupby(x.index.year):
            annual.append(dict(kind=kind, year=year, **((1 + part[["solo", "combined"]]).prod() - 1).to_dict()))
        for block in [21, 63]:
            tests.append({"kind": kind, "reference": "solo", "block": block} | intervals(x, x.solo, block))
        standalone = simulate(data, book * 0, CAPITAL * 0.35, Rules(fraction=0.9))
        separate.append(
            {
                "kind": kind,
                "correlation": standalone.combined.corr(x.solo),
                **metrics(standalone.assign(solo=x.solo)).loc["combined"].to_dict(),
            }
        )
        variants = {
            "prior momentum": Rules(prior_momentum=True),
            "prior stocks": Rules(prior_momentum=True, fixed_stock_weight=1, count=30),
            "passive bills": Rules(passive=True, fixed_stock_weight=0.5, earn_cash=True),
            "passive": Rules(passive=True, fixed_stock_weight=0.5),
            "fixed": Rules(fixed_stock_weight=0.5),
            "passive breadth": Rules(passive=True),
            "no cap": Rules(cap=np.inf),
            "only stocks": Rules(fixed_stock_weight=1),
            "only gold": Rules(fixed_stock_weight=0),
            "double costs": Rules(cost=2),
            "delay": Rules(delay=2),
            "cash earns bills": Rules(earn_cash=True),
            "25%": Rules(fraction=0.25),
            "45%": Rules(fraction=0.45),
            "105 days": Rules(lookback=105),
            "147 days": Rules(lookback=147),
            "15 stocks": Rules(count=15),
            "25 stocks": Rules(count=25),
            "200 universe": Rules(universe=200),
            "400 universe": Rules(universe=400),
        }
        for case, rules in variants.items():
            alt = simulate(data, book, CAPITAL, rules)
            rows.append({"kind": kind, "case": case} | summary(alt))
            if case == "passive":
                tests.append({"kind": kind, "reference": case, "block": 21} | intervals(x, alt.combined))
                tests.append({"kind": kind, "reference": "passive vs solo", "block": 21} | intervals(alt, alt.solo))
                alt.to_csv(out / f"{kind}_passive.csv", index_label="date")
            if case == "cash earns bills":
                tests.append({"kind": kind, "reference": case, "block": 21} | intervals(alt, alt.solo))
        for case, settings, rule in [
            ("10 lakh", {"capital": 1_000_000}, Rules()),
            ("20 lakh", {"capital": 2_000_000}, Rules()),
            ("earlier trail", {"strategy": "chandelier_35_fix"}, Rules()),
            ("1% slip + double costs", {"slip": 1.0}, Rules(cost=2)),
        ]:
            if kind == "synthetic":
                b = chandelier(kind, **settings)
                rows.append(
                    {"kind": kind, "case": case} | summary(simulate(data, b, settings.get("capital", CAPITAL), rule))
                )
        for name, records in [("cases", rows), ("bootstrap", tests), ("years", annual), ("standalone", separate)]:
            pd.DataFrame(records).to_csv(out / f"{name}.csv", index=False)
        print(pd.DataFrame(tests).to_string(index=False), flush=True)


if __name__ == "__main__":
    study()
