"""Replay a recorded live session through the engine against the simulated venue, optionally making exit
orders fail: left unfilled, or rejected, for their first N seconds. The recorded venue replies are dropped;
the simulated venue answers instead. Usage: .venv/bin/python research/analysis/replay_failing_exits.py RUN_DIR"""

import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from live import engine, inputs, oms  # noqa: E402
from live.broker import (Cancel, Index, OrderUpdate, Place, Quote, RequestOrder, VenueStatus)  # noqa: E402
from live.engine import Alert, Clock, Record  # noqa: E402
from live.facts import Executed, Halted  # noqa: E402
from live.runs import Run  # noqa: E402
from live.simulated import SimulatedVenue, drive  # noqa: E402
from live.strategy import StrategyProcess  # noqa: E402
from market import calendar as cal  # noqa: E402
from market.history import HistoryReply  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
KEPT = (Quote, Index, Clock, HistoryReply, VenueStatus)
hhmmss = lambda t: datetime.fromtimestamp(t, IST).strftime("%H:%M:%S")  # noqa: E731


@dataclass
class Faulty:
    """The simulated venue, except that a closing basket's orders fail ([mode]) for [lasts] seconds from
    its first order: held unfilled until cancelled, or rejected at once."""
    inner: SimulatedVenue
    mode: str | None = None
    lasts: float = 0.0
    started: dict = field(default_factory=dict)
    held: dict = field(default_factory=dict)
    failed: Counter = field(default_factory=Counter)
    placed_at: list = field(default_factory=list)

    def observe(self, event):
        self.inner, replies = self.inner.observe(event)
        return self, replies

    def _past(self, leg):
        touch = self.inner.book.executable(leg.instrument, leg.side)
        return leg.limit - touch if leg.side.sign > 0 else touch - leg.limit

    def _closing(self, place):
        return any(self.inner.positions.get(leg.instrument, 0) * leg.side.sign < 0 for leg in place.legs)

    def command(self, command):
        if isinstance(command, Place):
            self.placed_at.append(self.inner.now)
        if isinstance(command, Place) and self.mode == "aggressor" and self._closing(command):
            # rejects a limit more than 15 points past the touch; leaves the rest unfilled for [lasts]
            if any(self._past(leg) > 15 for leg in command.legs):
                self.failed["rejected"] += 1
                return self, [OrderUpdate(command.id, (), closed=True, rejected=True, reason="aggressor limit")]
            first = self.started.setdefault(oms.basket_of(command.id), self.inner.now)
            if self.inner.now - first < self.lasts:
                self.failed["unfilled"] += 1
                self.held[command.id] = command
                return self, []
        elif isinstance(command, Place) and self.mode and self._closing(command):
            first = self.started.setdefault(oms.basket_of(command.id), self.inner.now)
            if self.inner.now - first < self.lasts:
                self.failed[self.mode] += 1
                if self.mode == "rejected":
                    return self, [OrderUpdate(command.id, (), closed=True, rejected=True, reason="RMS: injected")]
                self.held[command.id] = command
                return self, []
        if isinstance(command, Cancel) and command.id in self.held:
            del self.held[command.id]
            return self, [OrderUpdate(command.id, (), closed=True)]
        if isinstance(command, RequestOrder) and command.id in self.held:
            return self, [OrderUpdate(command.id, (), closed=False)]
        self.inner, replies = self.inner.command(command)
        return self, replies


def load_events(run: Run) -> list:
    return [event for event in inputs.events(run) if isinstance(event, KEPT)]


def replay(run: Run, events: list, executable: Path, mode: str | None, lasts: float) -> None:
    header = run.header
    config = header.config
    process = StrategyProcess([str(executable), "serve"])
    try:
        process.call(engine.hello(config))
        state = engine.start(engine.create(config, header.front, cal.schedule(config.rolls, header.front,
                                                                              [header.next])), fresh=True)
        venue = Faulty(SimulatedVenue(), mode, lasts)
        started = time.time()
        state, venue, effects = drive(state, events, venue, process.call)
    finally:
        process.close()
    close = datetime.fromtimestamp(venue.inner.now, IST).replace(hour=15, minute=30, second=0,
                                                                microsecond=0).timestamp()
    places = [e for e in effects if isinstance(e, Place)]
    executed = [e.fact for e in effects if isinstance(e, Record) and isinstance(e.fact, Executed)]
    halts = [e.fact.reason for e in effects if isinstance(e, Record) and isinstance(e.fact, Halted)]
    alerts = Counter(e.text.split(" on ")[0] for e in effects if isinstance(e, Alert))
    venue_units = {i: q for i, q in venue.inner.positions.items() if q}
    label = f"{executable.stem}, exits {mode or 'normal'}" + (f" for {lasts:g} s" if mode else "")
    print(f"\n== {label}  ({time.time() - started:.0f} s to replay)")
    for f in executed:
        for fill in f.fills:
            print(f"  {fill.id:<6} {fill.side.value:<4} {fill.lots:g} lot at {fill.price:9.2f}"
                  f" (trigger {fill.trigger_price:.2f})  -> units {f.units}")
    late = sum(t >= close for t in venue.placed_at)
    print(f"  orders placed {len(places)}, at or after 15:30: {late}, injected failures {dict(venue.failed)}")
    print(f"  halts: {halts or 'none'}")
    for text, n in alerts.items():
        print(f"  alert x{n}: {text}")
    print(f"  end: engine units {state.units} held {state.held}; venue {venue_units}; executing "
          f"{not isinstance(state.execution, engine.Idle)}")
    legs = sorted(venue_units.values())
    ok = (state.units == 0 and not venue_units) or (legs == sorted([state.units, -state.units]))
    print(f"  venue agrees with the book: {ok}")


if __name__ == "__main__":
    run = Run(Path(sys.argv[1]).resolve())
    t = time.time()
    events = load_events(run)
    print(f"{len(events)} events from {run.inputs_file.name} in {time.time() - t:.0f} s")
    builds = ROOT / "_build/default/strategies"
    flip = builds / "demo_flip.exe"
    scenarios = [(run.executable, None, 0), (flip, None, 0), (flip, "unfilled", 20), (flip, "rejected", 20),
                 (flip, "unfilled", 180), (flip, "aggressor", 60), (flip, "rejected", 900)]
    for executable, mode, lasts in scenarios:
        replay(run, events, executable, mode, lasts)
