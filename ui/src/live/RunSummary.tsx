import { AreaSeries, type IChartApi, type Time } from "lightweight-charts";
import { createMemo } from "solid-js";
import { areaColors } from "../../design/charts.js";
import type { Row } from "../api";
import { Chart, wholeFormat } from "../charts";
import { number } from "../format";
import { Cards, Panel } from "../ui";
import { color } from "../theme";
import type { Summary } from "./api";
import { chartTime, duration, rupees } from "./format";
import { FillsTable } from "./panels";

// The whole run: what it is worth, what trading cost, and every fill.
export function RunSummary(props: { summary: Summary }) {
  const cards = (): Row[] => {
    const { totals, run } = props.summary;
    return [
      { label: "Equity", value: `₹${number(totals.equity, 0)}`, note: `from ₹${number(run.capital, 0)}`, sign: null, sub: false },
      { label: "Fees", value: `₹${number(totals.fees, 0)}`, note: `${totals.fills} fills`, sign: null, sub: false },
      { label: "Slippage", value: rupees(-totals.slip_rupees), note: "fills against their triggers", sign: Math.sign(-totals.slip_rupees), sub: false },
      { label: "Latency", value: duration(totals.median_latency), note: "median, trigger to booked", sign: null, sub: false },
    ];
  };
  // a new build for each refreshed summary, so the chart redraws
  const build = createMemo(() => {
    const equity = props.summary.equity.map(([time, value]) => ({ time: chartTime(time) as Time, value }));
    return (chart: IChartApi) => {
      const series = chart.addSeries(AreaSeries, { ...areaColors(color("accent")), lineWidth: 2, priceFormat: wholeFormat, priceLineVisible: false });
      series.setData(equity);
    };
  });
  return (
    <div class="stack">
      <Cards rows={cards()} />
      <Panel title="Equity curve" hint="open positions included">
        <Chart build={build()} label="The run's equity at each bar" />
      </Panel>
      <Panel title="Fills" hint="slippage in points, a cost is negative">
        <FillsTable fills={props.summary.fills} />
      </Panel>
    </div>
  );
}
