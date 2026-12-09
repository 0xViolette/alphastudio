# Changed code means a fresh start, allowed only when the account is flat

Narrowed by ADR 0014: only the strategy build pins a run; a change to Python resumes.

Supersedes the binary-acceptance part of ADR 0004.

A run resumes only on the exact strategy build that started it: the event log header carries the executable's digest. Any other build starts a fresh run, in a new run directory, with its own warmup and the configured capital. We rejected "accept the new binary and carry on", because a restored strategy whose code changed has state that the new code never produced, and nothing can show that the two agree.

A fresh run's ledger is flat, so the engine first asks the venue for positions and refuses to start (exit 3, no run directory left behind) if the account holds anything. Code therefore changes only when flat. A position opened by the old code is managed by the old code, by resuming the old run, until it closes. Nubra UAT clears positions overnight, so a UAT run starts fresh each morning.

Each strategy is its own executable, so adding or editing one strategy never changes another's digest. The event log also records the strategy's decisions at each bar (orders, observed values and the shadow backtest's fills), not only bars and fills; see ADR 0012.
