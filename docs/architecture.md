# AlphaStudio architecture guide

For a senior engineer joining the project. It covers how the system works and why it is shaped this way. Vocabulary is in `GLOSSARY.md`, individual decisions in `docs/adr/`, and wire formats in `docs/protocol/`.

Written against the working tree of 13 December 2026. References use `path -> symbol`, not line numbers. Where a reason is inferred from the code and not recorded in an ADR, the text says so.

1. [Executive summary and mental model](#1-executive-summary-and-mental-model)
2. [System architecture and module boundaries](#2-system-architecture-and-module-boundaries)
3. [End-to-end execution and data flow](#3-end-to-end-execution-and-data-flow)
4. [Core abstractions and key types](#4-core-abstractions-and-key-types)
5. [Decisions, trade-offs and invariants](#5-decisions-trade-offs-and-invariants)
6. [Extension and entry guide](#6-extension-and-entry-guide)

---

## 1. Executive summary and mental model

### Core purpose

AlphaStudio researches systematic trading strategies and trades them with real money on NIFTY options through the broker Nubra. The problem it is built around is **backtest/live drift**: a strategy that behaves differently live than it did in research is worthless, and the difference is usually in details such as trigger rules, position state, rollovers and sizing.

Its answer is that one piece of OCaml decides what a strategy does, in both worlds. Everything that differs between the worlds (where prices come from, how orders get filled) is kept outside that piece.

There are three runtime models in one repository:

| Part | Model |
|---|---|
| A strategy | **Synchronous dataflow graph**, stepped once per closed bar |
| A backtest | **Batch pipeline**: emitter → stdin → strategy executable → stdout → analysis |
| A live run | **Event-driven state machine**: a pure core folds events into state and effects; a shell performs the effects |

### The 30,000-foot view

Hold four ideas and the rest follows.

**1. A strategy is a function over one price series.** It knows nothing of options, brokers, files or clocks. It receives a bar plus its own account and position, and returns the *complete set* of orders it wants working until the next bar. Orders are not persistent objects: whatever it doesn't ask for again is cancelled.

**2. The series is synthetic, and something else maps it onto contracts.** The live series is `strike + call − put` at the at-the-money strike, a futures-like price built from two options. The strategy says "buy 1 lot of the series". Python's instrument model turns that into "buy this call, sell that put".

**3. Both worlds step the same code.** `Stepper`, `Orders` and `Ledger` in `rheoverse/rheo-trading/lib/` run inside the backtest loop and inside the live strategy process. Only the source of fills changes: a simulated bar path or a real venue.

**4. State is a fold over a log.** The live engine is `step(state, event) -> (state, effects)`. Nothing is snapshotted. A restart rebuilds state from logged facts and replays the logged conversation into a new strategy process, and refuses to continue if any reply differs.

---

## 2. System architecture and module boundaries

### Architecture diagram

```mermaid
flowchart TB
  subgraph ext["External"]
    NP["Nubra PROD<br/>index, quotes, history, real orders"]
    NU["Nubra UAT<br/>paper orders"]
  end

  subgraph ocaml["OCaml: rheoverse/ and strategies/"]
    RHEO["rheo<br/>signal DSL and machine"]
    TA["rheo-ta<br/>indicators"]
    RT["rheo-trading<br/>Stepper, Orders, Ledger, Costs, Backtest"]
    RB["rheo-backtest<br/>stdin codec, CLI, reports"]
    RL["rheo-live<br/>serve and shadow loops"]
    EXE["strategies/NAME.exe<br/>backtest | serve | shadow"]
    TA --> RHEO
    RT --> TA
    RB --> RT
    RL --> RT
    EXE --> RB
    EXE --> RL
  end

  subgraph live["Python: live/"]
    SH["shell.py<br/>queue, effects, logs"]
    ENG["engine.py<br/>pure core"]
    OMS["oms.py<br/>pure basket execution"]
    SP["strategy.py + protocol.py<br/>child process and codec"]
    AD["nubra/<br/>Feed and Venue adapters"]
    MON["runs.py, report.py, monitor.py<br/>read-only views"]
    SH --> ENG
    ENG --> OMS
    SH --> SP
    SH --> AD
  end

  MKT["market/<br/>instruments, book, bars, calendar,<br/>synthetic model, fees"]
  ENG --> MKT
  OMS --> MKT

  subgraph an["Python: analytics/"]
    BT["backtest.py, scenarios.py<br/>run and cache"]
    MET["ledger.py, metrics.py, montecarlo.py"]
    SRV["server.py<br/>HTTP API, SSE, job worker"]
    BT --> MET
    SRV --> BT
  end

  EM["research/emitters/"]
  UI["ui/<br/>SolidJS app"]
  STORE[("data/market/<br/>Parquet, live tape")]
  RUNS[("runs/<br/>event and input logs")]
  REP[("reports/backtests/")]

  SP <-->|"NDJSON, lockstep"| EXE
  BT -->|"binary bars on stdin"| EXE
  EXE -->|"column file on stdout"| BT
  EM -->|"bars"| BT
  STORE --> EM
  AD <--> NP
  AD <--> NU
  SH --> RUNS
  SH --> STORE
  RUNS --> MON
  MON --> SRV
  SRV --> REP
  UI <-->|"JSON, columns, SSE"| SRV
```

Arrows inside the OCaml box and from `live/` to `market/` mean "depends on". The rest show data flow.

### Responsibility matrix

| Module | Owns | Refuses to know |
|---|---|---|
| `rheoverse/rheo/` | Signals, time (`pre`, `recurrence`), compiling a graph to an instruction array | Trading, bars, orders |
| `rheoverse/rheo-ta/` | Indicators built from Rheo combinators | Orders, positions |
| `rheoverse/rheo-trading/` | Strategy surface, working orders, trigger rules, ledger, cost models, back-adjustment, the backtest loop | Files, pipes, command lines, live execution |
| `rheoverse/rheo-backtest/` | Decoding stdin, flags, date windows, CSV and column output | Trading rules |
| `rheoverse/rheo-live/` | The lockstep `serve` and `shadow` loops and protocol checks | Options, brokers, files, clocks |
| `market/` | Contracts, ATM rule, sessions, expiries, tick-to-bar fold, history-to-bar build, the instrument model | Anything in `live/`; clocks, threads, sockets (`market/test_purity.py` enforces it) |
| `live/engine.py` | Phases, the gate, halts, rollover timing, protocol sequencing, the book of the position | I/O and wall-clock time; how a contract is made up |
| `live/oms.py` | Filling a list of baskets: limits, reprices, leg completion, margin | Strategies, instrument models, brokers |
| `live/shell.py` | The queue, carrying out effects, writing logs | Any decision |
| `live/nubra/` | The broker's API, ids, sockets, paise and ticks | Strategies, ATM strikes, bars, rollovers |
| `analytics/` | Running and caching backtests, statistics, Monte Carlo, reports, the HTTP server | How fills, fees or rollovers come about: it consumes OCaml's fills |
| `ui/` | Presentation | Computing results: it renders server payloads |
| `workspace/` | Where things are, and `dune build` for one strategy | Everything else |

**Dependency direction.** `workspace ← market ← live ← analytics`. The last edge is a single import: `analytics/server.py` uses `live.monitor` to serve the live pages. `live/` never imports `analytics/`.

**The OCaml/Python line** is the most important boundary. The test for which side something belongs on is: *must it be identical to the backtest?* If yes, it goes in `rheo-trading`. If it is about the real world, it goes in Python (ADR 0014).

---

## 3. End-to-end execution and data flow

There are two primary paths. Live is the harder one and drives the design, so it comes first.

### Live: from a quote to a fill

`uv run live paper|trade` → `live/workflows.py -> trade`. It builds the strategy, finds a resumable run, locks the venue account, pins a copy of the executable into the run directory, logs in, starts `<strategy>.exe serve`, and enters `Shell.loop`.

```mermaid
sequenceDiagram
  autonumber
  participant F as Feed thread
  participant S as Shell
  participant E as engine.step
  participant P as strategy.exe serve
  participant O as oms
  participant V as Venue

  F->>S: Quote on the ATM pair (queue)
  S->>S: InputLog.write(event)
  S->>E: engine.run(state, event, call)
  E->>E: book.quote, price = K + C - P, Bars.on_tick
  E->>P: ["Tick", {price, exits_only}]
  P->>P: Orders.next_trigger
  P-->>E: ["Intent", {id, side, lots, trigger_price}]
  E->>O: oms.start(baskets)
  O-->>E: CheckMargin
  E-->>S: effects: Record(Triggered), CheckMargin
  S->>V: margin_ok()
  V-->>S: true
  S->>E: Margin(id, ok)
  E->>O: oms.on_margin
  O-->>E: Place, limits past the touch
  E-->>S: effect: Place
  S->>V: place()
  V-->>S: OrderUpdate closed (queue)
  S->>E: OrderUpdate
  E->>O: oms.on_update
  O-->>E: Done(fills)
  E->>P: ["Executed", {id, fills}]
  P->>P: Ledger.apply_fill, Orders.resize
  P-->>E: []
  E->>P: the latest Tick again
  P-->>E: []
  E-->>S: effects: OrderClosed, Executed, RequestPositions
  S->>V: positions()
  V-->>S: Positions
  S->>E: reconcile against the book
  Note over S,E: Clock every 0.25 s, bar closes at its end + 2 s
  E->>P: ["Bar", bar]
  P->>P: Stepper.step
  P-->>E: ["Stepped", bar_record]
  E->>E: ledger lots == book units, or halt
  E-->>S: effect: Record(Stepped)
```

What the diagram compresses:

- **The strategy call happens inside the step.** `engine.step` is a generator: it *yields* protocol inputs and is *sent* replies. `engine.run` drives it with `StrategyProcess.call`. The core stays free of I/O while the strategy can still be asked mid-decision.
- **Some effects feed straight back.** `Shell.perform` turns a margin check, positions and history into an event and delivers it at once, *before the next effect in the list*. Order updates come through the queue instead.
- **A reversal is two baskets.** `engine._trade` closes the held pair, then opens the ATM pair of the tick that triggered. They can be different strikes.
- **After `Executed`, the latest tick is offered again** (protocol rule 8). That is how a second order at the same level triggers, as in stop-and-reverse.

### Backtest: from stored candles to a report

```mermaid
sequenceDiagram
  autonumber
  participant C as CLI or UI server
  participant SC as scenarios.run_scenario
  participant EM as emitter script
  participant X as strategy.exe backtest
  participant A as ledger and metrics

  C->>SC: settings.prepare gives Scenario and CostConfig
  SC->>EM: run, or read from the cache
  EM-->>SC: binary records
  SC->>X: stdin, with --binary and the cost flags
  loop each Event
    X->>X: Segment: Bar_execution.execute
    X->>X: Roll: square off, re-enter, note_roll
    X->>X: Close: Stepper.step
  end
  X-->>SC: RHEOCOL1 column file
  SC->>A: ledger.replay(fills), then metrics.analyze
  A-->>C: Performance, trade log, report
```

`rheoverse/rheo-trading/lib/event.ml -> t` is the input language: one or more `Segment`s, perhaps a `Roll` between them, then a `Close`. A plain OHLC bar is one segment and a close. A segment's `path` (what orders execute against) and `signal` (what the strategy sees) are separate fields, so "fill on extremes, signal on closes" needs no special case.

The per-bar order is fixed in `backtest.ml`: **fill the orders left from the last bar, then step the strategy with the post-fill ledger, then install its new orders.** There is no look-ahead because an order can only act on a later bar.

### State and lifecycle

| State | Where | Mutated by | Persisted as |
|---|---|---|---|
| Indicator memory | `machine.ml`, flat arrays | `Machine.step`, in place | Never. Rebuilt by replay |
| Working orders, ledger | Strategy process, immutable values | `Runtime.step` | Echoed in each `Stepped` record |
| Engine state | `live/engine.py -> State`, frozen dataclass | Replaced on each event | Never directly. Folded from facts by `restore` |
| Execution in flight | `live/oms.py -> Execution`, inside `State` | Replaced by each transition | Deliberately not resumed |
| What the run did | `runs/<venue>/<strategy>/<started-at>/events.ndjson` | Append only | Itself, the source of truth |
| What the run received | `inputs.ndjson` + live tape + fetched history | Append only | Enough to replay the run exactly |
| Market data | `data/market/<market>/<instrument>/<resolution>/` | Fetchers and the tape | Parquet; NDJSON while recording |
| Saved backtests | `reports/backtests/<id>/` | `analytics/store.py`, under a lock | JSON and column files |
| Derived data | `~/.cache/alphastudio` | Anyone | Disposable |

**The engine's phases:**

```mermaid
stateDiagram-v2
  [*] --> Starting
  Starting --> Refused: fresh, and the account is not flat
  Starting --> CatchingUp: positions checked
  Starting --> Trading: resumed with nothing missed
  CatchingUp --> Refused: history failed
  CatchingUp --> Trading: bars stepped, open bar seeded
  state Trading {
    [*] --> Idle
    Idle --> Executing: intent or rollover
    Executing --> Idle: Done, Closed or Failed
  }
```

`Refused` is the `Refuse` effect, which ends the run, not a phase object.

Halts and pauses are separate from the phase. `halted` survives restarts and needs `uv run live reset`. A pause clears by itself: freshness is worked out from the book on every check, and the venue-down and positions-disagree marks go when the venue reconnects or its positions agree. `engine._gate` combines them:

| Condition | Gate | The strategy is offered |
|---|---|---|
| Not trading, out of session, venue down, stale quotes, or positions disagree | `CLOSED` | Nothing |
| Halted, or only the index is stale | `EXITS_ONLY` | Ticks that can trigger exits |
| Otherwise | `OPEN` | All ticks |

**Resume** (`Shell.resume`) does three things:

1. `engine.restore` folds the facts into a new `State`.
2. `engine.conversation` regenerates every past input that changed the strategy process. It is replayed into a fresh process, and each reply must equal the logged one.
3. A backfill steps the missed bars before trading starts.

**Concurrency.** Feed and venue sockets run on their own threads and only put events on one `queue.Queue`. One loop does everything else, so engine state needs no locks. The cost is that a slow broker call blocks the loop. That is why reconnects and desktop notifications run on their own threads.

---

## 4. Core abstractions and key types

### 4.1 `Strategy.S` and the Rheo signal graph

`rheoverse/rheo-trading/lib/strategy.ml`, `rheoverse/rheo/lib/`

```ocaml
type t = (module S) -> unit
```

A strategy is a function that receives a module (the DSL, bar inputs, `Account`, `Position`, `Ta`) and registers orders and observations on it. It returns nothing.

This shape does real work. Because a strategy is a function and not an object, **applying it again gives a fresh graph**. `Instance.replay` uses that to rebuild strategy state after a rollover, and it is why indicator memory never needs saving.

Underneath, `Machine.compile` sorts signals by dependency rank and emits a flat instruction array over two buffers, current and previous, which swap on each step. Float signals live in unboxed arrays with `nan` meaning "pending". Everything else lives in an `Obj.t` array of options.

### 4.2 `Stepper` and `Bar_record`

`rheoverse/rheo-trading/lib/stepper.ml`, `bar_record.ml`

```ocaml
val step : t -> Ledger.t -> Orders.t -> fills:Order.fill list -> Bar.t -> Orders.t * Bar_record.t
```

This is the one function that makes a backtest and a live run the same thing. It owns the compiled graph and the history of inputs; the ledger and orders are passed through it as values. `note_roll` records a roll gap, and the next `step` shifts the whole history by it and replays.

`Bar_record` is everything one step produced: bar, fills, orders, observations, ledger. It is the backtest's output row, the live protocol's reply and the event log's bar entry. Comparing live with backtest is therefore a comparison of two records of the same type.

### 4.3 `State`, `Event` and `Effect`

`live/engine.py`, `live/broker.py`

```python
def run(s: State, event: Event, call: Callable[[Input], list[Output]]) -> tuple[State, list[Effect]]
```

All three are frozen dataclasses and unions of them, handled with `match`. An effect is *data*: `Place`, `CheckMargin`, `Record(fact)`, `Alert`. That makes the hardest behaviour in the system testable without mocks: feed events in, assert on effects out (`live/test_engine.py`, and whole sessions in `live/test_golden.py`).

Time is also data. `State.now` is the latest time any event carried.

### 4.4 `InstrumentModel` and its vocabulary: `Pair`, `Basket`

`market/synthetic.py`, `market/instrument.py`, `market/basket.py`

`InstrumentModel` translates between series terms and contract terms: `contract`, `price`, `wanted`, `basket`, `fill_price`, `holdings`, `catch_up`. `SyntheticFuture` is the only implementation.

A `Basket` is a set of legs that must end *equally* filled, flagged `opens` or not. That flag decides margin checks and failure policy in `oms.py`. `BasketFill.matched` is the minimum across legs, because half a pair is not a position in the series.

### 4.5 `Fact`

`live/facts.py`: `Stepped | Triggered | Executed | RollPlanned | Rolled | RollFilled | OrderClosed | Halted | Reset`

Facts are the subset of the log that a resume needs. The important property is **pairing**: `Triggered` counts only once its `Executed` is logged, and `Rolled` only once its `RollFilled` is. A crash mid-execution leaves an unpaired fact, which `restore` and `conversation` both ignore. Reconciliation with the venue then finds whatever really happened.

### How they fit together

```mermaid
flowchart LR
  Q["Quote, Index"] --> B["Book"]
  B -->|"InstrumentModel.price"| T["Tick"]
  T --> BR["Bars"]
  BR -->|"closed bar"| ST["Stepper"]
  ST --> OR["Orders"]
  T -->|"next_trigger"| OR
  OR --> I["Intent"]
  I -->|"InstrumentModel.basket"| BK["Basket"]
  BK --> EX["oms.Execution"]
  EX -->|"InstrumentModel.fill_price"| FL["Fill"]
  FL --> L["Ledger"]
  L --> ST
```

The instrument model appears at both edges and nowhere in between. Between them, everything is in series terms.

---

## 5. Decisions, trade-offs and invariants

### Why this way?

**A custom dataflow DSL instead of a library.** No ADR records this, so the reason is inferred. Signals with explicit time make look-ahead hard to write, warmup becomes ordinary missing values, and rebuilding from history is free. The price is a small language to learn and OCaml in the stack.

**Two processes in lockstep** (ADR 0014). Nubra's SDK is Python only, and the trigger rules must be OCaml. An earlier design ran the whole engine in OCaml (ADR 0001) and was replaced: every change to execution code altered the strategy binary, and a changed binary may only start from a flat account. Now execution can change while a position is open. The price is a written protocol and a golden transcript that both test suites run.

**Nothing rests at the broker** (ADR 0003). Stops live in the strategy process, so trigger rules match the backtest. The accepted risk is blunt: **if the process is down, the position has no stop.** Many of the reconnect, resume and alert features exist because of this choice.

**Event log, not snapshots** (ADRs 0004, 0010). A compiled graph holds closures in untyped arrays and can't be serialised safely. Replay is also self-checking. The price is that a run is tied to the exact build that started it, which is why `workflows.pin` copies the executable into the run directory.

**Fail closed, but never abandon an exit** (ADRs 0015, 0017). An order whose send failed is never sent again, since it may have filled. An entry that can't complete halts the run. A closing basket keeps trying until the market closes, because the alternative is a position without a stop.

**Limits are caps in points past the touch** (ADR 0016). Room is 5, then 10, then 20 points per leg. Orders were seen to fill at the market price, so a wide cap costs nothing unless the price spikes, while a miss costs a timeout and a chase.

**Rollovers are invisible to the strategy** (ADR 0007). Next month's synthetic sits roughly a month of carry higher, which would read as a breakout. History is shifted by the gap and replayed, and the entry price moves with it. The P&L and fees still reach the account.

**Costs live in OCaml** (ADR 0006). Strategies size from realised P&L, so fees have to be inside the loop. Python reads a generated `costs_schema.json`, and a dune rule fails the tests if it is out of date.

**Files, not a database** (ADR 0019). One writer per file, and readers want whole days. The server is the standard library's HTTP server with one worker thread, since it serves one person on localhost (ADR 0008).

### Failure handling at a glance

| What happens | Response |
|---|---|
| Quotes stale for more than 5 s | Pause; alert and reconnect after 5 s more, then every 30 s |
| Index stale | Exits only, since the index picks an entry's strike |
| Venue positions disagree with the book | Pause and ask every 5 s; halt after 10 s |
| `place` raises | Fail the basket and halt. Never resend |
| Cancel not confirmed | Ask for the order's state, then fail the basket |
| Entry rejected or out of reprices | Halt |
| Exit rejected or out of reprices | Alert once and keep trying |
| Market closes mid-order | End with what filled; halt only if the legs are unequal |
| Strategy process dies or breaks protocol | Log `Halted`, alert, stop the run |
| Recording market data fails | Alert; trading goes on |

### Critical invariants

Breaking one of these breaks trading or resume, sometimes silently.

1. **Lockstep.** One input line gives exactly one reply line. Never print to stdout from a strategy: it corrupts the protocol and stops the run. Use `observe`, or stderr.
2. **Nothing reaches the strategy while an execution runs** (rule 5), and a bar waits for every execution its ticks caused (rule 6).
3. **Book equals ledger.** Python's `units` and OCaml's ledger are built separately from the same fills and compared on every bar. A mismatch halts.
4. **Step a `Stepper` once per state.** Ledger and orders are values, but the graph inside is mutable. An old copy is not a usable snapshot.
5. **Facts and event classes are a file format.** `live/runs.py` uses the *class name* as the tag and *field names* as keys. Renaming one makes existing logs unreadable, including that of a run holding a position. New fields need defaults. Raising `runs.VERSION` hides every older run.
6. **Strategy names and order ids are persistent too.** Runs are found by strategy name, and order ids are in logged replies.
7. **Any change in `rheoverse/*/lib/` or `strategies/command/` can change every strategy binary**, since each executable links all of it, backtest code included. A UAT run then starts fresh. A PROD run resumes on its pinned copy, so it doesn't get your fix until it restarts flat.
8. **Append before acting.** In `Shell.perform`, commands are logged before they are sent. Keep that order.
9. **The pure modules stay pure.** Tests parse the imports of `market/`, `engine.py`, `oms.py`, `protocol.py`, `facts.py` and `broker.py`.

### Sharp edges

- **Pending is not false.** Comparing with a warming-up signal gives `None`, and `None && false` is also `None`. An order whose condition is `None` isn't placed. `Position.entry_price` is pending while flat.
- **`nan` means pending for floats.** An accidental `0/0` silently looks like warmup.
- **`enter_*` takes a target, not a quantity.** It covers an opposite position in the same order, and it never adds to a position in its own direction.
- **An exit placed while flat stays working** and can act after an entry fills in the same bar.
- **`--from` starts cold.** `feed.ml -> windowed` drops earlier bars, so indicators warm up inside the window.
- **Synthetic `extrema` matches live; `close` doesn't.** `extrema` is the default, and the rule `market/history.py` uses. Closes alone made bars 13% narrower than live ones.
- **The calendar and ATM rules exist twice**, in `market/` and in `research/emitters/synthetic_events_emitter.py`. They agree on every past roll (`LiveRollsTest` in `analytics/tests/test_synthetic_emitter.py`). Live can't see a future holiday, so in the week before a roll the start asks the operator (ADR 0020). Unanswered, a roll due on a holiday happens at the next open.
- **The shadow backtest has no costs.** A strategy that sizes from realised P&L can therefore differ from live in lots without any bug.
- **Staleness mixes clocks.** `State.now` takes the larger of broker timestamps and the local clock, so a wrong local clock shows up as stale quotes.
- **Time columns differ by file.** The executable writes unix seconds. `analytics/report.py -> series_columns` adds the IST offset for the UI's charts.
- **`analytics check-signals` covers only some indicators:** `sma`, `ema`, `highest`, `lowest` and `tr`. It compares the test strategy `indicators` with `analytics/diagnostics.py`, which must use the same numbers.

---

## 6. Extension and entry guide

### Where to start reading

Four files, about 15 minutes if you skim the last:

1. **`strategies/chandelier.ml`**: what a real strategy looks like, and what the system exists to run.
2. **`rheoverse/rheo-trading/lib/stepper.ml`**: 69 lines. How a bar becomes orders, and how a rollover rebuilds the strategy.
3. **`rheoverse/rheo-live/lib/runtime.ml`**: the strategy process as one `step` function. It shows exactly what live shares with the backtest.
4. **`live/engine.py`**: read the module docstring, then `State`, `step`, `_gate`, `_offer`, `_trade` and `_finish`.

Next, by interest: `live/oms.py` for execution, `docs/protocol/strategy.md` for the contract, `live/test_engine.py` for behaviour by example, and `analytics/scenarios.py -> run_scenario` for research.

### Set up and check

```sh
./scripts/bootstrap.sh && uv sync
dune build && dune runtest
uv run python -m unittest discover -s analytics/tests -t .
uv run python -m unittest discover -s market -t .
uv run python -m unittest discover -s live -t .
```

`dune` must be on PATH, for example with `export PATH="$PWD/_opam/bin:$PATH"`.

### How to extend

**A strategy**
1. Add `strategies/<name>.ml`, ending in `let () = Command.run strategy`.
2. Add its `(executable ...)` line to `strategies/dune`.

The CLI, the wizards and the UI find it by file name. Without step 2 it still appears in menus but fails to build.

**An indicator**
1. Add it to both the signature `S` and the functor `Make` in `rheoverse/rheo-ta/lib/rheoTa.ml`.
2. Observe it in `indicators` (`rheoverse/rheo-live/test/fixtures/fixtures.ml`) and calculate it again in `analytics/diagnostics.py -> reference`, so the tests check its values.

**A cost setting**
1. Add a field to `params` and `default_params`, and a row to `knobs`, in `rheoverse/rheo-trading/lib/costs.ml`. Use it in the model.
2. Run `dune runtest`, then `dune promote` to regenerate `costs_schema.json`.

The OCaml flag, the `analytics` option and the UI field all come from that row. If it changes option leg fees, change `market/fees.py` and its test table too.

**A scenario or data source**
1. Write an emitter in `research/emitters/` that produces `docs/protocol/ohlc.md` or `synthetic.md` records.
2. Add a branch to `analytics/scenarios.py -> make_scenario` and the name to `analytics/settings.py -> SCENARIOS`.
3. Add its costs to `analytics/server.py -> meta` and to the types in `ui/src/api.ts`.

A new futures symbol needs only a row in `FUTURES_MARKETS`.

**A broker**
1. Implement `Feed` and `Venue` from `live/broker.py` in a new package. Emit events from your own threads, and answer plain calls synchronously.
2. Add a connector beside `live/workflows.py -> connect_nubra`.

`place` must raise when a send fails. Order updates must be cumulative per order, and nothing may follow a closing update. `live/simulated.py -> Simulated` is the smallest example.

**An engine effect or fact**
1. Define it in `live/broker.py` (a command) or `live/facts.py` (a fact), and add it to the `Command` or `Fact` union.
2. Register it in `live/runs.py` (`FACTS` or `LOGGED`), or the log can't be read back.
3. Handle a command in `live/shell.py -> perform`. If a fact changes state, handle it in `engine.restore`, and in `engine.conversation` if the strategy process was told.
4. Document it in `docs/protocol/events.md`.
5. If decisions changed on purpose, run `uv run python -m live.test_golden --update` and review the difference.

**A strategy protocol message**
1. Change `rheoverse/rheo-live/lib/protocol.ml` and `runtime.ml`, `live/protocol.py`, `docs/protocol/strategy.md` and `strategy.golden.ndjson` together.

This changes every strategy binary, so plan it for when you are flat.

**An instrument model, such as live futures**

This is the least finished seam. `InstrumentModel` is generic, but `engine.Config.model` is typed `SyntheticFuture`, `State.held` and the facts are typed `Pair`, and `live/monitor.py` rebuilds the synthetic price itself. Expect to generalise those first.

**A UI page or endpoint**
1. Add a case to `analytics/server.py -> Handler._api` and a typed call in `ui/src/api.ts`.
2. Add the route in `ui/src/route.ts` and `App.tsx`.

Take all styling from `ui/design/`. A new colour or radius changes ADR 0018 first.

### Before changing live code

- Find the ADR. Most odd-looking rules in `engine.py` and `oms.py` trace to a dated incident.
- Check whether a run is holding a position, and whether your change touches anything in invariants 5 to 7.
- Add the test to `live/test_engine.py` or `live/test_oms.py`. They need no broker.
