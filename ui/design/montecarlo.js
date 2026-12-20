// Monte Carlo charts, drawn the same in the app and in the exported report.
// Each takes the chart library (the `LightweightCharts` global on a static page,
// the npm module's functions in the app), an empty element and the data. It fills
// the element with a legend, the chart and a readout of the point under the
// pointer, and returns a function that empties it again. Colours are read from
// the tokens while drawing, so draw again when the theme changes.
//
// Plain ES like the rest of the kit: static pages inline it with its `import`
// lines and `export` keywords removed (analytics/page.py), so keep it to
// top-level declarations.

import { alpha, chartOptions, token } from "./charts.js";
import { el } from "./components.js";

/** Rupees in Indian units: 1.25Cr, 4.50L, 12.3K. */
export function lakhs(value) {
  if (!Number.isFinite(value)) return "—";
  const size = Math.abs(value);
  if (size >= 1e7) return `${(value / 1e7).toFixed(2)}Cr`;
  if (size >= 1e5) return `${(value / 1e5).toFixed(2)}L`;
  if (size >= 1e3) return `${(value / 1e3).toFixed(1)}K`;
  return value.toFixed(0);
}

/** A percentage with one decimal: 12.3%. */
export const pct = value => `${value.toFixed(1)}%`;

const signedPct = value => `${value >= 0 ? "+" : ""}${pct(value)}`;

// ---------------------------------------------------------------------------
// The figure: legend, chart, readout

/**
 * Fills `figure` with a legend (when given), a chart host and a readout. `draw`
 * makes the chart in the host and returns it with a function from a crosshair
 * position to the readout's text; the readout says `idle` while the pointer is away.
 */
function mcFigure(figure, { label, size = "", legend = [], idle = "" }, draw) {
  const host = el("div", `chart ${size}`);
  host.setAttribute("role", "img");
  host.setAttribute("aria-label", label);
  const readout = el("p", "chart-readout", idle);
  const key = el("div", "legend");
  for (const entry of legend) {
    const item = el("span", "legend-item", entry.label);
    const swatch = el("i", entry.band ? "band" : "");
    swatch.style.background = entry.color;
    item.prepend(swatch);
    key.append(item);
  }
  figure.replaceChildren(...(legend.length ? [key] : []), host, readout);
  const { chart, read } = draw(host);
  chart.subscribeCrosshairMove(param => {
    readout.textContent = (param.point && param.time !== undefined && read(param)) || idle;
  });
  return () => {
    chart.remove();
    figure.replaceChildren();
  };
}

// The kit's chart options with a dashed crosshair, no vertical grid, and the
// mouse wheel left to scroll the page.
function mcOptions(lib, format, timeScale = {}) {
  const accent = token("accent");
  const line = { color: token("muted"), width: 1, style: lib.LineStyle.Dashed, labelBackgroundColor: accent };
  return chartOptions({
    grid: { vertLines: { visible: false }, horzLines: { color: token("grid") } },
    crosshair: { mode: lib.CrosshairMode.Normal, vertLine: line, horzLine: line },
    rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.12, bottom: 0.08 } },
    localization: { priceFormatter: format },
    handleScroll: { mouseWheel: false, vertTouchDrag: false },
    handleScale: { mouseWheel: false },
    timeScale,
  });
}

// A horizontal scale of evenly spaced numbers (indexes, lags, levels) named by
// `label`, for charts whose x is not a date: lightweight-charts' custom
// horizontal scale. Ticks go to the roundest numbers first, as on a price axis.
function numberScale(label) {
  let options;
  return {
    options: () => options,
    setOptions: value => (options = value),
    preprocessData() {},
    updateFormatter() {},
    createConverterToInternalObj: () => index => index,
    convertHorzItemToInternal: index => index,
    key: index => index,
    cacheKey: index => index,
    formatHorzItem: label,
    formatTickmark: mark => label(mark.time),
    maxTickMarkWeight: marks => Math.max(...marks.map(mark => mark.weight)),
    fillWeightsForPoints(points, start) {
      for (let i = start; i < points.length; i += 1) {
        const steps = [100, 50, 10, 5, 1, 0.5].findIndex(step => Number.isInteger(points[i].time / step));
        points[i].timeWeight = steps === -1 ? 0 : 6 - steps;
      }
    },
  };
}

function numberChart(lib, host, label, format) {
  return lib.createChartEx(host, numberScale(label), mcOptions(lib, format, { rightOffset: 0, minBarSpacing: 1 }));
}

