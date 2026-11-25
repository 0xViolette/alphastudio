import { For, Show } from "solid-js";
import type { McTable, MonteCarlo } from "../api";
import { textTone } from "../format";
import { Cards, DataTable, Panel, Stats } from "../ui";
import { Autocorrelation, compact, FanChart, Histogram, pct1, RiskReturn, Sensitivity } from "./charts";

const RISK_ADJUSTED = [
  { key: "sharpe", title: "Sharpe", format: (value: number) => value.toFixed(2) },
  { key: "sortino", title: "Sortino", format: (value: number) => value.toFixed(2) },
  { key: "calmar", title: "Calmar", format: (value: number) => value.toFixed(2) },
  { key: "vol", title: "Annualized volatility", format: pct1 },
];

const sign = (tone: string) => (tone === "positive" ? 1 : tone === "negative" ? -1 : null);

function Table(props: { table: McTable }) {
  return <DataTable headers={props.table.columns} rows={props.table.rows} align={props.table.align.map(align => align === "num")} />;
}

export function McReport(props: { mc: MonteCarlo }) {
  const mc = () => props.mc;
  const validation = () => {
    const deltas = Object.values(mc().validation).filter((value): value is number => value !== null);
    return deltas.length
      ? `Base-path metric replication: max |Δ| = ${Math.max(...deltas.map(Math.abs)).toExponential(1)} against the analytics report.`
      : "Base-path replication unavailable.";
  };

  return (
    <>
      <p class="muted">{mc().subtitle}</p>
      <div class="chips">
        <For each={mc().meta}>{item => <span class="chip">{item.label} <b>{item.value}</b></span>}</For>
      </div>
      <Cards rows={mc().cards.map(card => ({ ...card, sign: sign(card.tone), sub: false }))} />
      <Panel title="Executive read">
        <div class="stack">
          <p>
            <span class={["badge", mc().verdict.tone]}>{mc().verdict.label}</span> {mc().verdict.text}
          </p>
          <div class="grid-4">
            <For each={mc().insights}>
              {insight => (
                <div class={["insight", insight.tone]}>
                  <h3>{insight.title}</h3>
                  <p>{insight.text}</p>
                </div>
              )}
            </For>
          </div>
        </div>
      </Panel>
      <Panel title="Equity fan" hint="5–95% and 25–75% bands · median · actual path in amber · 16 sampled paths">
        <FanChart
          label="Simulated equity percentile fan"
          fan={mc().fan.equity}
          dates={mc().fan.dates}
          token="accent"
          format={compact}
          samples={{ dates: mc().fan.sample_dates, series: mc().fan.samples }}
        />
      </Panel>
      <Panel title="Underwater fan" hint="session-end drawdown bands · thresholds at −10%, −20%, −30%">
        <FanChart label="Simulated underwater percentile fan" fan={mc().fan.underwater} dates={mc().fan.dates} token="negative" format={pct1} thresholds={[-10, -20, -30]} />
      </Panel>
      <div class="grid-2">
        <Panel title="CAGR distribution" hint="share of paths per bin · KDE · actual dashed">
          <Histogram label="CAGR distribution" dist={mc().distributions.cagr} format={pct1} />
        </Panel>
        <Panel title="Max drawdown distribution" hint="bar-level mark-to-market">
          <Histogram label="Max drawdown distribution" dist={mc().distributions.max_dd_pct} format={pct1} />
        </Panel>
        <Panel title="Risk–return cloud" hint="sampled paths · x: max drawdown · y: CAGR · actual in amber">
          <RiskReturn scatter={mc().scatter} />
        </Panel>
        <Panel title="Risk ladder" hint="probability and Monte Carlo standard error">
          <RiskLadder mc={mc()} />
        </Panel>
      </div>
      <Panel title="Risk-adjusted distribution">
        <div class="grid-4">
          <For each={RISK_ADJUSTED.filter(item => mc().distributions[item.key])}>
            {item => (
              <div>
                <h3>{item.title}</h3>
                <Histogram label={`${item.title} distribution`} dist={mc().distributions[item.key]} format={item.format} width={300} height={200} />
              </div>
            )}
          </For>
        </div>
      </Panel>
      <Show when={mc().bar_sensitivity.length}>
        <Panel title="Block-length sensitivity" hint="median with 5–95% range · actual dashed · * primary">
          <div class="stack">
            <div class="grid-2">
              <div>
                <h3>CAGR</h3>
                <Sensitivity label="CAGR by block length" rows={mc().bar_sensitivity} pick={row => row.cagr} actual={mc().distributions.cagr.actual} />
              </div>
              <div>
                <h3>Max drawdown</h3>
                <Sensitivity label="Max drawdown by block length" rows={mc().bar_sensitivity} pick={row => row.drawdown} actual={mc().distributions.max_dd_pct.actual} />
              </div>
            </div>
            <Table table={mc().tables.bar_sensitivity} />
            <h3>Daily cross-checks</h3>
            <Table table={mc().tables.daily_sensitivity} />
          </div>
        </Panel>
      </Show>
      <div class="grid-2">
        <Panel title="Autocorrelation" hint="daily returns (bars) and squared returns (amber) · dashed ±1.96/√n">
          <Autocorrelation acf={mc().acf} />
        </Panel>
        <Panel title="Horizon risk" hint="from inception · drawdown is session-end">
          <Table table={mc().tables.horizons} />
        </Panel>
        <Panel title="Baseline path" hint="the completed backtest before resampling">
          <Stats rows={mc().overview.map(row => ({ ...row, sign: textTone(row.value) === "positive" ? 1 : textTone(row.value) ? -1 : null, sub: false }))} />
        </Panel>
        <Panel title="Probability table" hint="binomial standard errors">
          <Table table={mc().tables.probability} />
        </Panel>
      </div>
      <Panel title="Distribution summary">
        <Table table={mc().tables.distribution} />
      </Panel>
      <Panel title="Closed-trade cross-check" hint="realized round trips · 10-trade circular blocks">
        <Table table={mc().tables.trades} />
      </Panel>
      <Panel title="Methodology" hint={validation()}>
        <div class="stack">
          <ul>
            <For each={mc().methodology}>{item => <li>{item}</li>}</For>
          </ul>
          <h3>Caveats</h3>
          <ul>
            <For each={mc().caveats}>{item => <li>{item}</li>}</For>
          </ul>
          <div class="chips">
            <For each={Object.entries(mc().timings)}>{([key, seconds]) => <span class="chip">{key} <b>{seconds.toFixed(2)}s</b></span>}</For>
          </div>
          <p class="muted">{mc().cache}</p>
        </div>
      </Panel>
    </>
  );
}

