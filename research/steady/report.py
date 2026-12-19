"""Produce a portable HTML comparison with selectable daily NAV and drawdown charts."""

from html import escape

import numpy as np
import pandas as pd

from workspace import ROOT

OUT = ROOT / "reports" / "steady"
LABELS = ["Chandelier", "Fixed split", "Two ETFs", "Capped momentum", "Six signals", "Four signals"]
COLORS = ["#435468", "#087569", "#b67005", "#6548a0", "#ad3556", "#3d719a"]


def chart(frame, drawdown):
    series = frame / 100000
    if drawdown:
        series = 100 * (frame / frame.cummax().clip(lower=3000000) - 1)
    step = 5 if drawdown else 25
    low = step * np.floor(series.min().min() / step)
    high = step * np.ceil(series.max().max() / step)
    x = np.linspace(65, 870, len(frame))

    def y(value):
        return 215 - 195 * (value - low) / (high - low)

    title = "Decline from the previous peak (%)" if drawdown else "Account value (₹ lakh)"
    parts = [f'<h3>{title}</h3><svg viewBox="0 0 900 250" role="img"><title>{title}</title>']
    for v in np.arange(low, high + 1, step):
        parts.append(
            f'<path stroke="#d8dee3" d="M65 {y(v)}h805"/><text x="52" y="{y(v) + 5}" text-anchor="end">{v:.0f}</text>'
        )
    for i in np.flatnonzero(np.diff(frame.index.year)) + 1:
        parts.append(f'<text x="{x[i]}" y="240" text-anchor="middle">{frame.index[i].year}</text>')
    for i, name in enumerate(frame):
        points = " ".join(f"{a:.1f},{b:.1f}" for a, b in zip(x, y(series[name])))
        parts.append(
            f'<polyline class="s{i}" points="{points}" fill="none" stroke="{COLORS[i]}" stroke-width="1.65"><title>{name}</title></polyline>'
        )
    return "".join(parts) + "</svg>"


def section(kind, period):
    def read(suffix):
        return pd.read_csv(OUT / f"{kind}{suffix}.csv", parse_dates=["date"], index_col="date")

    main = read("")
    paths = [main.base, read("_candidate").nav, read("_passive").nav, main.nav, read("_six").nav, read("_four").nav]
    frame = pd.concat(paths, axis=1)
    frame.columns = LABELS
    cases = pd.read_csv(OUT / "cases.csv").query("kind == @kind").set_index("case")
    controls = pd.read_csv(OUT / "controls.csv").query("kind == @kind and case == 'breadth'").set_index("score")
    chosen = pd.read_csv(OUT / "candidate_cases.csv").query("kind == @kind and case == 'fixed'").iloc[0]
    rows = [
        cases.loc["main"],
        chosen,
        cases.loc["passive"],
        cases.loc["main"],
        controls.loc["six"],
        controls.loc["four"],
    ]
    html = f'<section><h2>{period}</h2><div class="scroll"><table><tr><th>Account</th><th>CAGR</th><th>Sharpe</th><th>Max drawdown</th><th>Worst month</th><th>Final ₹ lakh</th></tr>'
    for i, row in enumerate(rows):
        key = "solo_" if i == 0 else "combined_"
        html += f"""<tr><td style="color:{COLORS[i]}">{LABELS[i]}</td>
        <td>{row[key + "cagr"]:.2%}</td><td>{row[key + "sharpe"]:.2f}</td>
        <td>{row[key + "drawdown"]:.2%}</td><td>{row[key + "worst_month"]:.2%}</td>
        <td>{frame.iloc[-1, i] / 100000:.2f}</td></tr>"""
    html += "</table></div><p>Choose the lines to compare.</p>"
    for i, name in enumerate(LABELS):
        html += f'<input type="checkbox" id="{kind}{i}" class="c{i}" {"checked" if i < 3 else ""}><label style="color:{COLORS[i]}" for="{kind}{i}">{name}</label> '
    html += chart(frame, False) + chart(frame, True)
    html += '<details><summary>Annual returns, including partial years</summary><div class="scroll">'
    annual = frame.pct_change().fillna(frame / 3000000 - 1)
    html += ((annual + 1).groupby(frame.index.year).prod() - 1).to_html(float_format="{:.1%}".format, border=0)
    return html + "</div></details></section>"


