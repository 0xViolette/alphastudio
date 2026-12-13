"""Sweep baseline_scratch entry/stop channels and write an HTML report with SVG graphs.

Run from the repository root:
    uv run python research/analysis/channel_sweep.py
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import itertools
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import numpy as np

from analytics import settings
from analytics.backtest import _emitter_payload, read_result
from analytics.ledger import replay
from analytics.metrics import analyze
from workspace import ROOT, build

STRATEGY = "baseline_scratch"
VALUES = (2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 35, 40, 45, 50)
CURRENT = (15, 5)
FIELDS = (
    "echannel",
    "schannel",
    "status",
    "error",
    "final_equity",
    "total_return",
    "cagr",
    "sharpe",
    "sortino",
    "calmar",
    "dsr",
    "max_drawdown_pct",
    "annual_volatility",
    "ulcer_index",
    "worst_day",
    "cvar95",
    "trades",
    "win_rate",
    "profit_factor",
    "total_fees",
    "exposure",
    "elapsed_seconds",
)
PALETTE = ("#2563eb", "#dc6b35", "#16857a", "#8b5cf6", "#c34073", "#527a32", "#d19a00")
INK = "#17233c"
MUTED = "#667085"
GRID = "#e4e7ec"


def fmt(value, digits=2):
    return f"{value:.{digits}f}" if isinstance(value, (int, float)) and math.isfinite(value) else "n/a"


def pct(value, digits=2, signed=False):
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return "n/a"
    return f"{value * 100:{'+' if signed else ''}.{digits}f}%"


def money(value):
    return f"₹{value / 1_000_000:.3f}m"


def color(t):
    stops = ((0.0, (178, 74, 89)), (0.5, (240, 223, 184)), (1.0, (36, 122, 112)))
    t = min(1.0, max(0.0, t))
    for (a, ca), (b, cb) in itertools.pairwise(stops):
        if a <= t <= b:
            f = (t - a) / (b - a)
            rgb = tuple(round(x + f * (y - x)) for x, y in zip(ca, cb))
            return "#" + "".join(f"{v:02x}" for v in rgb)
    return "#247a70"


def contrasting(background):
    r, g, b = (int(background[i : i + 2], 16) for i in (1, 3, 5))
    return "#ffffff" if 0.299 * r + 0.587 * g + 0.114 * b < 125 else INK


def svg_start(width, height, title, subtitle=""):
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(title)}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        (
            f'<style>text{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;fill:{INK}}}'
            ".tick{font-size:11px;fill:#667085}.label{font-size:12px;fill:#667085}"
            ".title{font-size:21px;font-weight:650}.subtitle{font-size:12px;fill:#667085}</style>"
        ),
        f'<text x="24" y="30" class="title">{html.escape(title)}</text>',
        f'<text x="24" y="50" class="subtitle">{html.escape(subtitle)}</text>',
    ]


def write_svg(path, parts):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join([*parts, "</svg>"]), encoding="utf-8")


def heatmap(rows, values, key, title, subtitle, path, *, percent=False, invert=False, digits=2):
    lookup = {(r["echannel"], r["schannel"]): r[key] for r in rows}
    raw = [v for v in lookup.values() if math.isfinite(v)]
    lo, hi = min(raw), max(raw)
    left, top, cw, ch = 76, 78, 43, 34
    width, height = 1000, top + ch * len(values) + 80
    parts = svg_start(width, height, title, subtitle)

    def norm(value):
        t = (value - lo) / (hi - lo) if hi > lo else 0.5
        return 1 - t if invert else t

    best_key = max(lookup, key=lambda k: norm(lookup[k]))
    for yi, echannel in enumerate(values):
        y = top + yi * ch
        parts.append(f'<text x="{left - 10}" y="{y + ch / 2 + 4}" text-anchor="end" class="tick">{echannel}</text>')
        for xi, schannel in enumerate(values):
            x = left + xi * cw
            value = lookup[(echannel, schannel)]
            fill = color(norm(value))
            display = value * 100 if percent else value
            label = f"{display:.{digits}f}" + ("%" if percent else "")
            full = f"e={echannel}, s={schannel}: {label}"
            parts.append(f'<g><rect x="{x}" y="{y}" width="{cw - 1}" height="{ch - 1}" rx="2" fill="{fill}"/>')
            parts.append(
                f'<text x="{x + cw / 2}" y="{y + ch / 2 + 3}" text-anchor="middle" '
                f'font-size="9" style="fill:{contrasting(fill)}">{label}</text><title>{full}</title></g>'
            )
            if (echannel, schannel) == CURRENT:
                parts.append(
                    f'<rect x="{x + 1}" y="{y + 1}" width="{cw - 3}" height="{ch - 3}" rx="2" '
                    'fill="none" stroke="#ffffff" stroke-width="2.5"/>'
                )
            if (echannel, schannel) == best_key:
                parts.append(
                    f'<rect x="{x + 2}" y="{y + 2}" width="{cw - 5}" height="{ch - 5}" rx="1" '
                    f'fill="none" stroke="{INK}" stroke-width="1.5"/>'
                )
    for xi, schannel in enumerate(values):
        parts.append(
            f'<text x="{left + xi * cw + cw / 2}" y="{top - 10}" text-anchor="middle" class="tick">{schannel}</text>'
        )
    plot_w, plot_h = cw * len(values), ch * len(values)
    parts.extend(
        [
            f'<text x="{left + plot_w / 2}" y="{height - 50}" text-anchor="middle" class="label">schannel (stop lookback)</text>',
            (
                f'<text x="22" y="{top + plot_h / 2}" text-anchor="middle" class="label" '
                f'transform="rotate(-90 22 {top + plot_h / 2})">echannel (entry lookback)</text>'
            ),
        ]
    )
    bx, by, bh = left + plot_w + 52, top + 40, 300
    for i in range(60):
        t = i / 59
        y = by + bh * (1 - t) - bh / 60
        parts.append(f'<rect x="{bx}" y="{y:.2f}" width="18" height="{bh / 60 + 0.5:.2f}" fill="{color(t)}"/>')
    for i in range(5):
        t = i / 4
        original_t = 1 - t if invert else t
        value = lo + original_t * (hi - lo)
        display = value * 100 if percent else value
        y = by + bh * (1 - t)
        parts.append(f'<line x1="{bx + 20}" x2="{bx + 25}" y1="{y}" y2="{y}" stroke="{MUTED}"/>')
        parts.append(
            f'<text x="{bx + 29}" y="{y + 4}" class="tick">{display:.{digits}f}{"%" if percent else ""}</text>'
        )
    parts.append(
        f'<text x="{left}" y="{height - 22}" class="label">White outline: current 15/5 · Dark outline: best cell</text>'
    )
    write_svg(path, parts)
    return "\n".join([*parts, "</svg>"])


def ticks(lo, hi, count=6):
    if lo == hi:
        return [lo]
    return [lo + (hi - lo) * i / (count - 1) for i in range(count)]


def scatter(rows, path):
    width, height = 1000, 620
    left, top, pw, ph = 80, 80, 830, 430
    xs = [-r["max_drawdown_pct"] * 100 for r in rows]
    ys = [r["cagr"] * 100 for r in rows]
    xmin, xmax = max(0, min(xs) - 1), max(xs) + 1
    ymin, ymax = min(ys) - 3, max(ys) + 3
    sharpe_lo = min(r["sharpe"] for r in rows)
    sharpe_hi = max(r["sharpe"] for r in rows)
    sx = lambda x: left + (x - xmin) / (xmax - xmin) * pw
    sy = lambda y: top + ph - (y - ymin) / (ymax - ymin) * ph
    parts = svg_start(
        width, height, "Return versus drawdown", "Each point is one parameter pair; color shows Sharpe ratio"
    )
    for value in ticks(xmin, xmax):
        x = sx(value)
        parts.append(f'<line x1="{x}" x2="{x}" y1="{top}" y2="{top + ph}" stroke="{GRID}"/>')
        parts.append(f'<text x="{x}" y="{top + ph + 22}" text-anchor="middle" class="tick">{value:.0f}%</text>')
    for value in ticks(ymin, ymax):
        y = sy(value)
        parts.append(f'<line x1="{left}" x2="{left + pw}" y1="{y}" y2="{y}" stroke="{GRID}"/>')
        parts.append(f'<text x="{left - 12}" y="{y + 4}" text-anchor="end" class="tick">{value:.0f}%</text>')
    for row, xval, yval in zip(rows, xs, ys):
        t = (row["sharpe"] - sharpe_lo) / (sharpe_hi - sharpe_lo) if sharpe_hi > sharpe_lo else 0.5
        parts.append(
            f'<circle cx="{sx(xval):.2f}" cy="{sy(yval):.2f}" r="5" fill="{color(t)}" fill-opacity="0.8">'
            f"<title>e={row['echannel']}, s={row['schannel']} · CAGR {yval:.2f}% · "
            f"Max DD {-xval:.2f}% · Sharpe {row['sharpe']:.2f}</title></circle>"
        )
    best_sharpe = max(rows, key=lambda r: r["sharpe"])
    best_calmar = max(rows, key=lambda r: r["calmar"])
    best_cagr = max(rows, key=lambda r: r["cagr"])
    selected = {
        CURRENT: "Current",
        (best_sharpe["echannel"], best_sharpe["schannel"]): "Best Sharpe",
        (best_calmar["echannel"], best_calmar["schannel"]): "Best Calmar",
        (best_cagr["echannel"], best_cagr["schannel"]): "Best CAGR",
    }
    offsets = {"Current": (10, -9), "Best Sharpe": (10, -12), "Best Calmar": (10, 22), "Best CAGR": (10, -9)}
    for row in rows:
        key = (row["echannel"], row["schannel"])
        if key not in selected:
            continue
        x, y = sx(-row["max_drawdown_pct"] * 100), sy(row["cagr"] * 100)
        dx, dy = offsets[selected[key]]
        parts.append(f'<circle cx="{x}" cy="{y}" r="8" fill="none" stroke="{INK}" stroke-width="1.5"/>')
        parts.append(
            f'<text x="{x + dx}" y="{y + dy}" font-size="11" font-weight="600" paint-order="stroke" '
            f'stroke="#ffffff" stroke-width="4">{selected[key]} {key[0]}/{key[1]}</text>'
        )
    parts.extend(
        [
            f'<text x="{left + pw / 2}" y="{height - 48}" text-anchor="middle" class="label">Maximum drawdown (%; lower is left)</text>',
            f'<text x="22" y="{top + ph / 2}" text-anchor="middle" class="label" transform="rotate(-90 22 {top + ph / 2})">CAGR (%)</text>',
            (
                f'<text x="{left}" y="{height - 20}" class="label">Sharpe range {sharpe_lo:.2f}–{sharpe_hi:.2f} · '
                "Red = lower, green = higher</text>"
            ),
        ]
    )
    write_svg(path, parts)
    return "\n".join([*parts, "</svg>"])


def sensitivity(rows, values, path):
    width, height = 1000, 500
    top, ph = 85, 310
    panels = (("echannel", 90, 390), ("schannel", 570, 390))
    stats = {}
    all_y = []
    for parameter, _, _ in panels:
        for value in values:
            sample = sorted(r["cagr"] * 100 for r in rows if r[parameter] == value)
            q1, median, q3 = np.percentile(sample, [25, 50, 75])
            stats[(parameter, value)] = (q1, median, q3)
            all_y.extend((q1, median, q3))
    ymin, ymax = min(all_y) - 2, max(all_y) + 2
    parts = svg_start(
        width, height, "Parameter sensitivity", "Median CAGR and interquartile range across the other parameter"
    )
    for value in ticks(ymin, ymax):
        y = top + ph - (value - ymin) / (ymax - ymin) * ph
        parts.append(f'<line x1="70" x2="960" y1="{y}" y2="{y}" stroke="{GRID}"/>')
        parts.append(f'<text x="58" y="{y + 4}" text-anchor="end" class="tick">{value:.0f}%</text>')
    for parameter, left, pw in panels:
        sy = lambda value: top + ph - (value - ymin) / (ymax - ymin) * ph
        points = [(left + i / (len(values) - 1) * pw, value) for i, value in enumerate(values)]
        upper = [(x, sy(stats[(parameter, value)][2])) for x, value in points]
        lower = [(x, sy(stats[(parameter, value)][0])) for x, value in reversed(points)]
        median = [(x, sy(stats[(parameter, value)][1])) for x, value in points]
        coords = lambda seq: " ".join(f"{x:.2f},{y:.2f}" for x, y in seq)
        parts.append(f'<polygon points="{coords(upper + lower)}" fill="#2563eb" fill-opacity="0.14"/>')
        parts.append(f'<polyline points="{coords(median)}" fill="none" stroke="#2563eb" stroke-width="2.5"/>')
        for i, (x, value) in enumerate(points):
            y = sy(stats[(parameter, value)][1])
            parts.append(
                f'<circle cx="{x}" cy="{y}" r="3.5" fill="#2563eb"><title>{parameter}={value}: '
                f"median {stats[(parameter, value)][1]:.2f}%, IQR {stats[(parameter, value)][0]:.2f}% "
                f"to {stats[(parameter, value)][2]:.2f}%</title></circle>"
            )
            if i % 2 == 0 or value in (15, 50):
                parts.append(f'<text x="{x}" y="{top + ph + 23}" text-anchor="middle" class="tick">{value}</text>')
        baseline = CURRENT[0] if parameter == "echannel" else CURRENT[1]
        bx = left + values.index(baseline) / (len(values) - 1) * pw
        parts.append(f'<line x1="{bx}" x2="{bx}" y1="{top}" y2="{top + ph}" stroke="{INK}" stroke-dasharray="4 4"/>')
        parts.append(
            f'<text x="{left + pw / 2}" y="72" text-anchor="middle" font-size="14" font-weight="600">{parameter}</text>'
        )
        parts.append(
            f'<text x="{left + pw / 2}" y="{height - 35}" text-anchor="middle" class="label">{parameter} value (dashed line = current)</text>'
        )
    parts.append(
        f'<text x="20" y="{top + ph / 2}" text-anchor="middle" class="label" transform="rotate(-90 20 {top + ph / 2})">CAGR (%)</text>'
    )
    write_svg(path, parts)
    return "\n".join([*parts, "</svg>"])


def downsample(values, limit=420):
    if len(values) <= limit:
        return list(enumerate(values))
    indices = sorted({round(i * (len(values) - 1) / (limit - 1)) for i in range(limit)})
    return [(i, values[i]) for i in indices]


def equity_chart(rows, curves, path):
    leaders = []
    for row in [
        next(r for r in rows if (r["echannel"], r["schannel"]) == CURRENT),
        max(rows, key=lambda r: r["sharpe"]),
        max(rows, key=lambda r: r["calmar"]),
        max(rows, key=lambda r: r["cagr"]),
    ]:
        key = (row["echannel"], row["schannel"])
        if key not in leaders:
            leaders.append(key)
        if len(leaders) == 4:
            break
    lookup = {(r["echannel"], r["schannel"]): r for r in rows}
    width, height = 1050, 640
    left, top, pw, ph = 82, 82, 880, 410
    days = next(iter(curves.values()))["days"]
    n = len(days)
    all_values = [v for key in leaders for v in curves[key]["equity"]]
    ymin, ymax = min(all_values) / 1e6, max(all_values) / 1e6
    ymin, ymax = max(0, ymin - 0.3), ymax + 0.3
    sx = lambda i: left + i / (n - 1) * pw
    sy = lambda value: top + ph - (value / 1e6 - ymin) / (ymax - ymin) * ph
    parts = svg_start(width, height, "Equity curves", "Current parameters and leaders by Sharpe, Calmar, and CAGR")
    for value in ticks(ymin, ymax):
        y = top + ph - (value - ymin) / (ymax - ymin) * ph
        parts.append(f'<line x1="{left}" x2="{left + pw}" y1="{y}" y2="{y}" stroke="{GRID}"/>')
        parts.append(f'<text x="{left - 12}" y="{y + 4}" text-anchor="end" class="tick">₹{value:.1f}m</text>')
    for i in range(6):
        index = round(i * (n - 1) / 5)
        x = sx(index)
        parts.append(f'<text x="{x}" y="{top + ph + 24}" text-anchor="middle" class="tick">{days[index]}</text>')
    for j, key in enumerate(leaders):
        row = lookup[key]
        stroke = INK if key == CURRENT else PALETTE[(j - 1) % len(PALETTE)]
        points = " ".join(f"{sx(i):.2f},{sy(value):.2f}" for i, value in downsample(curves[key]["equity"]))
        parts.append(
            f'<polyline points="{points}" fill="none" stroke="{stroke}" stroke-width="{2.8 if key == CURRENT else 1.7}">'
            f"<title>e={key[0]}, s={key[1]} · Sharpe {row['sharpe']:.2f}</title></polyline>"
        )
    for j, key in enumerate(leaders):
        row = lookup[key]
        col, line = j % 3, j // 3
        x, y = left + col * 295, top + ph + 62 + line * 28
        stroke = INK if key == CURRENT else PALETTE[(j - 1) % len(PALETTE)]
        label = f"e={key[0]}, s={key[1]} · Sharpe {row['sharpe']:.2f} · CAGR {row['cagr'] * 100:.1f}%"
        parts.append(f'<line x1="{x}" x2="{x + 25}" y1="{y - 4}" y2="{y - 4}" stroke="{stroke}" stroke-width="3"/>')
        parts.append(f'<text x="{x + 32}" y="{y}" font-size="11">{label}</text>')
    parts.append(
        f'<text x="22" y="{top + ph / 2}" text-anchor="middle" class="label" transform="rotate(-90 22 {top + ph / 2})">Mark-to-market equity</text>'
    )
    write_svg(path, parts)
    return "\n".join([*parts, "</svg>"])


def run_one(echannel, schannel, executable, command, payload, scenario, config, trials):
    started = time.perf_counter()
    env = os.environ.copy()
    env["BASELINE_SCRATCH_ECHANNEL"] = str(echannel)
    env["BASELINE_SCRATCH_SCHANNEL"] = str(schannel)
    row = dict.fromkeys(FIELDS)
    row.update(echannel=echannel, schannel=schannel)
    try:
        process = subprocess.run(
            [str(executable), *command], input=payload, capture_output=True, env=env, cwd=ROOT, check=False
        )
        if process.returncode:
            raise RuntimeError(process.stderr.decode(errors="replace").strip() or f"exit {process.returncode}")
        result = read_result(process.stdout)
        if not any(bar.fills for bar in result.bars):
            raise RuntimeError("no fills")
        account = replay(result.bars, config.initial_balance)
        cost_model = (
            "option-derived synthetic futures + option costs + expiry rollover"
            if config.preset != "none"
            else "option-derived synthetic futures + expiry rollover, no costs"
        )
        performance = analyze(
            result.bars,
            account=account,
            initial=config.initial_balance,
            strategy=f"{STRATEGY} e={echannel} s={schannel}",
            data=scenario.data_label,
            cost_model=cost_model,
            trials=trials,
        )
        m = performance.metrics
        row.update(
            status="ok",
            error="",
            final_equity=m["final"],
            total_return=m["total"],
            cagr=m["cagr"],
            sharpe=m["sharpe"],
            sortino=m["sortino"],
            calmar=m["calmar"],
            dsr=m["dsr"],
            max_drawdown_pct=m["maxdd_pct"],
            annual_volatility=m["ann_vol"],
            ulcer_index=m["ulcer"],
            worst_day=m["worst_day_r"],
            cvar95=m["cvar95"],
            trades=m["n_trades"],
            win_rate=m["trades"]["win_rate"],
            profit_factor=m["profit_factor"],
            total_fees=m["total_fees"],
            exposure=m["exposure"],
        )
        curve = {"days": [day.isoformat() for day in performance.days], "equity": performance.day_equity}
    except (RuntimeError, ValueError, OSError) as error:
        row.update(status="error", error=str(error))
        curve = None
    row["elapsed_seconds"] = time.perf_counter() - started
    return row, curve


def ranking_table(rows):
    body = []
    for rank, row in enumerate(sorted(rows, key=lambda r: r["sharpe"], reverse=True)[:20], 1):
        body.append(
            "<tr>"
            + "".join(
                [
                    f"<td>{rank}</td>",
                    f"<td>{row['echannel']}</td>",
                    f"<td>{row['schannel']}</td>",
                    f"<td>{pct(row['cagr'])}</td>",
                    f"<td>{fmt(row['sharpe'])}</td>",
                    f"<td>{fmt(row['sortino'])}</td>",
                    f"<td>{fmt(row['calmar'])}</td>",
                    f"<td>{pct(row['max_drawdown_pct'])}</td>",
                    f"<td>{pct(row['dsr'], 1)}</td>",
                    f"<td>{fmt(row['profit_factor'])}</td>",
                    f"<td>{row['trades']}</td>",
                ]
            )
            + "</tr>"
        )
    return "\n".join(body)


def full_table(rows):
    body = []
    for row in sorted(rows, key=lambda r: (r["echannel"], r["schannel"])):
        body.append(
            "<tr>"
            + "".join(
                [
                    f"<td>{row['echannel']}</td>",
                    f"<td>{row['schannel']}</td>",
                    f"<td>{pct(row['cagr'])}</td>",
                    f"<td>{pct(row['total_return'])}</td>",
                    f"<td>{money(row['final_equity'])}</td>",
                    f"<td>{fmt(row['sharpe'])}</td>",
                    f"<td>{fmt(row['sortino'])}</td>",
                    f"<td>{fmt(row['calmar'])}</td>",
                    f"<td>{pct(row['max_drawdown_pct'])}</td>",
                    f"<td>{pct(row['annual_volatility'])}</td>",
                    f"<td>{fmt(row['profit_factor'])}</td>",
                    f"<td>{pct(row['win_rate'], 1)}</td>",
                    f"<td>{row['trades']}</td>",
                    f"<td>{pct(row['exposure'], 1)}</td>",
                ]
            )
            + "</tr>"
        )
    return "\n".join(body)


def render_html(rows, curves, values, output, metadata):
    by_key = {(r["echannel"], r["schannel"]): r for r in rows}
    current = by_key[CURRENT]
    best_sharpe = max(rows, key=lambda r: r["sharpe"])
    best_cagr = max(rows, key=lambda r: r["cagr"])
    best_calmar = max(rows, key=lambda r: r["calmar"])
    lowest_dd = max(rows, key=lambda r: r["max_drawdown_pct"])
    sharpe_rank = 1 + sum(r["sharpe"] > current["sharpe"] for r in rows)
    cagr_rank = 1 + sum(r["cagr"] > current["cagr"] for r in rows)
    top10 = sorted(rows, key=lambda r: r["sharpe"], reverse=True)[:10]
    graphs = {
        "cagr": heatmap(
            rows,
            values,
            "cagr",
            "CAGR heatmap",
            "Compound annual growth over the full test period",
            output / "graphs" / "cagr.svg",
            percent=True,
            digits=1,
        ),
        "sharpe": heatmap(
            rows,
            values,
            "sharpe",
            "Sharpe ratio heatmap",
            "Daily returns annualized by √248 sessions",
            output / "graphs" / "sharpe.svg",
            digits=2,
        ),
        "calmar": heatmap(
            rows,
            values,
            "calmar",
            "Calmar ratio heatmap",
            "CAGR divided by absolute maximum drawdown",
            output / "graphs" / "calmar.svg",
            digits=2,
        ),
        "drawdown": heatmap(
            rows,
            values,
            "max_drawdown_pct",
            "Maximum drawdown heatmap",
            "Greener cells have smaller peak-to-trough losses",
            output / "graphs" / "drawdown.svg",
            percent=True,
            digits=1,
        ),
        "scatter": scatter(rows, output / "graphs" / "return_risk.svg"),
        "sensitivity": sensitivity(rows, values, output / "graphs" / "sensitivity.svg"),
        "equity": equity_chart(rows, curves, output / "graphs" / "equity.svg"),
    }
    cards = []
    for label, row in (
        ("Current 15/5", current),
        ("Best Sharpe", best_sharpe),
        ("Best Calmar", best_calmar),
        ("Highest CAGR", best_cagr),
    ):
        cards.append(f"""<section class="card"><div class="eyebrow">{label}</div>
