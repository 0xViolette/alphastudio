import json
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from analytics.backtest import Bar, Fill
from analytics.costs import CostConfig
from analytics.ledger import replay
from analytics.montecarlo_report import _cost_chips, build_payload, write_html
from analytics.metrics import analyze
from analytics.montecarlo import (
    MonteCarloConfig,
    _top5_share,
    bar_return_series,
    path_metrics,
    prepare_bar_blocks,
    run_montecarlo,
    session_bounds,
    simulate_bar_paths,
    simulate_stationary_daily,
)

from .fixtures import account_bars


def result_from_bars(bars, *, rf=0.0, mar=0.0):
    account = replay(bars, 10_000)
    performance = analyze(
        bars,
        account=account,
        initial=10_000,
        strategy="fixture",
        data="fixture.csv",
        cost_model="fixture costs",
        rf=rf,
        mar=mar,
    )
    return SimpleNamespace(bars=bars, account=account, performance=performance)


def fixture_result():
    return result_from_bars(account_bars())


def small_config(**overrides):
    values = dict(
        paths=200,
        block=1,
        seed=7,
        sensitivity=True,
        sensitivity_paths=50,
        daily_paths=100,
        trade_paths=100,
        trade_block=1,
        stationary_paths=20,
    )
    values.update(overrides)
    return MonteCarloConfig(**values)


