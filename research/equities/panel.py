"""The raw daily files as clean arrays: one row a trading day, one column a company, vanished companies included.

A day's return is kept in two parts, from the last close to the day's average price and from there to the close,
because trades happen at the average price: old holdings earn the first part, new ones the second."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import date

import numpy as np
import polars as pl

from analytics import cache
from research.equities import sectors
from research.equities.fetch import EQUITIES

MOCK_SESSIONS = [date(2010, 5, 16), date(2012, 11, 11)]
# Renames whose first price differs a little from the last one, so the price rule in `renames` cannot see them.
RENAMED = {"HINDMOTOR": "HINDMOTORS", "SIMPLEXCON": "SIMPLEXINF", "WYETHLEDE": "WYETH"}
NOT_RENAMED = ["IGFLFERT"]  # its last close, Rs 260, happens to be the issue price of KKCL
# Down a lot in their last year, but ended in a merger or a new name: sold at the last price, not written to zero.
MERGED = ["ALBK", "ANDHRABANK", "CORPBANK", "NIPPONDENR", "ORIENTBANK", "PUNJABTRAC", "SYNDIBANK", "UNITEDBNK", "UNIWESTBNK"]
PERCENT_DIVIDEND = 0.012  # of the price: dividends stated as % of an unknown face value, nearly all before 2010
LIMIT = 0.205  # an opening gap beyond the exchange's 20% daily limit is a corporate action, not a loss
RELISTED = 0.5  # and one above this is a cut in capital, usually after a suspension, not a gain
FAILED = 0.4  # a company that ends below this share of its one-year high is written to zero
KEPT = 600  # companies ever among this many most traded are kept
FLOOR = 1e7  # rupees a day: the least a share must trade to be eligible


@dataclass(frozen=True, slots=True)
class Panel:
    days: np.ndarray  # D trading days
    keys: np.ndarray  # N companies, by their latest symbol
    to_trade: np.ndarray  # D x N: total return from the last close to the day's average price; -1 when written off
    after: np.ndarray  # D x N: and from there to the close
    value: np.ndarray  # D x N: rupees traded
    price: np.ndarray  # D x N: close in the rupees of the day, the last one on days without a trade
    adjust: np.ndarray  # D x N: price / adjust compares across splits
    can_trade: np.ndarray  # D x N: it traded, and was not locked at one price
    normal: np.ndarray  # D x N: in the ordinary EQ series
    first: np.ndarray  # N: index of its first day
    last: np.ndarray  # N: and of its last
    label: np.ndarray  # N: sector in the archived index lists, -1 if in none

    @property
    def total(self) -> np.ndarray:
        """Total return index, 1 at the first close; blank before listing."""
        growth = np.nancumprod((1 + self.to_trade) * (1 + self.after), axis=0)
        growth[np.arange(len(self.days))[:, None] < self.first] = np.nan
        return growth

    def until(self, day: str) -> Panel:
        """Only what was known at the close of [day]."""
        n = int(np.searchsorted(self.days, np.datetime64(day), side="right"))
        cut = {name: a[:n] if a.ndim == 2 else a for name, a in asdict(self).items()}
        return Panel(**cut | {"days": self.days[:n], "last": np.minimum(self.last, n - 1)}).only(self.first < n)

    def only(self, companies: np.ndarray) -> Panel:
        """The [companies] marked true."""
        return Panel(self.days, **{name: a[..., companies] for name, a in asdict(self).items() if name != "days"})

    def all_written_off(self) -> Panel:
        """The harshest view of vanished companies: every one ends worthless."""
        gone = np.flatnonzero(self.last < len(self.days) - 1)
        to_trade = self.to_trade.copy()
        to_trade[self.last[gone] + 1, gone] = -1
        return replace(self, to_trade=to_trade)


def renames(candles: pl.DataFrame) -> dict[str, str]:
    """Old key to latest key, for companies the files split in two at a new symbol. The exchange prints the old
    symbol's last close as the new one's previous close, so a pair that matches to the paisa, only once, is one
    company."""
    days = candles.select(pl.col("date").unique().sort()).with_row_index("n")
    span = candles.join(days, on="date").sort("key", "n").group_by("key").agg(
        first=pl.col("n").first().cast(pl.Int64), last=pl.col("n").last().cast(pl.Int64),
        before=pl.col("prev_close").first(), after=pl.col("close").last())
    paise = lambda column: (pl.col(column) * 100).round().cast(pl.Int64)  # noqa: E731
    ended = span.filter(pl.col("last") < days.height - 1, ~pl.col("key").is_in(NOT_RENAMED)).select("last", old="key", at=paise("after"))
    began = span.filter(pl.col("first") > 0).drop_nulls("before").select("first", new="key", at=paise("before"))
    pairs = ended.join(began, on="at").filter(pl.col("old") != pl.col("new"),
                                              (pl.col("first") - pl.col("last")).is_between(1, 15))
    pairs = pairs.filter(pl.len().over("old") == 1, pl.len().over("new") == 1)
    known = set(span["key"])
    latest = dict(pairs.select("old", "new").iter_rows()) | {o: n for o, n in RENAMED.items() if {o, n} <= known}
    for old in latest:
        while latest[old] in latest:
            latest[old] = latest[latest[old]]
    return latest


def joined(candles: pl.DataFrame, latest: dict[str, str]) -> pl.DataFrame:
    """[candles] under the latest key, with an old symbol's split factor carried on from the new one's first day."""
    c = candles.with_columns(company=pl.col("key").replace(latest)).sort("company", "date")
    start = (c.group_by("company", "key", maintain_order=True).agg(pl.col("adj_factor").first())
             .with_columns(later=pl.col("adj_factor").shift(-1, fill_value=1.0).over("company"))
             .with_columns(later=pl.col("later").cum_prod(reverse=True).over("company")))
    return (c.join(start.select("company", "key", "later"), on=["company", "key"], maintain_order="left")
            .with_columns(adj_factor=pl.col("adj_factor") * pl.col("later")).drop("key", "later")
            .rename({"company": "key"}))


def daily_returns(candles: pl.DataFrame, actions: pl.DataFrame) -> pl.DataFrame:
    """[candles], sorted by key and date, with `to_trade` and `after`: the day's return in its two parts, dividends
    included. On the day of a spin-off or an unlisted corporate action the first part is nil: the holder is assumed
    to have been given fair value for what left the price."""
    dated = actions.with_columns(date=pl.col("ex_date").cast(pl.String).str.slice(0, 10).str.to_date())
    dividends = dated.filter(pl.col("type") == "DIVIDEND").group_by("key", "date").agg(
        paid=pl.col("amount").sum(), percent=pl.col("purpose").str.contains("%").any())
    schemes = dated.filter(pl.col("type") == "SCHEME").select("key", "date", scheme=True).unique()
    past = pl.col("close").shift(1).over("key")
    return (
        candles.join(dividends, on=["key", "date"], how="left", maintain_order="left")
        .join(schemes, on=["key", "date"], how="left", maintain_order="left")
        .with_columns(average=pl.col("turnover") / pl.col("volume"), past=past,
                      shares=pl.col("adj_factor").shift(1).over("key") / pl.col("adj_factor"))
        .with_columns(gap=pl.col("open") * pl.col("shares") / pl.col("past") - 1,
                      paid=pl.when("percent").then(PERCENT_DIVIDEND).otherwise(pl.col("paid") / pl.col("past")).fill_null(0))
        # a payout over 15% of the price is believed only if the price fell by at least half of it
        .with_columns(paid=pl.when((pl.col("paid") > 0.15) & (pl.col("gap") > -pl.col("paid") / 2)).then(0.0).otherwise("paid"))
        .with_columns(gap=pl.col("gap") + pl.col("paid"))
        .with_columns(action=(pl.col("scheme").fill_null(False) & (pl.col("gap") < -0.02)) | (pl.col("gap") < -LIMIT)
                      | (pl.col("gap") > RELISTED))
        .with_columns(to_trade=pl.when("action").then(0.0).otherwise(
            pl.col("average") * pl.col("shares") / pl.col("past") - 1 + pl.col("paid")).fill_null(0.0),
            after=pl.col("close") / pl.col("average") - 1)
        .drop("past", "shares", "percent", "scheme", "average"))


def ever_eligible(candles: pl.DataFrame) -> pl.Series:
    """Companies that were ever among the [KEPT] most traded of a month and traded [FLOOR] a day."""
    month = candles.group_by("key", month=pl.col("date").dt.truncate("1mo")).agg(pl.col("turnover").median(), pl.len())
    return month.filter(pl.col("len") >= 10, pl.col("turnover") >= FLOOR).filter(
        pl.col("turnover").rank("ordinal", descending=True).over("month") <= KEPT)["key"].unique()


def shares_only(symbols: pl.DataFrame) -> pl.Series:
    """Companies on the main board: no funds (ISIN INF...), no shares with different voting rights (IN9...)."""
    fund = pl.col("key").str.contains(r"BEES|GOLD.*ETF|LIQUID|^SETF|^IVZIN|NIFTY")
    return symbols.filter(~pl.col("is_sme"), pl.col("isin").fill_null("INE").str.starts_with("INE"), ~fund)["key"]


def build() -> Panel:
    folder = EQUITIES / "1d"
    wanted = shares_only(pl.read_parquet(folder / "symbols.parquet"))
    candles = pl.read_parquet(folder / "candles.parquet", columns=[
        "date", "key", "symbol", "series", "open", "high", "low", "close", "prev_close", "volume", "turnover", "adj_factor"])
    candles = candles.filter(pl.col("key").is_in(wanted.implode()), ~pl.col("date").is_in(MOCK_SESSIONS))
    if (recent := folder / "recent.parquet").exists():  # from Nubra, after the database ends
        candles = continued(candles, pl.read_parquet(recent))
    latest = renames(candles)
    symbols = candles.select(pl.col("symbol").cast(pl.String), pl.col("key").replace(latest)).unique()
    actions = pl.read_parquet(folder / "actions.parquet").with_columns(pl.col("key").replace(latest))
    candles = joined(candles.drop("prev_close", "symbol"), latest)
    candles = candles.filter(pl.col("key").is_in(ever_eligible(candles).implode()))
    lists = pl.read_parquet(folder / "nifty500_lists.parquet")
    return arrays(daily_returns(candles, actions), lambda keys: sectors.labels(lists, symbols, keys))


def continued(candles: pl.DataFrame, recent: pl.DataFrame) -> pl.DataFrame:
    """[candles] carried on with [recent] rows, which start a few days before it ends. Nubra's prices are adjusted
    for splits as of today, so a split since then shows as a ratio on the common days."""
    end = candles["date"].max()
    ratio = (candles.join(recent.select("key", "date", new="close"), on=["key", "date"])
             .group_by("key").agg(later=(pl.col("close") / pl.col("adj_factor") / pl.col("new")).median()))
    ratio = ratio.with_columns(later=pl.when((pl.col("later") - 1).abs() < 0.02).then(1.0).otherwise("later"))
    old = candles.join(ratio, on="key", how="left", maintain_order="left").with_columns(
        adj_factor=pl.col("adj_factor") * pl.col("later").fill_null(1.0)).drop("later")
    new = recent.filter(pl.col("date") > end, pl.col("key").is_in(candles["key"].unique().implode()))
    new = new.with_columns(series=pl.lit("EQ").cast(old.schema["series"]), symbol=pl.lit(None, old.schema["symbol"]), prev_close=pl.lit(None, pl.Float64),
                           adj_factor=1.0, volume=pl.col("volume").cast(old.schema["volume"]))
    return pl.concat([old, new.select(old.columns)]).sort("key", "date")


def arrays(frame: pl.DataFrame, labels) -> Panel:
    days, keys = frame["date"].unique().sort(), frame["key"].unique().sort()
    d = frame.select(pl.col("date").replace_strict(days, np.arange(len(days)), return_dtype=pl.Int64)).to_series().to_numpy()
    k = frame.select(pl.col("key").replace_strict(keys, np.arange(len(keys)), return_dtype=pl.Int64)).to_series().to_numpy()

    def wide(values, empty=0.0, kind=np.float32):
        out = np.full((len(days), len(keys)), empty, kind)
        out[d, k] = values
        return out

    traded = wide(True, False, bool)
    first, last = traded.argmax(0), len(days) - 1 - traded[::-1].argmax(0)
    latest = np.maximum.accumulate(np.where(traded, np.arange(len(days))[:, None], 0), axis=0)
    price, adjust = (np.take_along_axis(wide(frame[name], np.nan), latest, axis=0) for name in ("close", "adj_factor"))
    comparable = price / adjust
    high = np.array([np.nanmax(comparable[max(0, e - 252):e + 1, i]) for i, e in enumerate(last)])
    failed = (last < len(days) - 10) & (comparable[last, np.arange(len(keys))] < FAILED * high)
    failed &= ~keys.is_in(MERGED).to_numpy()
    to_trade = wide(frame["to_trade"])
    to_trade[last[failed] + 1, failed] = -1
    unlocked = (frame["high"] > frame["low"]).to_numpy()
    return Panel(days.to_numpy().astype("datetime64[D]"), keys.to_numpy().astype(str), to_trade,
                 wide(frame["after"]), wide(frame["turnover"]), price, adjust, wide(unlocked, False, bool),
                 wide((frame["series"] == "EQ").to_numpy(), False, bool), first, last,
                 labels(keys.to_list()))


def stamp() -> str:
    """Changes with the raw files and with this module."""
    return cache.key(*map(cache.file_signature, [*sorted((EQUITIES / "1d").glob("*.parquet")), __file__]))


def on_disk(name: str, stamp: str, build: Callable[[], dict[str, np.ndarray]]) -> dict[str, np.ndarray]:
    """The arrays of [build], made once for each [stamp]. They stay on disk, so processes side by side share them."""
    folder = cache.root() / "equities" / name
    mark = folder / "stamp"
    if not mark.exists() or mark.read_text() != stamp:
        folder.mkdir(parents=True, exist_ok=True)
        mark.unlink(missing_ok=True)
        for key, array in build().items():
            np.save(folder / f"{key}.npy", array)
        mark.write_text(stamp)
    return {file.stem: np.asarray(np.load(file, mmap_mode="r")) for file in folder.glob("*.npy")}


def load() -> Panel:
    return Panel(**on_disk("panel", stamp(), lambda: asdict(build())))
