"""The backtest video's free rule: hold stocks or gold, whichever rose more, but only while it beats a deposit."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

CASH, STOCKS, GOLD = 0, 1, 2
WEEKS = 28  # rows between the two closes of the spreadsheet's "200-day" return
HURDLE = 0.03  # what a deposit pays in that time, by the video
COST = 0.001  # of the money, for each order: fees, taxes on the trade and half the bid-ask spread
TAX = {CASH: (0.30, 0.30), STOCKS: (0.20, 0.125), GOLD: (0.30, 0.125)}  # on gains within a year and later, 2026 rules


@dataclass(frozen=True, slots=True)
class Choice:
    """What one rupee became by each day's close in cash, in stocks with their dividends, and in gold."""
    days: np.ndarray
    cash: np.ndarray
    stocks: np.ndarray
    gold: np.ndarray


@dataclass(frozen=True, slots=True)
class Rule:
    weeks: int = WEEKS  # looked back
    hurdle: float | None = HURDLE  # for each 28 weeks looked back; None for what cash earned in them
    every: int = 1  # weeks between decisions
    weekday: int = 4  # a week ends on this day, Monday is 0; the decision uses its last close
    delay: int = 1  # closes from the decision to the trade; -1 is the video's mistake
    cost: float = COST
    stocks_first: bool = False  # the video's flow chart: no gold either while stocks are below the hurdle


def past(growth: np.ndarray, then: np.ndarray) -> np.ndarray:
    """Return since the row [then], blank where that is before the start."""
    return np.where(then >= 0, growth / growth[then] - 1, np.nan)


def better(stocks: np.ndarray, gold: np.ndarray, hurdle, stocks_first: bool = False) -> np.ndarray:
    """The better of two past returns if it is above the [hurdle], otherwise cash."""
    best = np.where(stocks > gold, STOCKS, np.where(gold > stocks, GOLD, CASH))
    return np.where((stocks if stocks_first else np.maximum(stocks, gold)) > hurdle, best, CASH)


def held(choice: Choice, rule: Rule) -> np.ndarray:
    """What the latest decision says to hold, at each day's close."""
    then = np.searchsorted(choice.days, choice.days - 7 * rule.weeks, side="right") - 1
    hurdle = past(choice.cash, then) if rule.hurdle is None else rule.hurdle * rule.weeks / WEEKS
    wanted = better(past(choice.stocks, then), past(choice.gold, then), hurdle, rule.stocks_first)
    week = (choice.days.astype(int) - rule.weekday + 2) // 7
    decided = np.flatnonzero(np.diff(week, append=week[-1] + 1))[::rule.every]
    latest = np.searchsorted(decided, np.arange(len(week)), side="right") - 1
    return np.where(latest >= 0, wanted[decided[latest]], CASH)


def daily(choice: Choice) -> np.ndarray:
    """3 x D: the day's return of cash, stocks and gold."""
    growth = np.stack([choice.cash, choice.stocks, choice.gold])
    return growth / np.concatenate([growth[:, :1], growth[:, :-1]], axis=1) - 1


def earned(choice: Choice, wanted: np.ndarray, rule: Rule) -> np.ndarray:
    """Daily returns after costs. What is [wanted] at one close is traded [delay] closes later and earns from there."""
    own = np.concatenate([np.full(rule.delay + 1, CASH), wanted])[:len(wanted)]
    before = np.concatenate([[CASH], own[:-1]])
    orders = np.where(own != before, (own != CASH).astype(int) + (before != CASH), 0)
    return (1 + daily(choice)[own, np.arange(len(own))]) * (1 - rule.cost) ** orders - 1


def mixed(choice: Choice, shares: tuple[float, float, float], cost: float = COST) -> np.ndarray:
    """Daily returns of fixed [shares] of cash, stocks and gold, brought back to them at each year's end."""
    each, year = daily(choice), choice.days.astype("datetime64[Y]")
    out, start = np.zeros(len(year)), np.flatnonzero(np.diff(year.astype(int), prepend=-1))
    for a, b in zip(start, [*start[1:], len(year)]):
        parts = np.array(shares)[:, None] * np.cumprod(1 + each[:, a:b], axis=1)
        value = parts.sum(0)
        out[a:b] = value / np.concatenate([[1], value[:-1]]) - 1
        moved = np.abs(parts[1:, -1] / value[-1] - shares[1:]).sum()
        out[b - 1] = (1 + out[b - 1]) * (1 - cost * moved) - 1
    return out


