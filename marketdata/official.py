"""The exchanges' own daily files: every contract and share, with its official prices, volume and open interest. They
say what traded, and so what a broker's minutes lack.

A file is kept as it was downloaded, zipped, in <exchange>/official/<segment>/<year>/<day>.zip. [parse] gives each of
the layouts there have been the same columns: prices in paise, volume and open interest in units, not lots.

- NSE counts volume in lots, in the old layout and the new. BSE did until 2023 and counts units since.
- A future that traded only as a leg of spread orders has a volume and zeros for prices; those are none here.
- The old layouts don't say the lot size. The traded value gives an estimate, and open interest, always whole lots,
  the exact figure near it.
- On an option's expiry day BSE gives the index as its closing price, so it has none here."""

from __future__ import annotations

import io
import json
import time
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path

import numpy as np
import polars as pl
import requests
from polars import col as c

from marketdata import files
from marketdata.contracts import abbreviation
from marketdata.fetch import Failed

DAILY = {"day": pl.Date, "kind": pl.String, "underlying": pl.String, "code": pl.String, "isin": pl.String,
         "series": pl.String, "name": pl.String, "expiry": pl.String, "strike": pl.Int32, "right": pl.String,
         "lot": pl.Int64, "open": pl.Int32, "high": pl.Int32, "low": pl.Int32, "close": pl.Int32, "last": pl.Int32,
         "settle": pl.Int32, "volume": pl.Int64, "oi": pl.Int64, "trades": pl.Int64, "value": pl.Float64}
PRICES = ("open", "high", "low", "close", "last", "settle")
NSE = "https://nsearchives.nseindia.com/content"
BSE = "https://www.bseindia.com/download"
NEW, ONLY_NEW = date(2024, 1, 1), date(2024, 7, 8)  # both layouts were published in between
SETTLED = timedelta(days=5)  # after which a day without a file was a holiday
TOGETHER = 4  # downloads at a time
BROKEN = 5  # rows a file may have broken

type Get = Callable[[str], bytes | None]  # a file, or None when there is none


# Reading --------------------------------------------------------------------------

def text(kept: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(kept)) as archive:
        return archive.read(archive.namelist()[0])


def number(name: str) -> pl.Expr:
    """A column's numbers; blanks and dashes are none."""
    return c(name).str.strip_chars().cast(pl.Float64, strict=False)


def words(name: str) -> pl.Expr:
    stripped = c(name).str.strip_chars()
    return pl.when(stripped != "").then(stripped)


def given(table: pl.DataFrame, columns: dict[str, pl.Expr]) -> pl.DataFrame:
    """[columns], prices and strikes in rupees, as the common table; the ones a layout lacks are empty."""
    table = table.select(**columns)
    absent = [pl.lit(None).alias(name) for name in DAILY if name not in table.columns]
    paise = [(c(name) * files.SCALE).round() for name in (*PRICES, "strike") if name in table.columns]
    return table.with_columns(*absent, *paise).with_columns(c("volume", "oi", "trades").fill_null(0)).with_columns(
        pl.when(c("volume") > 0, c(name) > 0).then(c(name)).alias(name) for name in ("open", "high", "low", "last")
    ).select(*DAILY).cast(DAILY)


def expiry(name: str, form: str) -> pl.Expr:
    return words(name).str.to_date(form).dt.strftime("%Y%m%d")


def dated(name: str) -> pl.Expr:
    """The dates in NSE's old layout, 10-OCT-2018 or, in a few files, 10-Oct-18."""
    return words(name).str.replace(r"-(\d\d)$", "-20$1").str.to_date("%d-%b-%Y")


def parse(exchange: str, segment: str, day: date, kept: bytes) -> pl.DataFrame:
    """The table in the file [kept] of [segment], "fo" or "cash". Raises ValueError when it isn't [day]'s."""
    table = pl.read_csv(text(kept), infer_schema_length=0, truncate_ragged_lines=True)
    table = table.rename({name: name.strip() for name in table.columns})
    if "SC_CODE" in table.columns:
        table = whole_rows(table, kept)
    if "TradDt" in table.columns:
        rows = udiff(exchange, segment, table)
    else:
        rows = {("nse", "fo"): old_nse_fo, ("nse", "cash"): old_nse_cash, ("bse", "fo"): old_bse_fo,
                ("bse", "cash"): old_bse_cash}[exchange, segment](table)
    if rows["day"].max() != day:
        raise ValueError(f"the file for {day} is of {rows['day'].max()}")
    return rows.with_columns(day=pl.lit(day))


