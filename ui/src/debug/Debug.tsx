import {
  CandlestickSeries,
  createSeriesMarkers,
  LineStyle,
  LineType,
  type IChartApi,
  type ISeriesApi,
  type SeriesType,
  type Time,
} from "lightweight-charts";
import { createEffect, createMemo, createSignal, For, onSettled, Show, untrack } from "solid-js";
import type { Series, WorkingOrder } from "../api";
import { addLine, Chart, seriesToken, toggleFullscreen, type Values } from "../charts";
import { dateTime, number } from "../format";
import { drawer, paletteOpen, setCursor } from "../state";
import { color } from "../theme";
import { Inspector } from "./Inspector";

const BUYS = ["enter_long", "exit_short"];

// An observation is a price level when it mostly stays within 50% of the bar's close.
function onPriceScale(series: Series, values: Float64Array) {
  let present = 0;
  let near = 0;
  values.forEach((value, i) => {
    if (Number.isNaN(value)) return;
    const close = series.close[i];
    present += 1;
    if (Math.abs(value - close) <= 0.5 * Math.abs(close)) near += 1;
  });
  return present > 0 && near >= 0.9 * present;
}

// A working order's level on every bar, null where it was not working.
function orderLevels(series: Series, order: WorkingOrder) {
  const levels: (number | null)[] = new Array(series.times.length).fill(null);
  order.bars.forEach((bar, i) => (levels[bar] = order.prices[i]));
  return levels;
}

// One line on the chart: its legend group, pane, colour token and values.
type Group = "Price levels" | "Working orders" | "Indicators";
type Layer = { name: string; group: Group; pane: 0 | 1; token: string; values: Values; style?: LineStyle };
const GROUPS: Group[] = ["Price levels", "Working orders", "Indicators"];

function layers(series: Series): Layer[] {
  const names = Object.keys(series.observations);
  const price = names.filter(name => onPriceScale(series, series.observations[name]));
  const indicator = names.filter(name => !price.includes(name));
  const orders = Object.entries(series.orders).filter(([, order]) => order.kind !== "market");
  return [
    ...price.map((name, i): Layer => ({ name, group: "Price levels", pane: 0, token: seriesToken(i), values: series.observations[name] })),
    ...orders.map(([id, order]): Layer => ({
      name: id,
      group: "Working orders",
      pane: 0,
      token: BUYS.includes(order.action) ? "positive" : "negative",
      values: orderLevels(series, order),
      style: order.action.startsWith("exit") ? LineStyle.Dotted : LineStyle.Dashed,
    })),
    ...indicator.map((name, i): Layer => ({ name, group: "Indicators", pane: 1, token: seriesToken(i + price.length), values: series.observations[name] })),
  ];
}

