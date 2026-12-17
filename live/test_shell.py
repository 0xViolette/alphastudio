"""The shell end to end: a scripted feed and the simulated venue, a real strategy process (`long_breakout`:
long above 25050, out below 24950), and a run directory under a temporary runs/. A fresh session warms up
on history and goes long; it is resumed and exits; a resume that disagrees with the log is refused; a halt
survives a restart until reset; failing broker calls halt; and the views read the log."""

import io
import math
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest import mock

from rich.console import Console

from live import engine, inputs, report, runs, shell, status, tape, workflows
from live.broker import Holding, Index, Margin, Market, OrderUpdate, Positions, Quote
from live.engine import Clock, Config
from live.facts import Executed, Halted, RollFilled, Rolled, RollPlanned, SessionChanged, Stepped
from live.fixtures import RunsTestCase
from live.shell import Refused, Shell
from live.simulated import Simulated, SimulatedVenue
from live.strategy import StrategyDied, StrategyProcess
from live.test_engine import STRATEGIES
from market import calendar as cal
from market import fees
from market.bars import BarRules
from market.history import HistoryReply, HistoryRequest
from market.instrument import Instrument, Pair, atm
from workspace import ROOT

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
    return [Index(t, float(p)), *(Quote(t, i, leg_price(i, p) - 0.5, leg_price(i, p) + 0.5) for i in legs)]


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


