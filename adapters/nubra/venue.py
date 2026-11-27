"""Nubra UAT venue: the engine's venue commands (protocol/live.md) as Trading
API V3 strategy orders, and Nubra's order updates back as wire messages.

Each `place` becomes one multi-leg LIMIT/DAY strategy order: legs carry
signed lot multipliers, and the engine's per-leg limits become one net price
(the sum of the signed leg limits). Contracts are resolved in UAT's own
instrument master by (expiry, strike, right); PROD ref_ids are never used.
Orders carry the strategy tag.

First contact (to confirm against UAT): a negative net price for a pair whose
put is dearer than its call, and leg filled_qty in units. Checked on UAT
(30 Nov, after hours): totalFundsRequired is in paise (about Rs 2.85 L for a
1-lot synthetic); UAT accounts hold no funds.
"""

import sys
import threading
from datetime import date

from nubra_python_sdk.portfolio.portfolio_data import NubraPortfolio
from nubra_python_sdk.ticker import orderupdate
from nubra_python_sdk.trading.trading_data import NubraTrader

from adapters.nubra.adapter import PAISE, bound, instrument_master, monthly_expiries, nifty_options, option_map

DONE = ("EXECUTED", "CANCELLED", "REJECTED", "EXPIRED")


def log(*args):
    print("venue:", *args, file=sys.stderr, flush=True)


def field(obj, *names):
    """The first of [names] set on [obj]: REST models are camelCase, websocket
    ones snake_case."""
    for name in names:
        value = getattr(obj, name, None)
        if value is not None:
            return value
    return None


def tag_of(strategy):
    """A strategy tag as Nubra accepts it: hyphenated text only."""
    return "rheo-" + "".join(c if c.isalnum() else "-" for c in strategy.lower())


def strategy_order(legs, refs, tick, tag, market=False):
    """One multi-leg strategy order for the engine's [legs] (all the same qty).
    The net price is snapped to the tick, in paise."""
    qty = legs[0]["qty"]
    if any(leg["qty"] != qty for leg in legs):
        raise ValueError(f"legs of unequal qty: {legs}")
    order_legs, net = [], 0.0
    for leg in legs:
        sign = 1 if leg["side"] == "buy" else -1
        ref = refs[(leg["expiry"], int(leg["strike"]), leg["right"])]
        order_legs.append({"refId": ref, "unitQty": sign})
        net += sign * leg["limit"]
    order = {
        "isMultiLeg": True,
        "qty": qty,
        "side": "BUY",
        "deliveryType": "CNC",
        "executionMode": "ENTRY",
        "legs": order_legs,
        "stratTags": [tag],
    }
    if market:
        order.update(priceType="MARKET", validityType="IOC")
    else:
        step = round(tick * PAISE)
        order.update(priceType="LIMIT", validityType="DAY", entryPrice=int(round(net * PAISE / step)) * step)
    return order


def order_update(engine_id, order, instruments):
    """The wire `order_update` for one Nubra order snapshot (REST or websocket)."""
    fills = []
    for leg in field(order, "legs") or []:
        instrument = instruments.get(field(leg, "refId", "ref_id"))
        filled = field(leg, "filledQty", "filled_qty") or 0
        if instrument is None or not filled:
            continue
        expiry, strike, right = instrument
        price = (field(leg, "filledPrice", "filled_price") or 0) / PAISE
        fills.append({"expiry": expiry, "strike": strike, "right": right, "filled": abs(filled), "avg_price": price})
    status = str(field(order, "status", "order_status") or "")
    return {"type": "order_update", "id": engine_id, "fills": fills, "closed": any(s in status for s in DONE)}


def positions_message(positions, instruments):
    """The account's net quantity per known leg, shorts negative."""
    legs = []
    for p in positions or []:
        instrument = instruments.get(field(p, "refId", "ref_id"))
        qty = field(p, "netQuantity", "net_quantity") or 0
        if instrument is not None and qty:
            expiry, strike, right = instrument
            legs.append({"expiry": expiry, "strike": strike, "right": right, "qty": qty})
    return {"type": "positions", "legs": legs}


