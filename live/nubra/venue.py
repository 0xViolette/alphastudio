"""Nubra as a `Venue`: orders as Trading API V3 strategy orders, and Nubra's
order updates back as `OrderUpdate`s.

Each `Place` of several legs becomes one multi-leg LIMIT/DAY strategy order:
legs carry signed unit multipliers, and the engine's per-leg limits become
one net price, the sum of the signed limits, which is negative when the put
is the dearer leg. Nubra enforces only that net price, and fills the legs one
by one. A strategy order can't sell, and Nubra refuses a lone leg's negative
net price, so a `Place` of one leg (a leg completion) is a plain order, its
side and positive price its own. Contracts are resolved in the venue's own
instrument master.
Orders carry the strategy's tag. On every (re)connect of the order-update
socket the orders still open are fetched again, so no fill is lost while
it was down. The SDK gives up reconnecting it after 30 tries (about 4½
minutes), so a reconnect makes a new socket, on a thread of its own, in
place of the last, and only the latest socket's connection is reported.
No order outlives the run unseen: starting and closing both
cancel the strategy's open orders (at the start, those an earlier process
left, stopped or crashed mid-execution) and wait until Nubra lists none,
before the account is checked or the run ends. One run at a time uses an
account (`runs.lock`), so every order with the tag is this run's.

Nubra closes an HTTPS connection left idle, and an order sent after a quiet
spell paid for a new one: 0.35–1 s to place an exit against 0.13 s for an
entry, whose margin check had just used the connection. So while the run is
up, the order connection is used every [WARM] seconds, and never at the same
time as a place.

UAT accounts hold no funds, so on UAT a margin check passes whenever Nubra
prices the margin (`totalFundsRequired`, in paise).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

import pandas as pd
from nubra_python_sdk.interceptor.errors import BadRequestError
from nubra_python_sdk.ticker import orderupdate

from live.broker import CheckMargin, Holding, LegFill, OrderLeg, OrderUpdate, Place, Positions, VenueStatus
from live.nubra.contracts import Contracts
from live.nubra.sdk import PAISE, Nubra, close_socket
from market.instrument import Instrument

FINISHED_STATUSES = ("EXECUTED", "CANCELLED", "REJECTED", "EXPIRED")
STATUS_PREFIX = "INTENT_ORDER_STATUS_"
LEFTOVER_CHECKS = 10  # looks at the strategy's open orders at the start and the end, half a second apart
WARM = 10.0  # seconds between requests that keep the order connection open


log = logging.getLogger("venue").info


def camel_case(name: str) -> str:
    first, *rest = name.split("_")
    return first + "".join(word.capitalize() for word in rest)


def attribute(model, name: str):
    """An attribute of a Nubra SDK model, named in snake_case. Websocket models
    spell it that way, REST models in camelCase; None when neither has it."""
    value = getattr(model, name, None)
    return value if value is not None else getattr(model, camel_case(name), None)


def tag_of(strategy: str) -> str:
    """A strategy tag as Nubra accepts it: hyphenated text only."""
    return "rheo-" + "".join(char if char.isalnum() else "-" for char in strategy.lower())


def to_paise(price: float, tick: float) -> int:
    """[price] snapped to the tick, in paise."""
    tick_in_paise = round(tick * PAISE)
    return round(price * PAISE / tick_in_paise) * tick_in_paise


def plain_order(leg: OrderLeg, ref_of: dict[Instrument, int], tick: float, tag: str) -> dict:
    """One LIMIT/DAY order for a single leg."""
    return {"refId": ref_of[leg.instrument], "qty": leg.qty, "side": leg.side.name, "deliveryType": "CNC",
            "executionMode": "ENTRY", "priceType": "LIMIT", "validityType": "DAY",
            "entryPrice": to_paise(leg.limit, tick), "stratTags": [tag]}


def strategy_order(legs: tuple[OrderLeg, ...], ref_of: dict[Instrument, int], tick: float, tag: str,
                   market: bool = False) -> dict:
    """One multi-leg strategy order for [legs], all of one qty;
    the net price snapped to the tick, in paise."""
    qty = legs[0].qty
    if any(leg.qty != qty for leg in legs):
        raise ValueError(f"legs of unequal qty: {legs}")
    order = {
        "isMultiLeg": True, "qty": qty, "side": "BUY", "deliveryType": "CNC", "executionMode": "ENTRY",
        "legs": [{"refId": ref_of[leg.instrument], "unitQty": leg.side.sign} for leg in legs],
        "stratTags": [tag],
    }
    if market:
        return order | {"priceType": "MARKET", "validityType": "IOC"}
    net_price = sum(leg.side.sign * leg.limit for leg in legs)
    return order | {"priceType": "LIMIT", "validityType": "DAY", "entryPrice": to_paise(net_price, tick)}


def nubra_time(order, name: str) -> float | None:
    """One of Nubra's timestamps on an order, in seconds: nanoseconds on the websocket, ISO text over REST."""
    stamps = attribute(order, "nubra_timestamps") or attribute(order, "timestamps")
    if stamps is None:
        return None
    value = stamps.get(camel_case(name)) if isinstance(stamps, dict) else attribute(stamps, name)
    if isinstance(value, str):
        return pd.Timestamp(value).value / 1e9
    return value / 1e9 if value else None


