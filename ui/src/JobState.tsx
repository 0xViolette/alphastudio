import { Match, Switch } from "solid-js";
import type { Job } from "./api";
import { now } from "./backtests";
import { elapsed } from "./format";

// What a queued, running or failed job is doing.
export function JobState(props: { job: Job; what: string }) {
  return (
    <div class="panel panel-body" role="status">
      <Switch>
        <Match when={props.job.status === "failed"}>
          <p class="error">
            {props.what} failed: {props.job.error}
          </p>
        </Match>
        <Match when={props.job.status === "running" && props.job.started}>
          {started => <p>{props.what} running · {elapsed(started(), now())}</p>}
        </Match>
        <Match when={props.job.status === "queued"}>
          <p>{props.what} queued behind another job…</p>
        </Match>
      </Switch>
    </div>
  );
}
