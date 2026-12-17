# Realistic slippage, spreads and impact cost for NIFTY monthly near-ATM options (and NIFTY futures), 2024–2026

Research date: 9 Dec 2026. Reference numbers from the brief: the backtest charges each leg 1 tick (₹0.05) + 0.5% of that leg's premium. With call + put ≈ ₹680, that is 0.10 + 0.005 × 680 = **₹3.50, or about 3.5 index points per synthetic fill**. The synthetic's delta is about 1, so ₹ per unit ≈ index points. UAT measured (one day, 9 fills): ordinary fills about 2.7 points; one cancel-and-reprice fill about 8.4 points; one gap-at-open fill about 15.6 points.

Trust levels used below. **High**: SEBI/NSE documents, academic papers, exchange or broker rulebooks. **Medium**: vendor or engineering blogs that show a method. **Low**: retail education blogs with no data source.

## 1. Quoted bid-ask spreads: monthly ATM vs weekly ATM vs NIFTY futures, intraday, and by days to expiry

### Takeaway
Free, exchange-grade spread statistics for NIFTY options by expiry or time of day do not exist publicly. Low-trust 2026 practitioner figures put **monthly ATM spreads at about ₹0.50–₹1.20**, slightly wider than weekly ATM at ₹0.40–₹0.80. On a ~₹340 leg that is roughly 0.15–0.35% of premium, so the half-spread is about 0.07–0.18%. The bigger structural fact comes from SEBI: in FY26 only **~3% of index-options turnover was in contracts with more than 7 days to expiry (1% beyond 10 days)**. A NIFTY monthly is therefore a thin, side-show contract for roughly three weeks of each month, and only becomes the liquid front contract in its expiry week. Intraday, spreads follow the usual U-shape. They are widest at the 09:15 open, tightest 10:00–14:30, and widen again into the close.

