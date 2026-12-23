"""Shared report content, terminal/HTML rendering, and trade-log export."""

from __future__ import annotations

import csv
import io
import math
import os
import sys
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

import numpy as np

from . import columns
from .backtest import IST_OFFSET
from .metrics import (
    Performance,
    benchmark_daily_returns,
    distribution_analysis,
    yearly_comparison,
    moments,
    rolling_analysis,
    worst_drawdowns,
)
from .page import render_page, write_page

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True, slots=True)
class Row:
    label: str
    value: str
    note: str = ""
    sign: int | None = None
    sub: bool = False


@dataclass(frozen=True, slots=True)
class Section:
    title: str
    rows: list[Row]


@dataclass(frozen=True, slots=True)
class ReportContent:
    title: str
    subtitle: str
    cards: list[Row]
    overview: list[Row]
    sections: list[Section]
    benchmark: list[Row]
    monthly: dict
    annual: dict
    monthly_points: dict
    annual_points: dict
    extended: dict
    footer: str


def _polarity(value):
    try:
        if value > 0:
            return 1
        if value < 0:
            return -1
    except TypeError:
        pass
    return None


def _extended_report(performance):
    benchmark = benchmark_daily_returns(performance)
    initial = performance.metrics["initial"]

    def cumulative(values, log=False):
        output = []
        current = initial
        for value in values:
            current *= 1 + value
            output.append(math.log(current / initial) if log else current)
        return output

    _, strategy_sd, _, _ = moments(performance.returns)
    _, benchmark_sd, _, _ = moments(benchmark)
    volatility_scale = strategy_sd / benchmark_sd if benchmark_sd else 0.0
    return {
        "dailyTimes": [
            int(datetime.combine(day, time.min, tzinfo=timezone.utc).timestamp())
            for day in performance.days
        ],
        "rolling": rolling_analysis(performance),
        "eoy": yearly_comparison(performance),
        "worstDrawdowns": worst_drawdowns(performance),
        "distributions": distribution_analysis(performance),
        "logReturns": {
            "strategy": cumulative(performance.returns, log=True),
            "benchmark": cumulative(benchmark, log=True),
        },
        "volatilityMatched": {
            "strategy": performance.day_equity,
            "benchmark": cumulative(benchmark),
            "matched": cumulative([value * volatility_scale for value in benchmark]),
        },
    }


def _signed_or_na(value):
    return "n/a" if value is None else f"{value:+,.0f}"


def _date_or_blank(day):
    return f"{day:%d %b %Y}" if day else ""


def _track_record(sessions_needed, sessions_per_year):
    """How long the record must run for the Sharpe ratio to be significant."""
    if sessions_needed == 0:
        return "already met"
    if not math.isfinite(sessions_needed):
        return "not attainable at observed SR"
    return f"{sessions_needed / sessions_per_year:.2f} years"


def _overview_rows(kw):
    return [
        Row("Period", f"{kw['d0']:%d %b %Y} → {kw['d1']:%d %b %Y}", f"{kw['years']:.2f} years"),
        Row("Initial balance", f"{kw['initial']:,.0f}", kw["initial_source"]),
        Row("Final equity (mark-to-market)", f"{kw['final']:,.0f}", f"realized {kw['final_realized']:,.0f}"),
        Row("Net P/L", f"{kw['pnl']:+,.0f}", f"open positions {kw['final_unrealized']:+,.0f}", _polarity(kw["pnl"])),
    ]


