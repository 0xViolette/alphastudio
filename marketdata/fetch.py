"""Downloading from a broker, in a way that can end at any moment and carry on.

There is no bookmark. What is left is worked out at every start: the batches wanted, less the files that are recorded
and intact, less the answers in a batch's `.partial` file. An answer is saved there as it arrives, a line each. Once a
batch has them all, its file is written whole, then recorded in catalogue/fetches/<broker>.ndjson, and then the partial
file goes; a process that dies between any two of these leaves what the next needs to do the same again.

An answer without data and an error are different things: only an answer is ever saved. The limits a broker sets are
counted on disk, so a restart can't exceed them either."""

from __future__ import annotations

import fcntl
import json
import math
import os
import shutil
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import BinaryIO, Protocol

import polars as pl

from market.calendar import date
from marketdata import files
from marketdata.contracts import Contract

ROOM = 10 << 30  # bytes of disk that stay free
WAITS = (2.0, 15.0, 60.0)  # seconds before each new try of a failed question
SILENCE = 5  # questions in a row without an answer: the broker or the network is down
BREACHES = 2  # limit errors in a day that end it; Fyers blocks an account for the day after more than 3
MINUTE = 60.0
BARS = tuple(name for name in files.SCHEMA if name not in files.CONTRACT)

type Answer = dict[Contract, pl.DataFrame]  # the bars of each contract that has any, prices in paise


class Stop(Exception):
    """The download ends here. Running it again carries on."""


class Failed(Exception):
    """No answer: a timeout, a server error, or something that isn't the expected data."""


class Limited(Exception):
    """The broker says its limit was passed."""


class Unknown(Exception):
    """The broker doesn't know one of the contracts, and so answers for none of those asked for with it."""


class LoggedOut(Exception):
    """The broker wants a new login."""


@dataclass(frozen=True, slots=True)
class Ask:
    """One question to a broker."""
    name: str  # its own within the batch, and the same in every run
    contracts: tuple[Contract, ...]
    since: float = 0.0
    until: float = 0.0
    symbols: tuple[str, ...] = ()  # the broker's names of the contracts
    bar: int = 60  # seconds


def halves(ask: Ask) -> tuple[Ask, Ask]:
    middle = len(ask.contracts) // 2
    return (replace(ask, contracts=ask.contracts[:middle], symbols=ask.symbols[:middle]),
            replace(ask, contracts=ask.contracts[middle:], symbols=ask.symbols[middle:]))


@dataclass(frozen=True, slots=True)
class Batch:
    """The questions whose answers make one file."""
    path: str  # below the store's root
    asks: tuple[Ask, ...]
    about: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Limits:
    """What is asked of a broker at most, kept below what it allows."""
    second: int
    minute: int
    day: int
    workers: int


class Source(Protocol):
    name: str
    limits: Limits

    def fetch(self, ask: Ask) -> Answer:
        """Raises Failed, Unknown, Limited or LoggedOut when there is no answer."""

    def login(self) -> None: ...


@dataclass(slots=True)
class Report:
    files: int = 0
    rows: int = 0
    failed: list[str] = field(default_factory=list)  # questions still without an answer, and why


# Lines on disk --------------------------------------------------------------------

def lines(path: Path) -> Iterator[tuple[dict, int]]:
    """The whole lines of [path], one at a time as they can be large, each with where it ends in bytes. What follows
    the last is a line its writer died in."""
    if not path.exists():
        return
    end = 0
    with path.open("rb") as file:
        for line in file:
            try:
                found = json.loads(line)
            except ValueError:
                return
            if not line.endswith(b"\n"):
                return
            end += len(line)
            yield found, end


