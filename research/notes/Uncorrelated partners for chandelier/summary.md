# The best partner for chandelier is the collateral, then a small weekly iron condor

Studied 19 December 2026. Question: which second strategy, with a known maximum loss, gives chandelier a better risk-adjusted return on ₹10-25 lakh?

**Answer:** first, stop leaving the margin money in cash. Put about half of it in pledged ETFs (low-volatility stocks, momentum stocks, gold) and keep the other half in liquid ETFs. Second, if its live costs pass a test, add one or two weekly NIFTY iron condors. The condor earns about nothing alone. It helps because it wins when chandelier loses.

₹20L account, 26 Oct 2021 to 18 Nov 2026, after modelled costs, before tax. Sharpe is over T-bills.

| | Sharpe | CAGR | Volatility | Max drawdown | Worst month |
|---|---|---|---|---|---|
| chandelier, rest in T-bills | 1.90 | 39.0% | 15.1% | -8.5% | -5.8% |
| + half the capital in pledged ETFs | **2.11** | 44.5% | 15.5% | -10.0% | -7.0% |
| + 2 weekly condors | **2.16** | 39.3% | 13.2% | -7.1% | -4.4% |
| + both | **2.30** | 44.7% | 14.2% | -9.0% | -6.4% |

On ₹10L: 1.70 alone, 1.91 with the ETFs, 1.94 with one condor, 2.07 with both.

| Rank | Candidate | Correlation with chandelier | Own Sharpe | Combined Sharpe | Confidence |
|---|---|---|---|---|---|
| 1 | Pledged ETFs under the F&O margin | -0.14 (2021-26), -0.05 (2010-21) | 0.67, 0.72 | 1.90 to 2.12; 1.37 to 1.56 | Medium |
| 2 | Weekly NIFTY iron condor, wide wings | -0.53 | -0.01 | 1.90 to 2.19; only 1.86 to 1.92 in 2019-21 | Low to medium |
| 3 | Monthly NIFTY iron fly, wide wings | -0.25 | 0.26 | 1.90 to 2.05; **no gain in 2010-21** | Low: watch, do not trade |

There is no fourth. Nothing else passed on cost, contract size or evidence.

**How to read this note.** "My test" means I ran it on exchange or index-provider data. "Inference" means my own reasoning. Everything else carries a link to a source I opened. In rank 1 the combined figure holds half the capital in ETFs. In ranks 2 and 3 the options carry 35% of chandelier's risk, so the Sharpe differs slightly from the whole-lot table above.

## 1. Pledged ETFs under the F&O margin

**The idea.** Chandelier needs margin, not cash. NSE Clearing accepts ETFs as collateral. So the same rupee can earn a stock or gold return and support the futures-style position.

**Why it should earn.** This is mostly ordinary reward for holding stocks and gold, plus two known stock tilts.

