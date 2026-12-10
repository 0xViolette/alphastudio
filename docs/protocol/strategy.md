# Strategy protocol (version 1)

A live run is two processes. Python (`uv run live`) runs everything: market
data, bars, the calendar, rollovers, order management, the logs. It starts
the strategy executable as a child, the **strategy process**, which only
steps the strategy, keeps its working orders and decides when they trigger,
keeps the ledger the strategy reads, and back-adjusts at a rollover. These
are the rules the backtest uses (`rheo-trading`), so live and backtest take
the same decisions.

This file is the whole contract between them. `live/protocol.py` and
`RheoLive.Protocol` implement it, and both test suites run the golden
transcript `strategy.golden.ndjson`.

## Transport

- Python starts `_build/default/strategies/<strategy>.exe serve`,
  with no other arguments.
- **stdin:** one JSON input per line.
- **stdout:** exactly one line per input line, a JSON list of outputs,
  possibly empty (`[]`), flushed before the next input is read.
- **stderr:** human diagnostics, never parsed.
- **Lockstep:** Python never writes input n+1 before it has read reply n. The
  process is the fold `step : t -> input -> t * output list`, and Python calls
  it like a function.
- **End:** Python closes stdin; the process exits 0.
- **Failure:** a line that isn't valid input, or a broken rule (below), makes
  the process write the reason to stderr and exit 2. An exception in the
  strategy (for example an order with an invalid price) makes it write the
  exception to stderr and exit 1. Python treats any end of the process during
  a run as fatal: it halts, alerts and stops. Positions stay as they are;
  nothing rests at the broker (ADR 0003).

The process reads and writes no files, and has no clock: time reaches it
only as bar timestamps.

## Shapes

The JSON is derived from the OCaml types with `ppx_yojson_conv`:

- A record is an object with exactly its fields; an unknown or missing field
  is an error.
- A variant is a list, its name then its payload: `["Bar",{…}]`. A constant
  variant is a one-element list: `["Buy"]`.
- A missing option is `null`. A tuple is a list.
- Timestamps are integer unix seconds. Prices are rupees, as numbers.

Prices are in **series terms**: the strategy's one price series, which in a
synthetic run is strike + call − put of the pair concerned, and in the
current contract's terms after rollovers. How a series price maps onto real
instruments is Python's business only.

Common values:

- **`bar`**: `{"timestamp":1800001800,"open_":25000.0,"high":25060.0,"low":24990.0,"close":25040.0}`,
  labelled by its end.
- **`side`**: `["Buy"]` or `["Sell"]`.
- **`fill`**: `{"id":"long","side":["Buy"],"price":25061.0,"trigger_price":25050.0,"lots":2.0,"fees":12.5}`.
  `id` is the order that filled. `price` is the series price filled at,
  after slippage and before fees (a synthetic fill's is strike + call
  average − put average). `trigger_price` is the level it triggered at.
  `fees` are rupees, always ≥ 0.
- **`intent`**: `{"id":"long","side":["Buy"],"lots":2.0,"trigger_price":25050.0}`:
  buy or sell `lots` of the series now. `id` is the working order that
  triggered. `trigger_price` is its limit or stop, or the tick's price for a
  market order.
- **`bar_record`**: what one step of the strategy produced.

  ```json
  {"bar":bar,
   "fills":[fill,…],
   "orders":[request,…],
   "new_orders":[request,…],
   "observations":[["atr",41.5],["stop",null]],
   "roll_gap":null,
   "ledger":{"lots":-1.0,"cash":999000.0,"realised":-1000.0,"entry":24939.0,"avg_entry":24939.0}}
  ```

  - `fills`: every fill since the previous bar, in order, including a
    rollover's.
  - `orders`: the working orders after this step; `new_orders`: those of
    them whose id wasn't working before it.
  - A `request` is `{"id":"long","action":["Enter_long",2.0],"kind":["Stop",25050.0]}`.
    `action` is `["Enter_long",target]`, `["Enter_short",target]`,
    `["Exit_long"]` or `["Exit_short"]`. `kind` is `["Market"]`,
    `["Limit",price]` or `["Stop",price]`.
  - `observations`: the strategy's observed values, `null` when not finite.
  - `roll_gap`: the sum of the roll gaps since the previous bar, or `null`.
  - `ledger`: after the step. `lots` is signed (short negative). `entry` is
    the first open lot's entry price and `avg_entry` the average, both
    `null` when flat.

## Inputs and replies

| Input | Reply |
|---|---|
| `["Hello",{"v":1,"lot_size":65.0,"capital":3000000.0}]` | `[]` |
| `["Bar",bar]` | `[["Stepped",bar_record]]` |
| `["Tick",{"price":25060.0,"exits_only":false}]` | `[]` or `[["Intent",intent]]` |
| `["Executed",{"id":"long","fills":[fill,…]}]` | `[]` |
| `["Roll",{"exit_price":25070.0,"entry_price":25170.0,"fills":[fill,…]}]` | `[]` |

- **`Hello`** comes first. It creates the strategy, a ledger holding
  `capital` in cash, and no working orders. `lot_size` is units per lot, for
  the ledger's P&L.