// Show all `count` items with room each side for half a tick label (about 30px).
function fitWithMargin(chart, count) {
  const margin = Math.max(1, Math.ceil(30 / (chart.timeScale().width() / count)));
  chart.timeScale().setVisibleLogicalRange({ from: -margin, to: count - 1 + margin });
}

function addLine(lib, chart, data, options) {
  const series = chart.addSeries(lib.LineSeries, { lineWidth: 1, priceLineVisible: false, lastValueVisible: false, ...options });
  series.setData(data);
  return series;
}

// A dashed level across the chart; `title`, even "", also labels it on the price axis.
function dashedLevel(series, price, color, title) {
  series.createPriceLine({ price, color, lineWidth: 1, lineStyle: 2, axisLabelVisible: title !== undefined, title: title ?? "" });
}

// ---------------------------------------------------------------------------
// Custom series: a band between two values, and a cloud of points per item

/** A filled band between `lower` and `upper`, stepped half-way between points. */
export class BandSeries {
  constructor() {
    this.bars = [];
    this.options = {};
  }
  priceValueBuilder(row) {
    return [row.upper, row.lower, (row.upper + row.lower) / 2];
  }
  isWhitespace(row) {
    return !Number.isFinite(row.lower) || !Number.isFinite(row.upper);
  }
  defaultOptions() {
    return { fillColor: "transparent", lineColor: "transparent", lineWidth: 0 };
  }
  update(data, options) {
    this.bars = data.bars;
    this.options = options;
  }
  renderer() {
    return {
      draw: (target, priceToCoordinate) => {
        target.useBitmapCoordinateSpace(({ context, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
          const points = this.bars.flatMap(bar => {
            const upper = priceToCoordinate(bar.originalData.upper);
            const lower = priceToCoordinate(bar.originalData.lower);
            return upper === null || lower === null ? [] : [{ x: bar.x * hr, upper: upper * vr, lower: lower * vr }];
          });
          if (points.length < 2) return;
          const edge = (from, to, key) => {
            const middle = (from.x + to.x) / 2;
            context.lineTo(middle, from[key]);
            context.lineTo(middle, to[key]);
            context.lineTo(to.x, to[key]);
          };
          context.beginPath();
          context.moveTo(points[0].x, points[0].upper);
          for (let i = 1; i < points.length; i += 1) edge(points[i - 1], points[i], "upper");
          context.lineTo(points[points.length - 1].x, points[points.length - 1].lower);
          for (let i = points.length - 2; i >= 0; i -= 1) edge(points[i + 1], points[i], "lower");
          context.closePath();
          context.fillStyle = this.options.fillColor;
          context.fill();
          if (this.options.lineWidth > 0) {
            context.lineWidth = this.options.lineWidth * hr;
            context.strokeStyle = this.options.lineColor;
            context.stroke();
          }
        });
      },
    };
  }
}

/** Each item's `values` as dots, spread a little sideways so they do not stack. */
export class CloudSeries {
  constructor() {
    this.bars = [];
    this.options = {};
  }
  priceValueBuilder(row) {
    return [row.high, row.low, row.mid];
  }
  isWhitespace(row) {
    return !row.values?.length;
  }
  defaultOptions() {
    return { color: "transparent", radius: 1.8 };
  }
  update(data, options) {
    this.bars = data.bars;
    this.options = options;
  }
  renderer() {
    return {
      draw: (target, priceToCoordinate) => {
        target.useBitmapCoordinateSpace(({ context, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
          context.fillStyle = this.options.color;
          this.bars.forEach((bar, b) => {
            (bar.originalData.values ?? []).forEach((value, i) => {
              const y = priceToCoordinate(value);
              if (y === null) return;
              // a fixed pseudo-random spread, so a redraw puts each dot in the same place
              const jitter = ((((b + 1) * 2654435761 + (i + 1) * 40503) % 997) / 997 - 0.5) * 9;
              context.beginPath();
              context.arc((bar.x + jitter) * hr, y * vr, this.options.radius * hr, 0, Math.PI * 2);
              context.fill();
            });
          });
        });
      },
    };
  }
}

// ---------------------------------------------------------------------------
// The charts

// A date as the chart hands it back: the "2024-01-31" it was given, or {year, month, day}.
const dateOf = time =>
  typeof time === "string" ? time : `${time.year}-${String(time.month).padStart(2, "0")}-${String(time.day).padStart(2, "0")}`;

/**
 * Percentile bands of the simulated paths by date (5–95% and 25–75%), the median
 * and the actual path, in the `tone` token's colour; `samples` adds some single
 * paths faintly, `thresholds` dashed levels.
 */
export function fanChart(lib, figure, { label, dates, fan, tone, format, size = "large", samples, thresholds = [] }) {
  const color = token(tone);
  const legend = [
    { label: "5–95%", color: alpha(color, 0.12), band: true },
    { label: "25–75%", color: alpha(color, 0.26), band: true },
    { label: "median", color },
    { label: "actual path", color: token("warning") },
    ...(samples ? [{ label: `${samples.series.length} sampled paths`, color: token("muted") }] : []),
  ];
  return mcFigure(figure, { label, size, legend, idle: "Hover the chart to read the percentiles." }, host => {
    const chart = lib.createChart(host, mcOptions(lib, format));
    const points = (times, values) => times.map((time, i) => (values[i] === null ? { time } : { time, value: values[i] }));
    const band = (lower, upper, opacity) => {
      const series = chart.addCustomSeries(new BandSeries(), { fillColor: alpha(color, opacity), lastValueVisible: false, priceLineVisible: false });
      series.setData(dates.map((time, i) => ({ time, lower: lower[i], upper: upper[i] })));
      return series;
    };
    const outer = band(fan.p5, fan.p95, 0.12);
    band(fan.p25, fan.p75, 0.26);
    for (const series of samples?.series ?? []) {
      addLine(lib, chart, points(samples.dates, series), { color: alpha(token("muted"), 0.25), crosshairMarkerVisible: false });
    }
    const median = addLine(lib, chart, points(dates, fan.p50), { color, lineWidth: 2, lastValueVisible: true });
    const actual = addLine(lib, chart, points(dates, fan.history), { color: token("warning"), lineWidth: 2, lastValueVisible: true });
    for (const level of thresholds) dashedLevel(median, level, alpha(token("negative"), 0.5), "");
    fitWithMargin(chart, dates.length);
    return {
      chart,
      read: param => {
        const range = param.seriesData.get(outer);
        const middle = param.seriesData.get(median);
        const path = param.seriesData.get(actual);
        return [
          dateOf(param.time),
          range && `5% ${format(range.lower)}`,
          middle && `median ${format(middle.value)}`,
          range && `95% ${format(range.upper)}`,
          path && `actual ${format(path.value)}`,
        ].filter(Boolean).join(" · ");
      },
    };
  });
}

/** The share of paths per bin, its smoothed density, and where the actual path falls. */
export function histogram(lib, figure, { label, dist, format, size = "" }) {
  const pmf = dist.pmf.map(value => value * 100);
  const kde = dist.kde.map(value => value * 100);
  const rank = dist.summary.rank === null ? "" : ` · ${Math.round(dist.summary.rank * 100)}th percentile`;
  return mcFigure(figure, { label, size, idle: `actual ${format(dist.actual)}${rank}` }, host => {
    const chart = numberChart(lib, host, index => format(dist.centers[index]), pct);
    const bars = chart.addSeries(lib.HistogramSeries, { color: alpha(token("accent"), 0.55), priceLineVisible: false, lastValueVisible: false });
    bars.setData(pmf.map((value, time) => ({ time, value })));
    addLine(lib, chart, kde.map((value, time) => ({ time, value })), { color: token("warning"), lineWidth: 2, crosshairMarkerVisible: false });
    const closest = dist.centers.reduce((best, center, i) => (Math.abs(center - dist.actual) < Math.abs(dist.centers[best] - dist.actual) ? i : best), 0);
    lib.createSeriesMarkers(bars, [{ time: closest, position: "aboveBar", color: token("warning"), shape: "arrowDown", text: "actual", size: 1 }]);
    fitWithMargin(chart, dist.centers.length);
    return { chart, read: param => `≈ ${format(dist.centers[param.time])} · ${pmf[param.time].toFixed(2)}% of paths` };
  });
}

/** Each sampled path's max drawdown (x, in 0.5% steps) against its CAGR; the actual path in amber. */
export function riskReturn(lib, figure, { label, scatter }) {
  const step = 0.5;
  const [cagr, drawdown] = scatter.actual;
  const low = Math.floor(Math.min(...scatter.drawdown, drawdown) / step) * step;
  const high = Math.ceil(Math.max(...scatter.drawdown, drawdown) / step) * step;
  const count = Math.max(2, Math.round((high - low) / step) + 1);
  const slot = value => Math.min(count - 1, Math.max(0, Math.round((value - low) / step)));
  const buckets = Array.from({ length: count }, () => []);
  scatter.drawdown.forEach((value, i) => buckets[slot(value)].push(scatter.cagr[i]));
  const level = index => low + index * step;
  const rows = buckets.map((values, index) => {
    const time = level(index);
    if (!values.length) return { time };
    const sorted = values.slice().sort((a, b) => a - b);
    return { time, values, low: sorted[0], high: sorted[sorted.length - 1], mid: sorted[Math.floor(sorted.length / 2)] };
  });
  const idle = `actual: CAGR ${signedPct(cagr)} · max drawdown ${pct(drawdown)}`;
  return mcFigure(figure, { label, size: "large", idle }, host => {
    const chart = numberChart(lib, host, pct, pct);
    const cloud = chart.addCustomSeries(new CloudSeries(), { color: alpha(token("accent"), 0.42), lastValueVisible: false, priceLineVisible: false });
    cloud.setData(rows);
    dashedLevel(cloud, 0, token("border"));
    addLine(lib, chart, [{ time: level(slot(drawdown)), value: cagr }], {
      color: token("warning"), lineVisible: false, pointMarkersVisible: true, pointMarkersRadius: 5, crosshairMarkerVisible: false,
    });
    fitWithMargin(chart, count);
    return {
      chart,
      read: param => {
        const row = rows[slot(param.time)];
        return row?.values && `max drawdown ≈ ${pct(row.time)} · ${row.values.length} paths · median CAGR ${signedPct(row.mid)}, ${signedPct(row.low)} to ${signedPct(row.high)}`;
      },
    };
  });
}

/** Autocorrelation of daily returns per lag (bars), of squared returns (line), and the ±1.96/√n band. */
export function autocorrelation(lib, figure, { label, acf }) {
  const format = value => (Math.abs(value) < 5e-4 ? 0 : value).toFixed(3);
  const legend = [
    { label: "returns", color: alpha(token("accent"), 0.6) },
    { label: "squared returns", color: token("warning") },
    { label: "±1.96/√n", color: token("muted") },
  ];
  return mcFigure(figure, { label, legend }, host => {
    const chart = numberChart(lib, host, String, format);
    const bars = chart.addSeries(lib.HistogramSeries, { priceLineVisible: false, lastValueVisible: false });
    bars.setData(acf.acf.map((value, i) => ({ time: acf.lags[i], value, color: alpha(token(value >= 0 ? "accent" : "negative"), 0.6) })));
    addLine(lib, chart, acf.acf_sq.map((value, i) => ({ time: acf.lags[i], value })), { color: token("warning"), lineWidth: 2, crosshairMarkerVisible: false });
    for (const level of [acf.band, -acf.band]) dashedLevel(bars, level, token("muted"));
    fitWithMargin(chart, acf.lags.length);
    const at = lag => acf.lags.indexOf(lag);
    return { chart, read: param => `lag ${param.time} · returns ${format(acf.acf[at(param.time)])} · squared ${format(acf.acf_sq[at(param.time)])}` };
  });
}

/** Per block length, the median (dots) and its 5–95% range; the actual value dashed. `* ` marks the primary length. */
export function sensitivity(lib, figure, { label, rows, pick, actual }) {
  const spreads = rows.map(pick);
  const labels = rows.map(row => (row.primary ? `${row.label.replace(" (primary)", "")}*` : row.label));
  return mcFigure(figure, { label, idle: `actual ${pct(actual)}` }, host => {
    const chart = numberChart(lib, host, index => labels[index], pct);
    const range = chart.addCustomSeries(new BandSeries(), {
      fillColor: alpha(token("accent"), 0.14), lineColor: alpha(token("accent"), 0.3), lineWidth: 1, lastValueVisible: false, priceLineVisible: false,
    });
    range.setData(spreads.map((spread, time) => ({ time, lower: spread.p5, upper: spread.p95 })));
    const medians = addLine(lib, chart, spreads.map((spread, time) => ({ time, value: spread.p50 })), {
      color: token("accent"), lineWidth: 2, pointMarkersVisible: true, pointMarkersRadius: 3.5,
    });
    dashedLevel(medians, actual, token("warning"), "actual");
    fitWithMargin(chart, rows.length);
    return { chart, read: param => `${labels[param.time]} · median ${pct(spreads[param.time].p50)} · ${pct(spreads[param.time].p5)} to ${pct(spreads[param.time].p95)}` };
  });
}