def _return_rows(kw):
    """Returns and session statistics."""
    return [
        Row("Total return", f"{kw['total']:+.2%}", "cumulative", _polarity(kw["total"])),
        Row("CAGR", f"{kw['cagr']:+.2%}", "compound annual growth rate", _polarity(kw["cagr"])),
        Row("Annualized return", f"{kw['ann_ret']:+.2%}", f"arithmetic mean × {kw['ppy']:.0f} sessions", _polarity(kw["ann_ret"])),
        Row("Annualized volatility", f"{kw['ann_vol']:.2%}", f"daily stdev × √{kw['ppy']:.0f}"),
        Row("Best session", f"{kw['best_day_r']:+.2%}", f"{kw['best_day']:%d %b %Y}", _polarity(kw["best_day_r"])),
        Row("Worst session", f"{kw['worst_day_r']:+.2%}", f"{kw['worst_day']:%d %b %Y}", _polarity(kw["worst_day_r"])),
        Row("Positive sessions", f"{kw['pos_days'] / kw['n_days']:.1%}", f"{kw['pos_days']} of {kw['n_days']}"),
        Row("Positive months", f"{kw['pos_months'] / len(kw['monthly']):.1%}", f"{kw['pos_months']} of {len(kw['monthly'])}"),
    ]


def _risk_rows(kw):
    """Risk-adjusted ratios."""
    return [
        Row("Sharpe ratio", f"{kw['sharpe']:.2f}", f"risk-free rate {kw['rf']:.2%}"),
        Row("Sortino ratio", f"{kw['sortino']:.2f}", f"minimum acceptable return {kw['mar']:.1%}"),
        Row("Calmar ratio", f"{kw['calmar']:.2f}", "CAGR / |maximum drawdown|"),
        Row("Omega ratio", f"{kw['omega']:.2f}", f"target {kw['mar']:.1%}"),
        Row("Ulcer index", f"{kw['ulcer']:.2f}%", "RMS of percentage drawdown"),
        Row("Ulcer performance index", f"{kw['upi']:.2f}", "return / Ulcer index"),
        Row("Recovery factor", f"{kw['recovery']:.2f}", "total return / maximum drawdown"),
    ]


def _drawdown_rows(kw):
    """The worst, longest and current drawdowns, then the five deepest episodes."""
    rows = [
        Row("Maximum drawdown", f"{kw['maxdd']:,.0f}", "account currency", _polarity(kw["maxdd"])),
        Row("Maximum drawdown %", f"{kw['maxdd_pct']:.2%}", "of prior equity peak", _polarity(kw["maxdd_pct"])),
        Row("Peak → trough", f"{kw['maxdd_peak']:%d %b %Y} → {kw['maxdd_trough']:%d %b %Y}", f"{kw['maxdd_len_days']} days"),
        Row("Recovered", kw["maxdd_rec"]),
        Row("Current drawdown", f"{kw['cur_dd']:.2%}", f"{kw['cur_days']} days underwater", _polarity(kw["cur_dd"])),
        Row("Average drawdown", f"{kw['avg_dd']:,.0f}", f"{kw['avg_dd_pct']:.2f}% across {kw['n_ep']} episodes"),
        Row("Longest drawdown", f"{kw['longest_days']} days", f"{kw['longest_fills']} bars below a high"),
        Row("Time underwater", f"{kw['underwater_pct']:.1%}", f"{kw['underwater_days']} of {kw['span_days']} days"),
    ]
    for index, depth in enumerate(kw["top5"], 1):
        percentage = depth / kw["peak_at_episode"][index - 1] * 100
        rows.append(Row(f"#{index} deepest", f"{depth:,.0f}", f"{percentage:.2f}% of episode peak", _polarity(depth), True))
    return rows


def _cost_rows(kw):
    trades = kw["trades"]
    return [
        Row("Cost model", kw["cost_model"], "slippage is included in fill prices"),
        Row("Total fees", f"{kw['total_fees']:,.0f}", f"{kw['total_fees'] / trades['n']:,.0f} per closed trade" if trades["n"] else ""),
        Row("Fees / gross winning trades", f"{kw['total_fees'] / kw['gross_win']:.1%}" if kw["gross_win"] else "n/a"),
    ]


