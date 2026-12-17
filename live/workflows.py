"""What each `live` command does. cli.py only parses arguments and calls these.

Each workflow returns the process exit code.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from live import logs, report, runs, status, tape, watchdog
from live.broker import Feed, Venue
from live.engine import Config, State
from live.facts import RollPlanned, Stepped
from live.runs import Logged, Run
from live.shell import Refused, Shell, close_all, notify, say
from live.strategy import StrategyDied, StrategyProcess
from market import calendar as cal
from market import fees
from workspace import build

FAILED = 1
USAGE = 2
REFUSED = 3
INTERRUPTED = 130
ASK_ROLL_WITHIN = 7  # days before a rollover from which the operator is asked about its day
UAT, PROD = "uat", "prod"  # the venues: Nubra's test environment, and the real account


def digest(executable: Path) -> str:
    """A build's stamp, written into a run's header: the MD5 of its executable."""
    return hashlib.md5(executable.read_bytes()).hexdigest()


def resumable(strategy: str, executable: Path, venue: str = UAT) -> Run | None:
    """The strategy's latest run on [venue], if it may resume: on UAT if [executable] is the build that
    started it; on PROD also when the build that started it is pinned beside it, whatever has been built
    since, since a PROD run may hold positions a fresh start would refuse."""
    run = runs.latest(venue, strategy)
    if run is None:
        return None
    pinned = venue == PROD and run.executable.exists() and digest(run.executable) == run.header.build
    return run if pinned or run.header.build == digest(executable) else None


def pin(run: Run, executable: Path) -> Path:
    """The run's own copy of its strategy executable, which it runs: made from [executable] the first time,
    so the build that started a run is the one that resumes it."""
    if not run.executable.exists():
        run.path.mkdir(parents=True, exist_ok=True)
        shutil.copy2(executable, run.executable)
    return run.executable


def shadow(run: Run, values: list[Logged]) -> None:
    """The shadow backtest of a run's log, [values], worked out when the one in its cache lacks a bar: by the
    build that ran it, and never by another."""
    if all(step.shadow for step in runs.steps(values, run.shadow_records()) if step.kind != "warmup"):
        return
    executable = run.executable if run.executable.exists() else build(run.strategy)
    if digest(executable) != run.header.build:
        say(f"{run.name} ran an earlier build of {run.strategy}: its shadow backtest can't be brought up to date")
        return
    runs.shadow(run, values, [executable, "shadow"])


def keep_awake() -> None:
    """macOS: no idle sleep while this process lives."""
    if sys.platform == "darwin":
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])


def stop_on_signals(run: Run) -> Callable[[], None]:
    """A kill or a closed terminal stops the run as Ctrl-C does: its open orders are cancelled. Once the
    terminal is gone, writing to it fails, and would cut that short, so what is written goes to the run's
    console.log instead. Returns what to call once the run is stopping: from then on no signal interrupts
    it, so a second Ctrl-C, or closing the terminal after the first, can't leave an order open."""
    def to_log() -> None:
        console = os.open(run.console_file, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        os.dup2(console, sys.stdout.fileno())
        os.dup2(console, sys.stderr.fileno())
        logs.terminal_gone()

    def hang_up(*_) -> None:
        to_log()
        raise KeyboardInterrupt

    def stopping() -> None:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGHUP, lambda *_: to_log())

    signal.signal(signal.SIGTERM, signal.default_int_handler)
    signal.signal(signal.SIGHUP, hang_up)
    return stopping


def connect_nubra(home: Path, strategy: str, orders: str) -> tuple[Feed, Venue]:
    """Market data and history from Nubra PROD, orders to the [orders] environment. UAT holds no funds, so
    only PROD's margin checks compare the margin with the funds."""
    from live.nubra import contracts  # the SDK is slow to import; only trading needs it
    from live.nubra.feed import NubraFeed
    from live.nubra.sdk import Nubra
    from live.nubra.venue import NubraVenue, tag_of

    prod = Nubra.login(home, "prod")
    market = contracts.load(prod)
    if orders == PROD:
        return NubraFeed(prod, market), NubraVenue(prod, market, tag_of(strategy), check_funds=True)
    uat = Nubra.login(home, "uat")
    return NubraFeed(prod, market), NubraVenue(uat, contracts.load(uat), tag_of(strategy), check_funds=False)


def ask_open(at: float) -> bool:
    import questionary  # only a start in a rollover's last week asks

    day = runs.format_ist(at, "%a %d %b")
    return questionary.confirm(f"The next rollover is planned for {day}, {runs.format_ist(at, '%H:%M')}. "
                               "Is the market open that day?", default=True).unsafe_ask()


def confirm_roll(state: State, now: float, ask: Callable[[float], bool]) -> RollPlanned | None:
    """When the next rollover is, once it is within a week: [ask] says whether the market is open on its day,
    and on a holiday it moves to the weekday before, so a run rolls on the last session there is, as a
    backtest does (ADR 0020). None when there is nothing to ask, or it was answered before."""
    if not state.rolls:
        return None
    roll = state.rolls[0]
    if roll.confirmed or roll.at <= now or cal.day_of(roll.at) - cal.day_of(now) > ASK_ROLL_WITHIN:
        return None
    return RollPlanned(roll.expiry, cal.trading_day(roll.at, lambda at: at <= now or ask(at)))