def udiff(exchange: str, segment: str, table: pl.DataFrame) -> pl.DataFrame:
    """The layout of both exchanges since 2024."""
    lots = segment == "fo" and exchange == "nse"
    lot = number("NewBrdLotQty")
    index_as_close = (exchange == "bse") & words("FinInstrmTp").is_in(["IDO", "STO"]) & (c("XpryDt") == c("TradDt"))
    kinds = {"IDF": "futures", "STF": "futures", "IDO": "options", "STO": "options"}
    return given(table, {
        "day": words("TradDt").str.to_date("%Y-%m-%d"),
        "kind": words("FinInstrmTp").replace_strict(kinds, default="shares"),
        "underlying": words("TckrSymb"), "code": words("FinInstrmId"), "isin": words("ISIN"),
        "series": words("SctySrs"), "name": words("FinInstrmNm"), "expiry": expiry("XpryDt", "%Y-%m-%d"),
        "strike": number("StrkPric") if segment == "fo" else pl.lit(None, pl.Float64), "right": words("OptnTp"),
        "lot": lot, "open": number("OpnPric"), "high": number("HghPric"), "low": number("LwPric"),
        "close": pl.when(~index_as_close.fill_null(False)).then(number("ClsPric")), "last": number("LastPric"), "settle": number("SttlmPric"),
        "volume": number("TtlTradgVol") * (lot if lots else 1), "oi": number("OpnIntrst"),
        "trades": number("TtlNbOfTxsExctd"), "value": number("TtlTrfVal")})


def old_nse_fo(table: pl.DataFrame) -> pl.DataFrame:
    option = c("OPTION_TYP") != "XX"
    return in_units(table.with_columns(change=number("CHG_IN_OI"), contracts=number("CONTRACTS")), {
        "day": dated("TIMESTAMP"),
        "kind": pl.when(option).then(pl.lit("options")).otherwise(pl.lit("futures")),
        "underlying": words("SYMBOL"), "expiry": dated("EXPIRY_DT").dt.strftime("%Y%m%d"),
        "strike": pl.when(option).then(number("STRIKE_PR")), "right": pl.when(option).then(words("OPTION_TYP")),
        "open": number("OPEN"), "high": number("HIGH"), "low": number("LOW"), "close": number("CLOSE"),
        "settle": number("SETTLE_PR"), "oi": number("OPEN_INT"), "value": number("VAL_INLAKH") * 1e5})


def old_bse_fo(table: pl.DataFrame) -> pl.DataFrame:
    option = c("Contract Type").str.ends_with("O")
    ends, day = words("Expiry").str.to_date("%d %b %Y"), words("L T Date").str.to_date("%d %b %Y")
    return in_units(table.with_columns(change=number("Change in OI"), contracts=number("Contracts Traded")), {
        "day": day, "kind": pl.when(option).then(pl.lit("options")).otherwise(pl.lit("futures")),
        "underlying": c("Symbol").str.extract(r"^([A-Z&-]+)"), "name": words("Symbol"),
        "expiry": expiry("Expiry", "%d %b %Y"), "strike": pl.when(option).then(number("Strike")),
        "right": words("Option Type").replace_strict({"CALL": "CE", "PUT": "PE"}, default=None),
        "open": number("Open"), "high": number("High"), "low": number("Low"),
        "close": pl.when(~option | (ends != day.max())).then(number("Close")),
        "oi": number("Open Interest"), "value": number("Turnover(Rs Lakhs)") * 1e5})