def _trade_rows(kw):
    trades = kw["trades"]
    return [
        Row("Closed trades", f"{trades['n']:,}", f"{trades['n'] / kw['years']:.0f} per year"),
        Row("Winning closed trades", f"{trades['win_rate']:.1%}", f"{trades['wins']}W / {trades['losses']}L"),
        Row("Average win", f"{trades['avg_win']:+,.0f}", sign=_polarity(trades["avg_win"])),
        Row("Average loss", f"{trades['avg_loss']:+,.0f}", sign=_polarity(trades["avg_loss"])),
        Row("Payoff ratio", f"{trades['payoff']:.2f}", "average winning / losing closed trade"),
        Row("Expectancy per closed trade", f"{trades['expectancy']:+,.0f}", sign=_polarity(trades["expectancy"])),
        Row("Geometric growth per trade", f"{kw['trade_growth']:+.3%}", "compounded mean of P&L / equity before entry", _polarity(kw["trade_growth"])),
        Row("Largest win", _signed_or_na(trades["max_win"]), _date_or_blank(kw["max_win_date"])),
        Row("Largest loss", _signed_or_na(trades["max_loss"]), _date_or_blank(kw["max_loss_date"])),
        Row("Longest win streak", f"{trades['max_win_streak']}", "consecutive closed trades"),
        Row("Longest loss streak", f"{trades['max_loss_streak']}", "consecutive closed trades"),
        Row("Average holding period", f"{trades['avg_hold_days']:.1f} days", f"{trades['avg_hold_bars']:.0f} bars"),
        Row("Time in market", f"{kw['exposure']:.1%}", "bars holding a position"),
        Row("Trade profit factor", f"{kw['profit_factor']:.2f}", "gross winning / losing closed-trade P&L"),
    ]


def _distribution_rows(kw):
    """Return distribution and tail risk."""
    return [
        Row("VaR 95 (one session)", f"{kw['var95']:.2%}", "historical 5% left tail", _polarity(kw["var95"])),
        Row("VaR 99 (one session)", f"{kw['var99']:.2%}", "historical 1% left tail", _polarity(kw["var99"])),
        Row("CVaR 95", f"{kw['cvar95']:.2%}", "mean return beyond VaR 95", _polarity(kw["cvar95"])),
        Row("CVaR 99", f"{kw['cvar99']:.2%}", "mean return beyond VaR 99", _polarity(kw["cvar99"])),
        Row("Skewness", f"{kw['skew']:.2f}", "negative values indicate left-tail risk"),
        Row("Excess kurtosis", f"{kw['kurt'] - 3:.2f}", "positive values indicate fat tails"),
        Row("Tail ratio", f"{kw['tail']:.2f}", "|95th percentile| / |5th percentile|"),
        Row("Best / worst month", f"{kw['best_m']:+.2%} / {kw['worst_m']:+.2%}"),
    ]


def _significance_rows(kw):
    """Statistical significance of the Sharpe ratio."""
    rows = [
        Row("Probabilistic Sharpe ratio", f"{kw['psr']:.1%}", "probability true Sharpe exceeds zero"),
        Row("Track record", f"{kw['n_days']:,} sessions", f"{kw['years']:.2f} years"),
        Row("Minimum track record for SR 1.0", _track_record(kw["mintrl"], kw["ppy"]), "95% confidence"),
    ]
    if kw["trials"]:
        rows.extend((
            Row("Expected maximum Sharpe", f"{kw['emax']:.2f}", f"{kw['trials']:,} strategy trials"),
            Row("Deflated Sharpe ratio", f"{kw['dsr']:.1%}", "adjusted for multiple testing"),
        ))
    return rows


