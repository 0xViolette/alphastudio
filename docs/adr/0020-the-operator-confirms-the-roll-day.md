# The operator confirms the roll day

Decided on 13 Dec 2026. Keeps ADR 0011's rule that there is no holiday file.

- **The problem:** a rollover is due one session before expiry, at 15:20. The backtest counts sessions from its data. A live run can't see a holiday coming, so it counted weekdays, and when the day before expiry was a holiday it rolled at the next open, 09:15 on expiry day. They differed on 6 of the 61 expiries from October 2021 to November 2026, and the roll gap by 1 to 18 points.
- **Live follows the backtest.** From 7 days before a rollover, `uv run live paper` and `trade` ask whether the market is open on its planned day. A "no" moves it to the weekday before, and asks about that one.
- **The answer is a fact, `RollPlanned`,** so it is asked once per run and a resume keeps it. A fresh run asks again.
- **Without an answer** (no terminal, or a run left up since before that week) it rolls as before: on the planned day, or at the next open after a holiday.
- **Past rollovers,** which warmup and backfill back-adjust at, are counted in the sessions the index history shows.
- **A backfill across a rollover** uses when the run's last rollover happened, and its gap, from the log (24 Dec 2026). Worked out from the calendar, it would refuse to resume after one moved before a holiday.

**Considered**

- **A holiday file, copied from NSE each year:** rejected by the operator, who starts the run every morning and can answer.
- **Fetching NSE's list at the start:** rejected. A start would depend on a website.
- **Making the backtest roll like live:** rejected. Rolling at the open on expiry day is the worse rule.

**Cost:** a wrong answer moves the rollover to the wrong day, and nothing checks it. Only the planned day is asked about, so with `sessions_before` above 1 a holiday between it and expiry goes unnoticed; live runs use 1.