- **`Bar`** is a closed signal bar: warmup, backfill or live (the process
  doesn't distinguish). It steps the strategy with the ledger and the fills
  since the previous bar, and the strategy's orders replace the working set,
  sized against the ledger. A warmup bar is just a bar while the ledger is
  flat and nothing executes.
- **`Tick`** is the series price now. It is checked against the working
  orders with the backtest's trigger rules, as a bar with open = high = low
  = close = `price`: orders in the position's own direction are blocked, and
  when several could trigger the backtest's order decides. With
  `exits_only`, only `Exit_long` and `Exit_short` orders may trigger. A
  trigger removes that order from the working set, and the reply holds it as
  an intent; it is now outstanding.
- **`Executed`** answers the outstanding intent with what was filled, in
  order: complete, partial or empty (an execution that failed, or one the
  market's close cut short). Each fill
  goes into the ledger, then every working order is resized against it
  (entries with nothing left to do are dropped). The fills belong to the
  next bar's record.
- **`Roll`** says a rollover happened, after its execution finished.
  `gap = entry_price − exit_price`, the next contract's series price minus
  the expiring one's at that moment.
  1. The strategy's history is shifted by `gap` at its next bar (the bar
     record shows it as `roll_gap`), and every working order's price moves
     by `gap` now.
  2. `fills` (the squareoff in the expiring contract, then the re-entry in
     the next; empty when flat) go into the ledger and resize the orders, as
     for `Executed`.
  3. If a position is open afterwards and the last fill is in its direction
     (a re-entry, complete or partial), the ledger keeps showing the entry
     price the strategy saw before the rollover, moved by `gap`. So the
     strategy sees one continuous position.

A position that was flat throughout sends `"fills":[]`.

## Rules the strategy process enforces

Any breach exits 2.

1. `Hello` comes first and only once, with `"v":1`.
2. After a reply that holds an `Intent`, the next input is `Executed` with the
   same id.
3. `Executed` only ever answers an outstanding intent.
4. Bar timestamps strictly increase.

## Rules Python guarantees

These are the engine's sequencing (`live/engine.py`), each with a test. The
process can't check them, because it doesn't see the market.

5. **Nothing during an execution.** While an intent or a rollover is being
   executed at the venue, the strategy process receives no input.
6. **A bar after its contents.** A bar is sent once the clock is past its
   end plus the grace period and nothing is executing. Every tick in it and
   every execution those ticks triggered come first, so its fills are its
   own.
7. **Ticks only when trading is allowed.** A tick is sent only while
   trading (not during the start or a catch-up), in session, inside the
   open bar, and with the gate open: `"exits_only":true` while halted with
   positions reconciled or while the index is stale, and no tick at all
   while paused (stale quotes, venue down) or halted without reconciled
   positions. A tick stamped at
   or after the open bar's end waits for that bar's close and is then
   offered in the next bar.
8. **Re-offer after an execution.** After `Executed` or `Roll`, the latest
   tick of the open bar is offered again, if the gate allows it. This is how
   a second order at the same level triggers (stop-and-reverse).
9. **Roll before new-contract ticks.** `Roll` is sent once the rollover's
   execution has finished, before any tick in the next contract's terms.
10. **The book matches the ledger.** After every `Stepped`, the record's
    ledger lots equal the lots Python's own book holds. Otherwise Python
    halts ("ledger and book disagree"). Both are built from the same fills,
    so a breach is a bug.

## Example

From the golden transcript (the strategy is `golden` in
`rheoverse/rheo-live/test/test_serve.ml`). Long 2 lots, the exit and the short entry
both stop at 24950:

```
→ ["Tick",{"price":24940.0,"exits_only":false}]
← [["Intent",{"id":"exit long","side":["Sell"],"lots":2.0,"trigger_price":24950.0}]]
→ ["Executed",{"id":"exit long","fills":[{"id":"exit long","side":["Sell"],"price":24939.0,"trigger_price":24950.0,"lots":2.0,"fees":0.0}]}]
← []
→ ["Tick",{"price":24940.0,"exits_only":false}]
← [["Intent",{"id":"short","side":["Sell"],"lots":2.0,"trigger_price":24950.0}]]
```

The second tick is Python re-offering the latest tick (rule 8); now flat,
the short entry triggers at the same level.

## The `shadow` subcommand

`<strategy>.exe shadow` is the shadow backtest over a stream: the run's
logged bars and rollovers played through the strategy's backtest
(`RheoTrading.Backtest`, no costs, back-adjusted). Same transport, same
exits, same `Hello` (rule 1 holds; rule 4 holds over `Warmup` and `Bar`
together).

| Input | Reply |
|---|---|
| `["Hello",{"v":1,"lot_size":65.0,"capital":3000000.0}]` | `[]` |
| `["Warmup",bar]` | `[]` |
| `["Bar",bar]` | `[["Record",bar_record]]` |
| `["Roll",{"exit_price":25070.0,"entry_price":25170.0}]` | `[]` |

`Warmup` steps the strategy flat with nothing executing. `Bar` executes the
working orders along the bar's assumed path and then steps the strategy.
Python writes each record to the run's `shadow.ndjson`.

## Golden transcript

`strategy.golden.ndjson` has one line per input: `{"input":…,"reply":…}`.
The OCaml tests fold the inputs through the strategy process with the
`golden` strategy and check every reply; the Python tests check that
`live/protocol.py` encodes every input and decodes every reply to exactly
these lines.
