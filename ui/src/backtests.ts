import { createSignal } from "solid-js";
import { api, type Backtest, type Config, type Job } from "./api";
import { href } from "./route";
import { runTimestamp } from "./format";
import { notify } from "./state";

// The saved backtests, polled while any job is queued or running.
const [backtests, setBacktests] = createSignal<Backtest[]>([]);
const [now, setNow] = createSignal(Date.now());

export { backtests, now };

export const isActive = (job: Job | null) => job?.status === "queued" || job?.status === "running";

export const title = (backtest: Backtest) => backtest.label || String(backtest.config.strategy);
export const identity = (backtest: Backtest) => `${title(backtest)} · ${runTimestamp(backtest.created)}`;

// "futures btcusdt", "synthetic extrema", ...
export function scenario(backtest: Backtest) {
  const { kind, symbol, ohlc } = backtest.config;
  return [kind, symbol ?? ohlc].filter(Boolean).join(" ");
}

const MAIN_SETTINGS = ["kind", "symbol", "ohlc", "roll_sessions_before", "strategy", "costs", "from_date", "till_date"];

// What a backtest ran on, then with, its strategy aside: "BTCUSDT futures", "none costs", "lot size 1".
export function settings(config: Config): string[] {
  const { kind, symbol, ohlc, roll_sessions_before: roll } = config;
  const market =
    kind === "futures"
      ? `${String(symbol ?? "nifty").toUpperCase()} futures`
      : `NIFTY ${kind}${ohlc ? ` (${ohlc}${roll ? `, roll ${roll} sessions early` : ""})` : ""}`;
  const parts = [market];
  if (config.costs) parts.push(config.costs === "none" ? "no costs" : `${config.costs} costs`);
  if (config.from_date || config.till_date) parts.push(`${config.from_date ?? "start"} to ${config.till_date ?? "end"}`);
  for (const [key, value] of Object.entries(config)) {
    if (!MAIN_SETTINGS.includes(key)) parts.push(`${key.replaceAll("_", " ")} ${typeof value === "number" ? value.toLocaleString() : value}`);
  }
  return parts;
}

// A config in one sentence: "chandelier on BTCUSDT futures, none costs, lot size 1".
export const describe = (config: Config) => `${config.strategy} on ${settings(config).join(", ")}`;

export const find = (id: string) => backtests().find(backtest => backtest.id === id);

// Backtests grouped by strategy, groups in order of their newest backtest:
// the list's order, which keyboard navigation follows too.
export function grouped(list = backtests()): [string, Backtest[]][] {
  const groups = new Map<string, Backtest[]>();
  for (const backtest of list) {
    const strategy = String(backtest.config.strategy);
    groups.set(strategy, [...(groups.get(strategy) ?? []), backtest]);
  }
  return [...groups];
}

// Toast each job that was active on the last poll and has now finished.
function announce(before: Backtest[], after: Backtest[]) {
  for (const backtest of after) {
    const previous = before.find(other => other.id === backtest.id);
    if (!previous) continue;
    for (const [key, what, tab] of [["job", "Backtest", "report"], ["montecarlo", "Monte Carlo", "montecarlo"]] as const) {
      const job = backtest[key];
      if (!isActive(previous[key]) || !job || isActive(job)) continue;
      const done = job.status === "done";
      notify(
        `${what} ${done ? "finished" : "failed"}: ${title(backtest)}${done ? "" : ` (${job.error})`}`,
        done ? "positive" : "negative",
        href.backtest(backtest.id, tab),
      );
    }
  }
}

export async function reload() {
  const next = await api.backtests();
  announce(backtests(), next);
  setBacktests(next);
}

// A one-second clock for elapsed and relative times; the list is reloaded only while jobs run.
setInterval(() => {
  setNow(Date.now());
  if (backtests().some(b => isActive(b.job) || isActive(b.montecarlo))) void reload();
}, 1000);
void reload();
