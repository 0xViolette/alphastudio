# NIFTY has no trend edge at daily speed; 60 minutes is the slowest that works

Studied 21 December 2026. Question: can a chandelier-like trend strategy work on 60-minute, daily or slower NIFTY bars, ideally with low correlation to the live `chandelier`?

**Answer:** not at daily or slower. On NIFTY the trend edge lasts hours, not days. Every daily method failed, including the classic ones from the literature and a machine-learning model. The slowest version that works runs on **60-minute bars**. It was written as the "slow chandelier" (now `.scratch/higher-tf-trend/slow_chandelier_60m.ml`). Going *faster* worked better: see "Going faster". It is weaker than chandelier and correlates 0.58 with it. Adding it to chandelier lowers drawdown a little but does not raise Sharpe. It is a working strategy, not a find.

Slow chandelier, real OCaml engine, ₹1 crore, leverage 3, risk 0.003:

| | CAGR | Sharpe | Max DD | Trades | Corr. with chandelier |
|---|---|---|---|---|---|
| futures 2010–Oct 2021, no costs | 16.9% | 1.37 | -9.4% | 1,026 | 0.59 |
| futures 2010–Oct 2021, futures costs | 6.6% | 0.59 | -17.0% | 1,029 | 0.58 |
| synthetic Nov 2021–Nov 2026, no costs | 19.3% | 1.59 | -9.2% | 470 | 0.59 |
| synthetic, 0.5% option slippage | 15.1% | 1.29 | -9.6% | 468 | 0.58 |
| synthetic, 1% option slippage | 10.7% | 0.94 | -10.8% | 469 | 0.59 |
| *chandelier, synthetic 0.5% / 1%* | *35.3% / 23.6%* | *1.91 / 1.36* | *-12.7% / -13.3%* | *889* | |

Mixing it with chandelier at equal risk (Nov 2021–Nov 2026, 0.5% slippage):

| Slow chandelier's share | 0% | 25% | 33% | 50% |
|---|---|---|---|---|
| Sharpe | 1.91 | 1.91 | 1.89 | 1.80 |
| Max drawdown | -12.7% | -10.5% | -9.9% | -9.5% |

## How it was tested

- **Design on 2010 – Oct 2021 NIFTY futures, check once on Nov 2021 – Nov 2026 synthetic extrema.** The shortlist was fixed before the check.
- `nse/nifty-futures/30m` was back-adjusted for rolls. Measured against spot, each roll adds about 50 bp (2021–26). Before 2021 the jump was estimated at 6% a year of carry.
- Costs were tested in order: none, then futures (STT on sells plus 1% of the bar range), then synthetic (0.5% and 1% of option premium).
- Ideas were searched in a fast Python engine. It runs on 30-minute bars, and each higher-timeframe level rests until its bar closes, like a live stop order. It matched the OCaml engine on 98.5% of bars for chandelier, though it scores about 0.2–0.35 Sharpe lower. Finalists were re-run in the unchanged OCaml engine.

## What the data says about NIFTY trends

My test, 2010–21 futures (2021–26 synthetic agrees):

- Variance ratios are 0.86–0.98 at 2 to 120 days. Below 1 means NIFTY slightly reverses at daily-and-slower speeds.
- The only persistence is within the day: variance ratio 1.05–1.11 at 6.5–13 hours, measured from 30-minute bars. Chandelier already holds about 1.5 days, which is exactly that window.
- Trading on the sign of the 250-day return loses in both periods.
- In high volatility, NIFTY rebounds after falls. Downtrends do not run on.

## What failed

Results are design-period Sharpe with no costs.

| Idea | Best result | Note |
|---|---|---|
| Chandelier with the same settings on 60m / 120m / daily / weekly bars | 0.70 / 0.48 / 0.04 / 0.03 | about 2,300 variants searched |
| Breakout family on daily bars (channel, filter, trail, stop) | 0.40; 0.30 after costs | median 0.07 |
| Time-series momentum, 5–250 days | 0.26 | vol-targeted buy-and-hold scores 0.27 |
| EWMAC crossovers 4/16 to 64/256, and their ensemble | 0.21 | |
| Fast/slow momentum blend ("Breaking bad trends", Garg et al.) | 0.24 | |
| Range position, 10–55 days | 0.32 | |
| Fast entry with a daily exit (multi-timeframe hybrids) | 0.61 | slower exits always lowered results |
| LightGBM on 30 daily features incl. Nikkei, walk-forward with purge, 1/5/20-day targets | AUC 0.49–0.51 | no edge |
| 120m bars | 1.52 on the check period | **only with my own bar boundaries**; clock-aligned bars as live builds them gave 1.05, and 90m / 180m gave 1.34 / 0.72. Luck of where bars are cut; dropped. |

