# A model-based partner for chandelier: test plan

Written 24 December 2026, 22:27, before any result of this study was computed. Agreed with the user the same evening.
Nothing below changes after a result is seen. Additions go at the end, dated, with the reason.

**Question:** is there a model-based strategy on F&O stocks or NIFTY that is decent alone and makes chandelier better?
"No" is a valid answer, and the bar does not move.

## The bar (agreed)

- **Alone, after costs:** Sharpe at least 0.8, and still a profit at double costs.
- **With chandelier:** Sharpe up by at least 0.2 at equal volatility, worst fall no deeper, better in most periods.
- A pass means *worth paper trading*. It is not proof.

Made exact: the version of each direction is **chosen on the choosing period only**, by Sharpe after costs. The bar is then
read on the **second look**. Headline pairing: two parts of risk to chandelier, one to the partner, by trailing 126-session
volatility known the day before. Periods for "most": 2010-12, 2013-15, 2016-18, 2019-20, then each year from 2022.

| | Choosing period | Second look |
|---|---|---|
| Stock ranking, momentum + gold, NIFTY model | 2010 - 2020 | 25 Oct 2021 - Dec 2026 |
| Opening-range short | May 2020 - 22 Oct 2021 | 25 Oct 2021 - Dec 2025 |
| Option-implied inputs | none (data from Oct 2021) | 2024 - 2026, exploratory only: cannot pass |

Chandelier is unchanged: futures backtest for 2010-20, synthetic at 0.5% slippage from Oct 2021 (1% as the stress).

**Already seen, so not blind:** momentum and reversal results to 2026 (23 Dec), the opening-range and momentum + gold results
to 2026 (24 Dec), and several failed NIFTY models. The second look is a check, not an unseen test. Only new data proves it.

## Tries: 12 a direction, 6 ways of combining, all counted and reported

### 1. Ranking F&O stocks
Universe: names in the previous month's F&O list (April 2020 on); before that, when no list is on disk, the 200 most traded
shares of each month end. Signal at the close, trade at the next day's average price. Rs 1 crore, 15 long and 15 short of
Rs 6.67 lakh each, a name is dropped once it falls out of the best 45, at most 4 a side from one sector, net beta hedged with NIFTY
futures. Models refit each January on everything earlier, with labels that reach into the test year removed plus 5 days.

Inputs (about 30, ranked within the day): past returns over 1 to 252 sessions with market and sector removed, volume and
its interaction with returns, volatility, beta, largest day, distance from the high, average-to-close move, sector moves,
the reaction on the busiest day. No company accounts: a quarter of the vanished companies have none, so a blank would tell the
model who later failed.

1. **Main:** ridge and trees averaged, 5-session target
2. Ridge alone
3. Trees alone
4. No fitting: equal average of reversal, momentum, calm and volume families
5. Main with a 20-session target
6. Average of the 5- and 20-session forecasts
7. Fast inputs only (up to 21 sessions), 5-session target
8. Slow inputs only (63 sessions and up, volatility, beta), 20-session target
9. Main, traded once a week
10. Long 15 only, NIFTY futures short against their beta
11. Intraday only: 5 long and 5 short, open to close, using the night's gap
12. Main with market-state inputs for the trees

### 2. Today's leads
Opening-range short, slots scaled to Rs 1 crore, charged with this study's own spread and impact model:
1. as found 2. shares trading Rs 100 crore a day or more 3. no stop 4. only after a gap down 5. 15-minute opening 6. ten slots
Momentum shares and gold with 35% of the money:
7. as found 8. split by equal risk 9. shares scaled to steady volatility 10. shares' beta hedged with NIFTY futures
11. momentum long and short in stock futures, plus gold 12. shares only while NIFTY is above its 200-day average

### 3. NIFTY model
Signal at the close, trade at the next open, sized to 15% volatility, at most twice the capital.
1. **Main:** ridge on breadth and price inputs, 5-session target 2. trees 3. their average 4. breadth inputs only
5. 1-session target 6. 20-session target 7. breadth without fitting 8. India VIX added (from 2014)
9. option-implied inputs, ridge 10. option-implied and breadth, trees 11. main, long or flat 12. open to close

### 4. Combining with chandelier
1. equal risk 2. equal risk, whole book held at steady volatility 3. equal rupees 4. weights from past Sharpe, half shrunk
to equal 5. least variance 6. a ridge model that sets each month's weights. All use past data only.
If nothing passes, these are run on the best of each direction and marked as exploratory.

## Costs, today's rates for every year
- **Stock futures:** STT 0.05% on sales, NSE 0.00183%, SEBI 0.0001%, stamp 0.002% on buys, GST 18% on fees, Rs 20 an order; half
  the bid-ask spread measured on Nubra quotes; impact 0.6 x daily volatility x sqrt(order / daily value). Every open position
  pays a full round trip at each monthly roll.
- **Shares intraday:** STT 0.025% on sales, stamp 0.003%, the rest the same with NSE 0.00307%. **Shares held:** as on 23 Dec.
- **NIFTY futures:** the same fees, 1 bp spread and slippage a side.

## Luck
Deflated Sharpe with all 42 tries counted. Block bootstrap (21 sessions) for the change in Sharpe with chandelier.
Checks on whatever passes: double costs, one more day of delay, half and double the holding buffer, without the best 5 days and
names, 10 / 7 / 5 / 3 contracts a side for smaller accounts, real lot sizes for 2020-25, 1% chandelier slippage.

## Additions

The times below were first written by guess and up to 53 minutes ahead; corrected at 23:02 from the session's log. The order did not change.

