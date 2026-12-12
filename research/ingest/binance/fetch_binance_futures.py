"""Binance USD-M futures 30-minute candles into the market store, binance/<symbol>/30m: from the last one there
to the last one closed.

Usage: uv run python research/ingest/binance/fetch_binance_futures.py BTCUSDT|ETHUSDT"""

import argparse
import time
from datetime import UTC, datetime

import polars as pl
from binance_common.configuration import ConfigurationRestAPI
from binance_sdk_derivatives_trading_usds_futures import (
    DerivativesTradingUsdsFutures,
)
from binance_sdk_derivatives_trading_usds_futures.rest_api.models import (
    KlineCandlestickDataIntervalEnum,
)

from market import store

INTERVAL = 30 * 60  # seconds
PAGE_SIZE = 1500


def source(symbol: str) -> dict[str, str]:
    return {
        "what": f"{symbol} USD-M futures 30-minute candles",
        "from": "Binance (research/ingest/binance)",
        "time": "candle open, UTC",
        "volume": "in the base asset",
    }


def parse_symbol(value: str) -> str:
    symbol = value.upper().replace("/", "")
    if symbol not in {"BTCUSDT", "ETHUSDT"}:
        raise argparse.ArgumentTypeError("choose BTCUSDT or ETHUSDT")
    return symbol


def candles(klines: list[list]) -> pl.DataFrame:
    rows = [(k[0] // 1000, *(float(value) for value in k[1:6])) for k in klines]
    return pl.DataFrame(rows, schema=store.CANDLES, orient="row")


def download(symbol: str) -> None:
    path = store.folder("binance", symbol.lower(), "30m", source(symbol)) / "candles.parquet"
    saved = pl.read_parquet(path) if path.exists() else pl.DataFrame(schema=store.CANDLES)
    had = saved.height
    now = int(time.time())
    open_now = now - now % INTERVAL  # the candle still open, left for next time
    client = DerivativesTradingUsdsFutures(
        config_rest_api=ConfigurationRestAPI(timeout=10_000, retries=5, backoff=1_000)
    )
    while (start := saved["time"][-1] + INTERVAL if saved.height else 0) < open_now:
        klines = client.rest_api.kline_candlestick_data(
            symbol=symbol,
            interval=KlineCandlestickDataIntervalEnum.INTERVAL_30m,
            start_time=start * 1000,
            end_time=open_now * 1000 - 1,
            limit=PAGE_SIZE,
        ).data()
        if not klines:
            break
        saved = pl.concat([saved, candles(klines)])
        store.write(saved, path)
        print(f"{symbol}: through {datetime.fromtimestamp(saved['time'][-1], tz=UTC):%Y-%m-%d %H:%M} UTC")
    print(f"{symbol}: {saved.height - had:,} new candles in {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download Binance USD-M Futures 30-minute candles.")
    parser.add_argument("symbol", type=parse_symbol, help="BTCUSDT or ETHUSDT")
    download(parser.parse_args().symbol)
