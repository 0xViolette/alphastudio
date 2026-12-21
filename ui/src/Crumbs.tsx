import { createMemo, createSignal, For, Show } from "solid-js";
import { icon } from "../design/components.js";
import { backtests, grouped, identity, scenario } from "./backtests";
import { thickGlass } from "./glass";
import { liveIdentity } from "./live/format";
import { liveRuns } from "./live/runs";
import { href } from "./route";

// Above an open backtest's title: its section, its strategy, and when it was run, which opens a menu of every other run.
export function Crumbs(props: { strategy: string; stamp: string }) {
  return (
    <nav class="crumbs" aria-label="You are here">
      <a href={href.backtests()}>Backtests</a>
      <span aria-hidden="true">/</span>
      <a href={href.backtests(props.strategy)}>{props.strategy}</a>
      <span aria-hidden="true">/</span>
      <Switcher name={props.stamp} />
    </nav>
  );
}

// Every live run and backtest, with a filter.
function Switcher(props: { name: string }) {
  let menu!: HTMLDivElement;
  const [query, setQuery] = createSignal("");
  const groups = createMemo(() => {
    const words = query().toLowerCase().split(/\s+/).filter(Boolean);
    const matches = (text: string) => words.every(word => text.toLowerCase().includes(word));
    return {
      live: liveRuns().filter(run => matches(`${liveIdentity(run.strategy, run.name)} live ${run.name}`)),
      backtests: grouped(backtests().filter(b => matches(`${identity(b)} ${scenario(b)} ${b.note} ${b.config.strategy}`))),
    };
  });
  const links = () => [...menu.querySelectorAll("a")];
  // Down from the filter goes into the list; up and down move through it; Enter follows the first match.
  const onKey = (event: KeyboardEvent) => {
    const items = links();
    const at = items.indexOf(document.activeElement as HTMLAnchorElement);
    const step = event.key === "ArrowDown" ? 1 : event.key === "ArrowUp" ? -1 : 0;
    if (step) {
      event.preventDefault();
      items[Math.min(items.length - 1, Math.max(0, at + step))]?.focus();
    } else if (event.key === "Enter" && event.target instanceof HTMLInputElement) {
      items[0]?.click();
    }
  };
  return (
    <>
      <button class="switcher" type="button" popovertarget="switcher">
        <span>{props.name}</span>
        {icon("chevron-down")}
      </button>
      <div
        ref={element => {
          menu = element;
          thickGlass(element);
        }}
        id="switcher"
        class="menu"
        popover="auto"
        aria-label="Live runs and backtests"
        onToggle={event => (event.newState === "open" ? menu.querySelector("input")!.focus() : setQuery(""))}
        onKeyDown={onKey}
        onClick={event => (event.target as Element).closest("a") && menu.hidePopover()}
      >
        <input type="search" placeholder="Find a backtest or live run…" aria-label="Find a backtest or live run" value={query()} onInput={event => setQuery(event.currentTarget.value)} />
        <Show when={groups().live.length}>
          <h3>Live runs</h3>
          <ul>
            <For each={groups().live}>
              {run => (
                <li>
                  <a href={href.live(run.strategy, run.name)}>
                    <span>{liveIdentity(run.strategy, run.name)}</span>
                    <span>{run.active ? "Running" : "Stopped"}</span>
                  </a>
                </li>
              )}
            </For>
          </ul>
        </Show>
        <Show when={!groups().live.length && !groups().backtests.length}>
          <p class="menu-empty">Nothing matches.</p>
        </Show>
        <For each={groups().backtests}>
          {([strategy, items]) => (
            <>
              <h3>{strategy}</h3>
              <ul>
                <For each={items}>
                  {item => (
                    <li>
                      <a href={href.backtest(item.id)}>
                        <span>{identity(item)}</span>
                        <span>{scenario(item)}</span>
                      </a>
                    </li>
                  )}
                </For>
              </ul>
            </>
          )}
        </For>
      </div>
    </>
  );
}
