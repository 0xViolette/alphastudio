# MCX: one weak lead, nothing to build yet

Studied 19 December 2026. Question: is there an active MCX strategy, uncorrelated with NIFTY chandelier, that earns on its own and improves the pair? Limits: ₹10-25 lakh, defined risk.

**Answer:** not one worth trading yet. The only survivor is chandelier itself, unchanged, on one or two bars a day in gold, silver and crude. In rupees its Sharpe is about 0.4 to 0.6 after costs, its correlation with NIFTY chandelier is zero, and it lifts the pair's Sharpe by 0.03 to 0.10. All of it rests on stand-in prices, not MCX's own.

## The lead

Minute data for 2010 to 2026 (crude has a hole from January 2024 to mid-2026), converted to rupees with ECB rates, import duty added and rupee interest taken out, planned costs:

| Bars a day | 2010-18 | 2019-21 | 2022-26 | All | NIFTY chandelier with 35% of its risk in this |
|---|---|---|---|---|---|
| 1 | 0.32 | 0.86 | 0.24 | 0.39 | 1.53 to 1.56 |
| 2 | 0.48 | 0.91 | 0.59 | 0.59 | 1.53 to 1.63 |
| 4-hour bars | 0.18 | 0.00 | 0.89 | 0.37 | 1.53 to 1.53 |

**For it**
- The rules were tuned on NIFTY, so these markets are new to them.
- Dollar prices give 0.56 on one bar a day. Scrambled daily moves give 0.00 on average and 0.27 at best.
- Other channel, average, stop and trail settings were all positive in every period, in dollars and (five tried) in rupees.
- A separate minute-by-minute simulator matches the OCaml engine (daily correlation 0.99).

**Against it**
- One bar a day has t = 1.6. Slow bars were tried only after the planned 60-minute version failed.
- Crude lost in 2022-26 in dollars. Adding copper and gas takes 2022-26 to 0.06.
- Doubling costs takes it from 0.39 to 0.30.
- A futures stop does not cap the loss: MCX is shut from 23:30 to 09:00 and at weekends. The worst crude trade lost 29.7% of price.

## Rejected, after costs

The plan was fixed before any result was seen. Sharpe for 2010-18, 2019-21 and 2021-26:

| Idea | Result |
|---|---|
| Daily trend, six markets, long and short | -0.07, 0.26, -0.43 |
| The same, long only | -0.19, 0.70, 0.28 |
| Top two against bottom two, 125 days | 0.27, 1.62, 0.18. Positive, but the pair gets worse since 2021 and nearby settings are weak |
| Gold/silver ratio reversion | -0.13, -1.00, 0.12 |
| Always short gas | 0.40, -0.15, 0.31, with days of 15-20% against it |
| US-session breakout, no overnight | Negative in eight of nine cases |
| Late-session momentum | Negative everywhere |
| Chandelier, 30 and 60 minutes | Positive before costs (about 0.7 to 2.2), negative after: 400 to 800 fills a year |

Costs assumed a side: gold 3 bp, silver and copper 4, crude 6, gas 8.

Published Indian evidence reports momentum profits on MCX after costs, but stops at [2017](https://ajba.um.edu.my/article/view/19492) and [2016](https://econpapers.repec.org/RePEc:ids:afasfa:v:11:y:2021:i:1:p:131-150). Read as abstracts only.

## Can it be traded?

- Nubra's SDK documents MCX for data, history and orders. Whether the account has it enabled is unchecked. Intraday history goes back 3 months.
- Contracts and overnight margins, December 2026 ([Zerodha](https://zerodha.com/margin-calculator/Commodity/)): Gold Ten ₹1.24L / ₹12,000; Silver Micro ₹1.49L / ₹29,000; Crude Mini ₹72,000 / ₹23,000; Natural Gas Mini ₹90,000 / ₹19,000. Copper is ₹28L a lot, too large.

## Traps

- **Yahoo's USD/INR has bad prints.** Its daily moves reverse by 19% the next day; the ECB's do not. It turned the 4-hour result from 0.37 to -0.32.
- **GOLDBEES highs and lows on Yahoo are unusable** (0.92% typical range against gold's 0.50% in the same hours). Closing prices only give 1.85, which is the known inflation from stops filled inside a gap.
- **chandelier adds a fixed 0.05** to its channel. On gas at $3 that is 1.6%. Rescale small prices first.
- The 16 December note's "0.01 since 2021" on daily commodities is too harsh for gold and silver, which were positive on Yahoo's futures.

## Not verified

MCX's own prices, spreads, fees and the liquidity of Gold Ten and Silver Micro (its site refuses automated access); duty dates and Indian T-bill yields, both from memory; CTT at 0.01%, seen only in secondary sources.

## Next step, if any

Repeat the one- and two-bar tests on real MCX gold, silver and crude history. Drop it if the Sharpe is below 0.4 or the pair does not improve. The test scripts are temporary files.
