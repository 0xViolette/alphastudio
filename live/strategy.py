"""The strategy process: a strategy executable in `serve` (or `shadow`) mode,
called in lockstep over its stdin and stdout (docs/protocol/strategy.md). The only
Python that touches its pipes. Its stderr is logged a line at a time by a
thread that drains it to the end whatever happens, so the process never
blocks on it. It runs in a session of its own, so Ctrl-C or a closed terminal
reaches only the run, which stops it by closing its input: it never dies
first and looks failed."""

from __future__ import annotations

import logging
import subprocess
import threading
from collections.abc import Iterable, Sequence
from pathlib import Path

from live import protocol


class StrategyDied(Exception):
    """The strategy process ended during a run (1 is an exception in the strategy, 2 a broken protocol rule),
    or its reply broke the protocol, which ends it: a stray print to stdout, say."""


def _log_lines(stream: Iterable[str]) -> None:
    log = logging.getLogger("strategy")
    for line in stream:
        try:
            log.warning(line.rstrip("\n"))
        except Exception:  # never stop draining: a full pipe would freeze the strategy
            pass


class StrategyProcess:
    def __init__(self, command: Sequence[str | Path], *, shadow: bool = False):
        """Start [command], e.g. `[".../chandelier.exe", "serve"]`."""
        self.shadow = shadow
        self._process = subprocess.Popen([str(c) for c in command], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, text=True, errors="replace", bufsize=1,
                                         start_new_session=True)
        self._stderr = threading.Thread(target=_log_lines, args=(self._process.stderr,), daemon=True)
        self._stderr.start()

    def call(self, value: protocol.Input) -> list[protocol.Output]:
        """Send one input and read its one reply line."""
        assert self._process.stdin and self._process.stdout
        try:
            self._process.stdin.write(protocol.encode(value, shadow=self.shadow) + "\n")
            self._process.stdin.flush()
        except BrokenPipeError:
            pass  # it has ended; the read below says how
        line = self._process.stdout.readline()
        if not line:
            raise StrategyDied(f"the strategy process exited with {self._process.wait()}")
        try:
            return protocol.decode(line)
        except protocol.ProtocolError as error:
            self.kill()
            raise StrategyDied(f"the strategy process replied {line.strip()[:200]!r}: {error}") from error

    def kill(self) -> None:
        self._process.kill()

    def close(self) -> int:
        """End the process (it exits 0 at the end of its input) and return its exit code."""
        if self._process.stdin and not self._process.stdin.closed:
            self._process.stdin.close()
        code = self._process.wait()
        self._stderr.join(timeout=1.0)  # the last of what it wrote
        for stream in (self._process.stdout, self._process.stderr):
            if stream:
                stream.close()
        return code

    def __enter__(self) -> StrategyProcess:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
