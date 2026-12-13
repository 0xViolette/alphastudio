"""Compare locked trades, costs, controls and combined paths on the common trading calendar."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import polars as pl
from polars import col as c

from research.intraday_ml.panel import OUT
from research.intraday_ml.replay import delayed, replay
from research.intraday_ml.strategy import fills, grid, panels, select
from research.opening_range import evaluate
from research.opening_range.daily import WORK


def chosen():
    choice = json.loads((OUT / "selection.json").read_text())
    return (choice["kind"], choice["model"], choice["cut"])


def conditions():
    return {
        "primary": chosen(),
        "break_tree": ("break", "tree", 25),
        "direct_tree": ("direct", "tree", 40),
        "break_ensemble": ("break", "blend", 25),
        "direct_ensemble": ("direct", "blend", 25),
        "simple": ("filter", "ridge", -np.inf),
    }


def block(pair, base):
    y = pair.copy()
    y["solo_return"] = base["return"]
    y["strategy_pnl"] -= base.strategy_pnl
    return evaluate.confidence(y, 21)


def main():
    trend = pd.read_csv(WORK / "chandelier.csv", parse_dates=["date"], index_col="date")
    days = trend.index
    assert len(days) == 1040
    data = panels(False)
    grid(data, days).to_csv(OUT / "all_rules.csv", index=False)
    data["break"] = data["filter"] = replay(data["break"])
    old = pd.read_csv(Path("reports/opening_range/surge_short_daily.csv"), index_col="date", parse_dates=["date"])
    oldfills = pl.read_csv("reports/opening_range/surge_short_fills.csv", try_parse_dates=True)
    assert days.equals(old.index)
    print(
        "Chandelier", evaluate.performance(trend.pnl), "prior strategy", evaluate.performance(old.combined), flush=True
    )
    rows, years, ci, quality = [], [], [], []

    def measure(name, scenario, t, order_count):
        assert (t["stamp"] < t["date"]).all() and (t["expiry"] >= t["date"]).all()
        assert t.n_unique(["date", "symbol"]) == len(t)
        assert (t["enter"] >= 6).all()
        np.testing.assert_allclose(
            t["net"].to_numpy(), (t["gross"] - t["slippage"] - t["fees"] - t["extra"]).to_numpy(), atol=0.001
        )
        path = evaluate.daily(t, days)
        pair, stats = evaluate.compare(trend, path, False)
        row = (
            {
                "strategy": name,
                "scenario": scenario,
                "orders": order_count,
                "thin": (t["thin_entry"] | t["thin_exit"]).sum(),
                "late": t["late"].sum(),
                "longs": (t["side"] > 0).sum(),
            }
            | evaluate.statistics(t, path)
            | stats
        )
        rows.append(row)
        if scenario == "base":
            t.write_csv(OUT / (name + "_fills.csv"))
            pair.to_csv(OUT / (name + "_daily.csv"), index_label="date")
            for year, g in pair.groupby(pair.index.year):
                years.append(
                    {
                        "strategy": name,
                        "year": year,
                        "trades": t.filter(c("date").dt.year() == year).height,
                        "pnl": g.strategy_pnl.sum(),
                        "solo": (1 + g.solo_return).prod() - 1,
                        "combined": (1 + g["return"]).prod() - 1,
                    }
                )
            clean = t.filter(c("matched") & c("volcheck").is_between(0.9, 1.1))
            best = t.group_by("symbol").agg(c("net").sum()).sort("net", descending=True).head(5)
            common = t.join(oldfills.select("date", "symbol"), on=["date", "symbol"], how="semi")
            quality.append(
                {
                    "strategy": name,
                    "best_five_days": path.strategy_pnl.nlargest(5).sum(),
                    "best_five_stocks": best["net"].sum(),
                    "ex_best_5_dates": t["net"].sum() - path.strategy_pnl.nlargest(5).sum(),
                    "clean_trades": len(clean),
                    "clean_net": clean["net"].sum(),
                    "common_trades": len(common),
                    "outside_pnl": t["net"].sum() - common["net"].sum(),
                    "cash_buffer": pair.screen.min(),
                    "over_full_minute": ((t["qty"] > t["print_vol"]) | (t["qty"] > t["exit_vol"])).sum(),
                    "worst_day": path.strategy_pnl.min(),
                    "prior_pnl_corr": old.strategy_pnl.corr(path.strategy_pnl),
                }
            )
        return pair

    baselines = {}
    for name, rule in reversed(list(conditions().items())):
        kind = rule[0]
        a = select(data[kind], rule)
        for scenario, slip, lag, penalty in [
            ("base", 5, False, 0),
            ("10bp", 10, False, 0),
            ("15bp", 15, False, 0),
            ("thin", 5, False, 20),
            ("10bp_thin", 10, False, 20),
            ("delay", 5, True, 0),
            ("delay10", 10, True, 0),
        ]:
            b = delayed(a) if lag and kind != "direct" else a
            t = fills(b, kind, slip, 7 if lag else 6, penalty)
            pair = measure(name, scenario, t, len(a))
            if name == "simple":
                baselines[scenario] = pair
            if scenario in ["base", "10bp", "10bp_thin"]:
                ci.append({"strategy": name, "scenario": scenario, "versus": "chandelier"} | evaluate.confidence(pair))
                if name != "simple":
                    ci.append(
                        {"strategy": name, "scenario": scenario, "versus": "simple"} | block(pair, baselines[scenario])
                    )
                if scenario == "base":
                    ci.append({"strategy": name, "scenario": scenario, "versus": "original"} | block(pair, old))
        print(name, "done", flush=True)
    for file, result in [("results", rows), ("years", years), ("paired", ci), ("audit", quality)]:
        pd.DataFrame(result).to_csv(OUT / (file + ".csv"), index=False)


if __name__ == "__main__":
    main()