def taxed(choice: Choice, orders: list[tuple[int, tuple[float, ...]]], cost: float = COST) -> float:
    """What one rupee became by the last day after tax, all sold. [orders] are days and the shares of cash, stocks and
    gold wanted from their close on. A loss is set against later gains; interest is taxed when the cash is used."""
    growth = np.stack([choice.cash, choice.stocks, choice.gold])
    held, paid, since, losses = np.zeros(3), np.zeros(3), np.zeros(3, int), 0.0  # units, their cost, and the day bought
    money = 1.0
    for t, shares in [*orders, (len(choice.days) - 1, (1.0, 0.0, 0.0))]:
        worth = held * growth[:, t]
        wanted = np.array(shares) * (worth.sum() + money)
        for k in np.flatnonzero(wanted < worth - 1e-12):
            part = 1 - wanted[k] / worth[k]
            gain = part * (worth[k] * (1 - cost * (k != CASH)) - paid[k])
            taxable = max(gain - losses, 0)
            losses = max(losses - gain, 0)
            late = choice.days[t] - choice.days[since[k]] > np.timedelta64(365)
            money += part * worth[k] * (1 - cost * (k != CASH)) - TAX[k][int(late)] * taxable
            held[k], paid[k] = held[k] * (1 - part), paid[k] * (1 - part)
        short = np.maximum(wanted - held * growth[:, t], 0)
        for k in np.flatnonzero(short > 1e-12):
            spent = money * short[k] / short.sum()
            since[k] = t if held[k] == 0 else since[k]
            held[k], paid[k] = held[k] + spent * (1 - cost * (k != CASH)) / growth[k, t], paid[k] + spent
        money = 0.0 if short.sum() > 1e-12 else money
    return float((held * growth[:, -1]).sum() + money)


def measured(choice: Choice, returns: np.ndarray, start, end) -> dict[str, float]:
    """What [returns] came to from the close of [start] to the close of [end], by the calendar; Sharpe is above cash."""
    a, b = np.searchsorted(choice.days, np.datetime64(start)), np.searchsorted(choice.days, np.datetime64(end), "right") - 1
    r, cash = returns[a + 1:b + 1], daily(choice)[CASH, a + 1:b + 1]
    growth, years = np.concatenate([[1], np.cumprod(1 + r)]), (choice.days[b] - choice.days[a]).astype(int) / 365.25
    spread, a_year = (r - cash).std(), len(r) / years
    return {"total": growth[-1] - 1, "cagr": growth[-1] ** (1 / years) - 1, "volatility": r.std() * np.sqrt(a_year),
            "sharpe": (r - cash).mean() / spread * np.sqrt(a_year) if spread else np.nan,
            "drawdown": (growth / np.maximum.accumulate(growth) - 1).min(), "years": years}


def spreadsheet(rows: pl.DataFrame, delay: int) -> dict[str, dict]:
    """The author's own sheet on the author's weekly closes: no costs, and a deposit that pays 3% in 40 weeks. With a
    [delay] of -1 a week's return goes to the position decided at that week's close; with 0, to the week after."""
    days, n = rows["date"].to_numpy().astype("datetime64[D]"), rows.height
    choice = Choice(days, (1 + HURDLE / 40) ** np.arange(n), rows["nifty"].to_numpy(), rows["gold"].to_numpy())
    then = np.arange(n) - WEEKS
    wanted = better(past(choice.stocks, then), past(choice.gold, then), HURDLE)
    series = {"Strategy": earned(choice, wanted, Rule(delay=delay, cost=0)), "NIFTYBEES": daily(choice)[STOCKS],
              "GOLDBEES": daily(choice)[GOLD]}
    out = {}
    for name, returns in series.items():
        growth = np.cumprod(1 + np.where(days > np.datetime64("2015-04-01"), returns, 0))
        out[name] = measured(choice, returns, "2015-04-01", days[-1]) | {"growth": growth} | {
            f"rolling {years}": float(((growth[44 + 52 * years:] / growth[44:-52 * years]) ** (1 / years) - 1).mean())
            for years in (1, 3, 5)}
    return out | {"days": days, "wanted": wanted}
