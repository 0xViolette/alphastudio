"""What a live run says, and where: one logging setup for the Terminal and the run's console.log.

Every line carries the IST time, `09:15:02.418 venue: placed ...` on the Terminal and the date in front of it
in console.log, since a run goes on for days. Our loggers (run, venue, feed, strategy) say everything; the
others, the Nubra SDK's, only their warnings and errors, and urllib3 also each new HTTPS connection. A login
token in a line (the SDK's errors quote the socket's address, token and all) is written as <token>."""

from __future__ import annotations

import logging
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path

IST = 19800  # seconds east of UTC, all year
OURS = ("run", "venue", "feed", "strategy")
TOKEN = re.compile(r"eyJ[\w-]+(\.[\w-]+)*")  # a JSON web token


class _Format(logging.Formatter):
    converter = staticmethod(lambda seconds: time.gmtime(seconds + IST))

    def __init__(self, date: str):
        super().__init__("%(asctime)s.%(msecs)03d %(name)s: %(message)s", date)

    def format(self, record: logging.LogRecord) -> str:
        return TOKEN.sub("<token>", super().format(record))


_terminal = logging.StreamHandler(sys.stderr)
_terminal.setFormatter(_Format("%H:%M:%S"))


def setup() -> None:
    """Log to the Terminal: every line of ours, the others' warnings and up."""
    root = logging.getLogger()
    root.setLevel(logging.WARNING)
    root.addHandler(_terminal)
    for name in OURS:
        logging.getLogger(name).setLevel(logging.INFO)
    pool = logging.getLogger("urllib3.connectionpool")
    pool.setLevel(logging.DEBUG)
    pool.addFilter(_new_connection)


def _new_connection(record: logging.LogRecord) -> bool:
    """Only urllib3's lines that say a request had to open a new connection: an order sent on a new one waits
    a few hundred ms longer."""
    return record.levelno > logging.DEBUG or record.msg.startswith(("Starting new", "Resetting dropped"))


def record(path: Path) -> Callable[[], None]:
    """Also write every line to [path], appending; returns what stops that."""
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(_Format("%Y-%m-%d %H:%M:%S"))
    logging.getLogger().addHandler(handler)

    def stop() -> None:
        logging.getLogger().removeHandler(handler)
        handler.close()
    return stop


def terminal_gone() -> None:
    """The Terminal has closed and stderr now goes to console.log, which has these lines already."""
    logging.getLogger().removeHandler(_terminal)
