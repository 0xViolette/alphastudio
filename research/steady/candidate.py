"""Paper candidate selected after comparisons. Keep gold weight fixed and use no sector information."""

from dataclasses import replace

import numpy as np
import pandas as pd

from research.equities import signals
from research.steady.portfolio import Data, Rules, simulate
from research.steady.study import CAPITAL, chandelier, intervals, metrics, summary
from workspace import ROOT

RULES = Rules(prior_momentum=True, fixed_stock_weight=0.5)
SIGNALS = ("12 months less the last", "6 months less the last", "3 months less the last", "12 months per unit of risk")


def inputs():
    data = Data.load("2026-12-23")
    with np.errstate(invalid="ignore"):  # No score across written-off or pre-listing observations
        data.prior = signals.family(data.f, data.f.members(), {key: signals.MOMENTUM[key] for key in SIGNALS})
    return data


def run():
    data = inputs()
    out = ROOT / "reports" / "steady"
    out.mkdir(exist_ok=True, parents=True)
    rows, tests, own = [], [], []
    for kind in ["synthetic", "futures"]:
        book = chandelier(kind)
        for case, rule in [
            ("fixed", RULES),
            ("25%", replace(RULES, fraction=0.25)),
            ("double", replace(RULES, cost=2)),
            ("delay", replace(RULES, delay=2)),
            ("bills", replace(RULES, earn_cash=True)),
        ]:
            log = []
            x = simulate(data, book, CAPITAL, rule, log)
            tag = {"kind": kind, "case": case}
            rows.append(tag | summary(x))
            if case in {"fixed", "bills"}:
                tests.append(tag | {"against": "solo", "block": 21} | intervals(x, x.solo))
            if case == "fixed":
                x.to_csv(out / f"{kind}_candidate.csv", index_label="date")
                pd.DataFrame(log, columns=["signal", "execution", "symbol", "net_buy_inr", "cost_inr"]).to_csv(
                    out / f"{kind}_candidate_orders.csv", index=False
                )
                passive = simulate(data, book, CAPITAL, Rules(passive=True, fixed_stock_weight=0.5))
                tests.append(tag | {"against": "passive", "block": 21} | intervals(x, passive.combined))
                tests.append(tag | {"against": "solo", "block": 63} | intervals(x, x.solo, block=63))
                standalone = simulate(data, book * 0, CAPITAL * 0.35, replace(rule, fraction=0.90))
                own.append(
                    {
                        "kind": kind,
                        "correlation": standalone.combined.corr(x.solo),
                        **metrics(standalone.assign(solo=x.solo)).loc["combined"].to_dict(),
                    }
                )
        if kind == "synthetic":
            for case, capital, slip, strategy in [
                ("10 lakh", 1000000, 0.5, "chandelier"),
                ("20 lakh", 2000000, 0.5, "chandelier"),
                ("1% slip plus double", CAPITAL, 1.0, "chandelier"),
                ("earlier trail", CAPITAL, 0.5, "chandelier_35_fix"),
            ]:
                adjusted = chandelier(kind, capital=capital, slip=slip, strategy=strategy)
                x = simulate(data, adjusted, capital, replace(RULES, cost=2 if slip == 1 else 1))
                rows.append({"kind": kind, "case": case} | summary(x))
        for suffix, values in [("cases", rows), ("bootstrap", tests), ("standalone", own)]:
            pd.DataFrame(values).to_csv(out / f"candidate_{suffix}.csv", index=False)


if __name__ == "__main__":
    run()
