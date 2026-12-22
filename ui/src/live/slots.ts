import type { Candle, Span, Tape } from "./api";
import { IST } from "./format";

// How the live chart lays sessions out. Each candle interval cuts a session into slots, clock-aligned,
// but its first slot starts at the open (09:15), as a broker labels it, and at 30 minutes its last runs
// on to F&O's close (15:00–15:45), as the strategy's bar does (ADR 0021). Every slot of a session's span
// is on the time axis, with or without a candle, so a gap inside a session takes its width; nights and
// weekends take none.

export type Timeframe = 60 | 300 | 900 | 1800;
export const HALF_HOUR = 1800;
export const TIMEFRAMES: { seconds: Timeframe; label: string }[] = [
  { seconds: 60, label: "1m" },
  { seconds: 300, label: "5m" },
  { seconds: 900, label: "15m" },
  { seconds: 1800, label: "30m" },
];

// The session's open and close in seconds after midnight IST; null without a session.
export type Hours = [opens: number, closes: number] | null;

export const midnight = (time: number) => time - ((time + IST) % 86400);

// Whether what is left of a session at [boundary] is too short for a slot of its own.
function cutShort(boundary: number, tf: number, hours: Hours) {
  const closes = hours ? midnight(boundary) + hours[1] : 0;
  return tf === HALF_HOUR && boundary < closes && boundary + tf > closes;
}

export function slotOf(time: number, tf: number, hours: Hours) {
  const aligned = Math.floor(time / tf) * tf;
  if (cutShort(aligned, tf, hours)) return aligned - tf;
  return hours ? Math.max(aligned, midnight(time) + hours[0]) : aligned;
}

export function nextSlot(slot: number, tf: number, hours: Hours) {
  const next = (Math.floor(slot / tf) + 1) * tf;
  return cutShort(next, tf, hours) ? midnight(slot) + hours![1] : next;
}

export type Layout = {
  tf: Timeframe;
  hours: Hours;
  slots: number[]; // each slot's start, in order
  candles: (Candle | null)[]; // each slot's candle, stamped at the slot
  index: Map<number, number>; // a slot's place in [slots]
  sessions: number[]; // where each day's slots begin
};

// [candles] into [tf] slots: the first opens a slot, every one moves its high, low and close.
function bucket(into: Map<number, Candle>, candles: Candle[], tf: number, hours: Hours) {
  for (const [start, open, high, low, close] of candles) {
    const slot = slotOf(start, tf, hours);
    const bar = into.get(slot);
    if (!bar) into.set(slot, [slot, open, high, low, close]);
    else {
      bar[2] = Math.max(bar[2], high);
      bar[3] = Math.min(bar[3], low);
      bar[4] = close;
    }
  }
}

// [tapes]' slots and candles at [tf]. At 30 minutes the strategy's own [bars] (stamped at their end)
// stand for the slots they cover, the warmup's too: they are what it stepped.
export function layout(tapes: Tape[], bars: Candle[], tf: Timeframe, hours: Hours): Layout {
  const candles = new Map<number, Candle>();
  const slots = new Set<number>();
  for (const tape of tapes) {
    bucket(candles, tape.candles, tf, hours);
    for (let slot = slotOf(tape.span[0], tf, hours); slot < tape.span[1]; slot = nextSlot(slot, tf, hours)) slots.add(slot);
  }
  if (tf === HALF_HOUR) {
    for (const [end, ...ohlc] of bars) {
      const slot = slotOf(end - 1, tf, hours);
      candles.set(slot, [slot, ...ohlc]);
    }
  }
  candles.forEach((_, slot) => slots.add(slot));
  const sorted = [...slots].sort((a, b) => a - b);
  return {
    tf,
    hours,
    slots: sorted,
    candles: sorted.map(slot => candles.get(slot) ?? null),
    index: new Map(sorted.map((slot, i) => [slot, i])),
    sessions: sorted.flatMap((slot, i) => (i === 0 || midnight(slot) !== midnight(sorted[i - 1]) ? [i] : [])),
  };
}

// The candle of the slot at [slot] from one-minute [candles] (in order) that reach it.
export function slotCandle(candles: Candle[], slot: number, tf: number, hours: Hours): Candle | null {
  const into = new Map<number, Candle>();
  let first = candles.length;
  while (first > 0 && candles[first - 1][0] >= slot) first--;
  bucket(into, candles.slice(first), tf, hours);
  return into.get(slot) ?? null;
}

// The value [spans] hold at each time in [times] (null where none does). With [carry], each run of values
// reaches one slot further, so a step line, drawn from slot to slot, covers its last slot too.
export function levels(times: ArrayLike<number>, spans: Span[], carry = true): (number | null)[] {
  const values: (number | null)[] = new Array(times.length).fill(null);
  let j = 0;
  for (let i = 0; i < times.length; i++) {
    const time = times[i];
    while (j < spans.length && spans[j][1] !== null && (spans[j][1] as number) <= time) j++;
    if (j < spans.length && spans[j][0] <= time) values[i] = spans[j][2];
  }
  if (carry) for (let i = values.length - 1; i > 0; i--) if (values[i] === null) values[i] = values[i - 1];
  return values;
}

// Where [time] falls on the chart in bar indices: a slot's bar spans its index ± 0.5.
export function logicalOf(layout: Layout, time: number) {
  const { slots, tf, hours } = layout;
  let low = 0;
  let high = slots.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (slots[middle] <= time) low = middle + 1;
    else high = middle;
  }
  const i = low - 1;
  if (i < 0) return -0.5;
  const start = slots[i];
  const end = Math.min(nextSlot(start, tf, hours), slots[i + 1] ?? Infinity, hours ? midnight(start) + hours[1] : Infinity);
  return i - 0.5 + Math.min(1, Math.max(0, (time - start) / (end - start)));
}
