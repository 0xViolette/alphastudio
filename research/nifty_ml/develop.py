import numpy as np
import pandas as pd
from engine import CAP, OUT, TMP, run
from model import Market, Spec, fit

from analytics.ledger import replay
from research.opening_range.evaluate import performance


def execute(k, o, left, right, slip=1, path_bytes=None, capital=CAP):
    if o is not None:
        o = o.loc[left:right].copy()
        o.iloc[-2:, 3] = 1
    r, ix = run(k, o, slip, left, right, path_bytes, capital)
    ledger = replay(r.bars, capital)
    daily = pd.Series(ledger.equity, index=ix.normalize()).groupby(level=0).last()
    pnl = daily.diff().fillna(daily.iloc[0] - capital)
    if o is not None:
        assert ledger.net_qty[-1] == 0
        if k == "futures":
            assert not np.any(np.array(ledger.net_qty)[o.force.shift(fill_value=0).eq(1)])
    return ledger, pnl


def main():
    m = Market("futures")
    rows = []
    for s in [Spec(6, 26, 0), Spec(-1, 26, 0), Spec(0, 26, 0), Spec(13, 52, 12), Spec(3, 52, 12), Spec(0, 52, 12)]:
        m.candidates(s)
        pred = fit(m, {"f": m}, 2015, 2024)
        name = f"{s.window}_{s.horizon}_{s.trail}"
        np.savez(TMP / f"{name}.npz", **{k: v["f"] for k, v in pred.items()})
        trend = m.f.close - m.f.close.ewm(span=65).mean()
        base = np.stack([np.sign(trend), -np.sign(trend)], axis=1) * 10
        for alg, score in [("ridge", pred["ridge"]["f"]), ("trees", pred["trees"]["f"]), ("trend", base)]:
            for threshold in [0, 0.22, 0.45] if alg != "trend" else [0]:
                o = m.orders(score, threshold)
                ledger, pnl = execute("futures", o, "2015-01-01", "2024-12-31")
                stats = performance(pnl)
                rows.append(
                    dict(
                        spec=name,
                        alg=alg,
                        hurdle=threshold,
                        trades=len(ledger.trades),
                        **stats,
                    )
                )
                print(
                    name,
                    alg,
                    threshold,
                    len(ledger.trades),
                    *(round(rows[-1][k], 3) for k in ("sharpe", "cagr", "dd")),
                    flush=True,
                )
                pd.DataFrame(rows).to_csv(OUT / "development.csv", index=False)


if __name__ == "__main__":
    main()
