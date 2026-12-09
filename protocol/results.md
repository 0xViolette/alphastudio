# Column files (version 1)

A column file holds named float64 columns plus JSON metadata. Three things use it:
- the backtest engine, which writes one to stdout with `<strategy> backtest --binary`; without `--binary` the same run prints the human-readable CSV report;
- the analytics server, which saves the per-bar series of each backtest as `reports/backtests/<id>/series.bin`;
- the UI, which maps a column file straight into `Float64Array`s.

The readers are `analytics/columns.py` and `ui/src/columns.ts`.

## Layout

All numbers are little-endian.

1. The magic bytes `RHEOCOL1` (8 bytes).
2. The header length L in bytes, a `uint32`. The header is padded with spaces so that 12 + L is a multiple of 8, which keeps every column 8-byte aligned.
3. The header, UTF-8 JSON: `{"columns": [{"name": "time", "length": 126224}, ...], "meta": {...}}`.
4. The columns: float64 arrays, back to back, in the header's order.

Missing values are NaN. Integers (bar indices, string-table indices, codes) are stored as float64 and are exact.

## Engine output

`meta`: `{"ids": [...]}`, the string table that the `*.id` columns index into.

| Columns | Length | Contents |
| --- | --- | --- |
| `time`, `open`, `high`, `low`, `close` | bars | unix seconds that read the IST wall clock, and prices |
| `obs.<name>` | bars | one per strategy observation, in the order the strategy registered them |
| `roll_gap` | bars | synthetic runs only: the bar's roll gap, NaN on bars without a roll |
| `fill.bar`, `fill.id`, `fill.side`, `fill.price`, `fill.trigger`, `fill.qty`, `fill.fee` | fills | zero-based bar index; `side` +1 buy, −1 sell; `qty` in units |
| `order.bar`, `order.id`, `order.action`, `order.kind`, `order.price` | orders | each bar's working set after the strategy stepped. `action`: 0 enter long, 1 enter short, 2 exit long, 3 exit short. `kind`: 0 market, 1 limit, 2 stop. `price` is NaN for market orders. |

## Server series (`series.bin`)

These are the engine's columns, without `roll_gap`, plus the account and trades:

- `equity`, `drawdown` (%) and `position` (units) per bar;
- `trade.entry`, `trade.exit`, `trade.side`, `trade.qty`, `trade.entryPrice`, `trade.exitPrice`, `trade.points`, `trade.pnl`, `trade.opened`, `trade.closed`. The last two index `meta.ids`.
