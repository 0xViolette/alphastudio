"""Render a self-contained report from the incremental and benchmark ledgers."""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from research.intraday_ml.panel import OUT
from research.opening_range import evaluate, trades


def build():
    x = pd.read_csv(OUT / "extra_daily.csv", index_col="date", parse_dates=["date"])
    old = pd.read_csv(Path("reports/opening_range/surge_short_fills.csv"), parse_dates=["date"])
    new = pd.read_csv(OUT / "extra_fills.csv", parse_dates=["date"])
    cases = pd.read_csv(OUT / "extra.csv").query("minute==6").set_index("slip")

    def mark(t, bps):
        buy = np.where(t.side > 0, t.buy_or_sell, t.cover_or_sell) * t.qty * (1 + bps / 10000)
        sell = np.where(t.side > 0, t.cover_or_sell, t.buy_or_sell) * t.qty * (1 - bps / 10000)
        net = sell - buy - trades.costs(buy, sell)
        return net.groupby(t.date).sum().reindex(x.index, fill_value=0)

    def summary(pnl):
        m = evaluate.performance(pnl)
        return [f"{m['sharpe']:.3f}", f"{m['cagr']:.2%}", f"{m['dd']:.2%}", f"₹{30 + pnl.sum() / 1e5:.2f}L"]

    output = {}
    review = pd.read_csv(OUT / "review.csv")
    table_names = {
        "original": "Original shorts",
        "primary": "Ridge filter",
        "direct_tree": "Direct tree",
        "direct_ensemble": "Direct blend",
        "break_tree": "Breakdown tree",
        "break_ensemble": "Breakdown blend",
    }
    for fee in [5, 10, 15]:
        comparison = review[review.slip == fee].set_index("strategy")
        holdout = []
        for key, label in table_names.items():
            row = comparison.loc[key]
            holdout.append(
                [
                    label,
                    f"{row.net_2026 / 1e5:+.2f}",
                    f"{row.same_cap_sharpe:.3f}",
                    f"{row.net_all / 1e5:+.2f}",
                    f"{row.pair_sharpe:.3f}",
                ]
            )
        prior = x.pnl + mark(old, fee)
        extra = mark(new, fee)
        total = prior + extra
        check = cases.loc[fee]
        np.testing.assert_allclose(check.pair_sharpe, evaluate.performance(total)["sharpe"])
        np.testing.assert_allclose(check.extra_pnl, extra.sum())
        output[fee] = {
            "holdout": holdout,
            "table": [summary(x.pnl), summary(prior), summary(total)],
            "series": (extra.cumsum() / 1000).round(3).tolist(),
            "pnl": round(extra.sum() / 1e5, 3),
            "trimmed": round(check.extra_ex5),
            "low": round(check.delta_sharpe_low, 4),
            "high": round(check.delta_sharpe_high, 4),
        }
    dates = x.index.strftime("%Y-%m-%d").tolist()
    (OUT / "index.html").write_text(
        PAGE.replace("__MODEL__", json.dumps(output)).replace("__DATES__", json.dumps(dates))
    )


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Does machine learning add an edge? · NSE</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f4ef;color:#152d38;font:16px/1.55 system-ui,sans-serif}
main{max-width:1010px;margin:auto;padding:4vw 3vw 6vw}h1,h2{font:normal 44px/1.15 Georgia,serif;letter-spacing:-.02em;margin:14px 0}
h2{font-size:26px}small{color:#526160;font-size:12px;letter-spacing:.1em;font-weight:bold}
p{max-width:82ch;margin:10px 0 18px}section{background:white;border:1px solid #d6ddd8;border-radius:14px;padding:2.9%;margin:18px 0}
nav{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
select{font:inherit;border:1px solid #628982;color:inherit;border-radius:6px;background:#fff;padding:7px 10px}
table{border-collapse:collapse;width:100%;text-align:right;margin:10px 0 22px;font-variant-numeric:tabular-nums}
td,th{padding:10px 2px;border-bottom:1px solid #e2e9e8}th{font-size:13px;color:#5f7070}
td:first-child,th:first-child{text-align:left}tr:last-child td{color:#006756;font-weight:650}
svg{display:block;width:100%}text{fill:#445c63;font:15px system-ui}
.note{font-size:14px;color:#4f6067}#interval{background:#edf6f2;padding:14px;border-radius:8px}
a{color:#006756}strong{color:#026e5c}@media(max-width:620px){h1{font-size:32px}table{font-size:12px}th{font-size:11px}text{font-size:21px}}
</style><main>
<small>INDIA &nbsp; / &nbsp; NSE INTRADAY &nbsp; / &nbsp; 25 OCT 2021 – 24 SEP 2026</small>
<h1>Machine learning at the open</h1>
<p>The blend of ridge regression and boosted trees on breakdown shorts led the 2026 test at base costs. The simpler short rule had the higher combined Sharpe over the full history. Doubling slippage erased the blend’s cumulative stock profit.</p>
<section><nav><b>181 unseen sessions · 1 Jan – 24 Sep 2026</b><label>Stock slippage per side &nbsp; <select id="slip">
<option value="5">5 basis points</option><option value="10">10 basis points</option><option value="15">15 basis points</option></select></label></nav>
<table><thead><tr><th>Added to Chandelier</th><th>2026 ₹L</th><th>2026 SR</th><th>Full ₹L</th><th>Full SR</th></tr></thead><tbody id="new"></tbody></table>
<p class="note">₹L shows net stock profit in lakh. SR shows combined Sharpe. For the 2026 comparison all models start from Chandelier’s December 2025 balance. The full test starts at ₹30 lakh. Chandelier alone scored 1.760 in 2026 and 1.804 over the full history.</p>
<p>At 5 bp per side the blend earned ₹47,654 more than the simple rule with matching size limits. The paired 95% interval for the Sharpe advantage ranged from −0.100 to +0.169. No clear winner emerged.</p>
<a href="review.csv">2026 comparison</a> · <a href="break_ensemble_validation.csv">343 blend trades</a> · <a href="forward_controls.csv">Controls</a></section>
<h2>Why the direct tree looked promising in 2021–25</h2>
<p>At 09:20 a separate tree forecast stock returns relative to peers. After reserving every original short order, 102 new trades fit into vacant slots. In 2026 the next 14 extra trades lost ₹43,979 at base costs.</p>
<section><b>Historical comparison through 31 December 2025</b>
<table><thead><tr><th>Strategies</th><th>Sharpe</th><th>CAGR</th><th>Max DD</th><th>Final</th></tr></thead><tbody id="rows"></tbody></table>
<nav><b>Cumulative profit from the 102 extra trades</b><strong id="pnl"></strong></nav>
<svg viewBox="0 0 900 245" id="plot" role="img" aria-label="Cumulative net profit attributable solely to incremental tree trades"></svg>
<div id="interval" aria-live="polite"></div>
<p class="note">Stock costs include brokerage and taxes. 1 bp equals 0.01%. Chandelier keeps 0.5% premium slippage and zero extra ticks. The paired 95% interval uses 5,000 resamples of 21-session blocks. Choosing this combination after the comparison makes the interval optimistic.</p></section>
<h2>What worked and what failed</h2>
<p>The primary ridge filter kept 786 shorts. It earned ₹6.79 lakh at base costs, but the same short list without the filter earned ₹11.26 lakh. The direct tree earned ₹2.06 lakh on 154 trades before excluding order conflicts. Its daily P&amp;L correlation with Chandelier was −0.006.</p>
<p>At base costs, 72% of incremental profit was earned by the end of 2022. The retrospective universe, short permissions and prices available in size remain uncertain.</p>
<section><b>Reproduce the findings</b><p>
<a href="extra_fills.csv">Extra trades</a> · <a href="extra_daily.csv">Daily accounts</a> · <a href="threshold.csv">Forecast cutoffs</a> · <a href="results.csv">Execution stresses</a> · <a href="all_rules.csv">27 variants</a> · <a href="folds.json">Training dates</a></p></section></main>
<script>
const data=__MODEL__,dates=__DATES__,el=id=>document.getElementById(id);
function update(){
 const a=data[el("slip").value];
 el("new").innerHTML=a.holdout.map(r=>'<tr>'+r.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('');
 el("rows").innerHTML=a.table.map((r,i)=>'<tr><td>'+['Chandelier','+ Original shorts','+ Shorts + tree'][i]+'</td>'+r.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('');
 el("pnl").textContent='₹'+a.pnl.toFixed(2)+' lakh';
 el("interval").textContent='After removing the five best days, ₹'+a.trimmed.toLocaleString('en-IN')+' remains. The estimated 95% interval for the incremental Sharpe change runs from '+a.low+' to '+a.high+'.';
 const X=i=>90+792*i/(dates.length-1),Y=v=>198-v*.95;
 let s=[0,50,100,150].map(v=>'<path stroke="#dbe6e3" d="M90 '+Y(v)+' h792"/><text x="82" y="'+(Y(v)+5)+'" text-anchor="end">₹'+v+'k</text>').join('');
 for(let y=2022;y<=2025;y++){const x=X(dates.findIndex(d=>d.startsWith(String(y))));s+='<text x="'+x+'" y="233" text-anchor="middle">'+y+'</text>'}
 el('plot').innerHTML=s+'<polyline fill="none" stroke="#007966" stroke-width="2.4" points="'+a.series.map((v,i)=>X(i).toFixed(1)+','+Y(v).toFixed(1)).join(' ')+'"/>';
}
el("slip").onchange=update;update();
</script></html>"""

if __name__ == "__main__":
    build()
