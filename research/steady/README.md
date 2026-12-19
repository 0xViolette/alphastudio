# Chandelier with momentum stocks and gold

Research as of 24 December 2026. [Open the comparison charts](../../reports/steady/index.html) or [inspect the daily accounts](../../reports/steady/synthetic_candidate.csv).

**Paper candidate** — Keep Chandelier's own sizing ledger. At each month end, target 17.5% of combined wealth in 20 NSE shares and 17.5% in GOLDBEES. Leave the rest available for margin and losses. On ₹30 lakh the initial targets are ₹5.25 lakh each, with ₹19.5 lakh left. There is no second deposit and no pledge credit.

## What improved

25 October 2021 through 21 December 2026, 1,280 daily observations. All runs use the same original 30-minute [Chandelier](../../strategies/chandelier.ml) fills, including costs. Cash earns zero in this comparison. All figures are before investor income tax.

| Account | CAGR | Sharpe above bills | Volatility | Max drawdown | Worst month |
|---|---:|---:|---:|---:|---:|
| Chandelier | 32.65% | 1.43 | 17.07% | −13.34% | −7.93% |
| + equal NIFTYBEES and GOLDBEES | 35.97% | 1.66 | 16.14% | −10.26% | −6.04% |
| + original test, capped momentum and variable gold | 36.22% | 1.71 | 15.75% | −12.92% | −6.79% |
| **+ fixed split, four momentum signals and gold** | **38.07%** | **1.87** | **15.11%** | **−10.76%** | **−8.00%** |

The fixed split finished about ₹29.6 lakh ahead. Part of the lower volatility comes from Chandelier keeping exactly the same rupee risk as the account grows larger. Its position sizes do not compound on the extra profits. As a diagnostic, adding the sleeve's daily contribution to the *percentage* return of solo Chandelier gives a Sharpe of 1.90. That diagnostic ignores lot rounding on the extra exposure and is excluded from the results above.

The companion by itself, modelled on ₹10.5 lakh with 45% per side and a 10% cash buffer, made 21.59% annualized with 1.17 Sharpe and −15.65% drawdown. Its daily correlation with Chandelier was −0.14. The daily contribution in the shared account also correlated −0.14, ranging from −0.26 to just below zero across rolling years. This is ordinary equity momentum and gold exposure. Neither requires forecasting Chandelier trades.

**The weakness is joint losses.** On 30 January 2026 the combination lost 4.05% against Chandelier's 2.39% that day. Chandelier's worst day in the whole sample was −3.28%. On its 20 worst days the companion itself lost 0.06% of account value on average. The combination lagged in 2026 through 21 December, 24.9% versus 29.5%. From July 2024, annual growth rose only from 35.1% to 36.0%, although Sharpe improved from 1.55 to 1.87.

## Exact rules

1. Use the last cash session of each month. Rebuild the 300 most traded ordinary shares by 126-session median rupee turnover. Apply the [existing universe rules](../equities/facts.py), including a year's history, ≥120 traded days, ₹1 crore median daily value and a ₹10 price floor.
2. Rank split- and dividend-adjusted returns from 252, 126 and 63 sessions ago to 21 sessions ago. The fourth score is the first return divided by the standard deviation of the most recent 252 daily returns. Average the four percentile ranks within the full universe. Retain only shares whose trailing one-year NIFTY beta, shrunk one-third toward one, is at most one. No sector labels enter the candidate.
3. Keep eligible holdings still in the top 40 by filtered score. Fill the remaining slots in descending order to 20. Each target is 0.875% of account value. The gold ETF target is 17.5%. Round targets down to whole units, skip changes below the larger of ₹3,000 or 10% of a nonzero target, and liquidate exits. The total-return ledger models dividend reinvestment and may have fractional residuals.
4. Size at the signal close. Simulate stocks at the next session's turnover divided by volume and the ETF at its next closing mark. Old shares earn the move to the fill, new shares only the subsequent return. Locked or absent shares stay unchanged until the next review. No borrowing, short stock, or same-close execution. The test ends marked to market.

## What was chosen when

