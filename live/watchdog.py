"""Watches a run from outside, and tells you when it can't: `python -m live.watchdog RUN_DIR PID`.

`live trade` and `live paper` start one beside themselves. Stops live only inside the run (ADR 0003), so a run
that has died or stands still holds its position with nothing guarding it. The watchdog raises a macOS
notification when the run's process is gone without having stopped in order, and, in session, when its
status.json is older than [STALE]. It tells once until the run answers again, touches nothing at the broker,
and ends with the run. It has a session of its own, so closing the Terminal doesn't end it first."""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from live import runs, shell, status
from live.runs import Run
from market.calendar import in_session

CHECK = 5.0  # seconds between looks
STALE = 30.0  # seconds without a word before it counts as standing still


def tell(run: Run, text: str) -> None:
    with open(run.console_file, "a") as console:
        console.write(f"{runs.format_ist(time.time())}.000 watchdog: {text}\n")
    shell.show(shell.notification(text))


def watch(run: Run, pid: int, tell: Callable[[str], None], sleep: Callable[[float], None] = time.sleep,
          clock: Callable[[], float] = time.time, alive: Callable[[int], bool] = status.alive) -> None:
    """Until [pid] ends. Two stale looks in a row count, not one: after the machine has slept, the first look
    can come before the run has written again."""
    missed, told = 0, False
    while True:
        sleep(CHECK)
        living = alive(pid)  # before the status, which a run stopping in order writes last
        now = status.read(run)
        ours = now if now is not None and now.pid == pid else None  # not an earlier process's
        if not living:
            if ours is not None and ours.running:
                tell(f"the run DIED: {ours.position}, and no stop is watched. Start it again: live {_command(run)}")
            return
        if ours is None or not ours.running:
            continue
        if clock() - ours.at <= STALE:
            if told:
                tell("the run is answering again")
            missed, told = 0, False
            continue
        missed += 1
        if missed >= 2 and not told and in_session(run.session(), clock()):
            tell(f"the run has stood still for {clock() - ours.at:.0f} s: {ours.position}, and no stop is watched")
            told = True


def _command(run: Run) -> str:
    return f"{'trade' if run.venue == 'prod' else 'paper'} --strategy {run.strategy}"


def beside(run: Run, pid: int) -> None:
    """Start one for the run in process [pid]."""
    subprocess.Popen([sys.executable, "-m", "live.watchdog", str(run.path), str(pid)], start_new_session=True,
                     cwd=runs.ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    watched = Run(Path(sys.argv[1]))
    watch(watched, int(sys.argv[2]), lambda text: tell(watched, text))
