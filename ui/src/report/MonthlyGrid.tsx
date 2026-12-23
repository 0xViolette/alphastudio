import { For } from "solid-js";
import type { Monthly } from "../api";
import { scrollable } from "../../design/components.js";
import { percent, tone } from "../format";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// Years by months, shaded by size. `points` shows raw values instead of percentages.
export function MonthlyGrid(props: { data: Monthly; points?: boolean }) {
  const values = () => new Map(props.data.values.map(item => [`${item.year}-${item.month}`, item.value]));
  const largest = () => Math.max(...props.data.values.map(item => Math.abs(item.value)), 1e-9);
  const text = (value: number) => (props.points ? value.toFixed(2) : percent(value));
  const cell = (value: number | undefined) => {
    if (value === undefined || value === 0) return { class: "num", style: {} };
    return {
      class: ["num", value > 0 ? "heat-positive" : "heat-negative"],
      style: { "--heat": `${8 + 38 * Math.min(Math.abs(value) / largest(), 1)}%` },
    };
  };
  return (
    <div ref={scrollable} class="table-scroll">
      <table class="monthly">
        <thead>
          <tr>
            <th>Year</th>
            <For each={MONTHS}>{month => <th class="num">{month}</th>}</For>
            <th class="num">Total</th>
          </tr>
        </thead>
        <tbody>
          <For each={props.data.annual}>
            {year => (
              <tr>
                <th class="num">{year.year}</th>
                <For each={MONTHS}>
                  {(_, month) => {
                    const value = () => values().get(`${year.year}-${month() + 1}`);
                    return (
                      <td class={cell(value()).class} style={cell(value()).style}>
                        {value() === undefined ? "·" : text(value()!)}
                      </td>
                    );
                  }}
                </For>
                <td class={["num", tone(Math.sign(year.value))]}>
                  {text(year.value)}
                </td>
              </tr>
            )}
          </For>
        </tbody>
      </table>
    </div>
  );
}
