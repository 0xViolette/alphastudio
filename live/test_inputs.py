"""The live tape and the input log: who records, what a stop and a restart leave, and that a run's events read
back as they came, wherever each part is kept."""

import json
from unittest import mock

import polars as pl

from live import inputs, runs, tape
from live.broker import Index, PlaceFailed, Quote
from live.engine import Clock
from live.fixtures import RunsTestCase
from live.runs import Run
from market import store
from market.history import HistoryReply
from market.instrument import Instrument

T = 1_797_220_800.0  # Mon 14 Dec 2026 09:30 IST
DAY = "2026-12-14"
CALL, PUT = Instrument("20261229", 25000, "CE"), Instrument("20261229", 25000, "PE")


def ticks(at: float) -> list:
    return [Index(at, 25010.45), Quote(at + 0.1, CALL, 200.05, None), Quote(at + 0.2, PUT, None, 190.1)]


class InputsTest(RunsTestCase):
    def setUp(self):
        super().setUp()
        self.alerts = []

    def open(self, venue: str = "prod", name: str = "2026-12-14-091000") -> inputs.InputLog:
        run = Run(runs.RUNS / venue / "chandelier" / name)
        run.path.mkdir(parents=True, exist_ok=True)
        log = inputs.InputLog(run, self.alerts.append)
        self.addCleanup(log.close)
        return log

    def write(self, log: inputs.InputLog, *events) -> list:
        for event in events:
            log.write(event)
        return list(events)

    def test_events_read_back_in_order_through_a_stop_a_finish_and_a_restart_that_day(self):
        log = self.open()
        received = self.write(log, Clock(T), *ticks(T), Clock(T + 1), PlaceFailed("e1.1", "late"), *ticks(T + 2))
        log.close()  # the last ticks came after its last clock
        self.assertEqual(list(inputs.events(log.run)), received)
        tape.finish()
        again = self.open()
        received += self.write(again, Clock(T + 60), *ticks(T + 61), Clock(T + 62))
        again.close()
        self.assertEqual(sorted(path.name for path in tape.folder().glob("2026*")), [f"{DAY}.ndjson", f"{DAY}.parquet"])
        self.assertEqual(list(inputs.events(log.run)), received)
        tape.finish()
        self.assertEqual([path.name for path in tape.folder().glob("2026*")], [f"{DAY}.parquet"])
        self.assertEqual(pl.read_parquet(tape.folder() / f"{DAY}.parquet").height, 9)
        self.assertEqual(list(inputs.events(log.run)), received)
        self.assertEqual(self.alerts, [])

    def test_what_history_fetched_goes_to_the_store_and_reads_back(self):
        log = self.open()
        closes = HistoryReply("warmup-index", index=((1797133500, 25010.0), (1797133560, 25011.5)))
        legs = HistoryReply("warmup-legs", legs={CALL: ((1797133500, 200.0, 201.0, 199.0, 200.5),), PUT: ()})
        nothing = HistoryReply("backfill-index")
        received = self.write(log, Clock(T), closes, legs, nothing)
        log.close()
        self.assertEqual(list(inputs.events(log.run)), received)
        self.assertNotIn("25011.5", log.run.inputs_file.read_text())
        (fetched,) = (store.ROOT / "nse" / "nifty-options" / "1m").glob("*.parquet")
        self.assertEqual(pl.read_parquet(fetched)["fetched_at"].unique().to_list(), [T])

    def test_a_new_day_has_its_own_tape(self):
        log = self.open()
        received = self.write(log, Clock(T), *ticks(T), Clock(T + 86400), *ticks(T + 86400), Clock(T + 86401))
        log.close()
        self.assertEqual(sorted(path.stem for path in tape.folder().glob("2026*")), [DAY, "2026-12-15"])
        self.assertEqual(list(inputs.events(log.run)), received)

    def test_a_uat_run_gives_the_tape_up_to_a_prod_run(self):
        uat = self.open("uat")
        heard = self.write(uat, Clock(T), *ticks(T))
        self.assertIsNone(tape.record(DAY))  # one process at a time
        prod = self.open("prod")
        heard += self.write(uat, Clock(T + 0.25))
        received = self.write(prod, Clock(T + 0.3), *ticks(T + 0.4), Clock(T + 0.5))
        self.write(uat, *ticks(T + 0.4))  # received, not recorded
        heard += self.write(uat, Clock(T + 0.5))
        uat.close()
        prod.close()
        self.assertEqual(list(inputs.events(prod.run)), received)
        self.assertEqual(list(inputs.events(uat.run)), heard)
        self.assertEqual(json.loads(uat.run.inputs_file.read_text().splitlines()[2]), {"tape": DAY, "to": 3})
        self.assertEqual(self.alerts, [])

    def test_a_uat_run_records_nothing_while_a_prod_run_is_up(self):
        prod = self.open("prod")
        self.write(prod, Clock(T))
        uat = self.open("uat")
        self.write(uat, Clock(T + 1), *ticks(T + 1), Clock(T + 2))
        self.assertEqual([type(event) for event in inputs.events(uat.run)], [Clock, Clock])

    def test_a_prod_run_waits_for_a_tape_still_being_finished(self):
        held = tape.record(DAY)  # a UAT run that stopped turns it into Parquet
        prod = self.open("prod")
        self.write(prod, Clock(T), *ticks(T))
        held.close()
        received = self.write(prod, Clock(T + 0.25), *ticks(T + 0.3), Clock(T + 0.5))
        self.assertEqual(list(inputs.events(prod.run)), [Clock(T), *received])
        self.assertEqual(self.alerts, [])

    def test_a_uat_run_records_again_once_the_prod_run_stops(self):
        prod, uat = self.open("prod"), self.open("uat")
        self.write(prod, Clock(T))
        self.write(uat, Clock(T), *ticks(T))
        prod.close()
        received = self.write(uat, Clock(T + 1), *ticks(T + 1), Clock(T + 2))
        self.assertEqual(list(inputs.events(uat.run)), [Clock(T), *received])

    def test_failing_to_look_at_the_tape_is_heard_once_that_day(self):
        uat = self.open("uat")
        with mock.patch.object(tape, "claimed", side_effect=OSError("no such disk")):
            self.write(uat, Clock(T), Clock(T + 0.25), Clock(T + 0.5))
        self.assertEqual(self.alerts, ["the market is not being recorded: OSError('no such disk')"])

    def test_failing_to_record_the_market_is_heard_and_stops_nothing(self):
        log = self.open()
        self.write(log, Clock(T), *ticks(T))
        with mock.patch.object(log.recorder, "write", side_effect=OSError("disk full")):
            self.write(log, *ticks(T + 1))
        self.write(log, Clock(T + 2))
        self.assertEqual(self.alerts, ["the market is not being recorded: OSError('disk full')"])
        self.assertEqual(list(inputs.events(log.run)), [Clock(T), *ticks(T), Clock(T + 2)])

    def test_a_killed_run_leaves_a_half_written_line_that_the_next_one_cuts_off(self):
        log = self.open()
        self.write(log, Clock(T), *ticks(T), Clock(T + 1))
        log.recorder.file.write(b'{"event": "Quote", "ti')
        log.recorder.file.close()  # killed: nothing said where it stopped
        log.claim.close()
        log.recorder = None
        again = self.open()
        self.write(again, Clock(T + 60), *ticks(T + 60), Clock(T + 61))
        again.close()
        self.assertEqual(list(inputs.events(log.run)),
                         [Clock(T), *ticks(T), Clock(T + 1), Clock(T + 60), *ticks(T + 60), Clock(T + 61)])

    def test_a_tape_already_in_parquet_is_not_added_twice(self):
        log = self.open()
        self.write(log, Clock(T), *ticks(T))
        log.close()
        path = tape.folder() / f"{DAY}.ndjson"
        recorded = path.read_bytes()
        tape.finish()
        path.write_bytes(recorded)  # as if killed before the .ndjson went
        tape.finish()
        self.assertFalse(path.exists())
        self.assertEqual(pl.read_parquet(path.with_suffix(".parquet")).height, 3)

    def test_a_reader_starts_at_a_time_and_reads_on_as_the_logs_grow(self):
        log = self.open()
        self.write(log, Clock(T), *ticks(T), Clock(T + 1), *ticks(T + 1), Clock(T + 2))
        with inputs.Reader(log.run, since=T + 1) as reader:
            read = [json.loads(line)["event"] for line in reader.lines()]
            self.assertEqual(read, ["Clock", "Index", "Quote", "Quote", "Clock"])
            self.assertEqual(list(reader.lines()), [])
            log.close()
            tape.finish()
            again = self.open()
            later = self.write(again, Clock(T + 3), *ticks(T + 3), Clock(T + 4))
            self.assertEqual([line.decode() for line in reader.lines()], [runs.input_line(e) for e in later])