class ShellTest(RunsTestCase):
    def setUp(self):
        super().setUp()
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

    def test_every_event_the_engine_received_reads_back_in_order(self):
        received = []
        step = engine.run
        with mock.patch.object(engine, "run", side_effect=lambda state, event, call: (
                received.append(event), step(state, event, call))[1]):
            self.session()
        self.assertEqual([type(event) for event in received if not isinstance(event, Clock | Index | Quote)],
                         [Positions, HistoryReply, HistoryReply, Margin, OrderUpdate, Positions])
        self.assertEqual(sum(isinstance(event, Quote) for event in received), 30)
        self.assertEqual(list(inputs.events(self.run)), received)
        self.assertNotIn("Quote", self.run.inputs_file.read_text())
        tape.finish()  # and from Parquet just the same
        self.assertEqual([path.name for path in tape.folder().glob("2026*")], ["2026-11-24.parquet"])
        self.assertEqual(list(inputs.events(self.run)), received)

    def test_a_resumed_run_replays_reconciles_and_trades_on(self):
        self.session()
        shell, feed = self.shell(fresh=False)
        later = cal.at(DAY, cal.hm(10, 35))
        # quoted twice: the first time, the held pair's quotes come after the ATM pair's
        feed.play(shell, [Clock(later), Clock(later + 0.25), *market(later + 60, 24940), *market(later + 61, 24940)])
        self.assertEqual([f.id for f in self.run.facts() if isinstance(f, Executed)], ["long", "exit"])
        self.assertEqual(self.run.status().lots, 0.0)
        self.assertEqual(self.alerts, [])

    def test_a_resume_uses_the_logged_switch_time_only_after_roll_filled(self):
        shell, _ = self.shell(fresh=True)
        roll = shell.state.rolls[0]
        switch = roll.at + 301.25
        shell.log.write(runs.logged_line(switch, Rolled(roll.expiry, 25000., 25100.)))
        shell.close()
        partial, _ = self.shell(fresh=False)
        self.assertIsNone(partial.state.last_roll)
        partial.log.write(runs.logged_line(switch + 65, RollFilled((), (), None, 0)))
        partial.close()
        again, _ = self.shell(fresh=False)
        self.assertEqual(again.state.last_roll.at, switch)
        self.assertEqual(again.state.last_roll.gap, 100.)

    def test_the_roll_day_the_operator_gave_survives_a_restart(self):
        shell, feed = self.shell(fresh=True)
        (roll, *_), friday = shell.state.rolls, cal.at(cal.day_of_date("20261225"), cal.hm(15, 20))
        shell.plan_roll(RollPlanned(roll.expiry, friday), NOW)
        feed.play(shell, [Clock(NOW), Clock(NOW + 0.25), *market(NOW + 60, 25010), Clock(NOW + 1800)])
        shell.close()
        again, _ = self.shell(fresh=False)
        self.assertEqual((again.state.rolls[0].at, again.state.rolls[0].confirmed), (friday, True))
        self.assertEqual(again.state.rolls[0].deadline, roll.deadline)

    def test_a_run_started_before_f_and_o_closed_at_1545_takes_the_new_hours_once_on_resuming(self):
        old_hours = replace(CONFIG, bars=BarRules(session=cal.Session()))
        shell, feed = self.shell(fresh=True, config=old_hours)
        feed.play(shell, [Clock(NOW), Clock(NOW + 0.25), *market(NOW + 60, 25010), Clock(NOW + 1800)])
        shell.close()
        self.assertEqual(self.run.session(), cal.Session())
        again, _ = self.shell(fresh=False)
        again.close()
        self.assertEqual((again.state.config.bars.session, self.run.session()), (cal.NSE, cal.NSE))
        self.assertEqual(self.run.header.config.bars.session, cal.Session())  # the header is never rewritten
        third, _ = self.shell(fresh=False)
        third.close()
        self.assertEqual(third.state.config.bars.session, cal.NSE)
        self.assertEqual(sum(isinstance(f, SessionChanged) for f in self.run.facts()), 1)

    def test_a_last_bar_at_the_old_close_gets_no_short_bar_after_it(self):
        """F&O closed at 15:40 that day; the run's bar ended at 15:30, as its hours had it."""
        start, close = cal.at(DAY, cal.hm(15, 5)), cal.at(DAY, cal.hm(15, 30))
        shell, feed = self.shell(fresh=True, config=replace(CONFIG, bars=BarRules(session=cal.Session())))
        feed.play(shell, [Clock(start), Clock(start + 0.25), *market(start + 60, 25010), Clock(close + 5)])
        shell.close()
        for _ in range(2):  # the second resume reads the change from the log
            again, feed = self.shell(fresh=False)
            self.assertEqual(again.state.bars.ends, cal.at(DAY, cal.hm(15, 40)))
            again.close()
        again, feed = self.shell(fresh=False)
        morning = cal.at(DAY + 1, cal.hm(10, 0)) + 5
        feed.play(again, [Clock(morning), Clock(morning + 0.25)])
        again.close()
        bars = [cal.show(f.record.bar.timestamp) for f in self.run.facts() if isinstance(f, Stepped) and f.kind != "warmup"]
        self.assertEqual(bars, ["2026-11-24 15:30", "2026-11-25 09:30", "2026-11-25 10:00"])

    def test_a_resumed_run_on_the_new_hours_runs_its_1500_bar_to_f_and_os_close(self):
        """F&O closed at 15:40 that day: the bars take the new hours too, not only the run's config."""
        shell, feed = self.shell(fresh=True, config=replace(CONFIG, bars=BarRules(session=cal.Session())))
        feed.play(shell, [Clock(NOW), Clock(NOW + 0.25), *market(NOW + 60, 25010), Clock(NOW + 1800)])
        shell.close()
        again, feed = self.shell(fresh=False)
        start, close = cal.at(DAY, cal.hm(14, 55)), cal.at(DAY, cal.hm(15, 40))
        feed.play(again, [Clock(start), Clock(start + 0.25), *market(start + 60, 25010), Clock(start + 300 + 5),
                          *market(start + 600, 25015), *market(close - 60, 25020), Clock(close + 5)])
        again.close()
        bars = [cal.show(f.record.bar.timestamp) for f in self.run.facts() if isinstance(f, Stepped) and f.kind == "live"]
        self.assertEqual(bars[-1], "2026-11-24 15:40")
        self.assertNotIn("2026-11-24 15:30", bars)

    def test_a_run_on_the_current_hours_logs_no_change(self):
        self.session()
        again, _ = self.shell(fresh=False)
        again.close()
        self.assertEqual([f for f in self.run.facts() if isinstance(f, SessionChanged)], [])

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
        with mock.patch.object(workflows, "build", return_value=STRATEGIES):
            workflows.shadow(self.run, [line.value for line in self.run.lines()])
        self.assertFalse(self.run.shadow_file.exists())

    def test_the_views_read_the_log(self):
        self.session()
        lines = list(self.run.lines())
        values = [line.value for line in lines]
        runs.shadow(self.run, values, [STRATEGIES, "long_breakout", "shadow"])
        (step,) = [s for s in runs.steps(values, self.run.shadow_records()) if s.kind == "live"]
        self.assertEqual([f.id for f in step.shadow.fills], ["long"])
        out = io.StringIO()
        report.show(self.run, lines, Console(file=out, width=200))
        text = out.getvalue()
        self.assertIn("1 live", text)
        self.assertIn("decisions over 1 bars: fills agree on 1, differ on 0", text)
        self.assertEqual((step.record.ledger.lots, step.shadow.ledger.lots), (1.0, 1.0))

    def test_the_status_follows_the_loop_and_says_when_the_run_stopped(self):
        shell, _ = self.shell(fresh=True)
        with self.assertRaises(KeyboardInterrupt):
            shell.loop(clock=mock.Mock(side_effect=[NOW, NOW + 0.25, NOW + 0.5, KeyboardInterrupt]))
        said = status.read(self.run)
        self.assertEqual((said.running, said.position, said.halted), (True, "flat", None))
        shell.close()
        self.assertFalse(status.read(self.run).running)

    def test_a_damaged_latest_run_refuses_a_start(self):
        self.run.path.mkdir(parents=True)
        self.run.events_file.write_text("")
        with mock.patch.object(workflows, "build", return_value=Path("exe")), self.assertLogs("run", "INFO") as said:
            self.assertEqual(workflows.trade(workflows.UAT, "long_breakout", None, False, Path("nubra")),
                             workflows.REFUSED)
        self.assertIn("may hold a position", said.output[0])

    def test_the_venue_holds_what_the_run_bought(self):
        self.session()
        self.assertEqual([f for f in self.run.facts() if isinstance(f, Halted)], [])
        held = Pair(EXPIRY, 25100)  # the ATM of 25060
        self.assertEqual(self.venue.positions(), Positions((Holding(held.call, 65), Holding(held.put, -65))))


