"""A short NIFTY straddle beside chandelier: does it make the whole account better?

Once a day at 15:25, on the front monthly expiry:
- sell the at-the-money call and put, if India VIX x 0.9 is above the index's 20-day realised volatility;
- re-strike when the forward has moved one entry premium away from the strike;
- close one session before expiry.

Every entry and exit at the recorded strike uses its real option prices. A held strike the index has left is priced
from the at-the-money implied volatility and the smile measured on the Nov-Dec 2026 quotes. The findings are in
`research/notes/Diversifying the trend strategy/summary.md`.

    uv run python research/analysis/gated_straddle.py
"""

import json
import math
import sys
import urllib.request
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from statistics import NormalDist

import numpy as np
import polars as pl

from analytics.settings import Backtest, backtest
from workspace import ROOT

sys.path.insert(0, str(ROOT / "research" / "emitters"))
import synthetic_events_emitter as options  # noqa: E402

DECIDE = time(15, 25)
EXIT_SESSIONS = 1
VIX_TO_ATM = 0.9  # front-month at-the-money implied volatility as a share of India VIX, 2021-24
LOT = 65
SLIPPAGE = 0.005  # of each leg's premium, as chandelier's backtests
SESSIONS = 248
cdf = NormalDist().cdf


@dataclass
class Day:
    date: object
    expiry: object
    to_expiry: int  # sessions
    strike: float
    call: float
    put: float

    @property
    def forward(self):
        return self.strike + self.call - self.put

    @property
    def premium(self):
        return self.call + self.put


def daily_pairs():
    """The front month's at-the-money pair at 15:25 each session."""
    minutes, _ = options.load_minutes(pl.read_parquet(options.DATA), 1)
    sessions = sorted({t.date() for t in minutes})
    position = {day: i for i, day in enumerate(sessions)}
    expiries = options.expiry_calendar(sessions)
    days = []
    for day in sessions:
        at = next((t for k in range(6) if (t := datetime.combine(day, DECIDE) + timedelta(minutes=k)) in minutes), None)
        expiry = next((e for e in expiries if e >= day), None)
        if at and expiry:
            calls, puts, strike = minutes[at]
            left = position[expiry] - position[day] if expiry in position else SESSIONS
            days.append(Day(day, expiry, left, strike, calls[3], puts[3]))
    return days


def yahoo(symbol):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?period1=1609459200&period2=1893456000&interval=1d"
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    result = json.load(urllib.request.urlopen(request, timeout=30))["chart"]["result"][0]
    closes = result["indicators"]["quote"][0]["close"]
    return {datetime.fromtimestamp(t + 19800, timezone.utc).date(): c
            for t, c in zip(result["timestamp"], closes) if c is not None}


def rich_days():
    """Sessions whose implied volatility is above the last 20 sessions' realised."""
    vix, index = yahoo("%5EINDIAVIX"), yahoo("%5ENSEI")
    dates = sorted(index)
    moves = np.diff(np.log([index[d] for d in dates]), prepend=np.nan)
    return {d for i, d in enumerate(dates)
            if i > 20 and d in vix and VIX_TO_ATM * vix[d] > 100 * moves[i - 19:i + 1].std() * math.sqrt(250)}


def straddle(forward, strike, vol):
    """Black's value of a call and a put; `vol` is over the whole life, not annual."""
    d1 = math.log(forward / strike) / vol + vol / 2
    call = forward * cdf(d1) - strike * cdf(d1 - vol)
    return 2 * call - (forward - strike)


def total_vol(day):
    low, high = 1e-5, 1.0
    for _ in range(45):
        middle = (low + high) / 2
        low, high = (low, middle) if straddle(day.forward, day.strike, middle) > day.premium else (middle, high)
    return low


def smile(strike, forward, vol):
    z = max(-2.5, min(2.5, math.log(strike / forward) / vol))
    return 1 - 0.05 * z + 0.045 * z * z


def value(day, strike):
    if strike == day.strike:
        return day.premium
    vol = total_vol(day)
    return straddle(day.forward, strike, vol * smile(strike, day.forward, vol) / smile(day.strike, day.forward, vol))


def cost(premium, selling):
    """Index points to trade both legs once: slippage, exchange and SEBI fees, STT or stamp duty, brokerage."""
    taxes = 0.0015 if selling else 0.00003
    return premium * (SLIPPAGE + taxes + (0.0003553 + 0.000001) * 1.18) + 2 * 20 * 1.18 / LOT


def short_straddle(days, rich):
    """Each session's P&L in index points, for one short straddle."""
    pnl, held = {}, None  # held: expiry, strike, entry premium, last mark
    for day in days:
        points = 0.0
        if held:
            expiry, strike, entry, mark = held
            now = value(day, strike)
            points += mark - now
            held = expiry, strike, entry, now
            if day.to_expiry <= EXIT_SESSIONS or abs(day.forward - strike) > entry:
                points -= cost(now, selling=False)
                held = None
        if held is None and day.to_expiry > EXIT_SESSIONS and day.date in rich:
            points -= cost(day.premium, selling=True)
            held = day.expiry, day.strike, day.premium, day.premium
        pnl[day.date] = points
    return pnl


def chandelier(capital):
    """Equity at each session's last bar."""
    result = backtest(Backtest(kind="synthetic", strategy="chandelier", initial_balance=capital,
                               knobs={"opt_slip_ticks": 0.0, "opt_slip_pct": 100 * SLIPPAGE}))
    return {bar.dt.date(): equity for bar, equity in zip(result.bars, result.account.equity)}


def describe(name, equity, start):
    equity = np.concatenate(([start], equity))
    returns = equity[1:] / equity[:-1] - 1
    cagr = (equity[-1] / start) ** (SESSIONS / len(returns)) - 1
    drawdown = (equity / np.maximum.accumulate(equity) - 1).min()
    print(f"  {name:<34} CAGR {cagr:6.1%}  vol {returns.std() * SESSIONS ** .5:5.1%}  "
          f"Sharpe {returns.mean() / returns.std() * SESSIONS ** .5:5.2f}  max DD {drawdown:6.1%}  "
          f"Calmar {-cagr / drawdown:4.2f}  worst day {returns.min():6.1%}")


def main():
    days = daily_pairs()
    points = short_straddle(days, rich_days())
    share = np.array([points[d.date] / d.forward for d in days])
    print(f"one straddle, {days[0].date} to {days[-1].date}: {share.mean() * SESSIONS:.1%} a year of the index, "
          f"vol {share.std() * SESSIONS ** .5:.1%}, Sharpe {share.mean() / share.std() * SESSIONS ** .5:.2f}")
    for capital, choices in ((1_000_000, (1,)), (2_000_000, (1,)), (3_000_000, (1, 2, 3))):
        trend = chandelier(capital)
        dates = [d.date for d in days if d.date in trend]
        equity = np.array([trend[d] for d in dates])
        rupees = np.array([points[d] * LOT for d in dates])
        correlation = np.corrcoef(np.diff(equity) / equity[:-1], rupees[1:])[0, 1]
        print(f"₹{capital / 1e5:.0f}L account (correlation {correlation:+.2f})")
        describe("chandelier", equity, capital)
        for lots in choices:
            total, size, straddles = [], lots, 0.0
            for e, r in zip(equity, rupees):
                straddles += size * r
                total.append(e + straddles)
                size = max(lots, int(lots * total[-1] / capital))
            describe(f"+ {lots} straddle{'s' * (lots > 1)}, grown with equity", np.array(total), capital)


if __name__ == "__main__":
    main()