**24 December 2026, 22:48.** Seen by now: all twelve stock tries, the twelve leads and ten NIFTY tries, on their choosing periods only. Nothing
from the second look.

- **Trees** are scikit-learn's histogram trees, not LightGBM, which needs a system library this Mac lacks.
- **Try 11, intraday, is repriced.** It showed a net Sharpe of 9.2. Checked on 5,536 picks of 2018-20 with minute prices: 58 bp a trade from the
  official opening price, 25 bp from 09:16, 22 bp from 09:20. The opening print cannot be traded after it is known. The picks and
  the costs stay as they are; the entry becomes the 09:20 price and the exit the 15:15 price. Written before its net result is known.
  Minute prices exist for 2017-2025 and mostly for companies that still exist, so its choosing period is 2018-20 and its second
  look ends in December 2025. A pick without minute prices is not traded.
- The first eleven stock tries lose to costs: gross Sharpe 1.1 to 2.9, net at most 0.69. Trading only when the forecast beats the cost is the
  obvious next idea. It is not in the list of twelve, so it is not run here; it belongs in a new plan.

**24 December 2026, 22:49. Picks, locked before the second look:** stocks 4 (unfitted, 0.69); opening range 2 (Rs 100 crore a day, 2.14);
momentum and gold 7 (as found, 0.77); NIFTY 11 (long or flat, 0.01). The two leads have different choosing periods, so each has its own pick.
All 36 are then shown on the second look, but only the picks can pass.

**24 December 2026, 22:51. An unseen year.** The opening-range pick passed the bar on October 2021 - December 2025, dates that the study
which found it had already used. The minute archive ends there, so 2026 was never seen by anyone. If Nubra serves the minutes, the pick is run
on 1 January - 23 December 2026 with nothing changed: rule 2, the same costs. Whatever comes out is reported as the main evidence. Written
before any 2026 minute was fetched. F&O list: the last one on disk, November 2025, all year.

**24 December 2026, 22:57. A fourth direction, asked for by the user: neurotrader's videos.** Transcripts of 22 of the 23 were read (the one
on drawing trend lines could not be fetched). Twelve tries on NIFTY futures, 30-minute bars, written before any of them was run. Choosing
2010-2020, second look 25 October 2021 - 4 November 2026, where the bars end; the bar to pass, the costs and the volatility aimed at are
those of the NIFTY models. A signal at a bar's close is filled at the next bar's open; size is set when the position is opened. His numbers
are kept, in bars, unless said.

1. New highest or lowest close of 72 bars, always long or short.
2. The same, only after a losing trade.
3. Volatility that feeds itself (decay 0.1): in, along the move, when it passes its 95th percentile of 168 bars; out below the 5th. The range is first
   divided by the usual one at that time of day, as NIFTY has an open and Bitcoin has not.
4. Close beyond the 72-bar trend line, always long or short.
5. Trend-line breaks both ways, stop and target 3 ATR, at most 12 bars, taken when a random forest on his five inputs gives over 50%.
6. Flags by trend line, sizes 6, 12, 24 and 48 averaged, held for the flag's length.
7. Early inverse head and shoulders, the same four sizes, held for the head's width.
8. Support and resistance from a year of daily closes, crossed.
9. Visibility graph: path length of prices against that of their negative, 12 bars.
10. Shapes of 24 bars in 5 points, grouped; the best long and short group of the last two years traded for 6 bars in the next. Five seeds averaged.
11. NIFTY against Bank Nifty: distance from the 24-session average over ATR, less the bank's; in beyond 0.25, out at zero.
12. The model: ridge and trees averaged on his measures together (self-feeding volatility, ordering entropy, irreversibility, visibility paths,
    range against volume, distance from averages, trend-line slopes, ADX), once a day, for the next session.

Left out: candlestick search (he would not trade it), harmonic ratios (he calls the ratios pseudo-science and finds them weak), Ethereum's locked
value and crypto's volume clock (not NIFTY), and the ones without a rule. Luck now counts these 12 as well.

**His shuffled-price test**, for every fixed rule above on 2010-2020 (1,000 shuffles) and for a pick on the second look: bars are shuffled among days
within their time of day, gaps apart from bodies. A rule that noise beats more than 1% of the time in the choosing period, or 5% in the second,
is taken as luck. For the opening-range short the shuffle is of the shares: the same trade in random F&O shares of the same day and direction.

**24 December 2026, 23:04. How 2026 is read,** settled on December 2025, which both sources have, before any 2026 result: Nubra's first minute opens at
the first trade after the auction, the archive's at the auction price, so the exchange's opening price is put in its place. Of 387 shared
candidates the direction then agrees on 98.7%, the entry price on 96.9% and the exit on 94.3%. A session without its first five minutes (5 January
is one) is left out altogether, or its hole would also blank the 14 sessions after it.

**24 December 2026, 23:21. Results on 2026 and the video pick.** The opening-range short on the unseen year, unchanged: Sharpe 2.00, 1.09 at double costs,
292 trades. The twelve video tries on 2010-2020, net: 0.32, 0.32, -0.39, 0.27, 0.51, -0.18, 0.18, -0.15, -3.60, -1.48, -0.08, -0.22. The pick is 5,
trend-line breaks with the forest, below 0.8. Written before their second look.

**24 December 2026, 23:36. Done.** The video pick made -0.31 in its second look and fails. Shuffled prices, chance of doing as well: trend line 0.4%,
flags 2.6%, channel 5.5%, after a loser 8.6%, shoulders 36.6%, visibility 61.3%, loud markets 84.2%. The walk-forward shuffle was not run, because the pick
already fails on costs. Verdict: the opening-range short passes; momentum with gold misses on drawdown; no model passes.
