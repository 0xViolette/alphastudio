"""Self-contained, locally viewable report of the fixed policy and controls."""

from pathlib import Path

import pandas as pd
from engine import CAP, OUT

from research.opening_range.evaluate import performance

LABELS = {
    "whole": "₹15L each, whole lots",
    "ml": "ML breakout",
    "chandelier": "Chandelier",
    "trend": "Simple trend",
    "double": "ML at 2× slippage",
    "half": "Equal initial weights",
}
COLORS = {"ml": "#007766", "chandelier": "#5264bd", "whole": "#b95016", "trend": "#5264bd"}


def section(key, title, detail):
    d = pd.read_csv(OUT / f"{key}_daily.csv", index_col=0, parse_dates=True)
    if key.startswith("extrema"):
        d["whole"] = pd.read_csv(OUT / f"lots_{key.split('_')[1]}_daily.csv", index_col=0, parse_dates=True).combined
    fields = [k for k in LABELS if k in d]
    chart = [k for k in fields if k in COLORS and not (k == "trend" and "chandelier" in fields)]
    values = (d[chart].cumsum() + CAP) / 100000
    low, high = min(30, values.min().min()), max(30, values.max().max())

    def xy(i, x):
        return f"{54 + 850 * i / (len(d) - 1):.1f},{14 + 193 * (high - x) / (high - low):.1f}"

    svg = '<svg viewBox="0 0 930 240" role="img" aria-label="Account value in lakh rupees">'
    for j in range(5):
        val = low + (high - low) * j / 4
        y = 207 - j * 193 / 4
        svg += f'<path d="M54 {y}H904" stroke="#d6e2e6"/><text x="0" y="{y + 4}">{val:.1f}</text>'
    for j in range(5):
        i = round(j * (len(d) - 1) / 4)
        svg += f'<text x="{54 + 850 * j / 4}" y="233" text-anchor="middle">{d.index[i]:%b %y}</text>'
    for k in chart:
        pts = " ".join(xy(i, v) for i, v in enumerate(values[k]))
        svg += f'<polyline fill="none" stroke="{COLORS[k]}" stroke-width="1.7" points="{pts}"/>'
    svg += "</svg>"
    rows = ""
    for k in fields:
        s = performance(d[k])
        dot = f'<b style="color:{COLORS[k]}">●</b> ' if k in chart else ""
        rows += f"""<tr><td>{dot}{LABELS[k]}</td><td>{s["sharpe"]:.2f}</td><td>{s["cagr"]:.1%}</td>
        <td>{s["dd"]:.1%}</td><td>{s["worst"]:.1%}</td><td>{s["pnl"] / 1e5:+.2f}</td></tr>"""
    return f"""<section id="{key}"><div class="date">{d.index[0]:%d %b %Y} – {d.index[-1]:%d %b %Y} · {len(d)} sessions</div>
    <h2>{title}</h2><p>{detail}</p><div class="date">Account value · ₹ lakh</div>{svg}
    <div class="table"><table><thead><tr><th>Strategy</th><th>Sharpe</th><th>CAGR</th><th>Max DD</th><th>Worst day</th><th>Net ₹ lakh</th></tr></thead>{rows}</table></div></section>"""


def main():
    pages = [
        (
            "extrema_test",
            "Synthetic · held out",
            "Synthetic futures, held out",
            "With ₹15 lakh per strategy, the combined Sharpe fell to 1.40 from 1.67 for Chandelier alone. Daily correlation was 0.48. The five best ML trades generated 79% of its net profit.",
        ),
        (
            "minute_test",
            "One-minute fills",
            "Same synthetic signals, one-minute fills",
            "Only paired one-minute closing prices can trigger and fill orders. This test uses the observed premiums for that minute. A paired close can still differ from a simultaneous executable quote.",
        ),
        (
            "futures_test",
            "Futures · held out",
            "Front-month futures, held out",
            "After the five largest winners are removed from the recorded ledger, net P&L falls to −₹4,178. Shorts generated 94% of profits.",
        ),
        (
            "extrema_all",
            "Synthetic · full",
            "Synthetic futures, full sample",
            "Includes development years. Daily correlation was 0.47. The 95% paired block bootstrap interval for the whole-lot Sharpe improvement runs from −0.14 to +0.67.",
        ),
        (
            "futures_all",
            "Futures · full",
            "Futures, full walk-forward history",
            "Annual training starts in 2010. Forecasts begin in 2015. Development and held-out years appear together here.",
        ),
    ]
    buttons = "".join(f'<button onclick="showPanel(this)" data-id="{k}">{label}</button>' for k, label, _, _ in pages)
    panels = "".join(section(k, title, detail) for k, _, title, detail in pages)
    template = Path(__file__).with_name("template.html").read_text()
    (OUT / "index.html").write_text(template.replace("%%NAV%%", buttons).replace("%%PANELS%%", panels))


if __name__ == "__main__":
    main()