def _benchmark_rows(bench):
    return [
        Row("Buy & hold total return", f"{bench['total']:+.2%}", f"{bench['final']:,.0f} final equity", _polarity(bench["total"])),
        Row("Buy & hold CAGR", f"{bench['cagr']:+.2%}", sign=_polarity(bench["cagr"])),
        Row("Buy & hold max drawdown", f"{bench['maxdd']:.2%}"),
        Row("Buy & hold Sharpe", f"{bench['sharpe']:.2f}"),
        Row("Information ratio", f"{bench['ir']:.2f}", "active return / tracking error"),
        Row("Tracking error", f"{bench['te']:.2%}"),
        Row("Beta", f"{bench['beta']:.2f}"),
        Row("Correlation", f"{bench['corr']:.2f}", "daily returns"),
        Row("Jensen alpha", f"{bench['alpha']:+.2%}", "annualized, risk-free adjusted", _polarity(bench["alpha"])),
        Row("Up / down capture", f"{bench['up_cap']:.0%} / {bench['down_cap']:.0%}"),
    ]


def build_report(performance: Performance) -> ReportContent:
    kw = performance.metrics
    trades = kw["trades"]
    benchmark = _benchmark_rows(kw["bench"]) if kw["bench"] else []
    footer = (
        f"Equity is marked to market at each close. Return-based statistics use daily account returns; "
        f"trade statistics use FIFO closed round trips. Sharpe and Sortino annualize by √{kw['ppy']:.0f} sessions."
    )
    return ReportContent(
        title=f"{kw['strategy']} · {kw['data']}",
        subtitle=f"{kw['n_bars']:,} bars · {kw['n_days']:,} sessions · {kw['n_trades']:,} closed trades",
        cards=[
            Row("Final equity", f"{kw['final']:,.0f}", f"started at {kw['initial']:,.0f}"),
            Row("Net P/L", f"{kw['pnl']:+,.0f}", f"{kw['total']:+.2%} total", _polarity(kw["pnl"])),
            Row("CAGR", f"{kw['cagr']:+.2%}", f"{kw['years']:.2f} years", _polarity(kw["cagr"])),
            Row("Sharpe ratio", f"{kw['sharpe']:.2f}"),
            Row("Maximum drawdown", f"{kw['maxdd_pct']:.2%}", sign=_polarity(kw["maxdd_pct"])),
            Row("Closed-trade win rate", f"{trades['win_rate']:.1%}", f"{trades['wins']}W / {trades['losses']}L"),
            Row("Trade profit factor", f"{kw['profit_factor']:.2f}"),
            Row("Growth per trade", f"{kw['trade_growth']:+.3%}", "geometric mean", _polarity(kw["trade_growth"])),
            Row("Time underwater", f"{kw['underwater_pct']:.1%}"),
        ],
        overview=_overview_rows(kw),
        sections=[
            Section("Returns", _return_rows(kw)),
            Section("Risk-adjusted performance", _risk_rows(kw)),
            Section("Drawdown", _drawdown_rows(kw)),
            Section("Costs", _cost_rows(kw)),
            Section("Closed-trade statistics", _trade_rows(kw)),
            Section("Return distribution", _distribution_rows(kw)),
            Section("Statistical significance", _significance_rows(kw)),
        ],
        benchmark=benchmark,
        monthly=kw["monthly"],
        annual=kw["annual"],
        monthly_points=kw["monthly_points"],
        annual_points=kw["annual_points"],
        extended=_extended_report(performance),
        footer=footer,
    )


def print_report(report: ReportContent) -> None:
    colored = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None

    def style(text, code):
        return f"\033[{code}m{text}\033[0m" if colored else text

    def signed(value, sign):
        if not sign:
            return value
        return style(value, 32 if sign > 0 else 31)

    def print_row(row):
        value = signed(f"{row.value:>18}", row.sign)
        note = style(row.note, 2)
        print(f"  {row.label:<36} {value}  {note}")

    print(style(f"\n{report.title}", "1;36"))
    print(style(report.subtitle, 2))
    for row in report.overview:
        print_row(row)
    for section in report.sections:
        print(style(f"\n{section.title.upper()}", "1;36"))
        for row in section.rows:
            print_row(row)
    if report.benchmark:
        print(style("\nVERSUS BUY & HOLD", "1;36"))
        for row in report.benchmark:
            print_row(row)
    print(style("\nMONTHLY RETURNS", "1;36"))
    print(f"  {'Year':<6} " + " ".join(f"{month:>8}" for month in MONTHS) + f" {'Year':>9}")
    for year in sorted(report.annual):
        cells = []
        for month in range(1, 13):
            value = report.monthly.get((year, month))
            cells.append(
                signed(f"{value:+8.2%}", _polarity(value))
                if value is not None
                else " " * 8
            )
        annual = signed(f"{report.annual[year]:+9.2%}", _polarity(report.annual[year]))
        print(f"  {year:<6} " + " ".join(cells) + f" {annual}")
    print(style(f"\n{report.footer}\n", 2))