@contextmanager
def appending(path: Path) -> Iterator[Callable[[dict], None]]:
    """A function that adds a line to [path] and has it on the disk when it returns. A torn last line goes first."""
    path.parent.mkdir(parents=True, exist_ok=True)
    whole = 0
    for _, whole in lines(path):
        pass
    with path.open("ab") as file:
        file.truncate(whole)

        def add(line: dict) -> None:
            file.write(json.dumps(line, separators=(",", ":")).encode() + b"\n")
            file.flush()
            os.fsync(file.fileno())

        yield add


def forget(partial: Path) -> None:
    partial.unlink(missing_ok=True)


@contextmanager
def alone(root: Path, broker: str) -> Iterator[None]:
    """The only download from [broker] while inside. Raises Stop when there is another."""
    path = root / "catalogue" / "locks" / broker
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop(f"a download from {broker} is already running") from None
        yield


# Pacing ---------------------------------------------------------------------------

class Pace:
    """Lets questions through within [limits]. The day's count and its limit errors are kept in [path]."""

    def __init__(self, limits: Limits, path: Path, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], object] = time.sleep):
        self.limits, self.path, self.clock, self.sleep = limits, path, clock, sleep
        self.lock, self.sent = threading.Lock(), deque(maxlen=limits.minute)
        try:
            kept = json.loads(path.read_text())
        except (FileNotFoundError, ValueError):
            kept = {"day": "", "used": 0, "breaches": 0, "last": -MINUTE}
        self.day, self.used, self.breaches = kept["day"], kept["used"], kept["breaches"]
        self.earliest = kept["last"] + MINUTE  # the last process may have used up its minute

    def turn(self) -> None:
        """Returns when the next question may be asked, and counts it."""
        with self.lock:
            self._new_day()
            if self.used >= self.limits.day:
                raise Stop(f"the day's {self.limits.day:,} questions are used up; run it again tomorrow")
            free = self.earliest
            if len(self.sent) == self.limits.minute:
                free = max(free, self.sent[0] + MINUTE * 1.001)
            if (wait := free - self.clock()) > 0:
                self.sleep(wait)
            now = self.clock()
            self.sent.append(now)
            self.earliest = now + 1.001 / self.limits.second
            self.used += 1
            self._keep(now)

    def breached(self) -> None:
        """The broker said a limit was passed: wait a minute, or stop when it has said so before today."""
        with self.lock:
            self._new_day()
            self.breaches += 1
            now = self.clock()
            self.earliest = now + MINUTE
            self._keep(now)
            if self.breaches >= BREACHES:
                raise Stop("the broker reported its limit passed for the second time today; run it again tomorrow")

    def _new_day(self) -> None:
        if (today := date(self.clock())) != self.day:
            self.day, self.used, self.breaches = today, 0, 0

    def _keep(self, now: float) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".new")
        part.write_text(json.dumps({"day": self.day, "used": self.used, "breaches": self.breaches, "last": now}))
        part.replace(self.path)


# Progress -------------------------------------------------------------------------

@dataclass(slots=True)
class Progress:
    files: int = 0
    saved: int = 0
    questions: int = 0
    answered: int = 0
    empty: int = 0  # contracts in the saved files the broker had nothing for


def progress(root: Path, broker: str, batches: Iterable[Batch]) -> Progress:
    """How far the [batches] are, by what is on the disk. Files are not read, so damage goes unseen here."""
    records, now = recorded(root, broker), Progress()
    for batch in batches:
        now.files += 1
        now.questions += len(batch.asks)
        if record := records.get(batch.path):
            now.saved += 1
            now.answered += len(batch.asks)
            now.empty += len(record["empty"])
        elif (partial := partial_of(root, batch)).exists():
            now.answered += len({line["ask"] for line, _ in lines(partial)} & {ask.name for ask in batch.asks})
    return now


def record_path(root: Path, broker: str) -> Path:
    return root / "catalogue" / "fetches" / f"{broker}.ndjson"


def recorded(root: Path, broker: str) -> dict[str, dict]:
    """The latest record of each finished file, by its path."""
    return {line["file"]: line for line, _ in lines(record_path(root, broker))}


