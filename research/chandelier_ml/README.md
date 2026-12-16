# Chandelier with a learned trailing stop

**Start with the [Chandelier ML v1 handoff](../notes/Chandelier%20ML%20v1/summary.md) to continue this research.** The preferred candidate is `width_only` from [isolate.py](isolate.py). It retains original activation. The development winner described below is `tree_smooth`, which also activates the trail earlier. The two share a forecast but produce different trades. The handoff includes a [saved comparison](../notes/Chandelier%20ML%20v1/results.csv) against original Chandelier.

This experiment keeps a single Chandelier position and a single ₹30 lakh equity ledger. It does not combine P&Ls. The [research executable](chandelier_ml.ml) reads precomputed decisions for the historical simulation. The original [Chandelier](../../strategies/chandelier.ml) and live trading setup remain unchanged.

## Findings

| Synthetic test from 1 Jan 2025 through 21 Dec 2026 | Sharpe | CAGR | Max drawdown |
|---|---:|---:|---:|
| Original Chandelier | 1.67 | 31.42% | −9.52% |
| Earlier activation alone | 1.61 | 28.37% | −8.18% |
| Earlier activation with a 2.5 ATR trail | 1.58 | 28.97% | −9.64% |
| Earlier activation with ML width | **1.77** | 30.66% | **−7.60%** |
| Original activation with ML width | 1.70 | 31.40% | −9.23% |

The final row is a post-selection diagnostic, added to isolate the effect of ML alone. The preselected change gained 0.10 Sharpe relative to original with a paired 95% interval of −0.41 to +0.60. The gain relative to the fixed early trail was 0.16 with an interval of −0.18 to +0.50. The smaller drawdown is encouraging. I would keep this as a paper-trading candidate.

At twice the option slippage the selected rule scored 1.12 versus 0.93 for original. With minute-close fills, it scored 1.06 versus 0.79 for original and 1.10 for the fixed wider trail. On outright futures through 4 Nov 2026 it scored 0.72 versus 0.92 for original. In the full synthetic history beginning 25 Oct 2021 it scored 2.18 versus 1.78. The full sample includes the dates used to choose the model.

## Decision at each close for the early-activation experiment

The selected model is a histogram gradient boosting regressor. It estimates how far price might recover in the trade's direction after a hypothetical stop touch. A positive estimate allows more room and a negative one tightens the stop. Features include the distance to the conventional trail, the gap and intraday return, direction relative to the 65-bar EMA, prior ranges, volatility and clock time.

- Keep the 10-bar breakout, 65-bar EMA direction filter, opposite breakout exits, two-ATR hard stop and original whole-lot sizing.
- Let the trail become eligible 1.25 entry ATRs before breakeven, as in the fixed early-trail control. It still has to be on the protective side of the current close. The original hard stop remains in place.
- Compute the width as two plus the forecast clipped to ±0.5. At a forecast of +0.30 the long trail sits 2.30 ATR below the 22-bar high. At −0.30 it sits 1.70 ATR below it. Use the corresponding short forecast above the 22-bar low. These are recalculated at each close. The trail can loosen.
- Orders become eligible in the next bar. The model has no separate entry authority. Different exit times can change later entries, profits and lot counts. The first 150 bars of available feature history use original settings.

## Training and selection

For every futures bar and each direction, calculate the old two-ATR trail as a candidate stop, even when there is no position. Keep training examples where the next bar touches a valid hypothetical stop. Use the worse of the opening price and the stop if the market gaps through. The target is the signed change from there to the mean of closes 2, 6 and 13 bars after the decision, in ATR units, capped at ±4. This is a proxy for recovery. It ignores later exits and costs during training. Only the simulation determines realized profitability. A stop touch is never an input.

Refit in January using NIFTY futures from 2010. Exclude the last 13 decision bars and examples crossing an assumed contract switch. The 2026 fit can use matured 2025 labels. Use 65 boosting iterations, six leaves, a 0.06 learning rate, at least 120 samples per leaf, L2 regularization of 40 and a fixed seed. The exact settings are in [study.py](study.py).

Ten ML variants cover ridge and boosted trees crossed with five ways to choose trail activation or width. The selected variant had the best arithmetic mean of the 2015–24 futures and October 2021–December 2024 synthetic Sharpe ratios. The two venues overlap. The simple controls use the original rule or early activation with widths of 1.5, 2 and 2.5 ATR. The held-out runs compare against the original, early and wide controls. Each run starts flat. The 2025–26 dates were excluded from this selection but have featured in earlier project studies. Full-sample metrics include development dates.

## Costs and execution

The project cost engine applies a single 65-unit lot and fixed [rate schedule](../../rheoverse/rheo-backtest/costs_schema.json) throughout. The [broker schedule](https://zerodha.com/charges/) covers brokerage, exchange fees, STT, stamp duty, SEBI and GST. Synthetic futures pay 0.5% slippage per leg on each option premium, or 1% in the stress test. Futures pay one tick plus 1% of the bar range per fill. The continuous futures test flattens from the 14:30 monthly expiry signal for all versions. The synthetic engine charges option rolls one session before expiry.

Synthetic extremes can combine prices observed at different instants. The minute test keeps the same signal bars and requires fills at sampled one-minute paired closes with that minute's premiums. Even this is an ATM proxy with changing strikes, asynchronous prints and no synchronized executable bid/ask quotes. Margin calls, partial fills, legging and financing are unmodelled.

Daily Sharpe uses zero risk-free rate, sample volatility and observed sessions per year. Drawdown is measured at session close. Each paired interval uses 5,000 circular resamples of 21-session blocks. It reflects uncertainty in realized daily returns and does not adjust for model search. Closed trade counts exclude mechanical rollover exits. End equity includes open positions marked to market.

## Reproduce

Use this project's Python 3.13 environment with scikit-learn 1.7.1, NumPy, pandas and Polars. From the project root on this machine, run the commands below. The first script rebuilds the input caches shared with the earlier NIFTY study.

```sh
eval "$(opam env --switch=. --set-switch)"
dune build research/chandelier_ml/chandelier_ml.exe strategies/chandelier.exe
export PYTHONPATH="$PWD:$PWD/.venv/lib/python3.13/site-packages"
export OMP_NUM_THREADS=3 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=2
python3 research/nifty_ml/engine.py
python3 research/chandelier_ml/study.py
python3 research/chandelier_ml/audit.py
python3 research/chandelier_ml/evaluate.py
python3 research/chandelier_ml/isolate.py
python3 research/chandelier_ml/report.py
```

[Open the interactive results](../../reports/chandelier_ml/index.html). The [output directory](../../reports/chandelier_ml/) also holds the development ranking, annual training boundaries, forecasts, native trades, daily P&L and paired intervals. The minute tape is specific to the 2025–26 sample. Rebuild it when the input data changes.
