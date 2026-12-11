"""Every kind of reply Fyers gives is told apart, and its candles become the common columns."""

import contextlib
import io
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from market.calendar import IST
from marketdata.contracts import Contract
from marketdata.fetch import Ask, Failed, Limited, LoggedOut, Stop, Unknown
from marketdata.fyers import Fyers, code_in

OPTION = Contract("NIFTY", "20250327", 2_300_000, "CE")
NOW = datetime(2026, 12, 25, 20, 0, tzinfo=IST).timestamp()


class Reply:
    def __init__(self, status: int, body: dict | str):
        self.status_code, self.text = status, body if isinstance(body, str) else json.dumps(body)

    def json(self) -> dict:
        return json.loads(self.text)


class WithKeys(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home, self.sent, self.reply = Path(folder.name), [], None
        (self.home / ".env").write_text("FYERS_APP_ID=APP-100\nFYERS_SECRET=hush\n")
        (self.home / "token.json").write_text(json.dumps({"token": "T", "until": NOW + 3600}))

    def fyers(self, now: float = NOW, **options) -> Fyers:
        def send(method: str, url: str, **request) -> Reply:
            self.sent.append((method, url, request))
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply
        return Fyers(self.home, send=send, clock=lambda: now, **options)

    def ask(self, contract: Contract = OPTION, symbol: str = "NSE:NIFTY25MAR23000CE") -> Ask:
        return Ask(symbol, (contract,), 1_740_000_000, 1_743_086_000, (symbol,))


class Asking(WithKeys):
    def test_an_expired_contracts_candles_by_the_names_of_their_columns(self):
        self.reply = Reply(200, {"s": "ok", "columns": ["timestamp", "open", "high", "low", "close", "volume", "open_interest"],
                                 "candles": [[1742960700, 730.0, 750.05, 645.0, 706.0, 359100, 5131225],
                                             [1742960760, 706.0, 707.0, 700.0, 701.0, 75, None]]})
        bars = self.fyers().fetch(self.ask())[OPTION]
        self.assertEqual(bars.to_dicts()[0], {"time": 1742960700, "open": 73000, "high": 75005, "low": 64500, "close": 70600,
                                              "volume": 359100, "oi": 5131225})
        self.assertEqual(bars["oi"].to_list(), [5131225, None])
        method, url, request = self.sent[0]
        self.assertEqual((method, url), ("GET", "https://api-t1.fyers.in/data/history/fno/expired/historical-data"))
        self.assertEqual(request["headers"]["Authorization"], "APP-100:T")
        self.assertEqual(request["params"], {"symbol": "NSE:NIFTY25MAR23000CE", "resolution": "1", "date_format": "0",
                                             "range_from": "1740000000", "range_to": "1743085999", "include_oi": "1"})
        self.assertTrue(request["timeout"])

    def test_a_contract_still_trading_is_asked_for_elsewhere(self):
        live = Contract("NIFTY", "20261229")
        self.reply = Reply(200, {"s": "ok", "candles": [[1796000000, 26000.0, 26001.0, 25999.0, 26000.5, 75, 900]]})
        self.assertEqual(self.fyers().fetch(self.ask(live, "NSE:NIFTY26DECFUT"))[live]["oi"].to_list(), [900])
        self.assertEqual(self.sent[0][1], "https://api-t1.fyers.in/data/history")
        self.assertEqual(self.sent[0][2]["params"]["oi_flag"], "1")

    def test_the_expiries_of_an_underlyings_futures(self):
        self.reply = Reply(200, {"s": "ok", "code": 200, "data": {"symbol": "GOLD", "expiry_dates": {"futures": ["2026-02-05", "2026-04-02"],
                                                                                                    "options": ["2026-01-27"]}}})
        self.assertEqual(self.fyers().expiries("MCX:GOLD27FEBFUT", date(2026, 1, 1), date(2026, 12, 24)), [date(2026, 2, 5), date(2026, 4, 2)])
        _, url, request = self.sent[0]
        self.assertEqual(url, "https://api-t1.fyers.in/data/history/fno/expired/expiry-dates")
        self.assertEqual(request["params"], {"symbol": "MCX:GOLD27FEBFUT", "date_format": "1", "range_from": "2026-01-01", "range_to": "2026-12-24"})
        self.reply = Reply(200, {"s": "ok", "code": 200, "data": None})
        with self.assertRaises(Failed):
            self.fyers().expiries("MCX:GOLD27FEBFUT", date(2026, 1, 1), date(2026, 12, 24))

    def test_an_index_has_no_open_interest(self):
        index = Contract("NIFTY")
        self.reply = Reply(200, {"s": "ok", "candles": [[1796000000, 26000.0, 26001.0, 25999.0, 26000.5, 0]]})
        self.assertNotIn("oi", self.fyers().fetch(self.ask(index, "NSE:NIFTY50-INDEX"))[index].columns)

    def test_no_data_is_an_answer(self):
        self.reply = Reply(200, {"s": "no_data", "candles": []})
        self.assertEqual(self.fyers().fetch(self.ask()), {})

    def test_errors_are_never_answers(self):
        for reply, error in ((Reply(429, {"s": "error", "code": -429, "message": "request limit reached"}), Limited),
                             (Reply(200, {"s": "error", "code": 429, "message": "request limit reached"}), Limited),
                             (Reply(401, {"s": "error", "code": -16, "message": "Could not authenticate"}), LoggedOut),
                             (Reply(200, {"s": "error", "code": -8, "message": "token expired"}), LoggedOut),
                             (Reply(503, "<html>busy</html>"), Failed),
                             (Reply(200, "<html>busy</html>"), Failed),
                             (Reply(422, {"s": "error", "code": -50, "message": "Invalid input"}), Failed),
                             (Reply(422, {"s": "error", "code": -300, "message": "Invalid symbol provided"}), Unknown),
                             (Reply(200, {"s": "ok"}), Failed),
                             (OSError("no network"), Failed)):
            self.reply = reply
            with self.subTest(getattr(reply, "text", reply)), self.assertRaises(error):
                self.fyers().fetch(self.ask())

    def test_without_a_token_of_today_it_is_logged_out_before_asking(self):
        with self.assertRaises(LoggedOut):
            self.fyers(now=NOW + 7200).fetch(self.ask())
        self.assertEqual(self.sent, [])


class LoggingIn(WithKeys):
    def test_the_pasted_address_gives_a_token_that_lasts_until_half_past_six(self):
        self.reply = Reply(200, {"s": "ok", "code": 200, "access_token": "NEW"})
        opened = []
        fyers = self.fyers(now=NOW + 7200, ask_user=lambda _: "https://trade.fyers.in/x?s=ok&code=200&auth_code=abc.d-e&state=x",
                           open_page=opened.append)
        with contextlib.redirect_stderr(io.StringIO()):
            fyers.login()
        self.assertIn("client_id=APP-100", opened[0])
        method, url, request = self.sent[0]
        self.assertEqual((method, url), ("POST", "https://api-t1.fyers.in/api/v3/validate-authcode"))
        self.assertEqual(request["json"]["code"], "abc.d-e")
        self.assertEqual(request["json"]["appIdHash"], "7aab19f11e565670fb7416374b76ad7446439cc25cdc21e5e893aa6f8df54d40")
        kept = json.loads((self.home / "token.json").read_text())
        self.assertEqual((kept["token"], kept["until"]), ("NEW", datetime(2026, 12, 26, 6, 30, tzinfo=IST).timestamp()))
        self.assertEqual((self.home / "token.json").stat().st_mode & 0o077, 0)

    def test_with_nobody_there_to_log_in_the_download_stops(self):
        with self.assertRaisesRegex(Stop, "login"):
            self.fyers(ask_user=None).login()

    def test_missing_keys_are_asked_for_by_name(self):
        (self.home / ".env").write_text("FYERS_APP_ID=\nFYERS_SECRET=\n")
        with self.assertRaisesRegex(Stop, "FYERS_APP_ID"):
            self.fyers()

    def test_a_bare_code_is_taken_too(self):
        self.assertEqual(code_in("  abc.def "), "abc.def")


if __name__ == "__main__":
    unittest.main()
