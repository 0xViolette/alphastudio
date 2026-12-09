"""Nubra PROD as a `Feed`: the NIFTY index from the start, the order books of
whatever instruments are subscribed, and minute history.

A reconnect makes a new socket, on a thread of its own, in place of the last:
the SDK never notices a connection that died without closing, gives up on a
lost one after 20 tries, and blocks its caller until it connects. Each new
socket subscribes the index and every instrument subscribed so far, and only
the latest socket's data is emitted."""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable, Sequence

from nubra_python_sdk.ticker import websocketdata

from live.broker import Index, Market, Quote
from live.nubra.contracts import Contracts
from live.nubra.history import MinuteHistory
from live.nubra.sdk import PAISE, Nubra, seconds
from market.history import HistoryReply, HistoryRequest
from market.instrument import Instrument


def log(*args) -> None:
    print("feed:", *args, file=sys.stderr, flush=True)


def best_price(levels) -> float | None:
    """The top of one side of an order book, in rupees; None when that side is empty."""
    if levels and levels[0].price:
        return levels[0].price / PAISE
    return None


def quote(instrument: Instrument, book) -> Quote:
    return Quote(seconds(book.timestamp), instrument, best_price(book.bids), best_price(book.asks))


class NubraFeed:
    def __init__(self, nubra: Nubra, contracts: Contracts):
        self.nubra, self.contracts, self.minutes = nubra, contracts, MinuteHistory(nubra)
        self.ref_of, self.instrument_of = contracts.ref_of, contracts.instrument_of
        self.emit: Callable[[Index | Quote], None] = lambda _: None
        self.lock = threading.Lock()  # guards the two below: a reconnect runs on its own thread
        self.subscribed: set[int] = set()  # every instrument asked for, kept across sockets
        self.socket = None
        self.reconnecting = threading.Lock()  # held while a reconnect runs

    def market(self) -> Market:
        return self.contracts.market()

    def start(self, emit: Callable[[Index | Quote], None]) -> None:
        self.emit = emit
        self._open()

    def _open(self) -> None:
        """A new socket in place of the last, with the index and everything subscribed so far. Returns once
        it has subscribed them (the SDK waits about a minute for the connection)."""
        socket = websocketdata.NubraDataSocket(
            client=self.nubra.client,
            on_index_data=lambda message: self._on_index(socket, message),
            on_orderbook_data=lambda message: self._on_book(socket, message),
            on_error=lambda error: log("error:", error),
            on_close=lambda reason: log("closed:", reason),
        )
        with self.lock:
            old, self.socket = self.socket, socket
        if old is not None:
            old.close()
        socket.connect()
        socket.subscribe(["NIFTY"], data_type="index", exchange="NSE")  # waits until connected
        with self.lock:
            refs = [str(ref) for ref in sorted(self.subscribed)]
        if refs:
            socket.subscribe(refs, data_type="orderbook")

    def _on_index(self, socket, message) -> None:
        if socket is self.socket and message.index_value:  # only NIFTY is subscribed
            self.emit(Index(seconds(message.timestamp), message.index_value / PAISE))

    def _on_book(self, socket, message) -> None:
        if socket is self.socket and (instrument := self.instrument_of.get(message.ref_id)) is not None:
            self.emit(quote(instrument, message))

    def subscribe(self, instruments: Sequence[Instrument]) -> None:
        wanted = (self.ref_of.get(instrument) for instrument in instruments)
        with self.lock:
            new_refs = [ref for ref in wanted if ref is not None and ref not in self.subscribed]
            self.subscribed.update(new_refs)
            socket = self.socket
        if new_refs and socket is not None and socket.connected:  # one still connecting subscribes them itself
            socket.subscribe([str(ref) for ref in new_refs], data_type="orderbook")

    def reconnect(self) -> None:
        """A new socket, made on a thread of its own; nothing while one is being made."""
        if not self.reconnecting.acquire(blocking=False):
            return

        def reopen() -> None:
            try:
                log("reconnecting")
                self._open()
                socket = self.socket  # the SDK gives up subscribing without a word: the next reconnect retries
                log("reconnected" if socket is not None and socket.connected else "still not connected")
            except Exception as error:
                log("reconnecting failed:", repr(error))
            finally:
                self.reconnecting.release()

        threading.Thread(target=reopen, daemon=True).start()

    def history(self, request: HistoryRequest) -> HistoryReply:
        return self.minutes.answer(request)

    def close(self) -> None:
        with self.lock:
            socket, self.socket = self.socket, None
        if socket is not None:
            socket.close()
