"""Build an offline comparison from audited fills. No data service or credentials required."""

import json

import numpy as np
import pandas as pd

from research.opening_range import evaluate, trades
from research.opening_range.daily import OUT


def build():
    x = pd.read_csv(OUT / "surge_short_daily.csv", index_col="date", parse_dates=["date"])
    t = pd.read_csv(OUT / "short_replay.csv", parse_dates=["date"])
    check = pd.read_csv(OUT / "short_stress.csv").set_index("case")

    def account(p):
        eq = trades.CAPITAL + p.cumsum()
        dd = eq / eq.cummax().clip(lower=trades.CAPITAL) - 1
        metrics = evaluate.performance(p)
        return {
            "equity": (eq / 1e5).round(4).tolist(),
            "drawdown": (dd * 100).round(4).tolist(),
            "summary": [
                f"{metrics['sharpe']:.3f}",
                f"{metrics['cagr']:.2%}",
                f"{metrics['dd']:.2%}",
                f"₹{eq.iloc[-1] / 1e5:.2f}L",
            ],
        }

    output = {"solo": account(x.pnl)}
    for bps in [5, 10, 15]:
        for penalty in [False, True]:
            if penalty and bps == 15:
                continue
            price = t.entry
            end = t.exit50
            buy = end * t.qty * (1 + bps / 10000)
            sell = price * t.qty * (1 - bps / 10000)
            net = sell - buy - trades.costs(buy, sell)
            if penalty:
                net -= 0.002 * t.qty * (price * (t.qty > 0.10 * t.print_vol) + end * (t.qty > 0.10 * t.cover_vol))
            daily = net.groupby(t.date).sum().reindex(x.index, fill_value=0)
            if bps == 5 and not penalty:
                np.testing.assert_allclose(daily, x.strategy_pnl, atol=1e-6)
            key = f"{bps}bp" + (" plus 20bp on thin fills" if penalty else "")
            row = check.loc["base" if key == "5bp" else key]
            np.testing.assert_allclose(daily.sum(), row.pnl)
            combo = account(x.pnl + daily)
            np.testing.assert_allclose(float(combo["summary"][0]), row.pair_sharpe, atol=0.00051)
            output[key] = combo | {
                "net": round(row.net_bp, 2),
                "low": round(row.delta_sharpe_low, 3),
                "high": round(row.delta_sharpe_high, 3),
                "profit": round(row.pnl / 1e5, 2),
            }
    dates = x.index.strftime("%Y-%m-%d").tolist()
    (OUT / "index.html").write_text(
        PAGE.replace("__MODEL__", json.dumps(output)).replace("__DATES__", json.dumps(dates))
    )


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Opening breakdowns | NSE study</title>
<style>
*{box-sizing:border-box}body{background:#f5f6f3;color:#122c33;margin:0;font:16px/1.5 system-ui,sans-serif}
main{max-width:1060px;margin:auto;padding:4vw 3vw}h1{font:clamp(30px,5vw,52px)/1.12 Georgia,serif;letter-spacing:-.03em;margin:14px 0}
small{letter-spacing:.1em;color:#396066;font-weight:650}p{max-width:80ch;margin:12px 0 22px}
section{background:white;border:1px solid #d5dedb;border-radius:14px;padding:2.5%;margin:14px 0}
nav{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
select{font:inherit;padding:8px;border:1px solid #acbfbc;border-radius:6px;background:white;color:inherit;max-width:100%}
table{border-collapse:collapse;width:100%;text-align:right;font-variant-numeric:tabular-nums;margin-bottom:14px}
th,td{padding:11px 2px;border-bottom:1px solid #e7eeeb}th{font-size:13px;color:#576973}
td:first-child,th:first-child{text-align:left}tr:last-child td{color:#006b60;font-weight:650}
svg{display:block;width:100%;overflow:visible}text{fill:#546770;font:14px system-ui}
.note{font-size:14px;color:#4a6268}#info{background:#e9f4ee;padding:14px;border-radius:8px;font-variant-numeric:tabular-nums}
a{color:#006b60}b{font-weight:650} @media(max-width:620px){table{font-size:12px}th{font-size:11px}text{font-size:23px}}
</style><main>
<small>NSE CASH EQUITIES &nbsp; / &nbsp; 25 OCT 2021 – 31 DEC 2025</small>
<h1>Shorting high-volume breakdowns</h1>
<p>On 1,298 trades the morning sell-off tended to continue. Execution costs decide how much of the move survives. Compare the same ₹30 lakh Chandelier account with and without the intraday trades.</p>
<nav><label for="cost"><b>Stock slippage per side</b></label><select id="cost">
<option value="5bp">5 bp · base</option><option value="5bp plus 20bp on thin fills">5 bp + thin fill penalty</option>
<option value="10bp">10 bp</option><option value="10bp plus 20bp on thin fills">10 bp + thin fill penalty</option><option value="15bp">15 bp</option></select></nav>
<section><table><thead><tr><th>Account</th><th>Sharpe</th><th>CAGR</th><th>Max DD</th><th>Final</th></tr></thead><tbody id="numbers"></tbody></table>
<nav><b>Daily account value · ₹ lakh</b><span class="note">1,040 sessions</span></nav>
<svg viewBox="0 0 940 260" id="equity" role="img" aria-label="Daily account values"></svg>
<b>Drawdown · %</b><svg viewBox="0 0 940 162" id="drawdown" role="img" aria-label="Percentage below the previous peak"></svg>
<div id="info" aria-live="polite"></div></section>
<p class="note">1 basis point is 0.01%. The thin fill scenario adds 20 bp to each order above 10% of that minute’s recorded volume. Fees are included throughout. Chandelier has 0.5% premium slippage and no extra ticks.</p>
<section><b>How the short signal works</b>
<p>At 09:20, rank eligible red five-minute candles by opening volume divided by the preceding 14 openings’ mean. Require at least 5× and keep up to five. From 09:21 sell at the opening low or worse on a gap. Cover half a daily ATR above entry or at 15:15. No overnight position.</p>
<b>What could change the result</b>
<p>The short side stood out after several comparisons. The 95% interval uses 21-session blocks and omits selection uncertainty. Historical membership is incomplete and minute prices cannot establish fills. The unchanged Chandelier positions plus these trades require additional margin.</p>
<a href="short_stress.csv">Sensitivity</a> · <a href="short_replay.csv">Trade ledger</a> · <a href="comparison.csv">All strategies</a> · <a href="yearly.csv">Annual results</a></section>
</main>
<script>
const model=__MODEL__,dates=__DATES__,el=id=>document.getElementById(id);
function plot(key,combo,h,levels){
 const X=i=>64+860*i/(dates.length-1), Y=v=>12+(h-47)*(levels.at(-1)-v)/(levels.at(-1)-levels[0]);
 let s=levels.map(v=>'<path stroke="#e4eae7" d="M64 '+Y(v)+' h860"/><text x="52" text-anchor="end" y="'+(Y(v)+5)+'">'+v+'</text>').join('');
 for(let y=2022;y<=2025;y++){let x=X(dates.findIndex(d=>d.startsWith(String(y))));s+='<text x="'+x+'" y="'+(h-7)+'" text-anchor="middle">'+y+'</text>'}
 for(let [data,color] of [[model.solo,"#7f8996"],[combo,"#008276"]]){
 s+='<polyline fill="none" stroke="'+color+'" stroke-width="1.9" points="'+data[key].map((v,i)=>X(i).toFixed(1)+','+Y(v).toFixed(2)).join(' ')+'"/>'}
 el(key).innerHTML=s;
}
function update(){
 const a=model[el('cost').value];
 el('numbers').innerHTML=[['Chandelier',model.solo],['+ Short',a]].map(([name,d])=>'<tr><td>'+name+'</td>'+d.summary.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('');
 plot('equity',a,260,[20,40,60,80,100,120]);plot('drawdown',a,162,[-15,-10,-5,0]);
 el('info').textContent='Stock P&L '+(a.profit<0?'−':'')+'₹'+Math.abs(a.profit).toFixed(2)+' lakh  ·  '+a.net+' bp net on traded value  ·  95% interval for the Sharpe change from '+a.low+' to '+a.high;
}
el('cost').onchange=update;update();
</script></html>"""

if __name__ == "__main__":
    build()
