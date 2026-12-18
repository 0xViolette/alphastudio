"""The watchdog: on a scripted clock, and on a real process that is frozen and killed."""

import signal
import subprocess
import sys
import time
import unittest
from dataclasses import replace
from datetime import datetime
from unittest import mock

from live import runs, status, watchdog
from live.engine import Config
from live.fixtures import RunsTestCase
from live.runs import IST, Header
from live.status import Status
from market.bars import BarRules
from market.instrument import Pair

NOON = datetime(2026, 12, 18, 12, tzinfo=IST).timestamp()
PID = 4242


class WatchdogTest(RunsTestCase):
    def setUp(self):
        super().setUp()
        self.run = runs.Run(runs.RUNS / "prod" / "chandelier" / "2026-12-18-090000")
        runs.create(self.run, Header("chandelier", "b", "prod", "20261229", "20270125", Config()))

    def say(self, at, running=True, pid=PID, units=-65):
        status.write(self.run, Status(at, pid, running, Pair("20261229", 25800) if units else None, units, None, at))

    def watch(self, looks, start=NOON):
        """[looks]: before each look 5 s apart, what happens; returns what was told. None: the process ends."""
        told, now, living, script = [], start, True, iter(looks)

        def sleep(seconds):
            nonlocal now, living
            now += seconds
            happens = next(script)
            if happens is None:
                living = False
            elif happens:
                happens(now)

        watchdog.watch(self.run, PID, told.append, sleep, lambda: now, lambda pid: living)
        return told

    def test_a_run_that_stops_in_order_is_never_told_of(self):
        self.assertEqual(self.watch([self.say] * 3 + [lambda at: self.say(at, running=False), None]), [])

    def test_a_run_that_dies_is_told_of_with_its_position(self):
        (told,) = self.watch([self.say, None])
        self.assertIn("DIED: short 65 of 25800", told)
        self.assertIn("live trade --strategy chandelier", told)

    def test_a_run_that_stands_still_is_told_of_once_and_again_when_it_answers(self):
        told = self.watch([self.say] + [False] * 30 + [self.say, self.say, lambda at: self.say(at, False), None])
        self.assertEqual(len(told), 2)
        self.assertIn("stood still for 40 s: short 65", told[0])
        self.assertIn("answering again", told[1])

    def test_one_stale_look_is_the_machine_waking(self):
        self.assertEqual(self.watch([lambda at: self.say(at - 3600), self.say, lambda at: self.say(at, False), None]), [])

    def test_a_run_standing_still_after_the_close_holds_nothing_up(self):
        evening = datetime(2026, 12, 18, 18, tzinfo=IST).timestamp()
        self.assertEqual(self.watch([self.say] + [False] * 30 + [lambda at: self.say(at, False), None], evening), [])

    def test_a_start_that_never_ran_is_not_a_death(self):
        self.say(NOON - 60_000, pid=PID + 1)  # yesterday's process, killed
        self.assertEqual(self.watch([False, False, None]), [])

    def test_a_status_half_written_is_no_status(self):
        self.run.status_file.write_text('{"at": 1')
        self.assertIsNone(status.read(self.run))

    def test_a_real_process_frozen_then_killed(self):
        runs.create(self.run, Header("chandelier", "b", "prod", "20261229", "20270125",
                                     replace(Config(), bars=BarRules(session=None))))  # always in session
        code = ("import os, sys, time; from pathlib import Path; from live import status; from live.runs import Run\n"
                "while True:\n"
                " now = status.Status(time.time(), os.getpid(), True, None, 0, None, None)\n"
                " status.write(Run(Path(sys.argv[1])), now); time.sleep(0.05)")
        process = subprocess.Popen([sys.executable, "-c", code, str(self.run.path)], cwd=runs.ROOT)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        deadline = time.monotonic() + 20
        while status.read(self.run) is None and time.monotonic() < deadline:
            time.sleep(0.05)
        told, looks = [], 0

        def sleep(_):
            nonlocal looks
            looks += 1
            if looks == 2:
                process.send_signal(signal.SIGSTOP)
            elif looks == 10:
                process.send_signal(signal.SIGCONT)
            elif looks == 14:
                process.kill()
                process.wait()
            time.sleep(0.3)

        with mock.patch.object(watchdog, "STALE", 1.0):
            watchdog.watch(self.run, process.pid, told.append, sleep)
        self.assertEqual([text.split(":")[0].split(" for")[0] for text in told],
                         ["the run has stood still", "the run is answering again", "the run DIED"])


if __name__ == "__main__":
    unittest.main()
