import math
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

from analytics import columns
from analytics.backtest import ROOT, read_result, run_backtest
from analytics.ledger import replay

from .fixtures import account_bars


class ColumnTests(unittest.TestCase):
    def test_round_trip_keeps_columns_aligned(self):
        payload = columns.write({"a": [1.0, 2.5], "b.c": np.array([np.nan])}, {"ids": ["LE"]})
        size = int.from_bytes(payload[8:12], "little")
        self.assertEqual((12 + size) % 8, 0)
        data, meta = columns.read(payload)
        self.assertEqual(list(data), ["a", "b.c"])
        self.assertEqual(data["a"].tolist(), [1.0, 2.5])
        self.assertTrue(math.isnan(data["b.c"][0]))
        self.assertEqual(meta, {"ids": ["LE"]})

    def test_other_files_are_rejected(self):
        with self.assertRaisesRegex(columns.ColumnError, "not a column file"):
            columns.read(b"Date,Time,Open\n")
        with self.assertRaisesRegex(columns.ColumnError, "trailing"):
            columns.read(columns.write({"a": [1.0]}, {}) + b"\0" * 8)


class ResultTests(unittest.TestCase):
    def test_fills_attach_to_their_bars_and_times_read_ist(self):
        payload = columns.write(
            {
                "time": [0, 1800], "open": [99, 101], "high": [102, 103], "low": [98, 100], "close": [101, 102],
                "obs.atr": [12.5, np.nan],
                "fill.bar": [0, 0], "fill.id": [0, 1], "fill.side": [1, -1], "fill.price": [100, 101],
                "fill.trigger": [99, 102], "fill.qty": [2, 1], "fill.fee": [3, 4],
                "order.bar": [], "order.id": [], "order.action": [], "order.kind": [], "order.price": [],
            },
            {"ids": ["LE", "2NL"]},
        )
        result = read_result(payload)
        self.assertEqual(str(result.bars[0].dt), "1970-01-01 05:30:00")
        self.assertEqual(
            [(f.side, f.price, f.qty, f.fee, f.tag, f.trigger_price) for f in result.bars[0].fills],
            [(1, 100, 2, 3, "LE", 99), (-1, 101, 1, 4, "2NL", 102)],
        )
        self.assertEqual(result.bars[1].fills, ())
        self.assertEqual(list(result.observations), ["atr"])

    def test_ocaml_units_and_fees_match_ledger(self):
        subprocess.run(["dune", "build", "rheo-backtest/test/test_backtest.exe"], cwd=ROOT, check=True, capture_output=True)
        process = subprocess.run(
            [str(ROOT / "_build/default/rheo-backtest/test/test_backtest.exe"), "--emit-binary"],
            cwd=ROOT,
            check=True,
            capture_output=True,
        )
        result = read_result(process.stdout)
        fills = [fill for bar in result.bars for fill in bar.fills]
        self.assertEqual([fill.qty for fill in fills], [14, 14])
        self.assertEqual([fill.fee for fill in fills], [20, 20])
        self.assertEqual([fill.trigger_price for fill in fills], [102, 98])
        self.assertEqual(list(result.observations), ["close", "lots"])
        self.assertEqual(result.ids, ["enter", "exit"])
        account = replay(result.bars, 1000)
        self.assertEqual(account.realized_pnl[-1], -96)
        self.assertEqual(account.equity[-1], 904)


class RunTests(unittest.TestCase):
    def test_sigpipe_after_successful_bounded_run_is_not_a_failure(self):
        from unittest.mock import Mock, patch

        emitter = Mock()
        emitter.returncode = -13
        emitter.stdout = b"fixture bars"
        emitter.stderr = b""
        strategy = Mock(returncode=0, stdout=b"", stderr=b"")
        with (
            patch("analytics.backtest.available_strategies", return_value=["fixture"]),
            patch("analytics.backtest.subprocess.run", side_effect=[emitter, strategy]),
            patch("analytics.backtest._strategy_executable", return_value=ROOT / "fixture.exe"),
        ):
            result = run_backtest(
                "fixture", [], emitter=ROOT / "emitter.py", use_cache=False, parse_output=False
            )
        self.assertIsNone(result)


