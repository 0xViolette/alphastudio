"""The NIFTY pipeline must find an edge that is there, and must not see the future."""

import unittest
from unittest import mock

import numpy as np

from research.partner_models import bar, nifty


class Nifty(unittest.TestCase):
    def test_a_planted_edge_is_found(self):
        """One input that is a tenth signal, nine tenths noise, must come out of the walk-forward with a clear profit."""
        y = np.nan_to_num(nifty.target(1))
        noise = np.random.default_rng(0).normal(size=len(y))
        planted = dict(nifty.market()) | {"n1": 0.3 * y + noise}
        with mock.patch.object(nifty, "market", lambda: planted):
            s = nifty.forecast(nifty.PRICE, 1, "ridge")
        with mock.patch.object(nifty, "signal", lambda name: s):
            _, gross = nifty.series("5 1 session")
        self.assertGreater(bar.sharpe(gross[bar.window(bar.CHOOSE)]), 1.5)

    def test_noise_earns_nothing(self):
        found = []
        for seed in range(12):
            s = np.random.default_rng(seed).normal(size=len(bar.days()))
            with mock.patch.object(nifty, "signal", lambda name, s=s: s):
                found.append(bar.sharpe(nifty.series("1 main")[1][bar.window(bar.CHOOSE)]))
        self.assertLess(abs(np.mean(found)), 0.25)

    def test_always_long_earns_what_the_index_earns(self):
        with mock.patch.object(nifty, "signal", lambda name: np.full(len(bar.days()), 9.0)):
            _, gross = nifty.series("1 main")
        w = bar.window(bar.CHOOSE)
        cash = np.nan_to_num(nifty.benchmarks.factors(bar.days())["cash"])
        self.assertGreater(np.corrcoef(gross[w], (nifty.market()["nifty"] - cash)[w])[0, 1], 0.8)

    def test_options_look_right(self):
        o, w = nifty.options(), bar.window(bar.EXPLORE if hasattr(bar, "EXPLORE") else nifty.EXPLORE)
        self.assertTrue(0.08 < np.nanmedian(o["implied"][w]) < 0.25)
        self.assertTrue(0.0 < np.nanmedian(o["basis"][w]) < 0.12)
        self.assertGreater(np.corrcoef(o["implied"][w], nifty.vix()[w])[0, 1], 0.8)


if __name__ == "__main__":
    unittest.main()
