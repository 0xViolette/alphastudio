"""Nubra broker adapter: the live wire protocol (protocol/live.md) from Nubra.

Feed role only for now. Market data comes from PROD: the NIFTY index, plus the
order books of the 100-grid strikes around the ATM for the front and next
monthly expiries. Strikes are added as the index moves and never dropped
during a session, so a held pair stays quoted. The UAT venue role is in
venue.py.

Started by `uv run live` (adapters/cli.py), which logs in from a directory
holding the .env with the login details; the SDK keeps one token store per
environment there.
"""

import copy
import json
import os
import queue
import sys
import time
from datetime import date, datetime

import pandas as pd
from nubra_python_sdk.refdata.instruments import InstrumentData
from nubra_python_sdk.start_sdk import InitNubraSdk, NubraEnv
from nubra_python_sdk.ticker import websocketdata

PROTOCOL_VERSION = 1
STRIKE_STEP = 100
PAISE = 100.0


def isolated_sdk(name, token_store):
    """An InitNubraSdk subclass with its own copy of every piece of class-level
    state (tokens, headers, login flag, instrument maps), so PROD and UAT
    clients can live in one process."""
    fresh = {"TOKEN_STORE": token_store, "BEARER_TOKEN": None}
    for key, value in vars(InitNubraSdk).items():
        if isinstance(value, dict):
            fresh[key] = copy.deepcopy(value) if key in ("HEADERS", "FLAG") else {}
        elif isinstance(value, pd.DataFrame):
            fresh[key] = pd.DataFrame()
    cls = type(name, (InitNubraSdk,), fresh)
    cls.STATE_KEYS = tuple(fresh)
    return cls


def bound(module_cls, sdk_cls):
    """An SDK module class (MarketData, NubraTrader) that sees [sdk_cls]'s
    state. These modules subclass InitNubraSdk and read headers from their own
    class, so without this they would send no session token. Call after
    login: the token is copied, the headers dict is shared."""
    state = {key: getattr(sdk_cls, key) for key in sdk_cls.STATE_KEYS}
    return type(f"{sdk_cls.__name__}{module_cls.__name__}", (module_cls,), state)


ProdSdk = isolated_sdk("ProdSdk", "auth_prod.db")
UatSdk = isolated_sdk("UatSdk", "auth_uat.db")


def seconds(ts):
    """A broker timestamp in s, ms, us or ns as float unix seconds."""
    ts = float(ts)
    for bound, scale in ((1e17, 1e9), (1e14, 1e6), (1e11, 1e3)):
        if ts > bound:
            return ts / scale
    return ts


def atm(index):
    """The multiple of STRIKE_STEP nearest the index; a half rounds up."""
    return int((index / STRIKE_STEP) + 0.5) * STRIKE_STEP


def monthly_expiries(expiries, today):
    """The last expiry of each month, from today on, in order."""
    last = {}
    for e in sorted(set(expiries)):
        d = datetime.strptime(str(e), "%Y%m%d").date()
        if d >= today:
            last[(d.year, d.month)] = str(e)
    return [last[k] for k in sorted(last)]


def nifty_options(df):
    return df[(df["asset"] == "NIFTY") & (df["derivative_type"] == "OPT") & (df["asset_type"] == "INDEX_FO")]


def instrument_master(client, tries=10, wait=30):
    """The NSE instrument master, refetched while Nubra serves it empty (it
    does briefly around midnight, before the day's master is published)."""
    for attempt in range(tries):
        df = InstrumentData(client).get_instruments_dataframe()
        if "asset" in df.columns and len(df):
            return df
        print(f"instrument master is empty; retrying in {wait}s ({attempt + 1}/{tries})", file=sys.stderr)
        time.sleep(wait)
        client._get_instruments()
    raise SystemExit("Nubra's instrument master stayed empty; try again later")


def option_map(options, expiries):
    """(expiry, strike, right) -> ref_id for the 100-grid strikes of [expiries]."""
    out = {}
    for row in options.itertuples():
        expiry = str(row.expiry)
        strike = row.strike_price / PAISE
        if expiry in expiries and strike % STRIKE_STEP == 0:
            out[(expiry, int(strike), row.option_type)] = int(row.ref_id)
    return out


def quote_message(instrument, book):
    expiry, strike, right = instrument
    best = lambda side: side[0].price / PAISE if side and side[0].price else None
    return {
        "type": "quote",
        "time": seconds(book.timestamp),
        "expiry": expiry,
        "strike": strike,
        "right": right,
        "bid": best(book.bids),
        "ask": best(book.asks),
    }


class Feed:
    """PROD market data, converted to wire messages on [out]."""

    def __init__(self, client, width):
        options = nifty_options(instrument_master(client))
        self.front, self.next = monthly_expiries(options["expiry"], date.today())[:2]
        self.lot_size = int(options["lot_size"].iloc[0])
        self.tick = float(options["tick_size"].iloc[0]) / PAISE
        self.refs = option_map(options, {self.front, self.next})
        self.instruments = {ref: key for key, ref in self.refs.items()}
        self.width = width
        self.subscribed = set()
        self.out = queue.Queue()
        self.socket = websocketdata.NubraDataSocket(
            client=client,
            on_index_data=self.on_index,
            on_orderbook_data=self.on_book,
            on_error=lambda e: print("feed error:", e, file=sys.stderr),
            on_close=lambda r: print("feed closed:", r, file=sys.stderr),
        )

    def session(self):
        return {"type": "session", "v": PROTOCOL_VERSION, "front": self.front, "next": self.next,
                "lot_size": self.lot_size, "tick": self.tick}

    def lines(self):
        """The wire lines: the session, then market data as it arrives."""
        yield json.dumps(self.session())
        self.socket.connect()
        self.socket.subscribe(["NIFTY"], data_type="index", exchange="NSE")
        while True:
            yield json.dumps(self.out.get())

    def close(self):
        self.socket.close()

    def cover(self, index):
        """Subscribe the order books of every 100-grid strike within [width]
        strikes of the ATM, both months, both rights."""
        centre = atm(index)
        wanted = []
        for k in range(-self.width, self.width + 1):
            for expiry in (self.front, self.next):
                for right in ("CE", "PE"):
                    ref = self.refs.get((expiry, centre + k * STRIKE_STEP, right))
                    if ref is not None and ref not in self.subscribed:
                        wanted.append(ref)
        if wanted:
            self.subscribed.update(wanted)
            self.socket.subscribe([str(r) for r in wanted], data_type="orderbook")

    def on_index(self, msg):
        if not msg.index_value:  # only NIFTY is subscribed
            return
        price = msg.index_value / PAISE
        self.cover(price)
        self.out.put({"type": "index", "time": seconds(msg.timestamp), "price": price})

    def on_book(self, msg):
        instrument = self.instruments.get(msg.ref_id)
        if instrument is not None:
            self.out.put(quote_message(instrument, msg))


def login(home, uat=False):
    """A PROD (or UAT) client, logged in from the .env and token store in [home]."""
    cwd = os.getcwd()
    os.chdir(home)  # the SDK reads .env and keeps its token store in the cwd
    try:
        if uat:
            return UatSdk(NubraEnv.UAT, env_creds=True)
        return ProdSdk(NubraEnv.PROD, env_creds=True)
    finally:
        os.chdir(cwd)
