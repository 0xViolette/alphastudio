import { useNavigate } from "@solidjs/router";
import type { JSX } from "@solidjs/web";
import { createMemo, createSignal, createStore, For, Loading, omit, onSettled, Show, untrack } from "solid-js";
import { api, type Config, type CostMeta, type Meta } from "./api";
import { describe, reload } from "./backtests";
import { href } from "./route";
import { askNotificationPermission, setDrawer } from "./state";
import { Modal } from "./ui";

// Form values are strings; empty means "use the default".
type Values = Record<string, string>;

const NUMBERS = ["roll_sessions_before", "lot_size", "initial_balance", "rf", "mar", "trials"];

// The New backtest slide-over; `from` prefills it to re-run a backtest.
export function BacktestForm(props: { from?: Config }) {
  const meta = createMemo(() => api.meta());
  const heading = props.from ? "Re-run backtest" : "New backtest";
  let dialog!: HTMLDialogElement;
  return (
    <Modal class="drawer" label={heading} ref={element => (dialog = element)} onClose={() => setDrawer(null)}>
      <div class="drawer-head">
        <h1>{heading}</h1>
        <button class="button small" type="button" onClick={() => dialog.close()}>
          Close
        </button>
      </div>
      <Loading fallback={<div class="drawer-body"><div class="skeleton large" /></div>}>
        <Form meta={meta()} config={props.from} />
      </Loading>
    </Modal>
  );
}

function Form(props: { meta: Meta; config?: Config }) {
  const navigate = useNavigate();
  let first!: HTMLSelectElement;
  // The starting values are a one-time copy: from here on the form owns them.
  const [values, setValues] = createStore<Values>(
    untrack(() => {
      const values: Values = { kind: "futures", strategy: props.meta.strategies[0] };
      for (const [key, value] of Object.entries(props.config ?? {})) values[key] = value == null ? "" : String(value);
      return values;
    }),
  );
  const [error, setError] = createSignal("");
  const [submitting, setSubmitting] = createSignal(false);
  onSettled(() => first.focus());

  const set = (key: string) => (event: { currentTarget: { value: string } }) =>
    setValues(draft => {
      draft[key] = event.currentTarget.value;
      if (key === "kind" || key === "symbol") draft.costs = "";
      if (key === "kind") draft.ohlc = ""; // each scenario has its own price series
    });
  const costs = (): CostMeta =>
    values.kind === "futures"
      ? props.meta.costs.futures[values.symbol || "nifty"]
      : props.meta.costs[values.kind as "spot" | "synthetic" | "spot-1m"];
  const preset = () => costs().presets.some(item => item.name === values.costs) ? values.costs : costs().default_preset;
  const lotSize = () => costs().presets.find(item => item.name === preset())?.lot_size ?? costs().lot_size;
  const knobs = () => costs().knobs.filter(knob => knob.applies_to.includes(preset()));

  // Only the settings that apply to the chosen scenario and cost preset.
  const config = (): Config => {
    const keys = ["kind", "strategy", "costs", "lot_size", "initial_balance", "from_date", "till_date", "rf", "mar", "trials"];
    if (values.kind === "futures") keys.push("symbol");
    if (values.kind in props.meta.ohlc) keys.push("ohlc");
    if (values.kind === "synthetic") keys.push("roll_sessions_before");
    const knobKeys = knobs().map(knob => knob.key);
    const result: Config = {};
    for (const key of [...keys, ...knobKeys]) {
      const value = values[key];
      if (value) result[key] = NUMBERS.includes(key) || knobKeys.includes(key) ? Number(value) : value;
    }
    return result;
  };

  const submit = async (event: SubmitEvent) => {
    event.preventDefault();
    setSubmitting(true);
    setError("");
    askNotificationPermission();
    try {
      const backtest = await api.create(config());
      await reload();
      setDrawer(null);
      navigate(href.backtest(backtest.id));
    } catch (failure) {
      setError((failure as Error).message);
      setSubmitting(false);
    }
  };

  return (
    <form class="drawer-form" onSubmit={submit}>
      <div class="drawer-body stack">
        <h2>Market and strategy</h2>
        <div class="form-grid">
          <Select ref={el => (first = el)} label="Scenario" value={values.kind} options={props.meta.scenarios} onChange={set("kind")} />
          <Show when={values.kind === "futures"}>
            <Select label="Symbol" value={values.symbol ?? ""} options={props.meta.symbols} onChange={set("symbol")} />
          </Show>
          <Show when={props.meta.ohlc[values.kind]}>
            {choices => <Select label="Price series" value={values.ohlc ?? ""} options={choices()} onChange={set("ohlc")} />}
          </Show>
          <Show when={values.kind === "synthetic"}>
            <Field label="Roll sessions before expiry" type="number" min="0" step="1" placeholder="1" value={values.roll_sessions_before} onInput={set("roll_sessions_before")} />
          </Show>
          <Select label="Strategy" value={values.strategy} options={props.meta.strategies} onChange={set("strategy")} />
          <Field label="From" type="date" value={values.from_date} onInput={set("from_date")} />
          <Field label="Till" type="date" value={values.till_date} onInput={set("till_date")} />
        </div>
        <h2>Costs and account</h2>
        <div class="form-grid">
          <Select
            label="Cost model"
            value={preset()}
            options={costs().presets.map(item => item.name)}
            describe={name => costs().presets.find(item => item.name === name)?.description}
            onChange={set("costs")}
          />
          <For each={knobs()}>
            {knob => (
              <Field
                label={`${knob.label}${knob.unit ? ` (${knob.unit})` : ""}`}
                type="number"
                step="any"
                min={String(knob.min)}
                placeholder={String(knob.default)}
                value={values[knob.key]}
                onInput={set(knob.key)}
              />
            )}
          </For>
          <Field label="Lot size" type="number" step="any" min="0" placeholder={String(lotSize())} value={values.lot_size} onInput={set("lot_size")} />
          <Field label="Initial balance" type="number" step="any" min="0" placeholder={String(costs().initial_balance)} value={values.initial_balance} onInput={set("initial_balance")} />
          <Field label="Risk-free rate" type="number" step="any" placeholder="0" value={values.rf} onInput={set("rf")} />
          <Field label="Minimum acceptable return" type="number" step="any" placeholder="0" value={values.mar} onInput={set("mar")} />
          <Field label="Variants tried (deflates Sharpe)" type="number" step="1" min="0" placeholder="0" value={values.trials} onInput={set("trials")} />
        </div>
      </div>
      <div class="drawer-foot">
        <Show when={error()} fallback={<p>{describe(config())}</p>}>
          <p class="error" role="alert">{error()}</p>
        </Show>
        <button class="button primary" type="submit" disabled={submitting()}>
          Run backtest
        </button>
      </div>
    </form>
  );
}

function Field(props: { label: string } & JSX.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label class="field">
      <span>{props.label}</span>
      <input {...omit(props, "label")} />
    </label>
  );
}

function Select(props: {
  label: string;
  value: string;
  options: string[];
  describe?: (option: string) => string | undefined;
  onChange: (event: { currentTarget: { value: string } }) => void;
  ref?: (element: HTMLSelectElement) => void;
}) {
  return (
    <label class="field">
      <span>{props.label}</span>
      <select ref={props.ref} onChange={event => props.onChange(event)}>
        <For each={props.options}>
          {option => (
            <option value={option} selected={option === props.value} title={props.describe?.(option)}>
              {option}
            </option>
          )}
        </For>
      </select>
    </label>
  );
}
