"""Fyers: minutes with open interest, of contracts that trade and of expired ones back to 2018.

Its own SDK pins library versions the live run can't share, so this talks to its web API. A login lasts until 06:30
the next morning and needs a person: Fyers' page gives a code, which is exchanged for the day's token. The app's keys
are in fyers/.env and the token in fyers/token.json, neither of which git sees."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import webbrowser
from collections.abc import Callable
from datetime import date as Day
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import polars as pl
import requests
from dotenv import dotenv_values

from market.calendar import IST, date
from marketdata import files
from marketdata.fetch import Answer, Ask, Failed, Limited, Limits, LoggedOut, Stop, Unknown

API, DATA = "https://api-t1.fyers.in/api/v3", "https://api-t1.fyers.in/data"
EXPIRED = f"{DATA}/history/fno/expired"
REDIRECT = "https://trade.fyers.in/api-login/redirect-uri/index.html"
TIMEOUT = 30  # seconds
FREE = Limits(second=4, minute=45, day=4_800, workers=2)  # it allows 5, 50 and 5,000
PRIME = Limits(second=8, minute=450, day=480_000, workers=6)  # it allows 10, 500 and 500,000
LIMITED, NO_LOGIN, UNKNOWN = (429, -429), (-8, -15, -16, -17), -300  # its error codes
COLUMNS = {"timestamp": "time", "open_interest": "oi"}  # its names that aren't ours
CANDLE = ("timestamp", "open", "high", "low", "close", "volume", "open_interest")  # when it doesn't name them


class Fyers:
    name = "fyers"

    def __init__(self, home: Path, *, prime: bool = False, send: Callable = requests.request,
                 clock: Callable[[], float] = time.time, ask_user: Callable[[str], str] | None = input,
                 open_page: Callable[[str], object] = webbrowser.open):
        self.home, self.limits, self.send, self.clock = home, PRIME if prime else FREE, send, clock
        self.ask_user, self.open_page = ask_user, open_page
        keys = dotenv_values(home / ".env")
        if absent := [name for name in ("FYERS_APP_ID", "FYERS_SECRET") if not keys.get(name)]:
            raise Stop(f"put {' and '.join(absent)} in {home / '.env'}")
        self.app, self.secret = keys["FYERS_APP_ID"], keys["FYERS_SECRET"]

    def fetch(self, ask: Ask) -> Answer:
        """The minutes of [ask]'s one contract."""
        (contract,), (symbol,) = ask.contracts, ask.symbols
        request = {"symbol": symbol, "resolution": "1", "date_format": "0", "range_from": f"{ask.since:.0f}",
                   "range_to": f"{ask.until - 1:.0f}"}  # the last second wanted
        if contract.expiry and contract.expiry < date(self.clock()):
            answer = self.get(f"{EXPIRED}/historical-data", request | {"include_oi": "1"})
        else:
            answer = self.get(f"{DATA}/history", request | {"cont_flag": "0", "oi_flag": "1"})
        if not answer.get("candles"):
            if answer["s"] == "no_data":
                return {}
            raise Failed(f"{symbol}: no candles in {str(answer)[:200]}")
        names = answer.get("columns") or CANDLE[:len(answer["candles"][0])]
        rows = pl.DataFrame(answer["candles"], schema=[COLUMNS.get(name, name) for name in names], orient="row",
                            infer_schema_length=None)
        blank = pl.DataFrame(schema={"strike": pl.Float64, "bid": pl.Float64, "ask": pl.Float64, "oi": pl.Int64})
        try:
            whole = files.in_paise(pl.concat([rows, blank], how="diagonal_relaxed").with_columns(
                **{name: pl.lit(None, pl.String) for name in ("underlying", "expiry", "right")}))
        except ValueError as error:
            raise Failed(f"{symbol}: {error}") from error
        return {contract: whole.select(*(name for name in files.SCHEMA if name in rows.columns))}

    def expiries(self, symbol: str, since: Day, until: Day) -> list[Day]:
        """The days, in at most a year, that futures on the underlying of the contract [symbol] expired."""
        answer = self.get(f"{EXPIRED}/expiry-dates", {"symbol": symbol, "date_format": "1", "range_from": f"{since}", "range_to": f"{until}"})
        try:
            return [Day.fromisoformat(one) for one in answer["data"]["expiry_dates"]["futures"]]
        except (KeyError, TypeError, ValueError) as error:
            raise Failed(f"{symbol}: no expiries in {str(answer)[:200]}") from error

    def get(self, url: str, params: dict[str, str]) -> dict:
        """The answer to a question, which may be that there is no data. Raises when it is no answer."""
        return self._call("GET", url, params=params, headers={"Authorization": f"{self.app}:{self._token()}", "version": "3"})

    def _call(self, method: str, url: str, **request) -> dict:
        try:
            reply = self.send(method, url, timeout=TIMEOUT, **request)
            answer = reply.json()
        except (OSError, ValueError) as error:  # requests' own errors are both
            raise Failed(f"{type(error).__name__}: {error}") from error
        code, message = answer.get("code"), f"{answer.get('code')} {answer.get('message', '')}".strip()
        if reply.status_code == 429 or code in LIMITED:
            raise Limited(message)
        if reply.status_code == 401 or code in NO_LOGIN:
            raise LoggedOut(message)
        if code == UNKNOWN:
            raise Unknown(message)
        if reply.status_code != 200 or answer.get("s") not in ("ok", "no_data"):
            raise Failed(f"HTTP {reply.status_code}: {message}")
        return answer

    def _token(self) -> str:
        path = self.home / "token.json"
        kept = json.loads(path.read_text()) if path.exists() else {"until": 0}
        if kept["until"] <= self.clock():
            raise LoggedOut("no login since 06:30")
        return kept["token"]

    def login(self) -> None:
        """Have the user log in on Fyers' page and paste what it shows."""
        if self.ask_user is None:
            raise Stop("Fyers wants a login: run the login command, then this again")
        page = f"{API}/generate-authcode?" + urlencode({"client_id": self.app, "redirect_uri": REDIRECT,
                                                        "response_type": "code", "state": "alphastudio"})
        print(f"Log in to Fyers in the browser. If no page opened, go to:\n{page}", file=sys.stderr)
        self.open_page(page)
        code = code_in(self.ask_user("Paste the address of the page you end on, or the code it shows: "))
        proof = hashlib.sha256(f"{self.app}:{self.secret}".encode()).hexdigest()
        answer = self._call("POST", f"{API}/validate-authcode",
                            json={"grant_type": "authorization_code", "appIdHash": proof, "code": code})
        now = datetime.fromtimestamp(self.clock(), IST)
        ends = now.replace(hour=6, minute=30, second=0, microsecond=0)
        ends += timedelta(days=ends <= now)
        path = self.home / "token.json"
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
            os.fchmod(file.fileno(), 0o600)  # one from before may have been open to others
            json.dump({"token": answer["access_token"], "until": ends.timestamp()}, file)


def code_in(pasted: str) -> str:
    """The login code in the address [pasted], or [pasted] itself."""
    pasted = re.sub(r"\s+", "", pasted)
    return parse_qs(urlparse(pasted).query).get("auth_code", [pasted])[0]
