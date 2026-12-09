"""The analytics UI: a local HTTP server for the Solid app in ui/ and its JSON API.

Backtests and Monte Carlo analyses run one at a time on a worker thread; their
status lives in the store, which the UI polls.
"""

from __future__ import annotations

import gzip
import json
import queue
import shutil
import subprocess
import threading
import traceback
import webbrowser
from datetime import date
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from . import store
from .backtest import ROOT, available_strategies
from .cli import SCENARIOS, backtest, build_parser, cost_meta, montecarlo, prepare
from .report import (
    build_report,
    chart_payload,
    render_html,
    report_payload,
    series_columns,
    sparkline,
    trade_log_csv,
)
from .scenarios import FUTURES_SYMBOLS, OHLC_CHOICES

UI = ROOT / "ui"
DIST = Path(__file__).parent / "ui_dist"
# CLI options that write files instead of describing an analysis
FILE_OPTIONS = {"command", "output", "write", "chart", "trade_log"}
MONTECARLO_OPTIONS = {"paths", "block", "seed", "no_sensitivity"}
# files a finished backtest offers for download, and their content types
DOWNLOADS = {"report.html": "text/html; charset=utf-8", "trades.csv": "text/csv; charset=utf-8"}

jobs: queue.Queue[tuple[str, str]] = queue.Queue()
engine_busy = threading.Lock()  # one dune build or backtest at a time


def meta() -> dict:
    return {
        "scenarios": SCENARIOS,
        "symbols": FUTURES_SYMBOLS,
        "ohlc": OHLC_CHOICES,
        "strategies": available_strategies(),
        "costs": {
            "futures": {symbol: cost_meta("futures", symbol) for symbol in FUTURES_SYMBOLS},
            "spot": cost_meta("spot"),
            "synthetic": cost_meta("synthetic"),
            "extra": cost_meta("extra"),
        },
    }


def arguments(command: str, config: dict):
    """The CLI arguments a saved config stands for."""
    args = build_parser().parse_args([command])
    for key, value in config.items():
        if key in FILE_OPTIONS or not hasattr(args, key):
            raise ValueError(f"unknown setting {key!r}")
        if key.endswith("_date") and value:
            value = date.fromisoformat(value)
        setattr(args, key, value)
    return args


def with_defaults(config: dict, scenario) -> dict:
    """The config with the market defaults the scenario resolved spelled out,
    so the saved record names what actually ran ("synthetic close")."""
    if scenario.kind == "futures":
        return {**config, "symbol": scenario.symbol}
    if scenario.kind in OHLC_CHOICES:
        return {**config, "ohlc": scenario.ohlc}
    return config


def submit(config: dict) -> dict:
    args = arguments("report", config)
    if args.kind not in SCENARIOS:
        raise ValueError("choose a scenario")
    if args.strategy not in available_strategies():
        raise ValueError("choose a strategy")
    scenario, _ = prepare(args)  # validates the scenario and costs before queueing
    record = store.create(with_defaults(config, scenario))
    jobs.put((record["id"], "job"))
    return record


def submit_montecarlo(backtest_id: str, config: dict) -> dict:
    unknown = set(config) - MONTECARLO_OPTIONS
    if unknown:
        raise ValueError(f"unknown setting {sorted(unknown)[0]!r}")
    record = store.get(backtest_id)
    if record["job"]["status"] != "done":
        raise ValueError("the backtest has not finished")
    if store.is_active(record["montecarlo"]):
        raise ValueError("Monte Carlo is already queued")
    record = store.update(backtest_id, montecarlo={"config": config, **store.queued_job()})
    jobs.put((backtest_id, "montecarlo"))
    return record


def remove(backtest_id: str) -> None:
    record = store.get(backtest_id)
    if store.is_active(record["job"]) or store.is_active(record["montecarlo"]):
        raise ValueError("wait for the backtest's jobs to finish")
    store.delete(backtest_id)


def _save_downloads(backtest_id: str, result, content) -> None:
    store.save(backtest_id, "report.html", render_html(content, chart_payload(result)).encode())
    store.save(backtest_id, "trades.csv", trade_log_csv(result.trade_log).encode())


def _run_backtest(record: dict) -> None:
    args = arguments("report", record["config"])
    result = backtest(args, *prepare(args))
    content = build_report(result.performance)
    report = report_payload(content)
    store.save(record["id"], "report.json", store.encode(report))
    store.save(record["id"], "series.bin", series_columns(result))
    _save_downloads(record["id"], result, content)
    store.update(record["id"], summary=report["cards"], spark=sparkline(result.account.equity))


def _run_montecarlo(record: dict) -> None:
    args = arguments("montecarlo", {**record["config"], **record["montecarlo"]["config"]})
    _, payload = montecarlo(args, *prepare(args))
    store.save(record["id"], "montecarlo.json", store.encode(payload))