def order_update(engine_id: str, order, instrument_of: dict[int, Instrument]) -> OrderUpdate:
    """One Nubra order snapshot (REST or websocket) as an update of the order [engine_id]. A plain order
    has no legs: it is its own one."""
    fills = []
    legs = attribute(order, "legs") or ([order] if attribute(order, "ref_id") is not None else [])
    for leg in legs:
        instrument = instrument_of.get(attribute(leg, "ref_id"))
        filled = attribute(leg, "filled_qty") or 0
        if instrument is not None and filled:
            fills.append(LegFill(instrument, abs(filled), (attribute(leg, "filled_price") or 0) / PAISE))
    status = attribute(order, "status") or attribute(order, "order_status")
    status = str(getattr(status, "value", status) or "")
    return OrderUpdate(
        id=engine_id,
        fills=tuple(fills),
        closed=any(finished in status for finished in FINISHED_STATUSES),
        rejected="REJECTED" in status,
        broker_id=attribute(order, "intent_order_id"),
        status=status.removeprefix(STATUS_PREFIX),
        reason=attribute(order, "rejection_msg"),
        received_at=nubra_time(order, "intent_created_at"),
        sent_at=nubra_time(order, "sent_to_colo_at"),
        filled_at=nubra_time(order, "filled_at"),
    )


def positions_of(held, instrument_of: dict[int, Instrument]) -> Positions:
    """The account's net quantity per known leg, shorts negative."""
    holdings = []
    for position in held or []:
        instrument = instrument_of.get(attribute(position, "ref_id"))
        qty = attribute(position, "net_quantity") or 0
        if instrument is not None and qty:
            holdings.append(Holding(instrument, qty))
    return Positions(tuple(holdings))


