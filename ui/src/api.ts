import { toSeries } from "./columns";

// The analytics server's JSON API (analytics/server.py) and the payloads it returns.

export type Row = { label: string; value: string; note: string; sign: number | null; sub: boolean };

export type JobStatus = "queued" | "running" | "done" | "failed";
export type Job = { status: JobStatus; error: string | null; started: string | null; finished: string | null };

// A saved config is the `analytics report` CLI arguments, keyed by option name.
export type Config = Record<string, string | number | boolean | null>;

export type Backtest = {
  id: string;
  created: string;
  config: Config;
  label: string;
  note: string;
  job: Job;
  summary: Row[];
  spark?: number[]; // equity at ~64 points, for the list
  montecarlo: (Job & { config: Config }) | null;
};

export type CostKnob = { key: string; label: string; unit: string; default: number; min: number; applies_to: string[] };
export type CostMeta = {
  default_preset: string;
  lot_size: number;
  initial_balance: number;
  presets: { name: string; description: string; lot_size?: number }[];
  knobs: CostKnob[];
};

export type Meta = {
  scenarios: string[];
  symbols: string[];
  ohlc: Record<string, string[]>;
  strategies: string[];
  costs: { futures: Record<string, CostMeta>; spot: CostMeta; synthetic: CostMeta; "spot-1m": CostMeta };
};

export type Monthly = { values: { year: number; month: number; value: number }[]; annual: { year: number; value: number }[] };
export type Bin = { x: number; count: number; density: number };

export type Report = {
  title: string;
  subtitle: string;
  cards: Row[];
  overview: Row[];
  sections: { title: string; rows: Row[] }[];
  benchmark: Row[];
  monthly: Monthly;
  monthlyPoints: Monthly;
  footer: string;
  extended: {
    dailyTimes: number[];
    rolling: Record<"sharpe" | "sortino" | "volatility" | "beta", (number | null)[]>;
    eoy: { year: number; strategy: number; profit: number; benchmark: number | null; multiplier: number | null; won: boolean | null }[];
    worstDrawdowns: { start: string; trough: string; recovered: string; depth: number; days: number }[];
    distributions: { daily: Bin[]; monthly: Bin[] };
    logReturns: { strategy: number[]; benchmark: number[] };
    volatilityMatched: { strategy: number[]; benchmark: number[]; matched: number[] };
  };
};

export type Fill = { bar: number; id: string; side: 1 | -1; qty: number; price: number; trigger: number; fee: number };
export type WorkingOrder = { action: string; kind: "market" | "limit" | "stop"; bars: number[]; prices: (number | null)[] };

// Per-bar series from the server's series.bin (columns.ts). Missing values are NaN.
export type Series = {
  times: Float64Array;
  open: Float64Array;
  high: Float64Array;
  low: Float64Array;
  close: Float64Array;
  equity: Float64Array;
  drawdown: Float64Array;
  position: Float64Array;
  observations: Record<string, Float64Array>;
  fills: Fill[];
  orders: Record<string, WorkingOrder>;
  trades: Trade[];
};

// A round trip; `entry` and `exit` are bar indices, `opened`/`closed` the order ids.
export type Trade = {
  entry: number;
  exit: number;
  side: 1 | -1;
  qty: number;
  entryPrice: number;
  exitPrice: number;
  points: number;
  pnl: number;
  cumulativePnl: number;
  opened: string;
  closed: string;
};

export type Result = { report: Report; series: Series };

async function failure(response: Response): Promise<Error> {
  const data = await response.json().catch(() => ({}));
  return new Error(data.error ?? response.statusText);
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(`/api/${path}`, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) throw await failure(response);
  return (await response.json()) as T;
}

export const api = {
  meta: () => call<Meta>("GET", "meta"),
  backtests: () => call<Backtest[]>("GET", "backtests"),
  backtest: (id: string) => call<Backtest>("GET", `backtests/${id}`),
  // the report and the per-bar series, fetched side by side
  result: async (id: string): Promise<Result> => {
    const [report, response] = await Promise.all([call<Report>("GET", `backtests/${id}/report`), fetch(`/api/backtests/${id}/series`)]);
    if (!response.ok) throw await failure(response);
    return { report, series: toSeries(await response.arrayBuffer()) };
  },
  // a finished backtest's saved files: "report.html" and "trades.csv"
  downloadUrl: (id: string, file: "report.html" | "trades.csv") => `/api/backtests/${id}/${file}`,
  montecarlo: (id: string) => call<MonteCarlo>("GET", `backtests/${id}/montecarlo`),
  create: (config: Config) => call<Backtest>("POST", "backtests", config),
  update: (id: string, fields: { label?: string; note?: string }) => call<Backtest>("PATCH", `backtests/${id}`, fields),
  remove: (id: string) => call<{}>("DELETE", `backtests/${id}`),
  startMonteCarlo: (id: string, config: Config) => call<Backtest>("POST", `backtests/${id}/montecarlo`, config),
};

// The Monte Carlo payload (analytics/montecarlo_report.py build_payload). Values are
// percentages unless noted; null where a statistic is undefined.
type Tone = "positive" | "negative" | "warn" | "neutral";
type Spread = { p5: number; p50: number; p95: number };
export type Fan = Record<"p5" | "p25" | "p50" | "p75" | "p95" | "history", (number | null)[]>;
export type McDistribution = { centers: number[]; pmf: number[]; kde: number[]; actual: number; summary: Spread & { rank: number | null } };
export type McTable = { columns: string[]; rows: string[][]; align: ("text" | "num")[] };

export type MonteCarlo = {
  title: string;
  subtitle: string;
  meta: { label: string; value: string }[];
  cards: { label: string; value: string; note: string; tone: Tone }[];
  verdict: { label: string; text: string; tone: Tone };
  insights: { title: string; text: string; tone: Tone }[];
  overview: { label: string; value: string; note: string }[];
  fan: { dates: string[]; sample_dates: string[]; equity: Fan; underwater: Fan; samples: (number | null)[][] };
  scatter: { cagr: number[]; drawdown: number[]; actual: [number, number] };
  distributions: Record<string, McDistribution>;
  probabilities: { label: string; p: number; se: number; tone: Tone }[];
  ruin: { thresholds: { label: string; p: number; se: number }[]; median_min_equity: number; worst_min_equity: number };
  bar_sensitivity: { label: string; primary: boolean; cagr: Spread; drawdown: Spread }[];
  acf: { lags: number[]; acf: number[]; acf_sq: number[]; band: number };
  tables: Record<"distribution" | "probability" | "bar_sensitivity" | "daily_sensitivity" | "horizons" | "trades", McTable>;
  validation: Record<string, number | null>;
  timings: Record<string, number>;
  cache: string;
  methodology: string[];
  caveats: string[];
};
