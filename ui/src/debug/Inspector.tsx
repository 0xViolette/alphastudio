import { createMemo, For, Show } from "solid-js";
import type { Fill, Series } from "../api";
import { dateTime, number, quantity, tone } from "../format";
import { DataTable } from "../ui";

type Working = { id: string; action: string; kind: string; price: number | null };

// Everything known about one bar: prices, position, fills, working orders, observations.
export function Inspector(props: { series: Series; bar?: number; pinned: boolean; onUnpin: () => void }) {
  const fillsAt = createMemo(() => {
    const byBar = new Map<number, Fill[]>();
    for (const fill of props.series.fills) byBar.set(fill.bar, [...(byBar.get(fill.bar) ?? []), fill]);
    return byBar;
  });
  const ordersAt = createMemo(() => {
    const byBar = new Map<number, Working[]>();
    for (const [id, order] of Object.entries(props.series.orders)) {
      order.bars.forEach((bar, i) =>
        byBar.set(bar, [...(byBar.get(bar) ?? []), { id, action: order.action, kind: order.kind, price: order.prices[i] }]),
      );
    }
    return byBar;
  });

  return (
    <aside class="panel inspector" aria-label="Bar inspector" aria-live="polite">
      <div class="panel-head">
        <h2>{props.pinned ? "Pinned bar" : "Bar"}</h2>
        <Show when={props.pinned}>
          <button class="button small" type="button" onClick={() => props.onUnpin()}>
            Unpin
          </button>
        </Show>
      </div>
      <div class="panel-body">
        <Show when={props.bar !== undefined} fallback={<p class="muted">Hover the chart; click a bar to pin it.</p>}>
          <BarDetails series={props.series} bar={props.bar!} fills={fillsAt().get(props.bar!) ?? []} orders={ordersAt().get(props.bar!) ?? []} />
        </Show>
      </div>
    </aside>
  );
}

function BarDetails(props: { series: Series; bar: number; fills: Fill[]; orders: Working[] }) {
  const candle = () => [props.series.open, props.series.high, props.series.low, props.series.close].map(column => column[props.bar]);
  return (
    <>
      <section>
        <h3 class="num">{dateTime(props.series.times[props.bar])}</h3>
        <dl class="facts num">
          <For each={["Open", "High", "Low", "Close"]}>
            {(label, i) => (
              <>
                <dt>{label}</dt>
                <dd>{number(candle()[i()])}</dd>
              </>
            )}
          </For>
          <dt>Position</dt>
          <dd>{quantity(props.series.position[props.bar])}</dd>
          <dt>Equity</dt>
          <dd>{number(props.series.equity[props.bar], 0)}</dd>
        </dl>
      </section>
      <Show when={props.fills.length}>
        <section>
          <h3>Fills</h3>
          <For each={props.fills}>
            {fill => (
              <p class="num">
                <span class={tone(fill.side)}>{fill.side > 0 ? "BUY" : "SELL"}</span> {fill.id}, {quantity(fill.qty)} at {number(fill.price)}
                <br />
                <span class="muted">
                  trigger {number(fill.trigger)}, slippage {number((fill.price - fill.trigger) * fill.side)}, fee {number(fill.fee)}
                </span>
              </p>
            )}
          </For>
        </section>
      </Show>
      <section>
        <h3>Working orders after this bar</h3>
        <Show when={props.orders.length} fallback={<p class="muted">None</p>}>
          <DataTable
            headers={["Order", "Action", "Price"]}
            align={[false, false, true]}
            rows={props.orders.map(order => [order.id, `${order.action.replace("_", " ")} ${order.kind}`, number(order.price)])}
          />
        </Show>
      </section>
      <section>
        <h3>Observations</h3>
        <DataTable
          headers={["Name", "Value"]}
          align={[false, true]}
          rows={Object.entries(props.series.observations).map(([name, values]) => [name, number(values[props.bar], 4)])}
        />
      </section>
    </>
  );
}
