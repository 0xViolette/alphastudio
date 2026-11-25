import { api } from "./api";
import { backtests, find, grouped, reload, scenario, title } from "./backtests";
import { go, href, route, TABS } from "./route";
import { notify, selected, setDrawer, setSelected } from "./state";
import { setTheme, THEMES, themeLabel } from "./theme";

// Everything the command palette offers; keyboard shortcuts reuse the same actions.
export type Command = { label: string; hint?: string; run: () => void };

export const newBacktest = () => setDrawer({});

// The selected backtests that have results to compare.
export const comparable = () => selected().filter(id => find(id)?.job.status === "done");

export const compareSelected = () => go(href.compare(comparable()));

// Delete the selected backtests after one confirmation; ones that cannot go
// (still running) stay selected and are named in a toast.
export async function deleteSelected() {
  const ids = selected();
  if (!ids.length || !confirm(`Delete ${ids.length} backtest${ids.length > 1 ? "s" : ""}? Their saved results go too.`)) return;
  const results = await Promise.allSettled(ids.map(api.remove));
  const kept = ids.filter((_, i) => results[i].status === "rejected");
  const reasons = results.flatMap((result, i) =>
    result.status === "rejected" ? [`${title(find(ids[i])!)}: ${(result.reason as Error).message}`] : [],
  );
  const current = route();
  if (current.view === "backtest" && ids.includes(current.id) && !kept.includes(current.id)) go("#/");
  setSelected(kept);
  await reload();
  const deleted = ids.length - kept.length;
  if (deleted) notify(`Deleted ${deleted} backtest${deleted > 1 ? "s" : ""}`, "positive");
  if (reasons.length) notify(`Could not delete ${reasons.join("; ")}`, "negative");
}

// Move the selection `step` places through the backtest list.
export function moveSelection(step: 1 | -1) {
  const list = grouped().flatMap(([, items]) => items);
  if (!list.length) return;
  const current = route();
  const at = current.view === "backtest" ? list.findIndex(b => b.id === current.id) : -1;
  const next = list[Math.min(list.length - 1, Math.max(0, at + step))];
  go(href.backtest(next.id, current.view === "backtest" ? current.tab : "report"));
}

export function openTab(index: number) {
  const current = route();
  if (current.view === "backtest" && TABS[index]) go(href.backtest(current.id, TABS[index].tab));
}

export function commands(): Command[] {
  const current = route();
  return [
    { label: "New backtest", hint: "N", run: newBacktest },
    ...(current.view === "backtest"
      ? TABS.map((item, i) => ({ label: `Go to ${item.label}`, hint: String(i + 1), run: () => openTab(i) }))
      : []),
    ...(comparable().length > 1 ? [{ label: `Compare ${comparable().length} selected backtests`, run: compareSelected }] : []),
    ...(selected().length ? [{ label: `Delete ${selected().length} selected backtests`, run: () => void deleteSelected() }] : []),
    ...THEMES.map(t => ({ label: `Theme: ${t.label}`, hint: t.label === themeLabel() ? "current" : undefined, run: () => setTheme(t.id) })),
    ...backtests().map(backtest => ({
      label: `${title(backtest)}, ${scenario(backtest)}`,
      hint: backtest.created.slice(0, 10),
      run: () => go(href.backtest(backtest.id)),
    })),
  ];
}