- **Low volatility.** Investors who cannot borrow overpay for risky stocks. In India the low-beta factor was significant and stronger than size, value and momentum ([Agarwalla et al. 2014, IIMA](https://iima.ac.in/sites/default/files/rnpfiles/5848695332014-07-01.pdf)). Long-short, before today's costs.
- **Momentum.** India's winners-minus-losers factor made 10.96% a year with 17.30% volatility, but its worst drawdown was 62% ([IIMA factor library](https://faculty.iima.ac.in/iffm/Indian-Fama-French-Momentum/)). Gross and long-short, so a small account cannot collect it directly.
- **Gold.** It has no earnings. It is here because it moves separately from stocks. Low real returns have tended to follow high real gold prices ([Erb and Harvey 2013](https://people.duke.edu/~charvey/Research/Published_Papers/P113_The_golden_dilemma.pdf)), so do not expect the last five years again.

**Why it is uncorrelated.** Chandelier trades both ways and cares about the size of a move, not its direction. The ETFs care about direction over months. My test: the one-year rolling correlation stayed between -0.26 and +0.14. On chandelier's 20 worst days the ETFs rose on 15.

**Evidence (my test, [NSE Indices total-return data](https://www.niftyindices.com/reports/historical-data); gold from Yahoo GOLDBEES prices).** Half the capital, equal parts, 0.4% a year ETF cost:

| Half the capital in | 2010-21 (1.37 alone) | 2021-26 (1.90 alone) |
|---|---|---|
| Low Vol 30 + Momentum 30 + gold | **1.56** | **2.12** |
| Low Vol 30 + gold | 1.49 | 2.14 |
| Low Vol 30 + Momentum 30 | 1.58 | 1.97 |
| Low Vol 30 only | 1.52 | 1.98 |
| Momentum 30 only | 1.60 | 1.89 |
| Gold only | 1.33 | 2.05 |

- **The gain had a different cause in each era:** stock tilts in 2010-21, gold in 2021-26. That is the case for holding all three, not the best one.
- **Bootstrap gain** (before ETF cost): +0.20 (90% range +0.05 to +0.36) in 2010-21, and +0.23 (-0.02 to +0.46) in 2021-26.
- **A quarter of the capital** gets most of it: 1.49 and 2.05.
- **Plain NIFTY 50** adds little: 1.39 and 1.89.

**On real ETF prices** (checked afterwards, half the capital; Yahoo prices adjusted for distributions):

| Holding | Period | Combined Sharpe | 90% range of the gain |
|---|---|---|---|
| LOWVOLIETF + MOMENTUM + GOLDBEES | Aug 2022 to Nov 2026 | 1.83 to 2.08 | -0.02 to +0.50 |
| LOWVOLIETF + GOLDBEES | Oct 2021 to Nov 2026 | 1.90 to 2.13 | 0.00 to +0.44 |
| LOWVOLIETF + GOLDBEES | May 2018 to Oct 2021, futures data | 1.81 to 1.96 | -0.16 to +0.44 |

These are within 0.03 of the index-data results. The momentum ETF made 9.2% a year against its index's 13.0%, so low volatility plus gold is the simpler and safer pair to start with.

**Biases.** Low Vol 30 launched in [July 2016](https://www.niftyindices.com/Factsheet/Nifty100_LowVolatility30.pdf) and Momentum 30 in [August 2020](https://www.niftyindices.com/Factsheet/Factsheet_Nifty200_Momentum30.pdf). Earlier history is a backtest by the index owner. Only 2021-26 is live for both, and it is the weaker era for the stock part. I looked at about a dozen holdings before choosing this mix.

**Does it still work?** Partly. Over five years to 30 November 2026 Low Vol 30 returned 11.66% a year ([factsheet](https://www.niftyindices.com/Factsheet/Nifty100_LowVolatility30.pdf)), Momentum 30 returned 10.09% ([factsheet](https://www.niftyindices.com/Factsheet/Factsheet_Nifty200_Momentum30.pdf)) and NIFTY 50 returned 10.29% ([factsheet](https://www.niftyindices.com/Factsheet/ind_nifty50.pdf)). So momentum has lost its lead.

**Fit with ₹10-25 lakh.**

- **Rules.** At least half of the collateral must be cash or cash equivalent. Liquid ETFs, overnight funds and government securities count as cash equivalent. Equity ETFs do not ([NSE Clearing, January 2026](https://www.nseclearing.in/sites/default/files/2026-01/collateral.pdf)).
- **Haircuts on 18 December 2026:** LOWVOLIETF 9%, MOM30IETF 9%, GOLDBEES 10.2%, LIQUIDBEES 5% ([NSE Clearing file](https://nsearchives.nseindia.com/content/equities/APPSEC_COLLVAL_18122026.csv)). A broker may apply more.
- **₹20L example (inference):** ₹10L of ETFs gives about ₹9L of collateral, matched by ₹10L in liquid ETFs and cash. Chandelier at 3 lots plus two condors needs about ₹7.2L.
- **Positions:** three ETFs, rebalanced once or twice a year.
- **Keep real cash too.** Pledged units do not pay losses or option premium (inference). One large broker charges 0.035% a day when the cash half falls short ([Zerodha](https://support.zerodha.com/category/console/portfolio/pledging/articles/what-is-pledging)).
- **Liquidity on 18 December 2026:** MOM30IETF traded ₹1.5 crore, LOWVOLIETF ₹3.3 crore, GOLDBEES ₹225 crore ([NSE bhavcopy](https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_20261218_F_0000.csv.zip)). Use limit orders.

**Is the loss defined?** Only in the weak sense: you cannot lose more than you put in. No stop protects an overnight gap. My test: Momentum 30 fell 68% in 2008, the mix fell 22% in March 2020, and gold fell 32% between January and November 2026. At half the capital, a 22% fall costs 11% of the account. If a hard limit is needed, hold a quarter, or buy NIFTY puts and accept the cost (not tested).

**Cheapest decisive test.** Ask the broker in writing for its accepted list, haircuts and interest for these three ETFs. Pledge one small lot and watch the overnight F&O margin. The table on real ETF prices is done and passed, above.

**What kills it:** the broker rejects the ETFs, or its haircut is above about 25%.

## 2. Weekly NIFTY iron condor, wide wings

**The trade I tested.** On the session before each weekly expiry, at the close:

1. Close the old condor.
2. Sell the next expiry's call and put one standard deviation out. The standard deviation is the at-the-money straddle divided by 0.8.
3. Buy the call and put 1.8 standard deviations out. These wings fix the maximum loss.

**Why it should earn.** Option buyers pay for protection and for lottery tickets. SEBI found that about 97% of individual traders mainly buy options, and that 87.7% of individuals lost money in FY26 ([SEBI, August 2026](https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1787236407005.pdf)). But professionals are on the same side as you:

- The premium in India pays only writers with low enough costs ([Garg and Vipul 2015, abstract](https://ideas.repec.org/a/wly/jfutmk/v35y2015i9p795-812.html)).
- It is mainly pay for overnight risk. Intraday option-selling returns were negative ([Bhat, Pandey and Rao 2024, abstract](https://ideas.repec.org/a/wly/jfutmk/v44y2024i8p1320-1337.html)).

**Why it is opposite.** Trend following pays like a straddle ([Moskowitz, Ooi and Pedersen 2012](http://docs.lhpedersen.com/TimeSeriesMomentum.pdf)). Its payoff also resembles a variance swap built from strangles ([CFM 2016](https://arxiv.org/pdf/1607.02410)). A condor is short that shape. My test: on the condor's 20 worst days, chandelier made money on all 20, 2.05% on average.

**Evidence (my test, [NSE daily F&O files](https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_20261218_F_0000.csv.zip), today's taxes, slippage of 0.5% of premium or 0.15 points a leg).** 412 trades since February 2019:

| Period | Own Sharpe | Correlation | Combined Sharpe |
|---|---|---|---|
| Feb 2019 to Oct 2021 | -0.36 | -0.43 | 1.86 to 1.92 |
| Oct 2021 to Nov 2026 | -0.01 | -0.53 | **1.90 to 2.19** |
| Jul 2024 to Nov 2026 | -0.35 | -0.54 | 2.07 to 2.26 |

- The average trade lost 1.1 points. It won 72% of the time. The worst trade lost 353 points, about ₹23,000 a lot.
- **Bootstrap gain, 2021-26:** +0.28, 90% range +0.07 to +0.51. It does not allow for the variants I tried.
- **Wing width, 2021-26:** 1.4, 1.6, 1.8, 2.2 and 3.0 standard deviations gave 2.00, 2.14, 2.19, 2.25 and 2.30.

**Weak points.**

- **It is a hedge, not an earner.** Never run it without chandelier.
- **Slippage decides it.** At 1%, 2% and 3% of premium a leg, the 2021-26 mix is 2.13, 2.03 and 1.92. In 2019-21 even 1% makes it worse than chandelier alone.
- **The exit day matters.** Closing one session earlier gives 2.06 in 2021-26 and 1.63 in 2019-21. Holding to expiry day gives 1.91 and 1.60. A solid effect would not move that much.
- **I looked at more than 20 option variants.** This was the best family, so expect less than the table shows.
- **Closing prices** are not quotes. The far wings trade thinly.
- **Abroad it has faded.** Cboe's S&P 500 iron condor index made 7.5% a year in 1990-2012 and 0.8% a year from 2013 to December 2026, collateral interest included ([Cboe data](https://cdn.cboe.com/api/global/us_indices/daily_prices/CNDR_History.csv), my calculation).

**Fit with ₹10-25 lakh.** One lot is 65 units. At the 18 December close, the 25,400/25,100-26,200/26,500 condor took in 80 points and could lose at most about ₹14,300. Over the whole test the median maximum loss was ₹16,700 a lot. Margin is about ₹0.80L a lot (my calculation from the [NSE Clearing SPAN file](https://nsearchives.nseindia.com/archives/nsccl/span/nsccl.20261218.s.zip) plus 2% extreme loss margin). Use one lot on ₹10L and two on ₹20L. On ₹10L, a second lot adds nothing (1.94 and 1.93).

**Data needed.** NSE's daily F&O files for history. Live bid and ask for the four legs from the broker for the real test.

**Cheapest decisive test.** For eight weekly rolls, record the live bid and ask of all eight fills at 15:25. Place no orders. Compare with the closing prices used here.

**What kills it:** real costs are more than about 13 points a trade above the model, its own Sharpe falls below about -1.0, or its correlation with chandelier rises above -0.25.

## 2b. Do profit targets and stops improve the condor? (added 19 December)

**Answer:** a stop checked once a day at the close helps. Profit targets and intraday stops hurt. Nothing turns the condor into an earner. The best managed version is monthly, and it replaces the weekly condor above as the hedge to consider.

The weekly grid of 368 variants was fixed before any result was seen: strikes, wings, targets of 25/50/75% of the credit, stops of 1x and 2x the credit, re-opening, and a volatility gate. It was chosen on February 2019 to June 2024 and judged on July 2024 to November 2026.

| Rule | Effect |
|---|---|
| Profit target | Worse in all three periods, and worse the tighter it is. Half-credit target against none: -0.09 combined Sharpe (90% range -0.14 to -0.04) |
| Stop at 2x credit, checked at the close | +0.14 over 2019-26 (+0.05 to +0.24), but 2.20 against 2.26 without it since July 2024 |
| Same stop, checked every minute | Lower than no stop in 2021-24 (1.94 against 2.10), level since (2.27 against 2.26). Modelled between closes, on the recorded synthetic future |
| Re-opening after a stop, volatility gate | No help |
| Own Sharpe above zero | 26% of variants in the first period, 6% in the second, 1% in both |

Costs are why. The plain weekly condor makes 3.5 points a trade before costs and loses 1.1 after them.

**The monthly condor with a stop.** Open the session before expiry for the next month. Sell one standard deviation out, buy wings 1.5 further out, close when the loss at a close reaches twice the credit, no target, otherwise close one session before expiry. It was picked after seeing 2019-26, then frozen and run on 2010-18:

| | 2010-14 (unseen) | 2015-18 (unseen) | 2019-21 | 2021-24 | Jul 2024 on |
|---|---|---|---|---|---|
| Own Sharpe | 0.08 | -0.14 | 0.46 | 0.74 | 0.26 |
| Combined Sharpe | 1.50 to 1.63 | 0.89 to 0.90 | 1.86 to 2.09 | 1.74 to 2.18 | 2.07 to 2.32 |
| Combined, no stop | 1.59 | 0.81 | 1.71 | 2.15 | 1.93 |

- **It failed as an earner.** Its own Sharpe on the unseen years is -0.01, and 0.20 over 2010-26 (t = 0.84).
- **It passed as a hedge.** Correlation is -0.34 over 2010-26. The combined gain is +0.18 (90% range +0.04 to +0.31), which flatters it because the later years chose it.
- **The stop beat no stop in all five periods,** including the two unseen ones. Stops of 1x to 2.5x credit behave alike. Inference: moves in NIFTY tend to continue, which is also what chandelier lives on.
- **Maximum loss.** The wings cap it at about ₹77,000 a lot (median of the last two years; ₹1.67 lakh at the widest). The worst actual trade was about ₹37,000. The stop does not cover an overnight gap. Wings 0.8 further out halve the cap to about ₹40,000, but the mix did not improve in 2015-21.
- **One lot beside chandelier, Oct 2021 to Nov 2026:** ₹10L, Sharpe 1.70 to 2.01 and drawdown 12.6% to 8.7%; ₹20L, 1.90 to 2.08 and 10.2% to 8.2%.

## 3. Monthly NIFTY iron fly, wide wings (watch only)

**The trade I tested.** Sell the monthly at-the-money call and put. Buy wings 1.5 straddle premiums away. Close one session before expiry, then open the next month.

**Who pays and why it is opposite.** The same as the condor, with fewer trades and lower costs.

**Evidence (my test, real NSE closing prices, 205 trades):**

| Combined Sharpe | 2010-15 | 2016-21 | 2021-26 | Jul 2024 on |
|---|---|---|---|---|
| Monthly iron fly x1.5 | 1.42 to 1.44 | 1.31 to 1.28 | 1.90 to 2.05 | 2.07 to 2.32 |
| Monthly iron condor x1.8 | 1.42 to 1.49 | 1.31 to 1.10 | 1.90 to 2.11 | 2.07 to 2.01 |
| Monthly put spread x1.5 | 1.42 to 1.40 | 1.31 to 1.47 | 1.90 to 2.02 | 2.07 to 2.09 |

No structure helps clearly in every period. The fly's bootstrap gain in 2021-26 is +0.15, with a range of -0.11 to +0.40. Its US cousin, Cboe's [iron butterfly index](https://cdn.cboe.com/api/global/us_indices/daily_prices/BFLY_History.csv), lost 2.3% a year from 2013 to 2026.

**Fit.** With wings 800 points out it needs about ₹0.80L a lot, with a maximum loss near ₹15,300 (SPAN file, 18 December 2026). The worst trade lost 578 points, about ₹37,600. One lot at most on ₹20L: three lots lower the Sharpe to 1.83.

**Data needed.** The same NSE files as the condor.

**Cheapest decisive test.** Paper trade it beside chandelier for 12 expiries. **What kills it:** its own Sharpe is below 0, or it loses in the months when chandelier loses.

**A warning about the earlier note.** It recommended a naked monthly straddle, partly on 2010-21 prices modelled from India VIX. On real NSE closing prices my simpler version, without re-striking, gives no gain in 2010-21 (1.36 to 1.37; 1.38 with a volatility gate). Its worst trade lost 25% of the index value. The rules differ, so this is not a direct refutation. It also breaks the defined-risk rule.

Two further checks on that note. Its own script, rerun on 19 December, gives the straddle a Sharpe of -0.16 since July 2024, not the 0.09 written there. Adding wings to the same gated straddle leaves the mix no better than chandelier alone since then (2.09 alone, 1.75 to 2.09 with it, for wings 0.75 to 2.5 premiums away).

## Costs and rules today

| Item | Rule | In force from | Source |
|---|---|---|---|
| STT, futures | 0.05% on the sale (was 0.02%) | 1 Apr 2026 | [NSE FATAX73524](https://nsearchives.nseindia.com/content/circulars/FATAX73524.pdf) |
| STT, options | 0.15% of premium on the sale (was 0.10%); 0.15% on exercise, paid by the buyer | 1 Apr 2026 | same |
| STT, shares | Delivery 0.1% on each side; intraday 0.025% on the sale | same circular | same |
| STT, equity ETF units | 0.001% on the sale | same circular | same |
| NSE charges per crore, each side | Cash ₹307, futures ₹183, options ₹3,553 of premium | 1 Mar 2026 | [NSE FA73061](https://nsearchives.nseindia.com/content/circulars/FA73061.pdf) |
| Stamp duty, buyer | Delivery 0.015%, futures 0.002%, options 0.003% | page read 19 Dec 2026 | [NSE](https://www.nseindia.com/static/invest/first-time-investor-stamp-duty-charges-taxes) |
| SEBI fee | ₹10 per crore | page read 19 Dec 2026 | [NSE](https://www.nseindia.com/static/invest/first-time-investor-sebi-turnover-fees-stt-other-levies) |
| GST | 18% on brokerage and charges | **unverified**, assumed in my tests | none opened |
| CTT | 0.01% on the sale of a commodity derivative | 2013 Bill; today's rate **unverified** | [Finance Bill 2013](https://www.indiabudget.gov.in/budget2013-2014/ub2013-14/fb/bill7.pdf) |
| Lot sizes | NIFTY 65, BANKNIFTY 30, FINNIFTY 60, MIDCPNIFTY 120 | file of 19 Dec 2026 | [NSE lot file](https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv) |
| Index contract value | At least ₹15L at launch, ₹15-20L at review | 20 Nov 2024 | [SEBI, 1 Oct 2024](https://www.sebi.gov.in/sebi_data/attachdocs/oct-2024/1727786261636.pdf) |
| Weekly options | One index per exchange | 20 Nov 2024 | same |
| Expiry-day margin | Extra 2% on short index options | 20 Nov 2024 | same |
| Option premium | Collected upfront from buyers | 1 Feb 2025 | same |
| Calendar spreads, index | No margin benefit on expiry day | 1 Feb 2025 | same |
| Calendar spreads, single stock | No margin benefit on expiry day | three months after 5 Feb 2026 | [SEBI, 5 Feb 2026](https://www.sebi.gov.in/sebi_data/attachdocs/feb-2026/1770288869049.pdf) |
| Expiry day | Tuesday or Thursday only; NSE uses Tuesday | 1 Sep 2025 | [SEBI, 26 May 2025](https://www.sebi.gov.in/sebi_data/attachdocs/may-2025/1748266377271.pdf), [NSE FAOP68589](https://nsearchives.nseindia.com/content/circulars/FAOP68589.pdf) |
| Index margin | Price scan of at least 9.3%, plus 2% extreme loss margin (3% on options over 10% out of the money) | SEBI text of Dec 2024 | [SEBI, chapter 5](https://www.sebi.gov.in/sebi_data/commondocs/dec-2024/RE_Chapter%205%20-%20Exchange%20Traded%20Derivatives%20FINAL_1_p.pdf) |
| Commodity margin | At least 6%, 8% or 10% by volatility class | 1 Dec 2026, for one year | [SEBI, 17 Nov 2026](https://www.sebi.gov.in/sebi_data/attachdocs/nov-2026/1794917100786.PDF) |
| Capital gains, listed shares | Short term 20%; long term 12.5% above ₹1.25 lakh | 23 Jul 2024; 2026-27 rates not checked | [Budget 2024 memorandum](https://www.indiabudget.gov.in/budget2024-25/doc/memo.pdf) |
| Buybacks | Taxed as capital gains, no longer as dividend | 1 Apr 2026 | [Budget 2026 memorandum](https://www.indiabudget.gov.in/doc/memo.pdf) |
| F&O profit | Business income at slab rates | **unverified** | the tax department's site refused access |

**What changed the ranking most:** futures STT at 0.05%. It ended the overnight, cash-futures and stock-pair ideas. The collateral rule then lifted the pledged ETFs to first place.

**Margins, one NIFTY lot, January expiry, 18 December 2026** (my calculation from the SPAN file): future ₹1.91L, synthetic ₹1.87L, short straddle ₹1.65L, iron condor about ₹0.85L, put spread ₹0.55L.

## The portfolio maths

- **When a partner helps.** It helps if its Sharpe is above its correlation with chandelier times chandelier's Sharpe. At a correlation of -0.53 and a Sharpe of 1.90, the bar is about -1.0. This is standard algebra; I did not open an original paper for the exact formula.
- **A losing partner can help.** Bailey, López de Prado and del Pozo prove that a strategy with negative expected return can raise the overall Sharpe ([paper](https://www.davidhbailey.com/dhbpapers/sharpe-ratio.pdf)). That is the condor's whole case.
- **Best possible gain.** For two strategies, the maximum Sharpe is the square root of (A² + B² - 2ρAB) / (1 - ρ²). With A = 1.67, ρ = 0 and B = 0.5, that is 1.74. An uncorrelated but weak partner adds little.
- **Correlations move.** Page and Panariello find that diversification fails most in falling markets, and call full-sample correlations "misleading" ([2018](https://www.troweprice.com/content/dam/ide/articles/pdfs/2018/q4/when-diversification-fails.pdf)). My test: the condor's one-year correlation ranged from -0.61 to -0.36. But the ETFs and the condor correlate at +0.25, so a market crash hurts both.
- **Trying many ideas inflates results.** The Deflated Sharpe Ratio exists to correct for that ([Bailey and López de Prado](https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf)). Harvey, Liu and Zhu ask for a t-statistic above 3.0 for a new factor ([paper](https://people.duke.edu/~charvey/Research/Published_Papers/P118_and_the_cross.PDF)). After removing chandelier's effect, the ETFs reach 3.5 over 2010-26 but 2.1 in 2021-26. The condor reaches 2.4. I did not compute a deflated Sharpe.
- **Published edges shrink.** Returns were 26% lower out of sample and 58% lower after publication ([McLean and Pontiff 2016](https://www.gwern.net/doc/economics/2016-mclean.pdf)).
- **What pairs with trend elsewhere.** Trend is the exception with positive skew; short volatility and carry have negative skew ([CFM 2014](https://arxiv.org/pdf/1409.7720)). Value and momentum average a correlation of about -0.60, and their global mix reached a gross Sharpe of 1.45 ([Asness, Moskowitz and Pedersen](http://docs.lhpedersen.com/ValMomEverywhere.pdf)). That used many markets and long-short books, which ₹25 lakh cannot copy.

**Sizing.** Size by risk, not by rupees. Start with a quarter of the capital in ETFs and one condor lot. Move to half and two lots only after the tests pass.

## What was rejected

| Idea | Why |
|---|---|
| Stock momentum, held directly | My test on IIMA's large winners: Sharpe 0.67 in 2010-21 and 0.37 in 2021-25. The lead over the market fell from 2.0 to 0.2 bp a day. The ETF is simpler |
| Stock pairs and stat-arb | The median stock contract is ₹6.4L ([NSE file](https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_20261218_F_0000.csv.zip), my count), so one pair is about ₹13L. A stop does not cover gaps. The best Indian evidence covers [2011-17](https://ideas.repec.org/a/kap/apfinm/v28y2021i1d10.1007_s10690-020-09317-1.html), before the STT rises |
| Cash-futures basis | The median basis in 2026 was 5.3% a year. One monthly round trip costs about 0.28%, or 3.4% a year. That leaves less than a liquid fund (my calculation) |
| NIFTY against BANKNIFTY or SENSEX | Two large index contracts for one trade, no defined risk without options, and no primary evidence of an edge found |
| Overnight against intraday | NIFTY futures rose 2.7 bp a night in 2021-26, even flattered by roll jumps. Futures STT alone is 5 bp |
| Results drift | Significant in India in 2002-17, but [not after costs](https://file.scirp.org/Html/20-1501629_88060.htm) |
| Index changes | Old and conflicting: the jump [reversed by day nine](https://nsearchives.nseindia.com/content/research/comppaper90.pdf) in 1996-2003, while [a 2010 study](https://ideas.repec.org/a/mth/ajfa88/v2y2010i2p55-80.html) calls it permanent. Few events a year |
| Buybacks, dividends, ban periods | Few events, and I found no current primary evidence net of costs. Buyback tax changed in April 2026 |
| MCX momentum and carry | The one Indian study covers [2006-16](https://ideas.repec.org/a/ids/afasfa/v11y2021i1p131-150.html) and needs a long-short book. The earlier note found no trend edge since 2021. MCX's own files could not be opened. Tested later the same day: see `research/notes/MCX as a second strategy/summary.md` |
| Gold against silver, natural gas seasons | No primary Indian evidence found; contract details unverified |
| Weekly iron fly | Own Sharpe -0.75 to -1.20 in 2021-26 |
| Weekly put spread | 1.90 to 2.00 in 2021-26, but no gain since July 2024 |
| Naked straddle or strangle | Undefined loss |

## What I could not verify

- **Your broker's rules.** I found no page showing which ETFs it accepts, its haircuts or its interest. This is the first thing to settle.
- **MCX.** Its site refused automated access. Contract sizes, fees and margins there are unverified.
- **Income tax.** The department's site refused access. F&O as business income, loss set-off, gold ETF tax and the 2026-27 capital gains rates are unverified. All results are before tax.
- **GST at 18%, today's CTT, BSE's charges, and the SENSEX lot change** (seen only in a broker's notice).
- **Real option quotes.** All option results use closing prices.
- **Official ETF prices.** The real-price check used Yahoo's history, not NSE's. The tables that start in 2010 use index data less 0.4% a year.
- **Papers read only as abstracts:** Garg and Vipul; Bhat, Pandey and Rao; the pairs, MCX and 2010 index-change studies. "The Best Strategies for the Worst Crises" could not be opened.
- **Crises.** The chandelier data starts in 2010, so the mix was never tested on 2008. In that year the two stock indices alone fell 59%.
- **Rule changes ahead.** SEBI's [May 2026 draft](https://www.sebi.gov.in/sebi_data/commondocs/may-2026/Annexure-%20A_p.pdf) keeps one weekly index per exchange. I did not find a final version. If weekly options end, candidate 2 ends.

The test scripts are not in the repository. They are temporary files from this study, so the numbers must be rebuilt before any money depends on them.
