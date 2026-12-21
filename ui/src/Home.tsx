import { createMemo, Errored, For, Loading, Show } from "solid-js";
import { backtests, now, settings } from "./backtests";
import { liveApi, type LiveRun } from "./live/api";
import { marketLine, rupees, toneOf } from "./live/format";
import { lotsHeld, pnl, positionLabel } from "./live/pnl";
import { liveRuns } from "./live/runs";
import { href } from "./route";
import { setPaletteOpen } from "./state";

// The first page: one field that opens anything, and the places gone to most.
export function Home() {
  const recent = () => backtests().filter(backtest => backtest.job.status === "done").slice(0, 3);
  return (
    <div class="page home">
      <h1 class="display">Sisyphus Research</h1>
      <button class="open-field" type="button" onClick={() => setPaletteOpen(true)}>
        Open a run, a backtest or a command <kbd aria-hidden="true">⌘K</kbd>
      </button>
      <div class="picks">
        <Show when={liveRuns()[0]}>{run => <LivePick run={run()} />}</Show>
        <For each={recent()}>
          {backtest => {
            const figure = (label: string) => backtest.summary.find(row => row.label === label)?.value;
            return (
              <a class="panel pick" href={href.backtest(backtest.id)}>
                <span>{String(backtest.config.strategy)}</span>
                <strong>{backtest.label || settings(backtest.config)[0]}</strong>
                <span>{`Sharpe ${figure("Sharpe ratio")}, max drawdown ${figure("Maximum drawdown")?.replace("-", "")}`}</span>
              </a>
            );
          }}
        </For>
      </div>
      <p class="lede">{marketLine(now())}</p>
    </div>
  );
}

// The newest live run: what it holds and what that is worth. A running one is read again every minute.
function LivePick(props: { run: LiveRun }) {
  const minute = createMemo(() => (props.run.active ? Math.floor(now() / 60_000) : 0));
  const summary = createMemo(() => (minute(), liveApi.summary(props.run.strategy, props.run.name)));
  return (
    <a class="panel pick" href={href.live(props.run.strategy, props.run.name)}>
      <span class={["status", { done: props.run.active }]}>{props.run.active ? "Live, running" : "Live, stopped"}</span>
      <strong>{props.run.strategy}</strong>
      <Errored fallback={<span>Its figures did not load.</span>}>
        <Loading fallback={<span>Reading its figures…</span>}>
          <span>
            {positionLabel(lotsHeld(summary().fills))}, net P&L <b class={toneOf(pnl(summary()).net)}>{rupees(pnl(summary()).net)}</b>
          </span>
        </Loading>
      </Errored>
    </a>
  );
}
