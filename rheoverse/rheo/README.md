# Rheo

Rheo is a synchronous dataflow DSL for trading strategies, embedded in OCaml.

A strategy is a graph of typed signals. Rheo compiles that graph once into a
small instruction machine, then steps it over a stream of inputs. Time is
explicit (`pre`, `delay`, `window`, `recurrence`), warmup is ordinary optional
values, and strategy code contains no mutable state.

```
lib/        DSL, compiler, and signal runtime
examples/   executable DSL examples
test/       semantics test suites
```

## Build and test

Requires OCaml 5.5.2 and dune >= 3.24; run from the repository root:

```sh
./scripts/bootstrap.sh
dune build
dune runtest
```

The examples need no input data:

```sh
dune exec rheoverse/rheo/examples/temp.exe      # crossover semantics
dune exec rheoverse/rheo/examples/breakout.exe  # recurrence bootstrapping
```

## Core modules

| Module | Role |
| --- | --- |
| `lib/ast.ml` | GADT signal definitions and the small node AST |
| `lib/registry.ml` | node creation, dependency rank, `Pre` hash-consing |
| `lib/graph.ml` | graph-level constructors (`input`, `pre`, `recurrence`, ...) |
| `lib/dsl_intf.ml` | the public DSL signature |
| `lib/dsl.ml` | combinator implementation, `Ops`, indicators, `compile` |
| `lib/machine.ml` | graph-to-instruction compiler and the stepping runtime |

Built on Rheo:

- `../rheo-ta/` has the technical indicators.
- `../rheo-trading/` has the strategy surface (`Strategy`), the stepper, working orders and ledger shared by backtests and live runs, costs and the backtest loop.
- `../rheo-backtest/` has the offline runs (stdin decoding, CLI, CSV report).
- `../rheo-live/` has the strategy process of a live run, and its shadow backtest.

Writing and running strategies is covered in `../../strategies/README.md`.

## The DSL

### Signals and time

A signal conceptually carries one value per bar. Internally every value is
optional: `None` means "not available yet". Float signals store pending values
as `nan` in flat arrays, while generic signals store them as `None`.

The snippets below assume the library is opened with `open Rheo`.

```ocaml
module M = Dsl.Make ()       (* one independent graph *)

let close = M.input ()       (* float, set every step *)
let flag  = M.ginput ()      (* generic/boolean input *)
let one   = M.const 1.       (* always present *)
let tag   = M.pure "long"    (* always present, generic *)
```

Combinators:

| Combinator | Meaning |
| --- | --- |
| `input ()` / `ginput ()` | float / generic input, supplied by `step` |
| `const x` / `pure x` | always-present float / generic value |
| `undefined ()` | always-absent generic value |
| `pre s` | value of `s` on the previous bar |
| `delay n s` | value of `s` from `n` bars ago |
| `window n s` | `[s; pre s; ...; pre^(n-1) s]`, newest first |
| `map f s`, `map2 f a b` | lift pure float functions |
| `gmap`, `gmap2` | lift option-aware generic functions |
| `lift f s`, `lift2 f a b`, `f <*> a` | applicative helpers |
| `cond c t e` | select `t` or `e` by `c` |
| `is_pending s` | always-present bool: is `s` absent this bar? |
| `value_when c s` | latch `s` from the last bar where `c` held |
| `recurrence f` | stateful feedback loop (see below) |
| `read f` | read external state, re-evaluated every bar |
| `compile ()` | freeze the graph and return a machine |

There are two runtime kinds. `float signal` nodes live in unboxed `float`
arrays; generic `'a signal` nodes (`bool signal`, tuples, order requests) live
in `Obj.t` arrays holding `'a option`. Arithmetic is only available on float
signals, comparisons lift to `bool signal`, and `gmap`/`ginput`/`pure` cover
everything else. A step accepts a heterogeneous `set list`
(`Set : 'a signal * 'a -> set`), so a float price and a boolean flag can be set
together.

`M.Ops` provides the usual float operators plus comparisons and boolean
operators; constants need the `!` constructor:

```ocaml
let above, falling =
  let open M in
  let open M.Ops in
  let above = close > (pre close * !1.01) in
  above, not above
;;
```

Comparisons and boolean operators propagate pending values: comparing against
a signal that is still warming up yields `None`, not `false`. Arithmetic
likewise propagates `nan`. `cond` only needs its condition to be resolved; the
branch that is not selected may still be pending.

`pre` is hash-consed: `pre s` always returns the same node, so repeated use
does not duplicate history. `window n` expands to `n-1` nested `pre` nodes.

`read` is the escape hatch for genuinely external state. The backtester supplies
all standard bar, account, and position state through explicit inputs instead.

### Recurrence

`recurrence body` creates a feedback knot that is `None` on the first bar. The
body runs on every bar and its result becomes the knot's value on the next
bar. A loop that needs a seed selects it while the knot is pending:

```ocaml
let bar, total =
  let open M in
  let open M.Ops in
  (* bar counter: 0, 1, 2, ... *)
  let bar =
    recurrence (fun prev ->
      cond (is_pending prev) !0. (prev + !1.))
  in
  (* cumulative sum of close *)
  let total =
    recurrence (fun prev ->
      cond (is_pending prev) close (prev + close))
  in
  bar, total
;;
```

