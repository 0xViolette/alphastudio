"""Small accounts with known answers, no market data or OCaml installation required."""

import unittest
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pandas as pd

from research.steady.candidate import RULES
from research.steady.portfolio import Data, Rules, selection, simulate
from research.steady.study import intervals


def example():
    days = np.arange("2022-01-01", "2023-02-03", dtype="datetime64[D]")
    a = np.ones((len(days), 3))
    p = SimpleNamespace(
        days=days,
        value=a,
        keys=np.array(["A", "B", "C"]),
        price=a * 100,
        adjust=a,
        can_trade=a.astype(bool),
        to_trade=a * 0,
        after=a * 0,
    )
    f = SimpleNamespace(
        panel=p,
        rank=a,
        returns=a * [0.002, 0.001, 0.003],
        beta=a * [0.8, 1.0, 1.2],
        volatility=a * 0.02,
        traded=a * 1e8,
        half_spread=a * 0,
        sector=np.zeros(3),
    )
    fund = np.ones((len(days), 2))
    return Data(f, fund * 100, fund * 0, np.zeros(len(days)))


def trend(days):
    return pd.DataFrame({"pnl": [100.0, -50.0], "peak": [1000.0, 0.0]}, index=pd.to_datetime(days))


class Portfolio(unittest.TestCase):
    def test_beta_clipping_and_rank_buffer(self):
        data = example()
        f = data.f
        f.returns[-3, 1] = 0.5
        f.returns[-2:, 1] = 0.99
        empty = np.zeros(3, bool)

        def pick(held, rules):
            names, share = selection(f, len(f.returns) - 3, held, rules)
            self.assertEqual(share, 0.75)
            return names.tolist()

        self.assertEqual(pick(empty, Rules(count=1)), [0])
        self.assertEqual(pick(empty, Rules(count=1, cap=np.inf)), [1])
        self.assertEqual(pick(np.array([False, True, False]), Rules(count=1)), [1])

    def test_buy_earns_only_after_vwap_and_no_first_day_fund_gain(self):
        data = example()
        p = data.f.panel
        p.to_trade[-2, 0] = 0.1
        p.after[-2, 0] = 0.05
        p.price[-2, 0] = 115.5
        data.fund_return[-2, 0] = 0.1
        data.funds[-2:, 0] = 110
        log = []
        x = simulate(data, trend(p.days[-2:]), 100000, Rules(count=1, fraction=0.4, cost=0), log)
        # 300 shares bought at 110 gain 5% and 100 gold units bought at 110 earn nothing.
        np.testing.assert_allclose(x.nav, [101750, 101700])
        np.testing.assert_allclose(x.base, [100100, 100050])
        np.testing.assert_allclose(x.traded, [44000, 0])
        self.assertTrue(all(t < d for t, d, *_ in log))
        self.assertEqual(x.prefunded.iloc[0], 56000)

    def test_locked_buy_and_costs(self):
        data = example()
        p = data.f.panel
        p.can_trade[-2, 0] = False
        x = simulate(data, trend(p.days[-2:]), 100000, Rules(count=1, fraction=0.4))
        self.assertEqual(x.traded.sum(), 10000)
        self.assertEqual(x.fees.sum(), 55)
        self.assertEqual(x.nav.iloc[-1], 99995)

    def test_missing_session_keeps_derivatives_pnl(self):
        data = example()
        p = data.f.panel
        p.days[-3] = np.datetime64("2023-01-30")
        x = simulate(data, trend(["2023-01-31", "2023-02-02"]), 100000, Rules(fraction=0))
        np.testing.assert_allclose(x.nav, [100100, 100100, 100050])
        np.testing.assert_allclose(x.nav, x.base)
        self.assertTrue(all(v == 0 for v in intervals(x, x.solo, block=3, trials=10).values()))

    def test_delay_and_split(self):
        data = example()
        p = data.f.panel
        p.adjust[:-1, 0] = 2
        p.price[-1, 0] = 50
        x = simulate(data, trend(p.days[-2:]), 100000, Rules(count=1, fraction=0.4, cost=0, delay=2))
        np.testing.assert_allclose(x.traded, [0, 40000])
        np.testing.assert_allclose(x.nav, x.base)

    def test_candidate_uses_the_signal_close_and_fixed_split(self):
        data = example()
        p = data.f.panel
        data.prior = np.zeros_like(p.price)
        data.prior[-3] = [0.2, 0.8, 0.9]
        data.prior[-2:] = [0.9, 0.1, 0.5]
        before = data.prior.copy()
        log = []
        x = simulate(data, trend(p.days[-2:]), 100000, replace(RULES, count=1, cost=0), log)
        self.assertEqual([row[2] for row in log], ["B", "GOLDBEES"])
        np.testing.assert_allclose(x.stocks, 17500)
        np.testing.assert_allclose(x.held, 35000)
        np.testing.assert_equal(data.prior, before)

    def test_residual_cash_is_not_double_counted(self):
        data = example()
        data.cash[:] = 0.01
        x = simulate(data, trend(data.f.panel.days[-2:]), 100000, Rules(count=1, fraction=0.4, cost=0, earn_cash=True))
        self.assertAlmostEqual(x.base.iloc[-1] - x.nav.iloc[-1], 400)
