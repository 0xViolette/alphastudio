"""Nubra: recent minutes with the best bid and ask and open interest, of up to ten contracts a question.

Minutes go back a year, and seconds 7 days, for which a question must stay within one day in UTC.

Its volume is the day's running total, turned here into each bar's own. Were the total ever to fall, that bar's volume
is negative: it is kept for the checks to find. A minute nobody traded in has a bid and an ask but no prices.

A symbol is the exchange, Nubra's word for the kind and its name for the contract, as in NSE:OPT:NIFTY26D2925400CE."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
from nubra_python_sdk.interceptor.errors import NubraHttpError, NubraValidationError, UnauthorizedError
from polars import col as c

from live.nubra import sdk
from marketdata import files
from marketdata.fetch import Answer, Ask, Failed, Limited, Limits, LoggedOut, Unknown

FIELDS = {"open": "open", "high": "high", "low": "low", "close": "close", "cumulative_volume": "volume",
          "cumulative_oi": "oi", "l1bid": "bid", "l1ask": "ask"}  # its names, and ours
LIMITS = Limits(second=2, minute=50, day=80_000, workers=2)  # it allows 60 a minute
UNKNOWN = ("not found", "invalid index")  # in its errors about a name
INDIA = 19_800  # seconds ahead of UTC


class Nubra:
    name, limits = "nubra", LIMITS

    def __init__(self, home: Path, connect: Callable = lambda home: sdk.Nubra.login(home, "prod")):
        """Logs in, which asks for an OTP the first time in a day."""
        self.home, self.connect = home, connect
        self.login()

    def login(self) -> None:
        self.market_data = self.connect(self.home).market_data
        self.market_data.client.sdk.auth_flow = logged_out  # or it asks for the OTP itself, from any thread

    def fetch(self, ask: Ask) -> Answer:
        """The minutes of [ask]'s contracts, all of one exchange and kind."""
        exchange, kind, _ = ask.symbols[0].split(":", 2)
        contracts = {symbol.split(":", 2)[2]: contract for symbol, contract in zip(ask.symbols, ask.contracts)}
        fields = [name for name in FIELDS if name != "cumulative_oi" or kind in ("FUT", "OPT")]
        try:
            answer = self.market_data.historical_data({
                "exchange": exchange, "type": kind, "values": list(contracts), "fields": fields,
                "interval": {1: "1s", 60: "1m"}[ask.bar],
                "startDate": utc(ask.since), "endDate": utc(ask.until - 1), "intraDay": False, "realTime": False})
        except UnauthorizedError as error:
            raise LoggedOut(str(error)) from error
        except (NubraHttpError, NubraValidationError) as error:
            text = str(error)
            unknown = any(word in text for word in UNKNOWN)
            raise (Limited if " 429" in text else Unknown if unknown else Failed)(text) from error
        except ValueError as error:
            raise Failed(f"not JSON: {error}") from error
        if answer is None or answer.result is None:  # the SDK makes None of an empty reply
            raise Failed(f"no result: {answer and answer.message}")
        charts = {name: chart for group in answer.result for item in group.values or [] for name, chart in item.items()}
        return {contracts[name]: rows for name, chart in charts.items() if (rows := bars(chart, fields)).height}


def bars(chart, fields: list[str]) -> pl.DataFrame:
    """One contract's [chart] as rows. A minute has the fields Nubra gave for it."""
    series = {FIELDS[field]: {int(sdk.seconds(point.timestamp)): point.value for point in getattr(chart, field) or []}
              for field in fields}
    times = sorted(set().union(*series.values()))
    rows = pl.DataFrame({"time": times} | {name: [at.get(time) for time in times] for name, at in series.items()},
                        schema={name: files.SCHEMA[name] for name in files.SCHEMA if name in ("time", *series)})
    day = (c("time") + INDIA) // 86_400
    before = c("volume").forward_fill().shift(1).over(day).fill_null(0)
    return rows.with_columns(volume=c("volume") - before)


def utc(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def logged_out() -> None:
    raise LoggedOut("the session ended")
