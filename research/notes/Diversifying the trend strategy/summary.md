# A short straddle is the one partner that helped chandelier

Studied 16 December 2026. Question: which second strategy, uncorrelated or negatively correlated with chandelier, improves the combined risk-adjusted return?

**Answer:** a short at-the-money NIFTY straddle, sold only when implied volatility is above realised. Its correlation with chandelier is -0.35. On a ₹10L account with one lot of each, Oct 2021 to Nov 2026, after costs:

| ₹10L account | CAGR | Volatility | Sharpe | Max drawdown | Calmar | Worst month |
|---|---|---|---|---|---|---|
| chandelier | 23.9% | 13.4% | 1.67 | -12.6% | 1.89 | -5.0% |
| chandelier + 1 straddle | 25.9% | 11.8% | 2.02 | -8.8% | 2.94 | -6.5% |

The gain comes mostly from the negative correlation. The straddle's own edge is thin and unproven (Sharpe 0.63, t = 1.4).

## Why it fits

Chandelier behaves like a long straddle. On 2010-21 futures its correlation with the index's direction is 0.01, and with the size of the day's move 0.44. It loses 32 bp on the quietest fifth of days and makes 88 bp on the most active fifth. A short straddle earns on the quiet days.

## The rules

Once a day at 15:25, on the front monthly expiry:

1. Sell the at-the-money call and put if India VIX x 0.9 is above the index's 20-day realised volatility (open about 72% of days).
2. Re-strike when the forward is one entry premium away from the strike, if the gate is still open.
3. Close one session before expiry.

Costs: 0.5% of each leg's premium per fill, plus fees. `research/analysis/gated_straddle.py` reproduces the numbers.

## Evidence

- **Frozen first.** The rules were fixed from 2008-21, priced from India VIX, then run once on the real option prices. That model tracks the real straddle's daily P&L at a correlation of 0.95 without re-striking and 0.74 with it.
- **Both eras improve** (straddle at 35% of chandelier's risk): 1.87 to 2.23 on 2021-26, and 1.52 to 1.70 on 2010-21.
- **Neighbouring settings:** 38 of 40 comparisons improve the combined Sharpe. The two failures are re-striking at 0.6 premiums (2021-26) and never re-striking (2010-21).
- **Doubled slippage** (1% a leg): 1.87 to 2.19.
- **Bootstrap of the gain in Sharpe, 2021-26:** +0.36, 90% range +0.12 to +0.59. It does not allow for the other ideas tried.
- **Prices of a held strike** are modelled once the index leaves it. Against real Nov-Dec 2026 quotes the model is 0.1-0.3% of premium too high, which counts against the strategy.

## Weak points

- **The edge may be gone.** July 2024 to November 2026 alone gives a straddle Sharpe of 0.09. The mix still improved, 2.08 to 2.22.
- **2025 was worse with it:** +13.9% against +20.9%. One straddle lot lost ₹46,000.
- **Tail.** The worst modelled day is 18 May 2009, -10.4% of the index, or about ₹1.7L a lot today. August 2015 and March 2020 had days of -5.2%, about ₹86,000 a lot. Chandelier made money on 7 of the straddle's 8 worst days of 2010-21, but far less than the straddle lost on the largest ones.
- **Wings removed the edge** in 2008-21 (Sharpe -0.03 against 0.34).
- **Size.** A lot is about ₹16.5L of index. The 35% risk weight is one lot per ₹15-17L, so one lot on ₹10L is oversized.
- **Not independent of earlier looks.** Ungated straddles had been examined on Oct 2021 to Jun 2024 before the rules were frozen.
- **Margin was not checked.**

## What was rejected

| Idea | Result |
|---|---|
| Daily mean reversion (RSI, z-score, buying dips) | Weak or negative after costs, 2010-21 |
| Buying when VIX is stretched | No edge, 2010-21 |
| Month-end buying | Half of it was the futures file's roll jump |
| Slow daily trend | Sharpe up to 0.5 long-only, adds nothing to the mix |
| Intraday fades | Lose: intraday moves continue |
| Late-day momentum + buying weak closes | Sharpe 1.24 in 2010-21, **-0.47 on 2021-26**; frozen first, and it failed |
| Ungated or frequently re-struck straddles | Negative in most versions, 2008-21 |
| chandelier on gold, silver, copper and crude, daily | Correlation 0.00, but Sharpe 0.01 since 2021; lowers the mix |
| chandelier on BTC, ETH, ES, NQ, JPN225 | Loses after taker fees on BTC and ETH, flat on ES; NQ 0.55, JPN225 0.82 |

Late-day momentum fell from 11.3 bp gross a trade to 4.0 bp, against a 3.5 bp round trip.

## Data trap

`nse/nifty-futures/30m` is not back-adjusted. The session after each monthly expiry opens about 43 bp higher on average from the change of contract, which flatters anything that holds longs over it.

## One-minute mean reversion: no edge

Studied the same day. Signals came from regular-session spot one-minute bars, fills from the synthetic one minute later. Rules were chosen on Oct 2021 to Jun 2024 and checked on Jul 2024 to Nov 2026. A round trip costs about 3.4 bp, or 1.9 bp at the spreads measured on the live tapes.

| Idea | Result |
|---|---|
| Fading 3 to 240 minute moves, held 5 to 120 minutes | Nearly all between -3 and +2 bp gross for ordinary moves; none covers the cost |
| Fading 1 to 5 minute spikes | Mostly negative: the move carries on |
| Reverting to the session's mean price | -3 to -5 bp gross |
| Fading the opening gap or drive | Mostly negative |
| Price crossing back inside yesterday's range | +7.2 bp in the design half, **-0.9 bp in the sealed half** (net Sharpe -1.00) |
| Front against next-month synthetic | +18 bp on last-traded prices, **nothing on real quotes** |

The calendar spread's apparent stretches are stale next-month prints. On six days of recorded bids and asks its standard deviation around an hourly median is 0.8 bp, against 5.1 bp on last-traded prices.

**`mean_revert`'s backtest profit is bad data.** `nse/nifty/1m` holds 49,186 bars outside regular sessions (nights, weekends and wrong prices, mostly 2021-22), and `spot-1m` feeds all of them to the strategy. Without costs, its Sharpe is 1.61 as recorded and -0.82 on regular sessions only. The 30-minute `spot` scenario keeps session hours but still includes 1,021 bars from 7 days when options did not trade. Synthetic backtests and live runs use other data.
