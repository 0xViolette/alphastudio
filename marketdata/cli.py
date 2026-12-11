"""The `data` console command: the market data library.

    uv run --with pyarrow python -m marketdata login       log in to Fyers and Nubra for the day
    uv run --with pyarrow python -m marketdata update      get the last sessions from Nubra, each evening
    uv run --with pyarrow python -m marketdata backfill    get the past from Fyers, carrying on where it stopped
    uv run --with pyarrow python -m marketdata status      what is there and what is left
    uv run --with pyarrow python -m marketdata check       how much of it equals the exchanges' own files"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from itertools import groupby

import polars as pl
import typer
from polars import col as c

from live import runs
from live.workflows import PROD
from market.calendar import IST
from marketdata import catalogue, check, fetch, mcx, official, shares, wanted
from marketdata.fetch import Batch, Downloader, LoggedOut, Pace, Stop
from marketdata.fyers import FREE, PRIME, Fyers
from workspace import MARKET, ROOT

SINCE = {"nse": {"cash": date(2017, 7, 3), "fo": date(2018, 10, 10)},  # Fyers' minutes begin then
         "bse": {"cash": date(2017, 7, 3), "fo": date(2023, 8, 7)}}
MINUTES_SINCE = date(2026, 12, 21)  # the first session of the evening updates
SECONDS_KEPT = timedelta(days=7)  # by Nubra
CASH_SINCE = {"nse": date(2018, 1, 1), "bse": date(2019, 5, 28)}  # Fyers' minutes of shares and indices

app = typer.Typer(add_completion=False, no_args_is_help=True, help="The market data library.")


@app.command()
def login(for_fyers: bool = typer.Option(True, "--fyers/--no-fyers"), nubra: bool = True) -> None:
    """Log in to both brokers for the day. Nubra asks for an OTP, Fyers opens its page."""
    if for_fyers:
        fyers().login()
        print("Fyers: logged in until 06:30")
    if nubra:
        from live.nubra.sdk import Nubra  # slow to import

        with nubra_account():
            Nubra.login(ROOT / "nubra", "prod")
        print("Nubra: logged in")


HOLIDAY = typer.Option(False, help="No session today: go on in the live run's hours too.")


@app.command()
def update(holiday: bool = HOLIDAY) -> None:
    """Get the last sessions from Nubra: seconds first, as it keeps them only a week, then every contract's minutes."""
    ends = free_until(datetime.now(IST).timestamp(), holiday)
    with awake(), nubra_account():
        update_exchange_files()
        catalogue.build_daily(MARKET)
        mcx.update(MARKET, datetime.now(IST).date())
        from marketdata.nubra import Nubra  # slow to import

        report = Downloader(Nubra(ROOT / "nubra"), MARKET, ends=ends).run(sessions())
    show(report)


@app.command()
def backfill(prime: bool = typer.Option(False, help="The account has Fyers Prime, and its limits."), holiday: bool = HOLIDAY) -> None:
    """Get the past from Fyers: shares and indices, and with Prime every expired contract. Stop it at any time; the
    same command carries on. It stops by itself before a session."""
    ends, source = free_until(datetime.now(IST).timestamp(), holiday), fyers(prime)
    with awake():
        update_exchange_files()
        if prime:
            pace = Pace(source.limits, MARKET / "catalogue" / "pace" / "fyers.json")
            mcx.update_past(MARKET, datetime.now(IST).date(), lambda *asked: pace.turn() or source.expiries(*asked))
        report = Downloader(source, MARKET, ends=ends).run(plan() if prime else past_cash())
    show(report)


@app.command()
def status() -> None:
    """What is there and what is left, by the contracts in the exchanges' files."""
    for kind, batches in groupby(plan(), key=wanted.rank):
        now = fetch.progress(MARKET, "fyers", batches)
        left = now.questions - now.answered
        print(f"{wanted.KINDS[kind]:18} {now.saved:>6,} of {now.files:>6,} files   {left:>9,} of {now.questions:>9,} questions left   "
              f"{now.empty:>6,} contracts empty   {left / PRIME.minute / 60:5.1f} h on Prime, "
              f"{left / FREE.day:,.0f} days without")


