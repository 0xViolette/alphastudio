import importlib.util
import io
import struct
import tempfile
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[2] / "research" / "emitters" / "spot_nifty_1m_emitter.py"
SPEC = importlib.util.spec_from_file_location("spot_nifty_1m_emitter", MODULE_PATH)
spot_1m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(spot_1m)


class Spot1mEmitterTests(unittest.TestCase):
    def test_emit_preserves_each_one_minute_row(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "minutes.csv"
            source.write_text(
                "timestamp,datetime,open,high,low,close,volume\n"
                "0,2024-01-02T09:15:00+05:30,100,110,90,105,1\n"
                "0,2024-01-02T09:16:00+05:30,106,112,101,111,1\n"
            )
            output = io.BytesIO()
            spot_1m.emit(source, output)

        self.assertEqual(
            list(struct.iter_unpack("<Qdddd", output.getvalue())),
            [
                (1704167100, 100.0, 110.0, 90.0, 105.0),
                (1704167160, 106.0, 112.0, 101.0, 111.0),
            ],
        )


if __name__ == "__main__":
    unittest.main()
