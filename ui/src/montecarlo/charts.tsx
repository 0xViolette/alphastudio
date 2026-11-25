import { For, Show } from "solid-js";
import type { Fan, McDistribution, MonteCarlo } from "../api";
import { band, domain, line, Plot, spacedTicks } from "./Plot";

export const pct1 = (value: number) => `${value.toFixed(1)}%`;
export const compact = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 2 }).format;

// Percentile bands of simulated paths, the median, sampled paths and the actual path.
export function FanChart(props: {
  label: string;
  fan: Fan;
  dates: string[];
  token: "accent" | "negative";
  format: (value: number) => string;
  samples?: { dates: string[]; series: (number | null)[][] };
  thresholds?: number[];
}) {
  const index = () => new Map(props.dates.map((date, i) => [date, i]));
  const y = () => domain([...props.fan.p5, ...props.fan.p95, ...props.fan.history, ...(props.thresholds ?? [])]);
  return (
    <Plot
      label={props.label}
      x={[0, props.dates.length - 1]}
      y={y()}
      xTicks={spacedTicks(props.dates.map(date => date.slice(0, 7)))}
      yFormat={props.format}
    >
      {(x, sy) => (
        <>
          <path d={band(x, sy, props.fan.p5, props.fan.p95)} fill={`var(--${props.token})`} opacity="0.12" />
          <path d={band(x, sy, props.fan.p25, props.fan.p75)} fill={`var(--${props.token})`} opacity="0.22" />
          <For each={props.samples?.series ?? []}>
            {series => (
              <path
                d={line(x, sy, series, i => index().get(props.samples!.dates[i]) ?? i)}
                fill="none"
                stroke="var(--muted)"
                stroke-opacity="0.35"
              />
            )}
          </For>
          <For each={props.thresholds ?? []}>
            {level => <line x1={x(0)} x2={x(props.dates.length - 1)} y1={sy(level)} y2={sy(level)} stroke="var(--negative)" stroke-dasharray="4 4" opacity="0.5" />}
          </For>
          <path d={line(x, sy, props.fan.p50)} fill="none" stroke={`var(--${props.token})`} stroke-width="2" />
          <path d={line(x, sy, props.fan.history)} fill="none" stroke="var(--warning)" stroke-width="2" />
        </>
      )}
    </Plot>
  );
}

// Share of paths per bin, the KDE, and where the actual path falls.
export function Histogram(props: { label: string; dist: McDistribution; format: (value: number) => string; width?: number; height?: number }) {
  const centers = () => props.dist.centers;
  const actualAt = () => {
    const c = centers();
    const step = c.length > 1 ? c[1] - c[0] : 1;
    return (props.dist.actual - c[0]) / step;
  };
  const top = () => Math.max(...props.dist.pmf, ...props.dist.kde) * 100 * 1.1;
  return (
    <figure class="figure">
      <Plot
        label={props.label}
        width={props.width ?? 480}
        height={props.height}
        x={[-0.5, centers().length - 0.5]}
        y={[0, top()]}
        xTicks={spacedTicks(centers().map(props.format), 5)}
        yFormat={pct1}
      >
        {(x, y) => (
          <>
            <For each={props.dist.pmf}>
              {(share, i) => (
                <rect x={x(i() - 0.4)} width={x(0.4) - x(-0.4)} y={y(share * 100)} height={y(0) - y(share * 100)} fill="var(--accent)" opacity="0.5">
                  <title>{`${props.format(centers()[i()])}: ${(share * 100).toFixed(2)}% of paths`}</title>
                </rect>
              )}
            </For>
            <path d={line(x, y, props.dist.kde.map(value => value * 100))} fill="none" stroke="var(--warning)" stroke-width="2" />
            <line x1={x(actualAt())} x2={x(actualAt())} y1={y(0)} y2={y(top())} stroke="var(--warning)" stroke-dasharray="4 3" />
          </>
        )}
      </Plot>
      <figcaption class="muted">
        actual {props.format(props.dist.actual)}
        <Show when={props.dist.summary.rank !== null}> · {Math.round(props.dist.summary.rank! * 100)}th percentile</Show>
      </figcaption>
    </figure>
  );
}

