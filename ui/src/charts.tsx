import {
  createChart,
  LineSeries,
  PriceScaleMode,
  type DeepPartial,
  type IChartApi,
  type LineData,
  type LineSeriesOptions,
  type Time,
  type WhitespaceData,
} from "lightweight-charts";
import { createEffect, createSignal, For, Show, untrack } from "solid-js";
import { dateTime } from "./format";
import { chartOptions, seriesColor as kitSeriesColor, seriesToken as kitSeriesToken } from "../../design/charts.js";
import { theme } from "./theme";

type Reading = { title: string; color: string; value: string };

const RANGES = [
  { label: "1M", days: 30 },
  { label: "6M", days: 182 },
  { label: "1Y", days: 365 },
  { label: "All", days: 0 },
];

export function toggleFullscreen(element: HTMLElement) {
  if (document.fullscreenElement) void document.exitFullscreen();
  else void element.requestFullscreen();
}

// A lightweight-charts host. `build` adds the series; the chart is rebuilt on
// a theme change so every colour is read from the current CSS tokens.
// - a readout shows each titled series' value under the crosshair, unless `quiet`;
// - `latest` opens on the latest bars at full width instead of all the data;
// - `tools` adds range presets, a log scale toggle and fullscreen; `log` starts on log scale.
export function Chart(props: {
  build: (chart: IChartApi) => void;
  label: string;
  class?: string;
  latest?: boolean;
  quiet?: boolean;
  tools?: boolean;
  log?: boolean;
}) {
  let element!: HTMLDivElement;
  let box!: HTMLDivElement;
  let chart: IChartApi | undefined;
  const [time, setTime] = createSignal("");
  const [readings, setReadings] = createSignal<Reading[]>([]);
  const [log, setLog] = createSignal(untrack(() => props.log ?? false));

  createEffect(
    () => [theme(), props.build] as const,
    ([, build]) => {
      const built = createChart(element, chartOptions());
      build(built);
      if (log()) built.priceScale("right", 0).applyOptions({ mode: PriceScaleMode.Logarithmic });
      if (!props.latest) built.timeScale().fitContent();
      if (!props.quiet) {
        built.subscribeCrosshairMove(param => {
          const list: Reading[] = [];
          param.seriesData.forEach((data, series) => {
            const options = series.options() as { title?: string; color?: string; lineColor?: string };
            if (options.title && "value" in data) {
              list.push({ title: options.title, color: options.color ?? options.lineColor ?? "", value: series.priceFormatter().format(data.value) });
            }
          });
          setTime(param.time === undefined ? "" : dateTime(param.time as number));
          setReadings(param.time === undefined ? [] : list);
        });
      }
      chart = built;
      return () => {
        built.remove();
        chart = undefined;
      };
    },
  );

  // Show the last `days` of data, or everything.
  const showRange = (days: number) => {
    if (!chart) return;
    if (!days) return chart.timeScale().fitContent();
    const data = chart.panes()[0].getSeries()[0]?.data();
    const last = data?.[data.length - 1]?.time as number | undefined;
    if (last !== undefined) chart.timeScale().setVisibleRange({ from: (last - days * 86400) as Time, to: last as Time });
  };
  const toggleLog = () => {
    setLog(on => !on);
    chart?.priceScale("right", 0).applyOptions({ mode: log() ? PriceScaleMode.Normal : PriceScaleMode.Logarithmic });
  };

  return (
    <div ref={box} class="chart-box">
      <Show when={props.tools}>
        <div class="chart-tools">
          <div class="segmented">
            <For each={RANGES}>
              {range => (
                <button class="button small" type="button" onClick={() => showRange(range.days)}>
                  {range.label}
                </button>
              )}
            </For>
          </div>
          <button class="button small" type="button" aria-pressed={log() ? "true" : "false"} onClick={toggleLog}>
            Log scale
          </button>
          <button class="button small" type="button" onClick={() => toggleFullscreen(box)}>
            Fullscreen
          </button>
        </div>
      </Show>
      <div ref={element} class={["chart", props.class]} role="img" aria-label={props.label}>
        <div class="readout">
          <Show when={time()}>
            <span>{time()}</span>
          </Show>
          <For each={readings()}>
            {reading => (
              <span>
                <i style={{ background: reading.color }} />
                {reading.title} {reading.value}
              </span>
            )}
          </For>
        </div>
      </div>
    </div>
  );
}

// Values per bar; null or NaN is missing.
export type Values = ArrayLike<number | null>;

// Line data with gaps where a value is missing.
export function points(times: ArrayLike<number>, values: Values): (LineData | WhitespaceData)[] {
  return Array.from(times, (time, i) => {
    const value = values[i];
    return value == null || Number.isNaN(value) ? { time: time as Time } : { time: time as Time, value };
  });
}

export function addLine(
  chart: IChartApi,
  times: ArrayLike<number>,
  values: Values,
  options: DeepPartial<LineSeriesOptions>,
  pane = 0,
) {
  const series = chart.addSeries(
    LineSeries,
    { lineWidth: 1, priceLineVisible: false, lastValueVisible: false, ...options },
    pane,
  );
  series.setData(points(times, values));
  return series;
}

export const wholeFormat = { type: "price" as const, precision: 0, minMove: 1 };

export const percentFormat = { type: "custom" as const, formatter: (value: number) => `${value.toFixed(1)}%` };

// Series colour tokens in order, and their resolved colours.
export const seriesToken = kitSeriesToken;
export const seriesColor = kitSeriesColor;
