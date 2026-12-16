# A learned breakout signal for NIFTY 50

The model chooses a long stop, a short stop, or no order on each completed 30-minute bar. It has no Chandelier input. In the two-year test its synthetic Sharpe was 1.32 at the project's usual 0.5% premium slippage and 0.96 with minute-close execution. The latter is my planning assumption. I would keep this in paper trading. The whole-lot combination failed to improve on Chandelier during the held-out period.

## Evidence

All figures below use session-end equity, ₹30 lakh starting capital, zero risk-free rate, sample daily volatility and actual sessions per elapsed year. Each test starts flat. Figures are historical simulations.

| Period and execution | Net CAGR | Sharpe | Maximum drawdown | Trades |
|---|---:|---:|---:|---:|
| Futures, Jan 2015 to 4 Nov 2026 | 19.66% | 1.22 | −26.55% | 1,278 |
| Futures, Jan 2025 to 4 Nov 2026 | 14.07% | 0.94 | −11.33% | 198 |
| Synthetic, 25 Oct 2021 to 21 Dec 2026 | 28.93% | 1.78 | −13.72% | 554 |
| Synthetic, Jan 2025 to 21 Dec 2026 | 21.55% | 1.32 | −13.24% | 234 |
| Same synthetic decisions, minute-close fills | 15.27% | 0.96 | −14.85% | 219 |
| Synthetic, minute closes also used for signals, aggregated into bars | 18.85% | 1.16 | −15.89% | 207 |

The last two rows are separate stress tests on the same held-out dates. Futures history ends earlier, so differences across markets cannot isolate execution costs. The model uses each instrument's own bars, which can also change decisions.

The control always places the same breakout order in the direction of price relative to a 65-bar EMA. Exits, sizing and costs are identical. Held-out Sharpe was 0.62 on futures and 0.94 on synthetic. The ML gains over the control have wide 95% paired block bootstrap intervals that include zero. Development results on futures were 1.28 for ML and 0.79 for the control.

### Combined performance

| Standard synthetic execution | 2025–26 Sharpe | 2025–26 CAGR | 2025–26 drawdown | Full Sharpe | Full CAGR | Full drawdown |
|---|---:|---:|---:|---:|---:|---:|
| Chandelier alone | 1.67 | 31.42% | −9.52% | 1.78 | 33.14% | −13.22% |
| ₹15 lakh per strategy with whole lots | 1.40 | 20.38% | −9.74% | 2.06 | 31.40% | −8.77% |
| Half of each standalone P&L | 1.73 | 26.58% | −8.67% | 2.05 | 31.10% | −8.75% |

The whole-lot run sizes both strategies independently from ₹15 lakh. Halving two ₹30 lakh P&Ls can imply fractional lots. Neither comparison rebalances or assumes offsets for opposing trades. The daily standalone return correlation was 0.48 held out and 0.47 in the full sample. For whole lots, 5,000 paired circular resamples with 21-session blocks put the held-out Sharpe change in a 95% interval of −1.00 to +0.39. The full-sample interval was −0.14 to +0.67. The full sample includes development years. Resampling does not correct for model selection.

## Trading rules

1. Work with completed, clock-aligned NIFTY bars. The opening bar usually spans 09:15–09:30 IST. Use a 32-span exponential average of true range as ATR.
2. Create one example per side. Use time of day, weekday, expiry, volatility, compression, opening gap, bar shape, position in the price range, momentum over 2 to 130 bars and distance to the proposed entry. Mirror directional features for shorts. The model forecasts signed payoff conditional on the order triggering.
3. Use a histogram gradient boosting regressor with 65 boosting iterations, six leaves, learning rate 0.06, minimum leaf size 120 and L2 penalty 40. Fit anew every January on expanding futures history starting in 2010. Remove the final 53 bars before each forecast year. A 2026 fit can use completed 2025 trades. The rule and model settings stay fixed.
4. Training labels measure gross points divided by decision ATR, clipped to [−5, 9]. Include only next-bar triggers. Assume the worse of the stop and next open on a gap. Apply the exit rules below. Skip labels whose full horizon reaches an expiry cutoff or contract change. Outcomes overlap. The model scores both sides before the next bar and never sees which order will fill.
5. If flat, select the higher score only when it exceeds (0.00058 × price / ATR) + 0.04. This is a common estimated cost hurdle. Actual simulated expenses are applied separately to fills. Buy ₹0.05 above the highest high of the last three completed bars, or sell ₹0.05 below the lowest low. Cancel unfilled orders after one bar. The ₹0.05 buffer is a research convention. A live order would need exchange tick validation.
6. Calculate lots by rounding the smaller of 0.9% of realized equity divided by two ATRs per lot and three times realized equity divided by one lot of notional. Use at least one 65-unit lot. Rounding and gaps can exceed both targets. The strategy carries overnight risk.
7. After the entry bar, exit longs at the higher of entry minus two decision ATRs and the rolling 12-bar low minus ₹0.05. Mirror for shorts. The exit channel can loosen. If the close has already breached the stop, exit at the next open. Exit after at most 52 bars. There is no protective exit inside the entry bar. Force a next-bar liquidation from 14:30 on monthly expiry and at the end of each simulation. Chandelier uses the project's unchanged code and marks any open position at the endpoint.

