"""Post-selection diagnostic. Apply only the fitted width to the original trail."""

import pandas as pd
from evaluate import CASES, returns
from study import OUT, TMP, run, stats

from research.opening_range.evaluate import confidence


def isolate():
    assert (OUT / "choice.txt").read_text().strip() == "tree_smooth"
    rows = []
    for case, (k, start, end, slip) in CASES.items():
        params = pd.read_csv(OUT / f"{k}_decisions.csv", index_col=0, parse_dates=True).iloc[:, :5].copy()
        params[["start_l", "start_s"]] = 0.0
        data = pd.read_csv(OUT / f"{case}_daily.csv", index_col=0, parse_dates=True)
        tape = (TMP / "min.bin").read_bytes() if case == "minute" else None
        ledger, pnl = run(k, params, start, end, slip, tape)
        assert data.index.equals(pnl.index)
        panel = pd.DataFrame(
            {"strategy_pnl": pnl - data.original, "solo_return": returns(data.original), "return": returns(pnl)}
        )
        ci = confidence(panel)
        row = dict(
            case=case, **stats(ledger, pnl), delta_low=ci["delta_sharpe_low"], delta_high=ci["delta_sharpe_high"]
        )
        rows.append(row)
        print(case, *(round(row[k], 4) for k in ["sharpe", "cagr", "dd"]), flush=True)
        pnl.to_csv(OUT / f"{case}_width_only.csv", index_label="date", header=["pnl"])
        pd.DataFrame(rows).to_csv(OUT / "width_only.csv", index=False)


if __name__ == "__main__":
    isolate()
