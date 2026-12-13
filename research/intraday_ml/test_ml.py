"""Synthetic execution and feature tests with no external data dependencies."""

from datetime import date
from unittest import TestCase
from unittest.mock import patch

import numpy as np
import polars as pl
from polars import col as c

from research.intraday_ml.incremental import reserve
from research.intraday_ml.panel import one
from research.intraday_ml.score import forecast
from research.intraday_ml.strategy import fills, select


class TestStrategy(TestCase):
    def setUp(self):
        self.a = pl.DataFrame(
            {
                "symbol": list("ABCDEF"),
                "date": [date(2022, 5, 2)] * 6,
                "eligible": [True] * 6,
                "rvol": [10, 9, 8, 7, 6, 5],
                "ridge": [5.0, 45.0, 45.0, 50.0, 45.0, 100.0],
                "trigger": [200.0] * 6,
                "atr": [10.0] * 6,
                "last": [200.0] * 6,
                "openvol": [1e5] * 6,
                "tree": [-40.0, 35.0, 15.0, 80.0, 30.0, 0.0],
            }
        )

    def test_filter_no_backfill(self):
        t = select(self.a, ("filter", "ridge", 25))
        self.assertEqual(t["symbol"].to_list(), list("BCDE"))
        self.assertEqual(t["units"].to_list(), [500] * 4)

    def test_unfilled_order_uses_slot(self):
        t = select(self.a, ("direct", "tree", 40))
        self.assertEqual(t["symbol"].to_list(), ["D", "A"])
        self.assertEqual(t["side"].to_list(), [1, -1])
        prior = self.a.filter(c("symbol") != "D").with_columns(enter=pl.lit(-1))
        self.assertEqual(len(reserve(t, prior)), 0)
        self.assertEqual(reserve(t, prior.head(4))["symbol"].to_list(), ["D"])

    def test_signed_pnl(self):
        a = select(self.a, ("direct", "tree", 40)).with_columns(
            t6=pl.lit(6),
            p6=pl.lit(200.0),
            v6=pl.lit(1e4),
            t360=pl.lit(360),
            p360=pl.lit(194.0),
            v360=pl.lit(1000.0),
            fallback=pl.lit(202.0),
        )
        t = fills(a, "direct", impact=20)
        np.testing.assert_allclose(t["gross"].to_numpy(), [-3000, 3000])
        np.testing.assert_allclose(t["extra"].to_numpy(), [194, 194])
        self.assertTrue((t["net"] < t["gross"]).all())

    def test_prediction(self):
        m = {
            "med": [0.0],
            "low": [-1.0],
            "high": [1.0],
            "mu": [0.0],
            "sd": [1.0],
            "offset": 0.25,
            "trees": [[[0, 0.0, 1, 2], [1.0], [-2.0]]],
        }
        np.testing.assert_allclose(forecast(np.array([[-1.0], [0.0], [np.nan], [0.1]]), m), [1.25, 1.25, 1.25, -1.75])

    def test_future_invariance(self):
        n = 30
        days = np.arange("2022-01-01", "2022-01-31", dtype="datetime64[D]")
        a = pl.DataFrame(
            {"ord": np.arange(n)}
            | {
                k: np.full(n, v)
                for k, v in {
                    "open": 200.0,
                    "low": 198.0,
                    "high": 203.0,
                    "close": 201.0,
                    "adj_factor": 1.0,
                    "atr": 5.0,
                    "adv": 2e8,
                    "span": 20.0,
                    "av": 1e6,
                    "volume": 1e6,
                    "vol": 0.025,
                    "ret": 0.01,
                }.items()
            }
        )
        tape = [np.full((n, 375), v) for v in [200.0, 203.0, 198.0, 201.0, 1000.0]]

        def build():
            with patch("research.intraday_ml.panel.tape.grid", return_value=tape):
                return one("A", days, a).tail(1)

        left = build()
        for x in tape:
            x[-1, 5:] *= 3
        a = a.with_columns(
            *[
                pl.when(c("ord") == n - 1).then(c(k) * 4).otherwise(c(k)).alias(k)
                for k in ["high", "low", "close", "atr", "volume", "adv", "ret", "vol", "av"]
            ]
        )
        right = build()
        self.assertFalse(left["p6"].equals(right["p6"]))
        cols = [s for s in left.columns if s.startswith("x_")] + ["atr", "rvol", "openvol", "last"]
        self.assertTrue(left.select(cols).equals(right.select(cols)))
