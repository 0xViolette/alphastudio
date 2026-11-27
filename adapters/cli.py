"""The `live` console command: runs a strategy's live engine with its broker
adapter, the way `analytics` runs backtests.

    uv run live record                        record market data, no trading
    uv run live paper --strategy baseline     trade live data against a simulated venue
    uv run live paper --strategy baseline --venue uat   send the orders to Nubra UAT
    uv run live parity --strategy baseline FILE   live vs backtest decisions on a recording
    uv run live reset --strategy baseline     clear a halt
    uv run live warmup                        build warmup bars ahead of time

record and paper log in to Nubra PROD for market data (the first login asks
for an OTP) and start the OCaml engine, which connects back over a Unix
socket. A fresh paper run first warms the strategy up on the last few
sessions of Nubra history. With --replay FILE they play a recorded ticks file instead of
Nubra, sped up by --speed. Runs keep their state under live/: the event log
and the day's recorded ticks. A UAT paper run also logs in to Nubra UAT
(its own token store) and keeps its state under live/paper-uat/.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from analytics.backtest import ROOT, available_strategies

LIVE = ROOT / "live"
RECORDER = "baseline"  # record mode trades nothing; any strategy binary serves


def engine(strategy, *args):
    return ["dune", "exec", f"research/strategies/{strategy}.exe", "--", "live", *args]


def replayed(path, speed):
    """A recording's wire lines, paced by their times when [speed] is set."""
    previous = None
    with open(path) as f:
        for line in f:
            at = json.loads(line).get("time")
            if speed and at is not None:
                if previous is not None and at > previous:
                    time.sleep((at - previous) / speed)
                previous = at
            yield line.rstrip("\n")


VENUE_COMMANDS = ("place", "cancel", "check_margin", "request_positions")


def serve(server, lines, venue=None):
    """Send [lines] to the engine that connects to [server]. What it sends
    back goes to [venue] when it is a venue command, and is printed otherwise."""
    conn, _ = server.accept()
    reader = conn.makefile("r")

    def read():
        for line in reader:
            message = json.loads(line) if line.startswith("{") else {}
            if venue is not None and message.get("type") in VENUE_COMMANDS:
                venue.handle(message)
            else:
                print("engine:", line.strip(), file=sys.stderr)

    threading.Thread(target=read, daemon=True).start()
    try:
        for line in lines:
            conn.sendall((line + "\n").encode())  # unbuffered: live data can't wait
        conn.shutdown(socket.SHUT_WR)  # the reader thread still holds the socket
    except (BrokenPipeError, ConnectionResetError):
        pass


def run(args, strategy, mode, directory, uat=False):
    directory.mkdir(parents=True, exist_ok=True)
    fresh = not (directory / "events.ndjson").exists()
    warmup = getattr(args, "warmup", None)
    feed = venue = None
    if uat and args.replay:
        raise SystemExit("a UAT paper run needs live data; --replay is for the simulated venue")
    if args.replay:
        lines = replayed(args.replay, args.speed)
    else:
        from adapters.nubra.adapter import Feed, login

        client = login(args.home)
        feed = Feed(client, args.width)
        lines = feed.lines()
        sessions = getattr(args, "warmup_sessions", 0)
        if fresh and warmup is None and sessions > 0:
            from adapters.nubra.warmup import fetch_bars, write

            warmup = str(directory / "warmup.ndjson")
            write(fetch_bars(client, feed.front, sessions), warmup)
        if uat:
            from adapters.nubra.venue import Venue, tag_of

            venue = Venue(login(args.home, uat=True), feed.out, tag_of(strategy), check_funds=False)
            venue.start()
    extra = ["--warmup", str(Path(warmup).resolve())] if warmup and fresh else []
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "adapter.sock")
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(path)
        server.listen(1)
        threading.Thread(target=serve, args=(server, lines, venue), daemon=True).start()
        try:
            return subprocess.call(engine(strategy, mode, "--socket", path, "--dir", str(directory), *extra), cwd=ROOT)
        except KeyboardInterrupt:
            return 130
        finally:
            if feed is not None:
                feed.close()
            if venue is not None:
                venue.close()


def record(args):
    return run(args, RECORDER, "--record-only", LIVE / "record")


def paper_dir(args):
    return LIVE / ("paper-uat" if args.venue == "uat" else "paper") / args.strategy


def paper(args):
    mode = "--paper-uat" if args.venue == "uat" else "--paper-sim"
    return run(args, args.strategy, mode, paper_dir(args), uat=args.venue == "uat")


def warmup(args):
    from adapters.nubra.adapter import Feed, login
    from adapters.nubra.warmup import fetch_bars, write

    client = login(args.home)
    front = args.front or Feed(client, 0).front
    bars = fetch_bars(client, front, args.sessions)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    write(bars, args.out)
    print(f"wrote {len(bars)} bars to {args.out}; start with: uv run live paper --strategy S --warmup {args.out}")
    return 0


def parity(args):
    return subprocess.call(engine(args.strategy, "--parity", str(Path(args.ticks).resolve())), cwd=ROOT)


def reset(args):
    return subprocess.call(engine(args.strategy, "--reset", "--dir", str(paper_dir(args))), cwd=ROOT)


def add_home(parser):
    parser.add_argument("--home", default=str(ROOT / "nubra"), help="directory with the Nubra .env and token stores")


def add_feed(parser):
    add_home(parser)
    parser.add_argument("--width", type=int, default=5, help="strikes either side of the ATM to quote")
    parser.add_argument("--replay", metavar="FILE", help="play a recorded ticks file instead of Nubra")
    parser.add_argument("--speed", type=float, default=0.0, help="replay this many times faster than recorded")


def add_strategy(parser):
    parser.add_argument("--strategy", required=True, choices=available_strategies())


def add_venue(parser):
    parser.add_argument("--venue", choices=("sim", "uat"), default="sim",
                        help="sim: fills simulated at live quotes; uat: orders go to Nubra UAT")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="live", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    sub = commands.add_parser("record")
    add_feed(sub)
    sub.set_defaults(run=record)

    sub = commands.add_parser("paper")
    add_strategy(sub)
    sub.add_argument("--warmup-sessions", type=int, default=8,
                     help="sessions of Nubra history to warm a fresh run up on (0: none)")
    sub.add_argument("--warmup", metavar="FILE", help="warm a fresh run up on these bars instead")
    add_venue(sub)
    add_feed(sub)
    sub.set_defaults(run=paper)

    sub = commands.add_parser("parity")
    add_strategy(sub)
    sub.add_argument("ticks")
    sub.set_defaults(run=parity)

    sub = commands.add_parser("warmup", help="fetch warmup bars from Nubra history into a file")
    add_home(sub)
    sub.add_argument("--sessions", type=int, default=8)
    sub.add_argument("--front", help="front monthly expiry YYYYMMDD (default: from the instrument master)")
    sub.add_argument("--out", default=str(LIVE / "warmup.ndjson"))
    sub.set_defaults(run=warmup)

    sub = commands.add_parser("reset")
    add_strategy(sub)
    add_venue(sub)
    sub.set_defaults(run=reset)

    args = parser.parse_args(argv)
    sys.exit(args.run(args))


if __name__ == "__main__":
    main()
