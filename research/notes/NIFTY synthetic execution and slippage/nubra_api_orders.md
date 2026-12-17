# Nubra order-entry API (Trading API V3 / "sentinel" intent orders) for two-leg NIFTY option orders

Source notes. Researched 9 Dec 2026. Primary sources: the Nubra API docs at nubra.io/products/api/docs (REST API V3 and Python SDK V3 sections, FAQs, Error Handling). The pages carry no version number or revision date, only a "Copyright © 2025" footer, and the sample timestamps are from 2026. The second primary source is the locally installed SDK `nubra_sdk` 0.5.5, read-only, at `.venv/lib/python3.13/site-packages/nubra_python_sdk/`. PyPI lists 0.5.5 as released 2 Nov 2026 and as the latest version ([PyPI](https://pypi.org/project/nubra-sdk/)). SDK release notes say V3 became the default trading flow in 0.5.0, which PyPI dates to 10 Jul 2026 ([SDK release notes](https://nubra.io/products/api/docs/python-sdk-v3/release-notes.html)). Local SDK files are cited as `file://` links. Community sources are marked lower trust.

Some Nubra FAQ pages still describe the older V2 API: `multi_order()`, `cancel_flexi_order()`, and `ORDER_STATUS_*` names. Where they conflict with the V3 reference pages, these notes flag it.

## 1. Order types, validities, price types and parameters

### Takeaway
V3 has one create endpoint, `POST sentinel/orders/create`, for single orders, batches of independent orders and multi-leg strategy orders. Price types are LIMIT and MARKET only. Validities are DAY, IOC, GTE (good-till-expiry) and AMO. Stop-loss, target, trailing stop, LTP-triggered entry and timed entry or exit are Nubra-side conditions attached to an order through `entryConfig` and `exitConfig`; they are not exchange SL order types. Iceberg slicing is also offered. Neither the V3 docs nor the SDK has a "market protection" parameter.

### Cited Findings
- Create endpoint: `POST sentinel/orders/create`. PROD base `https://api.nubra.io`, UAT base `https://uatapi.nubra.io`. Required headers: `Authorization: Bearer <session_token>` and `x-device-id`. Success returns HTTP 201 with `"message": "order creation request pushed successfully"` and an `orders[]` array, each item carrying an `intentOrderId`. — [Place Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/place-order.html)
- Single-order fields:
  - `refId` (instrument id), `qty`, and `side` (`BUY`/`SELL`).
  - `deliveryType`: `IDAY` or `CNC`.
  - `priceType`: `LIMIT` or `MARKET`.
  - `validityType`: `DAY`, `IOC` or `GTE`.
  - `isMultiLeg`: must be false.
  - `executionMode`: `ENTRY`, `ENTRY_AND_EXIT` or `EXIT`.
  - `entryPrice`: required for LIMIT, omitted for MARKET.
  - `goodTillDate`: required for GTE.
  - Optional `entryConfig`, `exitConfig`, `icebergInfo` and `stratTags`. `stratTags` takes exactly one hyphen-separated tag, with no underscores, spaces, colons, plus signs or timestamps.

  — [Place Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/place-order.html)
- The docs state that "MARKET orders should use validityType IOC and should not send entryPrice". A future-dated GTE must use `CNC`; an intraday GTE was rejected with "Intraday orders cannot have an expiry beyond today." — [Place Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/place-order.html)
- Prices are integers in paise and must be snapped to the contract `tick_size`. The breaking change to integer paise came in SDK 0.3.1. — [Place Strategy Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/place-flexi-order.html); [SDK release notes](https://nubra.io/products/api/docs/python-sdk-v3/release-notes.html)
- Conditional and managed parameters:
  - Entry: `entryConfig.triggers.ltp.{above,below,atOrAbove,atOrBelow}.value` and `entryConfig.entryTime`.
  - Stop-loss: `exitConfig.stoplossParams.{stoplossTriggerPrice,stoplossLimitPrice}.value` and `stoplossTrailJump` (trailing).
  - Target: `exitConfig.targetParams.{targetProfitTriggerPrice,targetProfitLimitPrice}.value`.
  - Timed exit: `exitConfig.exitTime`.
  - Iceberg: `icebergInfo.maxQtyPerLeg` or `icebergInfo.numberOfLegs`, not both.

  — [Place Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/place-order.html); [SDK trading/validation.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/trading/validation.py)
- Order families in the SDK enums: `INTENT_ORDER_TYPE_REGULAR`, `_FLEXI`, `_ICEBERG` and `_TRIGGER`. Validity enum: `DAY`, `IOC`, `GTE` ("stays live across sessions until expiry or fill") and `AMO`. The proto also defines `VALIDITY_TYPE_GTD`. Price types: `LIMIT` and `MARKET`. Delivery types: `IDAY` and `CNC`. — [SDK trading/trading_enum.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/trading/trading_enum.py); [SDK ticker/validation.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/ticker/validation.py)
- The SDK defines enums that no 0.5.5 request model uses: `IntentBasketStrategy` (`CUSTOM`, `TWAP`, `SCALING`), `IntentOrderSource` (including `FLEXI_ALGO`), and the `FlexiStrategyConfig`, `ClientOrderInfo` (`ctclFlag`, `isAlgoAllowed`, `isNonAlgoAllowed`, `algoId`) and `FrontendEchoFields` models. Commented-out `EXECUTION_TYPE_VWAP` and `EXECUTION_TYPE_TWAP` also appear. — [SDK trading/trading_enum.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/trading/trading_enum.py); [SDK trading/validation.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/trading/validation.py)
- The (V2-era) Orders FAQ lists Regular, Stoploss (SL/SL-M), Iceberg, Flexi Basket and Multi Order types, "MARKET or LIMIT, with DAY or IOC validity". In the V3 SDK, SL/SL-M exist only as Nubra-side `exitConfig` triggers, not as price types. — [Orders FAQ](https://nubra.io/products/api/docs/faq/orders/index.html); [SDK trading/trading_enum.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/trading/trading_enum.py)
- Exchange and RMS rejections documented by Nubra include "Aggressor limit" ("Limit price is too aggressive for market rules"; recalculate against current bid/ask) and "Price band hit". Nubra says these are usually final for that payload, and an order should not be resent unless the payload changes. — [Orders, RMS & Exchange errors](https://nubra.io/products/api/docs/error-handling/orders-rms-exchange.html)
- Market protection is not covered by the V3 place-order page, the Orders FAQ, the error pages or the SDK models. — [Place Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/place-order.html); [Orders FAQ](https://nubra.io/products/api/docs/faq/orders/index.html). Other Indian brokers expose it as a parameter (Upstox MPP, Kite `market_protection`), lower-trust context — [Upstox MPP](https://upstox.com/developer/api-documentation/announcements/market-protection)

### Inferences
- An IOC LIMIT single order at a marketable price is an alternative to "DAY limit, cancel after 3 s, resend" for one leg. The exchange (or Nubra's matcher in UAT) cancels the unfilled remainder at once, which removes the cancel round-trip and the "cancel refused, wait it out" state. Nothing documented says whether a strategy order with `validityType: IOC` makes each leg IOC.
- Nubra documents an "Aggressor limit" rejection, so widening the limit by doubling the room each retry could eventually be rejected as too aggressive rather than filled. The threshold is not published.
- MARKET orders are allowed (IOC only), but no protection band is documented. Their worst-case fill price on illiquid strikes is unbounded as far as the docs say.

### Gaps
- No documented threshold for the "Aggressor limit" or for a Nubra-side LTP-deviation check.
- The V3 docs do not say whether a market-protection percentage is applied server-side to MARKET orders.
- The units of `stoplossTrailJump` are not stated.
- Validity `AMO` appears in the SDK enum and in the strategy-order table, but not on the single-order field table.

## 2. Multi-leg / spread orders and baskets: atomic or not, and how fills and cancels are reported

### Takeaway
Nubra offers two shapes. A strategy order (`isMultiLeg: true`, "flexi") is one Nubra-side order object with one `intentOrderId` and per-leg fill state. Nubra does not document it as atomic, and a user report says it is not, because NSE has no native spread book for these. A multi or basket order is explicitly "only a batch of independent orders," each with its own id. Neither is "both legs or none."

### Cited Findings
- Strategy order: send `isMultiLeg: true` and a non-empty `legs[]` of `{refId, unitQty}`. `unitQty` is a signed lot multiplier: positive for buy legs, negative for sell legs. The top-level `refId` must be absent. `qty` is the "common executable base quantity" (the example uses 65 for one unit of a 65-lot NIFTY contract). Scaling is done through `qty`; the docs say not to send a top-level `multiplier`. — [Place Strategy Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/place-flexi-order.html)
- For strategy orders, the top-level `side` is `BUY` only, and "Current Trading API V3 strategy order placement expects CNC for this strategy shape". `entryPrice` is the "Strategy entry price or net price". The page gives no sign convention for the net price, no maximum leg count, and no same-expiry rule. — [Place Strategy Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/place-flexi-order.html); [Place Strategy Order (Python SDK V3)](https://nubra.io/products/api/docs/python-sdk-v3/trading/orders/place-flexi-order.html)
- The SDK validator enforces these rules: a multi-leg order must have no `refId` and non-empty `legs`. It raises "can not sell multi-leg orders" if `side == SELL`, and requires `side` for single-leg orders. — [SDK trading/validation.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/trading/validation.py)
- "The strategy is treated as one order object, with one strategy-level `intentOrderId`". Entry and exit controls are top-level and apply "to the strategy order, not to individual legs". The page does not say whether legs go out simultaneously or sequentially, or what happens if one leg fills and the other does not. — [Place Strategy Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/place-flexi-order.html)
- The V2-era Orders FAQ says flexi baskets "are executed and monitored as one unit" with one-cancels-other logic for target and stop ("if target is hit, stop loss is cancelled automatically"). — [Orders FAQ](https://nubra.io/products/api/docs/faq/orders/index.html)
- Fill reporting for strategy orders: the response and updates carry top-level `filledQty`, `filledPrice`, `status` and `rejectionMsg`. They also carry per-leg `legs[]` entries with `orderQty`, `filledQty`, `filledPrice` and `refData`, plus `positionId` and `timestamps`. — [Place Strategy Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/place-flexi-order.html). Order-update events carry `tradeFill {refId, tradeQty, tradePrice}`, so each fill names the leg it hit. "A strategy order keeps one `intentOrderId` across its legs." — [Realtime Order Updates (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/realtime-order-updates.html)
- The SDK response model has `exchangeOrderIds: Dict[int, List[int]]` (instrument refId to a list of exchange order ids) and `intentOrderType`. — [SDK trading/validation.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/trading/validation.py)
- Cancelling a strategy uses the strategy-level `intentOrderId` only: "`legs[]` are details under the strategy and do not have cancel IDs". "Cancellation is a request, not a guarantee that execution state can always be reversed." — [Cancel Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/cancel-order.html)
- Multi or basket order: the same `POST sentinel/orders/create` endpoint takes several `orders[]` items, each a full single-order payload with `isMultiLeg: false`. It is "only a batch of independent orders". Each item gets its own `intentOrderId` and status. No maximum batch size and no all-or-none behaviour are documented. — [Place Multi Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/place-basket-order.html)
- Lower trust: one unnamed trader, quoted in an aggregator article dated 5 Aug 2026, says Nubra strategy fills are "not truly atomic because the exchange does not allow it". The same trader reports iron-condor slippage falling from 5–8 points to about 2–3 points after switching to Nubra's strategy orders. — [multibagg.ai](https://www.multibagg.ai/market-pulse/articles/optionx-nubra-multileg-execution-cmsgf3qvz045y0zl38kyepmdp)

### Inferences
- The SELL-side restriction and the missing net-price sign convention match the trader's own observations. A strategy cannot be "sold", so a short synthetic is expressed through the leg signs. Nubra refused a lone leg's negative net price, so one-leg remainders had to go as plain orders. The docs neither confirm nor explain the negative-price refusal.
- `exchangeOrderIds` maps each refId to a *list* of exchange ids, which suggests one intent can produce several exchange orders per leg (re-sends, slices or re-pricing). This is consistent with Nubra working legs itself under one intent. That is an inference from the data model, not a documented behaviour.
- For the synthetic future (+1 CE, −1 PE, same strike), the strategy order gives one id to watch and one net price to manage. Leg risk stays: one leg can fill without the other, and the client must handle the remainder, as it does today.

### Gaps
- No Nubra documentation on how strategy legs are worked: simultaneous or sequential, which leg first, how the net limit is split across legs, or what happens to an unfilled leg at cancel or at end of day.
- No documented maximum number of legs or items per basket.
- Nothing on whether the net `entryPrice` may be negative (net credit). The trader observed a refusal only for a lone leg.

## 3. Modify-order support

### Takeaway
A working order, including a strategy order's net price and base quantity, can be modified in place through `POST sentinel/orders/modify`, addressed by the same `intentOrderId`. The endpoint returns only an acknowledgement. Nubra refuses a modify while "execution [is] in progress", and documents no limit on the number of modifications.

### Cited Findings
- `POST sentinel/orders/modify` with `orders: [{orderId, ...changed fields}]`. Modifiable fields: `qty`, `entryPrice`, `priceType`, `deliveryType`, `validityType`, `goodTillDate`, `executionMode`, `entryConfig`, `exitConfig`, `icebergInfo` and `echoFields`. "Send only the fields you want to change". The single-order page's table marks `priceType`, `deliveryType`, `validityType` and `executionMode` as required. — [Modify Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/modify-order.html). In the SDK model all fields except `orderId` are optional. — [SDK trading/validation.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/trading/validation.py)
- Strategy orders: "For strategy orders, `entryPrice` is the net strategy price", and `qty` is the updated common base quantity. Use the strategy-level `intentOrderId`. Do not send `legs`, `isMultiLeg` or `basketParams`. Strategy and single-order ids can be modified in one grouped request. — [Modify Multi Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/modify-multi-order.html). This conflicts with the single-order modify page, which says the array "should contain exactly one modify item". — [Modify Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/modify-order.html)
- The V2-era FAQ says "Flexi baskets cannot be modified after placement, only cancelled". This conflicts with SDK 0.3.6 ("Flexi basket modification support") and with the V3 modify-multi-order page. — [Orders FAQ](https://nubra.io/products/api/docs/faq/orders/index.html); [SDK release notes](https://nubra.io/products/api/docs/python-sdk-v3/release-notes.html); [Modify Multi Order](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/modify-multi-order.html)
- The response is an acknowledgement only: `"order modify request pushed successfully"`. "A 200 means the system accepted the request", not that the exchange state changed. To confirm, re-read `GET sentinel/orders` for that `intentOrderId` and check `orderPrice`, `status` and `timestamps.lastModifiedAt`. A modify "may be ignored or rejected" if the order is executed, cancelled, or still being processed by the exchange. — [Modify Order (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/modify-order.html)
- Documented modify errors:
  - "Order execution in progress. Try modifying later." (exchange still processing; wait for the state to settle)
  - "Only active orders can be modified."
  - "Order couldn't be modified. Please try again."
  - "Price type cannot be modified for this order. Try placing a new order."
  - "Order type cannot be modified for this order."
  - "Order is already live. Entry time cannot be modified."
  - "Could not modify the order. Try again." (no order-processing service available)
  - "Trail Jump is not allowed to be modified."

  — [Modify Order errors](https://nubra.io/products/api/docs/error-handling/modify-order.html)
- Identifier: "modify and cancel flows still use the strategy-level `intentOrderId`". The overview implies, without stating outright, that the id is unchanged by a modify. — [Orders overview (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/orders.html)
- Order-update events carry a request type `NEW`, `MOD` or `CANCEL`, so a modify is reported on the same intent id. — [Realtime Order Updates](https://nubra.io/products/api/docs/rest-api-v3/trading/realtime-order-updates.html)

### Inferences
- In-place modify is a direct replacement for "cancel after 3 s, resend with doubled room". It keeps one Nubra `intentOrderId` and avoids the window in which the old order is cancelled but the new one is not yet live. It may also keep queue position if the exchange keeps priority on modify, though price modifies normally lose time priority. It does not avoid "Order execution in progress" refusals, which look like the modify-side twin of the cancel refusal the trader saw.
- Changing a strategy's net `entryPrice` re-prices both legs at once from the client's side. How Nubra moves each leg's exchange limit is not documented.

### Gaps
- No documented limit on modification count per order, or on modify rate. Exchanges often have their own modification caps, but none is stated here.
- The docs do not state explicitly whether the exchange order id (in `exchangeOrderIds`) changes on modify.
- Nothing on modifying a strategy order after one leg has partly filled.

## 4. Rate limits and SEBI algo-framework requirements

### Takeaway
Nubra's published figures conflict. The rate-limits page gives 100 trading operations per second per IP on UAT only, as a "validation baseline". The FAQ gives about 10 order operations per second per IP as a practical guideline, with "no SEBI-defined hard rate limit at the moment". On PROD, Nubra requires whitelisted static IPs (primary and optional secondary), and the SDK checks this at login. Algos above 10 orders per second per exchange per segment need exchange registration and an Algo-ID. Orders carry an optional `algoId` field.

### Cited Findings
- "Trading APIs (UAT only): 100 operations/sec, enforced per IP address", to be treated as a "validation baseline rather than a production throughput promise". Historical data: 60 requests per minute. Market-data WebSocket limits are weight-based. No PROD trading limit and no HTTP code are stated. — [API Rate Limits (REST V3)](https://nubra.io/products/api/docs/rest-api-v3/RateLimits.html)
- Rate-limits FAQ:
  - "No SEBI-defined hard rate limit at the moment" for trading REST.
  - About 10 operations per second per IP as a guideline.
  - Exceeding a limit returns a structured rate-limit error, with no automatic cooldown.
  - Higher limits can be requested from support.

  — [Rate Limits FAQ](https://nubra.io/products/api/docs/faq/rate_limits/index.html)
- Algo FAQ:
  - Registration is required above "more than 10 orders per second per exchange per segment". It is exempt below that, for manual or semi-automated tools, and for UAT paper trading.
  - The exchange issues an Algo ID mapped to the trading account.
  - Static IPs are set in Account Settings → API Credentials → Update Static IP (Primary plus optional Secondary): "All algo orders from non-whitelisted IPs will be rejected".
  - Nubra "blocks or flags order flows with a missing Algo ID or excess OPS".
  - Nubra recommends keeping order and timestamp logs for 5 years.

  — [Algo Registration FAQ](https://nubra.io/products/api/docs/faq/algo/index.html)
- Static IP validation: `GET /ipaddress/validate` returns `current_ip_address`, `primary_ip_address`, `secondary_ip_address` and `is_matched`. — [Static IP Validation](https://nubra.io/products/api/docs/rest-api-v3/static-ip-validation.html). The SDK calls it only when `env == PROD`. On mismatch it prints "Trading access is restricted due to mismatch in current and registered static IPs." — [SDK start_sdk.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/start_sdk.py)
- Order payloads accept an optional `algoId` and exactly one `stratTags` tag. The SDK's `orders()` can filter by `stratTags`. — [Place Strategy Order](https://nubra.io/products/api/docs/rest-api-v3/trading/orders/place-flexi-order.html); [SDK trading/trading_data.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/trading/trading_data.py)
- SDK HTTP behaviour: it retries once after re-authenticating on 401 or 440, raises `BadRequestError` on 4xx and `ServerError` on 5xx, and has no automatic retry or backoff for order calls. — [SDK interceptor/htttpclient.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/interceptor/htttpclient.py)
- Nubra's retry guidance:
  - Do not retry placement after a timeout that may have reached the OMS.
  - Do not retry a modify or cancel whose final state is unknown.
  - Reconcile via order updates and the orderbook first, matching on order id, basket id, strategy tag, symbol, side, qty and timestamp.
  - Backoff of 1 s, then about 2 s plus jitter, then about 5 s plus jitter.

  — [Retry & Reconciliation](https://nubra.io/products/api/docs/error-handling/retry-reconciliation.html)
- Regulatory context (secondary sources):
  - SEBI's retail-algo framework applied to brokers from 1 Apr 2026.
  - An NSE circular of 20 Nov 2026 bars static-IP API access for retail clients who are not "tech-savvy retail investors" running their own algos. Penalties start at ₹5,000 per client. — [Angel One news](https://www.angelone.in/news/market-updates/nse-limits-static-ip-access-in-retail-algo-trading-sets-penalties-for-brokers)
  - NSE's framework lets individuals run self-built algos at or below 10 orders per second per exchange per segment without registration, using a generic algo id. Above that, a unique registered id is needed. — [Zerodha Z-Connect, May 2025](https://zerodha.com/z-connect/general/a-comprehensive-overview-of-nses-circular-on-the-new-retail-algo-trading-framework)

### Inferences
- At 2–4 order operations per synthetic entry (place, plus a modify or cancel every 3 s), the trader is far below both the 10/s guideline and the registration threshold. Rate limits do not constrain a faster reprice loop, such as modifying every 1 s, at this scale.
- Live (PROD) trading needs the outbound IP to match a registered static IP, and the Nov 2026 NSE circular means the account must qualify as self-developed algo use.

### Gaps
- No published PROD per-second or per-day order limit.
- No HTTP status code for rate-limit rejections (429 is not mentioned).
- No limit on cancels or modifies per order.
- Nubra does not document whether `algoId` must be sent by sub-10-OPS users or is filled in by Nubra.

## 5. Order-update streaming (WebSocket)

### Takeaway
Order updates arrive on a separate OMS WebSocket as nested protobuf `Any` messages (`NubraToClientIntentUpdate`). Each message carries a response type, a request type, the full intent order with per-leg fills, and Nubra timestamps. There is no documented replay. After a reconnect, the client must poll REST to fill gaps. The SDK reconnects with backoff from 1 s capped at 10 s, for up to 30 attempts, and pings every 20 s.

### Cited Findings
- URL: `GET /userinfo` returns `env_info.order_service_ws_url`, for example `wss://api.nubra.io/oms-socket-latest/ws`. The client connects with `?token=<session_token>` and then sends the text `subscribe <session_token> direct_intent notification`. The older `user_ws_url` route is to be deprecated. — [Realtime Order Updates](https://nubra.io/products/api/docs/rest-api-v3/trading/realtime-order-updates.html); [Latest Updates](https://nubra.io/products/api/docs/rest-api-v3/latest-updates.html). The SDK docstring says "Order and trade updates start streaming as soon as the socket connects - no subscription call is needed". This conflicts with the docs. — [SDK ticker/orderupdate.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/ticker/orderupdate.py)
- Response types: `ACCEPT`, `REJECT`, `FILLED`, `EXECUTED`, `ENTRY_TRIGGERED`, `EXIT_SL_TRIGGERED`, `EXIT_TP_TRIGGERED`, `TRAIL_UPDATED`, `UNSOLICITED_CANCEL` (a cancel not requested by the client). Request types: `NEW`, `MOD`, `CANCEL`. The proto field is misspelt `intent_order_requst_type`. Order statuses: `OPEN`, `EXECUTED`, `REJECTED`, `GTE`, `CANCELLED`, `EXPIRED`. The docs do not distinguish FILLED from EXECUTED. — [Realtime Order Updates](https://nubra.io/products/api/docs/rest-api-v3/trading/realtime-order-updates.html); [SDK ticker/validation.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/ticker/validation.py)
- Fields include `orderQty`, `filledQty`, `filledPrice`, `orderPrice`, `entryPrice`, `ltp` (integer paise), `tradeFill {refId, tradeQty, tradePrice}` on fill events, and `legs[]` with a signed `unitQty` and per-leg fills. Timestamps: `intentCreatedAt`, `sentToColoAt`, `filledAt`, `cancelledAt`, `lastModifiedAt`, plus `lastUpdatedAt` in the proto. — [Realtime Order Updates](https://nubra.io/products/api/docs/rest-api-v3/trading/realtime-order-updates.html); [SDK trading/validation.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/trading/validation.py)
- SDK behaviour:
  - FILLED and EXECUTED go to `on_trade_update`, everything else to `on_order_update`.
  - Reconnect uses exponential backoff from 1 s, capped at 10 s, for at most 30 attempts.
  - A WebSocket ping every 20 s.
  - On a text "Invalid Token" it refreshes the token and reconnects.
  - Strategy-tag portfolio subscriptions are re-sent on every reconnect.
  - No missed-update replay.

  — [SDK ticker/orderupdate.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/ticker/orderupdate.py)
- Nubra guidance: "Poll REST orderbook to fill state gap" and "Poll REST state after reconnect if order updates may have been missed". Reconnect with backoff and re-subscribe. A missed heartbeat means the stream is unhealthy. — [WebSocket / Realtime errors](https://nubra.io/products/api/docs/error-handling/websocket-realtime.html)
- Lower trust: one trader reports no WebSocket disconnections across about 40 sessions. — [multibagg.ai](https://www.multibagg.ai/market-pulse/articles/optionx-nubra-multileg-execution-cmsgf3qvz045y0zl38kyepmdp)

### Inferences
- The field name `sentToColoAt` suggests that Nubra's OMS forwards orders to a colocated gateway. `sentToColoAt − intentCreatedAt` is then Nubra's internal handling time, and `filledAt − sentToColoAt` is exchange (or simulator) time to fill. The field meanings are not defined in the docs.

### Gaps
- No documented ordering or delivery guarantees, duplicate handling, or end-to-end latency for order updates.
- No definition of FILLED vs EXECUTED (for example partial vs complete).
- No list of the causes of `UNSOLICITED_CANCEL`.

## 6. UAT environment: how it matches orders, and differences from PROD

### Takeaway
Nubra documents UAT as an internal simulation engine that does not send orders to the exchange. It is "designed to replicate NSE's price–time priority logic", but its liquidity, slippage and latency are not representative. Nubra recommends it for logic testing, not latency benchmarking. Nothing documented explains once-per-second matching or overnight clearing.

### Cited Findings
- "Orders here are not sent to the exchange but matched internally by Nubra's simulation engine". UAT vs LIVE:
  - Execution: simulated internal matching vs real-time exchange.
  - Funds: virtual vs real.
  - Latency: simulated vs actual exchange latency.
  - Risk checks: soft validation vs real exchange risk checks.
  - KYC: simplified vs fully verified.

  — [UAT & LIVE FAQ](https://nubra.io/products/api/docs/faq/uat_live/index.html)
- On realism, the FAQ says the engine is "designed to replicate NSE's price–time priority logic". Fills depend on simulated availability, and liquidity and slippage are not identical to live markets. UAT suits logical testing, not latency benchmarking. — [UAT & LIVE FAQ](https://nubra.io/products/api/docs/faq/uat_live/index.html)
- UAT "may display positions from both UAT and LIVE" because the portfolio service aggregates at account level. UAT order ids use a different sequence format, and Nubra is working on environment segregation. UAT and LIVE may have different MPINs; UAT credentials are generated under Account Settings. — [UAT & LIVE FAQ](https://nubra.io/products/api/docs/faq/uat_live/index.html)
- The Algo FAQ calls the UAT sandbox "fully aligned with the exchange testing environment". This is in tension with the "internal simulation engine" description above. — [Algo Registration FAQ](https://nubra.io/products/api/docs/faq/algo/index.html)
- UAT trading APIs are rate-limited at 100 ops/s per IP. — [API Rate Limits](https://nubra.io/products/api/docs/rest-api-v3/RateLimits.html)
- The SDK skips the static-IP check outside PROD (UAT base `https://uatapi.nubra.io`, OMS socket `wss://uatapi.nubra.io/oms-socket-latest/ws`). — [SDK start_sdk.py](file:///Users/ar7d3/Violette/Projects/alphastudio/.venv/lib/python3.13/site-packages/nubra_python_sdk/start_sdk.py)

### Inferences
- The trader's observation that every UAT `filledAt` lands at x.57 s fits a simulator that matches resting orders against a market-data snapshot once a second. Nubra does not document this. The implication is that UAT fill times, and how long a "3 s" order waits before filling, mostly reflect the simulator's cadence. They say little about PROD queue dynamics, so cancel-and-reprice timing tuned on UAT will not carry over.
- UAT risk checks are "soft". PROD-only rejections (aggressor limit, price band, margin) may first appear on PROD.

### Gaps
- No Nubra documentation of the UAT matching cadence, whether resting limits fill against live best bid/offer or LTP, partial-fill simulation, or whether UAT uses live or delayed market data.
- No documentation of overnight position clearing or reset in UAT. The trader's observation that positions are cleared overnight is unconfirmed by Nubra.
- UAT trading hours are not documented.

## 7. Published latency or execution-quality figures

### Takeaway
Nubra publishes no latency, fill-rate or slippage figures in its API docs, FAQs or home page. The only number found is one unverified user anecdote about iron-condor slippage.

### Cited Findings
- The UAT & LIVE FAQ says only that LIVE "reflects actual exchange latency" and UAT latency is simulated. No figures are given. — [UAT & LIVE FAQ](https://nubra.io/products/api/docs/faq/uat_live/index.html)
- The home page markets "Flexi Orders" ("Define entry, exit, and trigger conditions in advance") and a "multi-leg strategy builder". It makes no latency or colocation claims. — [nubra.io](https://nubra.io/)
- The General FAQ has no latency, routing or colocation Q&A. — [General FAQ](https://nubra.io/products/api/docs/faq/general/index.html)
- Lower trust: one trader reports iron-condor slippage falling from 5–8 points (manual legging) to about 2–3 points with Nubra strategy orders. — [multibagg.ai, 5 Aug 2026](https://www.multibagg.ai/market-pulse/articles/optionx-nubra-multileg-execution-cmsgf3qvz045y0zl38kyepmdp)

### Inferences
- The per-order timestamps (`intentCreatedAt`, `sentToColoAt`, `filledAt`) on PROD are the trader's best available latency measurement. Docs and community sources offer nothing comparable.

### Gaps
- No official latency, round-trip or fill-quality statistics.
- No statement on colocation beyond the `sentToColoAt` field name.
- No independent benchmarks found.
