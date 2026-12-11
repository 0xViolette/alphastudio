"""A download can end at any moment and carry on: nothing lost, nothing asked for twice, no error taken for an answer."""

import json
import os
import random
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import polars as pl

from marketdata import fetch, files
from marketdata.contracts import Contract
from marketdata.fetch import Ask, Batch, Downloader, Failed, Limited, Limits, LoggedOut, Pace, Stop, Unknown

FAST = Limits(second=100_000, minute=1_000_000, day=1_000_000, workers=4)
START = 1797394200


def contract(expiry: int, n: int) -> Contract:
    return Contract("NIFTY", f"2026120{expiry}", 2_500_000 + 5_000 * (n // 2), "CE" if n % 2 else "PE")


def batches(expiries: int = 3, contracts: int = 12) -> list[Batch]:
    return [Batch(f"nse/options/1m/fake/by-expiry/NIFTY/2026120{e}.parquet",
                  tuple(Ask(str(contract(e, n)), (contract(e, n),)) for n in range(contracts)), {"source": "fake"})
            for e in range(1, expiries + 1)]


class FakeBroker:
    """Answers each contract with minutes made from its name. Every fifth has none, and some asks go wrong first."""
    name, limits = "fake", FAST

    def __init__(self, asked: Path, trouble: dict[str, list[Exception]] | None = None, delay: float = 0.0,
                 unknown: Contract | None = None):
        self.asked, self.trouble, self.delay, self.logins, self.unknown = asked, trouble or {}, delay, 0, unknown

    def fetch(self, ask: Ask) -> dict[Contract, pl.DataFrame]:
        with self.asked.open("a") as log:
            log.write(ask.name + "\n")
        time.sleep(self.delay)
        if errors := self.trouble.get(ask.name):
            raise errors.pop(0)
        if self.unknown in ask.contracts:
            raise Unknown(self.unknown)
        return {c: self.minutes(c) for c in ask.contracts if self.has(c)}

    def login(self) -> None:
        self.logins += 1

    @staticmethod
    def has(c: Contract) -> bool:
        return (c.strike // 5_000 + (c.right == "CE")) % 5 != 0

    @staticmethod
    def minutes(c: Contract) -> pl.DataFrame:
        base = c.strike // 100 % 977
        return pl.DataFrame({"time": [START + 60 * m for m in range(20)], "open": [base + m for m in range(20)],
                             "high": [base + m + 9 for m in range(20)], "low": [base + m - 9 for m in range(20)],
                             "close": [base + m + 1 for m in range(20)], "volume": [75 * m for m in range(20)],
                             "oi": [m if m % 3 else None for m in range(20)]})


class Crash(BaseException):
    """The process dies here: nothing after it runs."""


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.asked = self.root / "asked.log"

    def downloader(self, broker: FakeBroker | None = None, **options) -> Downloader:
        waits = {"waits": (0, 0, 0), "sleep": lambda _: None} | options
        return Downloader(broker or FakeBroker(self.asked), self.root, **waits)

    def rows(self) -> dict[str, pl.DataFrame]:
        return {b.path: pl.read_parquet(self.root / b.path) for b in batches()}

    def questions(self) -> list[str]:
        return self.asked.read_text().splitlines() if self.asked.exists() else []

    def unbroken(self) -> dict[str, pl.DataFrame]:
        with tempfile.TemporaryDirectory() as other:
            root = Path(other)
            Downloader(FakeBroker(root / "asked.log"), root).run(batches())
            return {b.path: pl.read_parquet(root / b.path) for b in batches()}

    def assert_whole(self):
        for path, rows in self.unbroken().items():
            self.assertTrue(self.rows()[path].equals(rows), path)
        self.assertEqual(list(self.root.rglob("*.partial")) + list(self.root.rglob("*.part")), [])


class Downloading(Folder):
    def test_every_answer_ends_up_in_its_file_and_the_record(self):
        report = self.downloader().run(batches())
        self.assertEqual((report.files, report.failed), (3, []))
        rows = pl.read_parquet(self.root / batches()[0].path)
        first = contract(1, 1)
        mine = rows.filter(pl.col("strike") == first.strike, pl.col("right") == first.right)
        self.assertEqual(mine["close"].to_list(), FakeBroker.minutes(first)["close"].to_list())
        record = self.downloader().records()[batches()[0].path]
        self.assertEqual((record["asked"], record["rows"]), (12, rows.height))
        self.assertTrue(files.intact(self.root / batches()[0].path, record["sha256"]))

    def test_a_finished_file_is_not_asked_for_again(self):
        self.downloader().run(batches())
        asked = len(self.questions())
        self.assertEqual(self.downloader().run(batches()).files, 0)
        self.assertEqual(len(self.questions()), asked)

    def test_a_damaged_file_is_set_aside_and_fetched_again(self):
        self.downloader().run(batches())
        path = self.root / batches()[1].path
        path.chmod(0o644)
        path.write_bytes(path.read_bytes()[:-50])
        self.downloader().run(batches())
        self.assertEqual(len(list(path.parent.glob("*.damaged*"))), 1)
        self.assert_whole()

    def test_an_empty_answer_is_recorded_as_empty(self):
        self.downloader().run(batches())
        record = self.downloader().records()[batches()[0].path]
        self.assertEqual(record["empty"], [str(contract(1, n)) for n in range(12) if not FakeBroker.has(contract(1, n))])

    def test_the_same_minute_answered_twice_is_kept_once(self):
        whole = Batch("nse/options/1m/fake/by-expiry/NIFTY/20261201.parquet",
                      (Ask("early", (contract(1, 1),)), Ask("late", (contract(1, 1),))), {})
        self.assertEqual(self.downloader().run([whole]).files, 1)
        self.assertEqual(self.downloader().records()[whole.path]["repeated"], 20)
        self.assertEqual(pl.read_parquet(self.root / whole.path).height, 20)

    def test_two_different_answers_for_a_minute_are_counted(self):
        whole = Batch("nse/options/1m/fake/by-expiry/NIFTY/20261201.parquet",
                      (Ask("early", (contract(1, 1),)), Ask("late", (contract(1, 1),))), {})
        broker = FakeBroker(self.asked)
        minutes = broker.minutes
        broker.minutes = lambda c: minutes(c).with_columns(close=pl.when(pl.col("time") == START).then(
            len(self.questions())).otherwise("close"))
        broker.limits = Limits(100_000, 1_000_000, 1_000_000, workers=1)
        self.downloader(broker).run([whole])
        self.assertEqual(self.downloader().records()[whole.path]["conflicting"], 1)
        self.assertEqual(pl.read_parquet(self.root / whole.path)["close"][0], 2)  # the later one

    def test_it_stops_before_the_disk_is_full(self):
        with self.assertRaisesRegex(Stop, "disk"):
            self.downloader(room=1 << 60).run(batches())
        self.assertEqual(self.questions(), [])

    def test_a_second_downloader_of_the_same_broker_is_refused(self):
        with fetch.alone(self.root, "fake"), self.assertRaisesRegex(Stop, "already"):
            self.downloader().run(batches())


class Grouping(unittest.TestCase):
    def test_questions_that_share_a_contract_are_finished_together_and_the_rest_apart_in_order(self):
        a, b, c, d = (Contract("NIFTY", "20261229", strike, "CE") for strike in (1, 2, 3, 4))
        asks = [Ask("d", (d,)), Ask("bc", (b, c)), Ask("a2", (a,)), Ask("a1", (a,)), Ask("c", (c,)), Ask("index", (Contract("NIFTY"),))]
        self.assertEqual([[ask.name for ask in group] for group in fetch.together(asks)], [["index"], ["a2", "a1"], ["bc", "c"], ["d"]])


class Trouble(Folder):
    name = str(contract(2, 3))

    def test_it_ends_at_the_time_it_was_given_and_keeps_what_it_has(self):
        now = iter(range(1_000_000))
        with self.assertRaisesRegex(Stop, "time"):
            Downloader(FakeBroker(self.asked), self.root, waits=(0, 0, 0), room=0, ends=20, clock=lambda: next(now)).run(batches())
        before = len(self.questions())
        self.assertTrue(0 < before < 36)
        self.downloader().run(batches())
        self.assertEqual(len(self.questions()), 36)
        self.assert_whole()

    def test_a_passing_error_is_tried_again(self):
        report = self.downloader(FakeBroker(self.asked, {self.name: [Failed("timeout"), Failed("502")]})).run(batches())
        self.assertEqual(report.failed, [])
        self.assert_whole()

    def test_an_error_that_stays_is_never_saved_as_an_empty_answer(self):
        report = self.downloader(FakeBroker(self.asked, {self.name: [Failed("502")] * 4})).run(batches())
        self.assertEqual((report.files, report.failed), (2, [f"{self.name}: 502"]))
        self.assertFalse((self.root / batches()[1].path).exists())
        before = len(self.questions())
        self.assertEqual(self.downloader().run(batches()).files, 1)
        self.assertEqual(self.questions()[before:], [self.name])  # only what was missing
        self.assert_whole()

    def test_when_nothing_answers_any_more_it_stops(self):
        names = [ask.name for batch in batches() for ask in batch.asks]
        broker = FakeBroker(self.asked, {name: [Failed("no network")] * 99 for name in names})
        with self.assertRaisesRegex(Stop, "no network"):
            self.downloader(broker).run(batches())
        self.assertLess(len(set(self.questions())), len(names))
        self.downloader().run(batches())
        self.assert_whole()

    def test_a_contract_the_broker_does_not_know_costs_the_others_asked_with_it_nothing(self):
        together = [Batch(b.path, (Ask("all", tuple(ask.contracts[0] for ask in b.asks)),), b.about) for b in batches(1)]
        unknown = contract(1, 7)
        report = self.downloader(FakeBroker(self.asked, unknown=unknown)).run(together)
        self.assertEqual((report.files, report.failed), (1, []))
        rows = pl.read_parquet(self.root / together[0].path)
        found = {Contract(*row) for row in rows.select(*files.CONTRACT).unique().iter_rows()}
        self.assertEqual(found, {contract(1, n) for n in range(12) if FakeBroker.has(contract(1, n))} - {unknown})
        record = self.downloader().records()[together[0].path]
        self.assertIn(str(unknown), record["empty"])

    def test_an_expired_login_is_renewed_and_the_download_carries_on(self):
        broker = FakeBroker(self.asked, {self.name: [LoggedOut("token")]})
        self.assertEqual(self.downloader(broker).run(batches()).failed, [])
        self.assertEqual(broker.logins, 1)
        self.assert_whole()

    def test_a_login_that_does_not_help_stops_it(self):
        broker = FakeBroker(self.asked, {self.name: [LoggedOut("token")] * 99})
        with self.assertRaisesRegex(Stop, "log"):
            self.downloader(broker).run(batches())

    def test_a_second_limit_error_in_a_day_stops_it(self):
        one = FakeBroker(self.asked, {self.name: [Limited("429")]})
        self.assertEqual(self.downloader(one).run(batches()[:2]).failed, [])
        other = FakeBroker(self.asked, {str(contract(3, 3)): [Limited("429")]})  # a new process remembers the first
        with self.assertRaisesRegex(Stop, "limit"):
            self.downloader(other).run(batches())


class Progressing(Folder):
    def test_what_is_done_and_left_is_read_from_the_disk(self):
        self.assertEqual(fetch.progress(self.root, "fake", batches()), fetch.Progress(files=3, questions=36))
        self.downloader(FakeBroker(self.asked, {str(contract(2, 3)): [Failed("502")] * 4})).run(batches())
        now = fetch.progress(self.root, "fake", batches())
        self.assertEqual((now.files, now.saved, now.questions, now.answered), (3, 2, 36, 35))
        self.assertEqual(now.empty, sum(not FakeBroker.has(contract(e, n)) for e in (1, 3) for n in range(12)))

    def test_answers_to_questions_no_longer_asked_do_not_count(self):
        self.downloader(FakeBroker(self.asked, {str(contract(2, 3)): [Failed("502")] * 4})).run(batches())
        fewer = [Batch(b.path, b.asks[:2], b.about) for b in batches()]
        self.assertEqual(fetch.progress(self.root, "fake", fewer).answered, 6)


class Dying(Folder):
    """The process dies at a known point; another starts on what it left."""

    def die(self, target, attribute: str, before: bool, on: int = 1):
        original, calls = getattr(target, attribute), []

        def dying(*args, **kwargs):
            calls.append(args)
            if len(calls) == on and before:
                raise Crash
            result = original(*args, **kwargs)
            if len(calls) == on:
                raise Crash
            return result

        with mock.patch.object(target, attribute, dying), self.assertRaises(Crash):
            self.downloader().run(batches())

    def carry_on(self, saved_asks: int):
        self.assertEqual(self.downloader().run(batches()).failed, [])
        self.assert_whole()
        self.assertEqual(len(self.questions()), saved_asks)

    def test_before_the_file_is_written(self):
        self.die(files, "write", before=True)
        self.carry_on(36)

    def test_after_the_file_and_before_its_record(self):
        self.die(files, "write", before=False)
        self.carry_on(36)

    def test_after_its_record_and_before_the_partial_file_goes(self):
        self.die(fetch, "forget", before=True)
        self.assertEqual(len(self.downloader().records()), 1)
        self.carry_on(36)

    def test_after_the_partial_file_is_gone(self):
        self.die(fetch, "forget", before=False)
        self.carry_on(36)

    def test_halfway_through_a_line_of_the_partial_file(self):
        self.die(files, "write", before=True)
        partial = next(self.root.rglob("*.partial"))
        partial.write_bytes(partial.read_bytes()[:-40])
        self.carry_on(37)  # the torn answer once more

    def test_halfway_through_a_line_of_the_record(self):
        self.downloader().run(batches()[:2])
        record = self.root / "catalogue" / "fetches" / "fake.ndjson"
        record.write_bytes(record.read_bytes()[:-30])
        self.downloader().run(batches())
        self.assertEqual(sorted(self.downloader().records()), [b.path for b in batches()])
        self.assert_whole()


class Killed(Folder):
    def test_killed_at_random_moments_it_ends_with_the_same_rows_and_asks_no_saved_question_twice(self):
        dice, kills = random.Random(7), 0
        for _ in range(60):
            saved, before = self.saved(), len(self.questions())
            child = subprocess.Popen([sys.executable, "-m", "marketdata.test_fetch", "child", str(self.root)])
            # Counted in questions, not in seconds, so that a busy computer makes no difference.
            enough = before + dice.randint(1, 7)
            while len(self.questions()) < enough and child.poll() is None:
                time.sleep(0.001)
            time.sleep(dice.uniform(0.0, 0.03))  # some of them while a file is being finished
            finished = child.poll() is not None
            child.send_signal(signal.SIGKILL)
            code = child.wait()
            self.assertEqual(saved & set(self.questions()[before:]), set())
            if finished or code == 0:
                self.assertEqual(code, 0)
                break
            kills += 1
        self.assertGreater(kills, 4)
        self.assert_whole()

    def saved(self) -> set[str]:
        """The questions whose answers are on the disk now."""
        done = {ask.name for b in batches() if b.path in self.downloader().records() for ask in b.asks}
        for partial in self.root.rglob("*.partial"):
            done |= {json.loads(line)["ask"] for line in partial.read_text().splitlines(keepends=True) if line.endswith("\n")}
        return done


class Pacing(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path, self.now = Path(folder.name) / "pace.json", 1_798_180_000.0

    def pace(self, **limits) -> Pace:
        def sleep(seconds: float) -> None:
            self.now += seconds
        return Pace(Limits(**{"second": 10, "minute": 450, "day": 1000, "workers": 1} | limits), self.path,
                    clock=lambda: self.now, sleep=sleep)

    def turns(self, pace: Pace, n: int) -> list[float]:
        at = []
        for _ in range(n):
            pace.turn()
            at.append(self.now)
        return at

    def test_no_second_and_no_minute_has_more_than_its_limit(self):
        at = self.turns(self.pace(second=5, minute=50, day=10_000), 200)
        for span, most in ((1.0, 5), (60.0, 50)):
            self.assertLessEqual(max(sum(t <= u < t + span for u in at) for t in at), most)

    def test_the_day_ends_at_its_limit_even_across_a_restart(self):
        self.turns(self.pace(), 600)
        self.now += 61
        again = self.pace()
        self.turns(again, 400)
        with self.assertRaisesRegex(Stop, "1,000"):
            again.turn()

    def test_a_new_day_starts_afresh(self):
        self.turns(self.pace(), 1000)
        self.now += 86400
        self.turns(self.pace(), 1)

    def test_a_restart_waits_out_the_minute_the_last_process_was_in(self):
        ended = self.turns(self.pace(), 40)[-1]
        self.assertGreaterEqual(self.turns(self.pace(), 1)[0], ended + 60)


def child(root: Path) -> None:
    broker = FakeBroker(root / "asked.log", delay=0.03)
    Downloader(broker, root, sleep=lambda _: None).run(batches())  # or it would wait out a minute after each kill


if __name__ == "__main__":
    if sys.argv[1:2] == ["child"]:
        child(Path(sys.argv[2]))
        os._exit(0)
    unittest.main()
