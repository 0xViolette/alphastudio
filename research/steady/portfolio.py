"""Monthly NSE stock selection and a funded GOLDBEES position alongside an unchanged Chandelier book."""

from dataclasses import dataclass

import numpy as np
import pandas as pd
import polars as pl

from research.dual_momentum import prices
from research.equities import benchmarks, facts, trading
from research.equities.panel import EQUITIES


@dataclass(frozen=True)
class Rules:
    fraction: float = 0.35
    lookback: int = 126
    cap: float = 0.02
    count: int = 20
    universe: int = 300
    max_beta: float = 1.0
    fixed_stock_weight: float | None = None
    passive: bool = False
    delay: int = 1
    cost: float = 1.0
    earn_cash: bool = False
    prior_momentum: bool = False


def selection(f, t, held, rules, prior=None):
    """After the month-end close, using only observations through t inclusive."""
    if t < max(252, rules.lookback):
        raise ValueError("Need at least a year of history")
    eligible = (f.rank[t] > 0) & (f.rank[t] <= rules.universe) & (f.panel.value[t] > 0)
    hist = f.returns[t - rules.lookback + 1 : t + 1].astype(float)
    breadth = (hist[:, eligible].sum(0) > 0).mean()
    share = np.clip(breadth, 0.25, 0.75) if rules.fixed_stock_weight is None else rules.fixed_stock_weight
    if rules.prior_momentum:
        if prior is None:
            raise ValueError("Missing momentum ranks")
        score = prior[t].copy()
    else:
        score = np.clip(hist, -rules.cap, rules.cap).sum(0) / f.volatility[t]
    score[~eligible | ~(f.beta[t] <= rules.max_beta)] = np.nan
    names = trading.pick(score, held, trading.Rules(hold=rules.count, keep=2 * rules.count), f.sector)
    return names, share


@dataclass
class Data:
    f: facts.Facts
    funds: np.ndarray  # GOLDBEES, NIFTYBEES. Raw closes in rupees for sizing
    fund_return: np.ndarray  # split and payout adjusted
    cash: np.ndarray
    prior: np.ndarray | None = None
    split: np.ndarray | None = None

    @classmethod
    def load(cls, until):
        f = facts.load(until)
        days = f.panel.days
        levels, changes, splits = [], [], []
        for key in ("GOLDBEES", "NIFTYBEES"):
            dates, close = prices.series(prices.etf(key))
            split = (
                pl.scan_parquet(EQUITIES / "1d" / "candles.parquet")
                .filter(pl.col("key") == key)
                .select("date", "adj_factor")
                .collect()
            )
            factor = prices.latest(dates, *prices.series(split, "adj_factor"))
            raw = close * factor
            splits.append(prices.latest(days, dates, factor))
            levels.append(np.where(np.isin(days, dates), prices.latest(days, dates, raw), np.nan))
            tr = prices.change(close) + prices.payouts(key, dates, close)
            changes.append(prices.change(prices.latest(days, dates, prices.growth(tr))))
        return cls(
            f, np.array(levels).T, np.array(changes).T, benchmarks.factors(days)["cash"], split=np.array(splits).T
        )


def orders(data, t, budget, stock, funds, rules):
    """Fix rupee targets and order quantities at the signal close. Skip small top-ups."""
    f = data.f
    names, share = selection(f, t, stock > 0, rules, data.prior)
    target = np.zeros_like(stock)
    if not rules.passive:
        target[names] = share * budget / rules.count
    fund_target = budget * np.array([1 - share, share if rules.passive else 0])
    price = np.r_[f.panel.price[t], data.funds[t]]
    value = np.r_[stock, funds]
    want = np.r_[target, fund_target]
    # The total return ledger reinvests dividends. Order new whole units and liquidate any residual on exit.
    units = np.floor(np.divide(want, price, out=np.zeros_like(want), where=price > 0))
    held_units = np.divide(value, price, out=np.zeros_like(value), where=price > 0)
    delta = (units - np.rint(held_units)) * np.nan_to_num(price)
    liquidate = (units == 0) & (value > 0)
    delta[liquidate] = -value[liquidate]
    delta[(units > 0) & (abs(delta) < np.maximum(3000, want * 0.10))] = 0
    delta[~np.isfinite(price)] = 0
    return delta[:-2], delta[-2:], liquidate


