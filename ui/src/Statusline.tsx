import { Show } from "solid-js";
import { backtests, isActive, now, title } from "./backtests";
import { elapsed } from "./format";
import { glass } from "./glass";
import { cursor } from "./state";

// A capsule over the page's foot while there is something to say: what the pointer is on in Debug, and the jobs running.
export function Statusline() {
  // The job that is running now, then how many more wait behind it.
  const jobs = () => {
    const active = backtests().flatMap(backtest =>
      (["job", "montecarlo"] as const)
        .filter(key => isActive(backtest[key]))
        .map(key => ({ backtest, job: backtest[key]!, what: key === "job" ? "Backtest" : "Monte Carlo" })),
    );
    const running = active.find(item => item.job.status === "running");
    if (!running) return active.length ? `${active.length} queued` : "";
    const queued = active.length - 1;
    return `${running.what} running on ${title(running.backtest)}, ${elapsed(running.job.started!, now())}${queued ? `, ${queued} queued` : ""}`;
  };

  return (
    <Show when={cursor() || jobs()}>
      <footer ref={glass} class="statusline">
        <Show when={cursor()}>
          <span>{cursor()}</span>
        </Show>
        <Show when={jobs()}>
          <span class="status running">{jobs()}</span>
        </Show>
      </footer>
    </Show>
  );
}