def partial_of(root: Path, batch: Batch) -> Path:
    return (root / batch.path).with_suffix(".partial")


# Downloading ----------------------------------------------------------------------

class Downloader:
    def __init__(self, source: Source, root: Path, *, waits: Sequence[float] = WAITS, room: int = ROOM,
                 sleep: Callable[[float], object] | None = None, ends: float = math.inf,
                 clock: Callable[[], float] = time.time):
        """Asks nothing after the time [ends]."""
        self.source, self.root, self.waits, self.room, self.ends, self.clock = source, root, waits, room, ends, clock
        self.halt = threading.Event()  # set: no new questions
        self.sleep = sleep or self.halt.wait
        self.record = record_path(root, source.name)
        self.silence = 0

    def records(self) -> dict[str, dict]:
        return recorded(self.root, self.source.name)

    def run(self, batches: Iterable[Batch]) -> Report:
        """Fetch the [batches] that aren't there yet. Raises Stop when it can't go on for now."""
        report = Report()
        with alone(self.root, self.source.name):
            pace = Pace(self.source.limits, self.root / "catalogue" / "pace" / f"{self.source.name}.json",
                        sleep=self.sleep)
            records = self.records()
            for batch in batches:
                if self._done(batch, records.get(batch.path)):
                    continue
                if shutil.disk_usage(self.root).free < self.room:
                    raise Stop(f"less than {self.room >> 30} GB of disk is free")
                if failed := self._ask_all(batch, pace):
                    report.failed += failed
                    continue
                report.rows += self._finish(batch)
                report.files += 1
        return report

    def _partial(self, batch: Batch) -> Path:
        return partial_of(self.root, batch)

    def _done(self, batch: Batch, record: dict | None) -> bool:
        """Whether [batch] has its file, recorded and intact. A damaged one is set aside, never deleted."""
        path = self.root / batch.path
        if record is None:
            return False
        if files.intact(path, record["sha256"]):
            if self._partial(batch).exists():
                forget(self._partial(batch))
            return True
        if path.exists():
            path.replace(path.with_name(f"{path.name}.damaged-{int(time.time())}"))
        return False

    def _ask_all(self, batch: Batch, pace: Pace) -> list[str]:
        """Get [batch]'s partial file to hold every answer; the questions that stay without one, and why."""
        before = None
        while True:
            answered = {line["ask"] for line, _ in lines(self._partial(batch))}
            left = [ask for ask in batch.asks if ask.name not in answered]
            try:
                return self._ask(left, self._partial(batch), pace)
            except LoggedOut as error:
                if before == len(left):
                    raise Stop(f"{self.source.name} still wants a login after one: {error}") from error
                before = len(left)
                self.source.login()

    def _ask(self, asks: Sequence[Ask], partial: Path, pace: Pace) -> list[str]:
        """Ask [asks], several at a time, saving each answer; those that failed, and why."""
        waiting, lock, failed, ends = iter(asks), threading.Lock(), [], []
        self.halt.clear()

        def work() -> None:
            while not self.halt.is_set():
                with lock:
                    ask = next(waiting, None)
                if ask is None:
                    return
                try:
                    answer = self._answer(ask, pace)
                    if answer is None:
                        return
                    line = {"ask": ask.name, "at": time.time(),
                            "answer": [[contract, bars.to_dict(as_series=False)] for contract, bars in answer.items()]}
                    with lock:
                        add(line)
                        self.silence = 0
                except Failed as error:
                    with lock:
                        failed.append(f"{ask.name}: {error}")
                        self.silence += 1
                        if self.silence >= SILENCE:
                            ends.append(Stop(f"{self.source.name} does not answer: {error}"))
                            self.halt.set()
                except (Stop, LoggedOut) as error:
                    ends.append(error)
                    self.halt.set()
                except BaseException:
                    self.halt.set()
                    raise

        with appending(partial) as add, ThreadPoolExecutor(self.source.limits.workers) as pool:
            try:
                workers = [pool.submit(work) for _ in range(min(self.source.limits.workers, len(asks)))]
                for worker in workers:
                    worker.result()
            finally:  # a Ctrl-C too: the questions being asked are still saved
                self.halt.set()
        if ends:
            raise next((end for end in ends if isinstance(end, Stop)), ends[0])
        return failed

    def _answer(self, ask: Ask, pace: Pace) -> Answer | None:
        """The answer to [ask], tried again after an error; None when told to halt first."""
        waits = iter(self.waits)
        while True:
            if self.clock() >= self.ends:
                raise Stop("the time it was given is up; run it again to carry on")
            pace.turn()
            if self.halt.is_set():
                return None
            try:
                return self.source.fetch(ask)
            except Unknown:
                if len(ask.contracts) == 1:
                    return {}
                answers = [self._answer(half, pace) for half in halves(ask)]
                return None if None in answers else answers[0] | answers[1]
            except Limited:
                pace.breached()
            except Failed:
                if (wait := next(waits, None)) is None:
                    raise
                self.sleep(wait)

    def _finish(self, batch: Batch) -> int:
        """[batch]'s file from its answers, then its record, then the partial file goes; the file's rows. The answers
        are read again a few at a time, as all of them can be more than the memory holds."""
        asked = dict.fromkeys(contract for ask in batch.asks for contract in ask.contracts)
        filled, given, rows, different = set(), 0, 0, 0

        def pieces() -> Iterator[pl.DataFrame]:
            nonlocal given, rows, different
            starts, start = {}, 0
            for line, end in lines(self._partial(batch)):
                starts[line["ask"]], start = start, end
            with self._partial(batch).open("rb") as file:
                for asks in together(batch.asks):
                    every = pl.concat(table(answer_at(file, starts[ask.name])) for ask in asks)
                    piece = every.unique([*files.CONTRACT, "time"], keep="last", maintain_order=True)
                    given, rows, different = given + every.height, rows + piece.height, different + every.unique().height
                    filled.update(Contract(*row) for row in piece.select(*files.CONTRACT).unique().iter_rows())
                    yield piece

        path = self.root / batch.path
        checksum = files.write(pieces(), path, {**batch.about, "from": self.source.name})
        with appending(self.record) as add:
            add({"file": batch.path, "at": time.time(), "asked": len(asked), "rows": rows,
                 "empty": [str(contract) for contract in asked if contract not in filled],
                 "repeated": given - rows, "conflicting": different - rows,
                 "bytes": path.stat().st_size, "sha256": checksum})
        forget(self._partial(batch))
        return rows


