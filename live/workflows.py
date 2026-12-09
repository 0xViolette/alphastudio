"""What each `live` command does. cli.py only parses arguments and calls these.

Each workflow returns the process exit code.
"""

from __future__ import annotations

import hashlib
import math
import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from analytics.backtest import ROOT
from live import report, runs, tables
from live.broker import Feed, Venue
from live.engine import Config
from live.runs import Run
from live.shell import Refused, Shell, close_all
from live.strategy import StrategyDied, StrategyProcess
from market import fees

FAILED = 1
USAGE = 2
REFUSED = 3
INTERRUPTED = 130
UAT, PROD = "uat", "prod"  # the venues: Nubra's test environment, and the real account


def say(text: str) -> None:
    print(text, file=sys.stderr)


def build(strategy: str) -> Path:
    """The strategy's executable, built now and never again while it runs."""
    subprocess.run(["dune", "build", f"research/strategies/{strategy}.exe"], cwd=ROOT, check=True)
    return ROOT / "_build/default/research/strategies" / f"{strategy}.exe"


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


def shadow(run: Run, executable: Path | None = None) -> None:
    """The shadow backtest of a run's logged bars, written beside its log by the build that ran it, and
    never by another."""
    executable = executable or (run.executable if run.executable.exists() else build(run.strategy))
    if digest(executable) != run.header.build:
        say(f"{run.name} ran an earlier build of {run.strategy}: its shadow backtest is left as it was")
        return
    runs.shadow(run, [executable, "shadow"])


def keep_awake() -> None:
    """macOS: no idle sleep while this process lives."""
    if sys.platform == "darwin":
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])


def stop_on_signals(run: Run) -> Callable[[], None]:
    """A kill or a closed terminal stops the run as Ctrl-C does: its open orders are cancelled. Once the
    terminal is gone, writing to it fails, and would cut that short, so what is written goes to the run's
    hangup.log instead. Returns what to call once the run is stopping: from then on no signal interrupts
    it, so a second Ctrl-C, or closing the terminal after the first, can't leave an order open."""
    def to_log() -> None:
        log = os.open(run.path / "hangup.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        os.dup2(log, sys.stdout.fileno())
        os.dup2(log, sys.stderr.fileno())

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


def trade(venue: str, strategy: str, capital: float | None, fresh: bool, home: Path) -> int:
    """Trade a strategy live, orders to the [venue] environment, market data from PROD. Resumes the latest
    run unless [fresh]: on UAT when this build started it (changed code starts fresh), on PROD with the
    build that started it, pinned in its directory. A fresh PROD run needs its capital given, never the
    default."""
    if capital is not None and not (math.isfinite(capital) and capital > 0):
        say("--capital must be a positive amount")
        return USAGE
    executable = build(strategy)
    run = None if fresh else resumable(strategy, executable, venue)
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
    feed, orders = connect_nubra(home, strategy, venue)
    executable = pin(run, executable)
    process = StrategyProcess([executable, "serve"])
    keep_awake()
    stopping = stop_on_signals(run)
    shell, code = None, 0
    try:
        if starting:
            config = Config(rates=fees.load())
            config = replace(config, capital=capital) if capital is not None else config
            shell = Shell.fresh(run, process, feed, orders, config, digest(executable))
        else:
            shell = Shell.resume(run, process, feed, orders)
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
    finally:
        stopping()
        if shell is not None:
            shell.close()
        else:
            close_all(feed.close, orders.close, process.close)
    if starting and (code == REFUSED or not run.events_file.exists()):
        shutil.rmtree(run.path, ignore_errors=True)  # a fresh start refused or stopped early leaves nothing
    elif run.events_file.exists():
        shadow(run, executable)
        tables.rebuild()
    return code


def show_report(run: Run | None) -> int:
    """A run's report (default: the latest), and rewrite the CSV tables."""
    run = run or runs.latest()
    if run is None:
        say("no runs yet")
        return 1
    shadow(run)
    report.show(run)
    tables.rebuild()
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
