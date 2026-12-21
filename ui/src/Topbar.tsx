import { useLocation } from "@solidjs/router";
import { createEffect, Show } from "solid-js";
import { icon } from "../design/components.js";
import { find, identity } from "./backtests";
import { newBacktest } from "./commands";
import { glass } from "./glass";
import { liveIdentity } from "./live/format";
import { liveRuns } from "./live/runs";
import { href } from "./route";
import { setPaletteOpen } from "./state";
import { ThemeMenu } from "./ThemeMenu";

// The bar over every page: the wordmark, the two sections, search, the theme switch and New backtest.
export function Topbar() {
  const location = useLocation();
  const section = () => (/^\/live(\/|$)/.test(location.pathname) ? "live" : /^\/(backtests?|compare)(\/|$)/.test(location.pathname) ? "backtests" : "home");
  const name = () => {
    const [, section, first, second] = location.pathname.split("/");
    const open = section === "backtest" && find(first);
    if (open) return identity(open);
    if (section === "live" && second) return liveIdentity(decodeURIComponent(first), second);
    return { compare: "Compare backtests", backtests: "Backtests", live: "Live runs" }[section] ?? "";
  };
  createEffect(name, title => {
    document.title = [title, "Sisyphus Research", "AlphaStudio"].filter(Boolean).join(" · ");
  });
  return (
    <header ref={glass} class="topbar">
      <a class="wordmark" href={href.home}>
        <strong>
          Sisyphus <span>Research</span>
        </strong>{" "}
        <span>AlphaStudio</span>
      </a>
      <nav class="sections" aria-label="Sections">
        <a class="tab" href={href.liveRuns} aria-current={section() === "live" ? "page" : undefined}>
          Live runs
          <Show when={liveRuns().some(run => run.active)}>
            <span class="status done" role="img" aria-label="one is running" />
          </Show>
        </a>
        <a class="tab" href={href.backtests()} aria-current={section() === "backtests" ? "page" : undefined}>
          Backtests
        </a>
      </nav>
      <div class="topbar-end">
        <button class="button quiet search-button" type="button" onClick={() => setPaletteOpen(true)} title="Search and commands (⌘K)">
          {icon("search")}
          <span>Search</span>
          <kbd aria-hidden="true">⌘K</kbd>
        </button>
        <ThemeMenu />
        <button class="button primary new-button" type="button" onClick={newBacktest} title="New backtest (N)" aria-label="New backtest">
          {icon("plus")}
          <span>New backtest</span>
        </button>
      </div>
    </header>
  );
}
