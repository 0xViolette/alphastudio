"""A snapshot of every figure `analyze` reports for one wavy, loss-making run.

The numbers are what the code produced when the snapshot was taken; a change
here means a statistic moved, so check it before updating the snapshot."""

import math
import unittest

from analytics.metrics import analyze

from .fixtures import rich_bars

inf = math.inf

EXPECTED = {'n_bars': 270,
 'n_days': 90,
 'n_trades': 44,
 'years': 0.243668720054757,
 'initial': 10000,
 'final': 9929.783738823407,
 'pnl': -70.21626117659252,
 'total': -0.007021626117659219,
 'final_realized': 9929.783738823407,
 'final_unrealized': -1.1368683772161603e-13,
 'cagr': -0.028503803136948447,
 'ann_ret': -0.028875579007994825,
 'ann_vol': 0.009129780533866117,
 'ppy': 369.35393258426967,
 'best_day_r': 0.001098153524738521,
 'worst_day_r': -0.0009418508777245815,
 'pos_days': 28,
 'rf': 0.02,
 'mar': 0.01,
 'sharpe': -5.353423209538845,
 'sortino': -5.189846780601026,
 'calmar': -3.41839098245245,
 'omega': 0.5548302469019042,
 'ulcer': 0.5085324582730468,
 'upi': -5.6782174939344054,
 'recovery': -0.842086345019872,
 'profit_factor': 0.4659144227776694,
 'trade_growth': -0.0001601042243231099,
 'maxdd': -83.49351895313885,
 'maxdd_pct': -0.00833836833857402,
 'maxdd_len_days': 79,
 'cur_dd': -0.008327887303885655,
 'cur_days': 88,
 'avg_dd': -42.74675947656942,
 'avg_dd_pct': -0.42691841692870103,
 'n_ep': 2,
 'longest_days': 88,
 'longest_fills': 265,
 'underwater_pct': 0.9887640449438202,
 'underwater_days': 88,
 'span_days': 89,
 'total_fees': 111.0,
 'gross_win': 61.25379562923404,
 'exposure': 0.6925925925925925,
 'var95': -0.0008119876867416165,
 'var99': -0.0008990382686800225,
 'cvar95': -0.0008728265499643451,
 'cvar99': -0.0009418508777245815,
 'skew': 0.21153858706611242,
 'kurt': 2.6180018649401764,
 'tail': 0.8793526033661825,
 'pos_months': 0,
 'best_m': -0.00013138918805599697,
 'worst_m': -0.004256353693682047,
 'psr': 0.005923126971631387,
 'mintrl': inf,
 'trials': 5,
 'emax': 2.536846757719284,
 'dsr': 0.0001039225208525063,
 'trades': {'n': 44,
            'wins': 17,
            'losses': 27,
            'win_rate': 0.38636363636363635,
            'avg_win': 3.603164448778473,
            'avg_loss': -4.869261363178758,
            'payoff': 0.7399817302939455,
            'expectancy': -1.5958241176498276,
            'max_win': 10.659670427873124,
            'max_loss': -13.770437346193557,
            'max_win_streak': 3,
            'max_loss_streak': 4,
            'avg_hold_days': 1.5823863636363635,
            'avg_hold_bars': 5.5227272727272725},
 'bench': {'total': 0.18488967485530772,
           'final': 11848.896748553077,
           'cagr': 1.0061767653257196,
           'maxdd': -0.007376006556707208,
           'sharpe': 5.9876766860539155,
           'ir': -6.6588619543367,
           'te': 0.10995735595010143,
           'beta': 0.039013076647411965,
           'corr': 0.4876549651677739,
           'alpha': -0.07553381021089503,
           'up_cap': 0.014984172777868966,
           'down_cap': 0.07501999923727845}}


def assert_close(case, actual, expected, name):
    if isinstance(expected, dict):
        case.assertEqual(set(actual), set(expected), name)
        for key, value in expected.items():
            assert_close(case, actual[key], value, f"{name}.{key}")
    elif isinstance(expected, float) and math.isnan(expected):
        case.assertTrue(math.isnan(actual), name)
    else:
        case.assertTrue(math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-12), f"{name}: {actual} != {expected}")


class AnalyzeSnapshotTests(unittest.TestCase):
    def test_every_reported_figure_is_unchanged(self):
        bars = rich_bars()
        benchmark = [10_000 * bar.close / bars[0].close for bar in bars]
        metrics = analyze(
            bars,
            initial=10_000,
            strategy="s",
            data="d",
            cost_model="c",
            rf=0.02,
            mar=0.01,
            trials=5,
            benchmark_equity=benchmark,
        ).metrics
        assert_close(self, {k: metrics[k] for k in EXPECTED}, EXPECTED, "metrics")

    def test_drawdown_episodes_and_dates(self):
        metrics = analyze(rich_bars(), initial=10_000, strategy="s", data="d", cost_model="c").metrics
        self.assertEqual(metrics["maxdd_rec"], 'not yet (open)')
        self.assertEqual(str(metrics["maxdd_peak"]), '2024-01-02 11:00:00')
        self.assertEqual(str(metrics["maxdd_trough"]), '2024-03-22 10:00:00')
        self.assertEqual(len(metrics["top5"]), len(metrics["peak_at_episode"]))
        self.assertEqual(len(metrics["top5"]), min(5, metrics["n_ep"]))
        self.assertEqual(str(metrics["best_day"]), '2024-02-11')
        self.assertEqual(str(metrics["worst_day"]), '2024-01-18')
        self.assertEqual(str(metrics["max_win_date"]), '2024-02-27 12:00:00')
        self.assertEqual(str(metrics["max_loss_date"]), '2024-03-16 10:00:00')


if __name__ == "__main__":
    unittest.main()
