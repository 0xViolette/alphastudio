"""What the engine received, every event in order: enough to replay a run exactly.

It is kept in three places. Index ticks and option quotes go to the day's live tape (live/tape.py), and what a
history request fetched to the market store, since they are market data whichever run asked; the rest, the
account's events and the engine's clock, go to the run's inputs.ndjson. There each event says how many of the
day's tape rows came before it, so `Reader` puts the three back together:

    {"tape": "2026-12-14", "from": 0}           this run records that day's tape, from that row on
    {"event": "Clock", "now": ..., "tape": 12}  an event (`runs.input_line`), 12 rows into the day
    {"event": "HistoryReply", "id": ..., "fetch": "nse/nifty-options/1m/....parquet", "tape": 12}
    {"tape": "2026-12-14", "to": 19}            it stopped recording there

Recording the market never stops a run: when it fails, the operator hears of it and the run goes on."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Iterator
from datetime import datetime
from itertools import groupby
from typing import BinaryIO

import polars as pl

from live import runs, tape
from live.broker import Index, Quote
from live.engine import Clock, Event
from live.runs import IST, Run
from market import store
from market.history import HistoryReply
from market.instrument import Instrument

POSITION = re.compile(rb', "tape": (\d+)\}\n$')
STAMP = re.compile(rb'"(?:time|now)": ([-0-9.e+]+)')

CLOSES = {"time": pl.Int64, "close": pl.Float64, "fetched_at": pl.Float64}
CLOSES_SOURCE = {"what": "NIFTY 50 index one-minute closes, each file one fetch for a run's warmup or backfill",
                 "from": "Nubra PROD history (live/nubra/history.py)", "time": "start of the minute"}
CANDLES = {"time": pl.Int64, "expiry": pl.String, "strike": pl.Int64, "right": pl.String, "open": pl.Float64,
           "high": pl.Float64, "low": pl.Float64, "close": pl.Float64, "fetched_at": pl.Float64}
CANDLES_SOURCE = {"what": "NIFTY option one-minute candles, each file one fetch for a run's warmup or backfill; "
                          "an instrument without any has one row without a time",
                  "from": "Nubra PROD history (live/nubra/history.py)", "time": "start of the minute"}

say = logging.getLogger("run").info


def day_of(at: float) -> str:
    return datetime.fromtimestamp(at, IST).date().isoformat()


# History ------------------------------------------------------------------------

def _store(reply: HistoryReply, at: float) -> str | None:
    """Put what [reply] fetched in the market store: where it is, or None when it fetched nothing."""
    if bool(reply.index) == bool(reply.legs):  # a request asks for one or the other
        return None
    if reply.index:
        folder = store.folder("nse", "nifty-closes", "1m", CLOSES_SOURCE)
        frame = pl.DataFrame([(int(t), close, at) for t, close in reply.index], schema=CLOSES, orient="row")
    else:
        folder = store.folder("nse", "nifty-options", "1m", CANDLES_SOURCE)
        rows = []
        for leg, candles in reply.legs.items():
            rows += [(int(t), *leg.key(), *ohlc, at) for t, *ohlc in candles] or [
                (None, *leg.key(), None, None, None, None, at)]
        frame = pl.DataFrame(rows, schema=CANDLES, orient="row")
    path = folder / f"{datetime.fromtimestamp(at, IST):%Y-%m-%dT%H%M%S.%f}.parquet"
    store.write(frame, path)
    return str(path.relative_to(store.ROOT))


def _fetched(id: str, fetch: str) -> HistoryReply:
    """The reply `_store` put at [fetch]."""
    frame = pl.read_parquet(store.ROOT / fetch).drop("fetched_at")
    if "expiry" not in frame.columns:
        return HistoryReply(id, index=tuple(frame.iter_rows()))
    by_leg = groupby(frame.iter_rows(), key=lambda row: row[1:4])
    return HistoryReply(id, legs={
        Instrument(*key): tuple((t, *ohlc) for t, _, _, _, *ohlc in rows if t is not None) for key, rows in by_leg})


# Writing ------------------------------------------------------------------------

class InputLog:
    """Writes each event the engine receives to where it is kept."""

    def __init__(self, run: Run, notify: Callable[[str], None]):
        self.run = run
        self.notify = notify
        self.file = runs.appender(run.inputs_file)
        self.recorder: tape.Recorder | None = None
        self.now = 0.0  # the engine's latest Clock
        self.failed = ""  # the day recording failed, and was given up
        self.prod = run.venue == "prod"
        self.claim = self._recording(tape.claim) if self.prod else None  # a UAT run stops recording now

    def write(self, event: Event) -> None:
        line = None
        match event:
            case Index() | Quote():
                if self.recorder is not None:
                    self._recording(lambda: self.recorder.write(runs.input_line(event)))
                return
            case Clock(now):
                self.now = now
                self._recording(self._turn)
            case HistoryReply():
                fetch = self._recording(lambda: _store(event, self.now))
                line = fetch and json.dumps({"event": "HistoryReply", "id": event.id, "fetch": fetch}) + "\n"
        line = line or runs.input_line(event)
        if self.recorder is not None:
            line = f'{line[:-2]}, "tape": {self.recorder.row}}}\n'
        self.file.write(line)

    def _recording[T](self, step: Callable[[], T]) -> T | None:
        """Do [step] of recording the market; when it fails, stop recording for the day."""
        try:
            return step()
        except Exception as error:
            self._stop()
            self.failed = day_of(self.now)
            self.notify(f"the market is not being recorded: {error!r}")
            return None

    def _turn(self) -> None:
        """Each clock: a new day has its own tape, and a run that isn't recording starts as soon as it may, a UAT
        run only while no PROD run is up."""
        day = day_of(self.now)
        if self.failed == day:
            return
        may = self.prod or not tape.claimed()
        if self.recorder is not None and not (may and self.recorder.day == day):
            self._stop()
        if self.recorder is None and may and (recorder := tape.record(day)) is not None:
            self.recorder = recorder
            self._note("from")
            say(f"recording the market, from row {recorder.row:,} of {day}")

    def _stop(self) -> None:
        if self.recorder is not None:
            self._note("to")
            self.recorder.close()
            self.recorder = None

    def _note(self, what: str) -> None:
        self.file.write(json.dumps({"tape": self.recorder.day, what: self.recorder.row}) + "\n")

    def close(self) -> None:
        self._stop()
        self.file.close()
        if self.claim is not None:
            self.claim.close()


# Reading ------------------------------------------------------------------------

def stamp_after(file: BinaryIO, offset: int) -> tuple[int, float | None]:
    """The first whole line at or after [offset], and the first time stamped from there (None at the end)."""
    file.seek(max(offset - 1, 0))
    if offset:
        file.readline()  # the rest of the line [offset] falls in, unless it starts there
    start = file.tell()
    for line in iter(file.readline, b""):
        if match := STAMP.search(line[:200]):
            return start, float(match[1])
    return start, None


def seek(file: BinaryIO, at: float) -> int:
    """The offset of the first line stamped at or after [at]: the log is in time order."""
    file.seek(0, 2)
    low, high = 0, file.tell()
    while low < high:
        middle = (low + high) // 2
        _, stamp = stamp_after(file, middle)
        if stamp is None or stamp >= at:
            high = middle
        else:
            low = middle + 1
    return stamp_after(file, low)[0]


class Reader:
    """A run's events in the order the engine received them, each the line of JSON `runs.input_line` gives,
    read on as the logs grow. From the first Clock at or after [since], when given. History replies are
    millions of numbers few readers want: without [history] they are left out."""

    def __init__(self, run: Run, since: float | None = None, history: bool = True):
        self.file = open(run.inputs_file, "rb")
        if since is not None:
            self.file.seek(seek(self.file, since))
        self.history = history
        self.rows: tape.Rows | None = None

    def __enter__(self) -> Reader:
        return self

    def __exit__(self, *_) -> None:
        self.file.close()

    def lines(self) -> Iterator[bytes]:
        """Every event not read yet. A line still being written waits."""
        while True:
            start = self.file.tell()
            line = self.file.readline()
            if not line.endswith(b"\n"):
                self.file.seek(start)
                return
            yield from self._events(line)

    def _events(self, line: bytes) -> Iterator[bytes]:
        if line.startswith(b'{"tape"'):
            note = json.loads(line)
            if "from" in note:
                self.rows = tape.Rows(note["tape"], note["from"])
            elif self.rows is not None:
                yield from self.rows.take(note["to"])
                self.rows = None
            return
        if place := POSITION.search(line):
            row, line = int(place[1]), line[:place.start()] + b"}\n"
            if self.rows is not None:
                yield from self.rows.take(row)
            elif line.startswith(b'{"event": "Clock"'):  # reading from the middle: a Clock says where that is
                self.rows = tape.Rows(day_of(json.loads(line)["now"]), row)
        if line.startswith(b'{"event": "HistoryReply"'):
            if not self.history:
                return
            reply = json.loads(line)
            if "fetch" in reply:
                line = runs.input_line(_fetched(reply["id"], reply["fetch"])).encode()
        yield line


def events(run: Run) -> Iterator[Event]:
    """Every event [run]'s engine received, in order."""
    with Reader(run) as reader:
        for line in reader.lines():
            yield runs.tagged(runs.EVENTS, "event", json.loads(line))
