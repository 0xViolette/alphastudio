import type {
  createChart, createChartEx, createSeriesMarkers, CrosshairMode, HistogramSeries, LineSeries, LineStyle,
} from "lightweight-charts";

/** The parts of lightweight-charts the Monte Carlo charts use. */
export type ChartLibrary = {
  createChart: typeof createChart;
  createChartEx: typeof createChartEx;
  createSeriesMarkers: typeof createSeriesMarkers;
  LineSeries: typeof LineSeries;
  HistogramSeries: typeof HistogramSeries;
  LineStyle: typeof LineStyle;
  CrosshairMode: typeof CrosshairMode;
};

type Values = (number | null)[];
type Fan = Record<"p5" | "p25" | "p50" | "p75" | "p95" | "history", Values>;
type Distribution = { centers: number[]; pmf: number[]; kde: number[]; actual: number; summary: { rank: number | null } };
type Spread = { p5: number; p50: number; p95: number };
type BlockLength = { label: string; primary: boolean; cagr: Spread; drawdown: Spread };
type Size = "" | "short" | "large";
/** Empties the figure again. */
type Remove = () => void;

export function lakhs(value: number): string;
export function pct(value: number): string;

export function fanChart(lib: ChartLibrary, figure: HTMLElement, options: {
  label: string; dates: string[]; fan: Fan; tone: "accent" | "negative"; format: (value: number) => string;
  size?: Size; samples?: { dates: string[]; series: Values[] }; thresholds?: number[];
}): Remove;
export function histogram(lib: ChartLibrary, figure: HTMLElement, options: {
  label: string; dist: Distribution; format: (value: number) => string; size?: Size;
}): Remove;
export function riskReturn(lib: ChartLibrary, figure: HTMLElement, options: {
  label: string; scatter: { cagr: number[]; drawdown: number[]; actual: [number, number] };
}): Remove;
export function autocorrelation(lib: ChartLibrary, figure: HTMLElement, options: {
  label: string; acf: { lags: number[]; acf: number[]; acf_sq: number[]; band: number };
}): Remove;
export function sensitivity(lib: ChartLibrary, figure: HTMLElement, options: {
  label: string; rows: BlockLength[]; pick: (row: BlockLength) => Spread; actual: number;
}): Remove;
