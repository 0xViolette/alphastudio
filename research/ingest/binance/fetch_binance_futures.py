import argparse
import csv
import time
from datetime import UTC, datetime
from pathlib import Path

from binance_common.configuration import ConfigurationRestAPI
from binance_sdk_derivatives_trading_usds_futures import (
    DerivativesTradingUsdsFutures,
)
from binance_sdk_derivatives_trading_usds_futures.rest_api.models import (
    KlineCandlestickDataIntervalEnum,
)

INTERVAL_MS = 30 * 60 * 1000
PAGE_SIZE = 1500
HEADER = ["Date", "Time", "Open", "High", "Low", "Close"]
DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "raw"


def parse_symbol(value: str) -> str:
    symbol = value.upper().replace("/", "")
    if symbol not in {"BTCUSDT", "ETHUSDT"}:
        raise argparse.ArgumentTypeError("choose BTCUSDT or ETHUSDT")
    return symbol


def csv_timestamp(row: list[str]) -> int:
    dt = datetime.strptime(f"{row[0]} {row[1]}", "%d/%m/%Y %H%M").replace(
        tzinfo=UTC
    )
    return int(dt.timestamp() * 1000)


def last_saved_open_time(path: Path) -> int | None:
    if not path.exists() or path.stat().st_size == 0:
        return None

    with path.open(newline="", encoding="utf-8") as file:
        reader = csv.reader(file)
        if next(reader, None) != HEADER:
            raise ValueError(f"Unexpected CSV header in {path}")

        last_row = None
        for line_number, row in enumerate(reader, start=2):
            if len(row) != 7:
                raise ValueError(f"Invalid candle at {path}:{line_number}")
            last_row = row

    return csv_timestamp(last_row) if last_row else None


def csv_row(kline: list) -> list[str | int]:
    opened = datetime.fromtimestamp(kline[0] // 1000, tz=UTC)
    return [
        opened.strftime("%d/%m/%Y"),
        opened.strftime("%H%M"),
        kline[1],
        kline[2],
        kline[3],
        kline[4],
        kline[5],
    ]


def download(symbol: str, output: Path) -> None:
    last_saved = last_saved_open_time(output)
    next_open = last_saved + INTERVAL_MS if last_saved is not None else 0

    now_ms = time.time_ns() // 1_000_000
    current_open = now_ms - now_ms % INTERVAL_MS
    last_closed_open = current_open - INTERVAL_MS
    if next_open > last_closed_open:
        print(f"{symbol}: already up to date ({output})")
        return

    client = DerivativesTradingUsdsFutures(
        config_rest_api=ConfigurationRestAPI(
            timeout=10_000,
            retries=5,
            backoff=1_000,
        )
    )

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("a", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        if output.stat().st_size == 0:
            writer.writerow(HEADER)

        total = 0
        while next_open <= last_closed_open:
            response = client.rest_api.kline_candlestick_data(
                symbol=symbol,
                interval=KlineCandlestickDataIntervalEnum.INTERVAL_30m,
                start_time=next_open,
                end_time=current_open - 1,
                limit=PAGE_SIZE,
            )
            candles = response.data()
            if not candles:
                break

            writer.writerows(csv_row(kline) for kline in candles)
            file.flush()
            total += len(candles)
            last_open = candles[-1][0]
            print(
                f"{symbol}: saved {total:,} new candles through "
                f"{datetime.fromtimestamp(last_open // 1000, tz=UTC):%Y-%m-%d %H:%M} UTC"
            )

            if len(candles) < PAGE_SIZE:
                break
            next_open = last_open + INTERVAL_MS

    print(f"{symbol}: added {total:,} candles to {output}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download Binance USD-M Futures 30-minute candles."
    )
    parser.add_argument("symbol", type=parse_symbol, help="BTCUSDT or ETHUSDT")
    parser.add_argument("--output", type=Path, help="destination CSV path")
    args = parser.parse_args()

    output = args.output or DATA_DIR / f"{args.symbol}_30m_futures.csv"
    try:
        download(args.symbol, output)
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")


if __name__ == "__main__":
    main()
