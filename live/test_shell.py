"""The shell end to end: a scripted feed and the simulated venue, a real strategy process (`long_breakout`:
long above 25050, out below 24950), and a run directory under a temporary runs/. A fresh session warms up
on history and goes long; it is resumed and exits; a resume that disagrees with the log is refused; a halt
survives a restart until reset; failing broker calls halt; and the views read the log."""

import io
import json
import math
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from rich.console import Console

from analytics.backtest import ROOT
from live import report, runs, tables, workflows
from live.broker import Holding, Index, Market, Positions, Quote
from live.engine import Clock, Config
from live.facts import Executed, Halted, Stepped
from live.shell import Refused, Shell
from live.simulated import Simulated, SimulatedVenue
from live.strategy import StrategyDied, StrategyProcess
from live.test_engine import STRATEGIES
from market import calendar as cal
from market import fees
from market.history import HistoryReply, HistoryRequest
from market.instrument import Instrument, Pair, atm

EXPIRY = "20261229"
MARKET = Market(("20261201", "20261208", EXPIRY, "20270126", "20270223"), 65.0, 0.05)
DAY = cal.day_of_date("20261124")  # a Tuesday
NOW = cal.at(DAY, cal.hm(10, 0)) + 5
CONFIG = Config(capital=1e6, warmup_sessions=2, rates=fees.load())


def index_at(t: float) -> float:
    return round(25000 + 30 * math.sin(t / 5000), 2)


def leg_price(instrument: Instrument, f: float) -> float:
    k = instrument.strike
    return 100 + max(0.0, f - k) if instrument.right == "CE" else 100 + max(0.0, k - f)


def market(t: float, p: float) -> list:
    """The index at [p], then both legs of the five strikes around it quoted, as a feed quotes what is
    subscribed."""
    pairs = [Pair(EXPIRY, int(atm(p, 100)) + 100 * k) for k in range(-2, 3)]
    legs = [leg for pair in pairs for leg in (pair.put, pair.call)]
    return [Index(t, p), *(Quote(t, i, leg_price(i, p) - 0.5, leg_price(i, p) + 0.5) for i in legs)]


class ScriptedFeed:
    """Minute history off `index_at`, and the market data a test plays."""

    def __init__(self, venue: Simulated):
        self.venue, self.emit, self.subscribed = venue, None, []

    def market(self) -> Market:
        return MARKET

    def start(self, emit) -> None:
        self.emit = emit

    def subscribe(self, instruments) -> None:
        self.subscribed += instruments

    def reconnect(self) -> None:
        pass

    def history(self, request: HistoryRequest) -> HistoryReply:
        minutes = range(math.ceil(request.since / 60) * 60, int(request.until), 60)
        if request.instruments is None:
            return HistoryReply(request.id, index=tuple((t, index_at(t)) for t in minutes))
        return HistoryReply(request.id, legs={i: tuple((t, *[leg_price(i, index_at(t))] * 4) for t in minutes)
                                              for i in request.instruments})  # flat minute candles

    def close(self) -> None:
        pass

    def play(self, shell: Shell, events) -> None:
        """Each event to the run, then to the venue, whose fills follow it; then the run takes them all."""
        for event in events:
            self.emit(event)
            self.venue.observe(event)
        shell.pump()


