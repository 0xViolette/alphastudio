# One strategy executable, backtest and live as subcommands

Amended by ADR 0014: the subcommands are `backtest`, `serve` and `shadow`, and Python drives `serve` over the lockstep strategy protocol (`docs/protocol/strategy.md`).

Each strategy is written once against a single module signature (bars, account, position, TA, order constructors, observe) and compiled into one executable with `backtest` and `live` subcommands. `backtest` keeps the existing stdin-to-CSV pipeline byte-identical; `live` links the engine into the same process. We rejected running the strategy as a subprocess driven over a pipe protocol (the deleted `docs/protocol/live.md` design) because it adds a second protocol and a process boundary between the strategy and the trigger logic that must stay in lockstep with it.
