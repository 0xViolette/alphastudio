import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from analytics import settings, wizard
from analytics.cli import main
from analytics.ledger import replay
from analytics.metrics import analyze
from analytics.scenarios import ScenarioResult, make_scenario
from analytics.settings import Backtest, MonteCarlo, cost_config, cost_meta, prepare, read

from .fixtures import account_bars, backtest_of

DEFAULT = object()


def terminal(is_one: bool):
    return patch("analytics.cli.interactive", return_value=is_one)


class CliTests(unittest.TestCase):
    def given(self, *argv, command="backtest"):
        """The settings [argv] runs [command] with."""
        with patch.object(settings, command, side_effect=ValueError("stop")) as ran, terminal(False), \
                redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(list(argv))
        return ran.call_args.args

    def refused(self, *argv):
        """What [argv] says when it is refused, and the exit code."""
        with terminal(False), redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit) as stopped:
            main(list(argv))
        return stopped.exception.code, said.getvalue()

    def test_options_are_the_settings(self):
        self.assertEqual(
            self.given("report", "synthetic", "--strategy", "chandelier", "--ohlc", "extrema",
                       "--roll-sessions-before", "0", "--from", "2024-01-02", "--fee-per-order=25"),
            (Backtest(kind="synthetic", strategy="chandelier", ohlc="extrema", roll_sessions_before=0,
                      from_date=date(2024, 1, 2), knobs={"fee_per_order": 25.0}),))
        self.assertEqual(self.given("report", "--strategy", "chandelier", "--opt-slip-pct", "0", "spot-1m"),
                         (Backtest(kind="spot-1m", strategy="chandelier", knobs={"opt_slip_pct": 0.0}),))

    def test_montecarlo_takes_both_settings(self):
        backtest, analysis = self.given("montecarlo", "futures", "--symbol", "ethusdt", "--strategy", "baseline",
                                        "--paths", "120", "--seed", "7", "--no-sensitivity", command="montecarlo")
        self.assertEqual(backtest, Backtest(kind="futures", symbol="ethusdt", strategy="baseline"))
        self.assertEqual(analysis, MonteCarlo(paths=120, seed=7, no_sensitivity=True))

    def test_what_cannot_run_is_refused(self):
        self.assertEqual(self.refused("report", "futures"), (1, "analytics: give a scenario and a --strategy\n"))
        self.assertEqual(self.refused("montecarlo", "--strategy", "chandelier")[0], 1)
        self.assertEqual(self.refused("report", "futures", "--strategy", "chandelier", "--chart"),
                         (1, "analytics: --chart requires --output or --write\n"))
        code, said = self.refused("report", "futures", "--strategy", "chandelier", "--slippage", "1")
        self.assertEqual(code, 2)
        self.assertIn("--slippage", said)
        self.assertEqual(self.refused("report", "futures", "--strategy", "nope")[0], 2)
        self.assertEqual(self.refused("report", "futures", "--strategy", "chandelier", "--from", "1/2/2024")[0], 2)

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
            backtest=backtest_of(bars),
            bars=bars,
            account=replay(bars, 10_000),
            performance=perf,
            trade_log=[],
        )
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "report.html"
            with (
                patch("analytics.settings.run_scenario", return_value=result) as run,
                patch("analytics.settings.make_scenario", wraps=make_scenario) as make,
                patch("sys.stdin.isatty", return_value=False),
                patch("sys.stdout.isatty", return_value=False),
                redirect_stdout(io.StringIO()),
                self.assertRaises(SystemExit) as stopped,
            ):
                main([
                    "report", "futures", "--symbol", "btcusdt",
                    "--strategy", "chandelier", "--costs", "none",
                    "--output", str(output),
                ])
            self.assertEqual(stopped.exception.code, 0)
            self.assertTrue(output.exists())
            self.assertEqual(run.call_args.kwargs["strategy"], "chandelier")
            self.assertEqual(make.call_args.kwargs["symbol"], "btcusdt")


    def test_benchmark_gives_the_strategy_what_a_backtest_would(self):
        with patch("analytics.cli.run_backtest") as ran, terminal(False), redirect_stdout(io.StringIO()), \
                self.assertRaises(SystemExit) as stopped:
            main(["benchmark", "synthetic", "--strategy", "chandelier"])
        self.assertEqual(stopped.exception.code, 0)
        self.assertEqual(ran.call_args.args[1][-2:], ["--instrument", "synthetic"])

    def test_the_wizard_asks_only_when_the_scenario_or_strategy_is_missing(self):
        whole = Backtest(kind="spot", strategy="chandelier")
        with terminal(True), patch.object(wizard, "backtest", return_value=whole) as asked, \
                patch.object(wizard, "file", return_value=None), \
                patch.object(settings, "backtest", side_effect=ValueError("stop")) as ran, \
                redirect_stderr(io.StringIO()):
            for argv in (["report", "spot", "--strategy", "chandelier"], ["report", "spot"]):
                with self.assertRaises(SystemExit):
                    main(argv)
        self.assertEqual([call.args for call in asked.call_args_list], [(Backtest(kind="spot"),)])
        self.assertEqual([call.args for call in ran.call_args_list], [(whole,)] * 2)

    def test_a_bare_invocation_asks_what_to_run(self):
        for chosen in ("report", "montecarlo"):
            with self.subTest(chosen), terminal(True), patch.object(wizard, "choose", return_value=chosen), \
                    patch.object(wizard, "backtest", side_effect=ValueError("asked")), \
                    redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit):
                main([])
            self.assertEqual(said.getvalue(), "analytics: asked\n")

    def test_a_bare_invocation_off_a_terminal_prints_help(self):
        with terminal(False), redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit) as stopped:
            main([])
        self.assertEqual(stopped.exception.code, 0)
        self.assertIn("montecarlo", output.getvalue())


