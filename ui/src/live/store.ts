import { createSignal, type Accessor } from "solid-js";
import { raiseAlert } from "./alerts";
import { addTick, liveApi, stream, type Alert, type Candle, type Facts, type Now, type Outline, type StreamState, type Tape } from "./api";

// A run as the monitor follows it: its finished sessions, each read once, and today as it streams.
export type Watched = {
  outline: Accessor<Outline | undefined>;
  facts: Accessor<Facts | undefined>;
  now: Accessor<Now | undefined>;
  today: Accessor<Tape | undefined>; // grows in place as ticks arrive; a new one after a reconnect
  state: Accessor<StreamState>;
  error: Accessor<string>;
  tape: (day: string) => Promise<Tape>;
  tapes: () => Promise<Tape[]>;
  subscribe: (listener: (moved: Candle[]) => void) => () => void;
  connect: () => () => void; // opens the stream; returns what closes it
};

export function watchRun(strategy: string, name: string, href: string): Watched {
  const [outline, setOutline] = createSignal<Outline>();
  const [facts, setFacts] = createSignal<Facts>();
  const [now, setNow] = createSignal<Now>();
  const [today, setToday] = createSignal<Tape>();
  const [state, setState] = createSignal<StreamState>("connecting");
  const [error, setError] = createSignal("");
  const listeners = new Set<(moved: Candle[]) => void>();
  const finished = new Map<string, Promise<Tape>>();
  let every: Promise<Tape[]> | undefined;

  const load = () => liveApi.outline(strategy, name).then(setOutline, failure => setError(String(failure)));

  // Alerts after the last one seen are raised; the first view's are history.
  let seen = -Infinity;
  const announce = (alerts: Alert[], quietly: boolean) => {
    for (const alert of alerts) if (alert.at > seen && !quietly) raiseAlert(alert.text, strategy, href);
    seen = Math.max(seen, ...alerts.map(alert => alert.at));
  };

  let first = true;
  const connect = () => {
    void load();
    return stream(strategy, name, {
      // the whole view: at the start, after a reconnect, and when the day turns (another session finished)
      view: view => {
        announce(view.facts.alerts, first);
        first = false;
        every = undefined;
        setFacts(view.facts);
        setToday(view.today);
        setNow({ active: view.active, today: view.today, health: view.health, position: view.position, series: view.series });
        void load();
      },
      update: update => {
        const tape = today();
        if (!tape) return;
        const moved = update.ticks.map(([time, value]) => addTick(tape.candles, time, value));
        tape.span = update.span;
        tape.gaps = update.gaps;
        setNow({ active: update.active, today: tape, health: update.health, position: update.position, series: update.series });
        if (update.facts) {
          setFacts(update.facts);
          announce(update.facts.alerts, false);
        }
        listeners.forEach(listener => listener(moved));
      },
      state: setState,
    });
  };

  // A request that failed is asked again next time.
  const kept = <T,>(request: Promise<T>, forget: () => void) => request.catch(failure => (forget(), Promise.reject(failure)));
  return {
    outline,
    facts,
    now,
    today,
    state,
    error,
    tape: day => {
      if (!finished.has(day)) finished.set(day, kept(liveApi.tape(strategy, name, day), () => finished.delete(day)));
      return finished.get(day)!;
    },
    tapes: () =>
      (every ??= kept(
        liveApi.tapes(strategy, name).then(tapes => {
          tapes.forEach(tape => finished.set(tape.day, Promise.resolve(tape)));
          return tapes;
        }),
        () => (every = undefined),
      )),
    subscribe: listener => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    connect,
  };
}
