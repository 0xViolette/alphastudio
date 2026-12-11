"""What is written reads back the same, compactly encoded, and damage to it is noticed."""

import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import polars as pl
import pyarrow.parquet as pq

from marketdata import files


def minutes(**changes) -> pl.DataFrame:
    """Two contracts of three minutes each, out of order."""
    rows = [{"underlying": "NIFTY", "expiry": "20261229", "strike": 25000.0 + k, "right": "CE", "time": 1797394200 + 60 * m,
             "open": 100.05 + m, "high": 101.1 + m, "low": 99.95, "close": 100.35 + m, "volume": 75 * m, "oi": None,
             "bid": None, "ask": 100.4} for m in (2, 0, 1) for k in (50, 0)]
    return pl.DataFrame([{**row, **changes} for row in rows], schema_overrides={"oi": pl.Int64, "bid": pl.Float64})


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "options" / "20261229.parquet"

    def test_rows_read_back_exactly_in_whole_paise_sorted_by_contract_and_time(self):
        files.write([files.in_paise(minutes())], self.path, {"source": "fyers"})
        back = pl.read_parquet(self.path)
        self.assertEqual(back.schema, pl.Schema(files.SCHEMA))
        self.assertEqual(back["strike"].to_list(), [2500000] * 3 + [2505000] * 3)
        self.assertEqual(back["time"].to_list()[:3], [1797394200, 1797394260, 1797394320])
        self.assertEqual(back["open"].to_list()[:3], [10005, 10105, 10205])
        self.assertEqual(back["bid"].null_count(), 6)

    def test_a_price_with_a_fraction_of_a_paisa_is_refused(self):
        with self.assertRaisesRegex(ValueError, "close.*100.123"):
            files.in_paise(minutes(close=100.123))

    def test_numbers_are_delta_encoded_and_pages_carry_checksums(self):
        files.write([files.in_paise(minutes())], self.path, {"source": "fyers"})
        block = pq.ParquetFile(self.path).metadata.row_group(0)
        for i in range(block.num_columns):
            column = block.column(i)
            if column.physical_type in ("INT32", "INT64"):
                self.assertIn("DELTA_BINARY_PACKED", column.encodings, column.path_in_schema)
            self.assertEqual(column.compression, "ZSTD")
        with pq.ParquetFile(self.path, page_checksum_verification=True) as file:
            file.read()

    def test_a_file_says_what_it_holds(self):
        files.write([files.in_paise(minutes())], self.path, {"source": "fyers", "what": "NIFTY options"})
        about = files.about(self.path)
        self.assertEqual((about["source"], about["what"]), ("fyers", "NIFTY options"))
        self.assertEqual((about["price_scale"], about["schema"]), ("100", "1"))

    def test_a_finished_file_is_read_only_and_leaves_no_part_behind(self):
        files.write([files.in_paise(minutes())], self.path, {})
        self.assertFalse(self.path.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["20261229.parquet"])

    def test_one_flipped_byte_is_noticed(self):
        checksum = files.write([files.in_paise(minutes())], self.path, {})
        self.assertTrue(files.intact(self.path, checksum))
        self.path.chmod(0o644)
        content = bytearray(self.path.read_bytes())
        content[len(content) // 2] ^= 1
        self.path.write_bytes(content)
        self.assertFalse(files.intact(self.path, checksum))
        self.assertFalse(files.intact(self.path.with_name("absent.parquet"), checksum))

    def test_the_same_rows_in_another_order_make_the_same_file(self):
        rows = files.in_paise(minutes())
        other = self.path.with_name("other.parquet")
        self.assertEqual(files.write([rows], self.path, {}), files.write([rows.reverse()], other, {}))

    def test_a_minute_given_twice_is_refused(self):
        rows = files.in_paise(minutes())
        with self.assertRaisesRegex(ValueError, "twice"):
            files.write([pl.concat([rows, rows.head(1)])], self.path, {})
        self.assertFalse(self.path.exists())


class Pieces(unittest.TestCase):
    """A file can be larger than the memory, so it is written a piece at a time."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.pieces = [files.in_paise(minutes()).with_columns(underlying=pl.lit(f"S{n:03}")) for n in range(50)]

    def test_the_pieces_make_the_file_that_the_whole_makes(self):
        with mock.patch.object(files, "BLOCK", 70):
            one = files.write([pl.concat(self.pieces)], self.folder / "one.parquet", {})
            many = files.write(iter(self.pieces), self.folder / "many.parquet", {})
        self.assertEqual(one, many)
        blocks = pq.ParquetFile(self.folder / "many.parquet").metadata
        self.assertEqual([blocks.row_group(i).num_rows for i in range(blocks.num_row_groups)], [70, 70, 70, 70, 20])

    def test_pieces_out_of_order_or_with_a_contract_in_two_are_refused(self):
        for pieces in ([self.pieces[1], self.pieces[0]], [self.pieces[0].head(4), self.pieces[0].tail(2)]):
            with self.assertRaisesRegex(ValueError, "order"):
                files.write(pieces, self.folder / "x.parquet", {})
            self.assertFalse((self.folder / "x.parquet").exists())

    def test_without_any_rows_it_is_an_empty_file(self):
        files.write([], self.folder / "x.parquet", {})
        self.assertEqual(pl.read_parquet(self.folder / "x.parquet").schema, pl.Schema(files.SCHEMA))

    def test_a_block_that_reads_back_differently_is_noticed(self):
        with mock.patch.object(files, "digest", side_effect=["a", "b"]), self.assertRaisesRegex(OSError, "read back"):
            files.write(self.pieces[:1], self.folder / "x.parquet", {})


if __name__ == "__main__":
    unittest.main()
