"""Secondary holdout audit of the original pre-selected alternatives. No tuning on this sample."""

import json

import numpy as np
import pandas as pd
import polars as pl
from polars import col as c

from research.intraday_ml import fit, forward, score
from research.intraday_ml.panel import CACHE, OUT
from research.intraday_ml.strategy import fills, select
from research.intraday_ml.study import conditions
from research.opening_range import evaluate, trades


def main():
    a, b = fit.sample(fit.END)
    data = pl.read_parquet(CACHE / "new.parquet").filter((c("date") >= forward.BEGIN) & c("eligible"))
    test = {}
    for kind, past, today in [("direct", a, data), ("break", b, data.filter((c("rvol") >= 1) & (c("side") == -1)))]:
        train = past.filter((c("date") < fit.END) & c("label").is_finite())
        print(kind, len(train), len(today), flush=True)
        spec = (
            {
                "year": 2026,
                "strategy": "break_ensemble",
                "trained_through": str(train["date"].max()),
                "rows": len(train),
            }
            if kind == "break"
            else None
        )
        scores = fit.predict(
            train.select(fit.COLS).to_numpy(), train["label"].to_numpy(), today.select(fit.COLS).to_numpy(), spec
        )
        now = today.with_columns([pl.Series(name, values) for name, values in scores.items()])
        test[kind] = now
        if kind == "break":
            test["filter"] = now
            path = OUT / "break_ensemble_2026.json"
            path.write_text(json.dumps(spec, allow_nan=False))
            np.testing.assert_allclose(
                score.forecast(today.select(fit.COLS).to_numpy(), json.loads(path.read_text())),
                scores["blend"],
                atol=1e-8,
            )
            expected = select(now, ("break", "blend", 25))
            first = expected["date"].min()
            snapshot = data.filter(c("date") == first).select(
                *fit.KEY, "price", "last", "eligible", "rvol", "atr", "low5", "openvol", *fit.COLS
            )
            snapshot.write_parquet(OUT / "break_snapshot.parquet")
            result = score.orders(snapshot, path)
            assert result["symbol"].equals(expected.filter(c("date") == first)["symbol"])
    trend = pd.read_csv(CACHE / "chandelier.csv", index_col="date", parse_dates=["date"]).loc["2026":]
    earlier = pd.read_csv(OUT / "results.csv")
    ref = pl.read_csv(OUT / "forward_direct_fills.csv", try_parse_dates=True)
    rows = []
    for name, rule in conditions().items():
        a = select(test[rule[0]], rule)
        for slip in [5, 10, 15]:
            t = fills(a, rule[0], slip)
            if rule[0] != "direct":
                assert (t["exit_min"] >= 0).all()
            if name == "direct_tree" and slip == 5:
                np.testing.assert_allclose(t["net"].to_numpy(), ref["net"].to_numpy())
            p = evaluate.daily(t, trend.index)
            scenario = "base" if slip == 5 else f"{slip}bp"
            cash = (
                trades.CAPITAL
                + earlier.loc[(earlier.scenario == scenario) & (earlier.strategy == name), "pair_pnl"].item()
            )
            pnl = trend.pnl + p.strategy_pnl
            r = pnl / (cash + pnl.cumsum().shift(fill_value=0))
            perf = forward.pathstats(r)
            rows.append(
                {
                    "strategy": name,
                    "slip": slip,
                    "late": t["late"].sum(),
                    "pair_sharpe": perf["sharpe"],
                    "pair_period": perf["period"],
                    "pair_dd": perf["dd"],
                    "net_ex_best": t["net"].sum() - p.strategy_pnl.max(),
                }
                | evaluate.statistics(t, p)
            )
            if slip == 5:
                t.write_csv(OUT / (name + "_validation.csv"))
    table = pd.DataFrame(rows)
    table.to_csv(OUT / "validation.csv", index=False)
    print(
        table[["strategy", "slip", "trades", "net_bp", "pnl", "late", "pair_sharpe", "pair_period"]]
        .round(3)
        .to_string(index=False)
    )


if __name__ == "__main__":
    main()
