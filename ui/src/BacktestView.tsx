import { createMemo, createSignal, Errored, For, Loading, Match, Show, Switch, untrack } from "solid-js";
import { api, type Backtest } from "./api";
import { backtests, describe, find, reload, title } from "./backtests";
import { Debug } from "./debug/Debug";
import { JobState } from "./JobState";
import { MonteCarlo } from "./montecarlo/MonteCarlo";
import { Report } from "./report/Report";
import { go, href, TABS, type Tab } from "./route";
import { setDrawer } from "./state";
import { Trades } from "./trades/Trades";

export function BacktestView(props: { id: string; tab: Tab; bar?: number }) {
  const backtest = () => find(props.id);
  // keyed on the id: another backtest gets fresh state (drafts, fetched results)
  return (
    <Show when={props.id} keyed>
      {_id => (
        <Show when={backtest()} fallback={<p class="empty">{backtests().length ? "This backtest was deleted." : "Loading…"}</p>}>
          {backtest => (
            <div class="page">
              <Header backtest={backtest()} />
              <nav class="tabs" role="tablist">
                <For each={TABS}>
                  {(item, i) => (
                    <a class="tab" role="tab" aria-selected={props.tab === item.tab ? "true" : "false"} href={href.backtest(props.id, item.tab)}>
                      {item.label}
                      <kbd>{i() + 1}</kbd>
                    </a>
                  )}
                </For>
              </nav>
              <Body backtest={backtest()} tab={props.tab} bar={props.bar} />
            </div>
          )}
        </Show>
      )}
    </Show>
  );
}

// Placeholder blocks shaped like the report while results load.
export function Skeleton() {
  return (
    <div class="stack" aria-busy="true" aria-label="Loading">
      <div class="skeleton small" />
      <div class="skeleton large" />
      <div class="skeleton medium" />
    </div>
  );
}

function Body(props: { backtest: Backtest; tab: Tab; bar?: number }) {
  // Keyed on the id once done, so polling the list does not refetch the result.
  const doneId = createMemo(() => (props.backtest.job.status === "done" ? props.backtest.id : undefined));
  const result = createMemo(() => (doneId() ? api.result(doneId()!) : undefined));
  return (
    <Show when={props.backtest.job.status === "done"} fallback={<JobState job={props.backtest.job} what="Backtest" />}>
      <Errored
        fallback={error => (
          <p class="error">
            {String(error())}. A backtest saved before the current format needs a re-run.
          </p>
        )}
      >
        <Loading fallback={<Skeleton />}>
          <Show when={result()}>
            {loaded => (
              <Switch>
                <Match when={props.tab === "report"}>
                  <Report report={loaded().report} series={loaded().series} />
                </Match>
                <Match when={props.tab === "trades"}>
                  <Trades id={props.backtest.id} series={loaded().series} />
                </Match>
                <Match when={props.tab === "debug"}>
                  <Debug series={loaded().series} bar={props.bar} />
                </Match>
                <Match when={props.tab === "montecarlo"}>
                  <MonteCarlo backtest={props.backtest} />
                </Match>
              </Switch>
            )}
          </Show>
        </Loading>
      </Errored>
    </Show>
  );
}

function Header(props: { backtest: Backtest }) {
  const [error, setError] = createSignal("");
  const save = async (field: "label" | "note", value: string) => {
    await api.update(props.backtest.id, { [field]: value });
    await reload();
  };
  const remove = async () => {
    if (!confirm(`Delete ${title(props.backtest)}? Its saved results go too.`)) return;
    try {
      await api.remove(props.backtest.id);
      go("#/");
      await reload();
    } catch (failure) {
      setError((failure as Error).message);
    }
  };

  return (
    <header class="header">
      <div class="header-title">
        <InlineEdit class="title-input" label="Name" placeholder={String(props.backtest.config.strategy)} value={props.backtest.label} onCommit={value => save("label", value)} />
        <p class="muted">
          {describe(props.backtest.config)}. Run {props.backtest.created.replace("T", " at ")}.
        </p>
        <InlineEdit class="note-input" label="Note" placeholder="Add a note" value={props.backtest.note} onCommit={value => save("note", value)} />
      </div>
      <div class="row">
        <Show when={error()}>
          <span class="error" role="alert">{error()}</span>
        </Show>
        <Show when={props.backtest.job.status === "done"}>
          <a class="button" href={api.downloadUrl(props.backtest.id, "report.html")} download={`${title(props.backtest)}.html`}>
            Export HTML
          </a>
          <a class="button" href={api.downloadUrl(props.backtest.id, "trades.csv")} download={`${title(props.backtest)} trades.csv`}>
            Export trades CSV
          </a>
        </Show>
        <button class="button" type="button" onClick={() => setDrawer({ from: props.backtest.config })}>
          Re-run
        </button>
        <button class="button danger" type="button" onClick={remove}>
          Delete
        </button>
      </div>
    </header>
  );
}

// Text committed on change. It keeps its own draft, so polling the saved
// value never overwrites what is being typed.
function InlineEdit(props: { class: string; label: string; placeholder: string; value: string; onCommit: (value: string) => void }) {
  const [draft, setDraft] = createSignal(untrack(() => props.value));
  return (
    <input
      class={props.class}
      aria-label={props.label}
      placeholder={props.placeholder}
      value={draft()}
      onInput={event => setDraft(event.currentTarget.value)}
      onChange={() => props.onCommit(draft())}
      onKeyDown={event => event.key === "Enter" && event.currentTarget.blur()}
    />
  );
}