## Going faster: 20-minute bars (added 21 Dec, same day)

Asked next: what if we go faster? Below 30 minutes the only data is Nov 2021 – Nov 2026 (1-minute options and spot). So the settings were chosen on Nov 2021 – Jun 2024 and checked on Jul 2024 – Nov 2026. This window has been used for many earlier tests, so treat the result as weaker evidence than the 60-minute work.

- **Faster bars carry more gross edge and less correlation, but cost more.** On the first half, chandelier-family settings had a median Sharpe of 2.75 with no costs on 5- and 10-minute bars, and correlation 0.46 / 0.62. At 0.5% option slippage the 5-minute median fell to 0.12, and at 1% to −1.83. 20 and 30 minutes held up best.
- **20 minutes with new settings is the best.** It uses chandelier's 10-bar entry, an EMA-150 filter instead of 65, a 10-bar / 1.5 × ATR trail that starts at entry − 0.5 × ATR, and a 2 × ATR initial stop. Chandelier's own settings on 20-minute bars do no better than at 30. The new settings on 30-minute bars give about half the gain. All 81 neighbouring settings at 20 minutes scored 2.19–2.74 at 1 point a fill (chandelier 2.12).

Real OCaml engine, native 20-minute bars (scratch emitter), Nov 2021 – Nov 2026, Sharpe:

| Option slippage | 0 | 0.25% (≈1.3 pt a fill) | 0.5% (≈2.5 pt) | 1% (≈5 pt) |
|---|---|---|---|---|
| fast chandelier, 20m | 3.03 | 2.45 | 2.02 | 1.29 |
| chandelier, 30m | 2.53 | 2.19 | 1.91 | 1.36 |
| 50/50 pair | 3.01 | 2.52 | 2.14 | 1.44 |

- Correlation with chandelier: 0.69. Max drawdown at 0.5%: −16.4% alone, against −12.7% for chandelier and −11.9% for the pair.
- On its own, the gain lives at low slippage. In the second half at 0.5% the two were level, 2.14 against 2.12. The break-even with chandelier is about 0.9% of premium (about 4.5 points a fill). Live fills in December averaged about 1.1 points.
- By year at 0.5%: 2023 +60% against +35%, 2025 +13% against +27%.
- It trades 1.6 times as often: 1,413 trades against 884.

**`strategies/chandelier_30_3.ml` now holds this 20-minute version.** The 60-minute slow chandelier below is saved as `.scratch/higher-tf-trend/slow_chandelier_60m.ml`. Live use would need `BarRules(seconds=1200)`. Clock-aligned 20-minute bars make 09:15–09:20 a 5-minute first bar, as in the backtest.

## 5 minutes + XGBoost meta-labelling (added 21 Dec, same day)

Asked next: 5-minute bars with an XGBoost filter, meta-labelling and proper feature engineering.

**Answer: the model finds a weak signal that fades, and the result is still worse than the 20-minute strategy without ML.**

**Setup** (`.scratch/higher-tf-trend/meta.py`, `features.py`):
- Primary: a 5-minute chandelier family, run unfiltered.
- Meta-label: 1 if the trade was net profitable at 2 points a fill.
- Features: 65 per bar, taken at the close where the stop order is placed (no look-ahead):
  - vol-normalised returns over 1–750 bars
  - EMA distance and slope
  - volatility: realised, Garman–Klass, Parkinson, ATR rank, vol-of-vol
  - regime: efficiency ratio, lag-1 autocorrelation, variance ratio, AFML fixed-width fractional differencing (d = 0.4)
  - breakout room and channel width
  - clock: time of day, weekday, gap, position in the day's range, previous day's high/low, opening range, days to expiry
  - options: ATM straddle IV for months 1 and 2, IV change, term structure, IV minus realised vol (VRP), synthetic-minus-spot basis and its change
  - directional features are signed by the trade's side
- Model: XGBoost, depth 3, 300 trees, no hyperparameter search. Retrained each quarter from Oct 2022 on an expanding window. Training uses only trades that closed at least a day before the test block (purge + embargo).
- Backtest: the filter is applied path by path in the engine, so a skipped trade changes what follows.

**Results**, out of sample Oct 2022 – Nov 2026:
- AUC is 0.541 for the best primary (2,591 trades) and 0.535 / 0.515 for the others.
- The signal fades: yearly AUC 0.64, 0.53, 0.50, 0.54, 0.58.
- The model only spots the worst fifth of trades (−2 bp, 29% win rate). It cannot rank the rest.
- No feature stands out; every importance is about 2%.

