import math
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import polars as pl

from analytics import cache, columns
from analytics.backtest import read_result, run_backtest
from analytics.ledger import replay
from workspace import ROOT

from .fixtures import account_bars

OHLC_EMITTER = ROOT / "research" / "emitters" / "ohlc_emitter.py"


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
        subprocess.run(["dune", "build", "rheoverse/rheo-backtest/test/test_backtest.exe"], cwd=ROOT, check=True, capture_output=True)
        process = subprocess.run(
            [str(ROOT / "_build/default/rheoverse/rheo-backtest/test/test_backtest.exe"), "--emit-binary"],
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
            patch("analytics.backtest.strategies", return_value=["fixture"]),
            patch("analytics.backtest.subprocess.run", side_effect=[emitter, strategy]),
            patch("analytics.backtest.build", return_value=ROOT / "fixture.exe"),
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
            patch("analytics.backtest.strategies", return_value=["fixture"]),
            patch("analytics.backtest.subprocess.run", side_effect=[emitter, strategy]) as run,
            patch("analytics.backtest.build", return_value=ROOT / "fixture.exe"),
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

    def emit(self, rows, *arguments):
        """The OHLC emitter's bars and stderr over a dataset of `rows`."""
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "candles.parquet"
            pl.DataFrame(rows, schema=["time", "open", "high", "low", "close"], orient="row").write_parquet(source)
            process = subprocess.run(
                [sys.executable, str(OHLC_EMITTER), "--data", str(source), *arguments], check=True, capture_output=True
            )
        return list(struct.iter_unpack("<Qdddd", process.stdout)), process.stderr

    def test_ohlc_emitter_emits_candles_as_stored(self):
        rows = [(1704067200, 100.0, 110.0, 90.0, 105.0), (1704069000, 0.0, 0.0, 0.0, 0.0)]
        self.assertEqual(self.emit(rows), (rows, b""))

    def test_ohlc_emitter_skips_invalid_rows_when_requested(self):
        good = [(1704067200, 100.0, 110.0, 90.0, 105.0), (1704072600, 105.0, 115.0, 95.0, 110.0)]
        bad = [(1704069000, 0.0, 0.0, 0.0, 0.0), (1704070800, 100.0, 90.0, 110.0, 105.0)]
        bars, errors = self.emit([good[0], *bad, good[1]], "--skip-invalid")
        self.assertEqual(bars, good)
        self.assertIn(b"Skipped 2 invalid OHLC rows", errors)

    def test_ohlc_emitter_aggregates_30_minute_bars(self):
        rows = [
            (1565546400, 100.0, 110.0, 90.0, 105.0),
            (1565546700, 105.0, 120.0, 95.0, 110.0),
            (1565547000, 110.0, 130.0, 100.0, 120.0),
            (1565547300, 120.0, 140.0, 110.0, 130.0),
            (1565547600, 130.0, 150.0, 120.0, 140.0),
            (1565547900, 140.0, 160.0, 130.0, 150.0),
            (1565548200, 150.0, 155.0, 145.0, 150.0),
        ]
        bars, _ = self.emit(rows, "--resample-30m")
        self.assertEqual(bars, [(1565546400, 100.0, 160.0, 90.0, 150.0), (1565548200, 150.0, 155.0, 145.0, 150.0)])

    def test_emitter_cache_key_covers_its_arguments(self):
        as_stored = cache.emitter_key(OHLC_EMITTER, ())
        resampled = cache.emitter_key(OHLC_EMITTER, (), emitter_args=("--resample-30m",))
        self.assertNotEqual(as_stored, resampled)


class CacheTests(unittest.TestCase):
    def test_pruning_keeps_what_was_used_last(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, {"ALPHASTUDIO_CACHE_DIR": root}):
            for age, name in enumerate(("newest", "middle", "oldest")):
                cache.write_bytes(name, name.encode())
                stamp = 1_700_000_000 - 1000 * age
                os.utime(Path(root, "bytes", f"{name}.bin"), (stamp, stamp))
            self.assertEqual(cache.read_bytes("oldest"), b"oldest")  # a hit is a use
            cache.prune(".bin", keep=2)
            kept = sorted(path.stem for path in Path(root, "bytes").glob("*.bin"))
            self.assertEqual(kept, ["newest", "oldest"])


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