Without a bootstrap, pending circulates forever:

```ocaml
let _dead = M.recurrence (fun prev -> M.map (fun x -> x +. 1.) prev)
```

This is intentional: bootstrapping is explicit, so a loop only starts producing
values when its own body says it has a valid seed. `Indicator.ema` and
`Ta.atr` use the same pattern internally. `tick` is a prebuilt counter starting
at 0.

### Indicators

`M.Indicator` provides:

| Indicator | Behaviour |
| --- | --- |
| `sma n s` | rolling mean; pending until `n` samples exist |
| `ema n s` | seeded by `sma n s`, then `alpha = 2/(n+1)` |
| `highest n s`, `lowest n s` | current bar plus `n-1` previous bars |
| `crossover a b` | `pre a < pre b && a > b` (strict, single-bar pulse) |
| `crossunder a b` | `pre a > pre b && a < b` |
| `bars_since c` | `0` on a true bar, then `1, 2, ...`; pending before the first true |
| `min`, `max` | pointwise float minimum / maximum |

`crossover` and `crossunder` never count equality on either bar as a crossing.
They are pending during warmup. See `examples/temp.ml` for the exact truth
table.

`Ta.Make` adds bar-aware indicators; currently:

- `tr` — true range, using `pre close`
- `atr n` — Wilder-smoothed true range, seeded by `sma n tr`

A strategy reaches all of these as `S.Ta` (see `RheoTrading.Strategy.S`).

### Compilation model

`compile ()` freezes the graph: no node may be created after it, and a
`Dsl.Make ()` instance can be compiled only once. `compile` returns a
first-class machine:

```ocaml
module M = Dsl.Make ()
let close = M.input ()
let fast = M.Indicator.ema 10 close
let slow = M.Indicator.ema 30 close
let golden = M.Indicator.crossover fast slow
module R = (val M.compile ())

let () =
  Array.iteri
    (fun i c ->
       R.step [ M.Set (close, c) ];
       match R.value golden with
       | Some true -> Printf.printf "bar %d: golden cross\n" i
       | _ -> ())
    [| 100.; 101.; 102.; 103. |]
```

The compiler:

- collects every node of the graph and orders it by its dependency rank
  (`Pre` adds one level, `Rec` ranks above its body);
- lays float and generic values out in flat arrays (current and previous
  buffers) and turns each computational node into an instruction;
- wires each `Rec` knot to its loop, so `Knot` reads the loop's previous result;
- initializes constants and pure values in both buffers;
- drops nodes that need no instruction (`Undefined`, `Const`, `Pure`,
  `Input`).

Each `step` validates every setter first (same graph, input node, all inputs
set exactly once), then swaps the current/previous buffers, writes the inputs,
and executes the instruction array. A failed step leaves the runtime untouched.
`value` checks graph ownership and maps `nan` back to `None` for float signals.

Because the runtime is just flat arrays and a fixed instruction list, a step
is array indexing and in-place function application. The tests in `test/`
exercise the semantics; `examples/breakout.ml` walks through a subtle
bootstrapping failure and its fix.

## Extending the DSL

The AST is intentionally small (`lib/ast.ml`): `Undefined`, `Input`, `Const`,
`Pure`, `Pre`, `Knot`, `Rec`, `Map`, `Map2`, `Gmap`, `Gmap2`. Derived
combinators are built from these rather than added to the AST.

To add a new primitive node:

1. add its constructor to `Ast.def`;
2. handle it in `Registry.check_operands` and `Registry.rank_of`;
3. add a machine instruction in `Machine` and a case in `Machine.compile` and
   `Machine.exec`;
4. expose the combinator in `Dsl_intf.S` and implement it in `Dsl.Make`.

Only `Pre` is hash-consed, via `signal.pre_child`; other nodes are fresh each
time.

## Test suites

`dune runtest` runs two executables that compare the live machine against
hand-computed arrays:

- `test/test_strategy.ml` — `bars_since`, `highest`/`lowest`, `map`,
  mixed-type steps, recurrence counters, and `value_when`;
- `test/test_loop.ml` — SMA/EMA seeding, nested recurrences, explicit and
  missing bootstraps, latch semantics, `tick`, and generic inputs.

Both exit non-zero on a mismatch. The examples are also executable
documentation: `examples/temp.ml` covers strict crossover behaviour, and
`examples/breakout.ml` demonstrates why event-driven loops must seed their
knot inside the recurrence body.

## Gotchas

- `nan` is the pending marker for float signals, so a real `nan` input is
  indistinguishable from "not available".
- `cond` requires a resolved condition; if the condition is pending, the result
  is pending regardless of the branches.
- Every input must be supplied exactly once per `step`; partial steps are
  rejected before any state changes.
- `compile` is one-shot and freezes the graph; build every signal before it.
- Signals belong to exactly one `Dsl.Make ()` graph; mixing graphs fails at
  construction and again at `step`/`value`.
- Recurrences that use `prev` must bootstrap themselves; a pending value
  propagates through arithmetic forever.
