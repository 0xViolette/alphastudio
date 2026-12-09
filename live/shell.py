"""The imperative shell around the engine: one queue and one loop.

The feed and the venue put their events on the queue from their own threads.
The loop takes them one at a time, with a `Clock` event every 0.25 s, steps
each through the engine (which calls the strategy process), and carries out
its effects in order: a fact, command, alert or note goes to the event log,
an alert to the operator, and a command to the feed or venue. What the venue
or feed answers by returning a value (a margin check, the positions, history)
is stepped through at once, before the next effect, the order
`simulated.drive` shows. Nothing here decides anything.

A fresh run writes its header and starts with the account check and the
warmup. A resumed run rebuilds the engine from its log and replays the
strategy conversation into a new strategy process, refusing to go on unless
every reply is the logged one."""

from __future__ import annotations

import queue
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import replace

from live import engine, runs
from live.broker import (Cancel, CheckMargin, Feed, FetchHistory, Margin, Market, Place, PlaceFailed, Reconnect,
                         RequestOrder, RequestPositions, Subscribe, Venue)
from live.engine import Alert, Config, Event, Info, Record, Refuse, State
from live.facts import Halted, Stepped
from live.protocol import ProtocolError
from live.runs import Header, Run
from live.strategy import StrategyDied, StrategyProcess
from market import calendar as cal
from market.history import HistoryReply

CLOCK_PERIOD = 0.25


class Refused(Exception):
    """The run can't start, or a resume can't go on."""


def notify(text: str) -> None:
    """The operator hears of it now: stderr and a macOS notification."""
    print(text, file=sys.stderr, flush=True)
    script = f'display notification "{text.replace(chr(34), chr(39))}" with title "rheo-live"'
    subprocess.run(["osascript", "-e", script], capture_output=True)


def say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def close_all(*closers: Callable[[], object]) -> None:
    """Call each; one that fails doesn't stop the rest, and the operator hears of it: an order may still
    be open at the venue."""
    for close in closers:
        try:
            close()
        except Exception as error:
            notify(f"closing failed: {error!r}")


def roll_schedule(header: Header, market: Market) -> tuple[cal.Roll, ...]:
    return cal.schedule(header.config.rolls, header.front, [header.next, *market.expiries])


class Shell:
    def __init__(self, run: Run, state: State, process: StrategyProcess, feed: Feed, venue: Venue,
                 notify: Callable[[str], None] = notify):
        self.run, self.state, self.process, self.feed, self.venue = run, state, process, feed, venue
        self.notify = notify
        self.queue: queue.Queue[Event] = queue.Queue()
        self.log = runs.appender(run.events_file)
        self.inputs = runs.appender(run.inputs_file)

    @classmethod
    def fresh(cls, run: Run, process: StrategyProcess, feed: Feed, venue: Venue, config: Config, build: str,
              **kwargs) -> Shell:
        """A new run in [run]'s directory, with the broker's lot size and tick."""
        market = feed.market()
        front, next_, *_ = cal.monthly(market.expiries)
        config = replace(config, lot_size=market.lot_size, tick=market.tick)
        header = Header(run.strategy, build, run.venue, front, next_, config)
        runs.create(run, header)
        process.call(engine.hello(config))
        state = engine.create(config, front, roll_schedule(header, market))
        say(f"fresh run {run.name}, capital {config.capital:,.0f}")
        return cls(run, engine.start(state, fresh=True), process, feed, venue, **kwargs)

    @classmethod
    def resume(cls, run: Run, process: StrategyProcess, feed: Feed, venue: Venue, **kwargs) -> Shell:
        """The run rebuilt from its log; the strategy process told everything it was told before."""
        header, facts = run.header, run.facts()
        state = engine.restore(header.config, header.front, roll_schedule(header, feed.market()),
                               [line.value for line in run.lines()])
        process.call(engine.hello(header.config))
        for n, (value, logged) in enumerate(engine.conversation(facts)):
            if (reply := process.call(value)) != logged:
                raise Refused(f"resume: the strategy's reply to input {n} differs from the log: {reply} ≠ {logged}")
        say(f"resumed {run.name}" + (f", halted: {state.halted}" if state.halted else ""))
        return cls(run, engine.start(state, fresh=False), process, feed, venue, **kwargs)

    # The loop ---------------------------------------------------------------

    def start(self) -> None:
        self.feed.start(self.queue.put)
        self.venue.start(self.queue.put)

    def loop(self, clock: Callable[[], float] = time.time) -> None:
        """Until interrupted, or the strategy process ends."""
        next_tick = clock()
        while True:
            now = clock()
            if now >= next_tick:
                next_tick = now + CLOCK_PERIOD
                self.deliver(engine.Clock(now))
                continue
            try:
                event = self.queue.get(timeout=next_tick - now)
            except queue.Empty:
                continue
            self.deliver(event)

    def pump(self) -> None:
        """Everything queued so far."""
        while not self.queue.empty():
            self.deliver(self.queue.get())

    def close(self) -> None:
        close_all(self.feed.close, self.venue.close, self.process.close, self.log.close, self.inputs.close)

    # One event --------------------------------------------------------------

    def deliver(self, event: Event) -> None:
        self.inputs.write(runs.input_line(event))
        try:
            self.state, effects = engine.run(self.state, event, self.process.call)
        except (StrategyDied, ProtocolError) as error:  # a reply of the wrong shape: the process can't be trusted
            self.process.kill()
            reason = f"the strategy process failed: {error}"
            self.write(Halted(reason))
            self.notify(f"halted: {reason}")
            raise StrategyDied(reason) from error
        for effect in effects:
            self.perform(effect)

    def write(self, value: runs.Logged) -> None:
        self.log.write(runs.logged_line(self.state.now, value))

    def perform(self, effect: engine.Effect) -> None:
        match effect:
            case Record(fact):
                self.write(fact)
                if isinstance(fact, Stepped) and fact.kind != "warmup":
                    b = fact.record.bar
                    say(f"{cal.show(b.timestamp)} {fact.kind} bar {b.open:.2f} {b.high:.2f} {b.low:.2f} "
                        f"{b.close:.2f}, {len(fact.record.fills)} fills")
                return
            case Refuse(reason):
                raise Refused(reason)
        self.write(effect)
        match effect:
            case Alert(text):
                self.notify(text)
            case Info(text):
                say(text)
            case Subscribe(instruments):
                self.answer(lambda: self.feed.subscribe(instruments), None)
            case Reconnect():
                self.answer(self.feed.reconnect, None)
            case FetchHistory(request):
                self.deliver(self.answer(lambda: self.feed.history(request), HistoryReply(request.id)))
            case Place(id=id):
                try:
                    self.venue.place(effect)
                except Exception as error:
                    say(f"place {id} failed: {error!r}")
                    self.deliver(PlaceFailed(id, repr(error)))
            case Cancel(id):
                self.answer(lambda: self.venue.cancel(id), None)  # unconfirmed, the OMS gives up and halts
            case CheckMargin(id=id):
                self.deliver(Margin(id, self.answer(lambda: self.venue.margin_ok(effect), False)))
            case RequestOrder(id):
                self.answer(lambda: self.venue.request_order(id), None)  # its answer comes as an order update
            case RequestPositions():
                if (positions := self.answer(self.venue.positions, None)) is not None:
                    self.deliver(positions)

    def answer[T](self, call: Callable[[], T], failed: T) -> T:
        """A broker call's answer, or [failed] when it raises: one bad call must not stop the run."""
        try:
            return call()
        except Exception as error:
            say(f"broker call failed: {error!r}")
            return failed