def trade(venue: str, strategy: str, capital: float | None, fresh: bool, home: Path) -> int:
    """Trade a strategy live, orders to the [venue] environment, market data from PROD. Resumes the latest
    run unless [fresh]: on UAT when this build started it (changed code starts fresh), on PROD with the
    build that started it, pinned in its directory. A fresh PROD run needs its capital given, never the
    default."""
    if capital is not None and not (math.isfinite(capital) and capital > 0):
        say("--capital must be a positive amount")
        return USAGE
    executable = build(strategy)
    try:
        run = None if fresh else resumable(strategy, executable, venue)
    except runs.Damaged as damaged:
        say(f"refused: {damaged}. It may hold a position: check the account, and mend the log, or move that run's "
            "directory out of runs/ once the account is flat")
        return REFUSED
    if run is not None and capital is not None:
        say(f"{run.name} keeps its own capital: add --fresh to start a new run with --capital")
        return USAGE
    if run is None and not fresh and (last := runs.latest(venue, strategy)) is not None:
        say(f"the code changed since {last.name}, so this is a fresh start")
    if run is not None and run.header.build != digest(executable):
        say(f"resuming {run.name} with the build that started it: the code has changed since")
    starting = run is None
    if starting and venue == PROD and capital is None:
        say("a fresh PROD run needs --capital")
        return USAGE
    run = run or runs.new(venue, strategy)
    lock = runs.lock(venue)
    if lock is None:
        say(f"another live run is using the {venue} account: one runs at a time")
        return USAGE
    executable = pin(run, executable)
    stop_recording = logs.record(run.console_file)
    keep_awake()
    watchdog.beside(run, os.getpid())
    stopping = stop_on_signals(run)
    shell, code, closers = None, 0, []
    try:
        feed, orders = connect_nubra(home, strategy, venue)
        closers += [feed.close, orders.close]
        process = StrategyProcess([executable, "serve"])
        closers.append(process.close)
        if starting:
            config = Config(rates=fees.load())
            config = replace(config, capital=capital) if capital is not None else config
            shell = Shell.fresh(run, process, feed, orders, config, digest(executable))
        else:
            shell = Shell.resume(run, process, feed, orders)
        if sys.stdin.isatty() and (planned := confirm_roll(shell.state, now := time.time(), ask_open)):
            shell.plan_roll(planned, now)
        shell.start()
        shell.loop()
    except KeyboardInterrupt:
        code = INTERRUPTED
    except Refused as refused:
        say(f"refused: {refused}")
        code = REFUSED
    except StrategyDied as died:
        say(f"stopped: {died}")
        code = FAILED
    except Exception as error:  # a bug, most likely: it is stopped as any other run, and you hear of it
        logging.getLogger("run").exception("the run crashed")
        notify(f"crashed: {error!r}")
        code = FAILED
    finally:
        stopping()
        if shell is not None:
            shell.close()
        else:
            close_all(*closers)
        close_all(tape.finish)
        stop_recording()
    if starting and (code == REFUSED or not run.events_file.exists()):
        shutil.rmtree(run.path, ignore_errors=True)  # a fresh start refused or stopped early leaves nothing
    return code


def fetch_futures(run: Run | None, home: Path) -> int:
    """The NIFTY futures candles of every session of a run (default: the latest PROD one) not stored yet."""
    run = run or runs.latest(PROD)
    if run is None:
        say("no PROD run yet")
        return FAILED
    lock = runs.lock(PROD)
    if lock is None:
        say("a live run is using the prod account: stop it first")
        return USAGE
    from live.nubra import contracts, futures  # the SDK is slow to import
    from live.nubra.sdk import Nubra

    lines = list(run.lines())
    days = futures.missing(futures.sessions(lines, time.time()), time.time())
    if not days:
        say(f"every session of {run.name} is stored")
        return 0
    nubra = Nubra.login(home, "prod")
    expiries = contracts.load(nubra).market().expiries
    code = 0
    for day in days:
        counts = futures.fetch(nubra, futures.contracts(run, lines, day, expiries), day)
        say(f"{cal.date_of_day(day)}: " + ", ".join(f"{count:,} {kind} candles" for kind, count in counts.items()))
        if not all(counts.values()):
            code = FAILED
    return code


def show_status(run: Run | None) -> int:
    """How a run is doing now (default: the latest PROD run, else the latest): 0 while it runs and answers."""
    run = run or runs.latest(PROD) or runs.latest()
    if run is None:
        print("no runs yet")
        return FAILED
    now = status.read(run)
    if now is None:
        print(f"{run.name}: never said how it is")
        return FAILED
    age = time.time() - now.at
    state = ("stopped" if not now.running else "DIED without stopping" if not status.alive(now.pid)
             else f"NOT ANSWERING for {age:.0f} s" if age > watchdog.STALE else "running")
    print(f"{run.name}: {state}, {now.position}" + (f", halted: {now.halted}" if now.halted else ""))
    print(f"  said so {runs.format_ist(now.at)}, last quote {runs.format_ist(now.quoted_at) or 'none'}")
    records = [line.value.record for line in run.lines() if isinstance(line.value, Stepped)]
    if records:
        orders = [f"{o.id} {o.kind[1]:,.2f}" for o in records[-1].orders if o.kind[1] is not None]
        print(f"  orders after the {runs.format_ist(records[-1].bar.timestamp, '%d %b %H:%M')} bar: "
              f"{', '.join(orders) or 'none'}")
    return 0 if state == "running" else FAILED


def show_report(run: Run | None) -> int:
    """A run's report (default: the latest)."""
    run = run or runs.latest()
    if run is None:
        say("no runs yet")
        return 1
    lines = list(run.lines())
    shadow(run, [line.value for line in lines])
    report.show(run, lines)
    return 0


def reset(venue: str, strategy: str) -> int:
    """Clear a halt in the strategy's latest run on [venue]; trading it again resumes it."""
    lock = runs.lock(venue)
    if lock is None:
        say(f"a live run is using the {venue} account: stop it first")
        return USAGE
    run = runs.latest(venue, strategy)
    if run is None:
        say(f"no run of {strategy}")
        return 1
    runs.reset(run)
    say(f"reset {run.name}")
    return 0
