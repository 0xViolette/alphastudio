import { For, onSettled, Show } from "solid-js";
import { Dynamic } from "@solidjs/web";
import type { JSX } from "@solidjs/web";
import { scrollable } from "../design/components.js";
import type { Row } from "./api";
import { textTone, tone } from "./format";
import { thickGlass } from "./glass";

// A modal dialog. The browser keeps focus inside it and the page behind inert, closes it on Escape and
// hands focus back; a click on the backdrop closes it too. [onClose] runs however it closes.
export function Modal(props: { class: string; label: string; ref?: (dialog: HTMLDialogElement) => void; onClose: () => void; children: JSX.Element }) {
  let dialog!: HTMLDialogElement;
  onSettled(() => dialog.showModal());
  return (
    <dialog
      ref={element => {
        dialog = element;
        thickGlass(element);
        props.ref?.(element);
      }}
      class={props.class}
      aria-label={props.label}
      onClose={() => props.onClose()}
      onClick={event => event.target === dialog && dialog.close()}
    >
      {props.children}
    </dialog>
  );
}

// A panel with a title and semantic heading level. `fold` makes it collapsible, starting open or closed.
export function Panel(props: { title: string; hint?: string; id?: string; level?: 2 | 3 | 4; fold?: "open" | "closed"; action?: JSX.Element; children: JSX.Element }) {
  const head = () => (
    <>
      <Dynamic component={`h${props.level ?? 2}`}>{props.title}</Dynamic>
      <Show when={props.hint}>
        <span class="hint">{props.hint}</span>
      </Show>
      {props.action}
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

// Summary figures; `lead` sets the first four large.
export function Cards(props: { rows: Row[]; lead?: boolean }) {
  return (
    <div class={["cards", { lead: props.lead }]}>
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
export function DataTable(props: { headers: (string | JSX.Element)[]; rows: (string | number)[][]; align?: boolean[] }) {
  return (
    <div ref={scrollable} class="table-scroll">
      <table>
        <thead>
          <tr>
            <For each={props.headers}>{(header, i) => (header === "" ? <td /> : <th class={{ num: props.align?.[i()] }}>{header}</th>)}</For>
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
