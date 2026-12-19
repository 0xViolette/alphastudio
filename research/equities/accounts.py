"""Company accounts as they were known on each day, and the signals made from them.

Nubra gives no publication dates. A year's accounts are used from the first day of the fourth month after it ends (1
July for March; the law allows 60 days) and a quarter's 60 days after it ends (the law allows 45). Nothing is used for
longer than [STALE] days after that."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import polars as pl

from analytics import cache
from research.equities import facts as known
from research.equities import sectors
from research.equities.fetch import EQUITIES
from research.equities.panel import on_disk
from research.equities.signals import percentile

STATEMENTS = EQUITIES / "accounts" / "statements.parquet"
STALE = {"annual": 400, "quarterly": 130}  # days: a little over the time to the next one
LINES = {
    "sales": "Total Income", "costs": "Operating Expenses", "interest": "Interest Expended",
    "operating": "Operating Profit", "before_tax": "Profit Before Tax", "depreciation": "Depreciation and Amortisation",
    "profit": "Net Profit", "eps": "EPS", "assets": "Assets", "equity": "Shareholders Funds", "debt": "Borrowings",
    "block": "Net Block", "building": "Capital Work in Progress", "cash": "Cash & Bank Balances",
    "cash_earned": "Cash From Operating Activities"}
NEEDED = {"annual": ["profit", "equity"], "quarterly": ["profit", "sales"]}

QUALITY_LINES = ["return on equity", "return on capital", "operating profit over assets", "little debt",
                 "steady return on equity", "profit backed by cash"]
VALUE_LINES = ["earnings yield", "book yield", "free cash flow yield", "EBITDA over enterprise value"]
GROWTH_LINES = ["profit growth", "margin growth", "faster sales growth"]


def wide(statements: pl.DataFrame, period: str) -> pl.DataFrame:
    """One row per company, basis and period end with the lines in [LINES], sorted in time."""
    rows = statements.filter(pl.col("period") == period, pl.col("label").cast(pl.String).is_in(list(LINES.values())))
    names = {label: name for name, label in LINES.items()}
    table = rows.with_columns(pl.col("label").cast(pl.String).replace_strict(names), pl.col("basis").cast(pl.String)).pivot(
        "label", index=["key", "basis", "ending"], values="value", aggregate_function="first")
    missing = [pl.lit(None, pl.Float64).alias(name) for name in LINES if name not in table.columns]
    table = table.with_columns(*missing, end=(pl.col("ending") + "01").str.to_date("%Y%m%d").dt.month_end())
    return table.drop_nulls(NEEDED[period]).sort("key", "basis", "end")


def ago(column: str, periods: int, days: int) -> pl.Expr:
    """[column] [periods] rows earlier, blank unless that row ended about [days] days earlier."""
    group = ["key", "basis"]
    right = ((pl.col("end") - pl.col("end").shift(periods).over(group)).dt.total_days() - days).abs() <= 45
    return pl.when(right).then(pl.col(column).shift(periods).over(group))


def yearly(table: pl.DataFrame) -> pl.DataFrame:
    """What each year's accounts say. Money is in paise; shares outstanding come from profit over earnings a share."""
    before = {name: ago(name, 1, 365) for name in ("profit", "equity", "sales", "block", "building", "roe", "margin", "growth")}
    lender = pl.col("financial")
    table = table.with_columns(roe=pl.col("profit") / pl.when(pl.col("equity") > 0).then("equity"),
                               margin=1 - pl.col("costs") / pl.when(pl.col("sales") > 0).then("sales"),
                               debt=pl.col("debt").fill_null(0))
    table = table.with_columns(growth=pl.col("sales") / pl.when(before["sales"] > 0).then(before["sales"]) - 1)
    capital, own = pl.col("equity") + pl.col("debt"), pl.when(pl.col("equity") > 0).then("equity")
    spent = (pl.col("block") + pl.col("building").fill_null(0) - before["block"] - before["building"].fill_null(0)
             + pl.col("depreciation"))
    steady = pl.col("roe").rolling_std(5, min_samples=3).over("key", "basis")
    return table.with_columns(**{
        "return on equity": pl.col("roe"),
        "return on capital": pl.when(~lender & (capital > 0)).then((pl.col("before_tax") + pl.col("interest").fill_null(0)) / capital),
        "operating profit over assets": pl.when(~lender).then(pl.col("operating") / pl.col("assets")),
        "little debt": pl.when(~lender).then(-pl.col("debt") / own),
        "steady return on equity": -steady,
        "profit backed by cash": pl.when(~lender).then((pl.col("cash_earned") - pl.col("profit")) / pl.col("assets")),
        "profit growth": (pl.col("profit") - before["profit"]) / pl.when(before["equity"] > 0).then(before["equity"]),
        "margin growth": pl.col("margin") - before["margin"],
        "faster sales growth": pl.col("growth") - before["growth"],
        "shares": pl.when(pl.col("eps").abs() >= 50).then(pl.col("profit") / pl.col("eps")),
        "free_cash": pl.when(~lender).then(pl.col("cash_earned") - spent),
        "ebitda": pl.when(~lender).then("operating"), "owed": pl.col("debt") - pl.col("cash").fill_null(0)})