class NubraVenue:
    """The venue on a logged-in [nubra]. With [check_funds] a margin check also compares the margin with
    the funds."""

    def __init__(self, nubra: Nubra, contracts: Contracts, tag: str, check_funds: bool = True):
        self.client, self.trader, self.portfolio = nubra.client, nubra.trader, nubra.portfolio
        self.emit: Callable[[OrderUpdate | VenueStatus], None] = lambda _: None
        self.tag, self.check_funds = tag, check_funds
        self.ref_of, self.instrument_of, self.tick = contracts.ref_of, contracts.instrument_of, contracts.tick
        self.socket = None
        self.reconnecting = threading.Lock()  # held while a reconnect runs
        self.sending = threading.Lock()  # held while a place or a warming uses the order connection
        self.stopped = threading.Event()

        # An order has the engine's id and Nubra's. The order-update socket runs
        # on its own thread, so these are guarded by one lock.
        self.lock = threading.Lock()
        self.broker_id_of: dict[str, int] = {}  # engine order id -> Nubra intent order id
        self.engine_id_of: dict[int, str] = {}
        self.early_updates: dict[int, object] = {}  # arrived before create_order returned
        self.closed_orders: set[str] = set()

    def start(self, emit: Callable[[OrderUpdate | VenueStatus], None]) -> None:
        self.cancel_leftovers()
        self.emit = emit
        self._open()
        threading.Thread(target=self.keep_warm, daemon=True).start()

    def keep_warm(self) -> None:
        while not self.stopped.wait(WARM):
            self.warm()

    def warm(self) -> None:
        """One cheap request on the order connection; none while a place has it."""
        if not self.sending.acquire(blocking=False):
            return
        try:
            self.open_orders()
        except Exception as error:
            log(f"warming the order connection failed: {error!r}")
        finally:
            self.sending.release()

    def _open(self) -> None:
        """A new order-update socket in place of the last. The SDK connects it on a thread of its own, and
        closing the last calls its on_close, which is no longer heard."""
        def heard(callback: Callable[[str], None]) -> Callable[[str], None]:
            return lambda message: callback(message) if socket is self.socket else None

        socket = orderupdate.OrderUpdate(
            client=self.client,
            on_order_update=self.on_update,
            on_trade_update=self.on_update,
            on_error=lambda error: log(f"order updates error: {error}"),
            on_connect=heard(self.on_connect),
            on_close=heard(self.on_close),
        )
        with self.lock:
            old, self.socket = self.socket, socket
        if old is not None:
            close_socket(old)
        socket.connect()

    def reconnect(self) -> None:
        """A new order-update socket, made on a thread of its own; nothing while one is being made."""
        if not self.reconnecting.acquire(blocking=False):
            return

        def reopen() -> None:
            try:
                log("order updates: reconnecting")
                self._open()
            except Exception as error:
                log(f"reconnecting order updates failed: {error!r}")
            finally:
                self.reconnecting.release()

        threading.Thread(target=reopen, daemon=True).start()

    def close(self) -> None:
        self.stopped.set()
        try:
            self.cancel_leftovers()
        finally:
            if self.socket is not None:
                close_socket(self.socket)

    def open_orders(self) -> list[int]:
        """The Nubra ids of the strategy's orders still open, this process's or not."""
        response = self.trader.orders(status="OPEN", strat_tags=[self.tag])
        groups = response.orders.values() if response else []
        return [order.intentOrderId for group in groups for order in group
                if self.tag in (order.stratTags or [])
                and not any(finished in (order.status or "") for finished in FINISHED_STATUSES)]

    def cancel_leftovers(self, wait: float = 0.5) -> None:
        """Cancel the strategy's open orders, and wait until Nubra has. Nubra refuses to cancel an order
        whose cancel is already in progress, so a refusal only means looking again."""
        for _ in range(LEFTOVER_CHECKS):
            if not (leftovers := self.open_orders()):
                return
            log(f"cancel open orders {leftovers}")
            try:
                self.trader.cancel_orders_sentinel([{"orderId": broker_id} for broker_id in leftovers])
            except BadRequestError as error:
                log(f"cancel refused: {error}")
            time.sleep(wait)
        raise RuntimeError(f"the strategy's orders are still open at Nubra after cancelling: {leftovers}")

    # The order-update socket's events -----------------------------------------

    def on_connect(self, _message) -> None:
        log("order updates connected")
        self.emit(VenueStatus(connected=True))
        try:
            self.refresh_open_orders()
        except Exception as error:
            log(f"refreshing open orders failed: {error!r}")

    def on_close(self, reason) -> None:
        log(f"order updates closed: {reason}")
        self.emit(VenueStatus(connected=False))

    def on_update(self, message) -> None:
        order = getattr(message, "intent_order_response", None)
        if order is None or order.intent_order_id is None:
            return
        with self.lock:
            engine_id = self.engine_id_of.get(order.intent_order_id)
            if engine_id is None:
                self.early_updates[order.intent_order_id] = order
                return
        if order.rejection_msg:
            log(f"rejected {engine_id} {order.rejection_msg}")
        update = order_update(engine_id, order, self.instrument_of)
        if update.closed and None not in (update.received_at, update.sent_at, update.filled_at):
            log(f"{engine_id} {update.status} sent to the exchange {update.sent_at - update.received_at:.3f}s after "
                f"Nubra took it, filled {update.filled_at - update.sent_at:.3f}s later")
        self.emit_update(update)

    def refresh_open_orders(self) -> None:
        """Fetch the orders not yet closed again, to catch what happened while disconnected."""
        with self.lock:
            open_orders = {broker_id: engine_id for engine_id, broker_id in self.broker_id_of.items()
                           if engine_id not in self.closed_orders}
        self.fetch_orders(open_orders)

    def request_order(self, id: str) -> None:
        """Fetch the order [id] again: its cancel went unconfirmed, so its updates may have been lost."""
        with self.lock:
            broker_id = self.broker_id_of.get(id)
        if broker_id is not None:
            self.fetch_orders({broker_id: id})

    def fetch_orders(self, engine_ids: dict[int, str]) -> None:
        """Emit what Nubra says now of each order, by its Nubra id."""
        if engine_ids:
            for order in self.trader.get_order(list(engine_ids)) or []:
                engine_id = engine_ids.get(order.intentOrderId)
                if engine_id is not None:
                    self.emit_update(order_update(engine_id, order, self.instrument_of))

    def emit_update(self, update: OrderUpdate) -> None:
        """Emit an order update; nothing follows the closing one. The socket's thread and the run's both
        emit, so the check and the mark are one step."""
        with self.lock:
            if update.id in self.closed_orders:
                return
            if update.closed:
                self.closed_orders.add(update.id)
        self.emit(update)

    # The run's calls ----------------------------------------------------------

    def place(self, command: Place) -> None:
        if len(command.legs) == 1:
            payload = plain_order(command.legs[0], self.ref_of, self.tick, self.tag)
        else:
            payload = strategy_order(command.legs, self.ref_of, self.tick, self.tag)
        log(f"place {command.id} {payload}")
        with self.sending:
            sent = time.time()
            response = self.trader.create_order(payload)
            log(f"placed {command.id} in {time.time() - sent:.3f}s")
        orders = getattr(response, "orders", None)
        if not orders:
            raise RuntimeError(f"create_order returned {response!r}")
        broker_id = orders[0].intentOrderId
        with self.lock:
            self.broker_id_of[command.id] = broker_id
            self.engine_id_of[broker_id] = command.id
            early = self.early_updates.pop(broker_id, None)
        self.emit_update(order_update(command.id, early or orders[0], self.instrument_of))

    def cancel(self, engine_id: str) -> None:
        with self.lock:
            broker_id = self.broker_id_of.get(engine_id)
            closed = engine_id in self.closed_orders
        if broker_id is not None and not closed:
            log(f"cancel {engine_id} {broker_id}")
            self.trader.cancel_orders_sentinel([{"orderId": broker_id}])

    def margin_ok(self, command: CheckMargin) -> bool:
        order = strategy_order(command.legs, self.ref_of, self.tick, self.tag, market=True)
        required = self.trader.get_margin({"requestType": "NEW", "orders": [order]}).totalFundsRequired
        available = self.portfolio.funds().portFundsAndMargin.netMarginAvailable if self.check_funds else None
        ok = required is not None and (not self.check_funds or (available is not None and required <= available))
        log(f"margin {command.id} required {required} available {available} ok {ok}")
        return ok

    def positions(self) -> Positions:
        return positions_of(self.portfolio.positions().portfolio.positions, self.instrument_of)