Sharpe, Oct 2022 – Nov 2026, research engine, by slippage per fill:

| | 1 pt | 2 pt | 3 pt | Corr. with chandelier |
|---|---|---|---|---|
| 5m primary P1, no filter | 1.83 | 1.16 | 0.49 | 0.57 |
| P1 + filter (skip p < training base rate, untuned) | 1.97 | 1.41 | 0.87 | 0.54 |
| P1 + filter, best fixed threshold (p ≥ 0.30, picked after the fact) | 2.12 | 1.51 | 0.90 | |
| P1 with AFML probability sizing | 1.98 | 1.38 | 0.78 | |
| 20m fast chandelier, no ML | **2.54** | **2.22** | **1.91** | 0.69 |
| 20m + the same filter (AUC 0.506) | 2.33 | 2.04 | 1.75 | |
| chandelier 30m | 2.02 | 1.83 | 1.65 | |

- **Weak primaries get more help:** P2 at 2 points went 0.11 → 0.82, but stays poor.
- **On a good primary it hurts:** the 20-minute strategy leaves no losers the model can see.
- **As a partner:** a 50/50 mix of 5m + filter with chandelier scores 2.27 at 1 point (chandelier alone 2.02), 1.85 at 2 points (1.83) and 1.43 at 3 points (1.65). The 20-minute strategy pairs as well or better at every cost.
- **Live cost:** running this live would need a model server outside the DSL. Not built.

Consistent with the 30-minute XGBoost filter tried earlier (`.scratch/xgboost-chandelier`: AUC 0.51–0.53, Sharpe lowered) and the AFML sizing test (`.scratch/model-based-afml`: no real gain).

## The slow chandelier (60 minutes, now in scratch)

`.scratch/higher-tf-trend/slow_chandelier_60m.ml`, settings counted in 60-minute bars (7 a session):

- Enter on a break of the 10-bar high or low.
- Long only when the close is above the close 280 bars ago (about 8 weeks); short only when below. This replaces chandelier's 65-bar EMA.
- Initial stop is 1.5 × ATR from the entry fill. Chandelier uses 2.
- Trailing stop is the 5-bar high minus 1.5 × ATR. It starts once it is above entry minus 0.5 × ATR. Chandelier uses 22 bars and 2 × ATR, and starts the trail only above entry.
- ATR and sizing are unchanged.

The choice is the middle of a plateau, not the best single point. Momentum filters from 210 to 490 bars scored 0.95–1.20 on the design period and 1.06–1.33 on the check period, both with synthetic costs.

**It needs 60-minute bars.** The emitters and the live run make 30-minute bars. On 30-minute bars this file scores Sharpe 1.11 (synthetic, 0.5%). Imitating 60-minute bars with sliding 2-bar windows lost 0.3 Sharpe. Live runs would need `BarRules(seconds=3600)` in `live/engine.py`. Backtests here used a scratch copy of the synthetic emitter with 60-minute buckets. Neither change was made to project code.

## Caveats

- The check period suited trend following: chandelier also scored 2.54 there against 1.95 in the design years. Expect less.
- In the design years, futures costs took the slow chandelier from 1.37 to 0.59. Synthetic execution is what makes it viable.
- Its pair benefit is drawdown only, about 2 points at a 25–33% share. That is within what a different sample could undo.

## Files

Scratch workspace: `.scratch/higher-tf-trend/`.
- `engine.py`, `family.py`: research engine and strategy family.
- `exp01`–`exp15`: one experiment each, numbered as in this note's order.
- `ocaml_check.py`: OCaml runs on 60-minute bars.
- `synthetic_emitter_60.py`: 60-minute emitter copy.
- `requirements.txt`: the Python 3.12 packages (numba, LightGBM); the environment was deleted on 23 Dec 2026. LightGBM needs `DYLD_LIBRARY_PATH=.scratch/xgboost-chandelier/libomp-root/lib`.

## Sources

- Garg, Goulding, Harvey, Mazzoleni, *Breaking bad trends* — [Duke](https://people.duke.edu/~charvey/Research/Published_Papers/P167_Breaking_bad_trends.pdf)
- Hurst, Ooi, Pedersen, time-series momentum across futures — [Yale course copy](https://fairmodel.econ.yale.edu/ec439/hurst.pdf)
- Gao, Han, Li, Zhou, intraday momentum (first half-hour predicts the last) — [Notre Dame](https://www3.nd.edu/~zda/intramom.pdf)
- Singh et al., risk-managed time-series momentum in India (stocks, not the index) — [IDEAS](https://ideas.repec.org/a/eme/jefasp/jefas-08-2021-0159.html)
