"""Run directories, the views of a v4 event log, the wizard and run selection. Logs are written with the
run's own line writer, from the facts and commands a run logs."""

import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest import mock

from rich.console import Console

from live import codec, report, runs, wizard
from live.fixtures import RunsTestCase
from live.broker import Cancel
from live.engine import Config, Info
from live.facts import Executed, Halted, Rolled, RollFilled, Stepped
from live.protocol import BarRecord, Fill, Ledger, Roll
from market.bars import Bar
from market.basket import Side
from market.instrument import Pair

DEFAULT = object()  # a scripted wizard answer: whatever the prompt defaults to
T = 1796119200  # Tue 1 Dec 2026 15:30 IST
CONFIG = Config(capital=5_000_000.0)
PAIR = Pair("20261229", 25900)


def fill(id, side, lots, trigger, price, fees=10.0):
    return Fill(id, Side(side), price, trigger, lots, fees)


def record(t, fills=(), observed=None, lots=0.0):
    return BarRecord(Bar(t, 1, 2, 0.5, 1.5), tuple(fills), (), (), tuple((observed or {}).items()), None,
                     Ledger(lots, 0.0, 0.0, None, None))


def bar(t, kind="live", fills=(), observed=None, lots=0.0):
    return t, Stepped(kind, record(t, fills, observed or {"atr": 1.0}, lots))


def executed(t, *fills, units=0):
    return t, Executed(fills[0].id, fills, (PAIR,) * len(fills), PAIR if units else None, units)


def shadow(t, fills=()):
    return {"t": t, "shadow": codec.dump(record(t, fills))}


def values(run):
    return [line.value for line in run.lines()]


class Base(RunsTestCase):
    def make(self, venue="uat", strategy="chandelier", started="2026-12-01-091500", entries=(), build="abc",
             shadows=()):
        run = runs.Run(runs.RUNS / venue / strategy / started)
        runs.create(run, runs.Header(strategy, build, venue, "20261229", "20270126", CONFIG))
        with open(run.events_file, "a") as log:
            log.writelines(runs.logged_line(at, value) for at, value in entries)
        if shadows:
            run.cache.mkdir(parents=True)
            run.shadow_file.write_text("".join(json.dumps(s) + "\n" for s in shadows))
        return run


