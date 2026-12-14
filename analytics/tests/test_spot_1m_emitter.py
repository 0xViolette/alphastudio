import importlib.util
import io
import struct
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import polars as pl

MODULE_PATH = Path(__file__).resolve().parents[2] / "research" / "emitters" / "spot_nifty_1m_emitter.py"
SPEC = importlib.util.spec_from_file_location("spot_nifty_1m_emitter", MODULE_PATH)
spot_1m = importlib.util.module_from_spec(SPEC)
with mock.patch.object(sys, "path", [str(MODULE_PATH.parent), *sys.path]):  # as when it runs as a script
    SPEC.loader.exec_module(spot_1m)


class Spot1mEmitterTests(unittest.TestCase):
    def emitted(self, *times):
        at = [int(datetime.fromisoformat(f"{time}+05:30").timestamp()) for time in times]
        with tempfile.TemporaryDirectory() as temporary:
            source, output = Path(temporary) / "candles.parquet", io.BytesIO()
            pl.DataFrame([(t, 1.0, 1.0, 1.0, 1.0) for t in at], schema=["time", "open", "high", "low", "close"],
                         orient="row").write_parquet(source)
            spot_1m.emit(source, output)
        kept = {row[0] for row in struct.iter_unpack("<Qdddd", output.getvalue())}
        return [time for time, t in zip(times, at) if t in kept]

    def test_only_minutes_of_regular_sessions_are_emitted(self):
        self.assertEqual(self.emitted("2022-04-19T09:14", "2022-04-19T09:15", "2022-04-19T15:29", "2022-04-19T15:30",
                                      "2022-04-19T18:51"), ["2022-04-19T09:15", "2022-04-19T15:29"])

    def test_a_weekend_is_kept_only_when_the_exchange_really_opened(self):
        self.assertEqual(self.emitted("2022-04-09T11:30", "2025-02-01T11:30"), ["2025-02-01T11:30"])

    def test_emit_preserves_each_one_minute_row(self):
        with tempfile.TemporaryDirectory() as temporary:
            rows = [(1704167100, 100.0, 110.0, 90.0, 105.0), (1704167160, 106.0, 112.0, 101.0, 111.0)]
            source = Path(temporary) / "candles.parquet"
            pl.DataFrame(rows, schema=["time", "open", "high", "low", "close"], orient="row").write_parquet(source)
            output = io.BytesIO()
            spot_1m.emit(source, output)

        self.assertEqual(list(struct.iter_unpack("<Qdddd", output.getvalue())), rows)


if __name__ == "__main__":
    unittest.main()