class MonteCarloTests(unittest.TestCase):
    def test_cost_chips_include_per_contract_fees(self):
        config = CostConfig(
            "simple",
            {"fee_per_order": 0.0, "fee_per_contract": 40.0},
            100.0,
            3_000_000.0,
        )
        self.assertEqual(
            _cost_chips(config, "JPY"),
            [
                {"label": "Fee", "value": "0 JPY/order"},
                {"label": "Contract fee", "value": "40 JPY/contract"},
            ],
        )

    def test_path_metrics_reproduce_report_definitions(self):
        result = fixture_result()
        performance = result.performance
        metrics = performance.metrics
        equity = np.asarray(result.account.equity, dtype=np.float64)
        peaks = np.maximum.accumulate(equity)
        np.maximum(peaks, metrics["initial"], out=peaks)
        drawdown_pct = equity / peaks - 1.0
        drawdown_amount = equity - peaks
        worst = int(np.argmin(drawdown_pct))
        base = path_metrics(
            np.asarray(performance.day_equity, dtype=np.float64)[None, :],
            initial=float(metrics["initial"]),
            ppy=float(metrics["ppy"]),
            years=float(metrics["years"]),
            max_dd_pct=np.asarray([drawdown_pct[worst]]),
            max_dd_amount=np.asarray([drawdown_amount[worst]]),
            min_equity=np.asarray([equity.min()]),
        )
        for key, metric in (
            ("cagr", "cagr"),
            ("vol", "ann_vol"),
            ("sharpe", "sharpe"),
            ("sortino", "sortino"),
            ("calmar", "calmar"),
            ("max_dd_pct", "maxdd_pct"),
            ("max_dd_amount", "maxdd"),
            ("total_return", "total"),
        ):
            self.assertAlmostEqual(float(base[key][0]), float(metrics[metric]), places=9)

    def test_blocks_preserve_whole_sessions(self):
        bars = account_bars()
        starts, ends, dates = session_bounds(bars)
        self.assertEqual(len(dates), 2)
        equity = np.arange(1, len(bars) + 1, dtype=np.float64)
        returns = bar_return_series(equity, 1.0)
        blocks, block_ends, sessions, n_blocks = prepare_bar_blocks(
            returns, starts, ends, 1
        )
        self.assertEqual(sessions, 1)
        np.testing.assert_allclose(blocks[0, : ends[0] - starts[0] + 1], returns[starts[0] : ends[0] + 1])
        self.assertEqual(block_ends[0, 0], ends[0] - starts[0])
        self.assertEqual(n_blocks, 2)

    def test_bar_simulation_is_seeded_and_reproducible(self):
        result = fixture_result()
        performance = result.performance
        bars = result.bars
        equity = np.asarray(result.account.equity, dtype=np.float64)
        starts, ends, _ = session_bounds(bars)
        returns = bar_return_series(equity, float(performance.metrics["initial"]))
        kwargs = dict(
            config=small_config(),
            initial=float(performance.metrics["initial"]),
            ppy=float(performance.metrics["ppy"]),
            years=float(performance.metrics["years"]),
        )
        first, daily_first, under_first = simulate_bar_paths(returns, starts, ends, **kwargs)
        second, daily_second, under_second = simulate_bar_paths(returns, starts, ends, **kwargs)
        np.testing.assert_allclose(first["terminal"], second["terminal"])
        np.testing.assert_allclose(daily_first, daily_second)
        np.testing.assert_allclose(under_first, under_second)
        self.assertTrue(np.isfinite(first["cagr"]).all())

    def test_stationary_bootstrap_is_finite(self):
        result = fixture_result()
        performance = result.performance
        samples = simulate_stationary_daily(
            performance.returns,
            mean_block=1,
            paths=50,
            seed=3,
            initial=float(performance.metrics["initial"]),
            ppy=float(performance.metrics["ppy"]),
            years=float(performance.metrics["years"]),
        )
        self.assertEqual(len(samples["terminal"]), 50)
        self.assertTrue(np.isfinite(samples["terminal"]).all())

    def test_full_analysis_and_html_report(self):
        analysis = run_montecarlo(fixture_result(), config=small_config())
        self.assertEqual(analysis.n_sessions, 2)
        self.assertEqual(analysis.n_trades, 3)
        for value in analysis.validation.values():
            self.assertAlmostEqual(value, 0.0, places=9)
        self.assertEqual(len(analysis.fan["equity"]["p50"]), 2)
        self.assertEqual(len(analysis.fan["samples"]), 16)
        self.assertTrue(all(len(series) == 2 for series in analysis.fan["samples"]))

        payload = build_payload(
            analysis,
            title="Fixture · Monte Carlo",
            subtitle="fixture",
            meta=[{"label": "Paths", "value": "200"}],
            timings=analysis.timings,
            cache_note="none",
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "montecarlo.html"
            write_html(path, payload)
            text = path.read_text()
            encoded = text.split(
                '<script id="mc-data" type="application/json">', 1
            )[1].split("</script>", 1)[0]
            decoded = json.loads(encoded)
        self.assertEqual(decoded["title"], "Fixture · Monte Carlo")
        self.assertIn("LightweightCharts", text)
        self.assertIn("chart-fan", text)
        self.assertIn("underwater", text)
        self.assertNotIn("https://unpkg.com", text)
        self.assertNotIn("data:image", text)
        self.assertEqual(len(decoded["probabilities"]), 14)
        self.assertEqual(len(decoded["ruin"]["thresholds"]), 3)
        self.assertEqual(len(decoded["tables"]["distribution"]["rows"]), 10)

    def test_metric_quantiles_are_ordered(self):
        analysis = run_montecarlo(fixture_result(), config=small_config())
        summary = analysis.summaries["cagr"]
        values = [summary[key] for key in ("p1", "p5", "p25", "p50", "p75", "p95", "p99")]
        self.assertTrue(all(math.isfinite(value) for value in values))
        self.assertEqual(values, sorted(values))

    def test_currency_drawdown_uses_worst_percentage_bar(self):
        daily = np.array([[100.0, 110.0, 55.0, 1100.0, 700.0]])
        metrics = path_metrics(daily, initial=100.0, ppy=252.0, years=1.0)
        self.assertAlmostEqual(metrics["max_dd_pct"][0], -0.5)
        self.assertAlmostEqual(metrics["max_dd_amount"][0], -55.0)

    def test_bar_simulation_matches_independent_reconstruction(self):
        result = fixture_result()
        initial = result.performance.metrics["initial"]
        starts, ends, _ = session_bounds(result.bars)
        equity = np.asarray(result.account.equity, dtype=np.float64)
        returns = bar_return_series(equity, initial)
        config = small_config(paths=1, block=1, sensitivity=False)
        samples, daily, underwater = simulate_bar_paths(
            returns,
            starts,
            ends,
            config=config,
            initial=initial,
            ppy=result.performance.metrics["ppy"],
            years=result.performance.metrics["years"],
            paths=1,
            seed=19,
        )
        rng = np.random.default_rng(19)
        n_blocks = math.ceil(len(starts) / config.block)
        block_starts = rng.integers(
            0, len(starts), size=(1, n_blocks), dtype=np.int64
        )
        selected = [
            (int(start) + j) % len(starts)
            for start in block_starts[0]
            for j in range(config.block)
        ][: len(starts)]
        stream = np.concatenate([
            returns[starts[session] : ends[session] + 1] for session in selected
        ])
        naive_equity = initial * np.cumprod(1.0 + stream)
        session_ends = np.cumsum([
            ends[session] - starts[session] + 1 for session in selected
        ]) - 1
        naive_daily = naive_equity[session_ends]
        peaks = np.maximum.accumulate(np.r_[initial, naive_equity])[1:]
        naive_underwater = naive_equity / peaks - 1.0
        worst = int(np.argmin(naive_underwater))
        np.testing.assert_allclose(daily[0], naive_daily, rtol=1e-6)
        np.testing.assert_allclose(
            underwater[0], naive_underwater[session_ends], rtol=1e-6
        )
        self.assertAlmostEqual(samples["max_dd_pct"][0], naive_underwater[worst])
        self.assertAlmostEqual(
            samples["max_dd_amount"][0], (naive_equity - peaks)[worst]
        )

    def test_trade_growth_matches_the_report_and_is_bootstrapped(self):
        result = fixture_result()
        analysis = run_montecarlo(result, config=small_config(sensitivity=False))
        trade = analysis.trade
        self.assertAlmostEqual(
            trade["actual_growth"], result.performance.metrics["trade_growth"] * 100.0
        )
        growth = [trade["growth"][key] for key in ("p5", "p50", "p95")]
        self.assertTrue(all(math.isfinite(value) for value in growth))
        self.assertEqual(growth, sorted(growth))
        payload = build_payload(
            analysis, title="t", subtitle="s", meta=[], timings={}, cache_note="none"
        )
        table = payload["tables"]["trades"]
        self.assertEqual(table["columns"][2], "Growth / trade")
        self.assertTrue(all(len(row) == len(table["columns"]) for row in table["rows"]))

    def test_top5_share_uses_only_winning_trades(self):
        trades = [
            SimpleNamespace(pnl=value)
            for value in (100.0, -20.0, -20.0, -20.0, -20.0)
        ]
        self.assertEqual(_top5_share(trades), 1.0)
        trades = [
            SimpleNamespace(pnl=value)
            for value in (10.0, 9.0, 8.0, 7.0, 6.0, 5.0, -100.0)
        ]
        self.assertAlmostEqual(_top5_share(trades), 40.0 / 45.0)

    def test_no_sensitivity_skips_every_crosscheck(self):
        analysis = run_montecarlo(
            fixture_result(), config=small_config(sensitivity=False)
        )
        self.assertEqual(analysis.bar_sensitivity, [])
        self.assertEqual(analysis.daily_sensitivity, [])

    def test_flat_paths_use_strict_profit_and_valid_counts(self):
        bars = [Bar(bar.dt, bar.close) for bar in account_bars()]
        analysis = run_montecarlo(
            result_from_bars(bars),
            config=small_config(paths=100, sensitivity=False),
        )
        probabilities = {row["label"]: row for row in analysis.probabilities}
        self.assertEqual(probabilities["Total return > 0"]["p"], 0.0)
        self.assertEqual(probabilities["Total return > 0"]["n"], 100)
        self.assertEqual(probabilities["Total return < 0"]["p"], 0.0)
        self.assertEqual(probabilities["Sharpe < 0"]["n"], 0)
        self.assertTrue(math.isnan(probabilities["Sharpe < 0"]["p"]))
        self.assertTrue(math.isnan(probabilities["Sharpe < 0"]["se"]))
        self.assertFalse(analysis.trade["available"])
        self.assertEqual(analysis.trade["paths"], 0)

        payload = build_payload(
            analysis,
            title="Flat fixture",
            subtitle="fixture",
            meta=[],
            timings=analysis.timings,
            cache_note="none",
        )
        profit_card = next(row for row in payload["cards"] if row["label"] == "P(profit)")
        self.assertEqual(profit_card["value"], "0.0%")
        sharpe = next(
            row for row in payload["probabilities"] if row["label"] == "Sharpe < 0"
        )
        self.assertIsNone(sharpe["p"])
        self.assertIsNone(sharpe["se"])
        with tempfile.TemporaryDirectory() as tmp:
            write_html(Path(tmp) / "flat.html", payload)

    def test_one_closed_trade_skips_only_trade_bootstrap(self):
        source = account_bars()
        bars = [
            Bar(source[0].dt, 105.0, (Fill(1, 100.0, 100.0, 0.0),)),
            Bar(source[1].dt, 110.0, (Fill(-1, 110.0, 100.0, 0.0),)),
            Bar(source[2].dt, 110.0),
            Bar(source[3].dt, 110.0),
        ]
        analysis = run_montecarlo(
            result_from_bars(bars), config=small_config(sensitivity=False)
        )
        self.assertEqual(analysis.n_trades, 1)
        self.assertFalse(analysis.trade["available"])
        self.assertTrue(math.isfinite(analysis.trade["actual_total_return"]))
        payload = build_payload(
            analysis,
            title="One trade",
            subtitle="fixture",
            meta=[],
            timings=analysis.timings,
            cache_note="none",
        )
        self.assertFalse(payload["trade"]["available"])
        self.assertIn(
            "needs at least two closed trades",
            payload["tables"]["trades"]["rows"][-1][0],
        )

    def test_cost_and_rate_metadata_use_run_inputs(self):
        result = result_from_bars(account_bars(), rf=0.06, mar=0.02)
        analysis = run_montecarlo(
            result, config=small_config(rf=0.06, mar=0.02, sensitivity=False)
        )
        payload = build_payload(
            analysis,
            title="Metadata fixture",
            subtitle="fixture",
            meta=[],
            timings=analysis.timings,
            cache_note="none",
        )
        self.assertIn("Cost drag", {row["title"] for row in payload["insights"]})
        overview = {row["label"]: row["note"] for row in payload["overview"]}
        self.assertEqual(overview["Sharpe"], "risk-free rate 6.00%")
        self.assertEqual(overview["Sortino"], "minimum acceptable return 2.00%")
        self.assertIn("not validated forecast ratings", payload["caveats"][-1])

    def test_validation_detects_stale_reported_drawdown(self):
        result = fixture_result()
        result.performance.metrics["maxdd"] += 123.0
        analysis = run_montecarlo(
            result, config=small_config(sensitivity=False)
        )
        self.assertAlmostEqual(analysis.validation["max_dd_amount"], -123.0)


if __name__ == "__main__":
    unittest.main()
