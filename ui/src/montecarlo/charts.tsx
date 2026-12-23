import { createChart, createChartEx, createSeriesMarkers, CrosshairMode, HistogramSeries, LineSeries, LineStyle } from "lightweight-charts";
import { createEffect } from "solid-js";
import type { ChartLibrary } from "../../design/montecarlo.js";
import { look } from "../theme";

const LIBRARY: ChartLibrary = { createChart, createChartEx, createSeriesMarkers, CrosshairMode, HistogramSeries, LineSeries, LineStyle };

// One of the kit's Monte Carlo charts (ui/design/montecarlo.js), the same the exported
// report draws; drawn again when its options or the theme change.
export function McChart<Options>(props: { chart: (lib: ChartLibrary, figure: HTMLElement, options: Options) => () => void; options: Options }) {
  let figure!: HTMLDivElement;
  createEffect(
    () => [look(), props.options] as const,
    ([, options]) => props.chart(LIBRARY, figure, options),
  );
  return <div ref={figure} />;
}
