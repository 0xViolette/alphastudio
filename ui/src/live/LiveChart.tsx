import {
  CandlestickSeries,
  createChart,
  createSeriesMarkers,
  LineSeries,
  LineStyle,
  LineType,
  type CandlestickData,
  type AutoscaleInfo,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type LogicalRange,
  type Time,
  type WhitespaceData,
} from "lightweight-charts";
import type { JSX } from "@solidjs/web";
import { makePersisted } from "@solid-primitives/storage";
import { createEffect, createMemo, createSignal, For, onSettled, Show, untrack } from "solid-js";
import { candleColors, chartOptions } from "../../design/charts.js";
import { present, priceFormat, toggleFullscreen, wholeFormat } from "../charts";
import { Legend, observationLine, onPriceScale, type Layer } from "../legend";
import { alpha, color, look } from "../theme";
import type { Candle, Facts, LiveFill, Span, Tape } from "./api";
import { Bands, type Shade } from "./bands";
import { chartTime, clock, dayLabel, duration, IST, price } from "./format";
import { Fold, folded } from "./Fold";
import { layout, levels, logicalOf, midnight, nextSlot, slotCandle, slotOf, TIMEFRAMES, type Hours, type Layout, type Timeframe } from "./slots";

const BUYS = ["Enter_long", "Exit_short"];

// The legend's lines: every observation the strategy makes (a price level, or an indicator in the pane
// below when it keeps away from the bar's close) and every order it worked.
function layersOf(facts: Facts): Layer[] {
  const ends = facts.bars.map(bar => bar[0]);
  const closes = facts.bars.map(bar => bar[4]);
  const names = Object.keys(facts.observations);
  const price = names.filter(name => onPriceScale(levels(ends, facts.observations[name], false), closes));
  const indicator = names.filter(name => !price.includes(name));
  return [
    ...price.map((name, i): Layer => ({ name, group: "Price levels", pane: 0, ...observationLine(i) })),
    ...Object.entries(facts.orders).map(([id, order]): Layer => ({
      name: id,
      group: "Working orders",
      pane: 0,
      token: BUYS.includes(order.action) ? "positive" : "negative",
      style: order.action.startsWith("Exit") ? LineStyle.Dotted : LineStyle.Dashed,
    })),
    ...indicator.map((name, i): Layer => ({ name, group: "Indicators", pane: 1, ...observationLine(i) })),
  ];
}

const spansOf = (facts: Facts, layer: Layer): Span[] =>
  (layer.group === "Working orders" ? facts.orders[layer.name]?.spans : facts.observations[layer.name]) ?? [];

// What [spans] hold at [time] itself, not carried on.
const valueAt = (spans: Span[], time: number) => levels([time], spans, false)[0];

const toBar = ([start, open, high, low, close]: Candle): CandlestickData<Time> => ({ time: chartTime(start) as Time, open, high, low, close });
const isoDay = (time: number) => new Date(chartTime(time) * 1000).toISOString().slice(0, 10);

// How far [over] reaches across the left of [under], with a little air; nothing when it stands above or below it.
function overlap(over: HTMLElement, under: HTMLElement) {
  const [a, b] = [over.getBoundingClientRect(), under.getBoundingClientRect()];
  return a.bottom > b.top && a.top < b.bottom ? Math.max(0, a.right - b.left + 16) : 0;
}

const CANDLES = 8; // the height of the candles' pane, to one for each pane below it

const GAP_NAMES = { stopped: "Run stopped", stale: "Data stale", paused: "Trading paused" } as const;
const GAP_TOKENS = { stopped: "muted", stale: "warning", paused: "negative" } as const;

// A price named on the chart's scale: a line across it, or only the name.
export type Guide = { title: string; price: number; token: string; line: boolean };

type Reading = { slot: number; candle: Candle | null; notes: string[]; values: Record<string, number | null> };

