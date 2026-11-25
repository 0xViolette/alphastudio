import { For, Show } from "solid-js";
import type { Bin } from "../api";
import { percent } from "../format";

// Histogram bars with the fitted normal density as a line.
export function Distribution(props: { bins: Bin[]; label: string }) {
  const span = () => {
    const bins = props.bins;
    const low = bins[0].x;
    const high = bins[bins.length - 1].x;
    const top = Math.max(...bins.flatMap(bin => [bin.count, bin.density]), 1e-9);
    return {
      low,
      high,
      x: (value: number) => 55 + ((value - low) / (high - low || 1)) * 720,
      y: (value: number) => 225 - (value / top) * 205,
      width: Math.max(2, (700 / bins.length) * 0.8),
    };
  };
  const density = () => props.bins.map((bin, i) => `${i ? "L" : "M"}${span().x(bin.x)},${span().y(bin.density)}`).join(" ");
  return (
    <Show when={props.bins.length} fallback={<p class="muted">No data</p>}>
      <svg class="distribution" viewBox="0 0 800 260" role="img" aria-label={props.label}>
        <For each={props.bins}>
          {bin => (
            <rect
              x={span().x(bin.x) - span().width / 2}
              y={span().y(bin.count)}
              width={span().width}
              height={225 - span().y(bin.count)}
              fill="var(--series-1)"
              opacity="0.45"
            />
          )}
        </For>
        <path d={density()} fill="none" stroke="var(--negative)" stroke-width="2" />
        <line x1="45" y1="225" x2="785" y2="225" stroke="currentColor" opacity="0.3" />
        <text x="45" y="248" fill="currentColor" font-size="12">{percent(span().low)}</text>
        <text x="785" y="248" fill="currentColor" font-size="12" text-anchor="end">{percent(span().high)}</text>
      </svg>
    </Show>
  );
}