class Venue:
    """Venue role on a logged-in UAT [client]; wire messages go to [out].
    UAT accounts hold no funds, so [check_funds] False passes a margin check
    whenever Nubra prices the margin; True also compares it with the funds."""

    def __init__(self, client, out, tag, check_funds=True, trader=None, portfolio=None):
        sdk = type(client)
        self.client = client
        self.trader = trader or bound(NubraTrader, sdk)(client)
        self.portfolio = portfolio or bound(NubraPortfolio, sdk)(client)
        self.out = out
        self.tag = tag
        self.check_funds = check_funds
        self.lock = threading.Lock()
        self.nubra_ids = {}  # engine order id -> Nubra intent order id
        self.engine_ids = {}  # Nubra intent order id -> engine order id
        self.early = {}  # updates that arrived before create_order returned
        self.closed = set()
        self.socket = None

    def load_contracts(self):
        options = nifty_options(instrument_master(self.client))
        expiries = monthly_expiries(options["expiry"], date.today())[:2]
        self.tick = float(options["tick_size"].iloc[0]) / PAISE
        self.refs = option_map(options, set(expiries))
        self.instruments = {ref: key for key, ref in self.refs.items()}

    def start(self):
        self.load_contracts()
        self.socket = orderupdate.OrderUpdate(
            client=self.client,
            on_order_update=self.on_update,
            on_trade_update=self.on_update,
            on_error=lambda e: log("order updates error:", e),
            on_close=lambda r: log("order updates closed:", r),
        )
        self.socket.connect()

    def close(self):
        if self.socket is not None:
            self.socket.close()

    def handle(self, command):
        kind = command.get("type")
        try:
            if kind == "place":
                self.place(command)
            elif kind == "cancel":
                self.cancel(command["id"])
            elif kind == "check_margin":
                self.check_margin(command)
            elif kind == "request_positions":
                self.request_positions()
        except Exception as e:  # one bad command must not stop the venue
            log(f"{kind} failed:", repr(e))
            if kind == "place":
                self.send({"type": "order_update", "id": command["id"], "fills": [], "closed": True})
            elif kind == "check_margin":
                self.out.put({"type": "margin", "id": command["id"], "ok": False})

    def send(self, message):
        if message["type"] == "order_update":
            if message["id"] in self.closed:
                return
            if message["closed"]:
                self.closed.add(message["id"])
        self.out.put(message)

    def place(self, command):
        payload = strategy_order(command["legs"], self.refs, self.tick, self.tag)
        log("place", command["id"], payload)
        response = self.trader.create_order(payload)
        orders = getattr(response, "orders", None)
        if not orders:
            raise RuntimeError(f"create_order returned {response!r}")
        order = orders[0]
        nubra_id = order.intentOrderId
        with self.lock:
            self.nubra_ids[command["id"]] = nubra_id
            self.engine_ids[nubra_id] = command["id"]
            early = self.early.pop(nubra_id, None)
        self.send(order_update(command["id"], early or order, self.instruments))

    def cancel(self, engine_id):
        with self.lock:
            nubra_id = self.nubra_ids.get(engine_id)
        if nubra_id is None or engine_id in self.closed:
            return
        log("cancel", engine_id, nubra_id)
        self.trader.cancel_orders_sentinel([{"orderId": nubra_id}])

    def on_update(self, msg):
        order = getattr(msg, "intent_order_response", None)
        if order is None or order.intent_order_id is None:
            return
        with self.lock:
            engine_id = self.engine_ids.get(order.intent_order_id)
            if engine_id is None:
                self.early[order.intent_order_id] = order
                return
        if order.rejection_msg:
            log("rejected", engine_id, order.rejection_msg)
        self.send(order_update(engine_id, order, self.instruments))

    def check_margin(self, command):
        order = strategy_order(command["legs"], self.refs, self.tick, self.tag, market=True)
        required = self.trader.get_margin({"requestType": "NEW", "orders": [order]}).totalFundsRequired
        available = self.portfolio.funds().portFundsAndMargin.netMarginAvailable if self.check_funds else None
        ok = required is not None and (not self.check_funds or (available is not None and required <= available))
        log("margin", command["id"], "required", required, "available", available, "ok", ok)
        self.out.put({"type": "margin", "id": command["id"], "ok": ok})

    def request_positions(self):
        result = self.portfolio.positions()
        self.out.put(positions_message(result.portfolio.positions, self.instruments))
