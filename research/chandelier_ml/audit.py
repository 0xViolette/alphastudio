"""Verify historical decisions do not change if later prices are hidden."""

from unittest.mock import patch

import numpy as np
import pandas as pd
from study import CANDIDATES, OUT, labels, market, settings, train


def check():
    rows = []
    markets = {k: market(k) for k in ["extrema", "futures"]}
    prefix = {}
    for k, whole in markets.items():
        stop = whole.ix.searchsorted(pd.Timestamp("2025-06-03 11:00"))
        with patch.object(pd, "read_pickle", return_value=whole.raw.iloc[:stop].copy()):
            part = market(k)
        np.testing.assert_allclose(part.features, whole.features[: 2 * stop], rtol=0, atol=1e-10)
        if k == "futures":
            np.testing.assert_allclose(labels(part)[:-26], labels(whole)[: 2 * stop - 26], atol=1e-10)
        prefix[k] = part
        rows.append({"market": k, "bars": stop, "cutoff": part.ix[-1]})
    # Refit on the truncated tape, with the same annual purge.
    short = train(prefix, 2025, 2025)
    full = train(markets, 2025, 2025)
    for k, part in prefix.items():
        for name in CANDIDATES:
            a = settings(k, part, short[k], name)
            b = settings(k, markets[k], full[k], name).iloc[: len(a)]
            np.testing.assert_allclose(a, b, rtol=0, atol=1e-10)
        print("prefix tests passed", k, len(part.ix), flush=True)
    pd.DataFrame(rows).to_csv(OUT / "causality.csv", index=False)


if __name__ == "__main__":
    check()