// The series' candles over the sessions chosen, every level the strategy held as a step line, its
// position in a pane below, its fills, and the gaps shaded: muted where the run was stopped, amber where its
// data went stale, red where it ticked with trading paused. At its top left stand the series' [price], the candle
// under the pointer, the legend, and [notice]. [subscribe] tells the chart of ticks into today's tape.
export function LiveChart(props: {
  tapes: Tape[]; // oldest first; today's, when shown, is last and grows
  bars: Candle[]; // the strategy's bars in scope, stamped at their end
  facts: Facts;
  fills: LiveFill[];
  hours: Hours;
  live: boolean;
  subscribe: (listener: (moved: Candle[]) => void) => () => void;
  hidden: string[];
  onToggle: (names: string[]) => void;
  price: string;
  priceNote?: string;
  notice: JSX.Element;
  guides: Guide[];
  spread: number; // how many of the latest sessions it opens with
  beside?: HTMLElement; // what stands over its left edge: they are laid out clear of it, and older ones pass beneath
}) {
  let element!: HTMLDivElement;
  let box!: HTMLDivElement;
  let legendBox!: HTMLDivElement;
  let chart: IChartApi | undefined;
  let candles: ISeriesApi<"Candlestick"> | undefined;
  let position: ISeriesApi<"Line"> | undefined;
  let markers: ISeriesMarkersPluginApi<Time> | undefined;
  let bands: Bands[] = [];
  let guides: IPriceLine[] = [];
  let shown: Layout | undefined;
  let kept: LogicalRange | null = null; // the view, across a rebuild
  let rest: LogicalRange | null = null; // the view as last laid out
  let covered = 0; // how much of its left edge stands beneath [beside]
  let pointed: number | undefined; // the bar under the pointer
  const lines = new Map<string, ISeriesApi<"Line">>();
  const drawnLevels = new Map<string, (number | null)[]>(); // each line's value at each bar
  const [timeframe, setTimeframe] = makePersisted(createSignal<Timeframe>(300), {
    name: "live-interval",
    deserialize: value => TIMEFRAMES.find(item => item.seconds === Number(value))?.seconds ?? 300,
  });
  const [hovered, setHovered] = createSignal<Reading>();
  const [latest, setLatest] = createSignal<Reading>();
  const layers = createMemo(() => layersOf(props.facts));
  const shape = createMemo(() => layers().map(layer => `${layer.group}/${layer.name}`).join("\n"));

  const reading = (i: number | undefined): Reading | undefined => {
    if (!shown || i === undefined || i < 0) return undefined;
    const slot = shown.slots[i];
    const end = Math.min(nextSlot(slot, shown.tf, shown.hours), shown.slots[i + 1] ?? Infinity);
    const notes = props.tapes
      .flatMap(tape => tape.gaps)
      .filter(([from, to]) => from < end && to > slot)
      .map(([from, to, kind, reason]) =>
        `${GAP_NAMES[kind]} ${clock(from).slice(0, 5)}–${clock(to).slice(0, 5)} (${duration(to - from)})${reason ? `: ${reason}` : ""}`);
    const started = props.facts.started;
    if (started != null && end <= started) notes.push("Warmup, before the run");
    const values = Object.fromEntries(layers().map(layer => [layer.name, valueAt(spansOf(props.facts, layer), slot)]));
    return { slot, candle: shown.candles[i], notes, values };
  };
  const lastReading = () => {
    const filled = shown ? shown.candles.findLastIndex(candle => candle !== null) : -1;
    return reading(filled);
  };

  const drawBands = () => {
    const drawn = shown;
    if (!drawn) return;
    const at = (time: number) => logicalOf(drawn, time);
    const shades: Shade[] = [];
    const started = props.facts.started;
    if (started != null && drawn.slots[0] < started) shades.push({ from: -0.5, to: at(started), color: alpha(color("muted"), 0.1) });
    for (const tape of props.tapes) {
      for (const [from, to, kind] of tape.gaps) {
        shades.push({ from: at(from), to: at(to), color: alpha(color(GAP_TOKENS[kind]), kind === "paused" ? 0.16 : 0.28) });
      }
    }
    const dividers = drawn.sessions.length > 1 ? drawn.sessions.map(i => ({ at: i - 0.5, label: dayLabel(isoDay(drawn.slots[i])) })) : [];
    bands.forEach(band => band.set(shades, dividers));
  };

  const drawGuides = () => {
    guides.forEach(guide => candles?.removePriceLine(guide));
    guides = props.guides.flatMap(({ title, price, token, line }) =>
      candles
        ? [candles.createPriceLine({ title, price, color: color(token), lineVisible: line, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true })]
        : [],
    );
  };
  // The scale fitted to a series' bars in view, less what passes beneath the sidebar, and to the prices [named].
  const fittedTo = (lowest: (i: number) => number | null | undefined, highest = lowest, named: number[] = []): AutoscaleInfo | null => {
    const scale = chart?.timeScale();
    const [from, to] = [scale?.coordinateToLogical(covered), scale?.getVisibleLogicalRange()?.to];
    if (from == null || to == null) return null;
    let [minValue, maxValue] = [Infinity, -Infinity];
    for (let i = Math.max(0, from); i <= to; i++) {
      minValue = Math.min(minValue, lowest(i) ?? Infinity);
      maxValue = Math.max(maxValue, highest(i) ?? -Infinity);
    }
    return minValue > maxValue ? null : { priceRange: { minValue: Math.min(minValue, ...named), maxValue: Math.max(maxValue, ...named) } };
  };

  // Prices fitted to the bars in view again, as a double click on the price axis does: from below what stands over
  // the chart's top, the legend when it does, to above what stands at its foot.
  const fitPrices = () => {
    if (!chart) return;
    const [frame, legend] = [element.getBoundingClientRect(), legendBox.getBoundingClientRect()];
    const covered = legend.top < frame.bottom ? legend.bottom - frame.top + 20 : 0;
    const height = ((frame.height - chart.timeScale().height()) * CANDLES) / (CANDLES - 1 + chart.panes().length);
    const top = Math.min(0.6, Math.max(0.16, covered / height));
    chart.panes().forEach((pane, i) => pane.priceScale("right").applyOptions({ autoScale: true, ...(i === 0 && { scaleMargins: { top, bottom: 0.12 } }) }));
  };

  // Everything again; for another scope or interval [fit] the view to it.
  const redraw = (fit: boolean) => {
    if (!chart || !candles) return;
    holdView();
    const drawn = layout(props.tapes, props.bars, timeframe(), props.hours);
    shown = drawn;
    pointed = undefined;
    const times = drawn.slots.map(slot => chartTime(slot));
    candles.setData(drawn.candles.map((candle, i) => (candle ? toBar(candle) : ({ time: times[i] as Time } as WhitespaceData<Time>))));
    for (const layer of layers()) {
      const values = levels(drawn.slots, spansOf(props.facts, layer));
      drawnLevels.set(layer.name, values);
      lines.get(layer.name)?.setData(present(times, values));
    }
    position?.setData(present(times, levels(drawn.slots, props.facts.position)));
    markers?.setMarkers(
      props.fills
        .map(fill => ({ fill, slot: slotOf(fill.at, drawn.tf, drawn.hours) }))
        .filter(({ slot }) => drawn.index.has(slot))
        .map(({ fill, slot }) => ({
          time: chartTime(slot) as Time,
          position: fill.side === "buy" ? ("belowBar" as const) : ("aboveBar" as const),
          shape: fill.side === "buy" ? ("arrowUp" as const) : ("arrowDown" as const),
          color: color(fill.side === "buy" ? "positive" : "negative"),
          text: props.tapes.length > 1 ? fill.id : `${fill.id} ${price(fill.price)}`,
        }))
        .sort((a, b) => (a.time as number) - (b.time as number)),
    );
    drawBands();
    setLatest(lastReading());
    if (fit) fitView();
  };

  // Whether the view is still as it was laid out, not zoomed or dragged since.
  const atRest = () => {
    const now = chart?.timeScale().getVisibleLogicalRange();
    return !!now && !!rest && Math.abs(now.from - rest.from) < 1 && Math.abs(now.to - rest.to) < 1;
  };

  // A new bar takes the place laid out for it; a view that was moved goes along with it instead.
  const holdView = () => chart?.timeScale().applyOptions({ shiftVisibleRangeOnNewBar: !atRest() });

  // The sessions shown laid out from side to side, clear of what stands beside them.
  const fitView = () => {
    const drawn = shown;
    if (!chart || !drawn) return;
    fitPrices();
    // a session still forming is laid out whole, its candles filling in from the left as a broker's day chart does
    const today = props.tapes[props.tapes.length - 1];
    const before = drawn.sessions[drawn.sessions.length - 1] ?? 0; // the slots of the sessions before it
    let end = drawn.slots.length;
    if (props.live && drawn.hours) {
      const open = midnight(today.span[0]) + drawn.hours[0];
      let whole = 0;
      for (let slot = slotOf(Math.max(open, today.span[0]), drawn.tf, drawn.hours); slot < open - drawn.hours[0] + drawn.hours[1]; slot = nextSlot(slot, drawn.tf, drawn.hours)) whole++;
      end = Math.max(before + whole, end);
    }
    const width = chart.timeScale().width() || element.clientWidth;
    covered = props.beside ? overlap(props.beside, element) : 0;
    const opens = props.spread === 2 && width < 560 ? 1 : props.spread; // a phone has room for one session
    const first = drawn.sessions.at(-Math.min(opens, drawn.sessions.length)) ?? 0;
    rest = { from: first - 0.5 - ((end - first) * covered) / (width - covered), to: end - 0.5 } as LogicalRange;
    chart.timeScale().setVisibleLogicalRange(rest); // shown from the next frame
  };

  // Ticks moved today's candles, or time went on: update the last slot, and add the slots after it.
  const advance = (moved: Candle[]) => {
    const drawn = shown;
    const today = props.tapes[props.tapes.length - 1];
    if (!props.live || !drawn || !candles || !today) return;
    const { tf, hours } = drawn;
    const touched = [...new Set(moved.map(candle => slotOf(candle[0], tf, hours)))];
    const last = drawn.slots.length ? drawn.slots[drawn.slots.length - 1] : -Infinity;
    if (touched.some(slot => slot < last)) return redraw(false);
    if (touched.includes(last)) {
      const candle = slotCandle(today.candles, last, tf, hours);
      drawn.candles[drawn.candles.length - 1] = candle;
      if (candle) candles.update(toBar(candle));
    }
    const [start, end] = today.span;
    const target = Math.max(last, ...touched, end > start ? slotOf(end - 1, tf, hours) : -Infinity);
    if (target > last) holdView();
    for (let slot = last < start ? slotOf(start, tf, hours) : nextSlot(last, tf, hours); slot <= target; slot = nextSlot(slot, tf, hours)) {
      const time = chartTime(slot) as Time;
      const candle = slotCandle(today.candles, slot, tf, hours);
      if (!drawn.slots.length || midnight(slot) !== midnight(drawn.slots[drawn.slots.length - 1])) drawn.sessions.push(drawn.slots.length);
      drawn.index.set(slot, drawn.slots.length);
      drawn.slots.push(slot);
      drawn.candles.push(candle);
      candles.update(candle ? toBar(candle) : { time });
      for (const layer of layers()) {
        const value = valueAt(spansOf(props.facts, layer), slot);
        drawnLevels.get(layer.name)?.push(value);
        lines.get(layer.name)?.update(value === null ? { time } : { time, value });
      }
      const lots = valueAt(props.facts.position, slot);
      position?.update(lots === null ? { time } : { time, value: lots });
    }
    drawBands();
    setLatest(lastReading());
  };

  createEffect(
    () => [look(), shape()] as const,
    () => {
      const built = createChart(element, chartOptions({ timeScale: { timeVisible: true, secondsVisible: false }, hoveredSeriesOnTop: false }));
      candles = built.addSeries(CandlestickSeries, { ...candleColors(), borderVisible: false, priceFormat, autoscaleInfoProvider: () => fittedTo(i => shown?.candles[i]?.[3], i => shown?.candles[i]?.[2], props.guides.map(guide => guide.price)) });
      built.applyOptions({ handleScroll: { vertTouchDrag: false } }); // a swipe up or down scrolls the page
      markers = createSeriesMarkers(candles, []);
      const all = untrack(layers);
      const hidden = untrack(() => props.hidden);
      for (const layer of all) {
        const line = built.addSeries(
          LineSeries,
          {
            color: color(layer.token),
            lineWidth: 1,
            lineType: LineType.WithSteps,
            priceLineVisible: false,
            lastValueVisible: false,
            crosshairMarkerVisible: false,
            visible: !hidden.includes(layer.name),
            autoscaleInfoProvider: () => {
              const values = drawnLevels.get(layer.name);
              return fittedTo(i => values?.[i]);
            },
            // indicators each get their own scale, so small and large ones both read
            ...(layer.pane === 1 ? { priceScaleId: layer.name } : { priceFormat }),
            ...(layer.style === undefined ? {} : { lineStyle: layer.style }),
          },
          layer.pane,
        );
        lines.set(layer.name, line);
      }
      position = built.addSeries(
        LineSeries,
        {
          color: color("accent"),
          lineWidth: 1,
          lineType: LineType.WithSteps,
          title: "position",
          priceLineVisible: false,
          lastValueVisible: false,
          priceFormat: wholeFormat,
        },
        all.some(layer => layer.pane === 1) ? 2 : 1,
      );
      built.panes().forEach((pane, i) => pane.setStretchFactor(i === 0 ? CANDLES : 1));
      bands = built.panes().map((pane, i) => {
        const band = new Bands({ line: alpha(color("muted"), 0.45), text: color("muted"), font: color("sans"), labelled: i === 0 });
        (i === 0 ? candles! : pane.getSeries()[0]).attachPrimitive(band);
        return band;
      });
      built.subscribeCrosshairMove(param => {
        const at = param.time === undefined ? undefined : shown?.index.get((param.time as number) - IST);
        // the same bar again, as in a drag, reads the same, unless it is the one still forming
        if (at === pointed && at !== (shown?.slots.length ?? 0) - 1) return;
        pointed = at;
        setHovered(reading(at));
      });
      chart = built;
      fitPrices();
      untrack(() => redraw(kept === null));
      untrack(drawGuides);
      if (kept) built.timeScale().setVisibleLogicalRange(kept);
      return () => {
        kept = built.timeScale().getVisibleLogicalRange();
        built.remove();
        chart = candles = position = markers = shown = undefined;
        bands = [];
        guides = [];
        lines.clear();
      };
    },
  );

  // Another scope or interval starts with all of it in view; new facts keep the view.
  let drawn: [Tape[], Timeframe] | undefined;
  createEffect(
    () => [props.tapes, props.bars, props.facts, props.fills, timeframe()] as const,
    ([tapes, , , , frame]) => {
      const fit = drawn === undefined || drawn[0] !== tapes || drawn[1] !== frame;
      drawn = [tapes, frame];
      if (fit) kept = null;
      redraw(fit);
    },
  );
  createEffect(() => props.guides, drawGuides);
  // What stands over the chart folds or opens: the bars take the room it leaves, unless the view was moved.
  createEffect(
    () => [props.beside, folded().legend] as const,
    ([beside]) => {
      const refit = () => {
        covered = beside ? overlap(beside, element) : 0;
        if (atRest() && chart!.priceScale("right").options().autoScale) fitView();
      };
      refit();
      const resized = new ResizeObserver(refit);
      if (beside) resized.observe(beside);
      return () => resized.disconnect();
    },
  );
  createEffect(
    () => props.hidden,
    hidden => lines.forEach((line, name) => line.applyOptions({ visible: !hidden.includes(name) })),
  );
  onSettled(() => props.subscribe(advance));
  // Going fullscreen or back shows the same bars, larger, with their prices fitted again.
  onSettled(() => {
    box.addEventListener("fullscreenchange", fitPrices);
    return () => box.removeEventListener("fullscreenchange", fitPrices);
  });

  const shownReading = () => hovered() ?? latest();
  const label = (slot: number) => `${props.tapes.length > 1 ? `${dayLabel(isoDay(slot))} ` : ""}${clock(slot).slice(0, 5)}`;

  return (
    <div ref={box} class="chart-box">
      <div class="chart-tools">
        <div class="segmented" role="group" aria-label="Candle interval">
          <For each={TIMEFRAMES}>
            {item => (
              <button class="button small" type="button" aria-pressed={timeframe() === item.seconds ? "true" : "false"} onClick={() => setTimeframe(() => item.seconds)}>
                {item.label}
              </button>
            )}
          </For>
        </div>
        <button class="button small" type="button" onClick={() => toggleFullscreen(box.parentElement!)}>
          Fullscreen
        </button>
      </div>
      <div class="chart-head">
        <p class="chart-price">
          <span class="visually-hidden">Series price </span>
          {props.price}
          <Show when={props.priceNote}>
            <small>{props.priceNote}</small>
          </Show>
        </p>
        <div class="readout">
          <Show when={shownReading()}>
            {r => (
              <>
                <span>{label(r().slot)}</span>
                <Show when={r().candle}>
                  {c => (
                    <>
                      <span>O {price(c()[1])}</span>
                      <span>H {price(c()[2])}</span>
                      <span>L {price(c()[3])}</span>
                      <span>C {price(c()[4])}</span>
                    </>
                  )}
                </Show>
                <For each={r().notes}>{note => <span class="warning">{note}</span>}</For>
              </>
            )}
          </Show>
        </div>
        <div ref={legendBox} class="chart-legend">
          <Fold name="legend" label="Observations" class="" line="Observations">
            <Legend layers={layers()} hidden={props.hidden} onToggle={props.onToggle} values={shownReading()?.values ?? {}} />
          </Fold>
        </div>
        {props.notice}
      </div>
      <div ref={element} class="chart" role="img" aria-label="Synthetic future candles with the strategy's levels, orders, position, fills and gaps" />
    </div>
  );
}