export function Debug(props: { series: Series; bar?: number }) {
  let root!: HTMLDivElement;
  let chart: IChartApi | undefined;
  const all = createMemo(() => layers(props.series));
  const [hidden, setHidden] = createSignal<string[]>([]);
  const [hovered, setHovered] = createSignal<number>();
  // A bar from the URL (a trade picked in Trades) starts pinned.
  const [pinned, setPinned] = createSignal(untrack(() => props.bar));
  const fillBars = createMemo(() => [...new Set(props.series.fills.map(fill => fill.bar))]);
  const lines = new Map<string, ISeriesApi<SeriesType>>();
  const last = () => props.series.times.length - 1;

  createEffect(
    () => hidden(),
    hidden => lines.forEach((line, name) => line.applyOptions({ visible: !hidden.includes(name) })),
  );
  // The bar under inspection, summarised in the statusline.
  createEffect(
    () => pinned() ?? hovered(),
    bar => {
      if (bar === undefined) {
        setCursor("");
        return;
      }
      const { times, open, high, low, close, position } = props.series;
      setCursor(`${dateTime(times[bar])}  O ${number(open[bar])}  H ${number(high[bar])}  L ${number(low[bar])}  C ${number(close[bar])}  pos ${number(position[bar], 0)}`);
    },
  );

  // Centre a bar if it is off screen.
  const reveal = (bar: number) => {
    const range = chart?.timeScale().getVisibleLogicalRange();
    if (!chart || (range && bar > range.from && bar < range.to)) return;
    const half = range ? (range.to - range.from) / 2 : 60;
    chart.timeScale().setVisibleLogicalRange({ from: bar - half, to: bar + half });
  };
  const focus = (bar: number) => {
    setPinned(Math.min(last(), Math.max(0, bar)));
    reveal(pinned()!);
  };
  const step = (direction: 1 | -1) => focus((pinned() ?? hovered() ?? last()) + direction);
  // The next or previous bar with a fill.
  const jump = (direction: 1 | -1) => {
    const from = pinned() ?? hovered() ?? (direction > 0 ? -1 : last() + 1);
    const bar = direction > 0 ? fillBars().find(b => b > from) : fillBars().findLast(b => b < from);
    if (bar !== undefined) focus(bar);
  };

  onSettled(() => {
    const keys: Record<string, () => void> = {
      ArrowLeft: () => step(-1),
      ArrowRight: () => step(1),
      "[": () => jump(-1),
      "]": () => jump(1),
      f: () => toggleFullscreen(root),
      Escape: () => setPinned(undefined),
    };
    const onKey = (event: KeyboardEvent) => {
      const typing = event.target instanceof HTMLElement && ["INPUT", "SELECT", "TEXTAREA"].includes(event.target.tagName);
      const run = keys[event.key];
      if (!run || typing || paletteOpen() || drawer() || event.metaKey || event.ctrlKey) return;
      event.preventDefault();
      run();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      setCursor("");
    };
  });

  const build = (built: IChartApi) => {
    const series = props.series;
    chart = built;
    lines.clear();
    const candles = built.addSeries(CandlestickSeries, {
      upColor: color("positive"),
      downColor: color("negative"),
      wickUpColor: color("positive"),
      wickDownColor: color("negative"),
      borderVisible: false,
      priceLineVisible: false,
    });
    candles.setData(
      Array.from(series.times, (time, i) => ({ time: time as Time, open: series.open[i], high: series.high[i], low: series.low[i], close: series.close[i] })),
    );
    createSeriesMarkers(candles, series.fills.map(fill => ({
      time: series.times[fill.bar] as Time,
      position: fill.side > 0 ? "belowBar" : "aboveBar",
      shape: fill.side > 0 ? "arrowUp" : "arrowDown",
      color: color(fill.side > 0 ? "positive" : "negative"),
    })));
    for (const layer of all()) {
      const options = {
        color: color(layer.token),
        title: layer.name,
        // indicators each get their own scale, so small and large ones both read
        ...(layer.pane === 1 ? { priceScaleId: layer.name } : {}),
        ...(layer.style === undefined ? {} : { lineStyle: layer.style, lineType: LineType.WithSteps }),
      };
      lines.set(layer.name, addLine(built, series.times, layer.values, options, layer.pane));
    }
    const hasIndicators = all().some(layer => layer.pane === 1);
    addLine(built, series.times, series.position, { color: color("accent"), lineType: LineType.WithSteps, title: "position" }, hasIndicators ? 2 : 1);
    built.panes().forEach((pane, i) => pane.setStretchFactor(i === 0 ? 4 : 1));
    hidden().forEach(name => lines.get(name)?.applyOptions({ visible: false }));
    const bar = pinned();
    if (bar !== undefined) built.timeScale().setVisibleLogicalRange({ from: bar - 60, to: bar + 60 });

    const indexOf = new Map(Array.from(series.times, (time, i) => [time, i]));
    built.subscribeCrosshairMove(param => setHovered(param.time === undefined ? undefined : indexOf.get(param.time as number)));
    built.subscribeClick(param => setPinned(param.time === undefined ? undefined : indexOf.get(param.time as number)));
  };

  const toggle = (names: string[]) =>
    setHidden(current => {
      const showing = names.some(name => !current.includes(name));
      return showing ? [...new Set([...current, ...names])] : current.filter(name => !names.includes(name));
    });

  return (
    <div ref={root} class="debug">
      <div class="panel">
        <div class="panel-head">
          <div class="legend" aria-label="Series">
            <For each={GROUPS}>
              {group => (
                <Show when={all().filter(layer => layer.group === group)}>
                  {members => (
                    <Show when={members().length}>
                      <div class="legend-group">
                        <button type="button" title={`Show or hide all ${group.toLowerCase()}`} onClick={() => toggle(members().map(layer => layer.name))}>
                          <h3>{group}</h3>
                        </button>
                        <For each={members()}>
                          {layer => (
                            <button
                              class="legend-item"
                              type="button"
                              aria-pressed={hidden().includes(layer.name) ? "false" : "true"}
                              onClick={() => toggle([layer.name])}
                            >
                              <i style={{ background: `var(--${layer.token})` }} />
                              {layer.name}
                            </button>
                          )}
                        </For>
                      </div>
                    </Show>
                  )}
                </Show>
              )}
            </For>
          </div>
          <div class="row">
            <button class="button small" type="button" title="Previous fill ( [ )" onClick={() => jump(-1)}>
              ← Fill
            </button>
            <button class="button small" type="button" title="Next fill ( ] )" onClick={() => jump(1)}>
              Fill →
            </button>
            <button class="button small" type="button" title="Fullscreen ( f )" onClick={() => toggleFullscreen(root)}>
              Fullscreen
            </button>
          </div>
        </div>
        <div class="panel-body">
          <Chart class="tall" latest quiet label="Price, fills, observations, working orders and position" build={build} />
          <p class="muted">
            <kbd>←</kbd> <kbd>→</kbd> step bars, <kbd>[</kbd> <kbd>]</kbd> jump between fills, <kbd>F</kbd> fullscreen, click to pin a bar.
          </p>
        </div>
      </div>
      <Inspector series={props.series} bar={pinned() ?? hovered()} pinned={pinned() !== undefined} onUnpin={() => setPinned(undefined)} />
    </div>
  );
}