class SettingsTests(unittest.TestCase):
    def test_a_saved_config_is_the_same_settings(self):
        saved = {"kind": "synthetic", "strategy": "chandelier", "ohlc": "close", "initial_balance": 5e6,
                 "opt_slip_ticks": 2, "from_date": "2024-01-02", "lot_size": None}
        self.assertEqual(read(Backtest, saved), Backtest(
            kind="synthetic", strategy="chandelier", ohlc="close", initial_balance=5e6, from_date=date(2024, 1, 2),
            knobs={"opt_slip_ticks": 2}))
        self.assertEqual(read(MonteCarlo, {"no_sensitivity": True, "paths": 500}),
                         MonteCarlo(no_sensitivity=True, paths=500))
        for to, name in ((Backtest, "output"), (Backtest, "knobs"), (MonteCarlo, "rf"), (MonteCarlo, "slip_ticks")):
            with self.subTest(name), self.assertRaisesRegex(ValueError, f"unknown setting '{name}'"):
                read(to, {name: 1})

    def test_a_number_that_is_not_one_is_refused(self):
        for to, name in ((Backtest, "lot_size"), (Backtest, "fee_per_order"), (Backtest, "trials"),
                         (MonteCarlo, "paths")):
            for wrong in ("abc", "65", True, [1]):
                with self.subTest(name, wrong=wrong), self.assertRaisesRegex(ValueError, f"{name} must be a number"):
                    read(to, {name: wrong})

    def test_each_market_has_its_costs_and_lot(self):
        for symbol, preset, lot_size in (("nifty", "futures", 65.0), ("btcusdt", "none", 1.0), ("ethusdt", "none", 1.0),
                                         ("es", "none", 50.0), ("nq", "none", 20.0), ("jpn225", "none", 1.0)):
            with self.subTest(symbol=symbol):
                _, config = prepare(Backtest(kind="futures", strategy="chandelier", symbol=symbol))
                self.assertEqual((config.preset, config.lot_size, config.initial_balance), (preset, lot_size, 3e6))

    def test_japan_futures_is_jpn225_only_and_selects_mini_defaults(self):
        names = lambda *scenario: [item["name"] for item in cost_meta(*scenario)["presets"]]  # noqa: E731
        self.assertIn("japan_futures", names("futures", "jpn225"))
        self.assertNotIn("japan_futures", names("futures", "nifty"))
        self.assertNotIn("japan_futures", names("spot"))
        chosen = Backtest(kind="futures", strategy="chandelier", costs="japan_futures")
        config = cost_config(chosen, cost_meta("futures", "jpn225"))
        self.assertEqual((config.preset, config.lot_size), ("japan_futures", 100.0))
        self.assertEqual(config.values["japan_fee_per_contract"], 40.0)
        self.assertIn("IBKR Japan fixed", config.label())
        with self.assertRaisesRegex(ValueError, "not available"):
            prepare(chosen)

    def test_costs_out_of_range_are_refused(self):
        for wrong in ({"knobs": {"fee_per_order": -1}}, {"lot_size": 0}, {"initial_balance": float("nan")},
                      {"from_date": date(2024, 2, 1), "till_date": date(2024, 1, 1)}):
            with self.subTest(wrong), self.assertRaises(ValueError):
                prepare(Backtest(kind="futures", strategy="chandelier", **wrong))


