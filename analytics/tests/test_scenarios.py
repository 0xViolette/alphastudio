import unittest
from datetime import datetime

import numpy as np

from analytics.backtest import Bar, Fill
from analytics.scenarios import ROLL_GAP, _benchmark, _engine_args, make_scenario, trade_log
from analytics.costs import CostConfig


class ScenarioTests(unittest.TestCase):
    def test_all_workflow_variants_map_to_the_expected_emitters(self):
        self.assertEqual(make_scenario("futures").emitter.name, "ohlc_csv_emitter.py")
        self.assertEqual(make_scenario("spot", ohlc="full").emitter.name, "spot_full_ohlc_emitter.py")
        self.assertEqual(make_scenario("spot", ohlc="close-only").emitter.name, "spot_close_only_emitter.py")
        extra = make_scenario("extra")
        self.assertEqual(extra.emitter.name, "spot_nifty_1m_emitter.py")
        self.assertEqual(extra.data_path.name, "nifty50_1min.csv")
        self.assertEqual(extra.data_label, "NIFTY spot 1-minute OHLC")
        synthetic = make_scenario("synthetic", ohlc="extrema", roll_sessions_before=1)
        self.assertEqual(synthetic.emitter.name, "synthetic_events_emitter.py")
        self.assertEqual(
            synthetic.emitter_args, ("--ohlc", "extrema", "--roll-sessions-before", "1")
        )
        self.assertEqual(
            [path.name for path in synthetic.data_paths],
            ["nifty_atm_month1.csv", "nifty_atm_month2.csv"],
        )

    def test_futures_symbols_select_data_timezone_and_currency(self):
        expected = {
            "nifty": ("new_data.csv", "futures", "IST", "INR"),
            "btcusdt": ("BTCUSDT_30m_futures.csv", "futures-btcusdt", "UTC", "USDT"),
            "ethusdt": ("ETHUSDT_30m_futures.csv", "futures-ethusdt", "UTC", "USDT"),
            "es": ("es.csv", "futures-es", "UTC", "USD"),
            "nq": ("nq.csv", "futures-nq", "UTC", "USD"),
            "jpn225": ("jpn225_2001_2026_30min.csv", "futures-jpn225", "JST", "JPY"),
        }
        for symbol, (filename, slug, timezone, currency) in expected.items():
            with self.subTest(symbol=symbol):
                scenario = make_scenario("futures", symbol=symbol)
                self.assertEqual(scenario.data_path.name, filename)
                self.assertEqual(scenario.slug, slug)
                self.assertEqual(scenario.emitter_args[-1], timezone)
                self.assertEqual(scenario.currency, currency)
                self.assertEqual(scenario.emitter_args[1], str(scenario.data_path))
                self.assertEqual(
                    "--resample-30m" in scenario.emitter_args,
                    symbol in ("es", "nq"),
                )
                self.assertEqual("--skip-invalid" in scenario.emitter_args, symbol == "jpn225")

    def test_output_slugs_include_material_variants(self):
        self.assertEqual(make_scenario("futures").slug, "futures")
        self.assertEqual(make_scenario("spot", ohlc="full").slug, "spot-full")
        self.assertEqual(make_scenario("spot", ohlc="close-only").slug, "spot-close-only")
        self.assertEqual(make_scenario("extra").slug, "extra")
        self.assertEqual(make_scenario("synthetic").slug, "synthetic-close")
        self.assertEqual(make_scenario("synthetic", ohlc="extrema").slug, "synthetic-extrema")
        self.assertEqual(make_scenario("synthetic", ohlc="close-signal").slug, "synthetic-close-signal")
        self.assertEqual(
            make_scenario("synthetic", ohlc="extrema", roll_sessions_before=0).slug,
            "synthetic-extrema-roll-t0",
        )

    def test_invalid_variant_combinations_are_rejected(self):
        with self.assertRaises(ValueError):
            make_scenario("spot", ohlc="extrema")
        with self.assertRaises(ValueError):
            make_scenario("synthetic", ohlc="full")
        with self.assertRaises(ValueError):
            make_scenario("synthetic", roll_sessions_before=-1)
        with self.assertRaisesRegex(ValueError, "only available for futures"):
            make_scenario("spot", symbol="btcusdt")
        with self.assertRaisesRegex(ValueError, "only available for futures"):
            make_scenario("synthetic", symbol="ethusdt")
        with self.assertRaisesRegex(ValueError, "unknown futures symbol"):
            make_scenario("futures", symbol="unknown")

    def test_synthetic_engine_uses_option_costs_and_event_input(self):
        config = CostConfig("synthetic_futures", {"fee_per_order": 20.0}, 65.0, 3e6)
        args = _engine_args(make_scenario("synthetic"), config)
        self.assertEqual(args[args.index("--costs") + 1], "synthetic_futures")
        self.assertEqual(args[-2:], ["--instrument", "synthetic"])
        plain = _engine_args(make_scenario("futures"), CostConfig("futures", {}, 65.0, 3e6))
        self.assertNotIn("--instrument", plain)

    def test_synthetic_cost_menu_uses_the_engine_names(self):
        from analytics.costs import synthetic_schema

        menu = synthetic_schema()
        self.assertEqual([p["name"] for p in menu["presets"]], ["none", "synthetic_futures"])
        self.assertEqual(menu["default_preset"], "synthetic_futures")
        self.assertEqual(
            [k["key"] for k in menu["knobs"]],
            ["fee_per_order", "opt_slip_ticks", "opt_slip_pct"],
        )

    def test_benchmark_skips_the_roll_carry_jump(self):
        columns = {
            "close": np.array([100.0, 112.0, 112.0 * 1.1]),
            ROLL_GAP: np.array([np.nan, 10.0, np.nan]),
        }
        equity = _benchmark(columns, 1000.0)
        self.assertAlmostEqual(equity[1], 1020.0)
        self.assertAlmostEqual(equity[2], 1122.0)

    def test_trade_log_splits_reversals_and_keeps_tags(self):
        bars = [
            Bar(datetime(2024, 1, 1, 10), 100.0, (Fill(1, 100.0, 65.0, 20.0, "LE"),)),
            Bar(datetime(2024, 1, 1, 11), 100.0, (Fill(-1, 101.0, 130.0, 40.0, "SE"),)),
        ]
        entries = trade_log(bars)
        self.assertEqual(
            [(e["action"], e["qty"], e["fee"], e["tag"]) for e in entries],
            [("OPEN", 65.0, 20.0, "LE"), ("CLOSE", 65.0, 20.0, "SE"), ("OPEN", 65.0, 20.0, "SE")],
        )


if __name__ == "__main__":
    unittest.main()