def quarterly(table: pl.DataFrame) -> pl.DataFrame:
    """Growth of the last quarter over the same one a year earlier; profit growth against its own usual swings."""
    table = table.with_columns(margin=1 - pl.col("costs") / pl.when(pl.col("sales") > 0).then("sales"),
                               gain=pl.col("profit") - ago("profit", 4, 365),
                               growth=pl.col("sales") / pl.when(ago("sales", 4, 365) > 0).then(ago("sales", 4, 365)) - 1)
    swing = pl.col("gain").rolling_std(8, min_samples=4).over("key", "basis")
    return table.with_columns(**{"profit growth": pl.col("gain") / pl.when(swing > 0).then(swing),
                                 "margin growth": pl.col("margin") - ago("margin", 4, 365),
                                 "faster sales growth": pl.col("growth") - ago("growth", 1, 91)})


def one_basis(table: pl.DataFrame) -> pl.DataFrame:
    """The group's accounts where there are any for that period, else the company's own."""
    return table.sort("key", "end", "basis").unique(["key", "end"], keep="first", maintain_order=True)


def daily(table: pl.DataFrame, columns: list[str], period: str, days: np.ndarray, keys: np.ndarray) -> dict[str, np.ndarray]:
    """[columns] as D x N, each value from the day it was known until the next or until it is stale."""
    known_from = (pl.col("end") + pl.duration(days=1)).dt.offset_by("3mo") if period == "annual" else pl.col("end") + pl.duration(days=60)
    table = table.with_columns(at=known_from).sort("key", "at")
    place = {key: i for i, key in enumerate(keys)}
    out = {name: np.full((len(days), len(keys)), np.nan, np.float32) for name in columns}
    for (key,), rows in table.filter(pl.col("key").is_in(keys.tolist())).group_by("key"):
        at = rows["at"].to_numpy().astype("datetime64[D]")
        start = np.searchsorted(days, at)
        end = np.minimum(np.searchsorted(days, at + np.timedelta64(STALE[period], "D")), np.append(start[1:], len(days)))
        for name in columns:
            for a, b, value in zip(start, end, rows[name].cast(pl.Float64).to_numpy()):
                out[name][a:b, place[key]] = value
    return out


def build(facts: known.Facts) -> dict[str, np.ndarray]:
    panel, statements = facts.panel, pl.read_parquet(STATEMENTS)
    lenders = panel.keys[facts.sector == sectors.NAMES.index("Financials")].tolist()
    years = yearly(wide(statements, "annual").with_columns(financial=pl.col("key").is_in(lenders)))
    # shares outstanding in units that compare across later splits, like price / adjust
    place, day = {key: i for i, key in enumerate(panel.keys)}, panel.days
    years = one_basis(years).filter(pl.col("key").is_in(panel.keys.tolist()))
    at = np.clip(np.searchsorted(day, years["end"].to_numpy().astype("datetime64[D]"), side="right") - 1, 0, len(day) - 1)
    column = np.array([place[key] for key in years["key"]], int)
    later = panel.adjust[np.clip(at, panel.first[column], panel.last[column]), column]
    years = years.with_columns(shares=pl.col("shares") * pl.Series(later.astype(float)))
    money = ["profit", "equity", "free_cash", "ebitda", "owed", "shares"]
    found = daily(years, QUALITY_LINES + GROWTH_LINES + money, "annual", panel.days, panel.keys)
    worth = found["shares"] * panel.price / panel.adjust * 100  # paise, like the accounts
    worth = np.where(worth > 0, worth, np.nan)
    out = {name: found[name] for name in QUALITY_LINES} | {
        "earnings yield": found["profit"] / worth, "book yield": found["equity"] / worth,
        "free cash flow yield": found["free_cash"] / worth, "market value": worth / 100}
    whole = worth + found["owed"]
    out["EBITDA over enterprise value"] = np.where(whole > 0, found["ebitda"] / np.where(whole > 0, whole, 1), np.nan)
    quarters = daily(one_basis(quarterly(wide(statements, "quarterly"))), GROWTH_LINES, "quarterly", panel.days, panel.keys)
    for name in GROWTH_LINES:
        out[name], out[f"{name}, year"] = quarters[name], found[name]
    return {name: a.astype(np.float32) for name, a in out.items()}


def load(facts: known.Facts) -> dict[str, np.ndarray]:
    """Everything made from accounts, D x N each, on the days and shares of [facts]."""
    mark = cache.key(known.stamp(), *map(cache.file_signature, (STATEMENTS, __file__, known.__file__)))
    return on_disk(f"accounts-{facts.panel.days[-1]}", mark, lambda: build(facts))


def line(name: str) -> Callable:
    return lambda facts, member: load(facts)[name]


def growth(name: str) -> Callable:
    """Place by the last quarter, or by the last year where there are no quarters to compare."""
    def signal(facts: known.Facts, member: np.ndarray) -> np.ndarray:
        found = load(facts)
        quarter, year = (percentile(found[n], member) for n in (name, f"{name}, year"))
        return np.where(np.isfinite(quarter), quarter, year)
    return signal


QUALITY = {name: line(name) for name in QUALITY_LINES}
VALUE = {name: line(name) for name in VALUE_LINES}
EARNINGS = {name: growth(name) for name in GROWTH_LINES}
