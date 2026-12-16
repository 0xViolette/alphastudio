"""Compare development windows on alternative execution instruments."""

import numpy as np
import pandas as pd
from develop import execute, performance
from engine import OUT, TMP
from model import Market, Spec, fit


def trend_score(m):
    trend = m.f.close - m.f.close.ewm(span=65).mean()
    return np.stack([np.sign(trend), -np.sign(trend)], axis=1) * 10


def check():
    futures = Market("futures")
    syn = Market("extrema")
    rows = []
    _, ch = execute("extrema", None, "2021-10-25", "2024-12-31")
    print("chandelier", performance(ch), flush=True)
    original = [Spec(6, 26, 0), Spec(-1, 26, 0), Spec(0, 26, 0), Spec(13, 52, 12), Spec(3, 52, 12), Spec(0, 52, 12)]
    short = [Spec(w, 13, -6) for w in (6, 1, 13)]
    for s in original + short:
        name = f"{s.window}_{s.horizon}_{s.trail}"
        ms = {"extrema": syn.candidates(s)}
        futures.candidates(s)
        if s in short:
            ms["futures"] = futures
        scores = fit(futures, ms, 2015 if s in short else 2021, 2024)
        for kind, m in ms.items():
            np.savez(TMP / f"{kind}-{name}.npz", **{k: v[kind] for k, v in scores.items()})
            for alg, score in [
                ("ridge", scores["ridge"][kind]),
                ("trees", scores["trees"][kind]),
                ("trend", trend_score(m)),
            ]:
                for threshold in [0, 0.22, 0.45] if alg != "trend" else [0]:
                    o = m.orders(score, threshold)
                    ledger, pnl = execute(kind, o, "2015-01-01" if kind == "futures" else "2021-10-25", "2024-12-31")
                    stats = performance(pnl)
                    rows.append(
                        dict(
                            kind=kind,
                            spec=name,
                            alg=alg,
                            hurdle=threshold,
                            trades=len(ledger.trades),
                            corr=pnl.corr(ch) if kind != "futures" else np.nan,
                            **stats,
                        )
                    )
                    print(
                        kind,
                        name,
                        alg,
                        threshold,
                        len(ledger.trades),
                        *(round(rows[-1][k], 3) for k in ("sharpe", "corr", "cagr", "dd")),
                        flush=True,
                    )
                    pd.DataFrame(rows).to_csv(OUT / "crosscheck.csv", index=False)


if __name__ == "__main__":
    check()
