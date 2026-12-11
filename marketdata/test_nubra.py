"""Nubra's charts become the common columns, and each of its errors is told apart."""

import unittest
from types import SimpleNamespace

from nubra_python_sdk.interceptor.errors import BadRequestError, RetryLimitExceeded, ServerError, UnauthorizedError
from nubra_python_sdk.interceptor.htttpclient import BaseHttpClient
from nubra_python_sdk.marketdata.validation import MarketChartsResponse

from marketdata.contracts import Contract
from marketdata.fetch import Ask, Failed, Limited, LoggedOut, Unknown
from marketdata.nubra import Nubra

CALL = Contract("NIFTY", "20261229", 2_600_000, "CE")
PUT = Contract("NIFTY", "20261229", 2_600_000, "PE")
SHARE = Contract("SBIN")
DAY1 = 1797392700  # 16 Dec 2026, 09:15
DAY2 = DAY1 + 86400


def points(*values: tuple[int, int]) -> list[dict]:
    return [{"ts": at * 1_000_000_000, "v": value} for at, value in values]


def charts(**named: dict) -> MarketChartsResponse:
    return MarketChartsResponse.model_validate({"message": "charts", "result": [
        {"exchange": "NSE", "type": "OPT", "values": [{name: chart} for name, chart in named.items()]}]})


class Asking(unittest.TestCase):
    def setUp(self):
        self.sent, self.reply = [], None

    def nubra(self) -> Nubra:
        def historical_data(request: dict):
            self.sent.append(request)
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply
        return Nubra(None, connect=lambda _: SimpleNamespace(market_data=SimpleNamespace(
            historical_data=historical_data, client=SimpleNamespace(sdk=SimpleNamespace()))))

    def fetch(self, *contracts: Contract, symbols: tuple[str, ...]):
        return self.nubra().fetch(Ask("a", contracts, DAY1, DAY2 + 3600, symbols))

    def test_several_contracts_at_once_with_the_minutes_nobody_traded_in(self):
        self.reply = charts(CALL26={"open": points((DAY1, 10005), (DAY1 + 120, 10100)), "high": points((DAY1, 10010), (DAY1 + 120, 10100)),
                                    "low": points((DAY1, 9900), (DAY1 + 120, 10100)), "close": points((DAY1, 10000), (DAY1 + 120, 10100)),
                                    "cumulative_volume": points((DAY1, 75), (DAY1 + 120, 225)), "cumulative_oi": points((DAY1, 900), (DAY1 + 120, 975)),
                                    "l1bid": points((DAY1, 9995), (DAY1 + 60, 9990)), "l1ask": points((DAY1, 10005), (DAY1 + 60, 10010))},
                            PUT26={"close": points((DAY1, 5000))})
        answer = self.fetch(CALL, PUT, symbols=("NSE:OPT:CALL26", "NSE:OPT:PUT26"))
        self.assertEqual(answer[CALL].to_dicts(), [
            {"time": DAY1, "open": 10005, "high": 10010, "low": 9900, "close": 10000, "volume": 75, "oi": 900, "bid": 9995, "ask": 10005},
            {"time": DAY1 + 60, "open": None, "high": None, "low": None, "close": None, "volume": None, "oi": None, "bid": 9990, "ask": 10010},
            {"time": DAY1 + 120, "open": 10100, "high": 10100, "low": 10100, "close": 10100, "volume": 150, "oi": 975, "bid": None, "ask": None}])
        self.assertEqual(answer[PUT]["close"].to_list(), [5000])
        (request,) = self.sent
        self.assertEqual((request["exchange"], request["type"], request["values"], request["interval"]), ("NSE", "OPT", ["CALL26", "PUT26"], "1m"))
        self.assertEqual((request["startDate"], request["endDate"]), ("2026-12-16T03:45:00.000Z", "2026-12-17T04:44:59.000Z"))

    def test_seconds_are_asked_for_as_seconds(self):
        self.reply = charts(SBIN={"close": points((DAY1, 1), (DAY1 + 1, 2))})
        bars = self.nubra().fetch(Ask("a", (SHARE,), DAY1, DAY1 + 60, ("NSE:STOCK:SBIN",), bar=1))[SHARE]
        self.assertEqual((self.sent[0]["interval"], bars["time"].to_list()), ("1s", [DAY1, DAY1 + 1]))

    def test_its_running_total_of_volume_starts_again_each_day(self):
        self.reply = charts(SBIN={"close": points((DAY1, 1), (DAY1 + 60, 1), (DAY2, 1), (DAY2 + 60, 1)),
                                  "cumulative_volume": points((DAY1, 100), (DAY1 + 60, 130), (DAY2, 7), (DAY2 + 60, 9))})
        self.assertEqual(self.fetch(SHARE, symbols=("NSE:STOCK:SBIN",))[SHARE]["volume"].to_list(), [100, 30, 7, 2])
        self.assertNotIn("cumulative_oi", self.sent[0]["fields"])  # shares have none

    def test_a_contract_without_any_bars_has_no_answer_of_its_own(self):
        self.reply = charts(CALL26={"close": points((DAY1, 1))}, PUT26={})
        self.assertEqual(list(self.fetch(CALL, PUT, symbols=("NSE:OPT:CALL26", "NSE:OPT:PUT26"))), [CALL])

    def test_errors_are_never_answers(self):
        for reply, error in ((BadRequestError("Client error:  429, too many requests "), Limited),
                             (UnauthorizedError("Unauthorized even after re-login", 401), LoggedOut),
                             (BadRequestError('Client error:  400, {"error":"instrument not found"} '), Unknown),
                             (BadRequestError('Client error:  400, {"error":"invalid index","nubra_error_code":""} '), Unknown),
                             (BadRequestError("Client error:  400, bad interval "), Failed),
                             (ServerError("Server error: 502, "), Failed),
                             (RetryLimitExceeded("Failed after retries: timed out"), Failed),
                             (MarketChartsResponse(message="busy"), Failed),
                             (ValueError("not JSON"), Failed),
                             (None, Failed)):  # what the SDK makes of an empty reply
            self.reply = reply
            with self.subTest(str(reply)), self.assertRaises(error):
                self.fetch(CALL, symbols=("NSE:OPT:CALL26",))


class Expiring(unittest.TestCase):
    def test_a_session_that_ends_is_reported_and_the_sdk_never_asks_for_an_otp_itself(self):
        prompts = []
        sdk = type("Sdk", (), {"HEADERS": {}, "auth_flow": lambda self: prompts.append("OTP?")})()
        http = BaseHttpClient(sdk)
        http.session.request = lambda *_, **__: SimpleNamespace(status_code=440, text="session expired")
        market_data = SimpleNamespace(client=http, historical_data=lambda request: http.request("post", "/charts"))
        nubra = Nubra(None, connect=lambda _: SimpleNamespace(market_data=market_data))
        with self.assertRaises(LoggedOut):
            nubra.fetch(Ask("a", (SHARE,), DAY1, DAY2, ("NSE:STOCK:SBIN",)))
        self.assertEqual(prompts, [])


if __name__ == "__main__":
    unittest.main()
