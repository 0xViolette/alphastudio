# NSE • Trading unusual volume

[Interactive comparison](../../reports/opening_range/index.html) · [Short-side stresses](../../reports/opening_range/short_stress.csv) · [Replayed trades](../../reports/opening_range/short_replay.csv)

**The short side merits forward testing.** The paper's two-sided rule lost 15.11 bp per rupee traded after costs. A wider stop and a stronger volume requirement narrowed the loss to 2.94 bp. Separating that variant by direction revealed a 19.87 bp gain on shorts and a 20.30 bp loss on longs. Buying strong afternoon rallies and selling the next morning lost 11.86 bp. These results include Indian fees and 5 bp slippage per stock order.

### What to test next

Use only red 09:15–09:19 candles in historical F&O names, an open above ₹100, 14-session average turnover of at least ₹10 crore and a daily ATR above ₹2. Keep the five highest opening volume ratios at or above 5×. From 09:21 through 15:14, short a touch of that stock's opening low. Each slot gets the smaller whole-share quantity allowed by ₹6 lakh of notional at the trigger and ₹6,000 of planned stop risk. Buy back at half an ATR above the actual entry or the 15:15 open. No re-entry. The explanation to test is continued selling pressure after a heavily traded negative opening. With only 1–2× volume the same short setup lost 6.01 bp.

For example, AMBUJACEM opened at ₹563 on 23 December 2025 and ended its first five minutes at ₹555.45 on 41.9× normal opening volume. The simulated sale was 1,081 shares at ₹555 at 09:23. The ₹560.28 stop held. Covering at ₹546.60 at 15:15 made ₹8,226 after costs. This is an illustrative winning trade. Only 47.8% of all shorts were profitable.

### Results from 25 October 2021 to 31 December 2025

| ₹30 lakh account | Sharpe | CAGR | Worst drawdown | Ending capital |
|---|---:|---:|---:|---:|
| Chandelier alone | 1.813 | 33.66% | −13.22% | ₹100.99 lakh |
| Short signal alone | 1.583 | 8.15% | −3.69% | ₹41.63 lakh |
| Combined, 5 bp each side | 2.065 | 37.19% | −10.63% | ₹112.62 lakh |
| Combined, 10 bp each side | 1.927 | 35.46% | −11.32% | ₹106.78 lakh |
| Combined, 15 bp each side | 1.788 | 33.65% | −12.05% | ₹100.93 lakh |

* On 1,298 trades in 238 names across 666 of 1,040 sessions, the short signal earned ₹11.63 lakh. Daily correlation with Chandelier was +0.056. Chandelier uses 30-minute synthetic exposure, 0.5% premium slippage and zero extra ticks. Adding the shorts involves additional intraday exposure without resizing Chandelier.
* The design sample from May 2020 through 22 October 2021 earned 23.77 bp on 298 shorts. In the later sample gross profit of 34.44 bp paid 14.57 bp of fees and slippage. Profit was positive each year including partial 2021, though 2025's combined percentage return lagged Chandelier. The five best trading days provided 38% of net profit. Removing them left ₹7.25 lakh and a combined Sharpe of 1.988.
* An independent pass over the raw minute bars reconciled all 1,298 entries, exits and stop times. Median holding time was 324 minutes. Waiting until the next minute to enter and resetting the stop produced a combined Sharpe of 2.046. Varying the threshold to 4× or 6× yielded 2.016 and 2.011. On 1,287 matched intervals, a gross short of Nifty between the entry and exit minute opens earned 4.02 bp. Stocks after costs exceeded that by 16.16 bp on traded value. This simple comparison leaves stock-specific beta and sector risk uncontrolled.
* The paired 21-session bootstrap gives a nominal 95% interval of +0.098 to +0.422 for the change in Sharpe. At 10 bp slippage the interval spans −0.035 to +0.278. The short side was a planned diagnostic selected from 40 comparisons, including the main tests and cost controls. These bounds ignore that selection and the earlier parameter search. They cannot establish a discovery at 95% confidence.
* 127 trades exceeded 10% of printed volume on at least one leg. Three entries and four covers even exceeded all recorded minute volume. Charging an extra 20 bp for each leg above 10% lowered combined Sharpe to 2.026 at 5 bp and 1.887 at 10 bp. Actual fills are unknown. Prior-month F&O names matched the minute archive by symbol in 9,627 of 9,969 stock-months. Missing or renamed companies and the retrospective sample can bias returns.
* Forward test with timestamped short permissions, trigger quotes, available depth and simulated fills on both legs. The average edge reaches zero near 15 bp of slippage per side. Execution near 10 bp already makes the statistical evidence weak. No live orders were sent.

