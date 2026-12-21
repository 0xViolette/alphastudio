// The app's pages (App.tsx routes them with @solidjs/router) and the links to them:
//   /   the home page      /backtests[?strategy=<name>]   the backtests, all or one strategy's
//   /backtest/<id>/<tab>[?bar=<index>]   /compare/<id>,<id>,...
//   /live[/<strategy>/<run>][?day=<date>|all]   a live run, the newest one if none is named
export type Tab = "report" | "trades" | "debug" | "montecarlo";

export const TABS: { tab: Tab; label: string }[] = [
  { tab: "report", label: "Report" },
  { tab: "trades", label: "Trades" },
  { tab: "debug", label: "Debug" },
  { tab: "montecarlo", label: "Monte Carlo" },
];

export const PATHS = {
  backtests: "/backtests",
  backtest: "/backtest/:id/:tab?",
  compare: "/compare/:ids",
  live: "/live/:strategy?/:name?",
} as const;

// A path's tab, or the first one when it names none (or none we know).
export const tabOf = (tab?: string): Tab => TABS.find(item => item.tab === tab)?.tab ?? "report";

export const href = {
  home: "/",
  liveRuns: "/live",
  backtests: (strategy?: string) => `/backtests${strategy === undefined ? "" : `?strategy=${encodeURIComponent(strategy)}`}`,
  backtest: (id: string, tab: Tab = "report", bar?: number) =>
    `/backtest/${id}/${tab}${bar === undefined ? "" : `?bar=${bar}`}`,
  compare: (ids: string[]) => `/compare/${ids.join(",")}`,
  live: (strategy: string, name: string, day?: string) => `/live/${strategy}/${name}${day === undefined ? "" : `?day=${day}`}`,
};
