"""Exploratory comparisons after the primary test, substituting the existing equity rankings."""

from dataclasses import replace

import numpy as np
import pandas as pd

from research.equities import signals
from research.steady.portfolio import Data, Rules, simulate
from research.steady.study import CAPITAL, chandelier, intervals, summary
from workspace import ROOT


def controls():
    out = ROOT / "reports" / "steady"
    data = Data.load("2026-12-23")
    rows, tests = [], []
    for name, scores in [("six", signals.MOMENTUM), ("four", dict(list(signals.MOMENTUM.items())[:4]))]:
        # The first four inputs use no sector labels. The remaining two use historical reconstructions.
        with np.errstate(invalid="ignore"):
            data.prior = signals.family(data.f, data.f.members(), scores)
        rules = Rules(prior_momentum=True)
        for kind in ["synthetic", "futures"]:
            book = chandelier(kind)
            for case, r in {
                "breadth": rules,
                "fixed": replace(rules, fixed_stock_weight=0.5),
                "25%": replace(rules, fraction=0.25),
                "bills": replace(rules, earn_cash=True),
                "double": replace(rules, cost=2),
                "delay": replace(rules, delay=2),
            }.items():
                log = []
                x = simulate(data, book, CAPITAL, r, log)
                tag = {"kind": kind, "score": name, "case": case}
                rows.append(tag | summary(x))
                if case in {"breadth", "bills", "25%"}:
                    tests.append(tag | {"against": "solo"} | intervals(x, x.solo))
                if case == "breadth":
                    x.to_csv(out / f"{kind}_{name}.csv", index_label="date")
                    pd.DataFrame(log, columns=["signal", "execution", "symbol", "net_buy_inr", "cost_inr"]).to_csv(
                        out / f"{kind}_{name}_orders.csv", index=False
                    )
                    passive = pd.read_csv(out / f"{kind}_passive.csv")
                    tests.append(tag | {"against": "passive"} | intervals(x, passive.combined))
            pd.DataFrame(rows).to_csv(out / "controls.csv", index=False)
            pd.DataFrame(tests).to_csv(out / "controls_bootstrap.csv", index=False)


if __name__ == "__main__":
    controls()