class ShellTest(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        patcher = mock.patch.object(runs, "RUNS", root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.venue, self.alerts = Simulated(), []
        self.run = runs.new("uat", "long_breakout")

    def shell(self, fresh: bool, config: Config = CONFIG) -> tuple[Shell, ScriptedFeed]:
        feed, process = ScriptedFeed(self.venue), StrategyProcess([STRATEGIES, "long_breakout", "serve"])
        self.addCleanup(process.close)
        with redirect_stdout(io.StringIO()):
            if fresh:
                shell = Shell.fresh(self.run, process, feed, self.venue, config, "abc", notify=self.alerts.append)
            else:
                shell = Shell.resume(self.run, process, feed, self.venue, notify=self.alerts.append)
        self.addCleanup(shell.close)
        shell.start()
        return shell, feed

    def session(self) -> None:
        """Warm up, go long at 10:05, step the 10:30 bar, stop."""
        shell, feed = self.shell(fresh=True)
        feed.play(shell, [Clock(NOW), Clock(NOW + 0.25)])
        feed.play(shell, [*market(NOW + 60, 25010), *market(NOW + 300, 25060)])
        feed.play(shell, [*market(NOW + 1790, 25070), Clock(NOW + 1800)])
        shell.close()

    def test_a_fresh_session_warms_up_trades_and_logs(self):
        self.session()
        header = self.run.header
        self.assertEqual((header.front, header.next, header.config.lot_size, header.build),
                         (EXPIRY, "20270126", 65.0, "abc"))
        kinds = [f.kind for f in self.run.facts() if isinstance(f, Stepped)]
        self.assertEqual((kinds.count("warmup") > 0, kinds[-1]), (True, "live"))
        (executed,) = [f for f in self.run.facts() if isinstance(f, Executed)]
        self.assertEqual((executed.id, executed.pairs, executed.units), ("long", (Pair(EXPIRY, 25100),), 65))
        status = self.run.status()
        self.assertEqual((status.lots, status.last_bar, status.halted), (1.0, cal.at(DAY, cal.hm(10, 30)), None))
        events = [json.loads(line)["event"] for line in self.run.inputs_file.read_text().splitlines()]
        self.assertEqual(events[:2], ["Clock", "Positions"])
        self.assertIn("HistoryReply", events)

    def test_a_resumed_run_replays_reconciles_and_trades_on(self):
        self.session()
        shell, feed = self.shell(fresh=False)
        later = cal.at(DAY, cal.hm(10, 35))
        # quoted twice: the first time, the held pair's quotes come after the ATM pair's
        feed.play(shell, [Clock(later), Clock(later + 0.25), *market(later + 60, 24940), *market(later + 61, 24940)])
        self.assertEqual([f.id for f in self.run.facts() if isinstance(f, Executed)], ["long", "exit"])
        self.assertEqual(self.run.status().lots, 0.0)
        self.assertEqual(self.alerts, [])

    def test_a_resume_refuses_a_log_the_strategy_disagrees_with(self):
        self.session()
        lines = self.run.events_file.read_text().splitlines()
        n = next(i for i, line in enumerate(lines) if '"fact": "Stepped"' in line)
        lines[n] = lines[n].replace('"cash": 1000000.0', '"cash": 999999.0', 1)
        self.run.events_file.write_text("\n".join(lines) + "\n")
        with self.assertRaisesRegex(Refused, "input 0 differs"):
            self.shell(fresh=False)

    def test_a_halt_survives_a_restart_until_reset(self):
        self.session()
        self.venue.venue = SimulatedVenue()  # the account was flattened by hand
        shell, feed = self.shell(fresh=False)
        later = cal.at(DAY, cal.hm(10, 35))
        feed.play(shell, [Clock(later), *(Clock(later + 0.25 + 5 * n) for n in range(3))])  # disagreeing 10 s
        self.assertEqual(self.alerts[-1], "halted: reconciliation mismatch")  # and quotes stale by then
        shell.close()
        self.assertEqual(self.run.status().halted, "reconciliation mismatch")
        runs.reset(self.run)
        self.assertIsNone(self.run.status().halted)

    def test_a_fresh_start_needs_the_account_flat(self):
        self.venue.venue = SimulatedVenue(positions={Pair(EXPIRY, 25000).call: 65})
        shell, feed = self.shell(fresh=True)
        with self.assertRaisesRegex(Refused, "holds a position"):
            feed.play(shell, [Clock(NOW)])

    def test_a_broker_call_that_raises_fails_safe(self):
        shell, feed = self.shell(fresh=True)
        feed.play(shell, [Clock(NOW), Clock(NOW + 0.25)])
        self.venue.margin_ok = lambda order: 1 / 0
        feed.play(shell, [*market(NOW + 300, 25060)] + [Clock(NOW + 300 + n) for n in range(5)])
        self.assertEqual(self.alerts, ["halted: margin check failed on long"])

    def test_an_order_that_fails_to_send_halts_and_is_never_sent_again(self):
        shell, feed = self.shell(fresh=True)
        feed.play(shell, [Clock(NOW), Clock(NOW + 0.25)])
        self.venue.place = mock.Mock(side_effect=TimeoutError("no answer"))
        feed.play(shell, [*market(NOW + 300, 25060)] + [Clock(NOW + 301 + 5 * n) for n in range(5)])
        self.assertEqual(self.alerts[0], "halted: sending e1.2 failed on long")
        self.assertEqual(self.venue.place.call_count, 1)

    def test_a_reply_of_the_wrong_shape_halts(self):
        shell, feed = self.shell(fresh=True)
        feed.play(shell, [Clock(NOW), Clock(NOW + 0.25)])
        shell.process.call = lambda value: []  # valid JSON, but a bar's reply must be its record
        with self.assertRaisesRegex(StrategyDied, "a bar's reply: \\[\\]"):
            feed.play(shell, [*market(NOW + 60, 25010), Clock(NOW + 1800)])
        self.assertEqual(self.alerts, ["halted: the strategy process failed: a bar's reply: []"])
        self.assertEqual(self.run.status().halted, "the strategy process failed: a bar's reply: []")

    def test_one_run_at_a_time_uses_an_account(self):
        first = runs.lock("uat")
        self.addCleanup(first.close)
        self.assertIsNone(runs.lock("uat"))
        with runs.lock("prod") as other:
            self.assertIsNotNone(other)
        first.close()
        with runs.lock("uat") as again:
            self.assertIsNotNone(again)

    def test_only_the_build_that_ran_it_writes_a_runs_shadow(self):
        self.session()  # its header's build is "abc"
        with redirect_stdout(io.StringIO()):
            workflows.shadow(self.run, STRATEGIES)
        self.assertFalse(self.run.shadow_file.exists())

    def test_the_views_read_the_log(self):
        self.session()
        runs.shadow(self.run, [STRATEGIES, "long_breakout", "shadow"])
        (step,) = [s for s in self.run.steps() if s.kind == "live"]
        self.assertEqual([f.id for f in step.shadow.fills], ["long"])
        out = io.StringIO()
        report.show(self.run, Console(file=out, width=200))
        text = out.getvalue()
        self.assertIn("1 live", text)
        self.assertIn("decisions over 1 bars: fills agree on 1, differ on 0", text)
        self.assertEqual([r["kind"] for r in tables.activity_rows(self.run)], ["place", "closed", "fill"])
        (row,) = tables.bar_rows(self.run)
        self.assertEqual((row["lots"], row["backtest_lots"]), (1.0, 1.0))

    def test_the_venue_holds_what_the_run_bought(self):
        self.session()
        self.assertEqual([f for f in self.run.facts() if isinstance(f, Halted)], [])
        held = Pair(EXPIRY, 25100)  # the ATM of 25060
        self.assertEqual(self.venue.positions(), Positions((Holding(held.call, 65), Holding(held.put, -65))))


if __name__ == "__main__":
    unittest.main()


class TradeWorkflowTest(unittest.TestCase):
    def test_capital_must_be_a_positive_amount(self):
        for capital in (0.0, -1.0, math.nan, math.inf):
            self.assertEqual(workflows.trade(workflows.UAT, "chandelier", capital, True, Path("nubra")),
                             workflows.USAGE)

    def test_a_closed_terminal_stops_the_run_and_nothing_interrupts_its_stopping(self):
        """In a process of its own: the signals and the output it redirects are that process's."""
        path = Path(tempfile.mkdtemp())
        script = f"""
import os, signal, time
from pathlib import Path
from live import runs, workflows
stopping = workflows.stop_on_signals(runs.Run(Path({str(path)!r})))
try:
    os.kill(os.getpid(), signal.SIGHUP)
    time.sleep(5)
except KeyboardInterrupt:
    stopping()
    os.kill(os.getpid(), signal.SIGINT)
    os.kill(os.getpid(), signal.SIGHUP)
    print("cancelling the open orders")
"""
        subprocess.run([sys.executable, "-c", script], cwd=ROOT, check=True, timeout=30)
        self.assertEqual((path / "hangup.log").read_text(), "cancelling the open orders\n")

    def test_a_fresh_prod_run_needs_its_capital(self):
        with (mock.patch.object(workflows, "build", return_value=Path("exe")),
              mock.patch.object(workflows.runs, "latest", return_value=None),
              mock.patch.object(workflows.runs, "new") as new):
            self.assertEqual(workflows.trade(workflows.PROD, "chandelier", None, False, Path("nubra")),
                             workflows.USAGE)
        new.assert_not_called()