@app.command("check")
def check_all(files: bool = typer.Option(False, help="Read every file too, to see that none is damaged.")) -> None:
    """Hold what was saved against the exchanges' files, and show how much of each kind and year is complete."""
    print(f"{check.check(MARKET):,} files newly checked")
    days = check.coverage(MARKET)
    for row in check.summary(days).iter_rows(named=True):
        whole = f"{row['volume']:8.2%} of the volume complete" if row["complete"] + row["differs"] + row["missing"] else ""
        print(f"{row['exchange']} {row['kind']:8}{row['bars']:3} {row['source']:6}{row['year']}  "
              + "  ".join(f"{row[status]:>9,} {status}" for status in ("complete", "differs", "missing", "unchecked")) + f"  {whole}")
    if files:
        damaged = check.damaged(MARKET)
        print(f"{len(damaged):,} files are damaged or absent" + "".join(f"\n  {path}" for path in damaged))


def sessions() -> Iterator[Batch]:
    """What Nubra is asked for: the seconds it still has, the oldest first, then the minutes."""
    now = datetime.now(IST)
    days = [day for day in official.sessions(MARKET, "nse") if day >= MINUTES_SINCE]
    rows = {(exchange, day): catalogue.daily(MARKET, exchange, "fo").filter(c("day") == day).collect()
            for exchange in SINCE for day in days}
    for day in days:
        if wanted.at(day, wanted.OPENS) > (now - SECONDS_KEPT).timestamp() and rows["nse", day].height:
            yield from wanted.seconds(day, rows["nse", day])
    for day in days:
        for exchange in SINCE:
            yield from wanted.minutes(exchange, day, rows[exchange, day])
    yield from mcx.evenings(MARKET, MINUTES_SINCE, now.date())  # it trades to midnight, so without today


def fyers(prime: bool = False) -> Fyers:
    """Fyers, which can ask for a login only at a terminal; elsewhere a download stops when it needs one."""
    return Fyers(ROOT / "fyers", prime=prime, ask_user=input if sys.stdin.isatty() else None)


def free_until(now: float, holiday: bool = False) -> float:
    """The time the live run may want the Mac and the Nubra account next: 08:30 of a weekday. Raises Stop in its hours."""
    time = datetime.fromtimestamp(now, IST)
    morning = time.replace(hour=8, minute=30, second=0, microsecond=0)
    if morning <= time < time.replace(hour=16, minute=0, second=0, microsecond=0) and time.weekday() < 5 and not holiday:
        raise Stop("nothing is downloaded on a weekday from 08:30 to 16:00, the live run's hours; on a holiday add --holiday")
    if time >= morning:
        morning += timedelta(days=1)
    while morning.weekday() > 4:
        morning += timedelta(days=1)
    return morning.timestamp()


@contextmanager
def nubra_account() -> Iterator[None]:
    """The Nubra account to this process. Raises Stop when a live run has it."""
    account = runs.lock(PROD)
    if account is None:
        raise Stop("a live run is using the Nubra account")
    with account:
        yield


@contextmanager
def awake() -> Iterator[None]:
    """The Mac doesn't go to sleep while inside."""
    keeper = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])  # it ends with this process, even a killed one
    try:
        yield
    finally:
        keeper.terminate()


def show(report: fetch.Report) -> None:
    print(f"{report.files:,} files saved, {report.rows:,} rows; {len(report.failed):,} questions failed, to ask again next time")
    for failure in report.failed[:10]:
        print(f"  {failure}")


def update_exchange_files() -> None:
    today = datetime.now(IST).date()
    for exchange, since in SINCE.items():
        for segment, day in official.download(MARKET, exchange, since, today, today=today):
            print(f"{exchange} {segment}: no file for {day} yet")


def plan() -> Iterator[Batch]:
    yield from past_cash()
    today = datetime.now(IST).date()
    yield from wanted.expired(pl.concat([catalogue.listed(MARKET), mcx.past(MARKET, today)], how="diagonal"), today)


def past_cash() -> list[Batch]:
    """What Fyers gives without Prime: the indices, and every share that has had futures or options."""
    listed, today, batches = catalogue.listed(MARKET), datetime.now(IST).date(), []
    for exchange, since in CASH_SINCE.items():
        batches += wanted.cash(exchange, "index", shares.indices(exchange, since), since, today)
    for exchange, since in CASH_SINCE.items():
        names = listed.filter(c("exchange") == exchange, ~c("underlying").is_in(wanted.INDICES))["underlying"].unique()
        batches += wanted.cash(exchange, "shares", catalogue.present_shares(MARKET, exchange, names).values(), since, today)
    return batches


def main() -> None:
    try:
        app()
    except Stop as error:
        raise SystemExit(f"stopped: {error}") from None
    except LoggedOut as error:
        raise SystemExit(f"stopped: {error}; run the login command, then this again") from None
