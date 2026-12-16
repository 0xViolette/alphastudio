# Chandelier ML v1 — NIFTY 50 research handoff

**25 December 2026 · Research candidate · No live changes**

Continue with **one Chandelier strategy, changing only the trailing-stop width**. The user prefers this version because it preserves the original trading logic and did well in the synthetic execution stress tests. Keep the unmodified strategy as the benchmark. No additional strategy, portfolio allocation, entry gate or ML sizing is part of v1.

**Does a learned width beat a well-chosen fixed width on fresh, realistically executable data?** The full-history improvement is encouraging. In the standard 2025–26 test, the Sharpe gain was only 0.0275 and net P&L was ₹2,082 lower. That evidence does not justify a live switch.

## Identify the correct version first

| Version | Activation | Width | Full synthetic Sharpe | Closed trades |
|---|---|---|---:|---:|
| [Original Chandelier](../../../strategies/chandelier.ml) | Beyond entry | 2 ATR | 1.78 | 860 |
| **Chandelier ML v1** · `width_only` | **Beyond entry** | **Learned, 1.5–2.5 ATR** | **2.11** | **869** |
| Development winner · `tree_smooth` | Up to 1.25 entry ATR before breakeven | Same learned width | 2.18 | 1,006 |

The most important implementation detail is in [isolate.py](../../chandelier_ml/isolate.py). It reads the `tree_smooth` decision table, then sets **both `start_l` and `start_s` to zero**. Preserve both learned width columns and the expiry column. The raw decision files, the main report's “ML trail” curve and the `tree_smooth` rows of the generated results refer to the earlier-activation experiment. For v1 use `width_only.csv`, the `*_width_only.csv` daily files and the report's “Width only” line.

## Frozen comparison

The [saved results](results.csv) contain ten rows, one baseline and one v1 run for each case. They include dates, sessions, trades, rupee fees and P&L, decimal rates, and paired 95% intervals for the Sharpe difference. Each run starts flat with ₹30 lakh. Values below run from original to v1.

The [paired daily P&L](daily_pnl.csv) lets you study the five runs without the original market files. Filter on `case` first. The cases overlap and have independent starting balances. Both P&L columns are daily changes in marked equity in rupees after costs. Calculate each daily return against that version's previous closing equity, starting at ₹3,000,000. The standard test starts flat on 1 January 2025, so slicing the full run at that date gives different results.

| Case | Sharpe | CAGR | Maximum drawdown | Trades |
|---|---:|---:|---:|---:|
| Full synthetic, 25 Oct 2021–21 Dec 2026 | 1.78 → 2.11 | 33.14% → 41.25% | −13.22% → −9.33% | 860 → 869 |
| Synthetic test, 1 Jan 2025–21 Dec 2026 | 1.67 → 1.70 | 31.42% → 31.40% | −9.52% → −9.23% | 334 → 341 |
| Same test, 1% premium slippage | 0.93 → 1.22 | 15.74% → 21.62% | −11.37% → −10.39% | 340 → 345 |
| Same test, paired minute-close fills | 0.79 → 1.12 | 12.63% → 19.29% | −10.64% → −9.06% | 314 → 313 |
| Outright futures, 1 Jan 2025–4 Nov 2026 | 0.92 → 0.88 | 16.31% → 15.08% | −11.32% → −10.15% | 312 → 314 |

**Selection caveat.** The development screen compared ten ML variants over 2015–24 futures and Oct 2021–Dec 2024 synthetic data. It chose `tree_smooth` by mean Sharpe across the two overlapping samples. We tried original activation with that forecast **after seeing the 2025–26 results**. Treat v1 as exploratory. The years labelled “test” are already used. A fresh forward sample is still needed.

For standard synthetic execution, the 2025–26 interval for the Sharpe difference is −0.33 to +0.39. For minute fills it is approximately +0.001 to +0.69. The lower bound barely clears zero, and these intervals do not account for model search. The paired calculation uses 5,000 circular resamples of 21-session blocks. Sharpe uses daily closing equity, zero risk-free rate, sample volatility and observed sessions per elapsed year. Drawdown is measured at session closes.

### Why identical entry rules produced more trades

Changing the exit changes when the strategy is flat and can re-enter. Match closed trades on entry bar and direction after merging rollover legs. Full history had 821 shared entries, 48 unique to v1 and 39 unique to original, giving nine additional trades. The standard test had 322 shared, 19 unique to v1 and 12 unique to original, giving seven additional trades. Both versions went short on the 10:30 IST bar on 12 March 2025. V1 exited at 11:00 and re-entered at 11:30. Original held through to 15:30. These are bar labels.

## Exact strategy and model