class RunsTest(Base):
    def test_status(self):
        le = fill("LE", "buy", 3.0, 100, 101)
        run = self.make(entries=[bar(T - 1800), executed(T - 60, le, units=195), bar(T, fills=[le]),
                                 (T, Halted("mismatch"))])
        self.assertEqual(run.status(), runs.Status(5_000_000.0, T, 3.0, "mismatch"))
        runs.reset(run)
        self.assertIsNone(run.status().halted)

    def test_lines_are_typed(self):
        run = self.make(entries=[(T, Cancel("e1")), (T, Halted("mismatch")), (T, Info("x"))])
        self.assertEqual([(line.at, line.value) for line in run.lines()],
                         [(T, Cancel("e1")), (T, Halted("mismatch")), (T, Info("x"))])
        self.assertEqual(run.header.config, CONFIG)

    def test_a_damaged_log_is_left_out_and_named_and_the_other_runs_are_found(self):
        good = self.make()
        for started, text in (("2026-12-02-091500", ""), ("2026-12-03-091500", '{"strategy": "chan')):
            bad = runs.RUNS / "uat" / "chandelier" / started
            bad.mkdir(parents=True)
            (bad / "events.ndjson").write_text(text)
        with self.assertLogs("run", "WARNING") as said:
            self.assertEqual(runs.find(), [good])
        self.assertEqual(len(said.output), 2)
        self.assertIn("2026-12-02-091500", said.output[0])

    def test_a_damaged_latest_run_is_never_passed_over_by_a_start(self):
        """Resuming an older run, or starting fresh, beside a run that may hold a position would trade twice."""
        self.make()
        bad = runs.RUNS / "uat" / "chandelier" / "2026-12-02-091500"
        bad.mkdir(parents=True)
        (bad / "events.ndjson").write_text("")
        with self.assertRaisesRegex(runs.Damaged, "2026-12-02-091500"):
            runs.latest("uat", "chandelier")

    def test_profit_after_a_rollover_counts_the_rolled_gain_once(self):
        """Long from 100, rolled out at 120 into the next month at 130, which then closes at 131."""
        out = (fill("LE", "buy", 1.0, 100, 100, 0.0), fill("SQ", "sell", 1.0, 120, 120, 0.0),
               fill("RE", "buy", 1.0, 130, 130, 0.0))
        rolled = BarRecord(Bar(T, 130, 131, 130, 131), out, (), (), (), 10.0, Ledger(1.0, 0.0, 20 * 65.0, 110.0, 110.0))
        self.assertEqual(report.equity([rolled], 65), [21 * 65.0])

    def test_steps_pair_each_bar_with_its_shadow(self):
        le = fill("LE", "buy", 3.0, 100, 101)
        run = self.make(entries=[bar(T - 1800, "backfill"), bar(T, fills=[le])], shadows=[shadow(T, [le])])
        first, second = runs.steps(values(run), run.shadow_records())
        self.assertEqual((first.kind, first.record.bar.timestamp, first.shadow), ("backfill", T - 1800, None))
        self.assertEqual(report.slip(second.record.fills[0]), 1)  # bought a point above its trigger
        self.assertEqual(second.shadow.fills[0].id, "LE")

    def test_the_shadow_takes_only_completed_rollovers(self):
        run = self.make(entries=[bar(T - 3600, "warmup"), (T - 1800, Rolled("20270126", 100.0, 220.0)),  # stopped in
                                 (T - 900, Rolled("20270126", 101.0, 222.0)), (T - 900, RollFilled((), (), None, 0)),
                                 bar(T)])
        process = mock.MagicMock()
        process.__enter__.return_value = process
        process.call.side_effect = lambda value: [record(value.timestamp)] if isinstance(value, Bar) else []
        with mock.patch.object(runs, "StrategyProcess", return_value=process):
            runs.shadow(run, values(run), ["unused"])
        told = [c.args[0] for c in process.call.call_args_list]
        self.assertEqual([value for value in told if isinstance(value, Roll)], [Roll(101.0, 222.0)])
        self.assertEqual(list(run.shadow_records()), [T])

    def test_older_logs_are_not_runs(self):
        run = self.make()
        old = runs.RUNS / "uat" / "chandelier" / "2026-11-30-091500"
        old.mkdir(parents=True)
        (old / "events.ndjson").write_text(json.dumps({"version": 3}) + "\n")
        self.assertEqual(runs.find(), [run])

    def test_latest(self):
        self.make(started="2026-12-01-091500")
        newer = self.make(started="2026-12-02-091500")
        self.make(venue="prod", strategy="baseline", started="2026-11-30-091500")
        self.assertEqual(runs.latest().path, newer.path)
        self.assertEqual(runs.latest("prod").strategy, "baseline")
        self.assertIsNone(runs.latest("uat", "baseline"))
        self.assertEqual(newer.name, "uat/chandelier/2026-12-02-091500")


class ViewsTest(Base):
    def test_report_compares_live_and_backtest(self):
        le, se = fill("LE", "buy", 3.0, 100, 101), fill("SE", "sell", 3.0, 99, 98)
        run = self.make(entries=[bar(T - 3600, "warmup"), executed(T - 1900, le, units=195),
                                 bar(T - 1800, fills=[le], lots=3.0), bar(T, fills=[se])],
                        shadows=[shadow(T - 1800, [le]), shadow(T)])
        out = io.StringIO()
        report.show(run, list(run.lines()), Console(file=out, width=200))
        text = out.getvalue()
        self.assertIn("bars: 1 warmup, 2 live", text)
        self.assertIn("decisions over 2 bars: fills agree on 1, differ on 1", text)
        self.assertIn("[('SE', 'sell', 99.0, 3.0)]", text)
        self.assertIn("+1.00", text)  # the buy filled a point above its trigger

    def test_a_reversal_filled_as_two_baskets_is_one_decision(self):
        close, open_ = fill("SE", "sell", 1.0, 99, 98), fill("SE", "sell", 1.0, 99, 98)
        run = self.make(entries=[bar(T, fills=[close, open_])],
                        shadows=[shadow(T, [fill("SE", "sell", 2.0, 99, 99)])])
        out = io.StringIO()
        report.show(run, list(run.lines()), Console(file=out, width=200))
        self.assertIn("decisions over 1 bars: fills agree on 1, differ on 0", out.getvalue())


