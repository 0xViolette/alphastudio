import { Show } from "solid-js";
import { backtests, find, isActive, now, title } from "./backtests";
import { elapsed } from "./format";
import { route, TABS } from "./route";
import { cursor, setPaletteOpen } from "./state";
import { cycleTheme, themeLabel } from "./theme";

// The editor-style bar along the bottom: where you are, what the pointer is
// on, and what is running.
export function Statusline() {
  const mode = () => {
    const current = route();
    if (current.view === "backtest") return TABS.find(item => item.tab === current.tab)!.label;
    return current.view === "compare" ? "Compare" : "Backtests";
  };
  const open = () => {
    const current = route();
    return current.view === "backtest" ? find(current.id) : undefined;
  };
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
    <footer class="statusline">
      <span class="mode">{mode()}</span>
      <Show when={open()}>{backtest => <span>{title(backtest())}</span>}</Show>
      <span class="num">{cursor()}</span>
      <span class="spacer" />
      <Show when={jobs()}>
        <span class="status running">{jobs()}</span>
      </Show>
      <button type="button" onClick={() => setPaletteOpen(true)}>
        <kbd>⌘K</kbd> Commands
      </button>
      <button type="button" title="Next theme (T)" onClick={cycleTheme}>
        {themeLabel()}
      </button>
    </footer>
  );
}
