# Chandelier's drawdown comes from its size and Sharpe; an earlier trail is the one rule that helps

Studied 22 December 2026. Question: how can chandelier's maximum drawdown fall and its Sharpe rise?

**Answer:** start the trailing stop 1.25 ATR before breakeven, and keep the first stop until the trail works. Then choose the drawdown with `risk`. Nothing else among about 150 variants held up. The version is in `strategies/chandelier_35_fix.ml`; `chandelier.ml` is unchanged.

Average of six bar clocks (bars cut at :00, :05, ... :25), Oct 2021 to Dec 2026, 0.25% option slippage:

| | Capital | Sharpe | CAGR | Max DD | Expected DD | Bad-luck DD (worst 5%) |
|---|---|---|---|---|---|---|
| chandelier | ₹10L | 1.86 | 28.8% | -9.7% | -11.6% | -17.9% |
| earlier trail | ₹10L | 2.07 | 30.8% | -7.9% | -9.6% | -14.3% |
| chandelier | ₹30L | 2.02 | 36.5% | -10.7% | -12.4% | -18.6% |
| earlier trail | ₹30L | 2.16 | 36.7% | -9.1% | -10.6% | -15.7% |
| earlier trail, risk 0.0025 | ₹30L | 2.19 | 30.1% | -7.4% | -8.7% | -13.3% |
| earlier trail, risk 0.0020 | ₹30L | 2.17 | 22.4% | -5.7% | -6.8% | -10.4% |

Expected and bad-luck drawdowns are the median and worst 5% of a 20-day block bootstrap.

## Evidence for the earlier trail

Sharpe, chandelier to earlier trail:

| Test | Sharpe | t of the difference |
|---|---|---|
| NIFTY futures 2010 to Oct 2021, 1.75 bp a fill | 1.36 to 1.56 | 1.9 |
| NIFTY synthetic 2021-26, six clocks, 0.5% slippage | 1.81 to 1.91 (better on 6 of 6) | 0.9 |
| Nasdaq 2019-24, 0.5 bp (the project's NQ file is known to be damaged) | 0.97 to 1.34 | 2.5 |
| S&P 500 2019-24, 0.5 bp | 0.54 to 0.55 | 0.1 |
| Nikkei 2001-26, 1 bp (cheaper than its real tick) | 1.13 to 1.44 | 3.6 |
| BTC / ETH, 1 bp | 0.20 to 0.02 / 0.45 to 0.46 | -1.6 / 0.1 |

- Starts from 1 to 2 ATR all work. Bootstrap gain: +0.20 (90% +0.04 to +0.36) in 2010-21, +0.14 (-0.09 to +0.34) in 2021-26.
- It trades 13% more, so the gain needs cheap fills: level with chandelier at 1% slippage.
- At the app's default 0.5% and ₹30L: CAGR 31.0% to 30.6%, Sharpe 1.80 to 1.88, drawdown -12.0% to -8.4%. The clock average says to expect about 1.5 points of that drawdown gain, not 3.6.
- Held bars with no stop: 111 to 0 (bug hunt issue 07).

## Why the drawdown is what it is

- A bootstrap of chandelier's own days gives a median drawdown of 13.9% at 16.6% volatility. The actual 12.7% is ordinary.
- Daily returns and their size have no autocorrelation, so cutting size after losses cannot help. It did not: every drawdown throttle and equity-curve filter lowered Sharpe in both eras.

## What failed

| Idea | Result |
|---|---|
| Drawdown throttle, equity-curve filter, own-volatility target | Sharpe lower or level in both eras |
| Trend agreement across horizons, efficiency ratio, wide-channel filter, entry buffer, low-volatility gate | lower |
| Half size on same-direction re-entries | 1.36 to 1.58 in 2010-21, worse on all six 2021-26 clocks |
| Trail that tightens with age | better 2021-26 and Nikkei, worse 2010-21 and S&P |
| Skip entries stretched from the EMA | better 2010-21, worse 2021-26 |
| Staggered bar clocks run together | correlation 0.92; about 1 to 2 points less drawdown, no Sharpe |
| 24 entry/filter/trail settings run together | 1.23 against 1.36 in 2010-21 |
| Holding only some positions overnight | no pattern in both eras |
| Noise-area intraday momentum (Zarattini, Aziz, Barbon) | negative after costs in 2021-26 |
| 20-minute fast version beside the 30-minute one | 2.08 to 2.42 on 2021-26, but it was tuned there: S&P 0.59 to 0.39, Nasdaq 1.02 to 1.11, and its settings on 30-minute bars score 1.0 against 1.36 in 2010-21. **Unproven.** |
| Chandelier on Nikkei as a partner | about 0 Sharpe in 2003-20 at the real 5-yen tick; one more tick takes 2021-26 from 1.48 to 0.53 |

## Costs

Sharpe by option slippage (three clocks): 0% 2.31, 0.125% 2.20, 0.25% 2.08, 0.5% 1.84, 1% 1.37. Median half-spread on the live tapes of 17, 18 and 21 December was 0.16-0.17% of premium for the front month. That is the quoted spread only, not what a stop order pays in a fast market.

Untested lead: weekly options have smaller premiums, and fees and the modelled slippage are a share of premium. They need more rolls, and there is no weekly data here. Recording live weekly quotes would settle it.

## Files

`.scratch/chandelier-mdd-sharpe/`: `lab.py` (runner), `knobs.ml` (chandelier with every idea behind a switch), one script per experiment, `check_in_project.py`, and `chandelier_35_fix.original.ml`, the file as it was before. The lab ran in a copy of the engine; `lab_stepper.ml` and `lab_costs.ml` are its two changed files.

## Rounding lots: `round` against `floor` (added 22 December)

The tables above use `floor`. `chandelier_35_fix.ml` now uses `round`. ₹10L, 0.25% slippage, six clocks (`rnd.py`):

| | Sharpe | CAGR | Volatility | Max DD | Bad-luck DD |
|---|---|---|---|---|---|
| chandelier, floor | 1.86 | 28.8% | 14.1% | -9.7% | -17.9% |
| chandelier, round | 1.97 | 37.9% | 17.1% | -11.3% | -20.6% |
| earlier trail, floor | 2.07 | 30.8% | 13.4% | -7.9% | -14.3% |
| earlier trail, round | 2.07 | 37.7% | 16.1% | -9.8% | -17.4% |
| earlier trail, fractional lots | 2.17 | 39.9% | 16.1% | -9.5% | -16.6% |

`floor` runs below the intended size on a small account; `round` matches it. For the earlier trail the extra CAGR is extra size, not a better Sharpe (the same at ₹11-12L; `round` gains about 0.1 at ₹8-9L). Peak leverage is 3.4 instead of 3.0.
