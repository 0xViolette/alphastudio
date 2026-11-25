import { For, Match, onSettled, Show, Switch } from "solid-js";
import { BacktestForm } from "./BacktestForm";
import { BacktestView } from "./BacktestView";
import { Compare } from "./Compare";
import { handleKey } from "./keys";
import { Palette } from "./Palette";
import { route, type Route } from "./route";
import { Sidebar } from "./Sidebar";
import { drawer, paletteOpen, setToasts, toasts } from "./state";
import { Statusline } from "./Statusline";

// The current route if it is the given view, narrowed to that view's shape.
const view = <V extends Route["view"]>(name: V) => {
  const current = route();
  return current.view === name ? (current as Extract<Route, { view: V }>) : undefined;
};

export function App() {
  onSettled(() => {
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  });
  return (
    <div class="shell">
      <Sidebar />
      <main class="content">
        <Switch
          fallback={
            <div class="empty">
              <p>Pick a backtest on the left, or start a new one.</p>
              <p>
                Press <kbd>N</kbd> for a new backtest, <kbd>⌘K</kbd> for everything else.
              </p>
            </div>
          }
        >
          <Match when={view("backtest")}>{r => <BacktestView id={r().id} tab={r().tab} bar={r().bar} />}</Match>
          <Match when={view("compare")}>{r => <Compare ids={r().ids} />}</Match>
        </Switch>
      </main>
      <Statusline />
      {/* keyed: each opening starts a fresh form */}
      <Show when={drawer()} keyed>
        {open => <BacktestForm from={open.from} />}
      </Show>
      <Show when={paletteOpen()}>
        <Palette />
      </Show>
      <div class="toasts" aria-live="polite">
        <For each={toasts()}>
          {toast => (
            <a
              class={["toast", toast.tone]}
              href={toast.href}
              onClick={() => setToasts(list => list.filter(other => other.id !== toast.id))}
            >
              {toast.text}
            </a>
          )}
        </For>
      </div>
    </div>
  );
}
