"""Run directories, `runs/<venue>/<strategy>/<started-at>/`, and their logs
(protocol/events.md, version 4). Directories are never renamed.

The event log is a header, then one line per thing the run did, in order:
every fact the engine recorded, and every command, alert and note it gave. A
resume rebuilds the engine from its facts, and every view (report, tables,
the wizard) reads it through here. The input log holds every event the engine
received, enough to replay it for debugging. The shadow backtest is written
beside them after a run."""

from __future__ import annotations

import fcntl
import json
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from pathlib import Path
from typing import IO
from zoneinfo import ZoneInfo

from analytics.backtest import ROOT
from live import codec, protocol
from live.broker import (Cancel, CheckMargin, FetchHistory, Index, Margin, OrderUpdate, Place, PlaceFailed, Positions,
                         Quote, Reconnect, RequestOrder, RequestPositions, Subscribe, VenueStatus)
from live.engine import Alert, Clock, Command, Config, Event, Info
from live.facts import Executed, Fact, Halted, OrderClosed, Reset, RollFilled, Rolled, Stepped, Triggered
from live.protocol import BarRecord
from live.strategy import StrategyProcess
from market.history import HistoryReply

VERSION = 4
RUNS = ROOT / "runs"
IST = ZoneInfo("Asia/Kolkata")

FACTS = (Stepped, Triggered, Executed, Rolled, RollFilled, OrderClosed, Halted, Reset)
LOGGED = {cls.__name__: cls for cls in (*FACTS, Place, Cancel, CheckMargin, RequestOrder, RequestPositions, Subscribe,
                                        FetchHistory, Reconnect, Alert, Info)}
EVENTS = {cls.__name__: cls for cls in (Quote, Index, OrderUpdate, PlaceFailed, Margin, Positions, VenueStatus,
                                        HistoryReply, Clock)}
type Logged = Fact | Command | Alert | Info


