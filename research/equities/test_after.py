"""Prices from a second source take the place of the study's, and nothing else changes."""

import unittest
from unittest import mock

import numpy as np

from research.equities import after, benchmarks, facts
from research.equities.facts import Facts
from research.equities.panel import Panel


class SecondSource(unittest.TestCase):
    def test_given_returns_replace_the_days_and_blanks_keep_them(self):
        shape, rng = (260, 3), np.random.default_rng(1)
        flat, yes = np.ones(shape), np.ones(shape, bool)
        panel = Panel(np.datetime64("2021-01-01") + np.arange(260), np.array(["A", "B", "C"]), rng.normal(0, 0.01, shape),
                      rng.normal(0, 0.01, shape), flat * 1e8, flat * 100, flat, yes, yes, np.zeros(3, int),
                      np.full(3, 259), np.zeros(3, int))
        given = rng.normal(0, 0.01, shape)
        given[:, 2] = np.nan
        with mock.patch.object(benchmarks, "index", lambda name, days: np.zeros(len(days))):
            known = Facts(panel, flat, np.zeros(3, int), **facts.derived(panel))
            changed = after.with_returns(known, given)
        np.testing.assert_allclose(changed.returns[:, :2], given[:, :2], atol=1e-6)
        np.testing.assert_allclose(changed.returns[:, 2], known.returns[:, 2], atol=1e-6)
        np.testing.assert_array_equal(changed.panel.to_trade, panel.to_trade)


if __name__ == "__main__":
    unittest.main()
