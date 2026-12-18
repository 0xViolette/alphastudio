import json
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from analytics import server, store

CONFIG = {"kind": "futures", "symbol": "btcusdt", "strategy": "chandelier"}


def fake_backtest(record):
    store.save(record["id"], "report.json", store.encode({"cards": []}))
    store.save(record["id"], "series.bin", b"RHEOCOL1")
    store.save(record["id"], "report.html", b"<!doctype html>")
    store.save(record["id"], "trades.csv", b"timestamp,action\r\n")
    store.update(record["id"], summary=[{"label": "CAGR", "value": "+1%"}])


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        threading.Thread(target=server._work, daemon=True).start()

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for patcher in (
            patch.object(store, "DIRECTORY", Path(directory.name)),
            patch.object(server, "_run_backtest", fake_backtest),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def call(self, method, path, body=None):
        request = Request(
            f"http://127.0.0.1:{self.http.server_port}/api/{path}",
            method=method,
            data=None if body is None else json.dumps(body).encode(),
        )
        try:
            with urlopen(request) as response:
                return response.status, json.loads(response.read())
        except HTTPError as error:
            return error.code, json.loads(error.read())

    def wait_for(self, backtest_id, key="job"):
        for _ in range(200):
            record = self.call("GET", f"backtests/{backtest_id}")[1]
            if not store.is_active(record[key]):
                return record
            time.sleep(0.01)
        self.fail("job did not finish")

    def test_backtest_lifecycle(self):
        status, record = self.call("POST", "backtests", CONFIG)
        self.assertEqual((status, record["job"]["status"]), (201, "queued"))
        backtest_id = record["id"]

        record = self.wait_for(backtest_id)
        self.assertEqual(record["job"]["status"], "done")
        self.assertEqual(record["summary"][0]["label"], "CAGR")
        self.assertEqual(self.call("GET", f"backtests/{backtest_id}/report"), (200, {"cards": []}))
        with urlopen(f"http://127.0.0.1:{self.http.server_port}/api/backtests/{backtest_id}/series") as response:
            self.assertEqual((response.headers["Content-Type"], response.read()), ("application/octet-stream", b"RHEOCOL1"))
        self.assertEqual([r["id"] for r in self.call("GET", "backtests")[1]], [backtest_id])
        for name, content_type, content in (
            ("report.html", "text/html; charset=utf-8", b"<!doctype html>"),
            ("trades.csv", "text/csv; charset=utf-8", b"timestamp,action\r\n"),
        ):
            with urlopen(f"http://127.0.0.1:{self.http.server_port}/api/backtests/{backtest_id}/{name}") as response:
                self.assertEqual((response.headers["Content-Type"], response.read()), (content_type, content))

        status, record = self.call("PATCH", f"backtests/{backtest_id}", {"label": "T-1 roll", "note": "n"})
        self.assertEqual((status, record["label"], record["note"]), (200, "T-1 roll", "n"))

        self.assertEqual(self.call("DELETE", f"backtests/{backtest_id}")[0], 200)
        self.assertEqual(self.call("GET", f"backtests/{backtest_id}")[0], 404)

    def test_downloads_missing_from_an_older_backtest_are_built_on_request(self):
        record = store.create(CONFIG)
        store.update_job(record["id"], "job", status="done")

        def rebuilt(backtest_id, result, content):
            store.save(backtest_id, "trades.csv", b"timestamp,action\r\n")

        with (
            patch.object(server, "backtest"),
            patch.object(server, "build_report"),
            patch.object(server, "_save_downloads", rebuilt),
        ):
            url = f"http://127.0.0.1:{self.http.server_port}/api/backtests/{record['id']}/trades.csv"
            with urlopen(url) as response:
                self.assertEqual(response.read(), b"timestamp,action\r\n")

    def test_saved_config_names_the_default_market(self):
        record = self.call("POST", "backtests", {"kind": "synthetic", "strategy": "chandelier"})[1]
        self.assertEqual(record["config"]["ohlc"], "extrema")
        record = self.call("POST", "backtests", {"kind": "futures", "strategy": "chandelier"})[1]
        self.assertEqual(record["config"]["symbol"], "nifty")
        record = self.call("POST", "backtests", {"kind": "spot-1m", "strategy": "mean_revert"})[1]
        self.assertNotIn("ohlc", record["config"])

    def test_failed_job_keeps_its_error(self):
        def boom(record):
            raise ValueError("no fills found")

        with patch.object(server, "_run_backtest", boom):
            backtest_id = self.call("POST", "backtests", CONFIG)[1]["id"]
            record = self.wait_for(backtest_id)
        self.assertEqual((record["job"]["status"], record["job"]["error"]), ("failed", "no fills found"))

    def test_invalid_requests_are_rejected(self):
        self.assertEqual(self.call("POST", "backtests", {**CONFIG, "output": "x.html"}), (400, {"error": "unknown setting 'output'"}))
        self.assertEqual(self.call("POST", "backtests", {**CONFIG, "strategy": "nope"})[0], 400)
        self.assertEqual(self.call("POST", "backtests", {**CONFIG, "symbol": "doge"})[0], 400)
        self.assertEqual(self.call("POST", "backtests", {**CONFIG, "lot_size": "abc"}), (400, {"error": "lot_size must be a number"}))
        self.assertEqual(self.call("GET", "backtests/../../etc")[0], 404)
        self.assertEqual(self.call("GET", "nothing")[0], 404)

    def test_montecarlo_needs_a_finished_backtest(self):
        record = store.create(CONFIG)
        status, body = self.call("POST", f"backtests/{record['id']}/montecarlo", {"paths": 100})
        self.assertEqual((status, body["error"]), (400, "the backtest has not finished"))
        status, body = self.call("POST", f"backtests/{record['id']}/montecarlo", {"output": "x"})
        self.assertEqual((status, body["error"]), (400, "unknown setting 'output'"))

    def test_the_browser_asks_again_for_the_app_so_a_new_build_shows(self):
        with tempfile.TemporaryDirectory() as dist, patch.object(server, "DIST", Path(dist)):
            (Path(dist) / "index.html").write_text("<!doctype html>")
            for path in ("", "live/chandelier/run"):
                with urlopen(f"http://127.0.0.1:{self.http.server_port}/{path}") as response:
                    self.assertEqual((response.headers["Cache-Control"], response.read()), ("no-cache", b"<!doctype html>"))

    def test_the_browser_keeps_built_files_whose_names_change_with_each_build(self):
        with tempfile.TemporaryDirectory() as dist, patch.object(server, "DIST", Path(dist)):
            (Path(dist) / "index.html").write_text("<!doctype html>")
            (Path(dist) / "assets").mkdir()
            (Path(dist) / "assets" / "index-a1b2.js").write_text("")
            with urlopen(f"http://127.0.0.1:{self.http.server_port}/assets/index-a1b2.js") as response:
                self.assertEqual(response.headers["Cache-Control"], "public, max-age=31536000, immutable")
            # one that is gone, from an older build, is the app again: asked for afresh
            with urlopen(f"http://127.0.0.1:{self.http.server_port}/assets/index-gone.js") as response:
                self.assertEqual(response.headers["Cache-Control"], "no-cache")

    def test_unfinished_jobs_are_interrupted_on_startup(self):
        record = store.create(CONFIG)
        store.interrupt_unfinished()
        self.assertEqual(store.get(record["id"])["job"]["error"], "interrupted")


if __name__ == "__main__":
    unittest.main()
