import { useMatch, useNavigate } from "@solidjs/router";
import { api } from "./api";
import { backtests, find, grouped, identity, reload, scenario, title } from "./backtests";
import { allFolded, toggleFolds } from "./live/Fold";
import { liveIdentity } from "./live/format";
import { liveRuns } from "./live/runs";
import { href, PATHS, TABS, tabOf } from "./route";
import { notify, selected, setDrawer, setSelected } from "./state";
import { chooseTheme, type Choice, palette, PALETTES, setPalette, themeChoice } from "./theme";

// Everything the command palette offers; keyboard shortcuts and the list of backtests reuse the same actions.
export type Command = { label: string; hint?: string; run: () => void };

export const newBacktest = () => setDrawer({});

// The selected backtests that have results to compare.
export const comparable = () => selected().filter(id => find(id)?.job.status === "done");

const THEME_CHOICES: [Choice, string][] = [["dark", "Dark theme"], ["light", "Light theme"], ["system", "Theme from the system setting"]];

// The actions that move between pages, for a component under the router.
export function useCommands() {
  const navigate = useNavigate();
  const open = useMatch(() => PATHS.backtest);
  const onLive = useMatch(() => PATHS.live);
  const openTab = (index: number) => {
    const match = open();
    if (match && TABS[index]) navigate(href.backtest(match.params.id, TABS[index].tab));
  };

  const compareSelected = () => navigate(href.compare(comparable()));

  // Delete the selected backtests after one confirmation; ones that cannot go
  // (still running) stay selected and are named in a toast.
  async function deleteSelected() {
    const ids = selected();
    if (!ids.length || !confirm(`Delete ${ids.length} backtest${ids.length > 1 ? "s" : ""}? Their saved results go too.`)) return;
    const results = await Promise.allSettled(ids.map(api.remove));
    const kept = ids.filter((_, i) => results[i].status === "rejected");
    const reasons = results.flatMap((result, i) =>
      result.status === "rejected" ? [`${title(find(ids[i])!)}: ${(result.reason as Error).message}`] : [],
    );
    const shown = open()?.params.id;
    if (shown && ids.includes(shown) && !kept.includes(shown)) navigate(href.backtests());
    setSelected(kept);
    await reload();
    const deleted = ids.length - kept.length;
    if (deleted) notify(`Deleted ${deleted} backtest${deleted > 1 ? "s" : ""}`, "positive");
    if (reasons.length) notify(`Could not delete ${reasons.join("; ")}`, "negative");
  }

  // Move `step` places through the backtest list, keeping the tab.
  function moveSelection(step: 1 | -1) {
    const list = grouped().flatMap(([, items]) => items);
    if (!list.length) return;
    const match = open();
    const at = match ? list.findIndex(b => b.id === match.params.id) : -1;
    const next = list[Math.min(list.length - 1, Math.max(0, at + step))];
    navigate(href.backtest(next.id, tabOf(match?.params.tab)));
  }

  const commands = (): Command[] => [
    { label: "New backtest", hint: "N", run: newBacktest },
    { label: "Live runs", run: () => navigate(href.liveRuns) },
    { label: "Backtests", run: () => navigate(href.backtests()) },
    ...(open() ? TABS.map((item, i) => ({ label: `Go to ${item.label}`, hint: String(i + 1), run: () => openTab(i) })) : []),
    ...(onLive() ? [{ label: `${allFolded() ? "Open" : "Fold"} the panels over the chart`, hint: "H", run: toggleFolds }] : []),
    ...(comparable().length > 1 ? [{ label: `Compare ${comparable().length} selected backtests`, run: compareSelected }] : []),
    ...(selected().length ? [{ label: `Delete ${selected().length} selected backtests`, run: () => void deleteSelected() }] : []),
    ...liveRuns().map(run => ({
      label: liveIdentity(run.strategy, run.name),
      hint: run.active ? "live, running" : "live, stopped",
      run: () => navigate(href.live(run.strategy, run.name)),
    })),
    ...backtests().map(backtest => ({
      label: identity(backtest),
      hint: scenario(backtest),
      run: () => navigate(href.backtest(backtest.id)),
    })),
    ...THEME_CHOICES.map(([choice, label]) => ({ label, hint: choice === themeChoice() ? "current" : undefined, run: () => chooseTheme(choice) })),
    ...PALETTES.map(([id, label]) => ({ label: `${label} theme`, hint: id === palette() ? "current" : undefined, run: () => setPalette(id) })),
  ];

  return { newBacktest, compareSelected, deleteSelected, moveSelection, openTab, commands };
}
