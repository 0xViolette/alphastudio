# Can a model improve the opening trade?

[Interactive report](../../reports/intraday_ml/index.html) · [Protocol](protocol.md) · [All 27 variants](../../reports/intraday_ml/all_rules.csv) · [Unseen sample](../../reports/intraday_ml/review.csv) · [Annual fits](../../reports/intraday_ml/folds.json)

## Decision after the unseen test

**Keep the simple 5× breakdown as the benchmark. Paper-trade the breakdown blend.** In the 181 sessions from 1 January through 24 September 2026 the blend led the previously specified alternatives. It failed to beat the simple rule consistently over the full history. The primary model selected in development was the ridge filter. The blend was a secondary check, and selecting it after looking at 2026 results introduces selection bias.

| Stock rule added to Chandelier | 2026 trades | 2026 stock P&L | 2026 combined Sharpe¹ | Full combined Sharpe² | Full CAGR |
|---|---:|---:|---:|---:|---:|
| None | — | — | 1.760 | 1.804 | 33.81% |
| Earlier 5× short | 270 | ₹3,00,698 | 1.935 | 2.045 | 36.85% |
| Same short with ML limits | 270 | ₹3,00,855 | 1.934 | 2.032 | 36.78% |
| Ridge filter | 148 | ₹2,39,761 | 1.903 | 1.949 | 35.75% |
| Breakdown tree | 300 | ₹2,99,862 | 1.943 | 1.898 | 35.80% |
| Breakdown blend | 343 | ₹3,48,509 | 1.974 | 1.963 | 36.23% |
| Direct tree | 20 | −₹38,455 | 1.732 | 1.858 | 34.17% |

¹ [Same starting equity](../../reports/intraday_ml/review.csv) of ₹1,00,99,209 from Chandelier's December 2025 balance for this comparison. Annualized ratios over nine months are noisy. [Continued account results](../../reports/intraday_ml/validation.csv) retain the different balances each backtest earned through 2025.

² Same ₹30 lakh initial balance from 25 October 2021 through 24 September 2026. The blend's full-period correlation with Chandelier was +0.052. Across the full period the blend earned ₹11.57 lakh at 5 bp per equity leg, lost ₹1.14 lakh at 10 bp and lost ₹13.85 lakh at 15 bp. The original rule earned ₹14.64 lakh, ₹7.58 lakh and ₹0.51 lakh respectively. No tuning followed this comparison.

### How to calculate the breakdown blend

1. Use the 09:20 snapshot and filters below. Keep stocks with red first-five-minute candles and at least their normal opening volume. Do not require 5×. Predict the gross profit in basis points conditional on a short order filling. Both models use the same 36 features. The 2026 refit uses 66,748 triggered historical orders through 2025 with the final session embargoed.
2. Average the ridge and boosted tree estimates equally. Keep scores of at least 25 bp. Place up to five orders, highest scores first. A break of the opening low from 09:21 onward triggers a sale at the low or worse on a gap. No replacements after an order fails to fill.
3. Size using the trigger for the ₹6 lakh cap, the same ATR and opening volume caps as the direct model, and a protective stop 0.5 ATR above the actual price. Exit at 15:15 unless the session cutoff is earlier. Flatten at 15:10 from 3 August through the holdout end. Model fills assume stop after entry if both could occur in the same minute.

The blend earned 22.81 bp net per rupee traded in 2026. 14 of the 343 trades exceeded 10% of entry or exit volume. The extra 20 bp per affected fill reduced profit to ₹3,33,620. Removing the best day left ₹2,70,449. The 2026 Sharpe change versus the matched simple rule had a paired 95% interval of −0.100 to +0.169. The small positive difference could be sampling noise.

The direct tree failed on the new sample. Its 14 nonconflicting trades lost ₹43,979, while following the opening move on the identical stocks and dates earned ₹31,304. The tree faded the opening candle on all 14. This reverses the earlier result and gives no basis to flip the rule now. The original short strategy and tree together had a continued-account Sharpe of 1.898 versus 1.930 without the tree in 2026.

### Independent data and market hours

