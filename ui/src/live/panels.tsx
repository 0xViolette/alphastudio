import { Show } from "solid-js";
import type { Row } from "../api";
import { number } from "../format";
import { DataTable } from "../ui";
import type { Health, LiveFill, RunAbout } from "./api";
import { chartTime, clock, dayLabel, duration, pairLabel, points, price, rupees } from "./format";

const row = (label: string, value: string, note = "", sign: number | null = null): Row => ({ label, value, note, sign, sub: false });
const UP_FOR = 3; // seconds without a Clock in the input log before the run counts as stopped

// How the run looks now: each part's state in words, trading last.
export function healthRows(h: Health, run: RunAbout): Row[] {
  const up = h.clock_age != null && h.clock_age < UP_FOR;
  const fresh = h.quotes_age != null && h.quotes_age <= run.stale_after;
  const paused = [!fresh && "stale quotes", h.venue === false && "venue down", h.positions_agree === false && "positions disagree"].filter(Boolean);
  const trading = h.halted
    ? row("Trading", "Halted", h.halted, -1)
    : !h.in_session
      ? row("Trading", "Closed", "out of session")
      : !up
        ? row("Trading", "Stopped", "the run is not running", -1)
        : paused.length
          ? row("Trading", "Paused", paused.join(", "), -1)
          : row("Trading", "Open", "in session", 1);
  return [
    h.clock_age == null
      ? row("Engine", "Not started", "nothing logged today")
      : row("Engine", up ? "Running" : "Stopped", `last clock ${duration(h.clock_age)} ago`, up ? 1 : -1),
    !h.in_session
      ? row("Market data", "Closed", h.quotes_age == null ? "" : `last quote ${duration(h.quotes_age)} ago`)
      : row("Market data", fresh ? "Fresh" : "Stale", h.quotes_age == null ? "no quotes" : `quoted ${duration(h.quotes_age)} ago`, fresh ? 1 : -1),
    row("Index", price(h.index), h.index_age == null ? "" : `${duration(h.index_age)} ago`),
    h.venue === false ? row("Venue", "Disconnected", "order updates down", -1) : row("Venue", "Connected", h.venue == null ? "no drop today" : "order updates up", 1),
    h.positions_agree == null
      ? row("Positions", "Not checked", "today")
      : row("Positions", h.positions_agree ? "Agree" : "Disagree", h.positions_at ? `checked ${clock(h.positions_at)}` : "", h.positions_agree ? 1 : -1),
    trading,
  ];
}

const dated = (time: number) => `${dayLabel(new Date(chartTime(time) * 1000).toISOString().slice(0, 10))} ${clock(time)}`;

// Slippage shown as its effect on P&L: a cost is negative. The total splits into the overshoot (the tick
// past the trigger), the strike basis (the traded pair against the series' pair) and the execution.
export function FillsTable(props: { fills: LiveFill[] }) {
  const cost = (value: number | null | undefined) => points(value == null ? value : -value);
  const rows = () =>
    [...props.fills].reverse().map(fill => [
      dated(fill.at),
      fill.roll ? `${fill.id} (roll)` : fill.id,
      fill.side,
      number(fill.lots, 0),
      pairLabel(fill.pair),
      price(fill.trigger),
      price(fill.tick),
      price(fill.price),
      cost(fill.overshoot),
      cost(fill.basis),
      cost(fill.execution),
      cost(fill.slip),
      rupees(-fill.slip_rupees),
      `₹${number(fill.fees, 0)}`,
      duration(fill.latency),
    ]);
  const headers = ["Time", "Order", "Side", "Lots", "Pair", "Trigger", "Tick", "Fill", "Overshoot", "Basis", "Execution", "Slip", "Slip ₹", "Fees", "Latency"];
  return (
    <Show when={props.fills.length} fallback={<p class="muted">No fills.</p>}>
      <DataTable headers={headers} rows={rows()} align={headers.map((_, i) => i >= 3 && i !== 4)} />
    </Show>
  );
}