// Event probabilities as bars, then the risk-of-ruin thresholds.
function RiskLadder(props: { mc: MonteCarlo }) {
  const largest = () => Math.max(5, ...props.mc.probabilities.map(row => row.p || 0));
  // favourable events want a high probability, adverse ones a low one
  const tone = (row: MonteCarlo["probabilities"][number]) =>
    row.tone === "positive"
      ? row.p >= 95 ? "positive" : row.p >= 80 ? "warn" : "negative"
      : row.p <= 0 ? "positive" : row.p < 1 ? "warn" : row.tone;
  return (
    <div class="stack">
      <For each={props.mc.probabilities}>
        {row => (
          <div class="ladder">
            <span>{row.label}</span>
            <span class={["num", tone(row)]}>
              {row.p.toFixed(2)}% <span class="muted">±{row.se.toFixed(2)}</span>
            </span>
            <span class="ladder-bar">
              <i class={tone(row)} style={{ width: `${Math.min(100, (row.p / largest()) * 100)}%` }} />
            </span>
          </div>
        )}
      </For>
      <h3>Risk of ruin · ever below threshold</h3>
      <div class="grid-4">
        <For each={props.mc.ruin.thresholds}>
          {row => (
            <div>
              <span class="muted">Equity &lt; {row.label}</span>
              <div class={["num", row.p > 1 ? "negative" : row.p > 0 ? "warn" : "positive"]}>
                {row.p.toFixed(2)}% <span class="muted">±{row.se.toFixed(2)} pp</span>
              </div>
            </div>
          )}
        </For>
      </div>
      <p class="muted">
        Worst simulated minimum equity {props.mc.ruin.worst_min_equity.toFixed(1)}% of initial; median{" "}
        {props.mc.ruin.median_min_equity.toFixed(1)}%, on the mark-to-market path.
      </p>
    </div>
  );
}
