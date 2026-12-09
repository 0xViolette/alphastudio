# Signals are back-adjusted at each rollover, and rollovers are invisible to the strategy

At each rollover the next-month synthetic sits about 0.5% (≈120 NIFTY points, 1.5–2 ATRs of a 30-minute bar) above the expiring one. Fed raw, that carry jump reads as a breakout and can trip stops about once a month. So at each rollover the engine (and the backtest, identically) rebuilds strategy state by replaying the signal history shifted by the roll gap, and the strategy keeps one continuous position: no entry/exit event, `entry_price` shifted by the gap, with the rollover's P&L and fees still flowing into the account. Because a strategy is a function that can be applied to a fresh graph, a rebuild is just a replay.

## Consequences

Strategy results differ from the earlier unadjusted research and must be re-validated. The rollover time is configurable (sessions before expiry plus time of day) so expiry-day and T-1 rolls can be compared in backtests.
