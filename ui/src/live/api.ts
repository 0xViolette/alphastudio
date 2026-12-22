// The live monitor's endpoints (live/monitor.py, served by analytics/server.py). Times are unix seconds.

export type Candle = [start: number, open: number, high: number, low: number, close: number];
export type PairKey = [expiry: string, strike: number];

export type Stop = { id: string; action: string; type: string; price: number };

export type LiveFill = {
  at: number;
  id: string;
  side: "buy" | "sell";
  lots: number;
  pair: PairKey;
  trigger: number;
  price: number;
  fees: number;
  slip: number; // points, positive is worse
  slip_rupees: number;
  roll: boolean;
  // a fill the strategy triggered (not a rollover's)
  triggered_at?: number;
  tick?: number;
  overshoot?: number;
  basis?: number | null;
  execution?: number | null;
  latency?: number;
  to_place?: number | null;
  at_broker?: number | null;
};

export type Alert = { at: number; text: string };

// A level over time: from, to (null: still so), value.
export type Span = [from: number, to: number | null, value: number];
export type Order = { action: string; type: string; spans: Span[] };

export type Ledger = { lots: number; realised: number; entry: number | null; avg_entry: number | null };
export type Held = { pair: PairKey; units: number; lots: number };

// What the event log says of the whole run (live/monitor.py `facts`).
export type Facts = {
  started: number | null;
  bars: Candle[]; // every bar the strategy stepped, stamped at its end; the warmup's end before [started]
  orders: Record<string, Order>;
  observations: Record<string, Span[]>;
  position: Span[]; // lots, signed
  fills: LiveFill[];
  alerts: Alert[];
  ledger: Ledger | null;
  held: Held | null;
  halted: string | null;
};

export type Gap =
  | [from: number, to: number, kind: "stopped" | "stale"]
  | [from: number, to: number, kind: "paused", reason: string];

// A session as its chart lays it out: from its open (or the run's start) to its close (or now).
export type Tape = {
  day: string;
  span: [start: number, end: number];
  candles: Candle[]; // one-minute, stamped at their start
  gaps: Gap[];
  close?: { position: Position | null; ledger: Ledger | null; series: SeriesNow | null }; // a finished one's
};

export type Health = {
  now: number;
  in_session: boolean;
  clock_age: number | null;
  quotes_age: number | null;
  index_age: number | null;
  index: number | null;
  venue: boolean | null;
  positions_agree: boolean | null;
  positions_at: number | null;
  halted: string | null;
};

// [cost]: what the held contract was entered at. It is [avg_entry] until a rollover, which moves the strategy's
// entry by the gap. A day cached before 17 Dec 2026 doesn't have it.
export type Position = { pair: PairKey; units: number; lots: number; price: number | null; avg_entry: number; cost?: number; open_pnl: number | null };
export type SeriesNow = { at: number; price: number; strike: number };

export type RunAbout = {
  strategy: string;
  name: string;
  front: string;
  lot_size: number;
  capital: number;
  session: [opens: number, closes: number] | null; // seconds after midnight IST
  stale_after: number;
};

export type Outline = { run: RunAbout; sessions: string[] }; // finished sessions, oldest first

// Today, as the stream tells it: a session once the run logs on a weekday.
export type Now = { active: boolean; today: Tape; health: Health; position: Position | null; series: SeriesNow | null };

export type StreamView = Now & { run: RunAbout; facts: Facts; seq: number; facts_version: number };

export type Update = {
  seq: number;
  ticks: [time: number, price: number][];
  active: boolean;
  span: Tape["span"];
  gaps: Gap[];
  health: Health;
  position: Position | null;
  series: SeriesNow | null;
  facts?: Facts;
  facts_version?: number;
};

export type DayRow = { day: string; pnl: number; equity: number; fills: number; fees: number };

export type Summary = {
  run: RunAbout;
  equity: [time: number, value: number][];
  fills: LiveFill[];
  days: DayRow[];
  totals: { equity: number; realised: number; fees: number; slip_rupees: number; fills: number; median_latency: number | null };
};

export type LiveRun = { strategy: string; name: string; front: string; active: boolean };

async function get<T>(path: string): Promise<T> {
  const response = await fetch(`/api/live/${path}`);
  if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error ?? response.statusText);
  return (await response.json()) as T;
}

export const liveApi = {
  runs: () => get<LiveRun[]>("runs"),
  summary: (strategy: string, name: string) => get<Summary>(`${strategy}/${name}/summary`),
  outline: (strategy: string, name: string) => get<Outline>(`${strategy}/${name}/sessions`),
  tape: (strategy: string, name: string, day: string) => get<Tape>(`${strategy}/${name}/tape/${day}`),
  tapes: (strategy: string, name: string) => get<Tape[]>(`${strategy}/${name}/tapes`),
};

export type StreamState = "connecting" | "live" | "lost";

// Today's view as it changes: the whole view first (and again after a reconnect), then what changed.
export function stream(
  strategy: string,
  name: string,
  on: { view: (view: StreamView) => void; update: (update: Update) => void; state: (state: StreamState) => void },
): () => void {
  const source = new EventSource(`/api/live/${strategy}/${name}/stream`);
  source.addEventListener("view", event => on.view(JSON.parse((event as MessageEvent).data)));
  source.addEventListener("update", event => on.update(JSON.parse((event as MessageEvent).data)));
  source.onopen = () => on.state("live");
  // the browser reconnects by itself unless the server refused the stream
  source.onerror = () => on.state(source.readyState === EventSource.CLOSED ? "lost" : "connecting");
  return () => source.close();
}

// A tick into one-minute candles as a broker's chart forms them (live/monitor.py `Candles`): the minute's
// first tick opens its candle, every tick moves the high, low and close. Returns the candle it moved.
export function addTick(candles: Candle[], time: number, price: number): Candle {
  const start = Math.floor(time / 60) * 60;
  for (let i = candles.length - 1; i >= Math.max(0, candles.length - 3); i--) {
    const candle = candles[i];
    if (candle[0] === start) {
      candle[2] = Math.max(candle[2], price);
      candle[3] = Math.min(candle[3], price);
      candle[4] = price;
      return candle;
    }
    if (candle[0] < start) break;
  }
  const candle: Candle = [start, price, price, price, price];
  candles.push(candle);
  if (candles.length > 1 && candles[candles.length - 2][0] > start) candles.sort((a, b) => a[0] - b[0]);
  return candle;
}
