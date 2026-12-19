# Learning quantitative equity trading

**Goal:** add return streams that don't move with chandelier. The NIFTY research showed another NIFTY price signal won't do it. Ranking stocks against each other and holding factor risk might.

Titles are from memory. Check authors and editions before buying.

## 1. The shift: ranking stocks, not timing one

| Resource | What it teaches | Use for the portfolio |
|---|---|---|
| Clenow, *Stocks on the Move* | Long-only momentum portfolio: ranking, market-trend filter, volatility sizing, rebalancing | First equity strategy: a monthly momentum portfolio |
| Gray & Vogel, *Quantitative Momentum* | How to measure momentum well (smooth paths beat jumpy ones) | Better ranking rule |
| Gray & Carlisle, *Quantitative Value* | Value and quality screens, avoiding accounting traps | Second signal to blend with momentum |
| Clenow, *Trading Evolved* | Python portfolio backtests, survivorship bias, index members as of each date | Building the backtest correctly |

## 2. Why the returns exist

| Resource | What it teaches | Use for the portfolio |
|---|---|---|
| Ilmanen, *Expected Returns* | Value, momentum, carry and low-risk premia across markets | Telling a real premium from a lucky backtest |
| Ang, *Asset Management* | Factors as risks you're paid to hold | Choosing which risks to own next to chandelier |

## 3. Portfolio construction

| Resource | What it teaches | Use for the portfolio |
|---|---|---|
| Grinold & Kahn, *Active Portfolio Management* | Skill × number of independent bets; combining signals | How much each strategy should get |
| Paleologo, *Advanced Portfolio Management* / *The Elements of Quantitative Investing* | Practical risk models, hedging, sizing | Sizing chandelier and the equity book together |
| Isichenko, *Quantitative Portfolio Management* | How statistical arbitrage works end to end (dense) | Later, if you go market-neutral |

## 4. Papers (free on SSRN)

- **Momentum and its crashes:** Jegadeesh & Titman (1993); Daniel & Moskowitz, *Momentum Crashes*; Barroso & Santa-Clara, *Momentum Has Its Moments*. Use: volatility-scaling the momentum book to cut its drawdowns.
- **Factors:** Asness, Moskowitz & Pedersen, *Value and Momentum Everywhere*; Frazzini & Pedersen, *Betting Against Beta*; Asness, Frazzini & Pedersen, *Quality Minus Junk*. Use: choosing the second and third signals.
- **Staying honest:** Harvey, Liu & Zhu, *…and the Cross-Section of Expected Returns*; McLean & Pontiff on post-publication decay; Jensen, Kelly & Pedersen, *Is There a Replication Crisis in Finance?* Use: how much to discount a backtest.
- **Idea list:** Kakushadze & Serur, *151 Trading Strategies*.

## 5. India

- **IIM Ahmedabad Indian factor data library.** Free factor returns for Indian stocks. Quickest check of which premia have existed here.
- **NSE Indices methodology papers** (momentum, low-volatility, quality, alpha). Published recipes on Indian stocks.
- **NSE bhavcopy and corporate-action archives.** Raw data for a backtest that includes delisted stocks.

## 6. Practice

- **WorldQuant BRAIN** (free): write stock-ranking signals on clean data with instant feedback.
- **QuantConnect** (free tier): learn portfolio mechanics on clean US data first.
- **Reading:** Alpha Architect, Robert Carver's blog, Quantocracy, AQR research library.
- **ML:** Stefan Jansen, *Machine Learning for Algorithmic Trading* (with GitHub notebooks).

## How it adds to chandelier

1. **Check the premia.** Use the IIMA data to see whether momentum, low-volatility and quality paid in India.
2. **Build clean data.** NSE bhavcopy with index members as of each date, delisted stocks, and split and bonus adjustments.
3. **Test one strategy.** Monthly momentum, top 20–30 stocks. Design on 2010–21, check once on 2021–26, with full costs (about 0.25% a round trip).
4. **Measure it next to chandelier.** Check its correlation with chandelier, then the combined Sharpe and drawdown, as in the NIFTY research.
5. **Make the capital do two jobs.** Pledge the shares as chandelier margin, as in the 19 Dec pledged-ETF idea.
6. **Add signals later.** Quality or low-volatility, then risk-based sizing across both strategies.

**Expect** a Sharpe of about 0.8–1.2 on its own and 30–40% drawdowns. Its value is low correlation with chandelier, not its stand-alone Sharpe. Cash-market shorts must close the same day, so it's long-only.
