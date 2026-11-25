import { createMemo, createSignal, Errored, Loading, Show, untrack } from "solid-js";
import { api, type Backtest, type Config } from "../api";
import { isActive, reload } from "../backtests";
import { JobState } from "../JobState";
import { Panel } from "../ui";
import { McReport } from "./McReport";

const DEFAULTS = { paths: 10000, block: 10, seed: 20261119 };

export function MonteCarlo(props: { backtest: Backtest }) {
  const job = () => props.backtest.montecarlo;
  // Keyed on when it finished, so polling does not refetch the payload.
  const finished = createMemo(() => (job()?.status === "done" ? job()!.finished : undefined));
  const payload = createMemo(() => (finished() ? api.montecarlo(props.backtest.id) : undefined));
  return (
    <>
      <RunForm backtest={props.backtest} />
      <Show when={job()?.status !== "done" && job()}>{current => <JobState job={current()} what="Monte Carlo" />}</Show>
      <Errored fallback={error => <p class="error">{String(error())}</p>}>
        <Loading fallback={<p class="muted">Loading Monte Carlo…</p>}>
          <Show when={payload()}>{mc => <McReport mc={mc()} />}</Show>
        </Loading>
      </Errored>
    </>
  );
}

function RunForm(props: { backtest: Backtest }) {
  // A one-time copy of the last run's settings; the form owns them from here on.
  const last = untrack(() => props.backtest.montecarlo?.config ?? {});
  const [values, setValues] = createSignal<Record<string, string>>({
    paths: String(last.paths ?? ""),
    block: String(last.block ?? ""),
    seed: String(last.seed ?? ""),
  });
  const [crossChecks, setCrossChecks] = createSignal(!last.no_sensitivity);
  const [error, setError] = createSignal("");

  const submit = async (event: SubmitEvent) => {
    event.preventDefault();
    setError("");
    const config: Config = { no_sensitivity: !crossChecks() };
    for (const [key, value] of Object.entries(values())) if (value) config[key] = Number(value);
    try {
      await api.startMonteCarlo(props.backtest.id, config);
      await reload();
    } catch (failure) {
      setError((failure as Error).message);
    }
  };
  const field = (key: keyof typeof DEFAULTS, label: string) => (
    <label class="field">
      <span>{label}</span>
      <input
        type="number"
        min="0"
        step="1"
        placeholder={String(DEFAULTS[key])}
        value={values()[key]}
        onInput={event => setValues(current => ({ ...current, [key]: event.currentTarget.value }))}
      />
    </label>
  );

  return (
    <form onSubmit={submit}>
      <Panel title="Block-bootstrap Monte Carlo" hint="resamples this backtest's returns; strategy settings are not re-optimised">
        <div class="stack">
          <div class="form-grid">
            {field("paths", "Paths")}
            {field("block", "Block length (sessions)")}
            {field("seed", "Random seed")}
            <label class="field">
              <span>Cross-checks</span>
              <span class="form-actions">
                <input type="checkbox" checked={crossChecks()} onChange={event => setCrossChecks(event.currentTarget.checked)} />
                block lengths and daily bootstrap
              </span>
            </label>
          </div>
          <div class="form-actions">
            <button class="button primary" type="submit" disabled={isActive(props.backtest.montecarlo)}>
              {props.backtest.montecarlo ? "Run again" : "Run Monte Carlo"}
            </button>
            <Show when={error()}>
              <span class="error" role="alert">{error()}</span>
            </Show>
          </div>
        </div>
      </Panel>
    </form>
  );
}
