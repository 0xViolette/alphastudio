"""Nubra's minute history, answering the engine's history requests: the index's
minute closes, and the option legs' minute candles."""

from __future__ import annotations

from datetime import datetime, timezone

from live.nubra.sdk import PAISE, Nubra, seconds
from market.history import HistoryReply, HistoryRequest

SYMBOLS_PER_REQUEST = 10
OHLC = ("open", "high", "low", "close")


def minutes(chart, fields: tuple[str, ...]) -> tuple[tuple[float, ...], ...]:
    """(minute start, *[fields]) for each minute that has all of them, in rupees."""
    columns = [{int(seconds(point.timestamp)) // 60 * 60: point.value / PAISE
                for point in getattr(chart, field, None) or []}
               for field in fields]
    return tuple((minute, *(column[minute] for column in columns)) for minute in sorted(columns[0])
                 if all(minute in column for column in columns))


def utc_text(unix_seconds: float) -> str:
    return datetime.fromtimestamp(unix_seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


class MinuteHistory:
    def __init__(self, nubra: Nubra):
        self.market_data = nubra.market_data

    def series(self, kind: str, symbols: list[str], fields: tuple[str, ...], since: float, until: float) -> dict:
        """[fields] of each symbol, minute by minute; [kind] is INDEX or OPT."""
        response = self.market_data.historical_data({
            "exchange": "NSE", "type": kind, "values": symbols, "fields": list(fields),
            "startDate": utc_text(since), "endDate": utc_text(until), "interval": "1m",
            "intraDay": False, "realTime": False,
        })
        found = {}
        for group in response.result or []:
            for item in group.values or []:
                for symbol, chart in item.items():
                    found[symbol] = minutes(chart, fields)
        return found

    def answer(self, request: HistoryRequest) -> HistoryReply:
        if request.instruments is None:
            closes = self.series("INDEX", ["NIFTY"], ("close",), request.since, request.until)
            return HistoryReply(request.id, index=closes.get("NIFTY", ()))
        instrument_of = {instrument.symbol: instrument for instrument in request.instruments}
        symbols = sorted(instrument_of)
        candles = {}
        for first in range(0, len(symbols), SYMBOLS_PER_REQUEST):
            candles |= self.series("OPT", symbols[first:first + SYMBOLS_PER_REQUEST], OHLC, request.since,
                                   request.until)
        return HistoryReply(request.id, legs={instrument_of[s]: candles[s] for s in symbols if s in candles})
