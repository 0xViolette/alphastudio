# Exact rules, costs, data traps and code

For rebuilding any part of the [study](summary.md) without rereading the code.

## The opening short, rule 2, as tested

1. **Shares:** in NSE's F&O list for the month (for 2026, the list of November 2025). Open above ₹100, 14-day ATR above ₹2, 14-day average turnover ₹100 crore or more.
2. **Signal at 09:20:** the 09:19 close is below the day's open, and volume from 09:15 to 09:19 is at least 5 times its mean over the previous 14 sessions. A session missing from those 14 rules the share out.
3. **Choice:** the five highest volume ratios. A share that never triggers leaves its slot empty.
4. **Entry:** from 09:21 to 15:14, sell short when the price touches the low of 09:15 to 09:19. The fill is that low, or the minute's open if it is worse. One entry a day.
5. **Size:** the smaller of a fifth of the capital, the quantity that loses 1% of that slot at the stop, and 0.5% of the volume of the first five minutes. Whole shares.
6. **Exit:** half the ATR above the fill, or the 15:15 open. If a minute holds both entry and stop, it counts as stopped.

It comes from `research/opening_range/` (Zarattini, Barbon and Aziz, 2024), where the long side and the two-sided rule lose money. That study's version asks for ₹10 crore a day, a million shares a day and has no cap on size.

## Momentum and gold, rule 7

35% of the capital, half in GOLDBEES and half in 20 shares; the rest is free as margin. Shares are rebalanced every 21 sessions, averaged over four starting days. Shares: among the 300 most traded, beta to NIFTY of 1 or less, ranked by the average of 12-, 6- and 3-month returns without the last month and 12-month return per unit of risk. A share is sold once it leaves the best 40. Returns are over cash.

## The share-ranking models

- **Rows:** each F&O share each day (before April 2020, the 200 most traded). 33 inputs, ranked within the day from -1 to 1.
- **Inputs:** own returns over 1 to 252 sessions with market and sector removed, volume and volume times return, the move from the average price to the close, sector moves, volatility, beta, distance from the 52-week high, liquidity, the reaction on the busiest day. No company accounts: a quarter of the vanished companies have none, so a blank would reveal who later failed.
- **Target:** return from the next day's average price over 5 or 20 sessions, less market and sector, per unit of risk.
- **Models:** ridge, and histogram trees (200 rounds, 8 leaves, 1,000 rows a leaf). Refitted each January on all earlier years, with 5 sessions left out besides the label's length.
- **Book:** 15 long and 15 short stock futures of ₹6.67 lakh, held until out of the best 45, at most 4 a side from a sector, beta hedged with NIFTY futures.

The NIFTY models use 8 price inputs, 11 breadth inputs and 6 option inputs, aim at 15% volatility and hold at most twice the capital. The list is in `nifty.py`.

## Costs

- **Stock futures:** STT 0.05% on sales, NSE 0.00183%, SEBI 0.0001%, stamp 0.002% on buys, GST 18% on fees, ₹20 an order. A full round trip at every monthly roll.
- **Shares within the day:** STT 0.025% on sales, stamp 0.003% on buys, the smaller of 0.03% and ₹20 brokerage an order.
- **Spread:** half of it measured on Nubra quotes of 9 and 22 December 2026 (378 contract-days), by turnover and volatility. About 18 bp a round trip for stock futures.
- **Impact:** 0.6 x daily volatility x the square root of order over daily turnover.
- **NIFTY futures:** about 3.8 bp a side in all.

## Data traps

- **Nubra's first minute opens after the auction.** The archive's opens at the auction price. The exchange's official open has to replace it, or the 09:20 direction differs on 10% of candidates and the trigger on 26%. Afterwards direction agrees on 98.7%, trigger 91.7%, entry 96.9%, exit 94.3%.
- **Volume from Nubra is cumulative** and adjusted prices are in today's units, so a later split has to be undone.
- **Sessions without the first five minutes** (5 January, 1 February, 8 November 2026) must be dropped for everyone, or they blank the next 14 sessions.
- **LTIM and ICICIPRULI** have no 2026 minutes under those names.
- **The opening print cannot be traded** by a signal that uses it. This gave the intraday model a false Sharpe of 9.
- **"Filled 0 minutes after"** is look-ahead too: the minute's open comes before the break.
- **NIFTY 30-minute futures bars** are labelled at their end (09:30 to 15:30, 13 a day), run from January 2010 to 4 November 2026, and include evening sessions to drop. Bank Nifty starts in February 2012.
- **The minute archive** for shares ends in December 2025 and is mostly companies that still trade.

## Code

All in `research/partner_models/`.

| File | What it does |
|---|---|
| `bar.py` | The pass mark: Sharpe, falls, pairing with chandelier at equal volatility |
| `inputs.py`, `models.py`, `book.py`, `stocks.py` | Share-ranking inputs, models, the futures book with costs, the 12 tries |
| `leads.py` | The opening short and momentum with gold, 12 tries |
| `nifty.py` | The NIFTY models, 12 tries |
| `neuro.py` | neurotrader's ideas, 12 tries, and the shuffled-price test |
| `combine.py`, `checks.py` | Combining with chandelier; doubts about the two simple rules |
| `unseen.py` | 2026 minutes from Nubra and the opening short on them |
| `quotes.py`, `intraday_check.py` | Spread measurement; proof that the intraday model's Sharpe of 9 was false |
| `report.py`, `page/` | The report page |
| `test_*.py` | 22 tests, many of them for look-ahead |

- `neuro.py` needs numba, whose newest version does not install on this Intel Mac: `uv run --no-build --with "numba<0.63" --with scikit-learn python -m research.partner_models.neuro`.
- LightGBM needs a system library this Mac lacks, so the trees are scikit-learn's.
- Results are cached in `.scratch/partner-models/cache/` (743 MB, not in git). Deleting it means fetching 2026 again and refitting the models. The figures survive in [results.md](results.md).
- The share archive, daily files and F&O lists come from `research/opening_range/` and `research/equities/`.

## Paper trading, if it is wanted

Record for each signal: the time of the break, bid, ask and depth then, whether the broker allowed the short that morning, the fill at 1, 2 and 5 minutes, and the margin left beside chandelier. At twice the costs assumed here it adds almost nothing to chandelier (0.09), so the fills decide it.