def report():
    css = """
    body{max-width:930px;margin:auto;padding:4vw;color:#1b3043;font:16px/1.55 system-ui;background:#fcfbf8}
    h1{font-size:clamp(30px,5vw,48px);line-height:1.1;letter-spacing:-.04em}
    h2{letter-spacing:-.025em;margin-top:2em}h3{font-size:.95rem;margin-bottom:0}
    p{max-width:80ch}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;white-space:nowrap}
    th,td{text-align:right;padding:.55em;border-bottom:1px solid #d8dee3;font-size:.9rem}
    th:first-child,td:first-child{text-align:left;font-weight:650}
    .scroll{overflow:auto}text{fill:#516575;font-size:14px}
    label{margin:0 1em 0 .15em;font-size:.9rem;font-weight:650}
    summary,input,label{cursor:pointer}summary{font-weight:650;padding:.7em 0}
    section{padding-bottom:1em;border-bottom:1px solid #d8dee3}
    svg{display:block;width:100%}small{letter-spacing:.12em;color:#087569;font-weight:700}
    """
    css += "".join(f".c{i}:not(:checked) ~ svg .s{i}{{display:none}}" for i in range(len(LABELS)))
    body = (
        """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Chandelier with Indian stocks and gold</title><style>"""
        + css
        + """</style><body>
    <small>ALPHASTUDIO &nbsp; / &nbsp; RESEARCH &nbsp; / &nbsp; 24 DEC 2026</small>
    <h1>Chandelier with Indian stocks and gold</h1>
    <p>Every account starts with ₹30 lakh and takes the same Chandelier trades. Each companion targets 35% of the account.
    Cash earns zero. Returns include modelled execution costs, before income tax. Sharpe uses the IIMA risk-free series.</p>
    <p><b>Fixed split</b> is the paper candidate. Each month it targets 17.5% in GOLDBEES and 17.5% in 20 low-beta stocks
    ranked by momentum over three horizons and by risk-adjusted momentum. It was selected after comparing alternatives.</p>
    <p><b>Capped momentum</b> is the primary test. It holds up to 20 stocks with beta at most one and shifts toward GOLDBEES
    when fewer stocks rise. <b>Two ETFs</b> targets equal amounts of NIFTYBEES and GOLDBEES.
    <b>Six signals</b> and <b>Four signals</b> replace the stock ranking after inspecting the primary result. Only six uses sector estimates.</p>"""
    )
    body += section("synthetic", "NIFTY synthetic futures · 25 Oct 2021 – 21 Dec 2026")
    body += section("futures", "NIFTY futures · 4 Jan 2010 – 31 Dec 2020")
    tests = pd.read_csv(OUT / "bootstrap.csv").query("kind == 'synthetic' and block == 21")
    body += """<h2>How precise is the recent improvement?</h2>
    <p>95% intervals across 5,000 paired resamples of 21-session blocks. CAGR differences are in percentage points.
    Intervals exclude rule selection and execution uncertainty. The T-bill case pays interest on residual cash in both accounts.</p>
    <div class="scroll"><table><tr><th>Comparison</th><th>CAGR change</th><th>Sharpe change</th></tr>"""
    names = {
        "solo": "Capped vs solo",
        "passive": "Capped vs two ETFs",
        "passive vs solo": "Two ETFs vs solo",
        "cash earns bills": "Capped vs solo with T-bills",
    }
    extra = pd.read_csv(OUT / "candidate_bootstrap.csv").query("kind == 'synthetic' and block == 21").copy()
    extra["reference"] = "fixed " + extra["case"] + " " + extra["against"]
    names.update(
        {
            "fixed fixed solo": "Fixed split vs solo",
            "fixed fixed passive": "Fixed split vs two ETFs",
            "fixed bills solo": "Fixed split vs solo with T-bills",
        }
    )
    for row in pd.concat([extra, tests]).itertuples():
        body += f"""<tr><td>{escape(names[row.reference])}</td><td>{row.growth_low * 100:+.2f} to {row.growth_high * 100:+.2f}</td>
        <td>{row.sharpe_low:+.2f} to {row.sharpe_high:+.2f}</td></tr>"""
    body += """</table></div><p>The earlier period informed the design and has contract-roll gaps. The later years have been
    examined in previous studies. Simulated fills, margins and historical corporate actions need independent validation.
    The capped momentum account falls short on three days if all buys must be funded before sales and margin is 20% of peak notional.</p></body></html>"""
    (OUT / "index.html").write_text(body)


if __name__ == "__main__":
    report()
