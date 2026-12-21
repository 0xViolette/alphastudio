import { LineStyle } from "lightweight-charts";
import { For, Show } from "solid-js";
import { seriesToken } from "./charts";
import { number } from "./format";

// A strategy's chart draws every observation it makes, its working orders and its indicators, each a
// line the legend shows or hides; the backtest's Debug view and the live monitor share these rules.

export type Group = "Price levels" | "Working orders" | "Indicators";
export const GROUPS: Group[] = ["Price levels", "Working orders", "Indicators"];

// One line on the chart: its legend group, pane (price or indicators) and colour token, and its dashes
// when it isn't solid.
export type Layer = { name: string; group: Group; pane: 0 | 1; token: string; style?: LineStyle };

// The look of a pane's [i]th observation: the six series colours, then the same six dashed.
export const observationLine = (i: number): Pick<Layer, "token" | "style"> => ({ token: seriesToken(i), ...(i < 6 ? {} : { style: LineStyle.LargeDashed }) });

// An observation is a price level when it mostly stays within 50% of the bar's close.
export function onPriceScale(values: ArrayLike<number | null>, closes: ArrayLike<number>) {
  let present = 0;
  let near = 0;
  for (let i = 0; i < values.length; i++) {
    const value = values[i];
    if (value == null || Number.isNaN(value)) continue;
    present += 1;
    if (Math.abs(value - closes[i]) <= 0.5 * Math.abs(closes[i])) near += 1;
  }
  return present > 0 && near >= 0.9 * present;
}

// [hidden] after toggling [names]: all of them shown when any was showing hides them, otherwise shows them.
export function toggled(hidden: string[], names: string[]) {
  const showing = names.some(name => !hidden.includes(name));
  return showing ? [...new Set([...hidden, ...names])] : hidden.filter(name => !names.includes(name));
}

function swatch({ token, style }: Layer) {
  const line = `var(--${token})`;
  return { background: style === undefined ? line : `repeating-linear-gradient(90deg, ${line} 0 3px, transparent 3px 5px)` };
}

// The chart's lines, each a button that shows or hides it, with its value at the pointer when [values] gives them.
export function Legend(props: { layers: Layer[]; hidden: string[]; onToggle: (names: string[]) => void; values?: Record<string, number | null> }) {
  return (
    <div class={["legend", { valued: props.values !== undefined }]} aria-label="Series">
      <For each={GROUPS}>
        {group => (
          <Show when={props.layers.filter(layer => layer.group === group)}>
            {members => (
              <Show when={members().length}>
                <div class="legend-group" role="group" aria-label={group}>
                  <button class="legend-title" type="button" title={`Show or hide all ${group.toLowerCase()}`} onClick={() => props.onToggle(members().map(layer => layer.name))}>
                    {group}
                  </button>
                  <div class="legend-items">
                    <For each={members()}>
                      {layer => (
                        <button
                          class="legend-item"
                          type="button"
                          aria-pressed={props.hidden.includes(layer.name) ? "false" : "true"}
                          onClick={() => props.onToggle([layer.name])}
                        >
                          <i style={swatch(layer)} />
                          {layer.name}
                          <Show when={props.values?.[layer.name] != null}>
                          <span class="legend-value">{number(props.values![layer.name])}</span>
                        </Show>
                        </button>
                      )}
                    </For>
                  </div>
                </div>
              </Show>
            )}
          </Show>
        )}
      </For>
    </div>
  );
}