### Cited Findings
- **Monthly vs weekly ATM spreads (low trust, 10 Apr 2026, no data source cited):** NIFTY ATM weekly ₹0.40–₹0.80; ATM monthly ₹0.50–₹1.20; 5% OTM weekly ₹0.30–₹0.60; 5% OTM monthly ₹0.60–₹1.50. The page calls ATM spreads "surprisingly tight on both" and says "the volume difference is minimal at the ATM strike". OTM monthly volume is "lighter". — [Nifty Paper Trade, Weekly vs Monthly](https://niftypapertrade.in/learn/weekly-vs-monthly-options)
- Other unsourced practitioner ranges, all low trust and conflicting: NIFTY ATM spreads "typically ₹0.05 to ₹0.50"; NIFTY ATM "₹0.40–₹0.80 (very tight)"; NIFTY option spreads "under 0.15%". — [search aggregate: niftywise](https://niftywise.org/blog/how-to-choose-the-right-strike-price-in-nifty-options); [strike.money](https://www.strike.money/options/options-spread-strategy) (strike.money cites a "2024 NSE study" I could not locate)
- **Order-book evidence (unverified, abstract snippet only; SSRN page returned 403):** a working paper by a single author, using NSE order-book logs for 36 options per index from 16 Sep to 23 Oct 2026, says a quoter joining the best bid/ask earns about **₹12 per lot per fill on NIFTY** (₹23 on BANKNIFTY) and is "picked off in one second" by adverse selection. At a 65-unit lot, ₹12/lot ≈ ₹0.18/unit of half-spread, implying an average quoted spread of about ₹0.37 across its sample (my arithmetic; the sample is probably weekly-dominated). — [SSRN 7667778, "Picked Off in One Second"](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=7667778)
- **Days-to-expiry concentration (high trust, SEBI, Aug 2026):** "In FY26, only about 3% of turnover was in contracts with more than seven days to expiry, and just 1% in contracts with more than ten days to expiry". About 97% of index-options turnover in March 2026 was in contracts with ≤7 days to expiry. The 0DTE share was 70% in FY25 and 59% in FY26. — [SEBI, Profitability of Individual Traders in the EDS FY25–FY26 (Aug 2026), §6.12–6.14](https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1787233506209.pdf)
- **Liquidity by maturity (academic, NIFTY data Apr 2022–Aug 2024):** longer-dated NSE option contracts "are less frequently traded and tend to exhibit lower liquidity". A related arXiv paper notes that contracts with very long or very short maturities "have significantly low trading volumes". (Attribution between these two arXiv papers comes from search snippets and was not verified.) — [arXiv 2409.08205](https://arxiv.org/pdf/2409.08205); [arXiv 2508.14577](https://arxiv.org/pdf/2508.14577)
- **Broker rule as a revealed-preference signal:** Zerodha allows market orders on NIFTY/BANKNIFTY monthly options only for the current and next month. Later months are blocked because "illiquid contracts may have bid/ask prices that differ significantly from the last traded or theoretical prices". (No effective date given; page current 2026.) — [Zerodha support: market orders in monthly options](https://support.zerodha.com/category/trading-and-markets/trading-faqs/articles/market-orders-monthly-options)
- **Weekly-cycle liquidity (low trust, Apr 2026):** NIFTY weeklies expire on Tuesday. A new weekly cycle opens Wednesday with OI at zero and "light" morning volume. On expiry afternoon, "futures and ATM options [volume] is high; everywhere else is thin". — [Nifty Paper Trade](https://niftypapertrade.in/learn/weekly-vs-monthly-options)
- **Intraday profile (medium trust; illustrative "modelling multipliers", not exchange statistics; 4 Jul 2026):** slippage multipliers relative to mid-session: 09:15–09:20 **4.0×**; 09:20–10:00 2.0×; 10:00–14:30 1.0×; 14:30–15:20 1.6× ("worse on expiry day"); 15:20–15:30 3.0×. The example ATM weekly has a ₹1 spread ≈ 0.5% of a ~₹200 premium mid-session. The article recommends rejecting strikes whose spread exceeds 2–3% of mid. — [QuaTick, Slippage and Impact Cost on NSE](https://quatick.com/resources/articles/slippage-and-impact-cost-india)
- **Academic U-shape (older; NSE equities, not options):** a study of the 20 most-traded NIFTY stocks finds a U-shaped intraday bid-ask spread, attributed to liquidity providers' market power at the open and close. — [Intraday liquidity patterns in Indian stock market (J. Asian Economics, 2013)](https://www.sciencedirect.com/science/article/abs/pii/S1049007813000596); [Monash PDF](https://www.monash.edu/__data/assets/pdf_file/0008/925811/intraday_liquidity_patterns_in_indian_stock_market.pdf). An NSE working paper also finds evidence "consistent with a U-shaped pattern of intra-day spreads". — [NSE Final Paper No. 128, Understanding the Microstructure of Indian Markets](https://nsearchives.nseindia.com/content/research/comppaper128.pdf)
- **Near-expiry widening (academic, NIFTY options 2012–2017, old):** arbitrageurs unwinding near expiry can widen bid-ask spreads, and box-spread parity violations are frequent. — [Indian Journal of Finance, Testing the Efficiency of Indian Index Options Market](https://www.indianjournaloffinance.co.in/index.php/IJF/article/download/132492/99724/340991)
- **NIFTY futures tick and spread:** the futures tick rose from ₹0.05 to **₹0.10 for index levels 15,000–30,000, effective 15 Apr 2025**, with monthly reviews. Index options remain at ₹0.05. The author *expects* wider spreads and more slippage on news; this is not measured. — [Marketcalls, NSE Tick Size Revision 2025](https://www.marketcalls.in/exchange-news/nse-tick-size-revision-in-2025.html)
- An older NSE paper notes NIFTY futures have tighter spreads than the underlying stocks. — [NSE Paper 59](https://nsearchives.nseindia.com/content/research/Paper59.pdf)

### Inferences
- A synthetic crosses **two** option spreads. At ₹0.50–₹1.20 per monthly ATM leg, the pure half-spread cost of a marketable synthetic fill is about **0.5–1.2 index points**; at the SSRN-implied ~₹0.37 spread it is about 0.4 points. A NIFTY future at a 1-tick (₹0.10) spread would cost about 0.05 points to cross. The 1-tick futures spread is my assumption, not a sourced figure. On spread alone the synthetic is roughly 10–20× more expensive to cross than the future. Both are small next to the 2.7-point ordinary fills measured in UAT.
- The SEBI DTE distribution means the monthly's liquidity is very uneven across the month. From roughly expiry-21 to expiry-8 days it sits in the ~3% ">7 DTE" bucket, with depth well below the weekly's. In its final week the monthly *is* the front weekly-equivalent (NIFTY monthly expiry is the last Tuesday, the same day as that week's weekly). So the backtest slippage should arguably be *higher* early in the monthly cycle. The %-of-premium model already does this partly, because ATM premiums are larger early in the cycle.
- An event-driven stop strategy on 30-minute bars will fire some triggers in the 09:15–09:45 bar. That bar carries about 2–4× the mid-session cost by QuaTick's illustrative multipliers.

### Gaps
- No free, primary, time-stamped spread series for NIFTY monthly vs weekly options by DTE or time of day. NSE sells tick/order-book data; I could not reach it. The SSRN order-book paper's full text was blocked (403).
- No measured, sourced NIFTY futures quoted spread for 2025–26 after the tick change.
- No public depth-at-touch figures for monthly ATM strikes. These are needed to confirm that 1–4 lots (65–260 units) have zero walk-the-book impact.

## 2. NSE impact cost publications and academic studies of NSE index-options liquidity

### Takeaway
NSE publishes impact cost for the **NIFTY 50 cash basket** (about 0.02% for a ₹50 lakh portfolio, Mar 2026) and uses impact cost in index-eligibility rules. It does **not** appear to publish a routine impact-cost series for NIFTY options or futures. Academic work on NIFTY options microstructure is thin and mostly old. The newest primary evidence is SEBI's Aug 2026 study, which documents turnover, participation and liquidity-provider concentration but **not spreads**.

### Cited Findings
- NIFTY 50 basket impact cost: **0.02% for a ₹50 lakh portfolio, for March 2026** (NSE index page, via search snippet). — [NSE NIFTY 50 index page](https://www.nseindia.com/products-services/indices-nifty50-index)
- Index-eligibility rule: a stock must trade at an average impact cost ≤0.50% for 90% of observations over six months, for a ₹10 crore basket. — [NSE, Methodology Document for Equity Indices](https://nsearchives.nseindia.com/content/indices/Method_NIFTY_Equity_Indices.pdf)
- **NIFTY futures impact cost about 0.0082%** (Zerodha Varsity; chapter last updated 2021, figure likely older). It describes NIFTY futures as the most liquid contract. — [Zerodha Varsity, Nifty Futures](https://zerodha.com/varsity/chapter/nifty-futures/)
- NSE clearing scales the SPAN price-scan range by √3 when a security's mean impact cost exceeds 1%, so impact cost feeds margins rather than being a published options statistic. — [NSCCL SPAN](https://www.nseclearing.in/risk-management/equity-derivatives/nsccl-span)
- **Liquidity providers (SEBI, FY26):** proprietary desks ≈ **60% of equity-derivatives turnover** (FPIs ≈ 7%). In index options, the **top 5 prop entities = 62%, top 10 = 85%, top 20 = 90% of prop turnover**. SEBI says their presence "contributes to tighter bid-ask spreads, continuous quote availability" and that "options liquidity is therefore closely tied to the continued participation of these few large firms". — [SEBI, Aug 2026, §6.19](https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1787233506209.pdf)
- Market-maker adverse selection on NSE index options (Sep–Oct 2026 order-book data, unverified abstract): passive quotes are picked off within about one second. — [SSRN 7667778](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=7667778)
- Impact-cost mechanics (practitioner): impact applies only when order size exceeds depth at the touch; for a one-lot retail index-futures order "impact is effectively nil". — [QuaTick](https://quatick.com/resources/articles/slippage-and-impact-cost-india)

### Inferences
- In rupee terms the Varsity 0.0082% figure was about 0.5–0.6 points at the 6,000–8,000 index levels of its era. Applied mechanically at ~26,000 it would be about 2 points, but impact costs do not scale linearly with index level, and the figure should be treated as stale.
- Because a few prop firms provide most liquidity, spreads and depth can gap wider abruptly when they pull quotes (news, opening auction aftermath, volatility spikes). That is exactly when stop orders fire.
- For 1–4 lots in NIFTY ATM, impact beyond the touch is probably negligible in normal conditions. The cost is dominated by spread plus price movement during latency, not size.

### Gaps
- No NSE-published impact-cost or liquidity series specific to NIFTY options (by strike or expiry) was found for 2024–2026.
- No peer-reviewed post-2023 study of NIFTY options spreads by moneyness and maturity was found. The closest are arXiv pricing papers that only remark on low long-dated liquidity.

## 3. Slippage of stop / momentum-triggered orders vs the trigger price

### Takeaway
Direct, quantified evidence is scarce and mostly non-Indian. CFTC data show stop executions cluster on high-range days, with slippage usually small but occasionally large. FX evidence shows price trends accelerate through stop clusters. In India the mechanics make it worse for options. **SL-M orders on index options have been banned since 27 Sep 2021**, so a stop must be a stop-limit order. When price jumps through the limit, the order rests unfilled until it is cancelled and repriced. That is the mechanism behind the 8.4-point cancel-and-reprice fill in the brief. A stop-triggered order should be modelled as "trigger + spread + adverse drift during latency", with a fat right tail. A random-time order pays only "spread ± noise".

### Cited Findings
- **CFTC (Fett & McPhail, "Stop Orders in Select Futures Markets", 29 Aug 2017; CME data 2014–2016; E-mini S&P, 10Y T-Note, WTI):**
  - Stops were 0.3–2% of outright volume.
  - About 95–99% of executed stops were stop-limit.
  - The stop-execution share *rises with the daily trading range*.
  - Slippage in stop-market orders was "uncommon" but "could sometimes be significant".
  - (Secondary summary; original not fetched.) — [Pterido Substack summary of CFTC study](https://pterido.substack.com/p/are-they-really-hunting-your-stop)
- **FX stop cascades (Osler, FRB New York):** price trends accelerate after crossing levels where stop orders cluster. (Via the same secondary source.) — [Pterido Substack](https://pterido.substack.com/p/are-they-really-hunting-your-stop)
- Futures slippage grows with order size, price volatility and bid-ask spread. A cited 1992 study links extreme intraday moves to large stop-order slippage. (Abstract only, partly garbled.) — [ResearchGate: Slippage and the Choice of Market or Limit Orders in Futures Trading](https://www.researchgate.net/publication/46539020_SLIPPAGE_AND_THE_CHOICE_OF_MARKET_OR_LIMIT_ORDERS_IN_FUTURES_TRADING)
- Momentum worsens realised-vs-quoted slippage because many traders move the same way (DeFi/Uniswap evidence, weak analogy). — [arXiv 2309.13648](https://arxiv.org/html/2309.13648v2)
- **India, order-type constraints:**
  - NSE discontinued SL-M orders for index and stock options from **27 Sep 2021** (NSE/FAOP/49677); such orders are rejected. — [Angel One notice](https://www.angelone.in/announcements/market/sl-m-orders-for-options-to-be-discontinued-by-nse); [Zerodha bulletin, 20 Sep 2021](https://zerodha.com/marketintel/bulletin/305785/stop-loss-market-sl-m-orders-blocked-for-index-options)
  - Workaround: an SL-limit order with the limit set beyond the trigger. — [Zerodha support](https://support.zerodha.com/category/trading-and-markets/product-and-order-types/order/articles/how-to-use-sl-l-order-like-a-sl-m-order)
  - NSE **Limit Price Protection** applies to limit and SL-L orders in index and stock options; market orders bypass LPP and are capped only by broker "market price protection". — [NSE LPP FAQs](https://www.nseindia.com/static/trade/limit-price-protection-faqs)
  - Example broker MPP for index options: premium >₹50 → **2.5%** buffer; ₹20–50 → 5%; ₹10–20 → 10%; <₹10 → 20%. — [Angel One MPP](https://www.angelone.in/news/product-updates/market-price-protection-mpp-on-angel-one-safeguarding-your-orders)
- Practitioner guidance: convert a limit to market "after a few seconds"; calibrate slippage by session window, instrument and size, and compare the **90th percentile** of realised slippage to the backtest assumption. — [QuaTick](https://quatick.com/resources/articles/slippage-and-impact-cost-india)
- NSE option market makers are adversely selected within about 1 second (unverified abstract). This means informed or momentum flow moves the quote quickly, which is the flip side of a taker chasing a moving price. — [SSRN 7667778](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=7667778)

### Inferences
- **Decomposing the UAT ordinary fill:** 2.7 points measured, minus roughly 0.5–1.2 points of two-leg half-spread (Section 1), leaves about **1.5–2.2 points of adverse drift between trigger and fill**. That is consistent with momentum continuation through a stop level and with a stop-limit order's latency.
- In ₹ terms, 2.7 points ≈ **0.40% of the ₹680 combined premium**. The 8.4-point reprice ≈ 1.24%; the 15.6-point gap fill ≈ 2.3%.
- Random-time (e.g., scheduled rebalance) marketable orders should cost close to half-spread only (about 0.5–1.2 points for the synthetic). Stop-triggered orders cost systematically more, and the excess rises with volatility, the "stop execution share rises with range" finding.
- With SL-M unavailable, the cancel-and-reprice tail (8.4 points here) is a structural feature, not bad luck. Its frequency depends on how far beyond the trigger the limit is set, how fast the market moves, and the reprice timer (3 s here). With a two-leg synthetic there is also **legging risk**: one leg fills, the other must be chased.

### Gaps
- I found no India-specific empirical study of stop-order slippage vs trigger for NIFTY options or futures.
- The CFTC study's tick-level slippage distribution was not retrieved, only the secondary summary.
- No public data on how often SL-limit orders in NIFTY options fail to fill on the first attempt.

## 4. Slippage assumptions used by Indian practitioners and platforms; is 0.5% of premium per leg conservative for monthly ATM?

### Takeaway
Practitioner assumptions for liquid NIFTY options cluster at **0.2%–1% of premium per fill**, with 0.5% the modal "realistic/conservative" choice. None of them publishes calibration data. Against quoted spreads alone, 0.5% + 1 tick per leg is **conservative**: about 3.5 points versus 0.5–1.2 points of half-spread. Against *stop-triggered* fills it is **about right for ordinary fills**: 3.5 points vs 2.7 measured, about 30% headroom. It is **too low for the tail**: reprice fills at 8.4 points and gap-through fills at 15.6+ points. The model is acceptable on the median and light on the mean, because the tail drives the mean.

### Cited Findings
- **AlgoTest (11 Jun 2026, updated 15 Jul 2026; no data cited):** for liquid NIFTY options, "conservative" is **0.5% on selling, 1% on buying**; SENSEX 1% / 1.5%; "aggressive" for NIFTY 0.5–1%. — [AlgoTest blog](https://algotest.in/blog/what-is-the-impact-of-slippage-on-an-algo/)
- QuantNifty: models **0.2% per fill** on Indian index options, applied on both entry and exit, and argues slippage must be charged on every fill, not once per round trip (search snippet; date not verified). — [QuantNifty, Options backtesting](https://quantnifty.com/guides/options-backtesting)
- Zerodha-hosted ORB backtest on NIFTY options used **0.2% slippage** (search snippet). — [In the Money by Zerodha, ORB Part 2](https://inthemoneybyzerodha.substack.com/p/how-to-trade-opening-range-breakout)
- SSRN working paper on NIFTY 50 volatility-risk-premium strategies used **0.5% of premium** slippage plus STT and brokerage, and found all strategies negative net of costs (abstract snippet only; page returned 403). — [SSRN 6876580](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=6876580)
- A DEV Community backtest used **1% of premium per fill**, which shrank results considerably. — [DEV Community](https://dev.to/shashank_tickjury/does-an-option-strategy-work-better-for-the-buyer-or-the-seller-5fic)
- QuaTick (Jul 2026): ATM weekly mid-session ≈ ₹1 spread = 0.5% of a ₹200 premium. Fixed-rupee spreads make %-of-premium slippage small for ATM and very large for cheap OTM (₹1 = 5% of ₹20; 25% of ₹4). — [QuaTick](https://quatick.com/resources/articles/slippage-and-impact-cost-india)
- Hypothetical: a ₹2 spread on entry and exit is ₹260 per round trip per 65-unit lot (illustration only). — [Nifty Paper Trade](https://niftypapertrade.in/learn/weekly-vs-monthly-options)

### Inferences
- **Calculations on the brief's numbers (mine):**

  | Item | Points per synthetic fill | % of ₹680 combined premium |
  |---|---|---|
  | Backtest assumption (0.10 + 0.5% × 680) | 3.5 | 0.51% |
  | Two-leg half-spread, monthly ATM, low-trust ranges | 0.5–1.2 | 0.07–0.18% |
  | UAT ordinary fill | 2.7 | 0.40% |
  | UAT cancel-and-reprice fill | 8.4 | 1.24% |
  | UAT gap-at-open fill | 15.6 | 2.29% |

- If the 9 UAT fills were 7 ordinary + 1 reprice + 1 gap (the brief does not give the mix; illustration only): mean = (7×2.7 + 8.4 + 15.6)/9 ≈ **4.8 points**, median 2.7. The 3.5-point assumption would then be about 27% below the observed mean, but above the median.
- **Conclusion on "0.5% per leg":**
  - Conservative relative to spread-only costs.
  - Close to, and slightly above, ordinary stop fills.
  - Not conservative once reprice and gap events are included.
  - A more defensible model is a **mixture**: ordinary fills at about 0.4–0.5% of premium (≈3 points). A separate reprice penalty (≈8 points at a 3 s timer) applied at an empirically measured frequency. Gap-through fills priced at the actual open (Section 5), not as a % of premium.
- The %-of-premium form has two useful properties. It scales with implied volatility, since higher IV means a higher ATM premium, which is roughly when slippage is worse. It is also larger early in the monthly cycle, when the contract is in SEBI's thin ">7 DTE" bucket. But it under-reacts to intraday volatility bursts (premium moves less than slippage does) and to the 09:15 window (QuaTick's 2–4× multipliers).
- One day and 9 fills is far too small a sample to fit a tail. QuaTick's advice (compare the realised 90th percentile to the assumption) needs dozens to hundreds of fills.

### Gaps
- No Indian platform (AlgoTest, Tradetron, Sensibull, Opstra, QuantInsti) publishes *measured* slippage distributions for NIFTY monthly ATM options. All figures found are rules of thumb.
- Could not access the SSRN papers' full texts to see whether their 0.5% was calibrated.

## 5. Opening-gap risk: typical NIFTY gap sizes and how backtests treat a stop the open gaps through

### Takeaway
NIFTY opens away from the prior close on almost every session. One low-trust blog reports an **average gap of about 65 points** over 2024–2026. Gaps of **≥1% (≈260 points at a ~26,000 index level) occur on roughly 6% of sessions**: 161 of 2,532 sessions, 2016–Mar 2026, about 15–16 per year. The median ≥1% gap-down is −1.57%. The standard backtest convention (e.g., Backtrader) fills a stop that the open gaps through **at the open price, not the stop price**. That is the correct treatment, and the "% of premium" add-on should come on top of it. The 15.6-point UAT gap fill is small relative to typical gap sizes.

### Cited Findings
- **≥1% gap-downs (Intraday Lab, 25 Mar 2026; NIFTY daily OHLC Jan 2016–Mar 2026; 2,532 sessions; medium/low trust, code shown):** 76 events (~3% of sessions). Size buckets: −1% to −1.5%: 34; −1.5% to −2%: 16; −2% to −3%: 14; below −3%: 12. **Median −1.57%**. — [Intraday Lab, Nifty Gap Down History](https://intradaylab.com/blog/nifty-gap-down-history-analysis)
- **≥1% gap-ups (same author and dataset):** 85 events in 2,532 sessions; 55.3% closed below the gap-up open; 29.4% filled the same session (search snippet). — [Intraday Lab, Nifty Gap Up History](https://intradaylab.com/blog/nifty-gap-up-history-analysis)
- **Smaller gaps (low trust; blog figures, attribution among these blogs unverified):**
  - FY24 (Apr 2023–Mar 2024): gaps >50 points on **67 sessions**, >100 points on **23 sessions**.
  - 500 sessions, 2024–2026: **average gap 65 points**, only 8% of sessions open within 10 points of the prior close, 54% gap-up / 46% gap-down.
  - Convention: <0.2% ≈ flat; ≥50 points tradable; >150 points (≈0.67%) large.
  - — [nifty50pulse](https://nifty50pulse.in/blog/nifty-50-gap-up-gap-down-trading-strategy/); [MarketNetra](https://marketnetra.in/blog/gap-up-gap-down-trading-nifty-ai); [NiftyTradingPro](https://niftytradingpro.com/artigos/nifty-gap-trading-strategy)
- **Backtest convention (high trust for what the engine does):** Backtrader: for a buy Stop, "if the open price of the bar is above the stop price the order is executed immediately with the open price" (sell stops mirror this). Market orders fill at the next bar's open. — [Backtrader docs, Order Creation/Execution](https://www.backtrader.com/docu/order-creation-execution/order-creation-execution/)
- QuaTick's 09:15–09:20 window carries a 4× mid-session slippage multiplier (illustrative), on top of the gap itself. — [QuaTick](https://quatick.com/resources/articles/slippage-and-impact-cost-india)

### Inferences
- On ~6% of sessions the gap alone (≥~260 points) dwarfs any per-fill slippage assumption. A backtest that fills gapped stops at the stop price will overstate a stop strategy's performance materially. This is consistent with the user's prior finding that synthetic-close OHLC inflates stop strategies. The correct treatment: if the open is beyond the stop, fill at **open + opening-window slippage**, using a 2–4× multiplier on the normal spread/drift cost.
- For a synthetic built from monthly options, the opening option quotes are thin and wide (first minutes after the 09:00–09:08 pre-open; options do not have a pre-open price-discovery auction in the same way the cash market does; not verified here). An extra point or two beyond the futures-implied open is plausible.
- With 30-minute bars, the opening bar is 09:15–09:45. A stop crossed *inside* that bar, but not at the open, will typically also see elevated slippage.

### Gaps
- No authoritative (NSE or academic) distribution of NIFTY opening gaps in points for 2024–2026 was found; the figures are from blogs.
- No sourced data on NIFTY option quote quality in the first 1–5 minutes after 09:15.
- Not researched: GIFT NIFTY as an overnight gap predictor.

## 6. Effect of SEBI's 2024–2025 F&O measures (lot sizes, fewer weekly expiries) on NIFTY monthly liquidity and spreads

### Takeaway
SEBI's November 2024 package cut participation sharply (index-options traders −26.8% Q2→Q4 FY25) and initially cut premium turnover (−17%). Turnover then recovered to new highs by March 2026, and remains ~97% concentrated in ≤7-DTE contracts. NIFTY kept its weekly on NSE (now Tuesday expiry), so near-term liquidity simply re-concentrated there. **No study measuring the effect on NIFTY monthly spreads was found.** Claims of "wider" or "tighter" spreads are unsupported. Lot size went from 75 to 65 from the Dec 2025/Jan 2026 contracts. For a 1–4 lot trader this changes notional granularity, not spread cost.

### Cited Findings
- **The measures:**
  - From **20 Nov 2024**: weekly expiry limited to **one index per exchange**; minimum derivatives contract value raised to **₹15–20 lakh**; Extreme Loss Margin on short options +2 percentage points on expiry day.
  - Further measures: calendar-spread benefit withdrawn on expiry day.
  - — [SEBI, Aug 2026, Section 2 & intro](https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1787233506209.pdf)
- **Participation:** unique EDS traders −25.4% from Q2 FY25 to Q4 FY25; options −25.8%; **index options −26.8%**; futures −16.7%. SEBI says this is "an association in timing rather than evidence of causation". Active individual traders fell from 106.2 lakh (FY25) to 87.5 lakh (FY26), −18%. — [SEBI, Aug 2026](https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1787233506209.pdf)
- **Index-options premium ADT (SEBI, Aug 2026):**

  | Period | Premium ADT | Change vs previous phase |
  |---|---|---|
  | Apr–Nov 2024 | ₹65,935 cr | — |
  | Dec 2024–Mar 2025 | ₹54,771 cr | −17.4% |
  | Apr–Sep 2025 | ₹59,237 cr | +8% |
  | Oct 2025–Mar 2026 | ₹81,696 cr | +38% |

  Monthly low: ₹49,870 cr in Jul 2025 (−21% vs Nov 2024). By **Mar 2026: ₹1,18,474 cr** (+87% vs Nov 2024). Index futures turnover fell **−16% in FY26**. — [SEBI, Aug 2026](https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1787233506209.pdf)
- **Weekly share:** fell from ~98% (Oct 2024) to ~82% (Dec 2024), then recovered to ~97%. The 0DTE share fell from 70% (FY25) to 59% (FY26). — [SEBI, Aug 2026](https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1787233506209.pdf)
- **Notional vs premium (opinion column, ~Mar 2025):** options notional daily value fell 35%, from $5tn (Nov 2024) to $3.2tn, but only about 15% on a premium basis, as volume spread away from 0DTE. — [Business Standard column](https://www.business-standard.com/amp/opinion/columns/sebi-proposals-seek-orderly-conduct-in-f-o-market-amid-volatility-125032401438_1.html)
- **Ex-ante forecast:** volumes could fall up to 40% (Oct 2024; a prediction, not an outcome). — [Business Standard, 2 Oct 2024](https://www.business-standard.com/amp/markets/stock-market-news/sebi-s-six-step-measures-seen-making-a-dent-in-f-o-volumes-by-up-to-40-124100200764_1.html)
- **Spread claims, conflicting and unmeasured:** "thinner order books, wider bid-ask spreads" — [Poniak Times](https://www.poniaktimes.com/indian-options-trading-regulatory-scenario/); "bid-ask spreads on monthly contracts tightened as liquidity consolidates" (BANKNIFTY, no data) — [MarketNetra](https://marketnetra.in/blog/sebi-new-fo-rules-explained-impact-trading)
- **Lot size 75 → 65:**
  - Based on Sep 2025 average closes under SEBI's periodic-review circular of 30 Dec 2024.
  - Last monthly at 75: 30 Dec 2025. First monthly at 65: **27 Jan 2026**. First weekly at 65: 6 Jan 2026.
  - BANKNIFTY 35 → 30.
  - — [Angel One](https://www.angelone.in/news/market-updates/nse-revises-lot-sizes-for-index-derivatives-from-december-2025-nifty-lot-size-to-reduce-to-65); [Zerodha bulletin, 4 Oct 2025](https://zerodha.com/marketintel/bulletin/429705/revision-in-lot-size-of-index-derivative-contracts-from-december-30-2025); [Business Standard, Oct 2025](https://www.business-standard.com/markets/capital-market-news/nse-announces-reduction-in-derivative-lot-size-for-four-key-indices-125100701081_1.html)
- NIFTY weekly expiry day is now Tuesday; the monthly expires on the last Tuesday. — [Nifty Paper Trade](https://niftypapertrade.in/learn/weekly-vs-monthly-options)
- **Tick size:** NIFTY futures tick ₹0.10 from 15 Apr 2025; options unchanged at ₹0.05. — [Marketcalls](https://www.marketcalls.in/exchange-news/nse-tick-size-revision-in-2025.html)
- **Liquidity-provider concentration (FY26):** top 10 prop firms = 85% of prop index-options turnover. — [SEBI, Aug 2026](https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1787233506209.pdf)

### Inferences
- The measures did not shift activity toward monthlies. Short-tenor concentration stayed at ~97%. NIFTY monthly ATM liquidity is probably little changed in relative terms: thin for >7 DTE and liquid in the expiry week. Index-options turnover reached record highs by March 2026, which argues against a broad spread widening, but this is not proven.
- Falling index-futures turnover (−16% FY26) could modestly reduce the futures' advantage. Futures remain the cheaper instrument to cross on spread (Section 1 inference).
- The smaller lot (65) slightly improves fill granularity for 1–4 lot orders and has no meaningful spread effect at this size.

### Gaps
- No pre/post study of NIFTY option bid-ask spreads or depth around 20 Nov 2024, Apr 2025 (tick change), Sep 2025 (Tuesday expiry) or Dec 2025 (lot 65) was found. Settling this would need NSE tick data.
- No data split of NIFTY monthly-only (non-weekly-coincident) contract turnover before and after the measures.
