"""The strategy process: a strategy executable in `serve` (or `shadow`) mode,
called in lockstep over its stdin and stdout (protocol/strategy.md). The only
Python that touches its pipes. Its stderr is passed through. It runs in a
session of its own, so Ctrl-C or a closed terminal reaches only the run,
which stops it by closing its input: it never dies first and looks failed."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path

from live import protocol


class StrategyDied(Exception):
    """The strategy process ended during a run (1 is an exception in the strategy, 2 a broken protocol rule),
    or its reply broke the protocol, which ends it: a stray print to stdout, say."""


class StrategyProcess:
    def __init__(self, command: Sequence[str | Path], *, shadow: bool = False):
        """Start [command], e.g. `[".../chandelier.exe", "serve"]`."""
        self.shadow = shadow
        self._process = subprocess.Popen([str(c) for c in command], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         text=True, bufsize=1, start_new_session=True)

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
        if self._process.stdout:
            self._process.stdout.close()
        return code

    def __enter__(self) -> StrategyProcess:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
