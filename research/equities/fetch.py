"""Fetch the study's public data into the market store, raw. A part whose file is there is skipped.

    uv run python -m research.equities.fetch [--database DIR] [--lists DIR] [--indices DIR]

The options take folders already downloaded; without them the files are downloaded again.
Nubra's part (recent prices, quotes, accounts) is in nubra.py."""

from __future__ import annotations

import argparse
import gzip
import io
import tempfile
import urllib.request
import zipfile
from pathlib import Path

import polars as pl

from market import store

DATABASE = "https://github.com/ancap97/NSEDATA4ME/archive/refs/heads/data.zip"
INDICES = ("https://huggingface.co/datasets/EduDevCommons/Indian_Stock_Market_Indices-SENSEX_NIFTY_etc/resolve/main/"
           "NIFTY%2C%20SENSEX%2C%20BANKNIFTY%20etc.zip")
IIMA = "https://faculty.iima.ac.in/iffm/Indian-Fama-French-Momentum/DATA/2026-09_{}_SurvivorshipBiasAdjusted.csv"
LISTS = "https://web.archive.org/web/{}id_/https://www.{}"
LIST_URLS = {"nseindia.com/content/indices/ind_cnx500list.csv": ["20100102131654", "20140122091641", "20140709141815",
                                                                 "20150325112154"],
             "niftyindices.com/IndexConstituent/ind_nifty500list.csv": ["20181004105632", "20190201175107",
                                                                        "20200725142023", "20250616113621",
                                                                        "20260107050129", "20261022150913"]}

EQUITIES = store.ROOT / "nse" / "equities"
INDEX = store.ROOT / "nse" / "indices" / "1d"
FACTORS = store.ROOT / "iima" / "factors"
CANDLES = ["date", "key", "symbol", "series", "isin", "open", "high", "low", "close", "prev_close", "volume",
           "turnover", "deliv_qty", "adj_factor"]


def download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as reply:
        return reply.read()


def unpacked(url: str, given: Path | None) -> Path:
    if given:
        return given
    folder = Path(tempfile.mkdtemp())
    zipfile.ZipFile(io.BytesIO(download(url))).extractall(folder)
    return folder


def prices(database: Path | None) -> None:
    """One row per share and day, as the exchange printed it; adj_factor covers splits, bonuses and demergers."""
    folder = store.folder("nse", "equities", "1d", {
        "from": f"NSE daily files, collected at {DATABASE}",
        "note": "unadjusted; adjusted price = close / adj_factor; dividends are in actions.parquet; "
                "recent.parquet and nubra.parquet come from Nubra history, adjusted for splits as of the download"})
    if (folder / "candles.parquet").exists():
        return
    data = next(unpacked(DATABASE, database).rglob("symbol_master.parquet")).parent
    frame = (pl.scan_parquet(data / "store" / "*.parquet", include_file_paths="path")
             .with_columns(pl.col("date").cast(pl.Date),
                           pl.col("path").str.extract(r"([^/]+)\.parquet$").str.to_uppercase().alias("key"),
                           pl.col("series", "symbol", "isin").cast(pl.Categorical))
             .select(CANDLES).collect(engine="streaming").sort("key", "date"))
    store.write(frame, folder / "candles.parquet")
    store.write(pl.read_parquet(data / "actions" / "actions.parquet"), folder / "actions.parquet")
    store.write(pl.read_parquet(data / "symbol_master.parquet"), folder / "symbols.parquet")
    indices = pl.concat([pl.read_parquet(f).with_columns(pl.col("date").cast(pl.Date))
                         for f in sorted((data / "indices").glob("*.parquet"))], how="diagonal_relaxed")
    store.folder("nse", "indices", "1d", {"from": f"NSE daily index reports, collected at {DATABASE}",
                                          "note": "price indices, with P/E, P/B and dividend yield"})
    store.write(indices.sort("index", "date"), INDEX / "candles.parquet")


def older_indices(given: Path | None) -> None:
    """NIFTY 50 from September 2007 and NIFTY 100 from December 2005; the daily index reports start in 2012."""
    path = INDEX / "older.parquet"
    if path.exists():
        return
    folder = unpacked(INDICES, given)
    frames = [pl.read_csv(next(folder.rglob(f"{name}.csv")), infer_schema_length=None)
              .select(date=pl.col("Date").str.slice(0, 10).str.to_date(), index=pl.lit(label), close=pl.col("Close"))
              for name, label in (("NIFTY_50", "Nifty 50"), ("NIFTY_100", "Nifty 100"))]
    store.write(pl.concat(frames).drop_nulls().sort("index", "date"), path)


def factors() -> None:
    folder = store.folder("iima", "factors", "1d", {"from": IIMA, "note": "percent; before costs"})
    for name in ("FourFactors_and_Market_Returns_Daily", "FourFactors_and_Market_Returns_Monthly",
                 "Size_Momentum_Portfolio_Returns_Monthly"):
        if not (folder / f"{name}.parquet").exists():
            store.write(pl.read_csv(download(IIMA.format(name)), null_values="NA", infer_schema_length=None),
                        folder / f"{name}.parquet")


def lists(given: Path | None) -> None:
    """The Internet Archive's copies of the NIFTY 500 list: who was in it, and each company's industry."""
    path = EQUITIES / "1d" / "nifty500_lists.parquet"
    if path.exists():
        return
    frames = []
    for url, stamps in LIST_URLS.items():
        for stamp in stamps:
            raw = (given / f"{stamp}.csv").read_bytes() if given else download(LISTS.format(stamp, url))
            text = (gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode("utf-8", "replace")
            lines = text.splitlines()
            header = next(i for i, line in enumerate(lines) if "symbol" in line.lower())  # the 2010 list has a title
            rows = pl.read_csv(io.StringIO("\n".join(lines[header:])), infer_schema_length=0, truncate_ragged_lines=True)
            rows.columns = [c.strip().lower().replace(" ", "_") for c in rows.columns]
            frames.append(rows.select("symbol", "industry", "company_name", "isin_code")
                          .with_columns(pl.all().str.strip_chars(), seen=pl.lit(stamp[:8]).str.to_date("%Y%m%d")))
    store.write(pl.concat(frames), path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ("database", "lists", "indices"):
        parser.add_argument(f"--{name}", type=Path)
    args = parser.parse_args()
    prices(args.database)
    older_indices(args.indices)
    factors()
    lists(args.lists)
    for path in sorted([*EQUITIES.rglob("*.parquet"), *INDEX.glob("*.parquet"), *FACTORS.rglob("*.parquet")]):
        print(f"{path.relative_to(store.ROOT)}: {pl.scan_parquet(path).select(pl.len()).collect().item():,} rows, "
              f"{path.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