def in_units(table: pl.DataFrame, columns: dict[str, pl.Expr]) -> pl.DataFrame:
    """The common table of a layout that counts `contracts` and leaves out the lot size."""
    rows = table.select("contracts", "change", **columns)
    price = pl.when(c("high") > 0).then(c("strike").fill_null(0) + (c("high") + c("low")) / 2).otherwise(
        c("settle" if "settle" in columns else "close"))
    rows = rows.with_columns(estimate=pl.when(c("contracts") > 0).then(c("value") / c("contracts") / price))
    whole = pl.concat_list(c("oi").fill_null(0), c("change").fill_null(0)).explode().cast(pl.Int64).abs()
    found = rows.group_by("underlying", "expiry").agg(
        whole.unique().alias("whole"), c("estimate").median().alias("any"),  # a future's price is less sure
        c("estimate").filter(c("kind") == "options").median().alias("options"))
    sizes = [(underlying, ends, estimate and near(estimate, int(np.gcd.reduce(steps)) or 1))
             for underlying, ends, steps, estimate in found.select(
                 "underlying", "expiry", "whole", pl.coalesce("options", "any")).iter_rows()]
    lots = pl.DataFrame(sizes, orient="row", schema={"underlying": pl.String, "expiry": pl.String, "lot": pl.Float64})
    lots = lots.with_columns(c("lot").fill_null(c("lot").median().over("underlying")))
    rows = rows.join(lots, on=["underlying", "expiry"], how="left", maintain_order="left")
    return given(rows.with_columns(volume=c("contracts") * c("lot").fill_null(0)), {
        name: c(name) for name in DAILY if name in rows.columns or name == "volume"})


def near(estimate: float, step: int) -> float:
    """The lot size near [estimate]. [step] divides all open interest: a multiple of the lot in a month with few
    contracts open, or a part of it where lots of another size are still open."""
    return step * round(estimate / step) if estimate >= step else step / round(step / estimate)


def old_nse_cash(table: pl.DataFrame) -> pl.DataFrame:
    return given(table, {
        "day": dated("TIMESTAMP"), "kind": pl.lit("shares"), "underlying": words("SYMBOL"),
        "isin": words("ISIN"), "series": words("SERIES"), "open": number("OPEN"), "high": number("HIGH"),
        "low": number("LOW"), "close": number("CLOSE"), "last": number("LAST"), "volume": number("TOTTRDQTY"),
        "trades": number("TOTALTRADES"), "value": number("TOTTRDVAL")})


def whole_rows(table: pl.DataFrame, kept: bytes) -> pl.DataFrame:
    """BSE's old shares [table] without its broken rows: in a few files text is lost between two of them. One file has
    no dates, and gets the one in its name, as in EQ_ISINCODE_141217.CSV."""
    if "TRADING_DATE" not in table.columns:
        name = zipfile.ZipFile(io.BytesIO(kept)).namelist()[0]
        day = datetime.strptime(name[-10:-4], "%d%m%y")
        return table.with_columns(TRADING_DATE=pl.lit(f"{day:%d-%b-%y}"))
    whole = table.filter(words("TRADING_DATE").str.to_date("%d-%b-%y", strict=False).is_not_null())
    if (lost := table.height - whole.height) > BROKEN:
        raise ValueError(f"{lost} rows are broken")
    return whole


def old_bse_cash(table: pl.DataFrame) -> pl.DataFrame:
    return given(table, {
        "day": words("TRADING_DATE").str.to_date("%d-%b-%y"), "kind": pl.lit("shares"), "code": words("SC_CODE"),
        "isin": words("ISIN_CODE"), "series": words("SC_GROUP"), "name": words("SC_NAME"), "open": number("OPEN"),
        "high": number("HIGH"), "low": number("LOW"), "close": number("CLOSE"), "last": number("LAST"),
        "volume": number("NO_OF_SHRS"), "trades": number("NO_TRADES"), "value": number("NET_TURNOV")})


# Downloading ----------------------------------------------------------------------

def urls(exchange: str, segment: str, day: date) -> list[str]:
    """Where [day]'s file is or may be."""
    if exchange == "nse":
        short, folder = {"fo": ("fo", "DERIVATIVES"), "cash": ("cm", "EQUITIES")}[segment]
        month = abbreviation(day.month)
        new = f"{NSE}/{short}/BhavCopy_NSE_{short.upper()}_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
        old = f"{NSE}/historical/{folder}/{day.year}/{month}/{short}{day:%d}{month}{day.year}bhav.csv.zip"
    elif segment == "fo":
        new = f"{BSE}/Bhavcopy/Derivative/BhavCopy_BSE_FO_0_0_0_{day:%Y%m%d}_F_0000.CSV"
        old = f"{BSE}/Bhavcopy/Derivative/bhavcopy{day:%d-%m-%y}.zip"
    else:
        new = f"{BSE}/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{day:%Y%m%d}_F_0000.CSV"
        old = f"{BSE}/BhavCopy/Equity/EQ_ISINCODE_{day:%d%m%y}.zip"
    return [new] if day >= ONLY_NEW else [new, old] if day >= NEW else [old]


