import { createMemo, createSignal, For, Show } from "solid-js";
import type { Backtest } from "./api";
import { backtests, grouped, identity, isActive, settings } from "./backtests";
import { comparable, newBacktest, useCommands } from "./commands";
import { runTimestamp, tone } from "./format";
import { glass } from "./glass";
import { href } from "./route";
import { selected, setSelected } from "./state";

const FIGURES = [["CAGR", "CAGR"], ["Sharpe ratio", "Sharpe"], ["Maximum drawdown", "Max drawdown"]] as const;

// The saved backtests, a block for each strategy: every strategy's, or only [strategy]'s.
export function BacktestList(props: { strategy?: string }) {
  const [query, setQuery] = createSignal("");
  const strategies = createMemo(() => grouped());
  const found = createMemo(() => {
    const words = query().toLowerCase().split(/\s+/).filter(Boolean);
    const text = (b: Backtest) => `${identity(b)} ${settings(b.config).join(" ")} ${b.note} ${b.config.strategy}`.toLowerCase();
    return grouped(backtests().filter(b => (!props.strategy || b.config.strategy === props.strategy) && words.every(word => text(b).includes(word))));
  });
  const { compareSelected, deleteSelected } = useCommands();

  return (
    <div class="page">
      <header class="page-header">
        <h1>Backtests</h1>
        <input class="input" type="search" placeholder="Search backtests" aria-label="Search backtests" value={query()} onInput={event => setQuery(event.currentTarget.value)} />
      </header>
      <Show when={strategies().length > 1}>
        <nav class="strategies" aria-label="Strategies">
          <a class="tab" href={href.backtests()} aria-current={props.strategy ? undefined : "page"}>
            All strategies
          </a>
          <For each={strategies()}>
            {([strategy, items]) => (
              <a class="tab" href={href.backtests(strategy)} aria-current={props.strategy === strategy ? "page" : undefined}>
                {strategy} <small>{items.length}</small>
              </a>
            )}
          </For>
        </nav>
      </Show>
      <For each={found()} fallback={<Nothing />}>
        {([strategy, items]) => <Strategy name={strategy} backtests={items} />}
      </For>
      <Show when={selected().length}>
        <div ref={glass} class="selection" role="toolbar" aria-label="Selected backtests">
          <span>{selected().length} selected</span>
          <button class="button small primary" type="button" disabled={comparable().length < 2} title="Needs two finished backtests" onClick={compareSelected}>
            Compare
          </button>
          <button class="button small quiet danger" type="button" onClick={() => void deleteSelected()}>
            Delete
          </button>
          <button class="button small quiet" type="button" onClick={() => setSelected([])}>
            Clear
          </button>
        </div>
      </Show>
    </div>
  );
}

function Nothing() {
  return (
    <div class="empty">
      <p>{backtests().length ? "No backtest matches that." : "Run a backtest to see it here."}</p>
      <Show when={!backtests().length}>
        <button class="button primary" type="button" onClick={newBacktest}>
          New backtest
        </button>
      </Show>
    </div>
  );
}

// One strategy's backtests, newest first. Its name stays in view, with the columns' names, while they scroll.
function Strategy(props: { name: string; backtests: Backtest[] }) {
  const toggle = (id: string, on: boolean) => setSelected(ids => (on ? [...ids, id] : ids.filter(other => other !== id)));
  return (
    <section class="panel strategy" aria-labelledby={`strategy-${props.name}`}>
      <header class="strategy-head list-row">
        <div>
          <h2 id={`strategy-${props.name}`}>{props.name}</h2>
          <span>{props.backtests.length === 1 ? "1 backtest" : `${props.backtests.length} backtests`}</span>
        </div>
        <div class="list-figures" aria-hidden="true">
          <For each={FIGURES}>{([, label]) => <span>{label}</span>}</For>
        </div>
        <span class="spark-title" aria-hidden="true">Equity</span>
      </header>
      <ul class="list">
        <For each={props.backtests}>
          {backtest => (
            <li class={["list-row", { ticked: selected().includes(backtest.id) }]}>
              <input type="checkbox" aria-label={`Select ${identity(backtest)}`} checked={selected().includes(backtest.id)} onChange={event => toggle(backtest.id, event.currentTarget.checked)} />
              <a class="list-name" href={href.backtest(backtest.id)}>
                <strong>{backtest.label || settings(backtest.config)[0]}</strong>{" "}
                <span>{about(backtest)}</span>
              </a>
              <Figures backtest={backtest} />
              <Show when={backtest.spark} fallback={<span />}>
                {spark => <Sparkline values={spark()} />}
              </Show>
            </li>
          )}
        </For>
      </ul>
    </section>
  );
}

// Under a backtest's name: when it was run, what it ran with that the name does not say, and its note.
const about = (backtest: Backtest) =>
  [
    runTimestamp(backtest.created).replace(" · ", ", "),
    ...settings(backtest.config).slice(backtest.label ? 0 : 1),
    ...(backtest.note ? [backtest.note] : []),
    ...(isActive(backtest.montecarlo) ? ["Monte Carlo running"] : []),
  ].join("  ·  ");

// CAGR, Sharpe and the deepest drawdown once done; otherwise the job's status.
function Figures(props: { backtest: Backtest }) {
  const rows = () => FIGURES.map(([label]) => props.backtest.summary.find(row => row.label === label));
  return (
    <Show
      when={props.backtest.job.status === "done"}
      fallback={<span class={["status", props.backtest.job.status]}>{props.backtest.job.status}</span>}
    >
      <dl class="list-figures">
        <For each={rows()}>
          {(row, i) => (
            <div>
              <dt>{FIGURES[i()][1]}</dt>
              <dd class={["num", tone(row?.sign ?? 0)]}>{row?.value ?? "—"}</dd>
            </div>
          )}
        </For>
      </dl>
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
    const y = (value: number) => 23 - ((value - low) / (high - low || 1)) * 22;
    return values.map((value, i) => `${i ? "L" : "M"}${((i / (values.length - 1)) * 96).toFixed(1)},${y(value).toFixed(1)}`).join("");
  };
  return (
    <svg class="spark" viewBox="0 0 96 24" aria-hidden="true">
      <path d={path()} fill="none" stroke="var(--strong)" stroke-width="1.5" vector-effect="non-scaling-stroke" />
    </svg>
  );
}
