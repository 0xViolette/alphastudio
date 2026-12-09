import { AreaSeries, type IChartApi, type Time } from "lightweight-charts";
import { For, Show } from "solid-js";
import type { Report as ReportData, Series } from "../api";
import { addLine, Chart, percentFormat, seriesColor, wholeFormat } from "../charts";
import { money, percent } from "../format";
import { alpha, color } from "../theme";
import { Cards, DataTable, Panel, Stats } from "../ui";
import { Distribution } from "./Distribution";
import { MonthlyGrid } from "./MonthlyGrid";

const SECTIONS = [
  { id: "overview", label: "Overview" },
  { id: "statistics", label: "Statistics" },
  { id: "calendar", label: "Calendar" },
  { id: "rolling", label: "Rolling" },
  { id: "distribution", label: "Distribution" },
];

const ROLLING = [
  { key: "sharpe", title: "Rolling Sharpe" },
  { key: "sortino", title: "Rolling Sortino" },
  { key: "volatility", title: "Rolling volatility", percent: true },
  { key: "beta", title: "Rolling beta" },
] as const;

export function Report(props: { report: ReportData; series: Series }) {
  const extended = () => props.report.extended;
  const daily = () => extended().dailyTimes;
  const hasBenchmark = () => extended().eoy.some(row => row.benchmark !== null);
  const rolling = () => ROLLING.filter(item => extended().rolling[item.key].some(value => value !== null));

  return (
    <>
      <nav class="section-nav" aria-label="Report sections">
        <For each={SECTIONS}>{section => <a href={`#section-${section.id}`} onClick={jump(section.id)}>{section.label}</a>}</For>
      </nav>
      <div id="section-overview" class="stack">
        <Cards rows={props.report.cards} />
        <Panel title="Equity and underwater">
          <Chart tools label="Account equity and underwater curve" build={chart => equityAndDrawdown(chart, props.series)} />
        </Panel>
      </div>
      <div id="section-statistics" class="grid-2">
        <Panel title="Account">
          <Stats rows={props.report.overview} />
        </Panel>
        <Show when={props.report.benchmark.length}>
          <Panel title="Versus buy & hold">
            <Stats rows={props.report.benchmark} />
          </Panel>
        </Show>
        <For each={props.report.sections}>
          {section => (
            <Panel title={section.title} hint={`${section.rows.length} figures`} fold="closed">
              <Stats rows={section.rows} />
            </Panel>
          )}
        </For>
      </div>
      <Show when={props.report.monthly.annual.length}>
        <Panel id="section-calendar" title="Monthly account returns">
          <MonthlyGrid data={props.report.monthly} />
        </Panel>
      </Show>
      <Show when={props.report.monthlyPoints.annual.length}>
        <Panel title="Monthly closed-trade points">
          <MonthlyGrid data={props.report.monthlyPoints} points />
        </Panel>
      </Show>
      <div class="grid-2">
        <Panel title="Yearly performance">
          <DataTable
            headers={hasBenchmark() ? ["Year", "Strategy", "Profit", "Benchmark", "Multiplier", "Won"] : ["Year", "Strategy", "Profit"]}
            align={[false, true, true, true, true, false]}
            rows={extended().eoy.map(row =>
              hasBenchmark()
                ? [row.year, percent(row.strategy), money(row.profit), percent(row.benchmark ?? 0), `${(row.multiplier ?? 0).toFixed(2)}×`, row.won ? "Yes" : "No"]
                : [row.year, percent(row.strategy), money(row.profit)],
            )}
          />
        </Panel>
        <Show when={extended().worstDrawdowns.length}>
          <Panel title="Ten worst drawdowns">
            <DataTable
              headers={["Started", "Trough", "Recovered", "Drawdown", "Days"]}
              align={[false, false, false, true, true]}
              rows={extended().worstDrawdowns.map(row => [row.start, row.trough, row.recovered, percent(row.depth), row.days])}
            />
          </Panel>
        </Show>
      </div>
      <Show when={rolling().length}>
        <Panel id="section-rolling" title="Rolling analysis" hint="126 sessions">
          <div class="grid-4">
            <For each={rolling()}>
              {item => (
                <div>
                  <h3>{item.title}</h3>
                  <Chart
                    class="short"
                    label={item.title}
                    build={chart => {
                      const values = extended().rolling[item.key].map(value =>
                        value !== null && "percent" in item ? value * 100 : value,
                      );
                      addLine(chart, daily(), values, {
                        color: seriesColor(0),
                        title: item.title.replace("Rolling ", ""),
                        lineWidth: 2,
                        ...("percent" in item ? { priceFormat: percentFormat } : {}),
                      });
                    }}
                  />
                </div>
              )}
            </For>
          </div>
        </Panel>
      </Show>
      <div id="section-distribution" class="grid-2">
        <Panel title="Cumulative log returns">
          <Chart
            label="Cumulative log returns"
            build={chart => {
              addLine(chart, daily(), extended().logReturns.strategy, { color: seriesColor(0), lineWidth: 2, title: "Strategy" });
              addLine(chart, daily(), extended().logReturns.benchmark, { color: color("muted"), title: "Benchmark" });
            }}
          />
        </Panel>
        <Show when={extended().volatilityMatched.benchmark.length}>
          <Panel title="Volatility-matched returns">
            <Chart
              label="Volatility-matched returns"
              build={chart => {
                const matched = extended().volatilityMatched;
                addLine(chart, daily(), matched.strategy, { color: seriesColor(0), lineWidth: 2, title: "Strategy" });
                addLine(chart, daily(), matched.benchmark, { color: color("muted"), title: "Benchmark" });
                addLine(chart, daily(), matched.matched, { color: seriesColor(3), title: "Volatility matched" });
              }}
            />
          </Panel>
        </Show>
        <Panel title="Daily return distribution">
          <Distribution bins={extended().distributions.daily} label="Daily return distribution" />
        </Panel>
        <Panel title="Monthly return histogram">
          <Distribution bins={extended().distributions.monthly} label="Monthly return histogram" />
        </Panel>
      </div>
      <p class="muted">{props.report.footer}</p>
    </>
  );
}

// Section links scroll inside the content pane; the hash stays the route.
const jump = (id: string) => (event: MouseEvent) => {
  event.preventDefault();
  document.getElementById(`section-${id}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
};

// Equity as an area, the underwater percentage in a pane below.
export function equityAndDrawdown(chart: IChartApi, series: Series) {
  const equity = chart.addSeries(AreaSeries, {
    lineColor: seriesColor(0),
    topColor: alpha(seriesColor(0), 0.25),
    bottomColor: "transparent",
    lineWidth: 1,
    priceLineVisible: false,
    priceFormat: wholeFormat,
    title: "Equity",
  });
  equity.setData(Array.from(series.times, (time, i) => ({ time: time as Time, value: series.equity[i] })));
  drawdownPane(chart, series.times, series.drawdown, color("negative"), 1);
}

export function drawdownPane(chart: IChartApi, times: ArrayLike<number>, drawdown: ArrayLike<number>, lineColor: string, pane: number) {
  const area = chart.addSeries(
    AreaSeries,
    {
      lineColor,
      topColor: "transparent",
      bottomColor: alpha(lineColor, 0.3),
      invertFilledArea: true,
      lineWidth: 1,
      priceLineVisible: false,
      priceFormat: percentFormat,
      title: "Underwater",
    },
    pane,
  );
  area.setData(Array.from(times, (time, i) => ({ time: time as Time, value: drawdown[i] })));
  chart.panes()[pane].setStretchFactor(0.4);
}