def together(asks: Iterable[Ask]) -> Iterator[list[Ask]]:
    """The [asks] in order of their contracts, those about the same ones in one group."""
    group, last = [], None
    for ask in sorted(asks, key=lambda ask: min(map(files.order, ask.contracts))):
        if group and min(map(files.order, ask.contracts)) > last:
            yield group
            group, last = [], None
        group.append(ask)
        end = max(map(files.order, ask.contracts))
        last = end if last is None else max(last, end)
    if group:
        yield group


def answer_at(file: BinaryIO, start: int) -> list:
    file.seek(start)
    return json.loads(file.readline())["answer"]


def table(answer: list) -> pl.DataFrame:
    """A saved answer, (contract, bars) for each contract that had any, in the files' columns."""
    parts = [pl.DataFrame(schema=files.SCHEMA)]
    for contract, bars in answer:
        rows = pl.DataFrame(bars, schema={name: files.SCHEMA[name] for name in bars})
        identity = {name: pl.lit(value, files.SCHEMA[name]) for name, value in zip(files.CONTRACT, contract)}
        absent = {name: pl.lit(None, files.SCHEMA[name]) for name in BARS if name not in bars}
        parts.append(rows.with_columns(**identity, **absent).select(*files.SCHEMA))
    return pl.concat(parts)
