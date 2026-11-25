import { createMemo, createSignal, For, Show } from "solid-js";
import type { Backtest } from "./api";
import { backtests, grouped, isActive, now, scenario, title } from "./backtests";
import { comparable, compareSelected, deleteSelected, newBacktest } from "./commands";
import { ago, tone } from "./format";
import { href, route } from "./route";
import { selected, setSelected } from "./state";

export function Sidebar() {
  const [query, setQuery] = createSignal("");
  const groups = createMemo(() => {
    const words = query().toLowerCase().split(/\s+/).filter(Boolean);
    const text = (b: Backtest) => `${title(b)} ${scenario(b)} ${b.note} ${b.config.strategy}`.toLowerCase();
    return grouped(backtests().filter(b => words.every(word => text(b).includes(word))));
  });
  const toggle = (id: string, on: boolean) =>
    setSelected(ids => (on ? [...ids, id] : ids.filter(other => other !== id)));
  const isOpen = (id: string) => {
    const current = route();
    return current.view === "backtest" && current.id === id;
  };

  return (
    <aside class="sidebar">
      <div class="sidebar-head">
        <button class="button primary" type="button" onClick={newBacktest}>
          New backtest
        </button>
        <input class="input wide" type="search" placeholder="Search backtests" aria-label="Search backtests" value={query()} onInput={event => setQuery(event.currentTarget.value)} />
        <Show when={selected().length}>
          <div class="selection" role="toolbar" aria-label="Selected backtests">
            <span>{selected().length} selected</span>
            <button class="button small" type="button" disabled={comparable().length < 2} title="Needs two finished backtests" onClick={compareSelected}>
              Compare
            </button>
            <button class="button small danger" type="button" onClick={() => void deleteSelected()}>
              Delete
            </button>
            <button class="button small" type="button" onClick={() => setSelected([])}>
              Clear
            </button>
          </div>
        </Show>
      </div>
      <ul class="backtest-list" aria-label="Saved backtests">
        <For each={groups()} fallback={<li class="group-title">{backtests().length ? "Nothing matches." : "No backtests yet."}</li>}>
          {([strategy, items]) => (
            <li>
              <div class="group-title">{strategy}</div>
              <ul class="backtest-list">
                <For each={items}>
                  {backtest => (
                    <li class={["backtest-item", { selected: isOpen(backtest.id) }]}>
                      <input
                        type="checkbox"
                        aria-label={`Select ${title(backtest)}`}
                        checked={selected().includes(backtest.id)}
                        onChange={event => toggle(backtest.id, event.currentTarget.checked)}
                      />
                      <a href={href.backtest(backtest.id)}>
                        <span class="backtest-title">{backtest.label || scenario(backtest)}</span>
                        <span class="backtest-meta">
                          <Status backtest={backtest} />
                          <span>{ago(backtest.created, now())}</span>
                        </span>
                      </a>
                      <Show when={backtest.spark}>{spark => <Sparkline values={spark()} />}</Show>
                    </li>
                  )}
                </For>
              </ul>
            </li>
          )}
        </For>
      </ul>
    </aside>
  );
}

// The headline CAGR once done; otherwise the job's status.
function Status(props: { backtest: Backtest }) {
  const cagr = () => props.backtest.summary.find(row => row.label === "CAGR");
  return (
    <Show
      when={props.backtest.job.status === "done" && cagr()}
      fallback={<span class={["status", props.backtest.job.status]}>{props.backtest.job.status}</span>}
    >
      {row => (
        <span class={["num", tone(row().sign)]}>
          {row().value}
          {isActive(props.backtest.montecarlo) ? " · MC" : ""}
        </span>
      )}
    </Show>
  );
}

function Sparkline(props: { values: number[] }) {
  const path = () => {
    const values = props.values;
    let low = Infinity;
    let high = -Infinity;
    for (const value of values) {
      low = Math.min(low, value);
      high = Math.max(high, value);
    }
    const y = (value: number) => 19 - ((value - low) / (high - low || 1)) * 18;
    return values.map((value, i) => `${i ? "L" : "M"}${((i / (values.length - 1)) * 56).toFixed(1)},${y(value).toFixed(1)}`).join("");
  };
  const rising = () => props.values[props.values.length - 1] >= props.values[0];
  return (
    <svg class="spark" viewBox="0 0 56 20" aria-hidden="true">
      <path d={path()} fill="none" stroke={rising() ? "var(--positive)" : "var(--negative)"} stroke-width="1.25" />
    </svg>
  );
}
