import type { Fill, Series, Trade, WorkingOrder } from "./api";

// Column files (docs/protocol/results.md): named float64 columns plus JSON
// metadata. Columns are views into the fetched buffer, with no parsing or
// copying. Float64Array uses the platform's byte order, little-endian on
// every machine this runs on, which is the file's order.

const MAGIC = "RHEOCOL1";
const ACTIONS = ["enter_long", "enter_short", "exit_long", "exit_short"];
const KINDS: WorkingOrder["kind"][] = ["market", "limit", "stop"];

export function readColumns(buffer: ArrayBuffer): { columns: Record<string, Float64Array>; meta: { ids: string[] } } {
  const bytes = new Uint8Array(buffer);
  if (new TextDecoder().decode(bytes.subarray(0, 8)) !== MAGIC) throw new Error("not a column file");
  const size = new DataView(buffer).getUint32(8, true);
  const header = JSON.parse(new TextDecoder().decode(bytes.subarray(12, 12 + size)));
  const columns: Record<string, Float64Array> = {};
  let offset = 12 + size;
  for (const column of header.columns as { name: string; length: number }[]) {
    columns[column.name] = new Float64Array(buffer, offset, column.length);
    offset += 8 * column.length;
  }
  return { columns, meta: header.meta };
}

// The server's series.bin as the shapes the views read.
export function toSeries(buffer: ArrayBuffer): Series {
  const { columns: c, meta } = readColumns(buffer);
  const id = (value: number) => meta.ids[value];
  const rows = <T,>(length: number, row: (i: number) => T) => Array.from({ length }, (_, i) => row(i));

  const orders: Record<string, WorkingOrder> = {};
  c["order.bar"].forEach((bar, i) => {
    const order = (orders[id(c["order.id"][i])] ??= {
      action: ACTIONS[c["order.action"][i]],
      kind: KINDS[c["order.kind"][i]],
      bars: [],
      prices: [],
    });
    order.bars.push(bar);
    order.prices.push(Number.isNaN(c["order.price"][i]) ? null : c["order.price"][i]);
  });

  let cumulativePnl = 0;
  return {
    times: c.time,
    open: c.open,
    high: c.high,
    low: c.low,
    close: c.close,
    equity: c.equity,
    drawdown: c.drawdown,
    position: c.position,
    observations: Object.fromEntries(Object.entries(c).flatMap(([name, values]) => (name.startsWith("obs.") ? [[name.slice(4), values]] : []))),
    fills: rows<Fill>(c["fill.bar"].length, i => ({
      bar: c["fill.bar"][i],
      id: id(c["fill.id"][i]),
      side: c["fill.side"][i] as 1 | -1,
      qty: c["fill.qty"][i],
      price: c["fill.price"][i],
      trigger: c["fill.trigger"][i],
      fee: c["fill.fee"][i],
    })),
    orders,
    trades: rows<Trade>(c["trade.entry"].length, i => {
      const pnl = c["trade.pnl"][i];
      cumulativePnl += pnl;
      return {
        entry: c["trade.entry"][i],
        exit: c["trade.exit"][i],
        side: c["trade.side"][i] as 1 | -1,
        qty: c["trade.qty"][i],
        entryPrice: c["trade.entryPrice"][i],
        exitPrice: c["trade.exitPrice"][i],
        points: c["trade.points"][i],
        pnl,
        cumulativePnl,
        opened: id(c["trade.opened"][i]),
        closed: id(c["trade.closed"][i]),
      };
    }),
  };
}