// Each simulated path as max drawdown (x) against CAGR (y); the actual path in amber.
export function RiskReturn(props: { scatter: MonteCarlo["scatter"] }) {
  const xs = () => domain([...props.scatter.drawdown, props.scatter.actual[1]]);
  const ys = () => domain([...props.scatter.cagr, props.scatter.actual[0], 0]);
  const xTicks = () => {
    const [low, high] = xs();
    return Array.from({ length: 6 }, (_, i) => low + ((high - low) * i) / 5).map(value => ({ value, label: pct1(value) }));
  };
  return (
    <Plot label="Risk-return cloud: max drawdown against CAGR" width={480} x={xs()} y={ys()} xTicks={xTicks()} yFormat={pct1}>
      {(x, y) => (
        <>
          <line x1={x(xs()[0])} x2={x(xs()[1])} y1={y(0)} y2={y(0)} stroke="var(--muted)" stroke-dasharray="4 4" />
          <For each={props.scatter.cagr}>
            {(cagr, i) => <circle cx={x(props.scatter.drawdown[i()])} cy={y(cagr)} r="1.8" fill="var(--accent)" opacity="0.4" />}
          </For>
          <circle cx={x(props.scatter.actual[1])} cy={y(props.scatter.actual[0])} r="5" fill="var(--warning)" />
        </>
      )}
    </Plot>
  );
}

// Daily-return autocorrelation bars, squared returns as a line, ±1.96/√n bands.
export function Autocorrelation(props: { acf: MonteCarlo["acf"] }) {
  const lags = () => props.acf.lags;
  const ys = () => domain([...props.acf.acf, ...props.acf.acf_sq, props.acf.band, -props.acf.band], 0.15);
  return (
    <Plot
      label="Autocorrelation of daily returns"
      width={480}
      x={[-0.5, lags().length - 0.5]}
      y={ys()}
      xTicks={spacedTicks(lags().map(String), 8)}
      yFormat={value => value.toFixed(2)}
    >
      {(x, y) => (
        <>
          <For each={props.acf.acf}>
            {(value, i) => (
              <rect
                x={x(i() - 0.35)}
                width={x(0.35) - x(-0.35)}
                y={y(Math.max(value, 0))}
                height={Math.abs(y(value) - y(0))}
                fill={value >= 0 ? "var(--accent)" : "var(--negative)"}
                opacity="0.6"
              />
            )}
          </For>
          <For each={[props.acf.band, -props.acf.band]}>
            {level => <line x1={x(-0.5)} x2={x(lags().length - 0.5)} y1={y(level)} y2={y(level)} stroke="var(--muted)" stroke-dasharray="4 4" />}
          </For>
          <path d={line(x, y, props.acf.acf_sq)} fill="none" stroke="var(--warning)" stroke-width="2" />
        </>
      )}
    </Plot>
  );
}

// Median with its 5–95% range per block length; the actual value dashed.
export function Sensitivity(props: {
  label: string;
  rows: MonteCarlo["bar_sensitivity"];
  pick: (row: MonteCarlo["bar_sensitivity"][number]) => { p5: number; p50: number; p95: number };
  actual: number;
}) {
  const spreads = () => props.rows.map(props.pick);
  const ys = () => domain([...spreads().flatMap(s => [s.p5, s.p95]), props.actual], 0.1);
  const labels = () => props.rows.map(row => (row.primary ? `${row.label.replace(" (primary)", "")}*` : row.label));
  return (
    <Plot
      label={props.label}
      width={480}
      height={200}
      x={[-0.5, props.rows.length - 0.5]}
      y={ys()}
      xTicks={labels().map((label, i) => ({ value: i, label }))}
      yFormat={pct1}
    >
      {(x, y) => (
        <>
          <path d={band(x, y, spreads().map(s => s.p5), spreads().map(s => s.p95))} fill="var(--accent)" opacity="0.15" />
          <line x1={x(-0.5)} x2={x(props.rows.length - 0.5)} y1={y(props.actual)} y2={y(props.actual)} stroke="var(--warning)" stroke-dasharray="4 4" />
          <path d={line(x, y, spreads().map(s => s.p50))} fill="none" stroke="var(--accent)" stroke-width="2" />
          <For each={spreads()}>{(s, i) => <circle cx={x(i())} cy={y(s.p50)} r="3.5" fill="var(--accent)" />}</For>
        </>
      )}
    </Plot>
  );
}
