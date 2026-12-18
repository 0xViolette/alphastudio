"""What a run says of itself while it runs: `status.json` in its directory, written about once a second.

A run that has crashed, hung or been killed can't say so, but its status stops changing, which the watchdog
(live/watchdog.py) and `uv run live status` can see. It only tells: nothing is ever restored from it."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass

from live import codec
from live.engine import State
from live.runs import Run
from market.instrument import Pair

EVERY = 1.0  # seconds between writes


@dataclass(frozen=True, slots=True)
class Status:
    at: float  # this machine's time
    pid: int
    running: bool  # False once the run has stopped in order
    held: Pair | None
    units: int
    halted: str | None
    quoted_at: float | None  # the latest quote or index

    @property
    def position(self) -> str:
        if self.held is None or not self.units:
            return "flat"
        return f"{'long' if self.units > 0 else 'short'} {abs(self.units)} of {self.held.strike} {self.held.expiry}"


def of(state: State, running: bool) -> Status:
    times = [touch.time for touch in state.book.touches.values()]
    quoted = max([*times, state.book.index_time], default=None)
    return Status(time.time(), os.getpid(), running, state.held, state.units, state.halted,
                  None if quoted is None or quoted < 0 else quoted)


def write(run: Run, status: Status) -> None:
    """Whole or not at all. The run must not stop for it, so a disk that refuses is left to the watchdog."""
    try:
        written = run.status_file.with_suffix(".part")
        written.write_text(json.dumps(codec.dump(status)))
        written.replace(run.status_file)
    except OSError:
        pass


def read(run: Run) -> Status | None:
    try:
        return codec.load(Status, json.loads(run.status_file.read_text()))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True
