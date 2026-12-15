"""Monte Carlo report content, data-driven insights, and self-contained HTML."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from .montecarlo import MonteCarloAnalysis
from .page import write_page


def _finite(value) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def pct(value, digits=2):
    return f"{float(value):+,.{digits}f}%" if _finite(value) else "—"


def pct_plain(value, digits=2):
    return f"{float(value):.{digits}f}%" if _finite(value) else "—"


def money(value):
    return f"{float(value):,.0f}" if _finite(value) else "—"


def compact_money(value):
    if not _finite(value):
        return "—"
    value = float(value)
    for divisor, suffix in ((1e7, "Cr"), (1e5, "L"), (1e3, "K")):
        if abs(value) >= divisor:
            return f"{value / divisor:,.2f}{suffix}"
    return f"{value:,.0f}"


def number(value, digits=2):
    return f"{float(value):,.{digits}f}" if _finite(value) else "—"


def signed_number(value, digits=2):
    return f"{float(value):+,.{digits}f}" if _finite(value) else "—"


def _tone(value):
    if not _finite(value):
        return "neutral"
    return "positive" if value > 0 else "negative" if value < 0 else "neutral"


def _round(values, digits=6):
    return [round(float(value), digits) if _finite(value) else None for value in values]


def _sanitize(value):
    if isinstance(value, dict):
        return {key: _sanitize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize(item) for item in value]
    if isinstance(value, (np.floating, float)):
        return float(value) if math.isfinite(float(value)) else None
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.bool_):
        return bool(value)
    return value


def _table(columns, rows, align=None):
    return {
        "columns": columns,
        "rows": rows,
        "align": align or ["text"] + ["num"] * (len(columns) - 1),
    }


def _metric_row(label, summary, kind, digits=2):
    def fmt(value):
        if kind == "pct":
            return pct(value, digits)
        if kind == "pct_plain":
            return pct_plain(value, digits)
        if kind == "money":
            return money(value)
        if kind == "int":
            return f"{value:,.0f}" if _finite(value) else "—"
        if kind == "ratio":
            return number(value, digits)
        return number(value, digits)

    return [
        label,
        fmt(summary.get("actual")),
        fmt(summary.get("mean")),
        fmt(summary.get("p50")),
        fmt(summary.get("p5")),
        fmt(summary.get("p25")),
        fmt(summary.get("p75")),
        fmt(summary.get("p95")),
        fmt(summary.get("p99")),
        fmt(summary.get("std")),
        fmt(summary.get("skew")),
        fmt(summary.get("excess_kurtosis")),
        pct_plain(summary.get("rank", float("nan")) * 100.0, 0)
        if _finite(summary.get("rank"))
        else "—",
    ]


def _acf(values, lag):
    array = np.asarray(values, dtype=np.float64)
    centered = array - array.mean()
    denominator = float(np.dot(centered, centered))
    if denominator <= 0 or lag >= len(centered):
        return 0.0
    if lag == 0:
        return 1.0
    return float(np.dot(centered[lag:], centered[:-lag]) / denominator)


def _insights(analysis: MonteCarloAnalysis) -> tuple[dict, list[dict]]:
    summaries = analysis.summaries
    cagr = summaries["cagr"]
    drawdown = summaries["max_dd_pct"]
    probabilities = {row["label"]: row["p"] for row in analysis.probabilities}
    p_profit = probabilities["Total return > 0"]
    p_dd20 = probabilities["Max drawdown > 20%"]
    p_dd30 = probabilities["Max drawdown > 30%"]
    rank = cagr["rank"]

    if p_profit >= 0.95 and p_dd20 <= 0.10 and 0.20 <= rank <= 0.80:
        verdict = {
            "label": "Favourable",
            "tone": "positive",
            "text": "Most resampled paths remain profitable and the historical CAGR is not an extreme outcome.",
        }
    elif p_profit >= 0.80 and p_dd30 <= 0.25:
        verdict = {
            "label": "Mixed",
            "tone": "warn",
            "text": "Most resampled paths remain profitable, but drawdown tails are wide enough to matter for sizing.",
        }
    else:
        verdict = {
            "label": "Tail-sensitive",
            "tone": "negative",
            "text": "A meaningful share of resampled paths lose money or suffer deep drawdowns. Treat the headline result as fragile.",
        }

    insights: list[dict] = []

    if _finite(rank):
        if rank >= 0.85:
            text = (
                f"The historical CAGR sits at the {rank * 100:.0f}th percentile of resampled paths. "
                "It is high relative to this conditional bootstrap, but that alone does not imply "
                "lower forward returns."
            )
            tone = "warn"
        elif rank <= 0.15:
            text = (
                f"The historical CAGR sits at the {rank * 100:.0f}th percentile of resampled paths. "
                "It is low relative to this conditional bootstrap, but that alone does not imply "
                "higher forward returns."
            )
            tone = "neutral"
        else:
            text = (
                f"The historical CAGR sits at the {rank * 100:.0f}th percentile of resampled paths, "
                "close to the centre of this conditional distribution."
            )
            tone = "neutral"
        insights.append({"title": "Historical percentile", "text": text, "tone": tone})

    insights.append({
        "title": "Drawdown tail",
        "text": (
            f"Median max drawdown is {pct_plain(drawdown['p50'])}; the severe 5% tail is "
            f"{pct_plain(drawdown['p5'])} and CVaR95 is {pct_plain(drawdown['cvar95'])}. "
            f"The probability of a drawdown deeper than 20% is {pct_plain(p_dd20 * 100, 1)} "
            f"and deeper than 30% is {pct_plain(p_dd30 * 100, 1)}."
        ),
        "tone": "negative" if p_dd20 > 0.15 else "warn" if p_dd20 > 0.05 else "neutral",
    })

    insights.append({
        "title": "Downside frequency",
        "text": (
            f"{pct_plain(p_profit * 100, 1)} of paths finish above the initial balance; "
            f"{pct_plain(probabilities['CAGR < 0'] * 100, 1)} have a negative CAGR. "
            "A positive median is not the same as a safe path: inspect the left tail before increasing size."
        ),
        "tone": "negative" if p_profit < 0.85 else "warn" if p_profit < 0.95 else "positive",
    })

    if analysis.daily_sensitivity:
        by_block = {str(row["label"]): row for row in analysis.daily_sensitivity}
        iid = by_block.get("1")
        blocked = by_block.get(str(analysis.config.block)) or by_block.get("10")
        if iid and blocked:
            dd_shift = blocked["drawdown"]["p5"] - iid["drawdown"]["p5"]
            cagr_shift = blocked["cagr"]["p50"] - iid["cagr"]["p50"]
            if abs(dd_shift) < 1.0 and abs(cagr_shift) < 1.0:
                text = (
                    "IID and blocked daily resampling produce similar median CAGR and severe "
                    "drawdown summaries for this sample. Large block-driven differences are "
                    "not evident in these particular summaries."
                )
            else:
                text = (
                    f"Blocking changes the severe drawdown tail by {signed_number(dd_shift)} points and "
                    f"median CAGR by {signed_number(cagr_shift)} points versus IID. "
                    "The summaries are sensitive to blocking; do not treat the two schemes as interchangeable."
                )
            insights.append({"title": "Block dependence", "text": text, "tone": "neutral"})

    metrics = analysis.performance_metrics
    trade = analysis.trade
    if trade["available"]:
        insights.append({
            "title": "Trade cross-check",
            "text": (
                f"Compounding the {analysis.n_trades} closed round trips in {trade['block']}-trade blocks "
                f"gives a median total return of {pct(trade['total_return']['p50'])} and a median "
                f"realized drawdown of {pct_plain(trade['max_dd_pct']['p50'])}. "
                f"{pct_plain(trade['p_profit'] * 100, 1)} of trade-basis paths are profitable. "
                "This realized-only view ignores intra-trade mark-to-market; use it as a consistency check."
            ),
            "tone": "neutral",
        })

    if analysis.n_trades:
        top5 = trade["top5_share"] * 100
        if top5 > 30:
            text = (
                f"The largest winning trades (up to five) supply {top5:.1f}% of gross winning P&L. "
                "The edge is concentrated; removing a handful of outliers would change the conclusion."
            )
            tone = "warn"
        else:
            text = (
                f"The largest winners (up to five) supply {top5:.1f}% of gross winning P&L. "
                "Profit attribution is reasonably broad."
            )
            tone = "positive"
        insights.append({"title": "Concentration", "text": text, "tone": tone})

    # Cost drag is expressed against gross winning P&L, matching the base report.
    trade_stats = metrics.get("trades", {})
    total_fees = float(metrics.get("total_fees", 0.0))
    gross_win = float(metrics.get("gross_win", 0.0))
    if gross_win > 0:
        share = total_fees / gross_win * 100
        insights.append({
            "title": "Cost drag",
            "text": (
                f"Execution costs total {money(total_fees)} ({compact_money(total_fees / metrics['years'])} per year), "
                f"equal to {share:.1f}% of gross winning P&L across {trade_stats.get('n', analysis.n_trades)} closed trades. "
                "All simulated returns are already net of the configured fee and slippage model."
            ),
            "tone": "warn" if share > 5 else "neutral",
        })

    horizon = next((row for row in analysis.horizons if row["label"] == "1 year"), None)
    if horizon and horizon.get("available"):
        insights.append({
            "title": "First-year risk",
            "text": (
                f"Over the first {horizon['horizon']} sessions, {pct_plain(horizon['p_profit'] * 100, 1)} of paths are profitable. "
                f"Median return is {pct(horizon['return']['p50'])} and the 5th percentile is "
                f"{pct(horizon['return']['p5'])}. Median first-year max drawdown is "
                f"{pct_plain(horizon['drawdown']['p50'])}."
            ),
            "tone": "neutral" if horizon["p_profit"] >= 0.85 else "warn",
        })

    ruin = probabilities["Equity below 50% of initial"]
    ruin25 = probabilities["Equity below 25% of initial"]
    ruin10 = probabilities["Equity below 10% of initial"]
    minimum = np.asarray(analysis.samples["min_equity"], dtype=np.float64)
    worst_min_equity = float(minimum.min() / analysis.initial * 100.0)
    if ruin > 0:
        ruin_text = (
            f"{pct_plain(ruin * 100, 2)} of paths breach 50% of the initial balance; "
            f"{pct_plain(ruin25 * 100, 2)} breach 25% and {pct_plain(ruin10 * 100, 2)} breach 10%. "
            f"The worst simulated minimum equity is {pct_plain(worst_min_equity, 1)} of initial. "
        )
    else:
        ruin_text = (
            "No resampled path breaches 50%, 25%, or 10% of the initial balance. "
            f"The worst simulated minimum equity is {pct_plain(worst_min_equity, 1)} of initial. "
        )
    insights.append({
        "title": "Ruin risk",
        "text": (
            ruin_text
            + "Ruin is measured on the mark-to-market path, not just the terminal balance."
        ),
        "tone": "negative" if ruin >= 0.01 else "warn" if ruin > 0 else "positive",
    })

    near_five = math.sqrt(0.05 * 0.95 / analysis.config.paths) * 100
    near_half = math.sqrt(0.50 * 0.50 / analysis.config.paths) * 100
    insights.append({
        "title": "Monte Carlo error",
        "text": (
            f"With {analysis.config.paths:,} paths, a probability near 50% carries a standard error "
            f"of about {near_half:.2f} percentage points; one near 5% carries about "
            f"{near_five:.2f}. Percentiles have wider error than the median; read tail "
            "differences accordingly."
        ),
        "tone": "neutral",
    })

    return verdict, insights


def _cards(analysis: MonteCarloAnalysis) -> list[dict]:
    summaries = analysis.summaries
    probabilities = {row["label"]: row["p"] for row in analysis.probabilities}
    cagr = summaries["cagr"]
    drawdown = summaries["max_dd_pct"]
    return [
        {
            "label": "Base CAGR",
            "value": pct(cagr["actual"]),
            "note": "historical ordered path",
            "tone": _tone(cagr["actual"]),
        },
        {
            "label": "Median CAGR",
            "value": pct(cagr["p50"]),
            "note": "block bootstrap",
            "tone": _tone(cagr["p50"]),
        },
        {
            "label": "CAGR 5th percentile",
            "value": pct(cagr["p5"]),
            "note": "unfavourable tail",
            "tone": _tone(cagr["p5"]),
        },
        {
            "label": "Median max drawdown",
            "value": pct_plain(drawdown["p50"]),
            "note": "bar-level",
            "tone": "negative" if drawdown["p50"] < 0 else "neutral",
        },
        {
            "label": "Severe max drawdown",
            "value": pct_plain(drawdown["p5"]),
            "note": "5th percentile",
            "tone": "negative",
        },
        {
            "label": "P(profit)",
            "value": pct_plain(probabilities["Total return > 0"] * 100, 1),
            "note": "total return > 0",
            "tone": "positive" if probabilities["Total return > 0"] >= 0.90 else "warn",
        },
        {
            "label": "P(drawdown > 20%)",
            "value": pct_plain(probabilities["Max drawdown > 20%"] * 100, 1),
            "note": "mark-to-market",
            "tone": "negative" if probabilities["Max drawdown > 20%"] > 0.1 else "neutral",
        },
        {
            "label": "CAGR percentile",
            "value": pct_plain(cagr["rank"] * 100, 0),
            "note": "historical path",
            "tone": "neutral",
        },
    ]


def _distribution_table(analysis: MonteCarloAnalysis) -> dict:
    specs = [
        ("Total return", "total_return", "pct"),
        ("CAGR", "cagr", "pct"),
        ("Annualized volatility", "vol", "pct_plain"),
        ("Sharpe", "sharpe", "ratio"),
        ("Sortino", "sortino", "ratio"),
        ("Calmar", "calmar", "ratio"),
        ("Max drawdown", "max_dd_pct", "pct"),
        ("Max drawdown (currency)", "max_dd_amount", "money"),
        ("Longest underwater (sessions)", "longest_underwater", "int"),
        ("Terminal equity", "terminal", "money"),
    ]
    rows = []
    for label, key, kind in specs:
        if key not in analysis.summaries:
            continue
        rows.append(_metric_row(label, analysis.summaries[key], kind))
    return _table(
        [
            "Statistic",
            "Actual",
            "Mean",
            "Median",
            "p5",
            "p25",
            "p75",
            "p95",
            "p99",
            "Std",
            "Skew",
            "Ex. kurt",
            "Rank",
        ],
        rows,
    )


def _probability_table(analysis: MonteCarloAnalysis) -> dict:
    rows = [
        [
            row["label"],
            pct_plain(row["p"] * 100, 2),
            f"±{row['se'] * 100:.2f} pp" if _finite(row["se"]) else "—",
            f"{row['n']:,}",
        ]
        for row in analysis.probabilities
    ]
    return _table(["Event", "Probability", "Std. error", "Valid paths"], rows)


def _sensitivity_table(rows, *, include_method=False) -> dict:
    columns = ["Block", "Paths"]
    if include_method:
        columns.append("Method")
    columns += ["CAGR median", "CAGR p5–p95", "Max DD median", "Max DD p5–p95"]
    output = []
    for row in rows:
        record = [
            row["label"],
            f"{row['paths']:,}",
        ]
        if include_method:
            record.append(row.get("method", "circular"))
        record += [
            pct(row["cagr"]["p50"]),
            f"{pct(row['cagr']['p5'])} … {pct(row['cagr']['p95'])}",
            pct_plain(row["drawdown"]["p50"]),
            f"{pct_plain(row['drawdown']['p5'])} … {pct_plain(row['drawdown']['p95'])}",
        ]
        output.append(record)
    return _table(columns, output)


def _horizon_table(analysis: MonteCarloAnalysis) -> dict:
    rows = []
    for row in analysis.horizons:
        if not row.get("available"):
            rows.append([row["label"], "—", "—", "—", "—", "—", "—", "—"])
            continue
        rows.append([
            row["label"],
            f"{row['horizon']:,}",
            pct_plain(row["p_profit"] * 100, 1),
            pct(row["return"]["p50"]),
            pct(row["return"]["p5"]),
            pct_plain(row["drawdown"]["p50"]),
            pct_plain(row["drawdown"]["p5"]),
            pct(row["base_return"] * 100.0),
        ])
    return _table(
        ["Horizon", "Sessions", "P(profit)", "Median return", "Return p5", "Median max DD", "Max DD p5", "Base return"],
        rows,
    )


def _trade_table(analysis: MonteCarloAnalysis) -> dict:
    trade = analysis.trade
    rows = []
    if trade["n"]:
        rows.append([
            "Actual realized path",
            pct(trade["actual_total_return"]),
            pct(trade["actual_growth"], 3),
            pct_plain(trade["actual_max_dd"]),
            "—",
        ])
    if not trade["available"]:
        rows.append(["Bootstrap unavailable (needs at least two closed trades)", "—", "—", "—", "—"])
    else:
        total, growth, drawdown = trade["total_return"], trade["growth"], trade["max_dd_pct"]
        rows.append(["Median", pct(total["p50"]), pct(growth["p50"], 3), pct_plain(drawdown["p50"]), pct_plain(trade["p_profit"] * 100, 1)])
        for label, key in (("5th percentile", "p5"), ("95th percentile", "p95"), ("CVaR95", "cvar95")):
            rows.append([label, pct(total[key]), pct(growth[key], 3), pct_plain(drawdown[key]), "—"])
    return _table(["Closed-trade basis", "Total return", "Growth / trade", "Max drawdown", "P(profit)"], rows)


def _ruin_payload(analysis: MonteCarloAnalysis) -> dict:
    probabilities = {row["label"]: row for row in analysis.probabilities}
    thresholds = []
    for label, name in (
        ("50% of initial", "Equity below 50% of initial"),
        ("25% of initial", "Equity below 25% of initial"),
        ("10% of initial", "Equity below 10% of initial"),
    ):
        row = probabilities[name]
        thresholds.append(
            {
                "label": label,
                "p": round(row["p"] * 100.0, 3),
                "se": round(row["se"] * 100.0, 3),
            }
        )
    minimum = np.asarray(analysis.samples["min_equity"], dtype=np.float64)
    share = minimum / analysis.initial * 100.0
    return {
        "thresholds": thresholds,
        "median_min_equity": round(float(np.median(share)), 2),
        "worst_min_equity": round(float(share.min()), 2),
        "paths": int(analysis.config.paths),
    }


def _acf_payload(analysis: MonteCarloAnalysis) -> dict:
    returns = np.asarray(analysis_base_returns(analysis), dtype=np.float64)
    lags = list(range(1, 41))
    squared = returns**2
    return {
        "lags": lags,
        "acf": _round([_acf(returns, lag) for lag in lags], 4),
        "acf_sq": _round([_acf(squared, lag) for lag in lags], 4),
        "band": 1.96 / math.sqrt(len(returns)),
        "n": len(returns),
    }


def analysis_base_returns(analysis: MonteCarloAnalysis):
    # The report payload only needs the historical daily ACF; reconstruct it from
    # the equity fan so the analysis object does not retain another 10k x 1.2k matrix.
    history = np.asarray(analysis.fan["equity"]["history"], dtype=np.float64)
    initial = analysis.initial
    values = np.empty_like(history)
    values[0] = history[0] / initial - 1.0
    values[1:] = history[1:] / history[:-1] - 1.0
    return values


def build_payload(
    analysis: MonteCarloAnalysis,
    *,
    title: str,
    subtitle: str,
    meta: list[dict],
    timings: dict[str, float],
    cache_note: str,
) -> dict:
    verdict, insights = _insights(analysis)
    cards = _cards(analysis)
    distribution = _distribution_table(analysis)
    probabilities = _probability_table(analysis)
    bar_sensitivity = _sensitivity_table(analysis.bar_sensitivity)
    daily_sensitivity = _sensitivity_table(analysis.daily_sensitivity, include_method=True)
    horizons = _horizon_table(analysis)
    trades = _trade_table(analysis)

    base_metrics = analysis.base
    overview = [
        ("Initial balance", money(analysis.initial), analysis.performance_metrics.get("initial_source", "cost configuration")),
        ("Final equity", money(float(base_metrics["terminal"][0])), "historical path"),
        ("Total return", pct(float(base_metrics["total_return"][0]) * 100.0), "net of costs"),
        ("CAGR", pct(float(base_metrics["cagr"][0]) * 100.0), "compound annual growth"),
        ("Annualized volatility", pct_plain(float(base_metrics["vol"][0]) * 100.0), "daily returns × √sessions"),
        ("Sharpe", number(float(base_metrics["sharpe"][0])), f"risk-free rate {pct_plain(analysis.config.rf * 100.0)}"),
        ("Sortino", number(float(base_metrics["sortino"][0])), f"minimum acceptable return {pct_plain(analysis.config.mar * 100.0)}"),
        ("Calmar", number(float(base_metrics["calmar"][0])), "CAGR / |max drawdown|"),
        ("Max drawdown", pct_plain(float(base_metrics["max_dd_pct"][0]) * 100.0), "bar-level, mark-to-market"),
        ("Max drawdown (currency)", money(float(base_metrics["max_dd_amount"][0])), "peak-to-trough"),
        ("Closed trades", f"{analysis.n_trades:,}", "FIFO round trips"),
        ("Sessions", f"{analysis.n_sessions:,}", "30-minute bars"),
    ]

    payload = {
        "title": title,
        "subtitle": subtitle,
        "meta": meta,
        "cards": cards,
        "verdict": verdict,
        "insights": insights,
        "overview": [
            {"label": label, "value": value, "note": note}
            for label, value, note in overview
        ],
        "fan": {
            "dates": analysis.fan["dates"],
            "sample_dates": analysis.fan["sample_dates"],
            "equity": {
                "p5": _round(analysis.fan["equity"]["p5"], 1),
                "p25": _round(analysis.fan["equity"]["p25"], 1),
                "p50": _round(analysis.fan["equity"]["p50"], 1),
                "p75": _round(analysis.fan["equity"]["p75"], 1),
                "p95": _round(analysis.fan["equity"]["p95"], 1),
                "history": _round(analysis.fan["equity"]["history"], 1),
            },
            "underwater": {
                key: _round(analysis.fan["underwater"][key], 3)
                for key in ("p5", "p25", "p50", "p75", "p95", "history")
            },
            "samples": [_round(series, 1) for series in analysis.fan["samples"]],
        },
        "scatter": {
            "cagr": _round(analysis.scatter["cagr"], 3),
            "drawdown": _round(analysis.scatter["drawdown"], 3),
            "actual": _round(analysis.scatter["actual"], 3),
        },
        "distributions": {},
        "probabilities": [
            {
                "label": row["label"],
                "p": round(row["p"] * 100.0, 3),
                "se": round(row["se"] * 100.0, 3),
                "tone": row["tone"],
            }
            for row in analysis.probabilities
        ],
        "ruin": _ruin_payload(analysis),
        "bar_sensitivity": [
            {
                "label": row["label"],
                "block": row["block"],
                "primary": row["primary"],
                "paths": row["paths"],
                "cagr": {
                    key: round(row["cagr"][key], 3)
                    for key in ("p5", "p50", "p95")
                },
                "drawdown": {
                    key: round(row["drawdown"][key], 3)
                    for key in ("p5", "p50", "p95")
                },
            }
            for row in analysis.bar_sensitivity
        ],
        "daily_sensitivity": [
            {
                "label": row["label"],
                "method": row["method"],
                "paths": row["paths"],
                "cagr": {
                    key: round(row["cagr"][key], 3)
                    for key in ("p5", "p50", "p95")
                },
                "drawdown": {
                    key: round(row["drawdown"][key], 3)
                    for key in ("p5", "p50", "p95")
                },
            }
            for row in analysis.daily_sensitivity
        ],
        "horizons": [
            {
                "label": row["label"],
                "available": bool(row.get("available")),
                **(
                    {
                        "p_profit": round(row["p_profit"] * 100.0, 3),
                        "return": {
                            key: round(row["return"][key], 3)
                            for key in ("p5", "p50", "p95")
                        },
                        "drawdown": {
                            key: round(row["drawdown"][key], 3)
                            for key in ("p5", "p50", "p95")
                        },
                        "base_return": round(row["base_return"] * 100.0, 3),
                        "base_drawdown": round(row["base_drawdown"] * 100.0, 3),
                    }
                    if row.get("available")
                    else {}
                ),
            }
            for row in analysis.horizons
        ],
        "tables": {
            "distribution": distribution,
            "probability": probabilities,
            "bar_sensitivity": bar_sensitivity,
            "daily_sensitivity": daily_sensitivity,
            "horizons": horizons,
            "trades": trades,
        },
        "trade": {
            "available": analysis.trade["available"],
            "n": analysis.trade["n"],
            "block": analysis.trade["block"],
            "paths": analysis.trade["paths"],
            "p_profit": round(analysis.trade["p_profit"] * 100.0, 3),
            "actual_total_return": round(analysis.trade["actual_total_return"], 3),
            "actual_max_dd": round(analysis.trade["actual_max_dd"], 3),
            "top5_share": round(analysis.trade["top5_share"] * 100.0, 3),
            "win_rate": round(analysis.trade["win_rate"] * 100.0, 3),
        },
        "acf": _acf_payload(analysis),
        "validation": {
            key: round(value, 12) if _finite(value) else None
            for key, value in analysis.validation.items()
        },
        "timings": {key: round(value, 3) for key, value in timings.items()},
        "cache": cache_note,
        "methodology": [
            "Every simulated path uses the same backtest, cost model, and 30-minute account equity series. No strategy parameters are re-optimised.",
            "Primary bootstrap: circular blocks of whole sessions of bar-level mark-to-market returns. Intraday sequences and session-attached overnight gaps are preserved; multi-day holds and rollover sequences are preserved only within each selected block.",
            "Max drawdown is measured on the full 30-minute path with the initial balance as the first peak. Currency drawdown is reported at the worst percentage-drawdown bar. CAGR, volatility, Sharpe, Sortino, and Calmar use session-end equity and the report's annualization.",
            "Optional cross-checks cover daily block lengths, a stationary bootstrap, and closed-trade blocks. They answer different questions and are labelled where their drawdown basis differs.",
            "The analysis is conditional on the realised return process. It is not a forecast, not a parameter-robustness test, and not a substitute for re-running the strategy on new market data.",
        ],
        "caveats": [
            "Where option-extrema data is used, highs and lows are not simultaneously executable; the synthetic series can flatter intrabar fills.",
            "Returns use the configured fee, slippage, and rollover model. Changing those inputs requires a new run.",
            "Signals, position state, and realised-P&L sizing feedback are not re-evaluated at block joins; resampling returns does not reproduce that feedback exactly.",
            "Bootstrap percentiles have sampling error; probabilities near 5% are less precise than the reported two-decimal display suggests.",
            "Executive labels are fixed heuristic summaries of path-profit and drawdown thresholds, not validated forecast ratings.",
        ],
    }

    for key, entry in analysis.distributions.items():
        payload["distributions"][key] = {
            "centers": _round(entry["centers"], 4),
            "pmf": _round(entry["pmf"], 6),
            "kde": _round(entry["kde"], 6),
            "actual": round(entry["actual"], 4),
            "summary": {
                "rank": round(entry["summary"].get("rank", float("nan")), 4)
                if _finite(entry["summary"].get("rank"))
                else None,
                "p5": round(entry["summary"]["p5"], 4),
                "p50": round(entry["summary"]["p50"], 4),
                "p95": round(entry["summary"]["p95"], 4),
            },
        }
    return _sanitize(payload)


def write_html(path: Path, payload: dict) -> None:
    write_page(path, "montecarlo", title=payload["title"], data={"MC_DATA": payload})


def print_summary(analysis: MonteCarloAnalysis, *, output: Path | None = None) -> None:
    summaries = analysis.summaries
    probabilities = {row["label"]: row["p"] for row in analysis.probabilities}
    cagr = summaries["cagr"]
    drawdown = summaries["max_dd_pct"]
    print(
        f"\nMonte Carlo · {analysis.config.paths:,} paths · "
        f"{analysis.config.block}-session {analysis.config.method} blocks · seed {analysis.config.seed}"
    )
    print(
        f"  CAGR        base {pct(cagr['actual'])}   median {pct(cagr['p50'])}   "
        f"p5 {pct(cagr['p5'])}   p95 {pct(cagr['p95'])}"
    )
    print(
        f"  Max DD      base {pct_plain(drawdown['actual'])}   median {pct_plain(drawdown['p50'])}   "
        f"severe tail {pct_plain(drawdown['p5'])}"
    )
    print(
        f"  P(profit) {pct_plain(probabilities['Total return > 0'] * 100, 1)}   "
        f"P(DD > 20%) {pct_plain(probabilities['Max drawdown > 20%'] * 100, 1)}   "
        f"CAGR percentile {pct_plain(cagr['rank'] * 100, 0)}"
    )
    print(
        f"  Ruin        <50% {pct_plain(probabilities['Equity below 50% of initial'] * 100, 2)}   "
        f"<25% {pct_plain(probabilities['Equity below 25% of initial'] * 100, 2)}   "
        f"<10% {pct_plain(probabilities['Equity below 10% of initial'] * 100, 2)}"
    )
    timing = "  ".join(f"{key} {value:.2f}s" for key, value in analysis.timings.items())
    print(f"  Timings     {timing}")
    if output is not None:
        print(f"  HTML report {output}")


def _cost_chips(config, currency) -> list[dict]:
    if config.preset == "none":
        return [{"label": "Costs", "value": "none"}]
    chips = []
    fee = config.values.get("fee_per_order")
    if fee is not None:
        value = f"₹{fee:g}" if currency == "INR" else f"{fee:g} {currency}"
        chips.append({"label": "Fee", "value": f"{value}/order"})
    contract_fee = config.values.get("fee_per_contract")
    if contract_fee is not None:
        value = f"₹{contract_fee:g}" if currency == "INR" else f"{contract_fee:g} {currency}"
        chips.append({"label": "Contract fee", "value": f"{value}/contract"})
    ticks = config.values.get("opt_slip_ticks")
    if ticks is not None:
        chips.append({"label": "Option slip", "value": f"{ticks:g} ticks"})
    percent = config.values.get("opt_slip_pct")
    if percent is not None:
        chips.append({"label": "Premium slip", "value": f"{percent:g}%"})
    return chips or [{"label": "Costs", "value": config.preset}]


def build_run_payload(analysis, *, strategy, scenario, config, cache_note) -> dict:
    """The report payload for one Monte Carlo run of a strategy on a scenario."""
    mc, metrics = analysis.config, analysis.performance_metrics
    initial = (
        f"₹{config.initial_balance:,.0f}"
        if scenario.currency == "INR"
        else f"{config.initial_balance:,.0f} {scenario.currency}"
    )
    return build_payload(
        analysis,
        title=f"{strategy} · Monte Carlo",
        subtitle=(
            f"{scenario.data_label} · whole-session circular block bootstrap · "
            "net of all configured costs"
        ),
        meta=[
            {"label": "Strategy", "value": strategy},
            {"label": "Scenario", "value": scenario.slug},
            {"label": "Paths", "value": f"{mc.paths:,}"},
            {"label": "Block", "value": f"{mc.block} sessions"},
            {"label": "Seed", "value": str(mc.seed)},
            {"label": "Window", "value": f"{metrics['d0']} → {metrics['d1']}"},
            {"label": "Lot size", "value": f"{config.lot_size:g}"},
            {"label": "Initial", "value": initial},
            *_cost_chips(config, scenario.currency),
        ],
        timings=analysis.timings,
        cache_note=cache_note,
    )