1. Use completed clock-aligned 30-minute NIFTY 50 bars in IST. Preserve the 10-bar breakout with ₹0.05 buffer, 65-bar EMA filter, opposite breakout exits, two-ATR hard stop and original sizing. The native strategy uses EMA(20) of SMA(20) of true range for its ATR. The original 3× leverage parameter, 0.003 risk factor, whole-lot rounding and one-lot minimum remain intact.
2. Estimate recovery separately for each direction with the same fitted regressor. Use the features in [study.py](../../chandelier_ml/study.py) and [the shared feature builder](../../nifty_ml/model.py). They include directional momentum, range, time, gap, volatility, distance to the conventional trail and distance to the 65-bar EMA. The shared builder also uses a faster volatility measure. Preserve both calculations.
3. Use futures history starting in 2010, including hypothetical stops even when flat. For training, require the prior two-ATR trail to be on the protective side of the close and touched next bar. Use the worse of the trail and next open on gaps. Predict the signed movement from that fill to the average of closes 2, 6 and 13 bars after the decision, divided by decision ATR and clipped to ±4. This target measures recovery before costs. Touch information is used only for labels.
4. Refit each January using prior history, purging 13 bars and excluding labels spanning contract switches. The 2025 and 2026 fits used 8,761 and 9,314 examples. Use scikit-learn `HistGradientBoostingRegressor` with 65 iterations, learning rate 0.06, six leaves, minimum 120 examples per leaf, L2 penalty 40, early stopping off and seed 137. The first 150 bars of each feature history use the original settings.
5. For each side compute `width = 2 + clip(forecast, -0.5, 0.5)`. A positive score gives a trade more room. Long trail equals the 22-bar high minus width × ATR. Short trail equals the 22-bar low plus width × ATR. Require `entry < long trail < close` or `close < short trail < entry`. Recompute each close for the next bar. The trail can loosen. Preserve native order handling and the original hard stop.

## Execution assumptions

Use the project's [fee schedule](../../../rheoverse/rheo-backtest/costs_schema.json) and fixed 65-unit lots across history. Costs include brokerage, exchange fees, STT, SEBI, stamp duty and GST. Slippage is embedded in fills. Synthetic exposure uses monthly ATM call and put pairs, rolling one session before expiry. Standard slippage is **0.5% of each leg's premium per fill**, with zero extra option ticks. The stress run doubles that rate. Futures charge one tick plus 1% of the bar range per fill and flatten from the 14:30 expiry-day signal.

Synthetic extremes can combine leg prices observed at different moments. The minute replay preserves signal bars and uses paired one-minute closes for triggers, fills and premium costs. Both use changing ATM strikes. Synchronized executable quotes, fixed-strike histories, latency, legging, partial fills, financing and margin calls remain unresolved.

## Reproduce and verify

- Follow the [project-root commands](../../chandelier_ml/README.md#reproduce) through **`isolate.py`**. The OCaml [research strategy](../../chandelier_ml/chandelier_ml.ml) consumes precomputed historical rows. A live model and order-routing integration have not been built. Original and research code are separate.
- Local inputs are `data/market/nse/nifty-futures/30m/candles.parquet` and `data/market/nse/nifty-atm-options/1m/candles.parquet`. The run used Python 3.13, scikit-learn 1.7.1, NumPy 2.5.5, pandas 3.1.1, SciPy 1.16.1 and Polars 2.2.0. From the repository root, `shasum -a 256 -c "research/notes/Chandelier ML v1/checksums.txt"` checks the [recorded inputs, code and snapshots](checksums.txt). Investigate differences before comparing reruns.
- The date bounds and forecast years in [evaluate.py](../../chandelier_ml/evaluate.py) and [minute_path.py](../../chandelier_ml/minute_path.py) are specific to this run. Refresh the cached market bars and regenerate `.scratch/chandelier_ml/min.bin` when dates or input data change. Preserve the v1 snapshot separately before starting new experiments.
- [Local report](../../../reports/chandelier_ml/index.html) and [entry reconciliation](../../../reports/chandelier_ml/full_entry_comparison.csv) are generated workspace artifacts under ignored `reports/`. The reconciliation was an extra audit. The standard pipeline regenerates daily v1 P&L and statistics. To repeat the trade audit, capture `ledger.trades` inside `isolate.py`, join successive legs through each `ROLLOVER_SQUAREOFF`, count only completed trades and match by initial entry time and side.
- Checks already passed for the original-mode replay on synthetic development data and for feature and decision consistency when truncating history at 3 June 2025, 10:30 IST. The ten rows in the snapshot were checked against daily P&L. Closed trade counts were also checked against the full and standard test ledgers.

## Where to resume

1. **Freeze v1 before further tuning.** Compare it with original and constant 1.5, 2 and 2.5 ATR widths, all using original activation. The old tight and wide controls activated early, so they cannot isolate the effect of a changing width.
2. **Check execution first.** Replay the same decisions against fixed-strike, synchronized bid/ask data if available. Separate the impact of roll costs, gap fills, re-entries and delayed execution. Investigate why the outright futures result weakened.
3. **Collect fresh observations.** Log time-stamped forecasts, active stop prices and fills for original and v1 on identical unseen sessions. Predefine the evaluation window, costs and decision criteria. Compare paired daily returns, drawdown and turnover without choosing a new model on those sessions.
