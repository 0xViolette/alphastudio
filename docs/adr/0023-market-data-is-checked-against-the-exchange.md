# Market data is checked against the exchange

Decided on 25 Dec 2026. Before, `data/market/` had one-off downloads in several formats, and nothing said which days were missing or wrong. `marketdata/` keeps one library for research, apart from the live run. The spec is in `.scratch/market-data/`.

- **The exchanges' own daily files are the reference.** NSE's and BSE's list every contract that traded, with its high, low and volume. What there is to download follows from them, and so does whether it is right.
- **Every contract-day has a status:** complete, differs, missing or unchecked. Reading leaves out what differs or is missing, and names it.
  - How far a day may be off was set from real files and is at the top of `marketdata/check.py`.
  - A future's volume is allowed to be short: the exchange counts orders for a spread, which no broker has.
  - A volume that adds up doesn't prove that no minutes are missing. Brokers take a bar's volume from a count of the day's, so the first bar after an outage has all that was missed. The gap itself is looked for.
  - MCX's site refuses scripts, so its days are unchecked.
- **Each source keeps its own files, and a day comes whole from one of them.** Two brokers' bars are never mixed within a day.
- **A saved file is never changed.** What a broker does to its bars is undone on reading: Fyers' adjustment of shares for splits, by the ratio to the exchange's prices, and its first minute, which opens at the auction's price outside its own high and low.
- **A contract is what it is, not a broker's name for it.** One whose expiry was moved, or a share that was renamed, is one series.
- **There is no bookmark to resume from.** What is left is worked out at each start: what the exchanges list, less what is recorded with a checksum. Each answer is on the disk before the next is asked for. An empty answer, a failed question and one that was never asked are three different things.
- **Parquet with prices in whole paise, numbers delta encoded, zstd-3.** Polars can't choose an encoding, so `pyarrow` writes. On real files with volume, open interest and quotes:

  | Bytes a row (million rows read a second) | Options, 1m | Options, 1s | Shares, 1m |
  |---|---|---|---|
  | Decimals, as elsewhere in the market store | 8.7 (5) | 9.9 (8) | 9.3 (6) |
  | Whole paise, Polars, zstd-9 | 11.0 (18) | 10.5 (20) | 11.1 (20) |
  | **Whole paise, delta encoded, zstd-3** | **7.5 (13)** | **7.0 (10)** | **6.4 (15)** |
  | The same, zstd-9 | 7.3 (14) | 6.9 (12) | 6.3 (16) |

**Considered**

- **A database** (ClickHouse, QuestDB, TimescaleDB, kdb+): rejected, as in ADR 0019. Each needs a server and its memory next to the live run, on a Mac with 8 GB.
- **Fyers' own SDK:** rejected. It pins old versions of `requests` and `aiohttp`, which the live run uses too. Its web API is four addresses.
- **Merging the sources into one best series:** rejected. A later correction could no longer be told from what a broker sent.

**Cost:** the exchanges' files take 3 GB, and there is one copy of everything, on this Mac. Seconds that Nubra no longer has can't be got again.
