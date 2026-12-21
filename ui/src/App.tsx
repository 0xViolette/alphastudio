import { createRouter, defineRoute } from "@solidjs/router";
import type { JSX } from "@solidjs/web";
import { For, Show } from "solid-js";
import { BacktestForm } from "./BacktestForm";
import { BacktestList } from "./BacktestList";
import { BacktestView } from "./BacktestView";
import { Compare } from "./Compare";
import { Home } from "./Home";
import { LiveRuns } from "./live/LiveRuns";
import { useShortcuts } from "./keys";
import { Palette } from "./Palette";
import { PATHS, tabOf } from "./route";
import { drawer, paletteOpen, setToasts, toasts } from "./state";
import { Statusline } from "./Statusline";
import { Topbar } from "./Topbar";

// A search parameter's value (the first, if the link repeats it).
const one = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value);
const numberOf = (value: string | undefined) => (value === undefined ? undefined : Number(value));

const Router = createRouter({
  routes: [
    defineRoute({ path: PATHS.backtests, component: props => <BacktestList strategy={one(props.location.query.strategy)} /> }),
    defineRoute({
      path: PATHS.backtest,
      component: props => <BacktestView id={props.params.id} tab={tabOf(props.params.tab)} bar={numberOf(one(props.location.query.bar))} />,
    }),
    defineRoute({ path: PATHS.compare, component: props => <Compare ids={props.params.ids.split(",")} /> }),
    defineRoute({
      path: PATHS.live,
      component: props => <LiveRuns strategy={props.params.strategy} name={props.params.name} day={one(props.location.query.day)} />,
    }),
    { path: "*", component: Home },
  ],
});

export const App = () => <Router>{props => <Shell>{props.children}</Shell>}</Router>;

function Shell(props: { children?: JSX.Element }) {
  let main!: HTMLElement;
  useShortcuts();
  return (
    <div class="shell">
      <button class="button skip" type="button" onClick={() => main.focus()}>
        Skip to content
      </button>
      <div class="content">
        <Topbar />
        <main ref={main} tabindex="-1">
          {props.children}
        </main>
      </div>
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
