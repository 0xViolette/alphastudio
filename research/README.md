# research

Strategies, the data that feeds them, and how a backtest runs.

```
strategies/   strategy executables (backtest, serve and shadow subcommands)
emitters/     data emitters: write the binary input stream a backtest reads
ingest/       market-data ingestion: binance/ (futures bars), dhan/ (local-only)
../rheo/      the Rheo DSL, see ../rheo/README.md
../protocol/  the binary formats and protocols
../analytics/ Python accounting, reports and the analytics UI
```

## Build and run

Run from the repository root (setup is in the root `README.md`). Strategy
executables are built under `_build/default/research/strategies/`:

```sh
dune build
dune exec research/strategies/chandelier.exe -- backtest < ohlc.bin
```

## Writing a strategy

At the DSL level, a strategy is ordinary OCaml code that builds signals before
compiling (see `../rheo/README.md`); for a real strategy, feed bars from the
backtest harness instead.

`RheoTrading.Strategy.S`, the module a strategy function receives, bundles:

- the DSL and its machine,
- bar inputs `open_`, `high`, `low`, `close`,
- `Account.cash` (true cash after realized PnL and fees),
  `Account.initial_balance`, and `Account.realised_pnl`,
- `Position.direction` (`1.`, `0.`, `-1.`), `Position.open_lots`,
  `Position.entry_price`, `Position.avg_entry_price`,
- `Position.is_long`, `is_short`, `is_flat`, `entered_long`, `entered_short`,
  `entered_trade` (including direct reversals), and `exited_trade` (transition
  to flat),
- `Ta` indicators,
- order constructors, `run`, and `run_cli`.

Order constructors register signal-valued requests behind the scenes. The
requests are evaluated after a bar closes and become live for the next bar. If
their condition remains true they are recomputed and re-placed on each bar, so
there is no persistent good-till-cancelled order object in the strategy layer.
`observe` similarly registers a signal for reporting under a column name.

```ocaml
let strategy (module S : RheoTrading.Strategy.S) =
  let open S in
  let open S.Ops in
  let fast = Ta.ema 20 close in
  let slow = Ta.ema 65 close in
  let go_long = Ta.crossover fast slow in
  let go_flat = Ta.crossunder fast slow in
  enter_long "LE" !1.0 (Stop close) go_long;
  exit_long "LX" (Stop close) go_flat;
  observe fast "fast";
  observe slow "slow"

let () = Command.run strategy
```

Order constructors and observation registration:

```ocaml
enter_long  : string -> float signal -> float signal kind -> bool signal -> unit
enter_short : string -> float signal -> float signal kind -> bool signal -> unit
exit_long   : string -> float signal kind -> bool signal -> unit
exit_short  : string -> float signal kind -> bool signal -> unit
observe     : float signal -> string -> unit
```

The numeric argument to `enter_*` is a target size in lots. `exit_*` flatten
the current position. A request against the current position is netted into a
single order, so one request can close a long and open a short. Same-direction
adds are blocked, i.e. there is no pyramiding. An exit submitted while flat is
retained and activates if an entry fills later on that bar.

Kind constructors are `Market`, `Limit price`, and `Stop price`.

### Execution

The harness runs this loop per bar:

1. fill orders left live by the previous bar;
2. step the signal graph with the new OHLC and post-fill account/position
   state;
3. read the order signals and place new requests for the next bar;
4. emit a report record.

Fill rules:

- market orders execute at the next open;
- stop and limit orders gap-fill at the open when the bar opens through the
  level, otherwise fill intrabar when the level lies within `[low, high]`;
- the intrabar path is inferred as `OHLC` when the open is closer to the high
  and `OLHC` when it is closer to the low, which also sequences multiple fills;
- price-triggered gap fills use incoming-path priority and precede market orders;
- trigger prices use the raw price; slippage and fees apply to the execution;
- slipped market/stop execution prices round adversely to the instrument tick.

Fills go through a pluggable cost hook that can adjust the executed price and
debit fees; limit fills do not slip.

`Bar_report.csv_row` emits the following, with fill quantities in underlying
units:

```
Date,Time,Open,High,Low,Close,<observations...>,event,fill_id,fill_side,fill_price,fill_qty,fill_fee
```

The report renders timestamps in IST (UTC+5:30) as `DD/MM/YY` and
`hh:mm AM/PM`.

## Strategy executables

A strategy is a function over `RheoTrading.Strategy.S`, the shared surface that both backtest and live runs provide. Its executable dispatches on a subcommand:

```ocaml
let strategy (module S : RheoTrading.Strategy.S) =
  let open S in
  let open S.Ops in
  enter_long "LE" !1. (Stop (close + !0.05)) (high > close)

let () = Command.run strategy
```

- `<strategy> backtest [options]` runs the stdin-to-report backtest described above.
- `<strategy> serve` is the strategy process of a live run: it answers the live engine's bars, ticks and fills in lockstep on stdin and stdout (`protocol/strategy.md`); `uv run live` starts it (see the root `README.md`).
- `<strategy> shadow` is a live run's shadow backtest: the run's logged bars and rollovers in, a backtest record per bar out.

## Input protocol

The backtester reads a raw stream on stdin. Each bar is a 40-byte little-endian
record:

| Offset | Size | Type | Field |
| --- | --- | --- | --- |
| 0 | 8 | uint64 | timestamp (Unix seconds) |
| 8 | 8 | float64 | open |
| 16 | 8 | float64 | high |
| 24 | 8 | float64 | low |
| 32 | 8 | float64 | close |

Bars must be in chronological order. The reader refuses to read from a
terminal and treats a partial trailing record as an error. See
`../protocol/ohlc.md`.

A local data emitter lives in `emitters/`; that directory's output is ignored. Any producer that
writes the 40-byte format can drive the engine:

```sh
producer | dune exec research/strategies/chandelier.exe -- backtest > out.csv
```