def download(backtest_id: str, filename: str) -> bytes:
    """A saved download. A backtest saved before downloads existed gets them
    built on first request, by running its config again."""
    try:
        return store.read(backtest_id, filename)
    except store.NotFound:
        record = store.get(backtest_id)  # NotFound again if the backtest is gone
        if record["job"]["status"] != "done":
            raise
        with engine_busy:
            args = arguments("report", record["config"])
            result = backtest(args, *prepare(args))
            _save_downloads(backtest_id, result, build_report(result.performance))
        return store.read(backtest_id, filename)


def _work() -> None:
    while True:
        backtest_id, key = jobs.get()
        try:
            record = store.update_job(backtest_id, key, status="running", started=store.now())
            with engine_busy:
                (_run_backtest if key == "job" else _run_montecarlo)(record)
        except store.NotFound:
            continue
        except Exception as exc:  # a failed job must not stop the worker
            traceback.print_exc()
            store.update_job(
                backtest_id, key, status="failed", error=str(exc) or type(exc).__name__,
                finished=store.now(),
            )
        else:
            store.update_job(backtest_id, key, status="done", finished=store.now())


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DIST), **kwargs)

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        path = urlsplit(self.path).path
        if path.startswith("/api/"):
            return self._api()
        if not (DIST / path.lstrip("/")).is_file():
            self.path = "/index.html"  # client-side routes
        super().do_GET()

    def _api(self) -> None:
        method = self.command
        route = tuple(urlsplit(self.path).path.strip("/").split("/")[1:])
        try:
            body = self._body() if method in ("POST", "PATCH") else None
            match method, route:
                case "GET", ("meta",):
                    self._json(meta())
                case "GET", ("backtests",):
                    self._json(store.records())
                case "POST", ("backtests",):
                    self._json(submit(body), HTTPStatus.CREATED)
                case "GET", ("backtests", backtest_id):
                    self._json(store.get(backtest_id))
                case "PATCH", ("backtests", backtest_id):
                    fields = {key: str(body[key]) for key in ("label", "note") if key in body}
                    self._json(store.update(backtest_id, **fields))
                case "DELETE", ("backtests", backtest_id):
                    remove(backtest_id)
                    self._json({})
                case "GET", ("backtests", backtest_id, ("report" | "montecarlo") as name):
                    self._send(HTTPStatus.OK, store.read(backtest_id, f"{name}.json"))
                case "GET", ("backtests", backtest_id, "series"):
                    self._send(HTTPStatus.OK, store.read(backtest_id, "series.bin"), "application/octet-stream")
                case "GET", ("backtests", backtest_id, filename) if filename in DOWNLOADS:
                    self._send(HTTPStatus.OK, download(backtest_id, filename), DOWNLOADS[filename])
                case "POST", ("backtests", backtest_id, "montecarlo"):
                    self._json(submit_montecarlo(backtest_id, body), HTTPStatus.ACCEPTED)
                case _:
                    self._error(HTTPStatus.NOT_FOUND, "no such endpoint")
        except store.NotFound as missing:
            self._error(HTTPStatus.NOT_FOUND, f"not found: {missing}")
        except (ValueError, json.JSONDecodeError) as exc:
            self._error(HTTPStatus.BAD_REQUEST, str(exc))

    do_POST = do_PATCH = do_DELETE = _api

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(body, dict):
            raise ValueError("expected a JSON object")
        return body

    def _json(self, data, status=HTTPStatus.OK) -> None:
        self._send(status, json.dumps(data, allow_nan=False).encode())

    def _error(self, status, message: str) -> None:
        self._json({"error": message}, status)

    def _send(self, status, payload: bytes, content_type="application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        # gzip shrinks JSON several times; float64 columns barely compress
        json_type = content_type == "application/json"
        if json_type and len(payload) > 1024 and "gzip" in self.headers.get("Accept-Encoding", ""):
            payload = gzip.compress(payload, compresslevel=1)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def build() -> None:
    """Build ui/ into DIST when any source is newer than the last build."""
    built = DIST / "index.html"
    sources = [
        path for path in UI.rglob("*") if path.is_file() and "node_modules" not in path.parts
    ]
    if built.exists() and all(path.stat().st_mtime <= built.stat().st_mtime for path in sources):
        return
    bun = shutil.which("bun") or str(Path.home() / ".bun" / "bin" / "bun")
    print("Building the analytics UI…", flush=True)
    for command in (["install"], ["run", "build"]):
        subprocess.run([bun, *command], cwd=UI, check=True)


def serve(port: int) -> None:
    build()
    store.interrupt_unfinished()
    threading.Thread(target=_work, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"AlphaStudio analytics: {url}  (Ctrl-C to stop)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
