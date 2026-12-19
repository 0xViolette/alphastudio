# The video's 18.8% a year is a spreadsheet mistake, and half NIFTY with half gold beats the corrected rule

Studied 23 December 2026. Question: do the results in two factorlab videos hold, and do they last on more data?

- [Backtesting Dual Momentum Strategy](https://www.youtube.com/watch?v=MC71yZnAhRo): a free rule. Once a week, hold NIFTYBEES or GOLDBEES, whichever gained more in 28 weeks, but only if it beat a deposit's 3%.
- [1 Year of Dual Momentum Quant Strategy](https://www.youtube.com/watch?v=rvh37PiG9d4): the first year of a paid strategy, which picks shares too.

**Answer:** ₹100 became ₹294 (12.6% a year), not ₹482 (18.8%). The corrected rule falls about half as far as stocks, but so did half NIFTY and half gold, which also earned more. The paid strategy's year (+18.7% against -3.2% for the NIFTY 50) is believable but proves little.

After costs, before tax:

| | Return a year | Sharpe | Worst fall |
|---|---|---|---|
| **March 2001 to December 2026** | | | |
| The free rule, corrected | 13.8% | 0.48 | -31% |
| Half NIFTY, half gold | 14.9% | 0.68 | -29% |
| NIFTY 50 | 14.0% | 0.45 | -59% |
| Gold | 13.4% | 0.48 | -32% |
| **March 2007 to December 2026** | | | |
| The paid strategy, my version | 16.0% | 0.53 | -51% |
| Half NIFTY, half gold | 13.6% | 0.59 | -29% |
| NIFTY 50 | 11.8% | 0.35 | -59% |

## The free rule

- **The mistake:** the sheet gives each week's return to the choice made at that week's close. With it my code gives the published 382.33% and -11.42% exactly. Without it: 193.88% and -18.04%. The author has since corrected the sheet and the video's description, but not the video or the blog post.
- **Where it hides:** the 36 weeks in which the choice changed. The sheet books +44% for them; an investor would have lost 12%.
- **Tax makes it worse:** 5.5 switches a year. After tax the rule made 11.6%, half and half 13.9%, NIFTY 13.4%, gold 12.8%.
- **No sign of timing skill:** the same holdings moved to other dates did better 22% of the time. Of 77 settings, 11 beat half and half on return and none on Sharpe.
- **Other markets:** in the US since 1972 it beat half and half (13.4% against 11.0%), but not since 2015. In 21 countries since 2001 it beat half and half in 5 on return and 2 on Sharpe. It fell less than stocks in all 21.

## The paid strategy

The review gives the rules but not the look-backs, the exit rank or the trading day. I tested 60 ways to fill those gaps, each from 4 start days.

- **The year:** those 240 versions made -1.5% to +31.8%. A quarter reached 18.7%, and all beat the NIFTY 50.
- **Not proof:** over 20 years a lead that large came up in 27% of one-year stretches, and the strategy was behind the NIFTY 50 in 45% of them.
- **Bad stretches:** -51% in 2008, and 5.3% a year in 2016-20 against 13.4% for the NIFTY 50.
- **What earns the money:** picking the leading shares. With shares drawn at random the same rules made 7.2% a year.
- **Claims that fail:** it was 11 points ahead of small caps, not "more than 15". On 23 November 2026 it held three classes, though the review says two. The 20-year test it mentions is not published.

## What could still be wrong

- Gold had a great 25 years, which flatters half and half. In the US from 1980 to 2000 stocks made 16.7% and half and half 6.4%.
- Gold before March 2007 is the world price without import duty. Dividends before 2012 are assumed.
- The 21 countries share the same gold and the same crises.
- My version leaves out REITs, InvITs and micro caps, and uses treasury bills as debt.

## Rebuild it

```
uv run python -m research.dual_momentum.fetch
uv run python -m research.dual_momentum.study     # about three minutes
uv run python -m research.dual_momentum.report    # reports/dual-momentum/index.html
```
