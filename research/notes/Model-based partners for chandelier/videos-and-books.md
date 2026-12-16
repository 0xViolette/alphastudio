# What the videos and books gave

Background for the [study](summary.md). Read this before testing one of these ideas again.

## neurotrader

[Channel](https://www.youtube.com/@neurotrader888/videos). I read automatic transcripts of 22 of the 23 videos, not the pictures. "Automated Price Trend Lines in Python" (wbFoefnidTU) would not download; its method was taken from the video that uses it. He trades hourly Bitcoin and mostly leaves out fees. Figures are Sharpe on NIFTY after costs, 2010-20 then since October 2021.

### His method, the part worth keeping

1. Find a rule that does very well on the training years.
2. Shuffle the bars many times and optimise the rule on each. Noise should do as well less than 1% of the time.
3. Test forward: refit on the past, trade the next stretch.
4. Shuffle only the forward stretch. Noise should do as well less than 5% of the time over one year, 1% over two or more.

He measures returns bar by bar rather than by trade, and prefers a rule that works at every look-back over the best single one. The method is from Timothy Masters' books. In this study the shuffle keeps each bar's time of day and shuffles overnight gaps apart from bars, because NIFTY has an open and Bitcoin does not.

### Each video

| Video | Idea | Here |
|---|---|---|
| [How I Develop Trading Strategies](https://www.youtube.com/watch?v=NLBXgSmRBgU) | The four steps above | Used as a test |
| [Donchian channel](https://www.youtube.com/watch?v=ncJKep-6vU8) | New high or low, works at every look-back in crypto | Try 1: 0.32, -0.14 |
| [Trade dependence](https://www.youtube.com/watch?v=BM3KZPg6zic) | Trade the breakout only after a losing trade | Try 2: 0.32, 0.06. No such pattern in chandelier |
| [Self-exciting behaviour](https://www.youtube.com/watch?v=wdsiZBIhAFw) | Hawkes volatility: enter when loud, leave when quiet. He values the exit most | Try 3: -0.39, 0.04. As an exit for chandelier: not tested |
| [Trend line breakout with machine learning](https://www.youtube.com/watch?v=jCBnbQ1PUkE) | A random forest decides which breaks to take | Tries 4 and 5: 0.27, -0.10 and 0.51, -0.31 |
| [Flags and pennants](https://www.youtube.com/watch?v=Lb5SPCTp4uY) | Flags work on Bitcoin, pennants do not | Try 6: -0.18, -1.13 |
| [Head and shoulders](https://www.youtube.com/watch?v=6iFqjd5BOHw) | Only the inverse one, spotted early, works | Try 7: 0.18, 0.05 |
| [Market profile levels](https://www.youtube.com/watch?v=mNWPSFOVoYA) | Support and resistance from price density | Try 8: -0.15, 0.01 |
| [Visibility graphs](https://www.youtube.com/watch?v=bA1I4Upzxgc) | Path length of prices against that of their mirror | Try 9: -3.60, -4.17 |
| [Mining chart patterns](https://www.youtube.com/watch?v=P4u5drToePM) | Group similar shapes, trade the best. Depends on the random seed | Try 10: -1.48, -2.57 |
| [Intramarket differences](https://www.youtube.com/watch?v=n2mY86S01fg) | An indicator less the same one on a related market | Try 11, NIFTY less Bank Nifty: -0.08, 0.67 |
| [Reversibility](https://www.youtube.com/watch?v=W8kfC0NhKEw) | How differently prices look run backwards; almost unrelated to other inputs | Input of try 12: -0.22, -0.05 |
| [Permutation entropy](https://www.youtube.com/watch?v=PsQbKJvpGDU) | How disordered recent bars are; a filter, not a signal | Input of try 12 |
| [Volume spread](https://www.youtube.com/watch?v=FmPThiXtLYc) | Range larger or smaller than volume explains | Input of try 12 |
| [Moving averages as support](https://www.youtube.com/watch?v=3zI_l_P-lF8) | Hourly Bitcoin bounces off them more than shuffled prices do | Not tested: no trading rule |
| [Candlesticks by genetic search](https://www.youtube.com/watch?v=2XQ3PsZActM) | A small edge that shrinks each year; he would not trade it | Not tested |
| [Harmonic patterns](https://www.youtube.com/watch?v=ODHlC9YuowY) | Weak; he calls the Fibonacci ratios pseudo-science | Not tested |
| [Market structure](https://www.youtube.com/watch?v=EuFakzlBLOA), [three algorithms](https://www.youtube.com/watch?v=X31hyMhB-3s) | Ways of marking tops and bottoms | Tools, no rule |
| [Volume seasonality](https://www.youtube.com/watch?v=TRkTMbhZywI) | Volume jumps in the first minute of each hour or quarter hour | Bitcoin's clock, not tested |
| [Ethereum's locked value](https://www.youtube.com/watch?v=9W5mczpSboE) | Crypto only | Not applicable |
| [Books](https://www.youtube.com/watch?v=ftFptCxm5ZU) | Carver, Kaufman, López de Prado, Vince, Ehlers, Masters, Penfold and others. Masters is his favourite author | Reading list |

## The twelve books

**I did not read them through.** I extracted the text of all twelve, searched them for this problem, and read chosen pages of a few. Page numbers are those of the PDF.

| Book | What was used |
|---|---|
| Isichenko, *Quantitative Portfolio Management* | Read p. 54-59, 174-176, 232-234, 264-266. A share's move without unusual volume tends to reverse, one on heavy volume can continue, which fits the opening short; many weak forecasts combined to beat costs; averages of separate models over one model on everything; trade only when the forecast is worth more than the round trip, the idea still untested here; overfitting the forecast is the worst kind |
| López de Prado, *Advances in Financial Machine Learning* | Found p. 132-135. Leave out training rows whose labels overlap the test, plus a gap; the deflated Sharpe ratio for many tries |
| Carver, *Advanced Futures Trading Strategies* | Found p. 113 and 217. Costs should take at most a third of the expected Sharpe ("speed limit") |
| Ilmanen, *Expected Returns* | Found p. 58, 61, 377, 390. Short-term reversal is pay for providing liquidity and its cost is high; calm shares beat wild ones |
| Aronson and Masters, *Statistically Sound Machine Learning* | Contents and search hits only: walk-forward and permutation tests |
| Carver, *Systematic Trading*; Chan, *Machine Trading*; Qian, Hua and Sorensen, *Quantitative Equity Portfolio Management* | Search hits only |
| Bandy, *Quantitative Technical Analysis*; Chan, *Quantitative Trading*; Jansen, *Machine Learning for Algorithmic Trading*; Zheng and Casari, *Feature Engineering for Machine Learning* | Text extracted, not read |

## Kept on this Mac, not in git

`.scratch/partner-models/reading/` has the transcripts (`videos/`, named by video id) and the books' text with page marks (`books/`), so they can be searched without extracting them again.
