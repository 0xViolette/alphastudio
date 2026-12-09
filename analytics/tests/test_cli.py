import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from analytics.cli import build_parser, main
from analytics.metrics import analyze
from analytics.scenarios import ScenarioResult, make_scenario
from analytics.ledger import replay

from .fixtures import account_bars, engine_result


class CliTests(unittest.TestCase):
    def test_report_subcommands_and_variants(self):
        parser = build_parser()
        args = parser.parse_args(["report", "spot", "--ohlc", "close-only"])
        self.assertEqual((args.command, args.kind, args.ohlc), ("report", "spot", "close-only"))
        args = parser.parse_args(["report", "synthetic", "--ohlc", "extrema", "--roll-sessions-before", "1"])
        self.assertEqual((args.ohlc, args.roll_sessions_before), ("extrema", 1))
        args = parser.parse_args(["report", "futures", "--symbol", "btcusdt"])
        self.assertEqual(args.symbol, "btcusdt")
        args = parser.parse_args(["report", "extra"])
        self.assertEqual(args.kind, "extra")
        args = parser.parse_args(["montecarlo", "futures", "--symbol", "ethusdt"])
        self.assertEqual(args.symbol, "ethusdt")

    def test_montecarlo_subcommand_and_defaults(self):
        parser = build_parser()
        args = parser.parse_args([
            "montecarlo", "synthetic", "--ohlc", "extrema",
            "--paths", "120", "--block", "5", "--seed", "7", "--no-cache",
        ])
        self.assertEqual((args.command, args.kind), ("montecarlo", "synthetic"))
        self.assertEqual((args.paths, args.block, args.seed), (120, 5, 7))
        self.assertTrue(args.no_cache)
        self.assertFalse(args.no_sensitivity)

    def test_noninteractive_montecarlo_requires_strategy(self):
        with patch("sys.stdin.isatty", return_value=False), patch("sys.stdout.isatty", return_value=False):
            with self.assertRaises(SystemExit) as raised:
                main(["montecarlo", "futures"])
        self.assertEqual(raised.exception.code, 1)

    def test_noninteractive_report_requires_strategy(self):
        with patch("sys.stdin.isatty", return_value=False), patch("sys.stdout.isatty", return_value=False):
            with self.assertRaises(SystemExit) as raised:
                main(["report", "futures"])
        self.assertEqual(raised.exception.code, 1)

    def test_chart_requires_html_output(self):
        with patch("sys.stdin.isatty", return_value=False), patch("sys.stdout.isatty", return_value=False):
            with self.assertRaises(SystemExit) as raised:
                main(["report", "futures", "--strategy", "chandelier", "--chart"])
        self.assertEqual(raised.exception.code, 1)

    def test_report_command_runs_scenario_and_writes_html(self):
        bars = account_bars()
        perf = analyze(
            bars,
            initial=10_000,
            strategy="fixture",
            data="fixture.csv",
            cost_model="fixture costs",
        )
        result = ScenarioResult(
            scenario=make_scenario("futures"),
            strategy="chandelier",
            backtest=engine_result(bars),
            bars=bars,
            account=replay(bars, 10_000),
            performance=perf,
            trade_log=[],
        )
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "report.html"
            with (
                patch("analytics.cli.run_scenario", return_value=result) as run,
                patch("analytics.cli.make_scenario", wraps=make_scenario) as make,
                patch("sys.stdin.isatty", return_value=False),
                patch("sys.stdout.isatty", return_value=False),
            ):
                main([
                    "report", "futures", "--symbol", "btcusdt",
                    "--strategy", "chandelier", "--costs", "none",
                    "--output", str(output),
                ])
            self.assertTrue(output.exists())
            self.assertEqual(run.call_args.kwargs["strategy"], "chandelier")
            self.assertEqual(make.call_args.kwargs["symbol"], "btcusdt")


    def test_wizard_leaves_advanced_settings_at_their_defaults(self):
        from analytics.cli import _wizard
        from analytics.costs import schema

        args = build_parser().parse_args(["report", "futures"])
        answers = ["", "1"] + [""] * 8
        with patch("builtins.input", side_effect=answers):
            _wizard(args, schema())
        self.assertEqual(args.symbol, "nifty")
        self.assertEqual(args.strategy, "baseline")
        self.assertEqual(args.costs, "futures")
        self.assertEqual((args.rf, args.mar, args.trials), (None, None, None))
        self.assertIsNone(args.lot_size)
        self.assertIsNone(args.initial_balance)
        self.assertIsNone(args.output)
        self.assertIsNone(args.trade_log)

    def test_symbol_prompt_is_only_shown_for_futures(self):
        from analytics.cli import _wizard
        from analytics.costs import schema, synthetic_schema

        for kind in ("futures", "spot", "synthetic", "extra"):
            with self.subTest(kind=kind):
                args = build_parser().parse_args(["report", kind])
                meta = synthetic_schema() if kind == "synthetic" else schema()
                with (
                    patch(
                        "analytics.cli._choose",
                        side_effect=lambda label, choices, default=None: (
                            default if default is not None else choices[0]
                        ),
                    ) as choose,
                    patch("builtins.input", return_value=""),
                ):
                    _wizard(args, meta)
                labels = [call.args[0] for call in choose.call_args_list]
                self.assertEqual("Futures symbol" in labels, kind == "futures")

    def test_non_nifty_cost_and_lot_defaults_leave_nifty_unchanged(self):
        from analytics.cli import _cost_config
        from analytics.costs import schema

        for symbol, lot_size in (("btcusdt", 1.0), ("ethusdt", 1.0), ("es", 50.0), ("nq", 20.0), ("jpn225", 1.0)):
            with self.subTest(symbol=symbol):
                args = build_parser().parse_args([
                    "report", "futures", "--symbol", symbol,
                ])
                config = _cost_config(args, schema(), symbol=symbol)
                self.assertEqual(config.preset, "none")
                self.assertEqual(config.lot_size, lot_size)
                self.assertEqual(config.initial_balance, 3_000_000.0)

        args = build_parser().parse_args(["report", "futures"])
        config = _cost_config(args, schema(), symbol="nifty")
        self.assertEqual(config.preset, "futures")
        self.assertEqual(config.lot_size, 65.0)

    def test_japan_futures_is_jpn225_only_and_selects_mini_defaults(self):
        from analytics.cli import _cost_config, cost_meta
        from analytics.costs import schema

        self.assertIn("japan_futures", [item["name"] for item in cost_meta("futures", "jpn225")["presets"]])
        self.assertNotIn("japan_futures", [item["name"] for item in cost_meta("futures", "nifty")["presets"]])
        self.assertNotIn("japan_futures", [item["name"] for item in cost_meta("spot")["presets"]])

        args = build_parser().parse_args([
            "report", "futures", "--symbol", "jpn225", "--costs", "japan_futures",
        ])
        config = _cost_config(args, schema(), symbol="jpn225")
        self.assertEqual(config.preset, "japan_futures")
        self.assertEqual(config.lot_size, 100.0)
        self.assertEqual(config.values["japan_fee_per_contract"], 40.0)
        self.assertIn("IBKR Japan fixed", config.label())

        args = build_parser().parse_args([
            "report", "futures", "--symbol", "nifty", "--costs", "japan_futures",
        ])
        with self.assertRaisesRegex(ValueError, "not available"):
            _cost_config(args, schema(), symbol="nifty")

    def test_bare_invocation_asks_for_mode_and_enters_report_wizard(self):
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout.isatty", return_value=True),
            patch("builtins.input", return_value="1"),
            patch("analytics.cli._run_report") as run,
        ):
            main([])
        args = run.call_args.args[0]
        self.assertEqual(args.command, "report")
        self.assertIsNone(args.kind)

    def test_bare_invocation_can_enter_montecarlo_wizard(self):
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout.isatty", return_value=True),
            patch("builtins.input", return_value="2"),
            patch("analytics.cli._run_montecarlo") as run,
        ):
            main([])
        args = run.call_args.args[0]
        self.assertEqual(args.command, "montecarlo")
        self.assertIsNone(args.kind)

    def test_bare_noninteractive_invocation_prints_help(self):
        import io
        from contextlib import redirect_stdout

        output = io.StringIO()
        with (
            patch("sys.stdin.isatty", return_value=False),
            patch("sys.stdout.isatty", return_value=False),
            redirect_stdout(output),
        ):
            main([])
        self.assertIn("usage: analytics", output.getvalue())


if __name__ == "__main__":
    unittest.main()