def checked(exchange: str, segment: str, day: date, content: bytes) -> bytes:
    """[content] zipped, once it is known to be [day]'s file. BSE answers with a web page when it has none."""
    if content.lstrip()[:1] == b"<":
        raise Failed("a web page came instead of a file")
    if not content.startswith(b"PK"):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(zipfile.ZipInfo(f"{exchange}-{segment}-{day}.csv"), content, zipfile.ZIP_DEFLATED)
        content = out.getvalue()
    try:
        if parse(exchange, segment, day, content).is_empty():
            raise Failed(f"the file for {day} is empty")
    except (zipfile.BadZipFile, ValueError, pl.exceptions.PolarsError) as error:
        raise Failed(f"{type(error).__name__}: {error}") from error
    return content


def from_web(url: str) -> bytes | None:
    for wait in (1, 5, 20, None):
        try:
            answer = requests.get(url, timeout=40, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.bseindia.com/"})
            if answer.status_code == 404:
                return None
            answer.raise_for_status()
            return answer.content
        except requests.RequestException as error:
            if wait is None:
                raise Failed(f"{type(error).__name__} for {url}") from error
            time.sleep(wait)


def path_of(root: Path, exchange: str, segment: str, day: date) -> Path:
    return root / exchange / "official" / segment / str(day.year) / f"{day}.zip"


def sessions(root: Path, exchange: str) -> list[date]:
    """The days there is a shares file of, which are the days the exchange traded."""
    return sorted(date.fromisoformat(path.stem) for path in (root / exchange / "official" / "cash").glob("*/*.zip"))


def download(root: Path, exchange: str, since: dict[str, date], until: date, *, today: date,
             get: Get = from_web) -> list[tuple[str, date]]:
    """Get the files from [since], a day for each segment, to [until] that aren't there; those that can't be had.

    NSE's shares are asked for on every day of the calendar, weekends too, as there have been sessions on them. A day
    without that file was a holiday, and every other file is wanted for the days with one."""
    closed_path = root / "nse" / "official" / "closed.json"
    closed = {date.fromisoformat(day) for day in json.loads(closed_path.read_text())} if closed_path.exists() else set()
    missing = []

    def one(segment: str, day: date) -> None:
        reason = None
        for url in urls(exchange, segment, day):
            try:
                if (content := get(url)) is not None:
                    keep(checked(exchange, segment, day, content), path_of(root, exchange, segment, day))
                    return
            except Failed as error:
                reason = error
        if exchange == "nse" and segment == "cash" and reason is None:
            if today - day >= SETTLED:
                closed.add(day)
        else:
            missing.append((segment, day))

    for segment in sorted(since):  # shares, "cash", before "fo"
        if exchange == "nse" and segment == "cash":
            days = [since[segment] + timedelta(n) for n in range((until - since[segment]).days + 1)]
            days = [day for day in days if day not in closed]
        else:
            days = [day for day in sessions(root, "nse") if since[segment] <= day <= until]
        wanted = [day for day in days if not path_of(root, exchange, segment, day).exists()]
        with ThreadPoolExecutor(TOGETHER) as pool:
            for done, _ in enumerate(pool.map(partial(one, segment), wanted), 1):
                if done % 200 == 0:
                    print(f"{exchange} {segment}: {done:,} of {len(wanted):,} days", flush=True)
                    keep_closed(closed, closed_path)
        keep_closed(closed, closed_path)
    return sorted(missing)


def keep(content: bytes, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_bytes(content)
    files.sync(part)
    part.chmod(0o444)
    part.replace(path)


def keep_closed(closed: set[date], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(sorted(map(str, closed.copy()))))
    part.replace(path)