class WizardTests(unittest.TestCase):
    def ask(self, given, *replies):
        """The wizard's settings with scripted answers (DEFAULT takes a prompt's own), and what it asked."""
        answers, labels = iter(replies), []

        def prompt(label, choices=None, default=None, validate=None):
            labels.append(label)
            reply = next(answers, DEFAULT)
            reply = (default if default is not None else choices[0]) if reply is DEFAULT else reply
            if validate is not None:
                self.assertIs(validate(reply), True)
            return Mock(unsafe_ask=lambda: reply)

        with patch.object(wizard.questionary, "select", prompt), patch.object(wizard.questionary, "text", prompt):
            return wizard.backtest(given), labels

    def test_the_defaults_run_the_default_backtest(self):
        chosen, labels = self.ask(Backtest())
        self.assertEqual((chosen.kind, chosen.symbol, chosen.strategy, chosen.costs),
                         ("futures", "nifty", "baseline", "futures"))
        self.assertEqual(prepare(chosen), prepare(Backtest(kind="futures", strategy="baseline")))
        self.assertEqual(labels[:4], ["Scenario", "Futures symbol", "Strategy", "Cost model"])

    def test_it_asks_only_what_the_scenario_needs_and_was_not_given(self):
        for kind in ("spot", "synthetic", "spot-1m"):
            _, labels = self.ask(Backtest(kind=kind))
            self.assertNotIn("Futures symbol", labels)
            self.assertEqual("OHLC" in labels, kind != "spot-1m")
        chosen, labels = self.ask(Backtest(kind="spot-1m", costs="simple", knobs={"slip_ticks": 2.0}, lot_size=10),
                                  "mean_revert", "15", DEFAULT, "2024-01-02")
        self.assertEqual(labels[:3], ["Strategy", "Flat fee per order", "Fee per contract"])
        self.assertEqual(chosen, Backtest(
            kind="spot-1m", strategy="mean_revert", costs="simple", lot_size=10, from_date=date(2024, 1, 2),
            knobs={"slip_ticks": 2.0, "fee_per_order": 15.0, "fee_per_contract": 0.0}))

    def test_a_wrong_answer_is_asked_again(self):
        said = []

        def prompt(label, default, validate):
            said.extend(validate(text) for text in ("x", "50", "1.5", "200"))
            return Mock(unsafe_ask=lambda: "200")

        with patch.object(wizard.questionary, "text", prompt):
            self.assertEqual(wizard.number("Paths", 1000, 100, int), 200)
        self.assertEqual(said, ["Enter a whole number, at least 100"] * 3 + [True])


if __name__ == "__main__":
    unittest.main()
