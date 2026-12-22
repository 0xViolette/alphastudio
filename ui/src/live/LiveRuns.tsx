import { For, Show } from "solid-js";
import { href } from "../route";
import { liveIdentity } from "./format";
import { LiveDesk } from "./LiveDesk";
import { liveRuns } from "./runs";

// The live runs' page: the newest run, or the one named, then a list of the others.
export function LiveRuns(props: { strategy?: string; name?: string; day?: string }) {
  const run = () => (props.name ? liveRuns().find(run => run.strategy === props.strategy && run.name === props.name) : liveRuns()[0]);
  const others = () => liveRuns().filter(other => other !== run());
  return (
    <>
      <h1 class="visually-hidden">Live runs</h1>
      <Show when={run() && `${run()!.strategy}/${run()!.name}`} keyed fallback={<p class="empty">{props.name ? `No live run named ${props.name}.` : "No production run yet."}</p>}>
        {_key => <LiveDesk run={run()!} day={props.day} />}
      </Show>
      <Show when={others().length}>
        <div class="page wide other-runs">
          <section class="panel" aria-labelledby="others-title">
            <div class="panel-head">
              <h2 id="others-title">Other runs</h2>
            </div>
            <ul class="list">
              <For each={others()}>
                {run => (
                  <li class="list-row live-row">
                    <a class="list-name" href={href.live(run.strategy, run.name)}>
                      <strong>{liveIdentity(run.strategy, run.name)}</strong>
                    </a>
                    <span class={["status", { running: run.active }]}>{run.active ? "Running" : "Stopped"}</span>
                  </li>
                )}
              </For>
            </ul>
          </section>
        </div>
      </Show>
    </>
  );
}
