import type { JSX } from "@solidjs/web";
import { For } from "solid-js";

// A small SVG plot: linear scales, a y grid, axis labels, and a render prop
// that draws the data with the scales. Colours come from CSS tokens, so it
// follows the theme without redrawing. `width` is the drawing's width in
// pixels at its usual size, so labels render near their real size.

export type Scale = (value: number) => number;

const MARGIN = { left: 8, right: 64, top: 10, bottom: 22 };

// About five round tick values covering [low, high].
function ticks(low: number, high: number): number[] {
  const span = high - low || 1;
  const step = 10 ** Math.floor(Math.log10(span / 5));
  const nice = [1, 2, 5, 10].map(m => m * step).find(s => span / s <= 6) ?? step * 10;
  const first = Math.ceil(low / nice) * nice;
  return Array.from({ length: Math.floor((high - first) / nice) + 1 }, (_, i) => first + i * nice);
}

// [min, max] of the finite values, padded by a fraction of the span.
export function domain(values: Iterable<number | null>, pad = 0.05): [number, number] {
  let low = Infinity;
  let high = -Infinity;
  for (const value of values) {
    if (value === null || !Number.isFinite(value)) continue;
    low = Math.min(low, value);
    high = Math.max(high, value);
  }
  if (low > high) return [0, 1];
  const margin = (high - low || Math.abs(high) || 1) * pad;
  return [low - margin, high + margin];
}

export function Plot(props: {
  label: string;
  x: [number, number];
  y: [number, number];
  xTicks: { value: number; label: string }[];
  yFormat: (value: number) => string;
  width?: number;
  height?: number;
  children: (x: Scale, y: Scale) => JSX.Element;
}) {
  const width = () => props.width ?? 800;
  const height = () => props.height ?? 260;
  const x: Scale = value => MARGIN.left + ((value - props.x[0]) / (props.x[1] - props.x[0] || 1)) * (width() - MARGIN.left - MARGIN.right);
  const y: Scale = value => height() - MARGIN.bottom - ((value - props.y[0]) / (props.y[1] - props.y[0] || 1)) * (height() - MARGIN.top - MARGIN.bottom);
  return (
    <svg class="plot" viewBox={`0 0 ${width()} ${height()}`} role="img" aria-label={props.label}>
      <For each={ticks(props.y[0], props.y[1])}>
        {tick => (
          <>
            <line class="plot-grid" x1={MARGIN.left} x2={width() - MARGIN.right} y1={y(tick)} y2={y(tick)} />
            <text class="plot-label" x={width() - MARGIN.right + 6} y={y(tick) + 4}>
              {props.yFormat(tick)}
            </text>
          </>
        )}
      </For>
      <For each={props.xTicks}>
        {tick => (
          <text class="plot-label" x={x(tick.value)} y={height() - 6} text-anchor="middle">
            {tick.label}
          </text>
        )}
      </For>
      {props.children(x, y)}
    </svg>
  );
}

// An SVG path through the points, broken where a value is missing.
export function line(x: Scale, y: Scale, values: (number | null)[], at: (i: number) => number = i => i): string {
  let path = "";
  let drawing = false;
  values.forEach((value, i) => {
    if (value === null || !Number.isFinite(value)) {
      drawing = false;
      return;
    }
    path += `${drawing ? "L" : "M"}${x(at(i)).toFixed(1)},${y(value).toFixed(1)}`;
    drawing = true;
  });
  return path;
}

// A filled band between two series.
export function band(x: Scale, y: Scale, lower: (number | null)[], upper: (number | null)[]): string {
  const top = upper.map((value, i) => `${x(i).toFixed(1)},${y(value ?? 0).toFixed(1)}`);
  const bottom = lower.map((value, i) => `${x(i).toFixed(1)},${y(value ?? 0).toFixed(1)}`).reverse();
  return `M${top.join("L")}L${bottom.join("L")}Z`;
}

// About `count` evenly spaced indices into a list of labels, as x ticks.
export function spacedTicks(labels: string[], count = 6) {
  const step = Math.max(1, Math.floor(labels.length / count));
  return labels.flatMap((label, i) => (i % step === 0 ? [{ value: i, label }] : []));
}