def format_ist(timestamp: float | None, fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    """A unix time as Indian Standard Time; empty when there is none."""
    return datetime.fromtimestamp(timestamp, IST).strftime(fmt) if timestamp is not None else ""


# Lines ------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Header:
    strategy: str
    build: str  # the MD5 of the strategy executable that started the run: only that build resumes it
    venue: str
    front: str  # the monthly expiry the run started on, and the one after
    next: str
    config: Config
    version: int = VERSION


@dataclass(frozen=True, slots=True)
class Line:
    at: float  # the engine's time
    value: Logged


def logged_line(at: float, value: Logged) -> str:
    return json.dumps({"at": at, "fact": type(value).__name__, **codec.dump(value)}) + "\n"


def input_line(event: Event) -> str:
    return json.dumps({"event": type(event).__name__, **codec.dump(event)}) + "\n"


def tagged(classes: dict[str, type], tag: str, row: dict) -> object:
    return codec.load(classes[row.pop(tag)], row)


def appender(path: Path) -> IO[str]:
    """An append-only file whose every line is flushed, so a killed run keeps everything."""
    return open(path, "a", buffering=1)


# Runs -------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class BarStep:
    """One bar the strategy was stepped with and what that step produced, live and in the shadow backtest
    (None until the shadow is computed)."""
    kind: str
    record: BarRecord
    shadow: BarRecord | None


@dataclass(frozen=True, slots=True)
class Status:
    capital: float
    last_bar: float | None
    lots: float
    halted: str | None


@dataclass(frozen=True)
class Run:
    path: Path

    @property
    def venue(self) -> str:
        return self.path.parent.parent.name

    @property
    def strategy(self) -> str:
        return self.path.parent.name

    @property
    def name(self) -> str:
        return str(self.path.relative_to(RUNS)) if self.path.is_relative_to(RUNS) else str(self.path)

    @property
    def events_file(self) -> Path:
        return self.path / "events.ndjson"

    @property
    def inputs_file(self) -> Path:
        return self.path / "inputs.ndjson"

    @property
    def shadow_file(self) -> Path:
        return self.path / "shadow.ndjson"

    @property
    def executable(self) -> Path:
        """The run's own copy of the strategy executable that started it."""
        return self.path / "strategy.exe"

    def _rows(self) -> Iterator[dict]:
        with open(self.events_file) as file:
            for text in file:
                if text.strip():
                    yield json.loads(text)

    @property
    def version(self) -> int | None:
        return next(self._rows()).get("version")

    @cached_property
    def header(self) -> Header:
        return codec.load(Header, next(self._rows()))

    def lines(self) -> Iterator[Line]:
        rows = self._rows()
        next(rows)  # the header
        for row in rows:
            at = row.pop("at")
            yield Line(at, tagged(LOGGED, "fact", row))

    def facts(self) -> list[Fact]:
        return [line.value for line in self.lines() if isinstance(line.value, FACTS)]

    def shadow_records(self) -> dict[int, BarRecord]:
        """The shadow backtest's record for each bar time; empty until it is computed."""
        if not self.shadow_file.exists():
            return {}
        with open(self.shadow_file) as file:
            rows = (json.loads(text) for text in file if text.strip())
            return {row["t"]: codec.load(BarRecord, row["shadow"]) for row in rows}

    def steps(self) -> Iterator[BarStep]:
        shadows = self.shadow_records()
        for fact in self.facts():
            if isinstance(fact, Stepped):
                yield BarStep(fact.kind, fact.record, shadows.get(fact.record.bar.timestamp))

    def status(self) -> Status:
        last_bar, units, halted = None, 0, None
        for fact in self.facts():
            match fact:
                case Stepped(record=record):
                    last_bar = record.bar.timestamp
                case Executed(units=n) | RollFilled(units=n):
                    units = n
                case Halted(reason=reason):
                    halted = reason
                case Reset():
                    halted = None
        config = self.header.config
        return Status(config.capital, last_bar, units / config.lot_size, halted)


def new(venue: str, strategy: str) -> Run:
    """A run directory not yet made: `create` makes it."""
    return Run(RUNS / venue / strategy / datetime.now(IST).strftime("%Y-%m-%d-%H%M%S"))


def create(run: Run, header: Header) -> None:
    run.path.mkdir(parents=True, exist_ok=True)
    run.events_file.write_text(json.dumps(codec.dump(header)) + "\n")


def find(venue: str | None = None, strategy: str | None = None) -> list[Run]:
    """Every run with an event log of this version, oldest first."""
    found = (Run(events.parent) for events in RUNS.glob(f"{venue or '*'}/{strategy or '*'}/*/events.ndjson"))
    return sorted((run for run in found if run.version == VERSION), key=lambda run: run.path.name)


def latest(venue: str | None = None, strategy: str | None = None) -> Run | None:
    return next(reversed(find(venue, strategy)), None)


def lock(venue: str) -> IO[str] | None:
    """The [venue] account to this process while the returned file is open, or None when another process
    has it. One live run at a time uses an account: positions are reconciled account-wide, and the
    venue cancels every open order of its strategy at the start and the end."""
    path = RUNS / venue / ".lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    file = path.open("w")
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        file.close()
        return None
    return file


def reset(run: Run) -> None:
    """Clear a halt: a resumed run trades again."""
    with appender(run.events_file) as log:
        log.write(logged_line(time.time(), Reset()))


def shadow(run: Run, command: Sequence[str | Path]) -> None:
    """The shadow backtest of a run: its logged bars and completed rollovers streamed to the strategy's
    `shadow` [command] (no costs, back-adjusted), one record per bar after the warmup, written to
    shadow.ndjson. A rollover the run stopped in counts once its retry completes, as on resume."""
    config, lines, rolled = run.header.config, [], None
    with StrategyProcess(command, shadow=True) as process:
        process.call(protocol.Hello(config.lot_size, config.capital))
        for fact in run.facts():
            match fact:
                case Stepped(kind="warmup", record=record):
                    process.call(protocol.Warmup(record.bar))
                case Stepped(record=record):
                    (shadowed,) = process.call(record.bar)
                    lines.append(json.dumps({"t": record.bar.timestamp, "shadow": codec.dump(shadowed)}) + "\n")
                case Rolled():
                    rolled = fact
                case RollFilled() if rolled is not None:
                    process.call(protocol.Roll(rolled.exit_price, rolled.entry_price))
                    rolled = None
    run.shadow_file.write_text("".join(lines))
