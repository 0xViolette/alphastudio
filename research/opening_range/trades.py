"""Trade simulation. Stop orders are selected and sized before evaluating any intraday triggers."""

from dataclasses import dataclass

import numpy as np
import polars as pl
from polars import col as c

from research.opening_range.daily import WORK
from research.opening_range.tape import DEST

CAPITAL = 3_000_000.0


@dataclass(frozen=True)
class Setup:
    minutes: int = 5
    stop: int = 10
    picks: int = 20
    direction: str = "both"
    eligible: str = "futures"
    minrv: float = 1.0
    immediate: bool = False
    slip: float = 5.0
    liquidity: bool = False
    max_range: float = np.inf
    min_gap: float = -np.inf
    leverage: float = 1.0
    optimistic: bool = False
    cap_open: float = np.inf


def universe(end="2025-12-31", overnight=False):
    files = [p for p in DEST.glob("*.parquet") if p.name.startswith("late_") == overnight and p.stat().st_size > 500]
    frame = pl.scan_parquet(files).filter(c("date") <= pl.lit(end).str.to_date()).collect()
    if overnight:
        return frame
    listings = pl.read_parquet(WORK / "contracts.parquet")
    return (
        frame.with_columns(month=c("date").dt.truncate("1mo"))
        .join(listings, on=["month", "symbol"], how="left")
        .with_columns(fo=(c("date") <= c("expiry")).fill_null(False))
    )


def shortlist(data, rule):
    a = data.filter((c("window") == rule.minutes) & (c("price") > 100) & (c("atr") > 2) & (c("rvol") >= rule.minrv))
    if not rule.liquidity:
        a = a.filter(c("avgvol") >= 1e6)
    if rule.eligible == "futures":
        a = a.filter("fo")
    a = a.filter((c("range") <= rule.max_range) & (((c("price") - c("prev")) * c("side") / c("atr")) >= rule.min_gap))
    if rule.direction == "long":
        a = a.filter(c("side") == 1)
    if rule.direction == "short":
        a = a.filter(c("side") == -1)
    return (
        a.sort(["date", "rvol", "symbol"], descending=[False, True, False])
        .with_columns(rank=c("symbol").cum_count().over("date"))
        .filter(c("rank") <= rule.picks)
    )


def costs(buy, sell, delivery=False):
    """NSE fees, SEBI, GST, stamp duty, STT and brokerage. One child order each way."""
    brokerage = 40.0 if delivery else np.minimum(0.0003 * buy, 20.0) + np.minimum(0.0003 * sell, 20.0)
    fees = (0.0000317 * (buy + sell) + brokerage) * 1.18
    if delivery:
        return fees + 0.001 * (buy + sell) + 0.00015 * buy + 15.34
    return fees + 0.00025 * sell + 0.00003 * buy


def ledger(t, price, end, size, direction, slip, delivery=False):
    raw = direction * (end - price) * size
    friction = (end + price) * size * slip / 10000
    buy = np.where(direction > 0, price, end) * size * (1 + slip / 10000)
    sell = np.where(direction > 0, end, price) * size * (1 - slip / 10000)
    charge = costs(buy, sell, delivery)
    return t.with_columns(
        qty=pl.Series(size.astype(np.int64)),
        notional=pl.Series(size * price),
        gross=pl.Series(raw),
        fees=pl.Series(charge),
        slippage=pl.Series(friction),
        net=pl.Series(raw - charge - friction),
        buy_or_sell=pl.Series(price),
        cover_or_sell=pl.Series(end),
    )


def simulate(data, rule=Setup()):
    if rule.immediate and (rule.minutes, rule.stop) != (5, 10):
        raise ValueError("Immediate variant available for the five-minute 10% stop only")
    a = shortlist(data, rule)
    suffix = "_now" if rule.immediate else ""
    t = a.filter((c("enter" + suffix) >= 0) & c("entry" + suffix).is_finite())
    entry = t["entry" + suffix].to_numpy()
    end = t["exit" + str(rule.stop) + suffix if rule.stop else "flat"].to_numpy()
    if rule.optimistic:
        end = t["optimistic" + str(rule.stop)].to_numpy()
    side = t["side"].to_numpy()
    slot = CAPITAL / rule.picks
    units = slot * rule.leverage / t["trigger"].to_numpy()
    units = np.minimum(units, t["openvol"].to_numpy() * rule.cap_open)
    if rule.stop:
        units = np.minimum(units, slot * 0.01 / (rule.stop * 0.01 * t["atr"].to_numpy()))
    return ledger(t, entry, end, np.floor(units), side, rule.slip).filter(c("qty") > 0)
