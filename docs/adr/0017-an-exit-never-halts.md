# An exit never halts

Decided on 10 Dec 2026, after PROD day 1, from the execution research of 9 Dec (`research/notes/NIFTY synthetic execution and slippage/summary.md`) and issue 11 of `.scratch/live-after-prod`.

- **The problem:** an exit that failed halted the run, and the position lost its stop.
  - Before this, a closing basket failed like an opening one: on running out of reprices or completions, on a rejected order, or on a leg with no touch.
  - The run halted. A halted run still offers exits once the venue's positions agree.
  - But the strategy drops a stop once it triggers, and only puts it back at the next bar's close. So the position went up to 30 minutes without a stop.
- **A closing basket goes on where an opening one would fail.** That covers an exit, a reversal's close, and a rollover's square-off.
  - **Past its budget** of reprices or completions, it keeps repricing every timeout (3 s), until it fills or the market closes.
  - **A rejected order, or a leg with no touch,** is tried again a timeout later. The wait keeps a refusal that repeats from turning into a burst of orders.
  - **A rejection starts the room over** at 5 points, then 10 and 20 again. A limit too far past the touch may be what was refused. Day 1 only proved 5 points on PROD; Nubra's "aggressor limit" check has no published threshold; and NSE's ±40% band can refuse 20 points on a leg under ₹50 (a held pair's leg can get that cheap after a long trend).
  - **Its room stops at the last reprice's,** 20 points a leg at room 5 with 2 reprices. Without a cap, the room would double for every order. 20 points is inside NSE's ±40% band for any premium above ₹50.
  - **It alerts once,** the first time it goes on: `exit not filled, still trying: <why> on <order>`. The orders themselves are in the log.
- **Entries still halt.** Skipping an entry costs only the trade. A reversal's open basket starts with a full budget of its own once its close has filled.
- **Unchanged: an exit still fails, and the run halts, when the venue's state is unknown.** That's a cancel still unconfirmed, an order that failed to send (ADR 0015), or a fill it can't have had. Another order could double the close and open the opposite position, so the venue's positions decide (ADR 0015).
- **Unchanged at the close:** nothing is sent at or after F&O's close (15:30 then; 15:45 now, ADR 0021). An exit still going at the close ends with what filled, and its stop fires at the next open.
- **Cost:** while an exit goes on, the strategy hears nothing and bars wait for it to finish (rules 5 and 6 of `docs/protocol/strategy.md`). A refusal that never clears, such as an IP change, sends an order every few seconds until the close, so the operator must act on the alert.
- **To close by hand, stop the run first** (Ctrl-C cancels its open orders), then close the position in the Nubra app, then start fresh. An exit still going would otherwise keep sending orders, and one that filled after the hand close would open the position the other way.