class WizardTest(Base):
    def ask(self, *replies):
        """Run the wizard with scripted answers; DEFAULT takes the prompt's own default."""
        answers = iter(replies)

        def prompt(*args, default=None, **kwargs):
            reply = next(answers)
            return mock.Mock(unsafe_ask=lambda: default if reply is DEFAULT else reply)

        with mock.patch.multiple(wizard.questionary, select=prompt, text=prompt, confirm=prompt), \
                mock.patch.object(wizard, "strategies", return_value=["baseline", "chandelier"]), \
                mock.patch.object(wizard, "build", mock.Mock()), \
                mock.patch.object(wizard.workflows, "digest", mock.Mock(return_value="abc")), \
                redirect_stdout(io.StringIO()) as out:
            return wizard.wizard(), out.getvalue()

    def test_paper_asks_capital(self):
        argv, _ = self.ask("paper", "chandelier", "1,00,00,000", True)
        self.assertEqual(argv, ["paper", "--strategy", "chandelier", "--capital", "10000000"])

    def test_paper_resumes_todays_run_by_default(self):
        self.make(started=datetime.now(runs.IST).strftime("%Y-%m-%d-%H%M%S"))
        argv, _ = self.ask("paper", "chandelier", DEFAULT, True)
        self.assertEqual(argv, ["paper", "--strategy", "chandelier"])

    def test_paper_starts_fresh_after_an_earlier_day_by_default(self):
        self.make(entries=[bar(T)])
        argv, _ = self.ask("paper", "chandelier", DEFAULT, DEFAULT, True)
        self.assertEqual(argv, ["paper", "--strategy", "chandelier", "--fresh"])

    def test_paper_never_offers_to_resume_another_build(self):
        self.make(build="older")
        argv, _ = self.ask("paper", "chandelier", "5,000,000", True)
        self.assertEqual(argv, ["paper", "--strategy", "chandelier", "--capital", "5000000"])

    def test_only_the_build_that_started_a_run_may_resume_it(self):
        run = self.make()
        with mock.patch.object(wizard.workflows, "digest", return_value="abc"):
            self.assertEqual(wizard.workflows.resumable("chandelier", Path("exe")), run)
            self.assertIsNone(wizard.workflows.resumable("baseline", Path("exe")))
        with mock.patch.object(wizard.workflows, "digest", return_value="other"):
            self.assertIsNone(wizard.workflows.resumable("chandelier", Path("exe")))

    def test_a_prod_run_resumes_with_the_build_pinned_beside_it_whatever_is_built_since(self):
        workflows, built = wizard.workflows, self.root / "chandelier.exe"
        built.write_bytes(b"the build that started it")
        prod = self.make(venue="prod", build=workflows.digest(built))
        uat = self.make(venue="uat", build=workflows.digest(built))
        for run in (prod, uat):
            self.assertEqual(workflows.pin(run, built), run.executable)
        built.write_bytes(b"a later build")
        self.assertEqual(workflows.pin(prod, built).read_bytes(), b"the build that started it")  # pinned once
        self.assertEqual(workflows.resumable("chandelier", built, "prod"), prod)
        self.assertIsNone(workflows.resumable("chandelier", built, "uat"))  # changed code starts UAT fresh
        prod.executable.write_bytes(b"tampered")
        self.assertIsNone(workflows.resumable("chandelier", built, "prod"))

    def test_declined(self):
        self.assertIsNone(self.ask("reset", "chandelier", False)[0])

    def test_report_picks_a_run(self):
        run = self.make()
        self.assertEqual(self.ask("report", DEFAULT, True)[0], ["report", str(run.path)])

    def test_capital_validation(self):
        self.assertIs(wizard.valid_capital("5,000,000"), True)
        self.assertIsInstance(wizard.valid_capital("-1"), str)
        self.assertIsInstance(wizard.valid_capital("lots"), str)


if __name__ == "__main__":
    unittest.main()
