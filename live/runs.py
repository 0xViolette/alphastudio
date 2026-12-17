"""Run directories, `runs/<venue>/<strategy>/<started-at>/`, and their logs
(docs/protocol/events.md, version 4). Directories are never renamed.

The event log is a header, then one line per thing the run did, in order:
every fact the engine recorded, and every command, alert and note it gave. A
resume rebuilds the engine from its facts, and every view (the report, the
monitor, the wizard) reads it through here. The input log and the live tape
hold every event the engine received (live/inputs.py). What can be worked out
from a run, such as its shadow backtest, is cached outside the repository."""

from __future__ import annotations

import fcntl
import json
import logging
import os
import time
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from pathlib import Path
from typing import IO
from zoneinfo import ZoneInfo

from live import codec, protocol
from live.broker import (Cancel, CheckMargin, FetchHistory, Index, Margin, OrderUpdate, Place, PlaceFailed, Positions,
                         Quote, Reconnect, ReconnectVenue, RequestOrder, RequestPositions, Subscribe, VenueStatus)
from live.engine import Alert, Clock, Command, Config, Event, Info
from live.facts import (Executed, Fact, Halted, OrderClosed, Reset, Rolled, RollFilled, RollPlanned, SessionChanged,
                        Stepped, Triggered)
from live.protocol import BarRecord
from live.strategy import StrategyProcess
from market.calendar import Session
from market.history import HistoryReply
from workspace import ROOT

VERSION = 4
RUNS = ROOT / "runs"
CACHE = Path(os.environ.get("ALPHASTUDIO_CACHE_DIR") or Path.home() / ".cache" / "alphastudio").expanduser() / "live"
IST = ZoneInfo("Asia/Kolkata")

FACTS = (Stepped, Triggered, Executed, RollPlanned, SessionChanged, Rolled, RollFilled, OrderClosed, Halted, Reset)
LOGGED = {cls.__name__: cls for cls in (*FACTS, Place, Cancel, CheckMargin, RequestOrder, RequestPositions, Subscribe,
                                        FetchHistory, Reconnect, ReconnectVenue, Alert, Info)}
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


def facts(values: Iterable[Logged]) -> list[Fact]:
    return [value for value in values if isinstance(value, FACTS)]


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


class Damaged(Exception):
    """A run's event log doesn't begin with a header: its first write was cut short, or it was edited."""


_sessions: dict[Path, tuple[int, Session | None]] = {}  # a run's hours, by its path, with its log's size then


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
    def console_file(self) -> Path:
        """What the run said, with times: everything it logged, and after a hangup all it wrote."""
        return self.path / "console.log"

    @property
    def status_file(self) -> Path:
        """What the run last said of itself (live/status.py)."""
        return self.path / "status.json"

    @property
    def cache(self) -> Path:
        """Where what is worked out from the run is kept, to be worked out again when it is gone."""
        return CACHE / self.venue / self.strategy / self.path.name

    @property
    def shadow_file(self) -> Path:
        return self.cache / "shadow.ndjson"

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
        try:
            return next(self._rows()).get("version")
        except (StopIteration, ValueError, AttributeError) as error:
            raise Damaged(f"{self.name}: its event log can't be read: {self.events_file}") from error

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
        return facts(line.value for line in self.lines())

    def session(self) -> Session | None:
        """The market's hours as the run keeps them now: the latest it took on resuming, or its header's. Read
        again only when the log has grown: the monitor asks once a day of the run."""
        size = self.events_file.stat().st_size
        if (known := _sessions.get(self.path)) is None or known[0] != size:
            changed = [fact.session for fact in self.facts() if isinstance(fact, SessionChanged)]
            _sessions[self.path] = known = size, changed[-1] if changed else self.header.config.bars.session
        return known[1]

    def shadow_records(self) -> dict[int, BarRecord]:
        """The shadow backtest's record for each bar time; empty until it is computed."""
        if not self.shadow_file.exists():
            return {}
        with open(self.shadow_file) as file:
            rows = (json.loads(text) for text in file if text.strip())
            return {row["t"]: codec.load(BarRecord, row["shadow"]) for row in rows}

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


def _logged(venue: str | None, strategy: str | None) -> list[Run]:
    """Every run with an event log, readable or not, oldest first."""
    found = (Run(events.parent) for events in RUNS.glob(f"{venue or '*'}/{strategy or '*'}/*/events.ndjson"))
    return sorted(found, key=lambda run: run.path.name)


_named: set[Path] = set()  # the damaged runs already warned of: a view looks for runs again and again


def find(venue: str | None = None, strategy: str | None = None) -> list[Run]:
    """Every run with an event log of this version, oldest first. A damaged one is named and left out."""
    runs = []
    for run in _logged(venue, strategy):
        try:
            if run.version == VERSION:
                runs.append(run)
        except Damaged as damaged:
            if run.path not in _named:
                _named.add(run.path)
                logging.getLogger("run").warning(f"left out {damaged}")
    return runs


def latest(venue: str | None = None, strategy: str | None = None) -> Run | None:
    """The newest run of this version. Raises [Damaged] when a newer one can't be read: it may hold a
    position, so nothing may carry on from the run before it."""
    return next((run for run in reversed(_logged(venue, strategy)) if run.version == VERSION), None)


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


def steps(values: Iterable[Logged], shadows: dict[int, BarRecord]) -> list[BarStep]:
    """The bars in a run's log beside the [shadows] of the same bars."""
    return [BarStep(value.kind, value.record, shadows.get(value.record.bar.timestamp))
            for value in values if isinstance(value, Stepped)]


def shadow(run: Run, values: Iterable[Logged], command: Sequence[str | Path]) -> None:
    """The shadow backtest of a run: the bars and completed rollovers of its log, [values], streamed to the
    strategy's `shadow` [command] (no costs, back-adjusted), one record per bar after the warmup, written to
    its cache. A rollover the run stopped in counts once its retry completes, as on resume."""
    config, lines, rolled = run.header.config, [], None
    with StrategyProcess(command, shadow=True) as process:
        process.call(protocol.Hello(config.lot_size, config.capital))
        for fact in facts(values):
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
    run.cache.mkdir(parents=True, exist_ok=True)
    written = run.shadow_file.with_suffix(".part")
    written.write_text("".join(lines))
    written.replace(run.shadow_file)
