# OCaml is the strategy process; Python runs the live run

Supersedes ADR 0001 and ADR 0011. Narrows ADR 0010. Amends ADRs 0005, 0012 and 0013. ADRs 0002 and 0003 stand.

The OCaml side of a live run shrinks to what has to be identical to the backtest: stepping the strategy (`Stepper`), its working orders and trigger rules (`Orders`), the ledger it reads (`Ledger`) and back-adjusting at a rollover. It runs as `<strategy>.exe serve`, a child process that Python calls in lockstep over the strategy protocol (`docs/protocol/strategy.md`): one JSON input per line in, exactly one reply line out. It reads no files and has no clock.

Python owns everything else, as a functional core with an imperative shell:
- `market/` is a data layer with no live code and no I/O: instruments, the calendar, the quote book, the tick-to-bar fold, history to bars, fees, and the instrument model (`SyntheticFuture` now, futures later).
- `live/engine.py` is the pure core of a run: phases, the gate, rollover timing and the protocol's sequencing.
- `live/oms.py` executes baskets of legs (limits, reprices, leg completion, margin) and knows nothing about strategies.
- A broker implements two small protocols, `Feed` and `Venue`.
- The shell does the threads, sockets, files, clock and alerts, and decides nothing.

## Why ADR 0001's rejected option is now right

ADR 0001 rejected "Python engine, OCaml evaluating the strategy only" because trigger, fill and rollover semantics would live in Python and could drift from the backtest. That doesn't apply to this split:

- **Triggers, the ledger and back-adjustment stay in OCaml,** in the same `rheo-trading` code the backtest uses.
- **The backtest never modelled live execution.** It has no leg orders, limits, reprices, margin or positions, so moving them to Python can't drift from anything.
- **Bars, the ATM rule, the calendar and roll timing already come from Python on the backtest side** (`research/emitters/synthetic_events_emitter.py`). Live had a second copy of them in OCaml; now both copies are Python. Merging the two is deferred, not forgotten (`.scratch/live-boundary/issues/11`).

## What changes in the other ADRs

- **0005:** a strategy executable's subcommands are `backtest`, `serve` and `shadow`. The executable is still built once per strategy. The pipe protocol it rejected is back, but only between the strategy and Python's engine, and lockstep, so the strategy and the trigger logic can't get out of step. Both stay inside the process.
- **0010:** only the strategy build pins a run. A run resumes when its header's build equals the strategy executable's digest. A change to Python resumes, because what Python restores is logged facts, not state computed by code. Resume re-sends the logged conversation (bars, triggering ticks, executions, rollovers) to a fresh strategy process and refuses unless every reply equals the logged one.
- **0011:** warmup and backfill are still one mechanism of history requests and bars built by the live rules, now in `market/history.py`, driven by `live/engine.py`.
- **0012:** the views read the event log as before, now version 4: Python's own tagged JSON. The OCaml-shaped payloads are decoded once, in `live/protocol.py`.
- **0013:** the shadow backtest is still computed from the log after a run, by `<strategy>.exe shadow`, which reads a stream Python sends instead of the log file.

## Consequences

- Execution, data and broker changes don't change the strategy binary, so they don't force a fresh start, which needs a flat account. That matters for holding positions overnight in PROD.
- The two processes have a written contract with a golden transcript, which both test suites run.
- The switch was checked before the old OCaml engine was removed. On 25 generated market streams (371k inputs: trading, reversals, exhausted reprices, two rollovers, stale quotes, a venue outage, a warmup from history), the Python engine made the old engine's decisions in the same order. Two differences were accepted: positions are asked for once per intent, and `Rolled` is logged when a rollover begins. Nine of those streams, with the decisions, are kept as golden files (`live/golden/`, `live/test_golden.py`).
- Python guarantees part of the contract (the protocol's rules 5–10: sequencing, which ticks are offered, the book matching the ledger) that the strategy process can't check. Each of those rules has its own test.
- Until ticket 11 lands, the ATM, calendar and roll rules exist twice in Python: in the research emitter and in `market/`.
