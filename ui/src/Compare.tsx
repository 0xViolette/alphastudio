import type { IChartApi } from "lightweight-charts";
import { createMemo, Errored, For, Loading, Show } from "solid-js";
import { api, type Backtest, type Result } from "./api";
import { backtests, scenario, title } from "./backtests";
import { Skeleton } from "./BacktestView";
import { addLine, Chart, percentFormat, seriesColor, seriesToken } from "./charts";
import { textTone } from "./format";
import { DataTable, Panel } from "./ui";

const name = (backtest: Backtest) => `${title(backtest)}, ${scenario(backtest)}`;
const LOWER_IS_BETTER = ["Time underwater"];
const parse = (value: string) => parseFloat(value.replace(/[,+%×]/g, "").replace("−", "-"));

export function Compare(props: { ids: string[] }) {
  const compared = () =>
    props.ids.map(id => backtests().find(backtest => backtest.id === id)).filter((b): b is Backtest => b !== undefined);
  const results = createMemo(() => Promise.all(props.ids.map(api.result)));

  // Settings whose values are not the same in every backtest.
  const differences = () => {
    const keys = [...new Set(compared().flatMap(b => Object.keys(b.config)))];
    return keys
      .map(key => [key.replaceAll("_", " "), ...compared().map(b => String(b.config[key] ?? "default"))])
      .filter(([, ...values]) => new Set(values).size > 1);
  };
  // Each metric with the column index of its best value.
  const metrics = () =>
    [...new Set(compared().flatMap(b => b.summary.map(row => row.label)))].map(label => {
      const values = compared().map(b => b.summary.find(row => row.label === label)?.value ?? "—");
      const numbers = values.map(parse);
      const pick = LOWER_IS_BETTER.includes(label) ? Math.min : Math.max;
      const best = numbers.some(Number.isNaN) ? -1 : numbers.indexOf(pick(...numbers));
      return { label, values, best };
    });

  return (
    <div class="page">
      <h1>Compare backtests</h1>
      <div class="legend">
        <For each={compared()}>
          {(backtest, i) => (
            <span class="legend-item">
              <i style={{ background: `var(--${seriesToken(i())})` }} />
              {name(backtest)}
            </span>
          )}
        </For>
      </div>
      <div class="grid-2">
        <Panel title="Key metrics" hint="best value marked">
          <div class="table-scroll">
            <table>
              <thead>
                <tr>
                  <th />
                  <For each={compared()}>{backtest => <th class="num">{title(backtest)}</th>}</For>
                </tr>
              </thead>
              <tbody>
                <For each={metrics()}>
                  {metric => (
                    <tr>
                      <th>{metric.label}</th>
                      <For each={metric.values}>
                        {(value, i) => <td class={["num", textTone(value), { best: i() === metric.best && compared().length > 1 }]}>{value}</td>}
                      </For>
                    </tr>
                  )}
                </For>
              </tbody>
            </table>
          </div>
        </Panel>
        <Panel title="Settings that differ">
          <Show when={differences().length} fallback={<p class="muted">Every setting is the same.</p>}>
            <DataTable headers={["", ...compared().map(title)]} rows={differences()} />
          </Show>
        </Panel>
      </div>
      <Errored fallback={error => <p class="error">{String(error())}</p>}>
        <Loading fallback={<Skeleton />}>
          <Show when={results()}>
            {loaded => (
              <Panel title="Equity and underwater" hint="growth of 1 from the first bar">
                <Chart tools log class="tall" label="Equity and underwater curves of the compared backtests" build={chart => overlay(chart, loaded(), compared())} />
              </Panel>
            )}
          </Show>
        </Loading>
      </Errored>
    </div>
  );
}

const multiple = { type: "custom" as const, formatter: (value: number) => `${value.toFixed(2)}×` };

// Growth of 1, shown on a log scale so curves that compound at different rates compare fairly.
function overlay(chart: IChartApi, results: Result[], compared: Backtest[]) {
  results.forEach(({ series }, i) => {
    const growth = Array.from(series.equity, value => value / series.equity[0]);
    const label = compared[i] ? title(compared[i]) : `#${i + 1}`;
    addLine(chart, series.times, growth, { color: seriesColor(i), lineWidth: 2, priceFormat: multiple, title: label });
    addLine(chart, series.times, series.drawdown, { color: seriesColor(i), priceFormat: percentFormat, title: label }, 1);
  });
  chart.panes()[1].setStretchFactor(0.5);
}
