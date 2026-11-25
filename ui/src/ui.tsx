import { For, Show } from "solid-js";
import type { JSX } from "@solidjs/web";
import type { Row } from "./api";
import { textTone, tone } from "./format";

// A glass section with a title. `fold` makes it collapsible, starting open or closed.
export function Panel(props: { title: string; hint?: string; id?: string; fold?: "open" | "closed"; children: JSX.Element }) {
  const head = () => (
    <>
      <h2>{props.title}</h2>
      <Show when={props.hint}>
        <span class="hint">{props.hint}</span>
      </Show>
    </>
  );
  return (
    <Show
      when={props.fold}
      fallback={
        <section id={props.id} class="panel">
          <div class="panel-head">{head()}</div>
          <div class="panel-body">{props.children}</div>
        </section>
      }
    >
      <details id={props.id} class="panel" open={props.fold === "open"}>
        <summary class="panel-head">{head()}</summary>
        <div class="panel-body">{props.children}</div>
      </details>
    </Show>
  );
}

export function Cards(props: { rows: Row[] }) {
  return (
    <div class="cards">
      <For each={props.rows}>
        {row => (
          <div class="card">
            <span class="card-label">{row.label}</span>
            <span class={["card-value", tone(row.sign)]}>{row.value}</span>
            <span class="card-note">{row.note}</span>
          </div>
        )}
      </For>
    </div>
  );
}

export function Stats(props: { rows: Row[] }) {
  return (
    <table class="stats">
      <tbody>
        <For each={props.rows}>
          {row => (
            <tr class={{ sub: row.sub }}>
              <th>{row.label}</th>
              <td class={["num", tone(row.sign)]}>{row.value}</td>
              <td class="note">{row.note}</td>
            </tr>
          )}
        </For>
      </tbody>
    </table>
  );
}

// A table of preformatted cells; `align` marks right-aligned (numeric) columns.
export function DataTable(props: { headers: string[]; rows: (string | number)[][]; align?: boolean[] }) {
  return (
    <div class="table-scroll">
      <table>
        <thead>
          <tr>
            <For each={props.headers}>{(header, i) => <th class={{ num: props.align?.[i()] }}>{header}</th>}</For>
          </tr>
        </thead>
        <tbody>
          <For each={props.rows}>
            {row => (
              <tr>
                <For each={row}>{(cell, i) => <td class={[textTone(cell), { num: props.align?.[i()] }]}>{cell}</td>}</For>
              </tr>
            )}
          </For>
        </tbody>
      </table>
    </div>
  );
}