<div class="big">e={row["echannel"]} · s={row["schannel"]}</div>
<div class="metrics"><span><b>{pct(row["cagr"])}</b> CAGR</span><span><b>{fmt(row["sharpe"])}</b> Sharpe</span>
<span><b>{pct(row["max_drawdown_pct"])}</b> max DD</span></div></section>""")
    top10_med = statistics.median(r["sharpe"] for r in top10)
    findings = f"""<ul>
<li>The best Sharpe is <b>{fmt(best_sharpe["sharpe"])}</b> at <b>echannel={best_sharpe["echannel"]}, schannel={best_sharpe["schannel"]}</b>, with {pct(best_sharpe["cagr"])} CAGR and {pct(best_sharpe["max_drawdown_pct"])} maximum drawdown. Its deflated Sharpe ratio after accounting for {len(rows)} trials is {pct(best_sharpe["dsr"], 1)}.</li>
<li>The highest CAGR is <b>{pct(best_cagr["cagr"])}</b> at <b>{best_cagr["echannel"]}/{best_cagr["schannel"]}</b>. The best Calmar is <b>{fmt(best_calmar["calmar"])}</b> at <b>{best_calmar["echannel"]}/{best_calmar["schannel"]}</b>.</li>
<li>The smallest maximum drawdown is <b>{pct(lowest_dd["max_drawdown_pct"])}</b> at <b>{lowest_dd["echannel"]}/{lowest_dd["schannel"]}</b>; that pair has {pct(lowest_dd["cagr"])} CAGR and {fmt(lowest_dd["sharpe"])} Sharpe.</li>
<li>Current <b>15/5</b> ranks <b>#{sharpe_rank}</b> by Sharpe and <b>#{cagr_rank}</b> by CAGR among {len(rows)} pairs. The top ten Sharpe results have a median Sharpe of {fmt(top10_med)}.</li>
</ul>"""
    graph_sections = "".join(
        f'<section class="graph">{graphs[key]}</section>'
        for key in ("cagr", "sharpe", "calmar", "drawdown", "scatter", "sensitivity", "equity")
    )
    css = """