def _row_payload(row: Row) -> dict:
    return {
        "label": row.label,
        "value": row.value,
        "note": row.note,
        "sign": row.sign,
        "sub": row.sub,
    }


def _monthly_payload(monthly: dict, annual: dict) -> dict:
    return {
        "values": [
            {"year": year, "month": month, "value": value}
            for (year, month), value in sorted(monthly.items())
        ],
        "annual": [
            {"year": year, "value": value} for year, value in sorted(annual.items())
        ],
    }


def report_payload(report: ReportContent) -> dict:
    return {
        "title": report.title,
        "subtitle": report.subtitle,
        "cards": [_row_payload(row) for row in report.cards],
        "overview": [_row_payload(row) for row in report.overview],
        "sections": [
            {"title": section.title, "rows": [_row_payload(row) for row in section.rows]}
            for section in report.sections
        ],
        "benchmark": [_row_payload(row) for row in report.benchmark],
        "monthly": _monthly_payload(report.monthly, report.annual),
        "monthlyPoints": _monthly_payload(
            report.monthly_points, report.annual_points
        ),
        "extended": report.extended,
        "footer": report.footer,
    }


def _stamp(dt):
    """Chart time: the bar's wall-clock time read as UTC."""
    return int(dt.replace(tzinfo=timezone.utc).timestamp())


def _drawdown(equity, initial) -> np.ndarray:
    """Underwater percentage of each equity value, the initial balance as first peak."""
    equity = np.asarray(equity, dtype=float)
    peak = np.maximum.accumulate(np.concatenate(([initial], equity)))[1:]
    return np.where(peak != 0, (equity / np.where(peak != 0, peak, 1) - 1) * 100, 0.0)


# The backtest columns the UI reads; roll_gap is folded into the benchmark.
BACKTEST_COLUMNS = ("open", "high", "low", "close")


def series_columns(result) -> bytes:
    """The UI's per-bar series as a column file (docs/protocol/results.md): prices,
    observations, fills and working orders from the backtest, plus the account
    and the round trips."""
    backtest = result.backtest
    ids = list(backtest.ids)
    index = {tag: i for i, tag in enumerate(ids)}

    def intern(tag: str) -> int:
        if tag not in index:
            index[tag] = len(ids)
            ids.append(tag)
        return index[tag]

    trades = result.account.trades
    bars = result.bars

    def opened(trade) -> str:
        side = 1 if trade.direction == "long" else -1
        return next((fill.tag for fill in bars[trade.entry_i].fills if fill.side == side), "")

    data = {
        "time": backtest.columns["time"] + IST_OFFSET,
        **{name: backtest.columns[name] for name in BACKTEST_COLUMNS},
        **{name: values for name, values in backtest.columns.items() if name.startswith(("obs.", "fill.", "order."))},
        "equity": np.asarray(result.account.equity),
        "drawdown": _drawdown(result.account.equity, result.performance.metrics["initial"]),
        "position": np.asarray(result.account.net_qty),
        "trade.entry": [trade.entry_i for trade in trades],
        "trade.exit": [trade.exit_i for trade in trades],
        "trade.side": [1 if trade.direction == "long" else -1 for trade in trades],
        "trade.qty": [trade.quantity for trade in trades],
        "trade.entryPrice": [trade.entry_price for trade in trades],
        "trade.exitPrice": [trade.exit_price for trade in trades],
        "trade.points": [trade.points for trade in trades],
        "trade.pnl": [trade.pnl for trade in trades],
        "trade.opened": [intern(opened(trade)) for trade in trades],
        "trade.closed": [intern(trade.exit_tag) for trade in trades],
    }
    return columns.write(data, {"ids": ids})