The second [minute archive](https://github.com/olo-founder/olo-ai-training-data-nse-min-candle/tree/0570761182b96724da3c43fdef547c139a3e93e8) supplies 203 daily ZIPs including a December 2025 warm-up. All source hashes were verified. Timestamps ending in :59 represent the minute just completed. December has 3,558 matching observations with the original vendor. Median absolute price differences were zero at 09:19 close, 09:21 open and 15:15 open. Median absolute differences in opening volume and relative volume were 5.55% and 2.62%. The input distribution changed. The model was left unchanged.

Keep the original symbol list, prior-month F&O checks and [NSE daily records](https://archives.nseindia.com/products/content/sec_bhavdata_full_01022026.csv) including a repair for 1 February 2026. The Chandelier rerun matched every earlier daily P&L. An initial replay encountered missing continuous-market prints at 15:15. [The August closing auction change](https://zerodha.com/z-connect/general/everything-you-need-to-know-about-closing-auction-session-cas) brought the broker's square-off to 15:12. The timing correction above reduced original 2026 short profit from ₹3,08,026 to ₹3,00,698. It left the extra tree trades unchanged. All figures above use corrected exits. Later [December market-hour changes](https://zerodha.com/z-connect/general/changes-to-closing-auction-session-cas) fall outside this test.

## Research behind the design

* Gu, Kelly and Xiu, [Empirical Asset Pricing via Machine Learning](https://www.nber.org/papers/w25398), motivate testing nonlinear interactions among momentum, volatility and liquidity. Their return horizon and universe differ from this study.
* Huddleston, Liu and Stentoft, [Intraday Market Predictability](https://doi.org/10.1093/jjfinec/nbab007), compare regularized linear and tree models and their combinations on high-frequency market forecasts. Here each forecast is for one stock, with separate tests of a ridge regression, shallow boosted trees and an equally weighted blend.
* Gao et al., [Market intraday momentum](https://www.sciencedirect.com/science/article/pii/S0304405X18301351), motivate conditioning the opening return on trading activity. We separate the overnight gap from the first five minutes of trading. The study concerns a US index and offers no assurance about Indian stocks.
* [Machine Learning and the Implementable Efficient Frontier](https://academic.oup.com/rfs/article/39/10/3035/8524346) motivates judging forecasts by trading results after costs. We use trade hurdles, position limits and execution stresses. We did not implement the paper's allocation optimizer.
* Novy-Marx, [Backtesting Strategies Based on Multiple Signals](https://www.nber.org/papers/w21329), explains why the best result from many variants can be misleading. A design-only ranking, a locked model, separate simple controls and a subsequent 2026 test address different sources of optimism.

## Main comparison, 25 October 2021 through 31 December 2025

All rows start with ₹30 lakh. Chandelier uses the same synthetic orders, 0.5% premium slippage, zero extra ticks and no idle cash interest. The returns of the added trades reflect actual rupee sizes. They use additional intraday margin. Equity order budgets stay fixed and unused slots stay in cash.

| Account | Sharpe | CAGR | Worst drawdown |
|---|---:|---:|---:|
| Chandelier | 1.813 | 33.66% | −13.22% |
| With the earlier 5× short rule | 2.065 | 37.19% | −10.63% |
| With the 5× rule under the ML universe and size limits | 2.050 | 37.08% | −10.84% |
| With the primary ridge filter | 1.957 | 35.76% | −10.68% |
| With the direct tree only | 1.882 | 34.31% | −12.59% |
| With the earlier shorts and the tree in available slots, exploratory | 2.126 | 37.65% | −10.32% |

The filter selected in development kept 786 shorts and made ₹6.79 lakh. The comparable unfiltered rule made ₹11.26 lakh on 1,290. Filtering removed profitable trades. A broader 25 bp tree breakdown signal made ₹6.20 lakh but lost ₹2.43 lakh with 10 bp slippage per side. Its ensemble earned ₹8.08 lakh at 5 bp. Other approaches failed badly. In particular, the direct ensemble at 25 bp lost ₹20.29 lakh. [Execution stresses](../../reports/intraday_ml/results.csv) and [paired intervals](../../reports/intraday_ml/paired.csv) include these results.

## Direct tree

The model estimates the change from the 09:21 open to the 15:15 open relative to the day's median liquid stock return. Training clips this residual to ±500 bp. The target median uses only past completed sessions. An estimate of −45 bp means expected relative underperformance of 0.45 percentage points. The actual trade is unhedged, so a stock may underperform peers and still rise. Forecasts are scores, not calibrated execution guarantees.

1. At 09:20 IST, require a price above ₹100 at the open, 14-session simple ATR above ₹2, average 14-day daily turnover of at least ₹10 crore, a valid first five minutes, and volume history at 14 preceding openings. Use prior-month futures coverage for both cash directions. Check actual short availability separately.
2. Compute the 36 predictors from the current opening and lagged data. They include relative volume, opening range, position within that range, a directional volume proxy from candle signs, gap and intraday moves scaled by ATR, prior trend and volatility, and cross-sectional comparisons. No ticker, realized fill information, future day's liquidity or Chandelier position enters the model.
3. Score at 09:20. Require an absolute forecast of at least 40 bp. Rank by absolute value and take up to five. Positive scores buy and negative scores short at the next 09:21 open. Exit at 15:15. This strategy has no protective stop. Trading halts or price limits can create losses beyond expectations.
4. Size each trade to the smallest of ₹6 lakh divided by the 09:19 closing price, ₹12,000 divided by daily ATR, and 0.5% of the opening five minutes' volume. Round down to whole shares. The ATR constraint is a sizing convention, with no guarantee of a maximum loss.
5. For the exploratory combination, reserve all five possible original short slots that have orders first. Reject duplicate symbols even when the original short never triggers. Admit the highest ranked remaining tree proposals subject to the remaining space. No outcome is known at allocation time.

The tree issued 154 trades on 129 days with a 57.8% win rate. Gross profit was 59.59 bp of entry value. After 15.09 bp modeled costs it earned 44.50 bp or ₹2.06 lakh. Standalone Sharpe was 0.90 and daily P&L correlation with Chandelier was −0.006. Shorts contributed ₹1.90 lakh, longs ₹15,408. 2024 lost ₹35,505. Relative to the same directional gross Nifty proxy over 153 matched intervals, net profit was ₹1.22 lakh higher. This proxy ignores beta, sector and basis differences.

The direct model issued a score of −40.90 bp for NBCC on 29 December 2025. The simulator sold 3,043 shares at ₹123.75 and covered at ₹122.47, earning ₹3,340 net. This example comes from the standalone model. Across the 154 signals, replacing one feature at a time with its training median moved scores most for opening volume divided by typical full-day volume, trailing volatility and the move since yesterday's close. These [sensitivity measurements](../../reports/intraday_ml/sensitivity.csv) describe model dependence, without identifying causes.

## How much is incremental?

The 102 extra trades earned ₹1,58,519 across 88 days. The first 14 months supplied 72% of this. Removing the best five days left ₹58,259. Holding the same stocks and dates fixed, simply trading against the opening candle earned ₹1,49,916. Following the candle lost ₹2,41,882. Trading against the most active available names on those same dates lost ₹43,449. The [controls](../../reports/intraday_ml/controls.csv) suggest the tree's choice of events matters more than the direction rule. The controls need the model's trading dates and cannot establish how a standalone reversal rule would perform.

| Slippage per equity leg | Prior combination | Including tree | Extra profit | 95% interval for Sharpe change |
|---|---:|---:|---:|---:|
| 5 bp | 2.065 | 2.126 | ₹1,58,519 | +0.008 to +0.121 |
| 10 bp | 1.927 | 1.977 | ₹1,28,117 | −0.001 to +0.106 |
| 15 bp | 1.788 | 1.827 | ₹97,714 | −0.009 to +0.092 |

Both combinations use the slippage in the row, with Chandelier unchanged. The [paired resampling](../../reports/intraday_ml/extra.csv) uses 5,000 circular block samples of 21 sessions. This comparison was added after seeing the separate models and the intervals ignore multiple testing. Do not interpret the first interval as confirmation. Moving entry one minute later left ₹1,62,450 in extra base-case profit.

The direct model's average daily Spearman rank correlation was +0.043 over 948 dates with usable labels. Most modest forecasts lost money after costs. [Post-test threshold diagnostics](../../reports/intraday_ml/threshold.csv) show the 30 bp rule lost ₹1.95 lakh, while 35, 40 and 45 bp earned ₹1.26, ₹2.06 and ₹1.16 lakh. The low trade count at high thresholds limits confidence.

## Method and limitations

The panel contains 558,328 observations beginning in February 2018. The opening data use the [earlier study's sources, eligibility and corporate action treatment](../opening_range/README.md). Ranks use the liquid observable sample before narrowing to historical F&O symbols. A missing opening invalidates the next 14 opening-volume ratios. This includes some special sessions. Of 1,040 evaluation sessions, 950 had eligible inputs. All 1,040 are retained for account metrics. The early universe is retrospective and can omit renamed or delisted stocks.

Every January the training window expands to the preceding year, omitting the last exchange session. Training alone sets 0.5th and 99.5th percentile bounds, median imputations, means and standard deviations. Ridge uses a penalty of 0.03 times sample size. Histogram gradient boosting uses 80 depth-three trees, learning rate 0.06, 64 bins, L2 penalty 100, at most eight leaves and at least the larger of 100 or sample size divided by 800 observations per leaf. No random train/test split or early stopping. No post-2025 information enters the model fit.

The other target is the gross return on triggered red-candle breakdowns, using the original 0.5 ATR stop and flattening at 15:15. It estimates payoff conditional on a fill. Training uses past triggered orders. Ranking and sizing always precede today's trigger. Broad breakdowns require at least 1× opening volume, while the filter ranks at 5× and discards low scores without replacement.

The [early selection](../../reports/intraday_ml/design.csv) used May 2020 through 22 October 2021. The primary rule maximized mean daily net P&L divided by its standard deviation, subject to at least 100 trades and positive profit. Secondary comparisons were recorded before opening later ML results. These 2021–25 dates were previously used for non-ML work. Sharpe uses zero risk-free rate, sample standard deviation, daily account returns and actual annualized calendar sessions. Correlation uses Chandelier daily returns against fixed-size strategy P&L.

[Indian cash charges](https://zerodha.com/charges/) are held constant across years. Each order pays the lower of 0.03% and ₹20, plus exchange and regulatory fees, GST, sell-side STT and buy-side stamp duty. [SEBI's short-selling framework](https://www.sebi.gov.in/sebi_data/commondocs/dec-2024/RE_Chapter%201%20-%20Trading%20-%20NEW_p.pdf#page=99) motivates the F&O screen. Minute bars cannot verify available depth, borrow or intraday permissions, price bands or settlement. No financing, income tax, order queue or historical broker margin reconstruction is included. A thin-fill stress adds 20 bp where a leg exceeds 10% of that minute's volume. The cash check reserves 20% of both gross notionals as an approximation. Chandelier’s initial balance, option assumptions and position path remain unchanged throughout.

## Replication

Start from the repository root. Build the [earlier study](../opening_range/README.md) first to obtain the existing project inputs, prior eligibility, trading sessions, quote histories and benchmark fill ledgers. The fitting and export commands additionally require scikit-learn 1.7.1. I used the available system Python 3.13 with SciPy 1.16.1 and scikit-learn 1.7.1, plus this project's Polars, pandas and NumPy via PYTHONPATH. No global dependencies were installed. Equivalent commands with a single environment containing all dependencies work as well.

```sh
eval "$(opam env --switch=. --set-switch)"
export ALPHASTUDIO_CACHE_DIR="$PWD/.scratch/tradealpha/analytics"
export PYTHONPATH="$PWD:$PWD/.venv/lib/python3.13/site-packages"
export OMP_NUM_THREADS=3 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=2
.venv/bin/python -m research.intraday_ml.panel
python3 -m research.intraday_ml.fit --design
.venv/bin/python -m research.intraday_ml.strategy
python3 -m research.intraday_ml.fit
.venv/bin/python -m research.intraday_ml.study
.venv/bin/python -m research.intraday_ml.incremental
.venv/bin/python -m research.intraday_ml.controls
.venv/bin/python -m research.intraday_ml.diagnostics
python3 -m research.intraday_ml.export
.venv/bin/python -m research.intraday_ml.fetch_forward
.venv/bin/python -m research.intraday_ml.prepare_forward
.venv/bin/python -c 'from research.opening_range.baseline import run,date; from research.intraday_ml.panel import CACHE; run(date(2026,9,24),CACHE)'
.venv/bin/python -m research.intraday_ml.forward
python3 -m research.intraday_ml.validate
.venv/bin/python -m research.intraday_ml.review
.venv/bin/python -m research.intraday_ml.report
.venv/bin/python -m unittest research.intraday_ml.test_ml research.opening_range.test_execution
```

Cache files are in `.scratch/intraday_ml`. Rebuild in a fresh cache if the underlying histories change. Generated reports, scores, models and trade ledgers are in `reports/intraday_ml`. The saved models use JSON numerical tree splits and training-only normalization. The exporter replays all 171,835 historical direct forecasts and checks them against scikit-learn. The latest model uses 556,794 completed labels through 30 December 2025. Its scores are for 2026 only. This offline example reproduces the NBCC decision from a prebuilt 09:20 snapshot without a brokerage connection.

```sh
.venv/bin/python -m research.intraday_ml.score reports/intraday_ml/snapshot.parquet --model reports/intraday_ml/tree_2025.json
.venv/bin/python -m research.intraday_ml.score reports/intraday_ml/break_snapshot.parquet --model reports/intraday_ml/break_ensemble_2026.json
```

The scorer expects the same precomputed feature columns and eligibility as the supplied snapshot, with all ranks measured before filtering. It does not ingest live data or route orders.
