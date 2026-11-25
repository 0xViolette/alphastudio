import { createSignal } from "solid-js";

// Hash routes, so a reload keeps the view:
//   #/backtest/<id>/<tab>[?bar=<index>]   #/compare/<id>,<id>,...
export type Tab = "report" | "trades" | "debug" | "montecarlo";
export type Route =
  | { view: "backtest"; id: string; tab: Tab; bar?: number }
  | { view: "compare"; ids: string[] }
  | { view: "home" };

export const TABS: { tab: Tab; label: string }[] = [
  { tab: "report", label: "Report" },
  { tab: "trades", label: "Trades" },
  { tab: "debug", label: "Debug" },
  { tab: "montecarlo", label: "Monte Carlo" },
];

function parse(hash: string): Route {
  const [path, query] = hash.replace(/^#\/?/, "").split("?");
  const [view, id, tab] = path.split("/");
  if (view === "backtest" && id) {
    const bar = new URLSearchParams(query).get("bar");
    return {
      view,
      id,
      tab: TABS.some(item => item.tab === tab) ? (tab as Tab) : "report",
      bar: bar === null ? undefined : Number(bar),
    };
  }
  if (view === "compare" && id) return { view, ids: id.split(",") };
  return { view: "home" };
}

const [route, setRoute] = createSignal(parse(location.hash));
window.addEventListener("hashchange", () => setRoute(parse(location.hash)));

export { route };

export const href = {
  backtest: (id: string, tab: Tab = "report", bar?: number) =>
    `#/backtest/${id}/${tab}${bar === undefined ? "" : `?bar=${bar}`}`,
  compare: (ids: string[]) => `#/compare/${ids.join(",")}`,
};

export const go = (hash: string) => (location.hash = hash);