def sparkline(equity, points=64) -> list[float]:
    """Equity sampled at `points` evenly spaced bars, for a list thumbnail."""
    step = max(1, len(equity) // points)
    return [round(value, 2) for value in equity[::step]] + [round(equity[-1], 2)]


def chart_payload(result, *, include_candles=False) -> dict:
    """Always supply account curves; optionally supply the candle pane."""
    bars = result.bars
    account = result.account
    initial = result.performance.metrics["initial"]
    payload = {
        "showCandles": include_candles,
        "times": [_stamp(bar.dt) for bar in bars],
        "equity": account.equity,
        "drawdown": _drawdown(account.equity, initial).tolist(),
        "candles": [],
        "overlays": {},
        "markers": [],
        "fills": {},
    }
    if not include_candles:
        return payload

    lows = [bar.low for bar in bars if bar.low is not None]
    highs = [bar.high for bar in bars if bar.high is not None]
    padding = 0.1 * (max(highs) - min(lows))
    lower, upper = min(lows) - padding, max(highs) + padding
    for name, values in sorted(result.backtest.observations.items()):
        present = values[np.isfinite(values)]
        if present.size and present.min() >= lower and present.max() <= upper:
            payload["overlays"][name] = [value if math.isfinite(value) else None for value in values.tolist()]

    payload["candles"] = [
        [bar.open, bar.high, bar.low, bar.close] for bar in bars
    ]
    for bar in bars:
        for fill in bar.fills:
            timestamp = _stamp(bar.dt)
            payload["markers"].append({
                "time": timestamp,
                "position": "belowBar" if fill.side > 0 else "aboveBar",
                "color": "#2563eb" if fill.side > 0 else "#d97706",
                "shape": "arrowUp" if fill.side > 0 else "arrowDown",
            })
            payload["fills"].setdefault(str(timestamp), []).append(
                f"{fill.tag or 'Fill'} · {fill.qty:g} units @ "
                f"{fill.price:,.2f} · fee {fill.fee:,.2f}"
            )
    return payload


def _page_data(report: ReportContent, chart) -> dict:
    return {"REPORT_DATA": report_payload(report), "CHART_DATA": chart}


def render_html(report: ReportContent, chart) -> str:
    """The self-contained report page. All markup lives in templates/report.html."""
    return render_page("report", title=report.title, data=_page_data(report, chart))


def write_html(path: Path, report: ReportContent, *, chart) -> None:
    write_page(path, "report", title=report.title, data=_page_data(report, chart))


def trade_log_csv(entries: list[dict]) -> str:
    """The trade log as CSV text, timestamps in IST."""
    fields = ["timestamp", "action", "order_id", "side", "quantity", "price", "fee"]
    ist = timezone(timedelta(hours=5, minutes=30))
    file = io.StringIO(newline="")
    writer = csv.DictWriter(file, fieldnames=fields)
    writer.writeheader()
    for entry in entries:
        timestamp = entry["timestamp"]
        timestamp = (
            timestamp.replace(tzinfo=ist) if timestamp.tzinfo is None else timestamp.astimezone(ist)
        )
        writer.writerow({
            "timestamp": timestamp.isoformat(sep=" "),
            "action": entry["action"],
            "order_id": entry.get("tag") or entry["action"],
            "side": entry["side"],
            "quantity": entry["qty"],
            "price": entry["price"],
            "fee": entry["fee"],
        })
    return file.getvalue()


def write_trade_log(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(trade_log_csv(entries), newline="")
