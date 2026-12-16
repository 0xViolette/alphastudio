# No model makes a good partner for chandelier; an opening short of F&O shares does, and it held in 2026

Studied 24 December 2026. Question: is there a strategy, preferably a model, on NIFTY or F&O shares that is decent alone and makes chandelier better? Sources: transcripts of 22 of neurotrader's 23 videos, and chosen pages from the twelve books given; the books were searched, not read through ([what each gave](videos-and-books.md)).

**Answer:** 48 tries against a pass mark written first. Every model failed. One simple rule passed: just after 09:20, short the F&O shares that fell in the first five minutes on at least five times their usual volume, and cover the same day. It is worth paper trading, not proven.

October 2021 to 23 December 2026, after costs, chandelier and each partner on the same ₹1 crore:

| | Average return a year | Sharpe | Worst fall |
|---|---|---|---|
| Chandelier alone | 30.7% | 1.81 | -13.2% |
| With the opening short | 37.9% | 2.12 | -11.9% |
| With momentum shares and gold | 36.6% | 2.15 | -11.6% |
| **With both** | **43.7%** | **2.48** | **-10.2%** |

## In this folder

- [results.md](results.md): every number, for all 48 tries, the checks and the combinations
- [rules-and-data.md](rules-and-data.md): the exact rules, costs, data traps, code map, and what to record in paper trading
- [videos-and-books.md](videos-and-books.md): what each video and book says and whether it was tested
- [plan.md](plan.md): the pass mark and tries as written before the results, with times

## The pass mark

Alone: Sharpe of 0.8 or more and a profit at double costs. With chandelier, risk 2 to 1 and at chandelier's volatility: Sharpe up by 0.2 or more, a worst fall no deeper, better in most separate periods. At most 12 tries in each of four groups; the best in the years for choosing is the only one that can pass.

## The opening short: passed

At 09:20 take F&O shares that trade ₹100 crore a day or more, are below their open, and did 5 times their usual first-five-minute volume; keep the five biggest surges. Sell each if it breaks its five-minute low. Cover at half its average daily range against, or at 15:15.

- **Alone:** Sharpe 1.42 from October 2021 to 2025, 0.67 at double costs.
- **With chandelier:** Sharpe up 0.41 (95% range 0.08 to 0.75), worst fall -13.2% to -8.6%, better in every year.
- **2026, which no study had seen:** Sharpe 2.00, 292 trades, +11.1%, worst fall -1.6%, 10 of 12 months up. The rule was fixed before any 2026 minute was fetched from Nubra.
- **Filled late:** 1 minute after the break 1.48 and 2.02 (2026), 5 minutes after 1.14 and 0.53.
- **Small accounts:** the same down to ₹10 lakh, 1.27 and 1.81 on ₹5 lakh.
- **Where the edge is:** until 2025, random falling F&O shares shorted the same way already made 0.82. In 2026 they made nothing, and only the volume surge paid.
- **Weak spots:** at double costs it adds only 0.09 to chandelier. Without its five best days 2026 is 0.53.

## Momentum shares and gold: missed by one line

17.5% of the capital in 20 low-beta momentum shares and 17.5% in GOLDBEES. Sharpe 1.18 alone, chandelier's Sharpe up 0.58, better in 7 of 9 periods since 2010. At the size the pass mark uses, the worst fall is -14.2% against -13.2%, so it fails. At an equal ₹1 crore the fall is shallower. In the years for choosing it made 0.77. Works down to ₹10 lakh (1.02).

## The models: failed

- **Ranking F&O shares** (ridge, trees, 33 inputs, long and short stock futures): it does predict, Sharpe 1.1 to 3.6 before costs in the years for choosing and 0.8 to 1.5 since. But the edge lasts about five days, a round trip costs about 0.18%, and the best try after costs since 2021 is 0.30.
- **Forecasting NIFTY** (prices, breadth, VIX, options): nothing even before costs. Best -0.36.
- **neurotrader's ideas** on 30-minute bars: the pick, trend-line breaks filtered by a random forest, went from 0.51 to -0.31. One model on all his measures made -0.05. NIFTY against Bank Nifty made 0.67 since 2021 but -0.08 before, so taking it now would be hindsight.
- **Only after a loser**, his turtle rule: chandelier's own trades show no such pattern (z 1.2 over 907 trades).

## Worth keeping from the videos

His shuffled-price test: run the rule on shuffled bars and count how often noise does as well. It is in `neuro.py` (`--shuffle`) and works for any rule on bars.

Noise did as well as the rule, 2010 to 2020, before costs, 1,000 shuffles each. He asks for less than 1%:

| Rule | Sharpe | Noise did as well |
|---|---|---|
| Close beyond the trend line | 0.75 | 0.4% |
| Flags | 0.63 | 2.6% |
| New high or low of 72 bars | 0.52 | 5.5% |
| The same, only after a losing trade | 0.48 | 8.6% |
| Early inverse head and shoulders | 0.31 | 36.6% |
| Visibility graph | -0.11 | 61.3% |
| In when loud, out when quiet | -0.29 | 84.2% |

Only the trend-line break passes, so its pattern was probably real. It still made just 0.27 after costs, and -0.10 since 2021. The pick failed on costs, so his fourth step, a walk-forward shuffle, was not run.

## Combining

Six ways, from equal rupees to weights learnt by a model: Sharpe 2.48 to 2.83, all better than 1.81. The learnt weights are no better than equal risk. Sharing out risk needs the partners at about twice their tested size, so trust the equal-rupee figure, 2.48.

## What could still be wrong

- **Fills** on the short: it sells into a fast fall, and no order has been placed.
- **Availability:** intraday shorting needs the share on the broker's list that morning. Past lists were not checked.
- **The archive to 2025** is mostly shares that still trade; the F&O list for 2026 is that of November 2025. LTIM and ICICIPRULI had no 2026 minutes.
- **Seen before:** other studies found both simple rules earlier the same day on 2021-25. Only 2026 is new, and only for the short.
- **Margin** for the three together is not modelled. Whole-share rounding is not modelled for the momentum shares.
- **A false find, caught:** an intraday version of the ranking model showed Sharpe 9 because it traded at the opening print it was computed from. From 09:20 it made 0.26.

## Not tried

Trading the share-ranking model only when its forecast beats the cost. It was not among the 12 tries agreed, so it needs a new plan.

## Rebuild it

Code: `research/partner_models/`. Page: `reports/partner-models/index.html`. Saved results: `.scratch/partner-models/cache/`.

```
uv run python -m research.partner_models.unseen      # 2026; --fetch first, only while no live run uses the account
uv run python -m research.partner_models.combine
uv run python -m research.partner_models.checks
uv run --no-build --with "numba<0.63" --with scikit-learn python -m research.partner_models.neuro [--second | --shuffle]
uv run python -m research.partner_models.report
```