[Rules fixed before comparing the later period](protocol.md) · [All cases](../../reports/opening_range/comparison.csv) · [Yearly results](../../reports/opening_range/yearly.csv) · [Block bootstrap](../../reports/opening_range/bootstrap.csv) · [Audit](../../reports/opening_range/audit.csv)

## What the paper suggests

Zarattini, Barbon and Aziz, *A Profitable Day Trading Strategy For The U.S. Equity Market* (2024), [user-supplied PDF](file:///Users/ar7d3/Documents/4729284.pdf), pp. 9–10 and 14–17, Table 2. The authors report a 2.81 Sharpe on US equities in 2016–23. They pay $0.0035 per share, allow up to 4× leverage and trade a much broader sample including delisted companies. Their volume screen identifies unusually active stocks. The central question here is whether the subsequent move pays for Indian execution.

### Opening breakout

1. At 09:20 IST compare each stock's first five minutes of volume with its mean over the previous 14 openings. A missing opening in the lookback disqualifies it. Require the open above ₹100, simple 14-day ATR above ₹2, 14-day average turnover at least ₹10 crore and average volume at least one million shares. These rupee thresholds replace the US $5 and $0.50 thresholds. Daily inputs stop at yesterday.
2. Use at most the top 20 volume ratios ≥1. Prior-month NSE stock futures must extend through the trade date. This is a conservative proxy for [short eligibility under SEBI's framework, p. 99](https://www.sebi.gov.in/sebi_data/commondocs/dec-2024/RE_Chapter%201%20-%20Trading%20-%20NEW_p.pdf#page=99). It cannot confirm actual broker permissions or protection from a forced buy-in. All fills are cash equities. Broader-universe short results are diagnostic only.
3. From 09:21, buy a break of the high if the opening candle was green, sell a break of the low if red. A touch triggers. Dojis and untriggered orders leave empty slots. No replacements. Gaps execute at the worse open. Exit at 0.10 ATR adverse to the fill or the 15:15 open, using the next available print if late and last available price if none. Count a possible stop in the entry minute as a loss. The optimistic check ignores that stop if the open and close allow the opposite sequence.
4. Each slot gets ₹1.5 lakh with a 1% planned loss ceiling before costs and gaps. A separate run allows the paper's 4× cap. Sizing uses the known trigger, so gaps can exceed budget. The **surge** variant requires at least 5× volume, keeps five slots, drops the share threshold and uses a 0.50 ATR stop. Rankings always precede order fills.

### Afternoon rally held overnight

The hypothesis is that repricing after exceptional buying persists through the next open. A rally by itself and high turnover by itself are separate controls.

1. At 15:00, using trades through 14:59, require a rise from the previous adjusted close of at least twice the trailing 20-session standard deviation of daily returns, and cumulative volume at least four times the trailing 20-session average **full-day** share volume. Require a ₹100 open, ₹10 crore trailing average turnover and active trading in all five recent minutes.
2. Skip returns ≥19% and within 0.15 percentage points of +5% or +10% to reduce the chance of buying into a locked upper circuit. These are approximations. Rank by relative volume, retaining up to three. Target ₹3 lakh each at the signal price. No replacement for misses.
3. Buy over 15:05–09, sell over 09:20–24 the next exchange session. Use volume-weighted one-minute (high + low + close) / 3 as a proxy for a participation order. Cap fills at 1% of the eventual buy window volume. This assumes real-time participation and an ability to decline incomplete or flat windows. Actual partial fills could differ. Thin sales incur another 50 bp. If a normal sale is impossible, use 95% of the lower available next opening or closing mark, or 80% of entry if neither exists. Entry volume and caps are in as-traded shares.
4. The exit has unbounded gap and liquidity risk. [Short delivery and auction charges on buy-today-sell-tomorrow trades](https://support.zerodha.com/category/trading-and-markets/trading-faqs/general/articles/btst-risk) are possible. The model does not simulate these events, historical price bands, special settlement lists, trading halts, broker rejections or queue priority.

## Costs and comparison

Apply a common [NSE cash fee schedule](https://zerodha.com/charges/) to all years. Each side pays 0.00307% exchange, 0.0001% SEBI, and 18% GST on these plus brokerage. Intraday pays the lesser of ₹20 and 0.03% per order, 0.025% STT on sale and 0.003% stamp on purchase. Delivery pays 0.1% STT each way, 0.015% buy stamp, ₹15.34 DP and a conservative ₹20 per side even though the linked broker lists zero delivery brokerage. Five-child-order cases charge that brokerage five times. No income tax, borrowing costs or interest on idle money. Each stock fill loses another 5 basis points per side. News-driven spreads and impact may exceed this.

Capital starts at ₹30 lakh. Stock order budgets stay fixed. Add each signal's daily rupees to the unchanged project Chandelier path, including sessions with no orders. The stock strategy takes additional exposure. For the overnight path mark to the official close, assigning half of round-trip costs to each date. The indicative funding check reserves 20% of Chandelier peak daily notional plus either 20% of all intraday entries or the greater of morning and afternoon delivery capital. It uses the lower of opening and closing account equity. This is a rough check without historical SPAN, settlement, collateral or joint execution simulation.

Sharpe uses daily account returns, zero risk-free rate, sample standard deviation and actual sessions per year. Correlation compares Chandelier daily returns to fixed-budget strategy P&L. Report per-trade economics as aggregate rupees divided by aggregate entry value. Bootstrap intervals use 5,000 paired circular resamples of daily returns with 5, 21 and 63-session blocks. The annual P&L bounds divide by initial equity. Dependence beyond the block, multiple testing and survivorship can invalidate inference. The later period was withheld for these rules but has been used for earlier research in this workspace.

## Data and reproducibility

* [Minute bars pinned by Git object](https://github.com/rahulkanadia/IndianMarkets_DataBackfill/tree/af4d583e9bc0b5d7567b33bd5ec575cee5cbae3a) are a retrospective list. Retain the last duplicate minute, assume IST minute starts, reconstruct raw prices and shares from the ratio of NSE opening price to vendor opening price, and treat deviations below 0.3% as rounding. Cross-check highs, lows and volume against the daily file after simulation. The audit's clean subset uses 0.3% price tolerance and 10% volume tolerance, never for trade selection.
* Existing [NSE daily history](https://github.com/ancap97/NSEDATA4ME/tree/data) provides the calendar, unadjusted prices, split factors and lagged features. Repair [11 May 2022](https://archives.nseindia.com/content/historical/EQUITIES/2022/MAY/cm11MAY2022bhav.csv.zip) with the original exchange bhavcopy. Use the previous month's [F&O bhavcopy](https://github.com/SantoshSrinivas79/NSE-FNO-Data-bank/tree/0e793a9aa7c0c6e0925cebfa90305ec9729ad11d) as a dated screen. Ticker changes, delistings and missing histories still matter.
* The broader daily diagnostic uses the full-day close and volume with the next open. This cannot be traded at that close. It checks whether the direction survives outside the minute universe. The Nifty comparison uses average minute closes over the same two order windows as the stock trade. It is a market drift check, with no beta estimation.
* Use the project's existing daily equity, Nifty minute and options inputs. The fetchers cache public data locally. For a clean rebuild with changed inputs use a fresh cache directory in daily.py. Run from the repository root with the local environment installed.

```sh
eval "$(opam env --switch=. --set-switch)"
export ALPHASTUDIO_CACHE_DIR="$PWD/.scratch/tradealpha/analytics"
.venv/bin/python -m research.opening_range.fetch
.venv/bin/python -m research.opening_range.contracts
.venv/bin/python -m research.opening_range.daily
.venv/bin/python -m research.opening_range.tape
.venv/bin/python -m research.opening_range.baseline
.venv/bin/python -m unittest research.opening_range.test_execution
.venv/bin/python -m research.opening_range.study
.venv/bin/python -m research.opening_range.audit
.venv/bin/python -m research.opening_range.short_check
.venv/bin/python -m research.opening_range.dashboard
```

Generated files under `reports/opening_range` include the fill-level ledgers, daily paths, comparisons, annual attribution, sensitivity tests and diagnostics. The scripts place no orders.
