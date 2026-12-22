import type { Facts, Span, Stop } from "./api";
import { levels } from "./slots";

export const holding = (spans: Span[], time: number) => levels([time], spans, false)[0];

// Whether an order can fire with [lots] held, by the strategy's rule (rheo-trading's `Orders.next_trigger`): an
// exit needs a position to close, and an entry waits while its side is held.
const canFire = (action: string, lots: number) =>
  action === "Exit_long" ? lots > 0 : action === "Exit_short" ? lots < 0 : action === "Enter_long" ? lots <= 0 : lots >= 0;

// The orders that can fire at [time].
export function standing(facts: Facts, time: number): Stop[] {
  const lots = holding(facts.position, time) ?? 0;
  return Object.entries(facts.orders).flatMap(([id, order]) => {
    const value = holding(order.spans, time);
    return value === null || !canFire(order.action, lots) ? [] : [{ id, action: order.action, type: order.type, price: value }];
  });
}

// The stop that would close the position at [time]: of its exits, the one price meets first.
export function closingStop(facts: Facts, time: number): Stop | undefined {
  const exits = standing(facts, time).filter(order => order.action.startsWith("Exit") && order.type === "Stop");
  const nearest = (a: Stop, b: Stop) => (a.action === "Exit_long" ? b.price - a.price : a.price - b.price);
  return exits.sort(nearest)[0];
}

// The entries waiting at [time], while nothing is held.
export const waitingEntries = (facts: Facts, time: number) => (holding(facts.position, time) ? [] : standing(facts, time));

// The stop over time, as spans: the one closingStop names, while a position was held.
export function stopLine(facts: Facts): Span[] {
  const spans = [facts.position, ...Object.values(facts.orders).map(order => order.spans)].flat();
  const edges = [...new Set(spans.flatMap(([from, to]) => (to === null ? [from] : [from, to])))].sort((a, b) => a - b);
  return edges.flatMap((from, i) => {
    const stop = closingStop(facts, from);
    return stop ? [[from, edges[i + 1] ?? null, stop.price] as Span] : [];
  });
}
