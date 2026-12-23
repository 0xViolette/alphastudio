import { AreaSeries, type IChartApi, type Time } from "lightweight-charts";
import { createSignal, For, onSettled, Show } from "solid-js";
import type { JSX } from "@solidjs/web";
import type { Report as ReportData, Row, Series } from "../api";
import { addLine, Chart, percentFormat, seriesColor, wholeFormat } from "../charts";
import { money, percent, tone } from "../format";
import { glass } from "../glass";
import { alpha, color } from "../theme";
import { Cards, DataTable, Panel, Stats } from "../ui";
import { Distribution } from "./Distribution";
import { MonthlyGrid } from "./MonthlyGrid";

const SECTIONS = [
  { id: "overview", label: "Performance" },
  { id: "calendar", label: "Returns" },
  { id: "drawdowns", label: "Drawdowns" },
  { id: "benchmark", label: "Benchmark" },
  { id: "rolling", label: "Rolling" },
  { id: "distribution", label: "Distribution" },
  { id: "statistics", label: "Statistics" },
];

const ROLLING = [
  { key: "sharpe", title: "Rolling Sharpe" },
  { key: "sortino", title: "Rolling Sortino" },
  { key: "volatility", title: "Rolling volatility", percent: true },
  { key: "beta", title: "Rolling beta" },
] as const;

// What leads a report, and what stands under its equity curve; the rest is under Statistics.
const LEAD = [["CAGR", "CAGR"], ["Sharpe ratio", "Sharpe ratio"], ["Maximum drawdown", "Max drawdown"]];
const UNDER = ["Calmar ratio", "Sortino ratio", "Trade profit factor", "Closed-trade win rate", "Annualized volatility"];

