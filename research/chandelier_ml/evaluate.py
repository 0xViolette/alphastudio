"""Paired native simulations. Only the preselected ML policy enters the test."""

import sys
from dataclasses import asdict

import numpy as np
import pandas as pd
from minute_path import replay_minutes
from study import CANDIDATES, CAP, OUT, TMP, market, run, settings, stats, train

from research.opening_range.evaluate import confidence

CASES = {
    "synthetic": ("extrema", "2025-01-01", "2026-12-21", 1),
    "futures": ("futures", "2025-01-01", "2026-11-04", 1),
    "double": ("extrema", "2025-01-01", "2026-12-21", 2),
    "minute": ("extrema", "2025-01-01", "2026-12-21", 1),
    "full": ("extrema", "2021-10-25", "2026-12-21", 1),
}


def bt(case, policy, m, forecasts):
    k, start, end, slip = CASES[case]
    tape = None
    if case == "minute":
        path = TMP / "min.bin"
        if not path.exists():
            path.write_bytes(replay_minutes())
        tape = path.read_bytes()
    params = None if policy == "original" and k == "extrema" else settings(k, m, forecasts, policy)
    ledger, pnl = run(k, params, start, end, slip, tape)
    df = pd.DataFrame([asdict(t) for t in ledger.trades])
    df.to_csv(OUT / f"{case}_{policy}_trades.csv", index=False)
    if ledger.net_qty[-1] == 0:
        np.testing.assert_allclose(df.pnl.sum(), pnl.sum(), atol=0.01)
    pnl.to_csv(TMP / f"{case}_{policy}.csv", index_label="date", header=["pnl"])
    row = dict(case=case, policy=policy, **stats(ledger, pnl))
    pd.DataFrame([row]).to_csv(TMP / f"{case}_{policy}_results.csv", index=False)
    print("done", case, policy, flush=True)


def controls():
    markets = {k: market(k) for k in ["futures", "extrema"]}
    for case, (k, *_) in CASES.items():
        for policy in ["original", "early", "wide"]:
            bt(case, policy, markets[k], None)


def returns(pnl):
    return pnl / (CAP + pnl.cumsum().shift(fill_value=0))


def evaluate():
    chosen = (OUT / "choice.txt").read_text().strip()
    assert chosen in CANDIDATES
    markets = {k: market(k) for k in ["futures", "extrema"]}
    forecasts = train(markets, 2026)
    for k, m in markets.items():
        scores = forecasts[k][chosen.split("_")[0]]
        params = settings(k, m, forecasts[k], chosen)
        params.assign(forecast_long=scores[:, 0], forecast_short=scores[:, 1]).loc["2015":].to_csv(
            OUT / f"{k}_decisions.csv", index_label="bar"
        )
    for case, (k, *_) in CASES.items():
        bt(case, chosen, markets[k], forecasts[k])


def summarize():
    chosen = (OUT / "choice.txt").read_text().strip()
    results = []
    paired = []
    byyear = []
    policies = ["original", "early", "wide", chosen]
    for case in CASES:
        daily = {}
        for policy in policies:
            filename = TMP / f"{case}_{policy}"
            x = pd.read_csv(str(filename) + ".csv", index_col=0, parse_dates=True).pnl
            daily[policy] = x
            row = pd.read_csv(str(filename) + "_results.csv").iloc[0].to_dict()
            results.append(row)
            for year, r in returns(x).groupby(x.index.year):
                byyear.append({"case": case, "policy": policy, "year": year, "net_return": (1 + r).prod() - 1})
        d = pd.DataFrame(daily)
        assert not d.isna().any().any()
        d.to_csv(OUT / f"{case}_daily.csv", index_label="date")
        for p in policies[:-1]:
            data = pd.DataFrame(
                {"strategy_pnl": d[chosen] - d[p], "solo_return": returns(d[p]), "return": returns(d[chosen])}
            )
            interval = confidence(data)
            paired.append(
                {
                    "case": case,
                    "comparison": p,
                    "delta_low": interval["delta_sharpe_low"],
                    "delta_high": interval["delta_sharpe_high"],
                    "corr": data.solo_return.corr(data["return"]),
                }
            )
    pd.DataFrame(results).to_csv(OUT / "results.csv", index=False)
    pd.DataFrame(paired).to_csv(OUT / "paired.csv", index=False)
    pd.DataFrame(byyear).to_csv(OUT / "years.csv", index=False)
    print(pd.DataFrame(results)[["case", "policy", "sharpe", "cagr", "dd", "trades"]].round(4).to_string(index=False))


if __name__ == "__main__":
    actions = {"controls": controls, "evaluate": evaluate, "summarize": summarize}
    for action in sys.argv[1:] or list(actions):
        actions[action]()
