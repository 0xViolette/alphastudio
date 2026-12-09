# The backtest owns option costs and rollover; analytics only reports

Synthetic backtests used to run the strategy cost-free in OCaml and then reprice fills, charge option fees, roll contracts and recompute P&L in Python. The strategy therefore sized from a realised P&L it never had, and a live run (real fees, real rollovers) could never match it. The OCaml backtest (`rheo-trading` with `rheo-backtest`) now owns the synthetic instrument model end to end (leg-premium fees, rollover, ledger), fed by an extended bar record carrying leg prices, strike and contract; `analytics` consumes the backtest's fills and equity and no longer models execution. Plain OHLC instruments (futures, spot) keep the existing 40-byte record and cost presets.

## Consequences

Reported synthetic results change slightly, because sizing now sees fees and rollover P&L.