The initial hypothesis was that a series of smaller gains might persist better than jumps, inspired by [Da, Gurun and Warachka](https://academicweb.nd.edu/~zda/Frog.pdf). The [screen](screen.py) compared five scores, two beta limits and three asset mixes from May 2007 through 2020. The screen used simplified weights, four 21-session rebalance offsets and no ETF turnover costs. Its scores are for selection only.

The primary rule taken forward capped each daily return at ±2%, summed 126 sessions and divided by annual-window daily volatility. It allocated the fraction of the universe with positive summed uncapped returns to stocks, bounded at 25–75% of the sleeve. The rest went into gold. The [funded backtest](portfolio.py) switched to actual calendar months and charged for both assets. This primary rule beat solo Sharpe by 0.28 but beat the two ETFs by just 0.05, with a 95% interval of −0.09 to +0.18. Removing the cap improved the recent result. The proposed jump penalty lacks convincing support.

The **fixed split is exploratory**. After the primary test, I compared the project's six existing momentum scores and the four that need no reconstructed sector labels. A variable allocation with six scores reached 1.92 Sharpe but used sector estimates, had −12.74% drawdown and failed the 20% cash screen once. The fixed split with four scores traded less, had shallower recent drawdown and passed that screen. Both the signals and Chandelier have been studied on these data before. The sample is not an independent forward test. The [case table](../../reports/steady/cases.csv) and [additional comparisons](../../reports/steady/controls.csv) include weaker variants.

### How uncertain is the gain?

Paired circular bootstrap of the already realized daily returns, 5,000 paths, seed 2412. The same blocks of sessions are used for both accounts and cash. These 95% intervals condition on the chosen rules and observed prices. They omit the selection process, market changes, and the effect of resizing positions in a different sequence of trades.

| Fixed split compared with | Block | Change in Sharpe | Change in CAGR, percentage points |
|---|---:|---:|---:|
| Solo | 21 | +0.18 to +0.68 | −0.39 to +10.71 |
| Solo | 63 | +0.20 to +0.66 | +0.62 to +9.94 |
| Two ETFs | 21 | +0.05 to +0.36 | −0.91 to +5.08 |
| Solo, both earning interest on uninvested cash | 21 | +0.10 to +0.62 | −1.21 to +9.58 |

The risk-adjusted improvement has better support than a higher growth rate. In the older 2010–2020 NIFTY futures study, CAGR rose from 12.42% to 16.40%, Sharpe from 0.39 to 0.69, and drawdown improved from −27.35% to −18.50%. Daily correlation was −0.09. This period informed the research. The older contract series has unadjusted roll jumps and incomplete provenance, so it is a secondary check. The two eras use different instruments and are never spliced.

### Stress tests on the fixed split

| Change | Solo CAGR | Combined CAGR | Solo Sharpe | Combined Sharpe |
|---|---:|---:|---:|---:|
| Double stock and ETF costs | 32.65% | 37.88% | 1.43 | 1.85 |
| Delay both cash trades one more session | 32.65% | 38.06% | 1.43 | 1.86 |
| Double those costs and use 1% option slippage | 21.43% | 27.57% | 0.90 | 1.33 |
| Earn bills on each account's remaining cash | 36.71% | 41.10% | 1.75 | 2.12 |
| Reduce the companion to 25% | 32.65% | 36.41% | 1.43 | 1.75 |
| ₹10 lakh | 30.26% | 35.63% | 1.34 | 1.76 |
| ₹20 lakh | 32.26% | 37.67% | 1.42 | 1.85 |
| Use chandelier_35_fix | 32.91% | 38.60% | 1.53 | 1.99 |

Drawdown got worse on ₹10 lakh and with the earlier trail. Interest is a sensitivity only. Earning the full bill rate on broker margin cash may not be possible.

## Execution, costs and limitations

- The original OCaml engine uses the project synthetic default, monthly ATM call/put pairs, 65 units per lot throughout, one session early rolls, ₹20 brokerage per executed leg order and one ₹0.05 tick plus 0.5% of each premium in slippage. Reconstructed intraminute highs and lows may combine non-simultaneous leg prices. Stops, spreads, rejects and live slippage need separate verification.
- Stocks pay 0.10% STT each side, buy stamp 0.015%, NSE plus SEBI 0.00317%, ₹20 per order, GST on charges, ₹15.34 per sold symbol, the [project's estimated half-spread](../equities/facts.py) and [square-root market impact](../equities/trading.py). Compare the [published charge schedule](https://zerodha.com/charges/) and [STT details](https://support.zerodha.com/category/account-opening/resident-individual/ri-charges/articles/how-is-the-securities-transaction-tax-stt-calculated). The ₹20 stock brokerage is a conservative assumption. Each ETF fill pays a modelled all-in 15 bp plus ₹40. Today's costs are applied to historical data. Fund expenses are reflected in prices. Across 62 rebalance dates the fixed split made 924 modelled fills and cost about 0.26% of total wealth per year. Individual taxes are excluded.
- Margin is screened by reserving all cash purchases before any sales, costs and any daily Chandelier loss. Remaining cash divided by peak daily index notional reached a low of 21.23% on ₹30 lakh. The 20% stress therefore passed, but with just 1.23 points to spare. On ₹20 lakh there were three shortfalls. This approximation omits intraday loss paths, premium timing and broker SPAN changes. No broker margin file was replayed.
- Dates come from the union of both markets. Equity marks carry on two missing equity sessions in the synthetic window and three in the older window. The [NSE equity panel](../equities/panel.py) includes vanished firms but uses retrospective symbol matching, corporate-action estimates, an ever-liquid prefilter and estimated write-offs. Spread estimates come from December 2026. ETF history uses NSE records and a Nubra extension. Close marks and full-day average fills are estimates.
- CAGR uses calendar years. Volatility and Sharpe use 252 sessions and Sharpe subtracts the [IIMA daily risk-free series](https://faculty.iima.ac.in/iffm/Indian-Fama-French-Momentum/) carried forward where unavailable. Drawdowns use closing equity including initial capital. Correlation uses the companion's daily net contribution divided by preceding account value versus solo daily return.

## Paper validation and reproduction

Freeze the four scores and the 35% split before collecting new data. Record the signal file, next-session bid and offer, achieved price versus volume-weighted average, missed trades, actual charges and peak margin across both books. Compare with the two-ETF alternative on the same dates. Skip a simulated purchase if it would exhaust broker headroom and report that divergence separately. A few monthly reviews can validate execution mechanics. They cannot verify the long-run Sharpe.

The project needs its local market files, virtual environment and OCaml switch. From the repository root run the following. The candidate command works independently. The complete report uses all four studies.

```sh
eval "$(opam env --switch=. --set-switch)"
.venv/bin/python -m research.steady.candidate
.venv/bin/python -m research.steady.screen
.venv/bin/python -m research.steady.study
.venv/bin/python -m research.steady.controls
.venv/bin/python -m research.steady.report
.venv/bin/python -m unittest research.steady.test_portfolio
```

All files under `reports/steady/` are generated locally. In the daily files, `addition` is the companion contribution, `nav` and `base` are combined and solo rupees, `peak` is estimated maximum index notional, and `prefunded` excludes sales proceeds. The [simulated order log](../../reports/steady/synthetic_candidate_orders.csv) uses positive rupees for buys and negative for sales. The code has no broker connection.