def simulate(data, trend, capital, rules=Rules(), log=None):
    """An account in rupees. Trend P&L is the same absolute series in both accounts.

    No credit for pledged assets. The margin screen uses each day's peak intraday index exposure.
    """
    f, p = data.f, data.f.panel
    days = p.days
    if rules.delay < 1 or not 0 <= rules.fraction <= 1:
        raise ValueError("Invalid delay or allocation")
    start = days.searchsorted(trend.index[0].to_datetime64())
    stop = days.searchsorted(trend.index[-1].to_datetime64(), side="right")
    if not start or trend.index[-1].to_datetime64() > days[-1]:
        raise ValueError("Trend dates outside cash data")
    calendar = pd.DatetimeIndex(days[start:stop]).union(trend.index)
    book = trend.reindex(calendar, fill_value=0)
    month = days.astype("datetime64[M]")
    stock, funds = np.zeros(len(p.keys)), np.zeros(2)
    solo = nav = capital
    pending = None
    rows = []
    costs = trading.Costs(exchange=0.0000317, times=rules.cost)  # NSE 0.00307% and SEBI 0.0001%
    for day, pnl, peak in book[["pnl", "peak"]].itertuples():
        d = days.searchsorted(day.to_datetime64())
        quoted = days[d] == day.to_datetime64()
        previous = stock.sum() + funds.sum()
        cash = nav - previous
        rf = data.cash[d if quoted else d - 1]
        if quoted and month[d] != month[d - 1]:
            t = d - 1
            pending = orders(data, t, nav * rules.fraction, stock, funds, rules)
        trade = quoted and pending is not None and d == t + rules.delay
        to_trade = 1.0 + p.to_trade[d].astype(float) if quoted else 1.0
        fund_move = 1.0 + data.fund_return[d] if quoted else 1.0
        stock *= to_trade
        funds *= fund_move
        fees = turnover = buys = 0.0
        if trade:
            diff, etf, liquidate = pending
            # Change in market value of the order between sizing and execution, excluding any cash dividend.
            old = p.price[t] / p.adjust[t]
            vwap = p.price[d] / p.adjust[d] / (1 + p.after[d])
            move = diff * np.divide(vwap, old, out=np.zeros_like(diff), where=old > 0)
            move[~p.can_trade[d]] = 0
            move = np.maximum(move, -stock)
            exit_all = liquidate[:-2] & p.can_trade[d]
            move[exit_all] = -stock[exit_all]
            which = np.flatnonzero(move)
            size = abs(move[which])
            fee = size * costs.rate(
                move[which] > 0, size, f.half_spread[t, which], f.volatility[t, which], f.traded[t, which]
            )
            stock += move
            # ETF fills use the next closing mark plus a separate all-in friction allowance.
            fund_factor = np.divide(data.funds[d], data.funds[t], out=np.zeros(2), where=data.funds[t] > 0)
            if data.split is not None:
                fund_factor *= data.split[t] / data.split[d]
            flow = np.where(liquidate[-2:], -funds, etf * fund_factor)
            flow[~np.isfinite(data.funds[d])] = 0
            flow = np.maximum(flow, -funds)
            etf_fee = rules.cost * (abs(flow) * 0.0015 + (flow != 0) * 40)
            funds += flow
            fees, turnover = fee.sum() + etf_fee.sum(), size.sum() + abs(flow).sum()
            buys = move[move > 0].sum() + flow[flow > 0].sum()
            if log is not None:
                for k, amount, charge in zip(p.keys[which], move[which], fee):
                    log.append((days[t], days[d], str(k), amount, charge))
                for k, amount, charge in zip(("GOLDBEES", "NIFTYBEES"), flow, etf_fee):
                    if amount:
                        log.append((days[t], days[d], k, amount, charge))
            pending = None
        else:
            move = flow = 0.0
        if quoted:
            stock *= 1.0 + p.after[d]
        held = stock.sum() + funds.sum()
        added = held - previous - np.sum(move) - np.sum(flow) - fees
        interest = rf if rules.earn_cash else 0.0
        combined = pnl + added + cash * interest
        alone = pnl + solo * interest
        available = min(cash, nav + combined - held)
        prefunded = cash - buys - fees + min(0, pnl)
        rows.append(
            (
                alone / solo,
                combined / nav,
                added / nav,
                rf,
                fees,
                turnover,
                held,
                stock.sum(),
                available,
                peak,
                nav + combined,
                solo + alone,
                prefunded,
            )
        )
        nav += combined
        solo += alone
        if not np.isfinite(nav) or min(nav, solo, available) <= 0:
            raise ValueError(f"Invalid NAV or cash on {days[d]}")
    return pd.DataFrame(
        rows,
        index=book.index,
        columns=[
            "solo",
            "combined",
            "addition",
            "rf",
            "fees",
            "traded",
            "held",
            "stocks",
            "available",
            "peak",
            "nav",
            "base",
            "prefunded",
        ],
    )
