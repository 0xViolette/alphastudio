"""Reproduce the initial signal screen. These simplified mixtures omit allocation costs and daily drift."""

import numpy as np
import pandas as pd

from research.dual_momentum.prices import change, etf, latest, series
from research.equities import benchmarks, facts, trading
from workspace import ROOT


def screen():
    f = facts.load("2020-12-31")
    days = f.panel.days
    member = f.members()
    use = np.flatnonzero(days >= np.datetime64("2007-05-01"))
    gold = change(latest(days, *series(etf("GOLDBEES"))))
    cash = benchmarks.factors(days)["cash"]
    clipped = np.clip(f.returns, -0.02, 0.02)

    def ranks(x):
        order = np.argsort(np.argsort(np.where(member, x, -np.inf), axis=1), axis=1)
        return np.where(member, order, np.nan)

    def sharpe(x):
        excess = (x - cash)[use]
        return excess.mean() / excess.std() * np.sqrt(250)

    base = facts.rolling(f.returns, 252) / f.volatility
    signs = facts.rolling(np.sign(f.returns), 252)
    scores = {
        "12 months": base,
        "12 months capped": facts.rolling(clipped, 252) / f.volatility,
        "combined ranks": ranks(signs) + ranks(base),
        "signs": signs,
        "6 months capped": facts.rolling(clipped, 126) / f.volatility,
    }
    breadth = ((facts.rolling(f.returns, 126) > 0) & member).sum(1) / np.maximum(member.sum(1), 1)
    weight = np.zeros(len(days))
    for t in range(use[0] - 1, use[-1], 21):
        weight[t + 1 : t + 22] = np.clip(breadth[t], 0.25, 0.75)
    rows = []
    for name, score in scores.items():
        for beta in [np.inf, 1]:
            rules = trading.Rules(hold=20, keep=40, beta_cap=beta)
            equity = trading.simulate(f, member, score, rules, trading.Costs(capital=700000)).net.mean(0)
            rows.append(
                {
                    "score": name,
                    "max_beta": beta,
                    "stocks": sharpe(equity),
                    "equal": sharpe(0.5 * equity + 0.5 * gold),
                    "breadth": sharpe(weight * equity + (1 - weight) * gold),
                }
            )
    out = ROOT / "reports" / "steady"
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out / "screen.csv", index=False)


if __name__ == "__main__":
    screen()
