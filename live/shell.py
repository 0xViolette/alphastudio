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

import logging
import math
import queue
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import replace

from live import engine, inputs, runs, status
from live.broker import (Cancel, CheckMargin, Feed, FetchHistory, Margin, Market, Place, PlaceFailed, Reconnect,
                         ReconnectVenue, RequestOrder, RequestPositions, Subscribe, Venue)
from live.engine import Alert, Config, Event, Info, Record, Refuse, State
from live.facts import Halted, Rolled, RollPlanned, SessionChanged, Stepped
from live.protocol import ProtocolError
from live.runs import Header, Run
from live.strategy import StrategyDied, StrategyProcess
from market import calendar as cal
from market.history import HistoryReply

CLOCK_PERIOD = 0.25


class Refused(Exception):
    """The run can't start, or a resume can't go on."""


NOTIFICATION_TIMEOUT = 30.0  # seconds before a notification still not shown is given up


def notification(text: str) -> list[str]:
    """The command that shows [text] as a macOS notification. The script takes the text as its argument,
    so nothing in it (a quote, a backslash) can break the script."""
    script = ["on run argv", 'display notification (item 1 of argv) with title "rheo-live"', "end run"]
    return ["osascript", *(part for line in script for part in ("-e", line)), text]


def show(command: list[str]) -> None:
    try:
        subprocess.run(command, capture_output=True, timeout=NOTIFICATION_TIMEOUT)
    except subprocess.TimeoutExpired:
        pass


def notify(text: str) -> None:
    """The operator hears of it now: a log line, and a macOS notification shown on a thread of its own, since
    the loop must never wait for one (on 11 Dec one took 34 s, and the run stood still)."""
    logging.getLogger("run").warning(text)
    threading.Thread(target=show, args=(notification(text),), daemon=True).start()


say = logging.getLogger("run").info  # what the run tells the operator: the Terminal and console.log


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
        self.inputs = inputs.InputLog(run, notify)
        self.said_at = -math.inf  # when the status was last written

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
        header, lines = run.header, list(run.lines())
        logged_values = [line.value for line in lines]
        roll_times = {line.value.expiry: line.at for line in lines if isinstance(line.value, Rolled)}
        state = engine.restore(header.config, header.front, roll_schedule(header, feed.market()), logged_values,
                               roll_times)
        process.call(engine.hello(header.config))
        for n, (value, logged) in enumerate(engine.conversation(runs.facts(logged_values))):
            if (reply := process.call(value)) != logged:
                raise Refused(f"resume: the strategy's reply to input {n} differs from the log: {reply} ≠ {logged}")
        say(f"resumed {run.name}" + (f", halted: {state.halted}" if state.halted else ""))
        shell = cls(run, engine.start(state, fresh=False), process, feed, venue, **kwargs)
        shell.keep_hours(time.time())
        return shell

    def keep_hours(self, now: float) -> None:
        """Before the start: a run whose hours are out of date takes the market's (F&O to 15:40 from 3 Aug
        2026, to 15:45 from 7 Dec), logged so every later resume keeps them."""
        session = self.state.config.bars.session
        if session is None or session == cal.NSE:
            return
        changed = SessionChanged(cal.NSE)
        self.state = engine.change_session(self.state, changed)
        self.log.write(runs.logged_line(now, changed))
        changes = ", ".join(f"to {cal.show(cal.at(day, close))[-5:]} from {cal.date_of_day(day)}"
                            for day, close in cal.NSE.f_and_o)
        say(f"the market's hours changed: F&O now trades past the cash close, {changes}")

    def plan_roll(self, planned: RollPlanned, now: float) -> None:
        """Before the start: when the next rollover is, as the operator said."""
        self.state = engine.plan_roll(self.state, planned)
        self.log.write(runs.logged_line(now, planned))
        say(f"the rollover to {planned.expiry} is at {cal.show(planned.time)}")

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
                if now - self.said_at >= status.EVERY:
                    self.said_at = now
                    status.write(self.run, status.of(self.state, running=True))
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
        if self.said_at > -math.inf:
            status.write(self.run, status.of(self.state, running=False))

    # One event --------------------------------------------------------------

    def deliver(self, event: Event) -> None:
        self.inputs.write(event)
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
            case ReconnectVenue():
                self.answer(self.venue.reconnect, None)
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