if __name__ == "__main__":
    unittest.main()


class NotifyTest(unittest.TestCase):
    def test_an_alert_never_waits_for_its_notification(self):
        """On 11 Dec one macOS notification took 34 s, and the run's loop stood still meanwhile."""
        with mock.patch.object(shell, "notification", lambda text: ["sleep", "2"]), redirect_stderr(io.StringIO()):
            started = time.monotonic()
            shell.notify("paused: stale quotes")
        self.assertLess(time.monotonic() - started, 1.0)

    def test_an_alert_reaches_the_notification_as_written(self):
        """A backslash inside the script broke it, and the notification never showed."""
        text = 'refused: ValueError("bad\\path") \'quoted\''
        command = shell.notification(text)
        self.assertEqual(command[-1], text)  # an argument of its own, never part of the script
        self.assertNotIn("bad", " ".join(command[:-1]))


class ConfirmRollTest(unittest.TestCase):
    JAN = "20270126"
    PLANNED = cal.at(cal.day_of_date("20261228"), cal.hm(15, 20))  # the Monday before expiry

    def confirm(self, now, closed=(), state=None):
        """What is asked [now], and the answer it makes, with the market [closed] on those days."""
        asked = []
        state = state or engine.create(CONFIG, EXPIRY, cal.schedule(cal.Rolls(), EXPIRY, [self.JAN]))
        planned = workflows.confirm_roll(state, now, lambda at: (asked.append(cal.date(at)),
                                                                 cal.date(at) not in closed)[1])
        return asked, planned

    def test_asked_only_in_the_week_before(self):
        monday = cal.at(cal.day_of_date("20261221"), 0)
        self.assertEqual(self.confirm(monday - 1), ([], None))
        self.assertEqual(self.confirm(self.PLANNED), ([], None))
        self.assertEqual(self.confirm(monday + cal.hm(9, 0)),
                         (["20261228"], RollPlanned(self.JAN, self.PLANNED)))

    def test_a_holiday_moves_it_to_the_session_before(self):
        asked, planned = self.confirm(self.PLANNED - 6 * cal.DAY, closed=("20261228", "20261225"))
        self.assertEqual((asked, cal.show(planned.time)), (["20261228", "20261225", "20261224"], "2026-12-24 15:20"))

    def test_an_answer_is_not_asked_for_again(self):
        _, planned = self.confirm(self.PLANNED - cal.DAY)
        state = engine.restore(CONFIG, EXPIRY, cal.schedule(cal.Rolls(), EXPIRY, [self.JAN]), [planned])
        self.assertEqual(self.confirm(self.PLANNED - cal.DAY, state=state), ([], None))


class TradeWorkflowTest(RunsTestCase):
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
        self.assertEqual((path / "console.log").read_text(), "cancelling the open orders\n")

    def test_a_crash_stops_the_run_like_any_other_and_is_heard(self):
        home = Path(tempfile.mkdtemp())
        executable = home / "strategy.exe"
        executable.write_text("")
        run = runs.Run(home / "run")
        with (mock.patch.object(workflows, "build", return_value=executable),
              mock.patch.object(workflows.runs, "latest", return_value=None),
              mock.patch.object(workflows.runs, "new", return_value=run),
              mock.patch.object(workflows.runs, "lock", return_value=io.StringIO()),
              mock.patch.object(workflows, "connect_nubra", side_effect=RuntimeError("a bug")),
              mock.patch.object(workflows, "keep_awake"), mock.patch.object(workflows.watchdog, "beside"),
              mock.patch.object(workflows, "stop_on_signals", return_value=lambda: None),
              mock.patch.object(workflows, "notify") as notify):
            code = workflows.trade(workflows.UAT, "chandelier", None, True, home)
        self.assertEqual(code, workflows.FAILED)
        notify.assert_called_once_with("crashed: RuntimeError('a bug')")
        self.assertFalse(run.path.exists())  # a fresh start that never began leaves nothing behind

    def test_a_fresh_prod_run_needs_its_capital(self):
        with (mock.patch.object(workflows, "build", return_value=Path("exe")),
              mock.patch.object(workflows.runs, "latest", return_value=None),
              mock.patch.object(workflows.runs, "new") as new):
            self.assertEqual(workflows.trade(workflows.PROD, "chandelier", None, False, Path("nubra")),
                             workflows.USAGE)
        new.assert_not_called()