// The performance and its equity curve, then a chapter for each part of it.
export function Report(props: { report: ReportData; series: Series }) {
  const extended = () => props.report.extended;
  const daily = () => extended().dailyTimes;
  const hasBenchmark = () => extended().eoy.some(row => row.benchmark !== null);
  const rolling = () => ROLLING.filter(item => extended().rolling[item.key].some(value => value !== null));
  const years = () => props.report.monthly.annual;
  const worst = () => extended().worstDrawdowns;
  const metric = (label: string) => row(props.report.cards, label) ?? row(props.report.sections.flatMap(section => section.rows), label);
  const sections = () =>
    SECTIONS.filter(({ id }) =>
      id === "calendar" ? years().length || props.report.monthlyPoints.annual.length
      : id === "drawdowns" ? worst().length
      : id === "benchmark" ? props.report.benchmark.length
      : id === "rolling" ? rolling().length
      : true,
    );
  const [current, setCurrent] = createSignal("overview");

  onSettled(() => {
    const scroller = document.querySelector(".content");
    if (!scroller) return;
    const update = () => {
      let active = "overview";
      for (const section of sections()) {
        const element = document.getElementById(`section-${section.id}`);
        if (element && element.getBoundingClientRect().top <= 180) active = section.id;
      }
      setCurrent(active);
    };
    scroller.addEventListener("scroll", update, { passive: true });
    update();
    return () => scroller.removeEventListener("scroll", update);
  });

  return (
    <>
      <nav ref={glass} class="section-nav" aria-label="Report sections">
        <For each={sections()}>{section => <a href={`#section-${section.id}`} aria-current={current() === section.id ? "location" : undefined} onClick={jump(section.id)}>{section.label}</a>}</For>
      </nav>
      <div class="chapters">
        <section id="section-overview" class="report-section hero" aria-label="Performance">
          <div class="hero-top">
            <For each={LEAD}>
              {([key, label]) => (
                <div>
                  <span>{label}</span>
                  <p class={["figure", tone(metric(key)?.sign)]}>{metric(key)?.value ?? "—"}</p>
                </div>
              )}
            </For>
          </div>
          <Chart tools class="hero-chart" label="Account equity" build={chart => equityArea(chart, props.series)} />
          <Cards rows={UNDER.flatMap(key => metric(key) ?? [])} />
        </section>
        <Show when={years().length || props.report.monthlyPoints.annual.length}>
          <Chapter id="calendar" title="Returns" lede={`Account return by month${years().length ? `, positive in ${years().filter(year => year.value > 0).length} of ${years().length} years` : ""}. The first and last years may be part years.`}>
            <Show when={years().length}>
              <MonthlyGrid data={props.report.monthly} />
            </Show>
            <div>
              <h3>Annual returns</h3>
              <DataTable
                headers={hasBenchmark() ? ["Year", "Strategy", "Profit", "Benchmark", "Multiplier", "Won"] : ["Year", "Strategy", "Profit"]}
                align={[false, true, true, true, true, false]}
                rows={extended().eoy.map(row =>
                  hasBenchmark()
                    ? [row.year, percent(row.strategy), money(row.profit), percent(row.benchmark ?? 0), `${(row.multiplier ?? 0).toFixed(2)}×`, row.won ? "Yes" : "No"]
                    : [row.year, percent(row.strategy), money(row.profit)],
                )}
              />
            </div>
            <Show when={props.report.monthlyPoints.annual.length}>
              <Panel title="Monthly closed-trade points" level={3} fold="closed">
                <MonthlyGrid data={props.report.monthlyPoints} points />
              </Panel>
            </Show>
          </Chapter>
        </Show>
        <Show when={worst().length}>
          <Chapter id="drawdowns" title="Drawdowns" lede={`Max drawdown ${percent(Math.abs(worst()[0].depth))}. ${lasted(worst()[0])}`}>
            <Chart class="medium-chart" label="Drawdown from the account's peak equity" build={chart => drawdownPane(chart, props.series.times, props.series.drawdown, color("negative"), 0)} />
            <div>
              <h3>Ten worst drawdowns</h3>
              <DataTable
                headers={["Started", "Trough", "Recovered", "Drawdown", "Days"]}
                align={[false, false, false, true, true]}
                rows={worst().map(row => [row.start, row.trough, row.recovered, percent(row.depth), row.days])}
              />
            </div>
          </Chapter>
        </Show>
        <Show when={props.report.benchmark.length}>
          <Chapter id="benchmark" title="Benchmark" lede={`Buy and hold returned ${row(props.report.benchmark, "Buy & hold total return")?.value.replace(/^\+/, "")} on the same instrument over the same dates.`}>
            <div class="grid-2">
              <div>
                <h3>Cumulative log returns</h3>
                <Chart label="Cumulative log returns" build={logReturns} />
              </div>
              <Show when={extended().volatilityMatched.benchmark.length}>
                <div>
                  <h3>Volatility-matched returns</h3>
                  <Chart
                    label="Volatility-matched returns"
                    build={chart => {
                      const matched = extended().volatilityMatched;
                      addLine(chart, daily(), matched.strategy, { priceFormat: wholeFormat, color: seriesColor(0), lineWidth: 2, title: "Strategy" });
                      addLine(chart, daily(), matched.benchmark, { priceFormat: wholeFormat, color: color("muted"), title: "Benchmark" });
                      addLine(chart, daily(), matched.matched, { priceFormat: wholeFormat, color: seriesColor(3), title: "Volatility matched" });
                    }}
                  />
                </div>
              </Show>
            </div>
            <Stats rows={props.report.benchmark} />
          </Chapter>
        </Show>
        <Show when={rolling().length}>
          <Chapter id="rolling" title="Rolling metrics" lede="A 126-session window.">
            <div class="grid-2">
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
          </Chapter>
        </Show>
        <Chapter id="distribution" title="Return distribution">
          <div class="grid-2">
            <div>
              <h3>Daily returns</h3>
              <Distribution bins={extended().distributions.daily} label="Daily return distribution" />
            </div>
            <div>
              <h3>Monthly returns</h3>
              <Distribution bins={extended().distributions.monthly} label="Monthly return histogram" />
            </div>
            <Show when={!props.report.benchmark.length}>
              <div>
                <h3>Cumulative log returns</h3>
                <Chart label="Cumulative log returns" build={logReturns} />
              </div>
            </Show>
          </div>
        </Chapter>
        <Chapter id="statistics" title="Statistics">
          <div class="folds">
            <Panel title="Account" hint={`${props.report.overview.length} figures`} level={3} fold="closed">
              <Stats rows={props.report.overview} />
            </Panel>
            <For each={props.report.sections}>
              {section => (
                <Panel title={section.title} hint={`${section.rows.length} figures`} level={3} fold="closed">
                  <Stats rows={section.rows} />
                </Panel>
              )}
            </For>
          </div>
          <p class="muted">{props.report.footer}</p>
        </Chapter>
      </div>
    </>
  );

  function logReturns(chart: IChartApi) {
    addLine(chart, daily(), extended().logReturns.strategy, { color: seriesColor(0), lineWidth: 2, title: "Strategy" });
    addLine(chart, daily(), extended().logReturns.benchmark, { color: color("muted"), title: "Benchmark" });
  }
}

function Chapter(props: { id: string; title: string; lede?: string; children: JSX.Element }) {
  return (
    <section id={`section-${props.id}`} class="report-section" aria-labelledby={`report-${props.id}-title`}>
      <header class="chapter-head">
        <h2 id={`report-${props.id}-title`} class="title">{props.title}</h2>
        <Show when={props.lede}>
          <p class="lede">{props.lede}</p>
        </Show>
      </header>
      {props.children}
    </section>
  );
}

const row = (rows: Row[], label: string) => rows.find(item => item.label === label);

const lasted = (fall: ReportData["extended"]["worstDrawdowns"][number]) =>
  /^\d/.test(fall.recovered) ? `It lasted ${fall.days} days, from ${fall.start} until a new high on ${fall.recovered}.` : `It began on ${fall.start} and has lasted ${fall.days} days so far.`;

// Section links scroll inside the content pane; the hash stays the route.
const jump = (id: string) => (event: MouseEvent) => {
  event.preventDefault();
  document.getElementById(`section-${id}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
};

function equityArea(chart: IChartApi, series: Series) {
  const equity = chart.addSeries(AreaSeries, {
    lineColor: seriesColor(0),
    topColor: alpha(seriesColor(0), 0.12),
    bottomColor: "transparent",
    lineWidth: 2,
    priceLineVisible: false,
    priceFormat: wholeFormat,
    title: "Equity",
  });
  equity.setData(Array.from(series.times, (time, i) => ({ time: time as Time, value: series.equity[i] })));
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
  if (pane) chart.panes()[pane].setStretchFactor(0.4);
}
