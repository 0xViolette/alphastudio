// The exported Monte Carlo report. Styling and components come from design/
// (inlined ahead of this script by analytics/page.py): token, alpha,
// chartOptions, el, tone helpers.
(() => {
  "use strict";

  const THEMES = [
    ["one-dark", "One Dark"],
    ["midnight", "Midnight"],
    ["obsidian", "Obsidian"],
    ["aurora", "Aurora"],
    ["light", "One Light"],
  ];
  const root = document.documentElement;
  const mc = JSON.parse(document.getElementById("mc-data").textContent);

  const charts = [];
  const chartsById = new Map();
  const extras = []; // legends and readouts added around charts, removed on a redraw
  const BASE_TIME = Date.UTC(2020, 0, 1) / 1000;

  // The kit's tokens under the names this script uses.
  function palette() {
    const accent = token("accent");
    return {
      text: token("muted"),
      title: token("strong"),
      grid: token("grid"),
      border: token("border"),
      accent,
      accentSoft: alpha(accent, 0.14),
      accentStrong: alpha(accent, 0.28),
      positive: token("positive"),
      negative: token("negative"),
      amber: token("warning"),
      gray: token("muted"),
      crosshair: token("muted"),
    };
  }

  const inr = value => {
    if (!Number.isFinite(value)) return "—";
    const abs = Math.abs(value);
    if (abs >= 1e7) return `${(value / 1e7).toFixed(2)}Cr`;
    if (abs >= 1e5) return `${(value / 1e5).toFixed(2)}L`;
    if (abs >= 1e3) return `${(value / 1e3).toFixed(1)}K`;
    return value.toFixed(0);
  };

  const asPct = (value, digits = 2) => (
    Number.isFinite(value) ? `${value >= 0 ? "+" : ""}${value.toFixed(digits)}%` : "—"
  );

  const plainPct = (value, digits = 2) => (
    Number.isFinite(value) ? `${value.toFixed(digits)}%` : "—"
  );

  const ratio = (value, digits = 2) => (
    Number.isFinite(value) ? value.toFixed(digits) : "—"
  );

  function toneClass(text) {
    if (typeof text !== "string") return "";
    const compact = text.replace(/,/g, "").trim();
    if (compact.includes("…")) return "";
    if (/^[+]?\d/.test(compact) && compact.startsWith("+")) return "positive";
    if (/^[-−]\d/.test(compact)) return "negative";
    return "";
  }

  function axisTime(index) {
    return BASE_TIME + index * 86400;
  }

  function axisIndex(time, count) {
    const numeric = typeof time === "number" ? time : Number(time);
    if (!Number.isFinite(numeric)) return null;
    const index = Math.round((numeric - BASE_TIME) / 86400);
    return index >= 0 && index < count ? index : null;
  }

  function timeLabel(time) {
    if (typeof time === "string") return time;
    if (typeof time === "number") return new Date(time * 1000).toISOString().slice(0, 10);
    if (time && Number.isFinite(time.year)) {
      const month = String(time.month).padStart(2, "0");
      const day = String(time.day).padStart(2, "0");
      return `${time.year}-${month}-${day}`;
    }
    return "";
  }

  // The kit's chart options, with this page's crosshair, margins and locale.
  function mcChartOptions(extra = {}) {
    const colors = palette();
    const base = chartOptions({ timeScale: { rightOffset: 3 } });
    return Object.assign({
      ...base,
      grid: {
        vertLines: { color: colors.grid, visible: false },
        horzLines: { color: colors.grid },
      },
      crosshair: {
        mode: LightweightCharts.CrosshairMode.Normal,
        vertLine: { color: colors.crosshair, width: 1, style: 2, labelBackgroundColor: colors.accent },
        horzLine: { color: colors.crosshair, width: 1, style: 2, labelBackgroundColor: colors.accent },
      },
      rightPriceScale: { ...base.rightPriceScale, scaleMargins: { top: 0.08, bottom: 0.08 } },
      localization: { locale: "en-IN" },
      handleScroll: { vertTouchDrag: false },
    }, extra);
  }

  function createChart(id, extra = {}) {
    const node = document.getElementById(id);
    if (!node) return null;
    const chart = LightweightCharts.createChart(node, mcChartOptions(extra));
    charts.push(chart);
    chartsById.set(id, chart);
    return chart;
  }

  // Fit `count` bars with room each side for half a tick label (about 30px), so
  // the first and last labels sit inside the plot instead of being cut by its edge.
  function fitWithMargin(chart, count) {
    const barWidth = chart.timeScale().width() / count;
    const margin = Math.max(1, Math.ceil(30 / barWidth));
    chart.timeScale().setVisibleLogicalRange({ from: -margin, to: count - 1 + margin });
  }

  function addLine(chart, data, options = {}, pane = 0) {
    const series = chart.addSeries(LightweightCharts.LineSeries, Object.assign({
      priceLineVisible: false,
      lastValueVisible: false,
      crosshairMarkerVisible: true,
      lineWidth: 1,
    }, options), pane);
    series.setData(data);
    return series;
  }

  function addSeriesMarkers(series, markers) {
    if (typeof LightweightCharts.createSeriesMarkers === "function") {
      LightweightCharts.createSeriesMarkers(series, markers);
    }
  }

  function makeLegend(node, entries) {
    const legend = el("div", "legend");
    extras.push(legend);
    for (const entry of entries) {
      const item = el("span", "legend-item");
      const swatch = el("i", entry.band ? "band" : "");
      swatch.style.background = entry.color;
      item.appendChild(swatch);
      item.appendChild(document.createTextNode(entry.label));
      legend.appendChild(item);
    }
    node.parentNode.insertBefore(legend, node);
    return legend;
  }

  function makeReadout(node, initial) {
    const readout = el("p", "chart-readout", initial || "");
    extras.push(readout);
    node.insertAdjacentElement("afterend", readout);
    return readout;
  }

  // ---------------------------------------------------------------------
  // Custom series: percentile ribbon and cloud

  class BandSeries {
    constructor() {
      this._bars = [];
      this._options = {};
    }
    priceValueBuilder(row) {
      return [row.upper, row.lower, (row.upper + row.lower) / 2];
    }
    isWhitespace(row) {
      return !Number.isFinite(row.lower) || !Number.isFinite(row.upper);
    }
    defaultOptions() {
      return {
        fillColor: alpha(token("accent"), 0.12),
        lineColor: alpha(token("accent"), 0.25),
        lineWidth: 1,
      };
    }
    update(data, options) {
      this._bars = data.bars;
      this._options = options;
    }
    renderer() {
      const self = this;
      return {
        draw(target, priceToCoordinate) {
          if (!self._bars.length) return;
          target.useBitmapCoordinateSpace(scope => {
            const ctx = scope.context;
            const hr = scope.horizontalPixelRatio;
            const vr = scope.verticalPixelRatio;
            const options = self._options || {};
            const points = [];
            let minX = Infinity;
            let maxX = -Infinity;
            for (const bar of self._bars) {
              const row = bar.originalData;
              const upper = priceToCoordinate(row.upper);
              const lower = priceToCoordinate(row.lower);
              if (!Number.isFinite(upper) || !Number.isFinite(lower)) continue;
              const x = bar.x * hr;
              minX = Math.min(minX, x);
              maxX = Math.max(maxX, x);
              points.push({ x, upper: upper * vr, lower: lower * vr });
            }
            if (points.length < 2) return;
            const left = Math.max(0, minX - hr * 8);
            const right = Math.min(scope.bitmapSize.width, maxX + hr * 8);
            ctx.save();
            ctx.beginPath();
            ctx.rect(left, 0, Math.max(1, right - left), scope.bitmapSize.height);
            ctx.clip();
            ctx.beginPath();
            ctx.moveTo(points[0].x, points[0].upper);
            for (let i = 1; i < points.length; i += 1) {
              const previous = points[i - 1];
              const point = points[i];
              const middle = (previous.x + point.x) / 2;
              ctx.lineTo(middle, previous.upper);
              ctx.lineTo(middle, point.upper);
              ctx.lineTo(point.x, point.upper);
            }
            for (let i = points.length - 1; i >= 0; i -= 1) {
              const point = points[i];
              if (i === points.length - 1) {
                ctx.lineTo(point.x, point.lower);
              } else {
                const next = points[i + 1];
                const middle = (point.x + next.x) / 2;
                ctx.lineTo(middle, next.lower);
                ctx.lineTo(middle, point.lower);
                ctx.lineTo(point.x, point.lower);
              }
            }
            ctx.closePath();
            ctx.fillStyle = options.fillColor;
            ctx.fill();
            if (options.lineColor && options.lineWidth > 0) {
              ctx.lineWidth = Math.max(1, options.lineWidth * hr);
              ctx.strokeStyle = options.lineColor;
              ctx.beginPath();
              ctx.moveTo(points[0].x, points[0].upper);
              for (let i = 1; i < points.length; i += 1) ctx.lineTo(points[i].x, points[i].upper);
              for (let i = points.length - 1; i >= 0; i -= 1) ctx.lineTo(points[i].x, points[i].lower);
              ctx.closePath();
              ctx.stroke();
            }
            ctx.restore();
          });
        },
      };
    }
  }

  class CloudSeries {
    constructor() {
      this._bars = [];
      this._options = {};
    }
    priceValueBuilder(row) {
      return [row.high, row.low, row.mid];
    }
    isWhitespace(row) {
      return !row.values || !row.values.length;
    }
    defaultOptions() {
      return { color: alpha(token("accent"), 0.30), radius: 1.8 };
    }
    update(data, options) {
      this._bars = data.bars;
      this._options = options;
    }
    renderer() {
      const self = this;
      return {
        draw(target, priceToCoordinate) {
          if (!self._bars.length) return;
          target.useBitmapCoordinateSpace(scope => {
            const ctx = scope.context;
            const hr = scope.horizontalPixelRatio;
            const vr = scope.verticalPixelRatio;
            const options = self._options || {};
            const radius = Math.max(1, (options.radius || 1.8) * hr);
            ctx.save();
            ctx.fillStyle = options.color;
            for (let b = 0; b < self._bars.length; b += 1) {
              const bar = self._bars[b];
              const values = bar.originalData.values;
              if (!values || !values.length) continue;
              const baseX = bar.x * hr;
              for (let i = 0; i < values.length; i += 1) {
                const jitter = ((((b + 1) * 2654435761 + (i + 1) * 40503) % 997) / 997 - 0.5) * 9;
                const x = baseX + jitter * hr;
                const y = priceToCoordinate(values[i]) * vr;
                if (!Number.isFinite(y)) continue;
                ctx.beginPath();
                ctx.arc(x, y, radius, 0, Math.PI * 2);
                ctx.fill();
              }
            }
            ctx.restore();
          });
        },
      };
    }
  }

  // ---------------------------------------------------------------------
  // Shared content

  function renderHero() {
    document.getElementById("mc-title").textContent = mc.title;
    document.getElementById("mc-subtitle").textContent = mc.subtitle;
    const chips = document.getElementById("mc-meta");
    for (const item of mc.meta) {
      const chip = el("span", "chip");
      if (item.label) {
        const label = el("strong", "", item.label);
        chip.appendChild(label);
        chip.appendChild(document.createTextNode(` ${item.value}`));
      } else {
        chip.textContent = item.value;
      }
      chips.appendChild(chip);
    }
  }

  function renderCards() {
    const container = document.getElementById("cards");
    for (const card of mc.cards) {
      const item = el("article", "card");
      item.appendChild(el("div", "card-label", card.label));
      item.appendChild(el("div", `card-value ${card.tone || ""}`, card.value));
      item.appendChild(el("div", "card-note", card.note));
      container.appendChild(item);
    }
  }

  function renderVerdict() {
    const badge = document.getElementById("verdict-badge");
    badge.textContent = mc.verdict.label;
    badge.classList.add(mc.verdict.tone || "neutral");
    document.getElementById("verdict-text").textContent = mc.verdict.text;
    const container = document.getElementById("insights");
    for (const insight of mc.insights) {
      const item = el("article", `insight ${insight.tone || "neutral"}`);
      item.appendChild(el("h3", "", insight.title));
      item.appendChild(el("p", "", insight.text));
      container.appendChild(item);
    }
  }

  function renderOverview() {
    const table = document.getElementById("overview");
    const body = el("tbody");
    for (const row of mc.overview) {
      const tr = el("tr");
      tr.appendChild(el("th", "", row.label));
      tr.appendChild(el("td", `num ${toneClass(row.value)}`, row.value));
      tr.appendChild(el("td", "note", row.note));
      body.appendChild(tr);
    }
    table.replaceChildren(body);
  }

  function renderTable(id, spec) {
    const table = document.getElementById(id);
    if (!table || !spec) return;
    const head = el("thead");
    const headRow = el("tr");
    const numeric = index => index > 0 && !(spec.align && spec.align[index] === "text");
    spec.columns.forEach((column, index) => {
      headRow.appendChild(el("th", numeric(index) ? "num" : "", column));
    });
    head.appendChild(headRow);
    const body = el("tbody");
    for (const row of spec.rows) {
      const tr = el("tr");
      row.forEach((value, index) => {
        const cell = el(index === 0 ? "th" : "td", numeric(index) ? "num" : "", value);
        if (index > 0) {
          const tone = toneClass(value);
          if (tone) cell.classList.add(tone);
        }
        tr.appendChild(cell);
      });
      body.appendChild(tr);
    }
    table.replaceChildren(head, body);
  }

  function renderRiskLadder() {
    const container = document.getElementById("risk-ladder");
    const values = mc.probabilities.map(row => Number.isFinite(row.p) ? row.p : 0);
    const maximum = Math.max(...values, 5);
    for (const row of mc.probabilities) {
      const valid = Number.isFinite(row.p);
      const favourable = row.tone === "positive";
      let tone = "neutral";
      if (valid && favourable) {
        tone = row.p >= 95 ? "positive" : row.p >= 80 ? "warn" : "negative";
      } else if (valid) {
        tone = row.p <= 0 ? "positive" : row.p < 1 ? "warn" : row.tone || "neutral";
      }
      const wrapper = el("div", "ladder");
      const label = el("span", "", row.label);
      const value = el("span", `num ${tone}`);
      value.appendChild(document.createTextNode(valid ? `${row.p.toFixed(2)}%` : "—"));
      value.appendChild(el("span", "muted", Number.isFinite(row.se) ? ` ±${row.se.toFixed(2)}` : ""));
      const bar = el("div", "ladder-bar");
      const fill = el("i", tone);
      fill.style.width = valid ? `${Math.min(100, row.p / maximum * 100)}%` : "0%";
      bar.appendChild(fill);
      wrapper.append(label, value, bar);
      container.appendChild(wrapper);
    }
  }

  function renderRuinProfile() {
    const container = document.getElementById("ruin-profile");
    if (!container || !mc.ruin) return;
    const head = el("div", "ruin-head");
    head.appendChild(el("span", "ruin-title", "Risk of ruin"));
    head.appendChild(el("span", "ruin-hint", "ever below threshold"));
    container.appendChild(head);
    const grid = el("div", "ruin-grid");
    for (const row of mc.ruin.thresholds) {
      const tone = row.p > 1 ? "negative" : row.p > 0 ? "warn" : "positive";
      const cell = el("div", "ruin-cell");
      cell.appendChild(el("div", "ruin-label", `Equity < ${row.label}`));
      cell.appendChild(el("div", `ruin-value ${tone}`, `${row.p.toFixed(2)}%`));
      cell.appendChild(el("div", "ruin-se", `±${row.se.toFixed(2)} pp`));
      grid.appendChild(cell);
    }
    container.appendChild(grid);
    const foot = el("p", "ruin-foot");
    foot.textContent = (
      `Worst simulated minimum equity ${mc.ruin.worst_min_equity.toFixed(1)}% of initial; `
      + `median ${mc.ruin.median_min_equity.toFixed(1)}%. Measured on the mark-to-market path, `
      + "not just the terminal balance."
    );
    container.appendChild(foot);
  }

  function renderMethod() {
    const methodology = document.getElementById("methodology");
    for (const item of mc.methodology) methodology.appendChild(el("li", "", item));
    const caveats = document.getElementById("caveats");
    for (const item of mc.caveats) caveats.appendChild(el("li", "", item));
    const timings = document.getElementById("timings");
    const labels = {
      backtest: "backtest",
      primary: "primary simulation",
      fan: "fan + samples",
      distributions: "distributions",
      sensitivity: "cross-checks",
      trades: "closed trades",
      report: "HTML build",
      total: "total",
    };
    for (const [key, value] of Object.entries(mc.timings)) {
      const chip = el("span", "timing");
      chip.appendChild(el("strong", "", labels[key] || key));
      chip.appendChild(document.createTextNode(` ${value.toFixed(2)}s`));
      timings.appendChild(chip);
    }
    document.getElementById("cache-note").textContent = mc.cache;
    const deltas = Object.values(mc.validation).filter(value => value !== null);
    const maxDelta = deltas.length ? Math.max(...deltas.map(Math.abs)) : null;
    document.getElementById("validation-note").textContent = maxDelta === null
      ? "Base-path replication unavailable."
      : `Base-path metric replication: max |Δ| = ${maxDelta.toExponential(1)} against the analytics report.`;
  }

  // ---------------------------------------------------------------------
  // Fan charts

  function bandData(dates, lower, upper) {
    return dates.map((time, index) => ({ time, lower: lower[index], upper: upper[index] }));
  }

  function points(dates, values) {
    return dates.map((time, index) => ({ time, value: values[index] }));
  }

  function equityFan() {
    const node = document.getElementById("chart-fan");
    if (!node) return;
    const colors = palette();
    const fan = mc.fan;
    const dates = fan.dates;
    const equity = fan.equity;
    makeLegend(node, [
      { label: "5–95%", color: colors.accentSoft, band: true },
      { label: "25–75%", color: colors.accentStrong, band: true },
      { label: "median", color: colors.accent },
      { label: "actual path", color: colors.amber },
      { label: "16 sampled paths", color: colors.gray },
    ]);
    const readout = makeReadout(node, "Hover the chart to inspect percentiles.");

    const chart = createChart("chart-fan", {
      rightPriceScale: {
        borderColor: colors.border,
        scaleMargins: { top: 0.08, bottom: 0.08 },
      },
      timeScale: { borderColor: colors.border, rightOffset: 4, secondsVisible: false },
      localization: {
        locale: "en-IN",
        priceFormatter: value => inr(value),
      },
    });

    const wide = chart.addCustomSeries(new BandSeries(), {
      fillColor: colors.accentSoft,
      lineColor: "rgba(0,0,0,0)",
      lineWidth: 0,
      priceFormat: { type: "custom", formatter: value => inr(value) },
      lastValueVisible: false,
      priceLineVisible: false,
    });
    wide.setData(bandData(dates, equity.p5, equity.p95));

    const inner = chart.addCustomSeries(new BandSeries(), {
      fillColor: colors.accentStrong,
      lineColor: "rgba(0,0,0,0)",
      lineWidth: 0,
      priceFormat: { type: "custom", formatter: value => inr(value) },
      lastValueVisible: false,
      priceLineVisible: false,
    });
    inner.setData(bandData(dates, equity.p25, equity.p75));

    for (const series of fan.samples) {
      addLine(chart, points(fan.sample_dates, series), {
        color: alpha(colors.gray, .18),
        lineWidth: 1,
        crosshairMarkerVisible: false,
        lastValueVisible: false,
      });
    }

    const named = [];
    const lineSpecs = [
      ["p5", equity.p5, colors.accent, 1, 2],
      ["p95", equity.p95, colors.accent, 1, 2],
      ["p25", equity.p25, colors.accent, 1, 2],
      ["p75", equity.p75, colors.accent, 1, 2],
      ["p50", equity.p50, colors.accent, 2, 0],
    ];
    for (const [name, values, color, width, style] of lineSpecs) {
      const series = addLine(chart, points(dates, values), {
        color,
        lineWidth: width,
        lineStyle: style,
        lastValueVisible: name === "p50",
        priceFormat: { type: "custom", formatter: value => inr(value) },
        title: name,
      });
      if (name === "p50" || name === "p5" || name === "p95") named.push([name, series]);
    }

    const history = addLine(chart, points(dates, equity.history), {
      color: colors.amber,
      lineWidth: 2,
      lastValueVisible: true,
      priceFormat: { type: "custom", formatter: value => inr(value) },
      title: "actual",
    });
    named.push(["actual", history]);
    chart.timeScale().fitContent();

    chart.subscribeCrosshairMove(param => {
      if (!param.time || !param.point) {
        readout.textContent = "Hover the chart to inspect percentiles.";
        return;
      }
      const pieces = [];
      for (const [name, series] of named) {
        const item = param.seriesData.get(series);
        if (item && Number.isFinite(item.value)) pieces.push(`${name} ${inr(item.value)}`);
      }
      readout.textContent = `${timeLabel(param.time)} · ${pieces.join(" · ")}`;
    });
  }

  function underwaterFan() {
    const node = document.getElementById("chart-underwater");
    if (!node) return;
    const colors = palette();
    const fan = mc.fan;
    const dates = fan.dates;
    const under = fan.underwater;
    makeLegend(node, [
      { label: "5–95%", color: alpha(colors.negative, .10), band: true },
      { label: "25–75%", color: alpha(colors.negative, .22), band: true },
      { label: "median", color: colors.negative },
      { label: "actual path", color: colors.amber },
    ]);
    const readout = makeReadout(node, "Hover the chart to inspect drawdowns.");

    const chart = createChart("chart-underwater", {
      localization: {
        locale: "en-IN",
        priceFormatter: value => `${value.toFixed(1)}%`,
      },
    });
    const wide = chart.addCustomSeries(new BandSeries(), {
      fillColor: alpha(colors.negative, .10),
      lineColor: "rgba(0,0,0,0)",
      lineWidth: 0,
      priceFormat: { type: "custom", formatter: value => `${value.toFixed(1)}%` },
      lastValueVisible: false,
      priceLineVisible: false,
    });
    wide.setData(bandData(dates, under.p5, under.p95));
    const inner = chart.addCustomSeries(new BandSeries(), {
      fillColor: alpha(colors.negative, .22),
      lineColor: "rgba(0,0,0,0)",
      lineWidth: 0,
      priceFormat: { type: "custom", formatter: value => `${value.toFixed(1)}%` },
      lastValueVisible: false,
      priceLineVisible: false,
    });
    inner.setData(bandData(dates, under.p25, under.p75));

    const named = [];
    for (const [name, values, width, style, visible] of [
      ["p5", under.p5, 1, 2, false],
      ["p95", under.p95, 1, 2, false],
      ["p50", under.p50, 2, 0, true],
    ]) {
      const series = addLine(chart, points(dates, values), {
        color: colors.negative,
        lineWidth: width,
        lineStyle: style,
        lastValueVisible: visible,
        priceFormat: { type: "custom", formatter: value => `${value.toFixed(1)}%` },
        title: name,
      });
      named.push([name, series]);
    }
    const history = addLine(chart, points(dates, under.history), {
      color: colors.amber,
      lineWidth: 2,
      lastValueVisible: true,
      priceFormat: { type: "custom", formatter: value => `${value.toFixed(1)}%` },
      title: "actual",
    });
    named.push(["actual", history]);

    const median = named.find(item => item[0] === "p50")[1];
    for (const [level, title] of [[-10, "−10%"], [-20, "−20%"], [-30, "−30%"]]) {
      median.createPriceLine({
        price: level,
        color: alpha(colors.negative, .45),
        lineWidth: 1,
        lineStyle: 2,
        axisLabelVisible: true,
        title,
      });
    }
    chart.timeScale().fitContent();

    chart.subscribeCrosshairMove(param => {
      if (!param.time || !param.point) {
        readout.textContent = "Hover the chart to inspect drawdowns.";
        return;
      }
      const pieces = [];
      for (const [name, series] of named) {
        const item = param.seriesData.get(series);
        if (item && Number.isFinite(item.value)) pieces.push(`${name} ${item.value.toFixed(2)}%`);
      }
      readout.textContent = `${timeLabel(param.time)} · ${pieces.join(" · ")}`;
    });
  }

  // ---------------------------------------------------------------------
  // Histograms

  function histogram(id, key, barLabel, formatter) {
    const node = document.getElementById(id);
    const dist = mc.distributions[key];
    if (!node || !dist || !dist.centers.length) return;
    const colors = palette();
    const centers = dist.centers;
    const times = centers.map((_, index) => axisTime(index));
    const pmf = dist.pmf.map(value => value * 100);
    const kde = dist.kde.map(value => value * 100);
    let actualIndex = 0;
    let best = Infinity;
    centers.forEach((value, index) => {
      const distance = Math.abs(value - dist.actual);
      if (distance < best) {
        best = distance;
        actualIndex = index;
      }
    });

    const chart = createChart(id, {
      rightPriceScale: {
        borderColor: colors.border,
        scaleMargins: { top: 0.16, bottom: 0.04 },
      },
      timeScale: {
        borderColor: colors.border,
        rightOffset: 0,
        barSpacing: 8,
        minBarSpacing: 1,
        tickMarkFormatter: time => {
          const index = axisIndex(time, centers.length);
          return index === null ? "" : formatter(centers[index]);
        },
      },
      localization: {
        locale: "en-IN",
        priceFormatter: value => `${value.toFixed(1)}%`,
      },
    });

    const bars = chart.addSeries(LightweightCharts.HistogramSeries, {
      color: alpha(colors.accent, .55),
      priceLineVisible: false,
      lastValueVisible: false,
      priceFormat: { type: "custom", formatter: value => `${value.toFixed(1)}%` },
    });
    bars.setData(times.map((time, index) => ({ time, value: pmf[index] })));

    const curve = addLine(chart, times.map((time, index) => ({ time, value: kde[index] })), {
      color: colors.amber,
      lineWidth: 2,
      crosshairMarkerVisible: false,
      priceFormat: { type: "custom", formatter: value => `${value.toFixed(2)}%` },
    });

    bars.createPriceLine({
      price: 0,
      color: colors.border,
      lineWidth: 1,
      lineStyle: 0,
      axisLabelVisible: false,
    });
    addSeriesMarkers(bars, [{
      time: times[actualIndex],
      position: "aboveBar",
      color: colors.amber,
      shape: "arrowDown",
      text: "actual",
      size: 1,
    }]);

    const readout = makeReadout(
      node,
      `${barLabel} · actual ${formatter(dist.actual)} · rank ${(dist.summary.rank * 100).toFixed(0)}th percentile`,
    );
    chart.subscribeCrosshairMove(param => {
      if (!param.time || !param.point) {
        readout.textContent = `${barLabel} · actual ${formatter(dist.actual)} · rank ${(dist.summary.rank * 100).toFixed(0)}th percentile`;
        return;
      }
      const index = axisIndex(param.time, centers.length);
      if (index === null) return;
      const bin = centers[index];
      readout.textContent = `${barLabel} ≈ ${formatter(bin)} · ${pmf[index].toFixed(2)}% of paths · KDE ${kde[index].toFixed(2)}%`;
    });
    fitWithMargin(chart, centers.length);
  }

  // ---------------------------------------------------------------------
  // Scatter

  function riskReturn() {
    const node = document.getElementById("chart-scatter");
    if (!node || !mc.scatter) return;
    const colors = palette();
    const cagr = mc.scatter.cagr;
    const drawdown = mc.scatter.drawdown;
    const bucketWidth = 0.5;
    const minDd = Math.floor(Math.min(...drawdown, mc.scatter.actual[1]) / bucketWidth) * bucketWidth;
    const maxDd = Math.ceil(Math.max(...drawdown, mc.scatter.actual[1]) / bucketWidth) * bucketWidth;
    const count = Math.max(2, Math.round((maxDd - minDd) / bucketWidth) + 1);
    const buckets = Array.from({ length: count }, () => []);
    drawdown.forEach((value, index) => {
      const slot = Math.min(count - 1, Math.max(0, Math.round((value - minDd) / bucketWidth)));
      buckets[slot].push(cagr[index]);
    });
    const times = buckets.map((_, index) => axisTime(index));
    const rows = buckets.map((values, index) => {
      if (!values.length) return { time: times[index], values: [], low: 0, high: 0, mid: 0 };
      const low = Math.min(...values);
      const high = Math.max(...values);
      const sorted = values.slice().sort((a, b) => a - b);
      return {
        time: times[index],
        values,
        low,
        high,
        mid: sorted[Math.floor(sorted.length / 2)],
      };
    }).filter(row => row.values.length);

    const chart = createChart("chart-scatter", {
      rightPriceScale: {
        borderColor: colors.border,
        scaleMargins: { top: 0.08, bottom: 0.08 },
      },
      timeScale: {
        borderColor: colors.border,
        rightOffset: 0,
        barSpacing: 10,
        minBarSpacing: 1,
        tickMarkFormatter: time => {
          const index = axisIndex(time, count);
          return index === null ? "" : `${(minDd + index * bucketWidth).toFixed(0)}%`;
        },
      },
      localization: {
        locale: "en-IN",
        priceFormatter: value => `${value.toFixed(1)}%`,
      },
    });

    const cloud = chart.addCustomSeries(new CloudSeries(), {
      color: alpha(colors.accent, .42),
      radius: 1.7,
      priceFormat: { type: "custom", formatter: value => `${value.toFixed(1)}%` },
      lastValueVisible: false,
      priceLineVisible: false,
    });
    cloud.setData(rows);
    cloud.createPriceLine({
      price: 0,
      color: colors.border,
      lineWidth: 1,
      lineStyle: 2,
      axisLabelVisible: true,
      title: "0%",
    });

    const actualSlot = Math.min(count - 1, Math.max(0, Math.round((mc.scatter.actual[1] - minDd) / bucketWidth)));
    const actualPoint = chart.addSeries(LightweightCharts.LineSeries, {
      color: colors.amber,
      lineVisible: false,
      pointMarkersVisible: true,
      pointMarkersRadius: 5,
      lastValueVisible: false,
      priceLineVisible: false,
      crosshairMarkerVisible: false,
    });
    actualPoint.setData([{ time: axisTime(actualSlot), value: mc.scatter.actual[0] }]);

    const readout = makeReadout(
      node,
      `Historical path: CAGR ${asPct(mc.scatter.actual[0])} · max drawdown ${plainPct(mc.scatter.actual[1])}`,
    );
    chart.subscribeCrosshairMove(param => {
      if (!param.time || !param.point) {
        readout.textContent = `Historical path: CAGR ${asPct(mc.scatter.actual[0])} · max drawdown ${plainPct(mc.scatter.actual[1])}`;
        return;
      }
      const index = axisIndex(param.time, count);
      if (index === null || !rows[index] || !rows[index].values.length) return;
      const row = rows[index];
      readout.textContent = `Drawdown bucket ${plainPct(minDd + index * bucketWidth, 1)} · ${row.values.length} paths · median CAGR ${asPct(row.mid)} · range ${asPct(row.low)} … ${asPct(row.high)}`;
    });
    fitWithMargin(chart, count);
  }

  // ---------------------------------------------------------------------
  // ACF and block-length sensitivity

  function autocorrelation() {
    const node = document.getElementById("chart-acf");
    const acf = mc.acf;
    if (!node || !acf || !acf.lags.length) return;
    const colors = palette();
    const times = acf.lags.map((_, index) => axisTime(index));
    const chart = createChart("chart-acf", {
      rightPriceScale: {
        borderColor: colors.border,
        scaleMargins: { top: 0.12, bottom: 0.12 },
      },
      timeScale: {
        borderColor: colors.border,
        rightOffset: 0,
        barSpacing: 10,
        minBarSpacing: 2,
        tickMarkFormatter: time => {
          const index = axisIndex(time, acf.lags.length);
          return index === null ? "" : String(acf.lags[index]);
        },
      },
      localization: {
        locale: "en-IN",
        priceFormatter: value => value.toFixed(3),
      },
    });
    const bars = chart.addSeries(LightweightCharts.HistogramSeries, {
      priceLineVisible: false,
      lastValueVisible: false,
      priceFormat: { type: "custom", formatter: value => value.toFixed(3) },
    });
    const positiveColor = alpha(colors.accent, .60);
    const negativeColor = alpha(colors.negative, .60);
    bars.setData(acf.lags.map((_, index) => ({
      time: times[index],
      value: acf.acf[index],
      color: acf.acf[index] >= 0 ? positiveColor : negativeColor,
    })));
    const squared = addLine(chart, acf.lags.map((_, index) => ({ time: times[index], value: acf.acf_sq[index] })), {
      color: colors.amber,
      lineWidth: 2,
      crosshairMarkerVisible: false,
      priceFormat: { type: "custom", formatter: value => value.toFixed(3) },
    });
    for (const level of [acf.band, -acf.band]) {
      squared.createPriceLine({
        price: level,
        color: colors.border,
        lineWidth: 1,
        lineStyle: 2,
        axisLabelVisible: false,
      });
    }
    bars.createPriceLine({
      price: 0,
      color: colors.border,
      lineWidth: 1,
      lineStyle: 0,
      axisLabelVisible: false,
    });
    makeLegend(node, [
      { label: "returns", color: alpha(colors.accent, .60) },
      { label: "squared returns", color: colors.amber },
      { label: "±1.96/√n", color: colors.border },
    ]);
    fitWithMargin(chart, acf.lags.length);
  }

  function sensitivityChart(id, rows, pick, formatter, actual, actualLabel) {
    const node = document.getElementById(id);
    if (!node || !rows.length) return;
    const colors = palette();
    const times = rows.map((_, index) => axisTime(index));
    const labels = rows.map(row => (row.primary ? `${row.label.replace(" (primary)", "")}*` : row.label));
    const chart = createChart(id, {
      rightPriceScale: {
        borderColor: colors.border,
        scaleMargins: { top: 0.14, bottom: 0.14 },
      },
      timeScale: {
        borderColor: colors.border,
        rightOffset: 0,
        barSpacing: 34,
        minBarSpacing: 6,
        tickMarkFormatter: time => {
          const index = axisIndex(time, rows.length);
          return index === null ? "" : labels[index];
        },
      },
      localization: {
        locale: "en-IN",
        priceFormatter: formatter,
      },
    });
    const band = chart.addCustomSeries(new BandSeries(), {
      fillColor: colors.accentSoft,
      lineColor: colors.accentStrong,
      lineWidth: 1,
      priceFormat: { type: "custom", formatter },
      lastValueVisible: false,
      priceLineVisible: false,
    });
    band.setData(rows.map((row, index) => {
      const stats = pick(row);
      return { time: times[index], lower: stats[0], upper: stats[1] };
    }));
    const medians = addLine(chart, rows.map((row, index) => ({ time: times[index], value: pick(row)[2] })), {
      color: colors.accent,
      lineWidth: 2,
      pointMarkersVisible: true,
      pointMarkersRadius: 3.5,
      priceFormat: { type: "custom", formatter },
      lastValueVisible: true,
      title: "median",
    });
    medians.createPriceLine({
      price: actual,
      color: colors.amber,
      lineWidth: 1,
      lineStyle: 2,
      axisLabelVisible: true,
      title: actualLabel,
    });
    fitWithMargin(chart, rows.length);
  }

  // ---------------------------------------------------------------------
  // Boot

  renderHero();
  renderCards();
  renderVerdict();
  renderOverview();
  renderTable("table-distribution", mc.tables.distribution);
  renderTable("table-probability", mc.tables.probability);
  renderTable("table-bar-sensitivity", mc.tables.bar_sensitivity);
  renderTable("table-daily-sensitivity", mc.tables.daily_sensitivity);
  renderTable("table-horizons", mc.tables.horizons);
  renderTable("table-trades", mc.tables.trades);
  renderRiskLadder();
  renderRuinProfile();
  renderMethod();

  function drawCharts() {
    for (const chart of charts) chart.remove();
    for (const node of extras) node.remove();
    charts.length = 0;
    extras.length = 0;
    chartsById.clear();

    equityFan();
    underwaterFan();
    histogram("chart-cagr", "cagr", "CAGR", value => `${value.toFixed(1)}%`);
    histogram("chart-maxdd", "max_dd_pct", "Max drawdown", value => `${value.toFixed(1)}%`);
    histogram("chart-sharpe", "sharpe", "Sharpe", value => value.toFixed(2));
    histogram("chart-sortino", "sortino", "Sortino", value => value.toFixed(2));
    histogram("chart-calmar", "calmar", "Calmar", value => value.toFixed(2));
    histogram("chart-vol", "vol", "Annualized volatility", value => `${value.toFixed(1)}%`);
    riskReturn();
    autocorrelation();

    sensitivityChart(
      "chart-sens-cagr",
      mc.bar_sensitivity,
      row => [row.cagr.p5, row.cagr.p95, row.cagr.p50],
      value => `${value.toFixed(1)}%`,
      mc.distributions.cagr.actual,
      "actual",
    );
    sensitivityChart(
      "chart-sens-dd",
      mc.bar_sensitivity,
      row => [row.drawdown.p5, row.drawdown.p95, row.drawdown.p50],
      value => `${value.toFixed(1)}%`,
      mc.distributions.max_dd_pct.actual,
      "actual",
    );
  }

  const toggle = document.getElementById("theme-toggle");
  function setTheme(id) {
    root.dataset.theme = id;
    localStorage.setItem("theme", id);
    toggle.textContent = `Theme: ${THEMES.find(([key]) => key === id)[1]}`;
    drawCharts();
  }
  toggle.addEventListener("click", () => {
    const index = THEMES.findIndex(([key]) => key === root.dataset.theme);
    setTheme(THEMES[(index + 1) % THEMES.length][0]);
  });
  const saved = localStorage.getItem("theme");
  setTheme(THEMES.some(([key]) => key === saved) ? saved : "midnight");
})();
