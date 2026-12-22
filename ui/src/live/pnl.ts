import type { LiveFill, Summary } from "./api";

// What a run has made, each part under its own name: net is realised plus unrealised.
export function pnl({ run, totals }: Summary) {
  const net = totals.equity - run.capital;
  return { net, realised: totals.realised, unrealised: net - totals.realised };
}

// The deepest fall of [equity] from a peak, as a share of it.
export function maxDrawdown(equity: number[]) {
  let peak = -Infinity;
  return Math.min(0, ...equity.map(value => value / (peak = Math.max(peak, value)) - 1));
}

// Lots held after the fills, signed.
export const lotsHeld = (fills: LiveFill[]) => Math.round(fills.reduce((lots, fill) => lots + (fill.side === "buy" ? fill.lots : -fill.lots), 0) * 1e6) / 1e6;

// "Long 1 lot", "Short 2 lots", "Flat".
export const positionLabel = (lots: number) => (lots ? `${lots > 0 ? "Long" : "Short"} ${Math.abs(lots)} lot${Math.abs(lots) === 1 ? "" : "s"}` : "Flat");
