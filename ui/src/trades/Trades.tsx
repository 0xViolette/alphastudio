import { useNavigate } from "@solidjs/router";
import type { JSX } from "@solidjs/web";
import { createMemo, createSignal, For, Show } from "solid-js";
import { scrollable } from "../../design/components.js";
import type { Series, Trade } from "../api";
import { dateTime, number, percent, tone } from "../format";
import { href } from "../route";
import { Cards, Panel } from "../ui";

const PAGE = 100;

// `toned` colours the cell by the sign of its value; `breaks` lets it wrap where its cell allows.
type Column = { label: string; key: (trade: Trade) => number | string; cell: (trade: Trade) => JSX.Element; numeric?: boolean; toned?: boolean; breaks?: boolean };

// An order id that may break after its underscores, so a rare long one (ROLLOVER_SQUAREOFF) takes two
// lines rather than widening its column for every row.
const orderId = (id: string) => id.split("_").flatMap((part, i) => (i ? ["_", <wbr />, part] : [part]));

export function Trades(props: { id: string; series: Series }) {
  const navigate = useNavigate();
  const time = (bar: number) => dateTime(props.series.times[bar]);
  const COLUMNS: Column[] = [
    { label: "Entry", key: t => t.entry, cell: t => time(t.entry) },
    { label: "Exit", key: t => t.exit, cell: t => time(t.exit) },
    { label: "Side", key: t => t.side, cell: t => (t.side > 0 ? "Long" : "Short") },
    { label: "Quantity", key: t => t.qty, cell: t => number(t.qty, 0), numeric: true },
    { label: "Entry price", key: t => t.entryPrice, cell: t => number(t.entryPrice), numeric: true },
    { label: "Exit price", key: t => t.exitPrice, cell: t => number(t.exitPrice), numeric: true },
    { label: "Points", key: t => t.points, cell: t => number(t.points), numeric: true, toned: true },
    { label: "P&L", key: t => t.pnl, cell: t => number(t.pnl, 0), numeric: true, toned: true },
    { label: "Cumulative P&L", key: t => t.cumulativePnl, cell: t => number(t.cumulativePnl, 0), numeric: true, toned: true },
    { label: "Bars", key: t => t.exit - t.entry, cell: t => String(t.exit - t.entry), numeric: true },
    { label: "Opened by", key: t => t.opened, cell: t => orderId(t.opened), breaks: true },
    { label: "Closed by", key: t => t.closed, cell: t => orderId(t.closed), breaks: true },
  ];

  const [side, setSide] = createSignal(0);
  const [outcome, setOutcome] = createSignal(0);
  const [order, setOrder] = createSignal("");
  const [sort, setSort] = createSignal({ column: 0, descending: false });
  const [page, setPage] = createSignal(0);

  const filtered = createMemo(() => {
    const id = order().trim().toLowerCase();
    return props.series.trades.filter(
      t =>
        (!side() || t.side === side()) &&
        (!outcome() || Math.sign(t.pnl) === outcome()) &&
        (!id || t.opened.toLowerCase().includes(id) || t.closed.toLowerCase().includes(id)),
    );
  });
  const sorted = createMemo(() => {
    const { column, descending } = sort();
    const key = COLUMNS[column].key;
    const direction = descending ? -1 : 1;
    return [...filtered()].sort((a, b) => (key(a) < key(b) ? -direction : key(a) > key(b) ? direction : 0));
  });
  const pages = () => Math.max(1, Math.ceil(sorted().length / PAGE));
  const shown = () => sorted().slice(page() * PAGE, (page() + 1) * PAGE);
  const summary = createMemo(() => {
    const trades = filtered();
    const total = trades.reduce((sum, t) => sum + t.pnl, 0);
    const winners = trades.filter(t => t.pnl > 0).length;
    return [
      { label: "Trades", value: String(trades.length), note: `of ${props.series.trades.length}`, sign: null, sub: false },
      { label: "Win rate", value: trades.length ? percent(winners / trades.length, 1) : "—", note: `${winners} winners`, sign: null, sub: false },
      { label: "Total P&L", value: number(total, 0), note: "net of fees", sign: Math.sign(total), sub: false },
      { label: "Average P&L", value: trades.length ? number(total / trades.length, 0) : "—", note: "per trade", sign: Math.sign(total), sub: false },
    ];
  });
  const filter = (set: (value: number) => void) => (event: { currentTarget: { value: string } }) => {
    set(Number(event.currentTarget.value));
    setPage(0);
  };
  const sortBy = (column: number) => {
    setSort(current => ({ column, descending: current.column === column ? !current.descending : false }));
    setPage(0);
  };

  return (
    <>
      <Cards rows={summary()} />
      <Panel title="Round trips" hint="Click a trade to open it in Debug">
        <div class="stack">
          <div class="row">
            <select class="input" aria-label="Side" onChange={filter(setSide)}>
              <option value="0">Long and short</option>
              <option value="1">Long only</option>
              <option value="-1">Short only</option>
            </select>
            <select class="input" aria-label="Outcome" onChange={filter(setOutcome)}>
              <option value="0">Winners and losers</option>
              <option value="1">Winners</option>
              <option value="-1">Losers</option>
            </select>
            <input
              class="input"
              type="search"
              placeholder="Order id, e.g. TRL"
              aria-label="Filter by order id"
              value={order()}
              onInput={event => {
                setOrder(event.currentTarget.value);
                setPage(0);
              }}
            />
          </div>
          <div ref={scrollable} class="table-scroll">
            <table>
              <thead>
                <tr>
                  <For each={COLUMNS}>
                    {(column, i) => (
                      <th class={["sortable", { num: column.numeric }]} aria-sort={sort().column === i() ? (sort().descending ? "descending" : "ascending") : "none"}>
                        <button type="button" onClick={() => sortBy(i())}>
                          {column.label}
                          {sort().column === i() ? (sort().descending ? " ↓" : " ↑") : ""}
                        </button>
                      </th>
                    )}
                  </For>
                </tr>
              </thead>
              <tbody>
                <For each={shown()}>
                  {trade => (
                    <tr class="clickable" onClick={() => navigate(href.backtest(props.id, "debug", trade.entry))}>
                      <For each={COLUMNS}>
                        {(column, i) => (
                          <td class={[{ num: column.numeric, breaks: column.breaks }, column.toned ? tone(Math.sign(Number(column.key(trade)))) : undefined]}>
                            {/* the entry opens the trade in Debug from the keyboard too */}
                            {i() ? column.cell(trade) : <a href={href.backtest(props.id, "debug", trade.entry)}>{column.cell(trade)}</a>}
                          </td>
                        )}
                      </For>
                    </tr>
                  )}
                </For>
              </tbody>
            </table>
          </div>
          <Show when={pages() > 1}>
            <div class="row">
              <button class="button small" type="button" disabled={page() === 0} onClick={() => setPage(p => p - 1)}>
                Previous
              </button>
              <span class="muted">
                Page {page() + 1} of {pages()}
              </span>
              <button class="button small" type="button" disabled={page() + 1 >= pages()} onClick={() => setPage(p => p + 1)}>
                Next
              </button>
            </div>
          </Show>
        </div>
      </Panel>
    </>
  );
}
