# OCaml engine with thin broker adapters

Superseded by ADR 0014: OCaml is only the strategy process; Python runs the live run.

Live runs are driven by an OCaml engine that owns bar construction, order triggering, the ledger, risk checks and halts, reusing the fill and portfolio semantics of `rheo-trading`, the core shared with the backtest. Broker adapters (Python for Nubra, whose SDK is Python only) only translate market data and order instructions to and from a broker-neutral protocol. We chose this so that the rules deciding when and how a strategy trades exist once, in the same code the backtest uses, instead of being re-implemented beside each broker.

## Considered Options

- **All OCaml, calling Nubra REST/WebSocket directly**: rejected; reimplementing OTP auth and stream parsing is costly and fragile against SDK changes.
- **Python engine with OCaml evaluating the strategy only** (the deleted `execution/` attempt): rejected; trigger, fill and rollover semantics lived in Python and could drift from the backtest.