class EmitterTests(unittest.TestCase):
    def test_backtest_passes_selected_input_to_emitter(self):
        from unittest.mock import Mock, patch

        emitter = Mock()
        emitter.returncode = 0
        emitter.stdout = b"fixture bars"
        emitter.stderr = b""
        strategy = Mock(returncode=0, stdout=b"", stderr=b"")
        arguments = ("--csv", "selected.csv", "--source-timezone", "UTC")
        with (
            patch("analytics.backtest.available_strategies", return_value=["fixture"]),
            patch("analytics.backtest.subprocess.run", side_effect=[emitter, strategy]) as run,
            patch("analytics.backtest._strategy_executable", return_value=ROOT / "fixture.exe"),
        ):
            run_backtest(
                "fixture",
                [],
                emitter=ROOT / "emitter.py",
                data_paths=(Path("selected.csv"),),
                use_cache=False,
                emitter_args=arguments,
                parse_output=False,
            )
        self.assertEqual(run.call_args_list[0].args[0][2:], list(arguments))

    def test_ohlc_emitter_reads_selected_csv_with_explicit_timezone(self):
        emitter = ROOT / "research" / "emitters" / "ohlc_csv_emitter.py"
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "fixture.csv"
            source.write_text(
                "Date,Time,Open,High,Low,Close\n"
                "01/01/2024,0000,100,110,90,105,999\n"
            )
            for zone, expected in (
                ("UTC", 1704067200),
                ("IST", 1704047400),
                ("JST", 1704034800),
            ):
                with self.subTest(zone=zone):
                    process = subprocess.run(
                        [
                            sys.executable,
                            str(emitter),
                            "--csv",
                            str(source),
                            "--source-timezone",
                            zone,
                        ],
                        check=True,
                        capture_output=True,
                    )
                    self.assertEqual(
                        struct.unpack("<Qdddd", process.stdout),
                        (expected, 100.0, 110.0, 90.0, 105.0),
                    )

    def test_ohlc_emitter_skips_invalid_rows_when_requested(self):
        emitter = ROOT / "research" / "emitters" / "ohlc_csv_emitter.py"
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "fixture.csv"
            source.write_text(
                "Date,Time,Open,High,Low,Close,Volume\n"
                "01/01/2024,0000,100,110,90,105,1\n"
                "01/01/2024,0030,0,0,0,0,0\n"
                "01/01/2024,0100,100,90,110,105,1\n"
                "01/01/2024,0130,105,115,95,110,1\n"
            )
            process = subprocess.run(
                [
                    sys.executable,
                    str(emitter),
                    "--csv",
                    str(source),
                    "--source-timezone",
                    "UTC",
                    "--skip-invalid",
                ],
                check=True,
                capture_output=True,
            )
            self.assertEqual(
                list(struct.iter_unpack("<Qdddd", process.stdout)),
                [
                    (1704067200, 100.0, 110.0, 90.0, 105.0),
                    (1704072600, 105.0, 115.0, 95.0, 110.0),
                ],
            )
            self.assertIn(b"Skipped 2 invalid OHLC rows", process.stderr)

    def test_ohlc_emitter_reads_single_timestamp_column(self):
        emitter = ROOT / "research" / "emitters" / "ohlc_csv_emitter.py"
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "fixture.csv"
            source.write_text(
                "Time,Open,High,Low,Close,Volume\n"
                "8/11/2019 18:05,3201.5,3209.25,3201.5,3207.75,3407\n"
            )
            process = subprocess.run(
                [
                    sys.executable,
                    str(emitter),
                    "--csv",
                    str(source),
                    "--source-timezone",
                    "UTC",
                ],
                check=True,
                capture_output=True,
            )
            self.assertEqual(
                struct.unpack("<Qdddd", process.stdout),
                (1565546700, 3201.5, 3209.25, 3201.5, 3207.75),
            )

    def test_ohlc_emitter_aggregates_30_minute_bars(self):
        emitter = ROOT / "research" / "emitters" / "ohlc_csv_emitter.py"
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "fixture.csv"
            source.write_text(
                "Time,Open,High,Low,Close,Volume\n"
                "8/11/2019 18:00,100,110,90,105,1\n"
                "8/11/2019 18:05,105,120,95,110,1\n"
                "8/11/2019 18:10,110,130,100,120,1\n"
                "8/11/2019 18:15,120,140,110,130,1\n"
                "8/11/2019 18:20,130,150,120,140,1\n"
                "8/11/2019 18:25,140,160,130,150,1\n"
                "8/11/2019 18:30,150,155,145,150,1\n"
            )
            process = subprocess.run(
                [
                    sys.executable,
                    str(emitter),
                    "--csv",
                    str(source),
                    "--source-timezone",
                    "UTC",
                    "--resample-30m",
                ],
                check=True,
                capture_output=True,
            )
            self.assertEqual(
                list(struct.iter_unpack("<Qdddd", process.stdout)),
                [
                    (1565546400, 100.0, 160.0, 90.0, 150.0),
                    (1565548200, 150.0, 155.0, 145.0, 150.0),
                ],
            )

    def test_emitter_cache_key_covers_source_timezone(self):
        from analytics import cache

        emitter = ROOT / "research" / "emitters" / "ohlc_csv_emitter.py"
        source = ROOT / "data" / "raw" / "BTCUSDT_30m_futures.csv"
        utc = cache.emitter_key(
            emitter, (source,), emitter_args=("--source-timezone", "UTC")
        )
        ist = cache.emitter_key(
            emitter, (source,), emitter_args=("--source-timezone", "IST")
        )
        self.assertNotEqual(utc, ist)


class LedgerTests(unittest.TestCase):
    def test_fifo_partial_close_reversal_shorts_fees_and_mark_to_market(self):
        account = replay(account_bars(), 10_000)
        self.assertEqual(account.equity, [10980, 11975, 10465, 10965, 11460])
        self.assertEqual(account.net_qty, [200, 100, -100, -100, 0])
        self.assertEqual(account.realized_pnl, [-20, 975, 465, 465, 1460])
        self.assertEqual(account.fees, 40)
        self.assertEqual([trade.pnl for trade in account.trades], [985, -515, 990])
        self.assertEqual([trade.points for trade in account.trades], [10, -5, 10])
        self.assertEqual([trade.bars for trade in account.trades], [1, 2, 2])
        self.assertEqual(
            [trade.direction for trade in account.trades],
            ["long", "long", "short"],
        )


if __name__ == "__main__":
    unittest.main()