:root{--ink:#17233c;--muted:#667085;--line:#e4e7ec;--paper:#f5f6f8;--blue:#2563eb}*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
main{max-width:1240px;margin:auto;padding:42px 28px 70px}h1{font-size:34px;line-height:1.15;margin:8px 0 12px}h2{font-size:22px;margin:0 0 16px}
a{color:var(--blue)}.eyebrow{text-transform:uppercase;letter-spacing:.1em;font-size:11px;font-weight:700;color:var(--blue)}
.subtitle{color:var(--muted);max-width:850px}.meta{display:flex;gap:8px 24px;flex-wrap:wrap;margin:20px 0 28px;color:var(--muted);font-size:12px}
.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:24px 0}.card,.panel,.graph{background:white;border:1px solid var(--line);border-radius:12px}
.card{padding:20px}.big{font-size:23px;font-weight:650;margin:9px 0 14px}.metrics{display:grid;gap:4px;color:var(--muted);font-size:12px}.metrics b{color:var(--ink)}
.panel{padding:24px;margin:20px 0}.findings li{margin:9px 0}.graph{padding:10px;margin:18px 0;overflow:hidden}.graph svg{display:block;width:100%;height:auto}
.table-wrap{overflow:auto;max-height:720px;border:1px solid var(--line);border-radius:8px}table{border-collapse:collapse;width:100%;font-size:12px;white-space:nowrap}
th,td{text-align:right;padding:9px 11px;border-bottom:1px solid var(--line)}th{position:sticky;top:0;background:#f0f2f5;z-index:1}th:first-child,td:first-child{text-align:left}
tbody tr:hover{background:#f5f8ff}details summary{cursor:pointer;font-weight:650}.downloads{display:flex;gap:18px;flex-wrap:wrap;margin-top:18px}.note{font-size:12px;color:var(--muted)}
footer{margin-top:24px;color:var(--muted);font-size:12px}@media(max-width:950px){.cards{grid-template-columns:repeat(2,1fr)}main{padding:24px 14px}h1{font-size:28px}}
@media(max-width:520px){.cards{grid-template-columns:1fr}.panel{padding:16px}}@media print{body{background:white}.graph,.panel,.card{break-inside:avoid}.table-wrap{max-height:none}details{open:true}}
"""
    document = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>baseline_scratch channel parameter sweep</title><style>{css}</style></head><body><main>
<div class="eyebrow">Strategy research · {len(rows)} backtests</div><h1>echannel × schannel parameter sweep</h1>
<p class="subtitle"><b>baseline_scratch.ml</b> on option-derived NIFTY synthetic futures, extrema bars. Entry channel and stop channel each vary from 2 to 50; every other strategy and execution setting is held constant.</p>
<div class="meta"><span>{metadata["period"]["start"]} → {metadata["period"]["end"]}</span><span>Initial balance ₹3,000,000</span>
<span>Default synthetic costs · opt_slip_ticks=0</span><span>Generated {metadata["generated_at"]}</span></div>
<div class="cards">{"".join(cards)}</div>
<section class="panel findings"><h2>Key findings</h2>{findings}<p class="note">These are in-sample results over one historical period. Rankings describe this grid; the deflated Sharpe ratio accounts for the number of parameter combinations tested.</p></section>
{graph_sections}
<section class="panel"><h2>Top 20 by Sharpe ratio</h2><div class="table-wrap"><table><thead><tr><th>#</th><th>e</th><th>s</th><th>CAGR</th><th>Sharpe</th><th>Sortino</th><th>Calmar</th><th>Max DD</th><th>DSR</th><th>Profit factor</th><th>Trades</th></tr></thead><tbody>{ranking_table(rows)}</tbody></table></div></section>
<section class="panel"><details><summary>All {len(rows)} combinations</summary><div class="table-wrap" style="margin-top:16px"><table><thead><tr><th>e</th><th>s</th><th>CAGR</th><th>Total return</th><th>Final equity</th><th>Sharpe</th><th>Sortino</th><th>Calmar</th><th>Max DD</th><th>Volatility</th><th>Profit factor</th><th>Win rate</th><th>Trades</th><th>Exposure</th></tr></thead><tbody>{full_table(rows)}</tbody></table></div></details>
<div class="downloads"><a href="results.csv">Results CSV</a><a href="summary.json">Run metadata and leaders JSON</a><a href="channel_sweep.py">Sweep source</a><a href="baseline_scratch.ml">Strategy source used</a></div></section>
<footer>Sharpe and Sortino use daily account returns and 248 sessions per year. Maximum drawdown is negative by convention. DSR is the deflated Sharpe ratio with trials={len(rows)}. Equity is marked to market at each close.</footer>
</main></body></html>"""
    (output / "report.html").write_text(document, encoding="utf-8")
    return {
        "best_sharpe": best_sharpe,
        "best_cagr": best_cagr,
        "best_calmar": best_calmar,
        "lowest_drawdown": lowest_dd,
        "current": current,
        "current_sharpe_rank": sharpe_rank,
        "current_cagr_rank": cagr_rank,
        "top10_sharpe_median": top10_med,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 2))
    parser.add_argument(
        "--output", type=Path, default=ROOT / "reports" / "channel-sweeps" / "baseline_scratch_echannel_schannel"
    )
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    pairs = [(e, s) for e in VALUES for s in VALUES]
    backtest = settings.Backtest(kind="synthetic", strategy=STRATEGY, ohlc="extrema", knobs={"opt_slip_ticks": 0.0})
    scenario, config = settings.prepare(backtest)
    print(f"Building {STRATEGY} and preparing {scenario.data_label}…", flush=True)
    executable = build(STRATEGY)
    payload = _emitter_payload(
        scenario.emitter, data_paths=scenario.data_paths, use_cache=True, emitter_args=scenario.emitter_args
    )
    command = ["backtest", "--binary", *config.argv(), "--instrument", "synthetic"]
    rows, curves = [], {}
    started = time.perf_counter()
    print(f"Running {len(pairs)} combinations with {args.workers} workers → {output}", flush=True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(run_one, e, s, executable, command, payload, scenario, config, len(pairs)): (e, s)
            for e, s in pairs
        }
        for future in as_completed(futures):
            row, curve = future.result()
            rows.append(row)
            key = (row["echannel"], row["schannel"])
            if curve is not None:
                curves[key] = curve
            with (output / "results.csv").open("w", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerows(sorted(rows, key=lambda r: (r["echannel"], r["schannel"])))
            done = len(rows)
            if done % 8 == 0 or done == len(pairs) or row["status"] != "ok":
                elapsed = time.perf_counter() - started
                print(
                    f"[{done:3}/{len(pairs)}] e={key[0]:2} s={key[1]:2} {row['status']} "
                    f"CAGR={pct(row['cagr']) if row['status'] == 'ok' else row['error']} "
                    f"({elapsed:.0f}s elapsed)",
                    flush=True,
                )
    failures = [r for r in rows if r["status"] != "ok"]
    if failures:
        details = "\n".join(f"e={r['echannel']} s={r['schannel']}: {r['error']}" for r in failures)
        raise RuntimeError(
            f"{len(failures)} backtests failed; partial results are in {output / 'results.csv'}\n{details}"
        )
    rows.sort(key=lambda r: (r["echannel"], r["schannel"]))
    source = ROOT / "strategies" / f"{STRATEGY}.ml"
    shutil.copy2(source, output / source.name)
    shutil.copy2(Path(__file__).resolve(), output / "channel_sweep.py")
    metadata = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "strategy": STRATEGY,
        "strategy_source": str(source.relative_to(ROOT)),
        "strategy_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "scenario": asdict(scenario),
        "cost_config": asdict(config),
        "parameters": {"echannel": list(VALUES), "schannel": list(VALUES), "current": list(CURRENT)},
        "combinations": len(rows),
        "workers": args.workers,
        "elapsed_seconds": time.perf_counter() - started,
        "period": {
            "start": min(curves[key]["days"][0] for key in curves),
            "end": max(curves[key]["days"][-1] for key in curves),
        },
        "command": "uv run python research/analysis/channel_sweep.py",
    }
    leaders = render_html(rows, curves, VALUES, output, metadata)
    metadata["leaders"] = leaders
    metadata["selected_curves"] = {
        f"e{e}_s{s}": curves[(e, s)]
        for e, s in (
            CURRENT,
            (leaders["best_sharpe"]["echannel"], leaders["best_sharpe"]["schannel"]),
            (leaders["best_cagr"]["echannel"], leaders["best_cagr"]["schannel"]),
            (leaders["best_calmar"]["echannel"], leaders["best_calmar"]["schannel"]),
        )
    }
    (output / "summary.json").write_text(json.dumps(metadata, indent=2, default=str) + "\n")
    print(f"\nReport: {output / 'report.html'}", flush=True)
    print(f"Results: {output / 'results.csv'}", flush=True)
    for name in ("best_sharpe", "best_cagr", "best_calmar", "lowest_drawdown"):
        row = leaders[name]
        print(
            f"{name}: e={row['echannel']} s={row['schannel']} CAGR={pct(row['cagr'])} "
            f"Sharpe={fmt(row['sharpe'])} Calmar={fmt(row['calmar'])} MaxDD={pct(row['max_drawdown_pct'])}",
            flush=True,
        )


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, OSError, subprocess.CalledProcessError) as error:
        print(f"channel sweep: {error}", file=sys.stderr)
        raise SystemExit(1) from None
