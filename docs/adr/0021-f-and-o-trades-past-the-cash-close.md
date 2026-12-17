# F&O trades past the cash close

Decided on 18 Dec 2026, after the monitor's price and chart disagreed after 15:30 (`.scratch/fo-close-1545`).

- **The market's hours:**
  - The cash market, and so the NIFTY index, still closes at 15:30.
  - F&O closes at 15:40 from Mon 3 Aug 2026 and at 15:45 from Mon 7 Dec 2026. Our option minutes and live tape show it.
  - `cal.NSE` holds these changes. A new one is one more entry there.
- **The bar that reaches the cash close runs on to F&O's:** 15:00–15:40, then 15:00–15:45, so a day keeps its 13 bars. Live bars, warmup, backfill and backtests all do this; days before 3 Aug are unchanged.
  - A bar of their own for the minutes after 15:30 was built first (18 Dec) and replaced the next day, before any live run used it. A 10–15 minute bar has a smaller range than the 30-minute ones, which pulls ATR down, and a 14th bar a day shortens every lookback.
  - Chandelier, synthetic, 3 Aug–18 Nov 2026: ₹15.6 lakh cut at 15:30, ₹12.1 lakh with the short bar, ₹18.6 lakh with the longer one. 73 days is a small sample; the reason is the bar's shape.
- **Entries and exits trade until F&O's close.** The index picks an entry's strike and no longer moves after 15:30, apart from one late print of its official close, which can be far from its last price (25,728.55 at 15:39 on 18 Dec, against 25,808 at 15:30). The engine ignores index ticks after the cash close, so the strike stays where the index left it, as in the backtest.
  - The index must have been fresh at the cash close. If it was stale then, or the run started after it, only exits trade.
  - A run started after the cash close takes the first index it sees, since without one there is no ATM pair to price the series, and so no exits.
- **A run keeps its hours as a fact.** A run's header records its session. A run started before the hours were known here takes the new ones on its next resume, as a logged `SessionChanged`, and keeps them on every resume after. Its earlier days stay as they were: a last bar that ended at 15:30 stands for that day's last bar, and the minutes after it aren't backfilled. On the PROD run they would have made a one-off short bar of 18 Dec's 15:30–15:45 and moved the short entry's stop from 25,676 to 25,732.
- **Views mark open positions at F&O's close.** The comparison bars each day in the hours the run had then.
- **Not modelled:** index contracts expiring that day close at 15:30. A run rolls the session before, so it never holds one then.
