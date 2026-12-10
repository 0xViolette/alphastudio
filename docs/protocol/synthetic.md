# Synthetic Event Protocol

The input of a synthetic backtest (`<strategy> backtest --instrument synthetic`): the bars of an ATM option-pair synthetic future, plus the rolls between contracts.

## Transport

A raw byte stream over stdin. Every record is a one-byte tag followed by a fixed-size, little-endian payload. Integers are unsigned 64-bit; prices are IEEE 754 binary64 in rupees.

## Records

| Tag | Record  | Payload (in order)                                                       | Bytes |
| --- | ------- | ------------------------------------------------------------------------ | ----- |
| 1   | segment | timestamp, open, high, low, close, call, put, strike                     | 64    |
| 2   | roll    | timestamp, exit call, exit put, exit strike, entry call, entry put, entry strike | 56    |
| 3   | close   | timestamp                                                                | 8     |
| 4   | split segment | timestamp, path open, high, low, close, signal open, high, low, close, call, put, strike | 96 |

- **segment**: a piece of a bar's price path, in the held contract's synthetic prices (strike + call − put). Working orders execute against it. `call`, `put` and `strike` are the pair's closing legs, used to price option fees and slippage. `timestamp` is the bar's end.
- **split segment**: a segment whose price path (orders execute against it) and signal OHLC (the stepped bar is built from it) differ. A plain segment is a split segment whose signal is its path.
- **roll**: moves an open position from the expiring pair (exit legs) to the next month's pair (entry legs) at `timestamp`. The roll gap is the entry synthetic minus the exit synthetic.
- **close**: the bar boundary at `timestamp` (Unix seconds); the strategy is stepped with the bar formed by the segments since the previous close.

## Ordering

Records are chronological. A bar is one or more segments followed by a close; a bar that contains a roll is `segment, roll, segment, close`. Either kind of segment may appear. Timestamps never decrease.