## Validation and limits

The first development screen used six entry and exit designs, ridge regression and boosted trees, three cost margins, and six rule controls. The selected policy led that futures screen on 2015–24 Sharpe. Three shorter-horizon designs were also checked on development dates. Across both screens there are 54 ML settings and nine rule controls. The added checks do not change the frozen policy. The 2025–26 period was reserved for this experiment. Other project research has used those dates. A stricter margin of 0.22 ATR cut synthetic test Sharpe to 0.36, and 0.45 ATR gave −0.04. Higher model scores did not translate reliably into higher realized profits.

The held-out synthetic win rate was 35.9%. Average winners earned ₹62,362 and losers cost ₹25,553. The best five trades supplied 79% of profits. Removing the five largest winners from recorded futures trades leaves a ₹4,178 loss. This diagnostic holds quantities fixed. It illustrates tail dependence.

The project applies one fee schedule and lot size throughout history. Futures pay one tick plus 1% of the bar range per fill. Synthetic trades pay 0.5% of each option premium per fill and zero extra ticks. The doubled-slippage runs retain brokerage and statutory rates. The engine charges ₹20 brokerage per executed order per leg, exchange charges, SEBI fees, GST, sell-side STT and buy-side stamp duty. See the [broker schedule](https://zerodha.com/charges/) and [local rates](../../rheoverse/rheo-backtest/costs_schema.json). Double slippage yielded 0.83 futures Sharpe and 0.96 synthetic Sharpe in the held-out period.

The futures file is a continuous series. The study assumes switches after monthly expiry, removes the whole opening gap on switch days from features and verifies flat positions across those boundaries. Historical expiry dates are inferred from the session calendar. Missing bars can look like holidays. Synthetic bars use the project's matched ATM option pairs and roll one session before expiry, paying both legs on exit and re-entry. The default high uses the call high and put low within a minute, which may occur at different times. Standard costs use segment-end premiums. The minute stress test keeps original signals but fills only at observed paired closes with contemporaneous premium costs. Strike changes, asynchronous prints, missing quotes and lack of fixed-strike bid/ask histories limit both tests. Neither simulates queue position, order latency, legging, financing, margins or broker liquidation.

The idea of learning intraday patterns from market state is informed by [Huddleston, Liu and Stentoft](https://doi.org/10.1093/jjfinec/nbab007). The NIFTY target, triggers and results here come from this experiment.

## Reproduce

Run from the project root using Python 3.13 with scikit-learn 1.7.1, NumPy, pandas, Polars, and the local OCaml toolchain. The project needs its existing local NIFTY futures and ATM options parquet files. The shell setup below matches this machine.

```sh
eval "$(opam env --switch=. --set-switch)"
dune build research/nifty_ml/policy.exe strategies/chandelier.exe
export PYTHONPATH="$PWD:$PWD/.venv/lib/python3.13/site-packages"
export OMP_NUM_THREADS=3 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=2
python3 research/nifty_ml/engine.py
python3 research/nifty_ml/develop.py
python3 research/nifty_ml/check.py
python3 research/nifty_ml/final.py
python3 research/nifty_ml/minutes.py
python3 research/nifty_ml/lots.py
python3 research/nifty_ml/audit.py
python3 research/nifty_ml/report.py
```

The development and cross-check scripts are optional for reproducing the frozen strategy. Outputs go to [reports/nifty_ml](../../reports/nifty_ml/). Open [index.html](../../reports/nifty_ml/index.html) for the comparison. Signal files record pre-position decisions. Side +1 means long, −1 short and 0 flat. Orders depend on current position, cutoff and the next bar. Timestamps are bar labels. Raw trade files split synthetic rolls into legs, while the audit joins them for winner counts. Results include cash fees separately. Slippage is embedded in fills. The audit reconciles daily equity to the trade ledger, checks signal timing, exposure across expiry and exit horizons. No orders are sent.
